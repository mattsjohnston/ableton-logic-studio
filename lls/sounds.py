"""Sound alternates: extra instruments a player can flip between on a live keys part, during the show.

A live keys part plays through one Analog Lab preset (part["instrument"]). A part may also list `alternates`, other
Analog Lab states the player can switch to:

    "alternates": [{"preset": "Desynk", "state": "instruments/lead-line-synth.alt1.aupreset"}, ...]   (at most MAX_ALTS)

How it works in Live (the show needs none of our code once the set is loaded, except to flip):
  - lls.build clones the part's track once per alternate: same MIDI input, same clips and placeholder clips, but a different
    Analog Lab state, named "<main track name> ~<k> <preset>" and MUTED. So several Analog Lab instances load, the CPU price
    of a prepared alternate.
  - Exactly one variant of a part is unmuted. Flipping = mute the others, unmute the chosen one (AbletonOSC track mute, the
    same call the Stage Deck pads use), so it takes effect on the next note. Live's own mute buttons do the same by hand.
  - Where a part's sound matters elsewhere (the loop lanes record "Audio From" a track), the unmuted variant is the source.
Pure naming and planning here, so lls.build, lls.live_engine, lls.loops and the server agree (tests keep them in step).
"""
import glob, hashlib, json, os, re, shutil
from collections import Counter

MAX_ALTS = 3
ALT_SEP = " ~"
KEYS_T = {"live-midi", "live-looped"}
_ALT_RE = re.compile(r"^(?P<base>.*)" + re.escape(ALT_SEP) + r"(?P<k>\d+) (?P<preset>.*)$")


def alternates(part, song_dir=None):
    """The usable alternates of a part: Analog Lab parts only, well-formed entries, at most MAX_ALTS. With song_dir, only those
    whose state file exists (the builder skips the others, so every module counts the same tracks)."""
    if (part.get("instrument") or {}).get("type") != "analoglab": return []
    out = []
    for a in part.get("alternates") or []:
        if isinstance(a, dict) and isinstance(a.get("state"), str) and a["state"] and isinstance(a.get("preset"), str):
            if song_dir is None or os.path.isfile(os.path.join(song_dir, a["state"])): out.append(a)
    return out[:MAX_ALTS]


def alt_name(base, k, preset):
    """Track name of alternate k (1-based) of the track named `base`."""
    return f"{base}{ALT_SEP}{k} {preset}"


def split_name(name):
    """(main track name, k): k = 0 for a main track, else the alternate's number."""
    m = _ALT_RE.match(name or "")
    return (m.group("base"), int(m.group("k"))) if m else (name, 0)


def groups(song, band, res):
    """Live keys parts that have alternates: {part id: {"who", "part", "names": [main, alt1, ...], "labels": [preset, ...],
    "live": [section indexes it is live in]}}. Track names follow lls.build ("<performer name> · <part name>")."""
    secs = song["sections"]
    out = {}
    for part in song["parts"]:
        alts = alternates(part, song.get("_dir"))
        if not alts or part.get("kind") == "audio": continue
        per = res[part["id"]]
        L = [i for i, s in enumerate(secs) if per[s["id"]]["treatment"] in KEYS_T]
        if not L: continue
        (who, _), _ = Counter((per[secs[i]["id"]]["performer"], per[secs[i]["id"]]["rig"]) for i in L).most_common(1)[0]
        if not who: continue
        pn = next((q.get("name") for q in band.get("performers", []) if q["id"] == who), None) or who
        main = f"{pn} · {part['name']}"
        out[part["id"]] = {"who": who, "part": part["name"], "names": [main] + [alt_name(main, k, a["preset"]) for k, a in enumerate(alts, 1)],
                           "labels": [(part.get("instrument") or {}).get("preset") or "main"] + [a["preset"] for a in alts], "live": L}
    return out


def pick_active(mutes, remembered=0):
    """Which variant sounds, from the variants' mute flags (None = track missing from the set). One unmuted -> that one.
    All muted (the whole part is muted, e.g. by a Backing pad) -> the one chosen last. Several unmuted -> the first."""
    open_ = [k for k, m in enumerate(mutes) if m is False]
    if open_: return open_[0]
    n = len(mutes)
    return remembered if isinstance(remembered, int) and 0 <= remembered < n else 0


# ---------- the pool of sounds a song can borrow ----------

def _state_path(song_dir, part):
    s = (part.get("instrument") or {}).get("state")
    p = os.path.join(song_dir, s) if isinstance(s, str) else None
    return p if p and os.path.isfile(p) else None


def pool(songs_root):
    """Every Analog Lab sound in any song of the repo: [{"preset", "song", "slug", "part", "part_id",
    "state": absolute path, "key": hash}] with one entry per distinct state. Real Logic-derived states, so they load in Live."""
    seen, out = set(), []
    for sp in sorted(glob.glob(os.path.join(songs_root, "*", "song.json"))):
        try:
            with open(sp) as f: song = json.load(f)
        except (OSError, ValueError): continue
        d = os.path.dirname(sp)
        for part in song.get("parts") or []:
            if (part.get("instrument") or {}).get("type") != "analoglab": continue
            p = _state_path(d, part)
            if not p: continue
            with open(p, "rb") as f: key = hashlib.sha1(f.read()).hexdigest()[:12]
            if key in seen: continue
            seen.add(key)
            out.append({"preset": part["instrument"].get("preset") or part["name"], "song": song.get("title") or os.path.basename(d),
                        "slug": os.path.basename(d), "part": part["name"], "part_id": part["id"], "state": p, "key": key})
    return out


def copy_state(song_dir, part_id, src_state):
    """Copy a pool state into this song as the part's next alternate file; returns the relative path ("instruments/...")."""
    inst = os.path.join(song_dir, "instruments"); os.makedirs(inst, exist_ok=True)
    k = 1
    while os.path.exists(os.path.join(inst, f"{part_id}.alt{k}.aupreset")): k += 1
    shutil.copy2(src_state, os.path.join(inst, f"{part_id}.alt{k}.aupreset"))
    return f"instruments/{part_id}.alt{k}.aupreset"
