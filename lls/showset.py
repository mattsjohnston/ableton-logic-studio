"""Merge several songs' built sets (lls.build.build) into ONE Live set: a whole show, or a block of a show.

Each song keeps its own scenes (sections + its STOP scene), stacked in show order, so moving to the next song is a scene
launch, not a file load. Per song: its tracks are copied with their clips placed in that song's scene rows (other rows
are empty stop slots, so launching another song's scene stops them). Shared things are merged so nothing doubles:
  - "Click" and "Cues": one track each, holding every song's clips (each song's own click/cue audio at its tempo)
  - live audio inputs ("Vocal (live: X)", "Guitar (live: X)", ...): one track per name (one mic must not be heard twice)
  - loop lanes ("Loop 1 · X", lls.loops): one set per player for the whole show, with ONE shared "LOOPS" scene after the last
    song. Stop buttons only in each song's STOP row (and the LOOPS slot, which Live needs one to record into), so a loop
    plays through the sections and ends with the song's STOP
  - live MIDI tracks (keys, drums; monitoring In or Auto+armed): Auto + armed, with an empty "(other song)" clip in every
    row outside its song, so a keyboard only plays the current song's sound (same placeholder trick lls.build uses for
    sound switching). Until the first scene is launched after loading, every armed track hears its input: start with Go.
Scene tempo comes from each song; scene time signature too when the songs' meters differ (TimeSignatureId encoding
(numerator - 1) + 99 * log2(denominator): 4/4 = 201 as Live saves it; other meters UNVERIFIED in Live).
Samples move to Samples/<NN Title>/ and every project-relative FileRef is rewritten. IDs follow docs/02-spike-als.md:
appended tracks get fresh global IDs from one counter, track IDs are renumbered, scene IDs are 0..n-1.
"""
import copy, gzip, math, os, shutil, xml.etree.ElementTree as ET

from . import als, loops as LP

PLACEHOLDER_COLOR = 58
MERGE_BY_NAME = ("Click", "Cues")
LIVE_AUDIO_PREFIXES = ("Vocal (live:", "Guitar (live:", "Bass (live:")


def scene_names(als_path):
    root = ET.fromstring(gzip.open(als_path).read())
    return [s.find("Name").get("Value") for s in root.find("LiveSet/Scenes")]


def _ts_id(ts):
    return (int(ts[0]) - 1) + 99 * int(round(math.log2(int(ts[1]))))


def _name(t): return t.find("Name/EffectiveName").get("Value")


def _rename(t, n):
    als.setv(t, "Name/EffectiveName", n); als.setv(t, "Name/UserName", n)


def _monitor(t):
    ms = t.find("DeviceChain/MainSequencer")
    return int(ms.find("MonitoringEnum").get("Value")), ms.find("Recorder/IsArmed").get("Value") == "true"


def _restack_slots(t, total, offset, keep=None):
    """Grow every non-empty ClipSlotList of t to `total` slots, its own slots (the first `keep`, default all) moved to
    [offset, offset + len)."""
    for csl in t.iter("ClipSlotList"):
        if not len(csl): continue
        own = list(csl)[:keep]
        proto = copy.deepcopy(own[0]); als.clear(proto.find("ClipSlot/Value"))
        hs = proto.find("HasStop")
        if hs is not None: hs.set("Value", "true")
        als.clear(csl)
        for i in range(total):
            s = own[i - offset] if offset <= i < offset + len(own) else copy.deepcopy(proto)
            s.set("Id", str(i)); csl.append(s)


def _main_slots(t): return t.find("DeviceChain/MainSequencer/ClipSlotList")


def _fix_sends(t, n_returns, proto_holder):
    sends = t.find("DeviceChain/Mixer/Sends")
    if sends is None: return
    hs = list(sends)
    for h in hs[n_returns:]: sends.remove(h)
    for k in range(len(hs), n_returns):
        h = copy.deepcopy(proto_holder if proto_holder is not None else hs[-1])
        mn = h.find("Send/MidiControllerRange/Min")
        if mn is not None: h.find("Send/Manual").set("Value", mn.get("Value"))
        h.set("Id", str(k)); sends.append(h)


