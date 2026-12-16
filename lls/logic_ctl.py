"""Sustain pedal and pitch wheel from Logic MIDI regions (logic2ableton reads only the notes).

Logic stores a region's events in the EvSq that follows its MSeq, as chains of 16-byte units (see
logic2ableton.logic_project_data). Controller (0xB0) and pitch-bend (0xE0) events use the same layout as notes:
data1 at +12, data2 at +11. So a controller event is number = +12, value = +11, and pitch bend is the 14-bit
(+11 << 7) | +12 (verified on WaitNotYet: CC64 values 0/94/121, pitch MSBs 61-67 around centre 64).

Placement mirrors logic_parser._arrangement_midi_tracks exactly (same alternative, track names, region windows,
loops, mutes and bar-1 clamp), so the lanes line up with the notes ingest already writes.

Output per track name: {"cc64": [[beat, 0-127], ...], "pitch": [[beat, -8192..8191], ...]}, absolute song beats,
each lane a step line starting from the value in force at each region start. At a region end a held pedal is
released and a bent pitch is re-centred, so nothing sticks past the region (the next region restates its own state).
"""
import math
from pathlib import Path

from logic2ableton import logic_parser as LP
from logic2ableton import logic_project_data as L

CC, PITCH = 0xB0, 0xE0
CONTROLLERS = {64: "cc64"}  # only the sustain pedal for now; add numbers here (e.g. 1: "cc1" mod wheel) when needed
REST = {"cc64": 0, "pitch": 0}


def _event_sequences(data):
    """MSeq id -> the EvSq holding its events (same pairing as logic_project_data._sequences)."""
    chain = [o for o in L.scan_objects(data) if o.tag in ("MSeq", "Trak", "EvSq")]
    out = {}
    for i, o in enumerate(chain):
        if o.tag != "MSeq": continue
        for f in chain[i + 1:i + 3]:
            if f.tag == "MSeq": break
            if f.tag == "EvSq": out[o.id1] = f; break
    return out


def decode_events(data, evsq):
    """[(lane, relative tick, value)] for the lanes we keep, in file order."""
    out = []
    for status, tick, pos, size in L.iter_records(data, evsq):
        if size < 16: continue
        if status == CC and data[pos + 12] in CONTROLLERS:
            out.append((CONTROLLERS[data[pos + 12]], tick - L.SEQUENCE_ORIGIN_TICKS, data[pos + 11]))
        elif status == PITCH and data[pos + 11] < 128 and data[pos + 12] < 128:
            out.append(("pitch", tick - L.SEQUENCE_ORIGIN_TICKS, ((data[pos + 11] << 7) | data[pos + 12]) - 8192))
    return out


def _region_lanes(events, notes, window_start, window_end):
    """Region-relative beat lanes, or None when the region has no notes in its window (the parser drops those)."""
    if not any(window_start <= n.tick - L.SEQUENCE_ORIGIN_TICKS < window_end for n in notes): return None
    lanes = {}
    for lane, rel, val in sorted(events, key=lambda e: e[1]):
        pts = lanes.setdefault(lane, [])
        if rel < window_start:  # state carried into the window
            pts[:] = [[0.0, val]]
        elif rel < window_end:
            pts.append([(rel - window_start) / L.PPQ, val])
    return lanes


def track_lanes(logicx):
    """{track name: {lane: [[beat, value], ...]}} for every MIDI track with pedal or pitch-wheel data."""
    logicx = Path(logicx)
    info = LP.parse_project_info(logicx)
    alt = LP.resolve_alternative(logicx, None, info.get("active_variant"))
    meta = LP.parse_metadata(logicx, alternative=alt)
    data = LP._read_project_data(logicx, alt)
    if not data: return {}
    arr = L.decode_project_data(data, beats_per_bar=LP.beats_per_bar(meta["time_sig_numerator"], meta["time_sig_denominator"]))
    names = LP._unique_track_names(arr, [])
    evsqs = _event_sequences(data)
    out = {}
    for p in sorted(arr.regions, key=lambda p: p.tick):
        if p.kind != "midi" or p.muted: continue
        seq, ev = arr.sequences.get(p.sequence_id), evsqs.get(p.sequence_id)
        if seq is None or ev is None or seq.content_length <= 0: continue
        events = decode_events(data, ev)
        if not events: continue
        lanes = _region_lanes(events, seq.notes, seq.content_start, seq.content_start + seq.content_length)
        if not lanes: continue
        start = max(0.0, arr.region_beats(p.tick))
        length = seq.content_length / L.PPQ
        span = p.loop_span / L.PPQ if p.looped else length
        repeats = math.ceil(span / length) if span > length else 1
        end = start + span
        name = names.get(p.track_id) or arr.track_name(p.track_id)
        dst = out.setdefault(name, {})
        for lane, pts in lanes.items():
            line = dst.setdefault(lane, [])
            for k in range(repeats):
                base = start + k * length
                for b, v in pts:
                    if base + b < end: line.append([round(base + b, 6), v])
            line.append([round(end, 6), REST[lane]])
    for lanes in out.values():
        for lane, line in lanes.items():
            line.sort(key=lambda bv: bv[0])  # stable: a restatement at a region start lands after the previous release
            lanes[lane] = _dedupe(line)
    return out


def _dedupe(line):
    """Drop points that don't change the value (keeps the step line identical)."""
    out = []
    for b, v in line:
        if out and out[-1][1] == v: continue
        if out and out[-1][0] == b: out[-1] = [b, v]; continue
        out.append([b, v])
    return out


def value_at(line, beat):
    """The lane's value in force at `beat` (rest value before the first point)."""
    v = None
    for b, val in line:
        if b > beat: break
        v = val
    return v


def slice_lane(line, start, end, rest):
    """Clip-relative step points for [start, end): value at the clip start first, then changes inside."""
    v0 = value_at(line, start)
    pts = [[0.0, rest if v0 is None else v0]]
    for b, v in line:
        if start < b < end: pts.append([round(b - start, 6), v])
    return pts
