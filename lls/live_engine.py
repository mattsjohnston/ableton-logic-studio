"""Live engine for the UI: drive a built set in a running Ableton Live through AbletonOSC (lls.live_osc).

Pure helpers (no Live needed):
  expected_scenes(song)               scene names lls.build writes: "<section> (bar N)" per section, then "STOP", then "LOOPS"
  expected_tracks(song, band, lineup) track names lls.build writes, in order, plus {part id: [track names]}
  mix_plan(...)                       UI solo/mute per part -> mute/solo per Live track index
LiveLink: one OSC client per process (only one process can bind AbletonOSC's reply port), with a pipelined status
snapshot (AbletonOSC answers on Live's UI tick, ~100 ms, so everything is asked in one round).
"""
import threading, time
from collections import Counter

from . import lineup as LU, loops as LP, sounds as SN
from .live_osc import Live, LiveBusy  # noqa: F401  (LiveBusy re-exported for the server)

AUDIO_T, MIDI_T, KEYS_T, VOX_T = {"backing-audio", "audio-loop"}, {"midi-clip"}, {"live-midi", "live-looped"}, {"live-vocal", "live-guitar"}


def _bpb(song):
    ts = song.get("time_signature") or [4, 4]
    return ts[0] * 4 / ts[1]


def expected_scenes(song):
    bpb = _bpb(song)
    return [f"{s['name']} (bar {int(s['start'] // bpb) + 1})" for s in song["sections"]] + ["STOP"] + ([LP.SCENE] if LP.enabled(song) else [])


def expected_tracks(song, band, lineup_id):
    """Mirror of lls.build's track naming (kept in step by tests/test_live_engine.py, which builds a set and compares).
    song should come from lineup.load_song (has_stem checks files under song["_dir"]).
    Returns (ordered track names, {part id: [track names that part plays on]})."""
    res = LU.resolve(song, band, lineup_id)
    secs = song["sections"]
    parts_tracks, by_part = [], {}
    audio_groups, drum_groups = {}, {}

    def live_rig(per, idx):
        (who, rig_id), _ = Counter((per[secs[i]["id"]]["performer"], per[secs[i]["id"]]["rig"]) for i in idx).most_common(1)[0]
        return who, rig_id

    for part in song["parts"]:
        per = res[part["id"]]
        ts = [per[s["id"]]["treatment"] for s in secs]
        by = lambda group: [i for i, t in enumerate(ts) if t in group]
        A, M, L, V, D = by(AUDIO_T), by(MIDI_T), by(KEYS_T), by(VOX_T), by({"live-drums"})
        mine = by_part.setdefault(part["id"], [])
        if not any((A, M, L, V, D)): continue
        name, stem_ok = part["name"], LU.has_stem(song, part)
        if part["kind"] == "audio" or V:
            if V: audio_groups.setdefault(live_rig(per, V), []).append(part["id"])
            if A and stem_ok:
                n = name + (" (backing)" if V else ""); parts_tracks.append(n); mine.append(n)
            continue
        if A:
            if stem_ok:
                n = name + (" (stem)" if (M or L or D) else ""); parts_tracks.append(n); mine.append(n)
            else:
                M = sorted(M + A)
        if M or L:
            n = name if (part.get("instrument") or {}).get("type") == "analoglab" else "⚠ " + name
            if L:
                who, _ = live_rig(per, L)
                n = f"{next((q.get('name') for q in band.get('performers', []) if q['id'] == who), None) or who} · {n}"
            parts_tracks.append(n); mine.append(n)
            if L:   # muted alternates of a live keys part (lls.sounds), right after the main track
                for k, a in enumerate(SN.alternates(part, song.get("_dir")), 1):
                    parts_tracks.append(SN.alt_name(n, k, a["preset"])); mine.append(SN.alt_name(n, k, a["preset"]))
        if D: drum_groups.setdefault(live_rig(per, D), []).append(part["id"])

    inputs = []
    for (who, rig_id), pids in audio_groups.items():
        rig = LU._rig(band, who, rig_id) or {}
        perf = next((p for p in band.get("performers", []) if p["id"] == who), {})
        label = "Vocal" if rig.get("kind") == "vocal" else ("Bass" if rig.get("kind") == "bass" else "Guitar")
        n = f"{label} (live: {perf.get('name', who)})"; inputs.append(n)
        for pid in pids: by_part[pid].insert(0, n)
    drums = []
    for (who, _), pids in drum_groups.items():
        n = f"Drums (live: {who})"; drums.append(n)
        for pid in pids: by_part[pid].append(n)
    lanes = LP.lane_names(band, list(LP.sources(song, band, res))) if LP.enabled(song) else []
    extra = ["Click"] + (["Cues"] if (song.get("options") or {}).get("cues") else [])
    return inputs + parts_tracks + drums + lanes + extra, by_part