def _rewrite_filerefs(root, old_proj, new_proj, sub):
    """Project-relative sample refs: Samples/x -> Samples/<sub>/x, absolute path to the merged project."""
    for fr in root.iter("FileRef"):
        rp, rt = fr.find("RelativePath"), fr.find("RelativePathType")
        if rp is None or rt is None or rt.get("Value") != "1": continue
        rel = rp.get("Value") or ""
        if not rel.startswith("Samples/"): continue
        new_rel = "Samples/" + sub + "/" + rel[len("Samples/"):]
        rp.set("Value", new_rel)
        p = fr.find("Path")
        if p is not None: p.set("Value", os.path.join(new_proj, new_rel))


def merge(songs, out_als, protos=None):
    """songs: [{"als": built .als (its project folder is consumed), "label": "01 Title", "title", "song": song.json dict}]
    in show order. Writes out_als (its folder becomes the project). Returns {"scenes": [...], "songs": [{"first_scene",
    "n_sections"}], "notes": [...]}."""
    if not songs: raise ValueError("nothing to merge")
    proj = os.path.dirname(os.path.abspath(out_als))
    os.makedirs(os.path.join(proj, "Samples"), exist_ok=True)
    P = protos or als.Protos()
    total = sum(len(s["song"]["sections"]) + 1 for s in songs)
    loops_row = total if any(LP.enabled(s["song"]) for s in songs) else None   # the one LOOPS scene, after the last song
    if loops_row is not None: total += 1
    meters = {tuple(s["song"].get("time_signature") or (4, 4)) for s in songs}

    roots = []
    for s in songs:
        old_proj = os.path.dirname(os.path.abspath(s["als"]))
        r = als.load_gz(s["als"])
        src = os.path.join(old_proj, "Samples")
        if os.path.isdir(src): shutil.move(src, os.path.join(proj, "Samples", s["label"]))
        _rewrite_filerefs(r, old_proj, proj, s["label"])
        roots.append(r)

    own = [(list(r.find("LiveSet/Scenes")), [x for x in r.find("LiveSet/Tracks") if x.tag in ("AudioTrack", "MidiTrack")])
           for r in roots]                       # snapshot before the base set's lists are cleared
    base = roots[0]; ls = base.find("LiveSet")
    tracks = ls.find("Tracks")
    returns = [t for t in tracks if t.tag == "ReturnTrack"]
    for t in list(tracks):
        if t.tag != "ReturnTrack": tracks.remove(t)
    n_returns = len(returns)
    proto_holder = None
    ids = als.Ids(base)

    out_tracks, by_name, notes = [], {}, []
    scenes_el = ls.find("Scenes"); als.clear(scenes_el)
    info, offset, lanes, loops_scene = [], 0, {}, None
    for k, (s, (own_scenes, own_tracks)) in enumerate(zip(songs, own)):
        nn, title = s["label"][:2], s["title"]
        n_sec = len(s["song"]["sections"])
        rows = range(offset, offset + n_sec + 1)
        ts = s["song"].get("time_signature") or [4, 4]
        # scenes
        for j, sc in enumerate(own_scenes):
            sc = copy.deepcopy(sc)
            nm = sc.find("Name").get("Value")
            if nm == LP.SCENE:
                if loops_scene is None: loops_scene = sc
                continue
            if nm == "STOP": nm = f"{nn} ■ STOP · end of {title}"
            elif j == 0: nm = f"{nn} {title} ▸ {nm}"
            else: nm = f"{nn} · {nm}"
            als.setv(sc, "Name", nm)
            if len(meters) > 1 and j < n_sec:
                als.setv(sc, "TimeSignatureId", _ts_id(ts)); als.setv(sc, "IsTimeSignatureEnabled", True)
            scenes_el.append(sc)
        # tracks
        for t in own_tracks:
            if proto_holder is None and t.find("DeviceChain/Mixer/Sends") is not None and len(t.find("DeviceChain/Mixer/Sends")):
                proto_holder = copy.deepcopy(t.find("DeviceChain/Mixer/Sends")[0])
            name = _name(t)
            mon, armed = _monitor(t)
            if t.tag == "AudioTrack" and LP.is_lane(name):   # loop lane: shared by name, slots are built after the last song
                if name in by_name: continue
                _fix_sends(t, n_returns, proto_holder)
                ids.renumber(t)
                lanes[name] = by_name[name] = t
                continue
            if name in MERGE_BY_NAME and name in by_name:
                dst = _main_slots(by_name[name])
                for j, slot in enumerate(list(_main_slots(t))[:n_sec + 1]):
                    for clip in list(slot.find("ClipSlot/Value")):
                        dst[offset + j].find("ClipSlot/Value").append(clip)
                continue
            if t.tag == "AudioTrack" and name.startswith(LIVE_AUDIO_PREFIXES) and mon == als.MONITOR_IN:
                if name in by_name: continue
                live_audio = True
            else:
                live_audio = False
            _restack_slots(t, total, offset, n_sec + 1)
            _fix_sends(t, n_returns, proto_holder)
            ids.renumber(t)
            if t.tag == "MidiTrack" and (mon == als.MONITOR_IN or armed):
                als.set_monitoring(t, als.MONITOR_AUTO, armed=True)
                slots = _main_slots(t)
                for i in range(total):
                    if i in rows: continue
                    slots[i].find("ClipSlot/Value").append(
                        als.midi_clip(P.midi_clip, [], "(other song)", PLACEHOLDER_COLOR, 4))
                ids.renumber(t)
            if name not in MERGE_BY_NAME and not live_audio: _rename(t, f"{nn} {name}")
            if name in MERGE_BY_NAME or live_audio: by_name[name] = t
            out_tracks.append(t)
        info.append({"first_scene": offset, "n_sections": n_sec})
        offset += n_sec + 1

    # the LOOPS scene (one, after the last song) and the lanes' slots: a stop button only on each song's STOP row
    if loops_row is not None and loops_scene is not None:
        als.setv(loops_scene, "Name", LP.SCENE); scenes_el.append(loops_scene)
    stops = {i["first_scene"] + i["n_sections"] for i in info} | ({loops_row} if loops_row is not None else set())
    for t in lanes.values(): als.fill_slots(t, total, {}, stop_rows=stops)
    out_tracks += list(lanes.values())

    # order: live inputs first (as lls.build does), then songs' tracks in show order, loop lanes, Click/Cues last
    first = [t for t in out_tracks if _name(t).startswith(LIVE_AUDIO_PREFIXES)]
    last = [t for t in out_tracks if _name(t) in MERGE_BY_NAME]
    laned = list(lanes.values())
    mid = [t for t in out_tracks if t not in first and t not in last and t not in laned]
    last = laned + last
    tid = max([int(t.get("Id")) for t in returns] + [0]) + 1
    for i, t in enumerate(first + mid + last):
        t.set("Id", str(tid + i)); tracks.insert(i, t)
    for t in returns: als.fill_slots(t, total, {})
    for i, sc in enumerate(scenes_el): sc.set("Id", str(i))
    als.setv(ls, "NextPointeeId", ids.next + 100)
    bad = als.validate(base)
    if bad: raise RuntimeError(f"invalid merged set: {bad[:5]}")
    als.write(base, out_als)
    n_live = sum(1 for t in mid if t.tag == "MidiTrack" and _monitor(t)[1])
    if n_live: notes.append(f"{n_live} live MIDI tracks are armed with '(other song)' clips: each plays only in its own song")
    return {"scenes": [s.find("Name").get("Value") for s in scenes_el], "songs": info, "notes": notes}
