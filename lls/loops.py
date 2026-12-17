"""Loop lanes: a loop station built from Live clip slots, one or two lanes per player.

How it works in Live (the stage show needs none of our code once recorded):
  - A lane is an audio track, monitoring Off and armed, with one slot in the last scene row, "LOOPS". Firing that empty
    slot records (Live's global launch quantize, 1 bar, decides where it starts and stops); firing it again ends the
    recording and plays the loop; Live then repeats it. Stop / fire toggles it off and on. Deleting the clip clears it.
  - A track plays one clip at a time, so a second layer needs a second lane (audio clips can't be overdubbed in session).
  - Lane slots have NO stop button on the section rows, so launching a section scene leaves a loop running: it
    persists through the song, and the STOP scene at the end of the song stops it. (The LOOPS slot itself keeps one:
    verified in Live that an empty slot with no stop button can't be launched, so it could never record.)
  - The lane's input is "Audio From" the player's own sound (their instrument track or live input track, post FX). Which
    track that is changes per song (and per section on a shared keyboard), so the server points the lane at it just
    before recording (live_engine / ui.server) and the file only builds the lane with no input.
Pure naming and planning here, so lls.build, lls.showset and lls.live_engine agree (tests keep them in step).
"""
from collections import Counter

SCENE = "LOOPS"
DEFAULT_LANES = 2
MAX_LANES = 4
PREFIX = "Loop "
KEYS_T, VOX_T = {"live-midi", "live-looped"}, {"live-vocal", "live-guitar"}


def enabled(song):
    """Loop lanes are on unless a song says "options": {"loops": false}."""
    return (song.get("options") or {}).get("loops", True) is not False


def lane_count(band, who):
    """Lanes for one performer: performers[i].loops (0 = none), default 2."""
    p = next((q for q in band.get("performers", []) if q.get("id") == who), {})
    v = p.get("loops", DEFAULT_LANES)
    if isinstance(v, bool) or not isinstance(v, int): return DEFAULT_LANES
    return max(0, min(MAX_LANES, v))


def lane_name(band, who, k):
    p = next((q for q in band.get("performers", []) if q.get("id") == who), {})
    return f"{PREFIX}{k} · {p.get('name') or who}"


def is_lane(name):
    return name.startswith(PREFIX) and " · " in name


def stop_rows(n_sections):
    """Rows of a lane that carry a stop button: the STOP scene (index n_sections), which ends the loop, and the LOOPS row
    after it. Live ignores a click on an empty slot that has no stop button, so the LOOPS slot needs one to record into
    (nothing launches that scene). Section rows have none, so launching a section leaves the loop playing."""
    return {n_sections, n_sections + 1}


def lane_names(band, who_list):
    """Track names of every lane, performers in the order given."""
    return [lane_name(band, w, k) for w in who_list for k in range(1, lane_count(band, w) + 1)]


def sources(song, band, res):
    """Who has something to loop, and what sounds for them: {performer id: [(track name, [section indexes it is live in])]}.
    Names follow lls.build: a live keys part is "<performer name> · <part name>", a live vocal/bass/guitar rig is one input
    track "Vocal (live: <name>)". res is lineup.resolve(song, band, lineup)."""
    from . import lineup as LU
    secs = song["sections"]
    out, audio = {}, {}
    name_of = lambda who: next((q.get("name") for q in band.get("performers", []) if q["id"] == who), None) or who

    def live_rig(per, idx):
        return Counter((per[secs[i]["id"]]["performer"], per[secs[i]["id"]]["rig"]) for i in idx).most_common(1)[0][0]

    for part in song["parts"]:
        per = res[part["id"]]
        ts = [per[s["id"]]["treatment"] for s in secs]
        L = [i for i, t in enumerate(ts) if t in KEYS_T]
        V = [i for i, t in enumerate(ts) if t in VOX_T]
        if part["kind"] == "audio" or V:
            for i in V:
                who, rig_id = per[secs[i]["id"]]["performer"], per[secs[i]["id"]]["rig"]
                if not who: continue
                audio.setdefault((who, rig_id), set()).add(i)
            continue
        if L:
            who, _ = live_rig(per, L)
            if not who: continue
            inst = part.get("instrument") or {}
            n = part["name"] if inst.get("type") == "analoglab" else "⚠ " + part["name"]
            out.setdefault(who, []).append((f"{name_of(who)} · {n}", L))
    for (who, rig_id), idx in audio.items():
        rig = LU._rig(band, who, rig_id) or {}
        label = "Vocal" if rig.get("kind") == "vocal" else ("Bass" if rig.get("kind") == "bass" else "Guitar")
        out.setdefault(who, []).insert(0, (f"{label} (live: {name_of(who)})", sorted(idx)))
    return out


def source_for(srcs, section=None):
    """Pick the track to record from: the one live in `section` if any (a shared keyboard), else the one live most."""
    if not srcs: return None
    if section is not None:
        hit = [s for s in srcs if section in s[1]]
        if hit: return max(hit, key=lambda s: len(s[1]))[0]
    return max(srcs, key=lambda s: len(s[1]))[0]