def same_names(a, b):
    return a is not None and b is not None and Counter(a) == Counter(b)


def mix_plan(live_tracks, by_part, solo=(), mute=()):
    """UI solo/mute (part ids) -> [{index, name, mute, solo, parts}] for every Live track some part maps to
    (a track shared by several parts, e.g. a vocal input or the drum rack, is muted/soloed if any of its parts is).
    Tracks no part maps to (Click, Cues) are left alone. Also returns the part ids with no track in Live."""
    solo, mute = set(solo), set(mute)
    owners = {}
    for pid, names in by_part.items():
        for n in names: owners.setdefault(n, []).append(pid)
    out, present = [], set()
    for i, n in enumerate(live_tracks):
        if n not in owners: continue
        present.add(n)
        ps = owners[n]
        out.append({"index": i, "name": n, "parts": ps, "mute": any(p in mute for p in ps), "solo": any(p in solo for p in ps)})
    unmapped = [pid for pid, names in by_part.items() if not any(n in present for n in names)]
    return out, unmapped


class LiveLink:
    """Process-wide AbletonOSC connection plus a small cache of the set's scene/track names."""
    NAMES_TTL = 2.0

    def __init__(self, timeout=0.4, factory=None):
        self.timeout, self.factory = timeout, factory or (lambda: Live(timeout=timeout))
        self.client, self.lock = None, threading.RLock()
        self.scenes = self.tracks = None; self.names_at = 0.0
        self.slot, self.loop_starts, self.loop = None, {}, None
        self.typing = None       # musical typing target (see typing_start)
        self.vol_base = {}       # track index -> the fader position it had before the app first moved it (set_levels)

    def _c(self):
        if self.client is None: self.client = self.factory()   # LiveBusy propagates to the caller
        return self.client

    def close(self):
        with self.lock:
            if self.client: self.client.close()
            self.client = None

    def click_index(self):
        return self.tracks.index("Click") if self.tracks and "Click" in self.tracks else None

    def snapshot(self, names_ttl=None):
        """{connected, tempo, playing, song_beat, scenes, tracks, scene, fired, offset}. scene = the scene whose Click
        clip is playing; offset = beats into that clip (its section). One OSC round when the names are cached."""
        ttl = self.NAMES_TTL if names_ttl is None else names_ttl
        with self.lock:
            c = self._c()
            need_names = self.tracks is None or time.time() - self.names_at >= ttl
            for _ in range(3):
                ci, slot = self.click_index(), self.slot
                qs = [("/live/song/get/tempo",), ("/live/song/get/is_playing",), ("/live/song/get/current_song_time",)]
                if need_names: qs += [("/live/song/get/scenes/name",), ("/live/song/get/track_names",)]
                if ci is not None:
                    qs += [("/live/track/get/playing_slot_index", ci), ("/live/track/get/fired_slot_index", ci)]
                    if slot is not None and slot >= 0: qs.append(("/live/clip/get/playing_position", ci, slot))
                r = c.multi(qs)
                got = dict(zip([q[0] for q in qs], r))
                if got["/live/song/get/tempo"] is None:
                    self.scenes = self.tracks = None; self.slot = None; self.loop_starts = {}
                    return {"connected": False}
                if need_names:
                    sc, tr = got.get("/live/song/get/scenes/name"), got.get("/live/song/get/track_names")
                    sc = [str(x) for x in sc] if sc is not None else c.scene_names()
                    tr = [str(x) for x in tr] if tr is not None else c.track_names()
                    if (sc, tr) != (self.scenes, self.tracks): self.loop_starts = {}
                    self.scenes, self.tracks, self.names_at = sc, tr, time.time()
                    need_names = False
                    if self.click_index() != ci:                      # new set / first call: ask where its Click clip is
                        self.slot = None
                        if self.click_index() is not None: continue
                        break
                ps = got.get("/live/track/get/playing_slot_index")
                cur = int(ps[-1]) if ps else None
                if cur is not None and cur >= 0 and cur != slot:
                    self.slot = cur; continue                         # slot changed: ask its position
                self.slot = cur
                break
            fs = got.get("/live/track/get/fired_slot_index")
            out = {"connected": True, "tempo": got["/live/song/get/tempo"][0],
                   "playing": bool((got["/live/song/get/is_playing"] or [False])[0]),
                   "song_beat": (got["/live/song/get/current_song_time"] or [None])[0],
                   "scenes": self.scenes, "tracks": self.tracks, "scene": None, "fired": None, "offset": None, "loop": self.loop}
            if fs and int(fs[-1]) >= 0: out["fired"] = int(fs[-1])
            if out["playing"] and self.slot is not None and self.slot >= 0:
                out["scene"] = self.slot
                pp = got.get("/live/clip/get/playing_position")
                if pp:
                    key = (self.click_index(), self.slot)
                    if key not in self.loop_starts: self.loop_starts[key] = c.clip_loop_start(*key)
                    ls = self.loop_starts[key]
                    if ls is not None: out["offset"] = pp[-1] - ls
            return out

    def fire(self, index):
        with self.lock: self._c().fire_scene(int(index))

    def stop(self):
        with self.lock: self.loop = None; self._c().stop_all()

    def midi_inputs(self):
        """(ports, channels) Live offers for MIDI input right now."""
        with self.lock:
            c = self._c()
            names = c.track_names()
            return c.midi_inputs(len(names))

    # ---- musical typing: aim the app's virtual keyboard ("LLS Typing") at one MIDI track ----
    TYPING_PORT = "LLS Typing"

    def typing_start(self, indexes):
        """Make the first MIDI track in `indexes` listen to the virtual keyboard (input = LLS Typing, armed, monitor In),
        remembering how it was set so typing_stop can put it back. Returns that track's index.
        ValueError: none of them is a MIDI track; LookupError: Live doesn't list the virtual port yet (its Track switch is off)."""
        with self.lock:
            c = self._c()
            self.typing_stop()
            for attempt in range(4):                       # a port created a moment ago takes a few seconds to show up in Live
                if attempt: time.sleep(1.0)
                r = self._typing_try(c, indexes)
                if r is not True: break                    # aimed (an index) or no MIDI track at all (False): no point waiting
            if r is True: raise LookupError(self.TYPING_PORT)
            if r is False: raise ValueError("not a MIDI track")
            return r

    def _typing_try(self, c, indexes):
        """One pass: aim at the first MIDI track that lists the port. Returns its index, True (MIDI tracks but no port yet), or False (no MIDI track)."""
        if True:
            seen_midi = False
            for i in indexes:
                types = c.query("/live/track/get/available_input_routing_types", int(i), timeout=2.0)
                if not types or "All Ins" not in types[1:]: continue          # audio track
                seen_midi = True
                if self.TYPING_PORT not in types[1:]: continue
                last = lambda addr: (c.query(addr, int(i), timeout=1.0) or (None, None))[-1]
                self.typing = {"track": int(i), "arm": last("/live/track/get/arm"), "mon": last("/live/track/get/current_monitoring_state"),
                               "type": last("/live/track/get/input_routing_type"), "chan": last("/live/track/get/input_routing_channel")}
                chans = c.query("/live/track/get/available_input_routing_channels", int(i), timeout=1.0) or ()
                c.send("/live/track/set/input_routing_type", int(i), self.TYPING_PORT)
                time.sleep(0.12)
                if "All Channels" in chans[1:]: c.send("/live/track/set/input_routing_channel", int(i), "All Channels")
                c.send("/live/track/set/arm", int(i), 1)
                c.send("/live/track/set/current_monitoring_state", int(i), 0)       # In
                return int(i)
            return seen_midi

    def typing_stop(self):
        """Put the track back the way it was (input, arm, monitoring)."""
        with self.lock:
            t, self.typing = getattr(self, "typing", None), None
            if not t: return None
            c, i = self._c(), t["track"]
            if t["type"] is not None:
                c.send("/live/track/set/input_routing_type", i, str(t["type"]) or "All Ins")   # '' = its port isn't plugged in right now
                time.sleep(0.12)
                if t["chan"] is not None: c.send("/live/track/set/input_routing_channel", i, str(t["chan"]))
            if t["mon"] is not None: c.send("/live/track/set/current_monitoring_state", i, int(t["mon"]))
            if t["arm"] is not None: c.send("/live/track/set/arm", i, int(t["arm"]))
            return i

    def set_levels(self, pairs):
        """[(track index, dB)]: put each track at its as-built fader position plus dB (lls.mix). The first time a track is touched its
        current position is remembered as the baseline, so 0 dB always returns it to where it started."""
        from . import mix as MX
        with self.lock:
            c = self._c()
            for i, db in pairs:
                if i not in self.vol_base:
                    r = c.query("/live/track/get/volume", int(i), timeout=1.0)
                    if not r: raise LiveBusy(0, "Live didn't answer")
                    self.vol_base[i] = float(r[-1])
                c.send("/live/track/set/volume", int(i), MX.db_to_api(MX.api_to_db(self.vol_base[i]) + float(db)))

    def set_mute(self, pairs):
        """[(track index, muted)]: mute only, solo is left alone (the Stage Deck pads)."""
        with self.lock:
            c = self._c()
            for i, on in pairs: c.set_track_mute(i, on)

    # ---- sound alternates (lls.sounds) ----
    def mute_states(self, indexes):
        """[bool] mute flag per Live track index; Live not answering -> LiveBusy."""
        with self.lock:
            r = self._c().track_mutes(indexes)
        if any(m is None for m in r): raise LiveBusy(0, "Live didn't answer")
        return r

    def set_sound(self, indexes, chosen):
        """Variants of one part (Live track indexes, main first): unmute indexes[chosen], mute the rest."""
        with self.lock:
            c = self._c()
            for k, i in enumerate(indexes): c.set_track_mute(i, k != chosen)

    def set_mix(self, plan):
        with self.lock:
            c = self._c()
            for t in plan:
                c.set_track_mute(t["index"], t["mute"]); c.set_track_solo(t["index"], t["solo"])

    # ---- loop lanes (lls.loops) ----
    def loop_states(self, lanes, row):
        """lanes: Live track indexes of loop lanes, row: the LOOPS scene index. -> [{"track", "state", "queued"}] where state is
        empty | recording | playing | stopped. queued: launched, waiting for Live's quantize (it starts or ends on the bar)."""
        with self.lock:
            c = self._c()
            qs = []
            for t in lanes: qs += [("/live/clip_slot/get/has_clip", t, row), ("/live/clip_slot/get/is_playing", t, row),
                                   ("/live/clip_slot/get/is_triggered", t, row)]
            r = c.multi(qs) if qs else []
            # (the slot's own playing_status stays 0 in Live 12 even while a clip plays; the clip says whether it records.
            # An empty slot has no clip to ask, so only lanes holding one get the second round.)
            held = [t for k, t in enumerate(lanes) if r[3 * k] and r[3 * k][-1]]
            rec = dict(zip(held, c.multi([("/live/clip/get/is_recording", t, row) for t in held]))) if held else {}
        out = []
        for k, t in enumerate(lanes):
            has, pl, trig = r[3 * k:3 * k + 3]
            if has is None: raise LiveBusy(0, "Live didn't answer")
            has, pl, trig = bool(has[-1]), bool((pl or (0, 0, False))[-1]), bool((trig or (0, 0, False))[-1])
            isrec = bool(rec.get(t) and rec[t][-1])
            state = "empty" if not has else "recording" if isrec else "playing" if pl else "stopped"
            out.append({"track": t, "state": state, "queued": trig})
        return out

    def loop_tap(self, track, row, state, source=None):
        """One button, like a loop pedal: empty -> record (pointing the lane at `source` first), recording -> close the loop
        and play it, playing -> stop, stopped -> play. Live's launch quantize decides where each step lands."""
        with self.lock:
            c = self._c()
            if state == "empty":
                if source: c.set_input_from_track(track, source)
                c.set_track_arm(track, True); c.fire_slot(track, row)
            elif state == "playing": c.stop_slot(track, row)
            else: c.fire_slot(track, row)         # recording (ends it, plays) or stopped (plays again)

    def loop_clear(self, track, row):
        with self.lock:
            c = self._c()
            c.stop_slot(track, row); c.delete_clip(track, row)


_link, _link_lock = None, threading.Lock()


def link():
    global _link
    with _link_lock:
        if _link is None: _link = LiveLink()
        return _link


def reset():
    """Drop the process-wide link (tests; or after changing LLS_OSC_* ports)."""
    global _link
    with _link_lock:
        if _link is not None: _link.close()
        _link = None
