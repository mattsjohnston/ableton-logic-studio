"""Stage Deck: the per-musician performance screen (/stage). Pure helpers, tested without Live.

What it adds on top of Show mode (lls.show):
  chords_for(song, read_notes)   chord changes for the chord widget: song.json "chords" if the song has them
                                 (e.g. typed in or exported from Logic's chord track), else detected from the MIDI
  stage_song(...)                everything the screen draws for one song, in one cached payload
  load_layouts / save_layouts    per-performer views (widget grids), kept in stage.json (shared through git)
The live position still comes from /api/show/state (AbletonOSC); the screen computes beats/bars/cues locally
between polls, so Wi-Fi jitter doesn't move a cue.
"""
import json, os

NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
# chord quality: (suffix, pitch classes above the root). Earlier entries win ties.
QUALITIES = [("", (0, 4, 7)), ("m", (0, 3, 7)), ("7", (0, 4, 7, 10)), ("maj7", (0, 4, 7, 11)), ("m7", (0, 3, 7, 10)),
             ("sus4", (0, 5, 7)), ("sus2", (0, 2, 7)), ("dim", (0, 3, 6)), ("m7b5", (0, 3, 6, 10)), ("6", (0, 4, 7, 9)),
             ("m6", (0, 3, 7, 9)), ("add9", (0, 2, 4, 7)), ("9", (0, 2, 4, 7, 10)), ("m9", (0, 2, 3, 7, 10)),
             ("maj9", (0, 2, 4, 7, 11)), ("aug", (0, 4, 8)), ("5", (0, 7))]
HARMONIC = ("pad", "keys", "bass", "chords", "piano", "synth", "organ", "guitar")


def chord_name(root, suffix, bass=None):
    n = NAMES[root % 12] + suffix
    if bass is not None and bass % 12 != root % 12: n += "/" + NAMES[bass % 12]
    return n


def chord_notes(name):
    """'Em7' -> ['E','G','B','D'] (plain names; used for the chord widget's note line)."""
    import re
    m = re.match(r"^([A-G][b#]?)(.*?)(?:/([A-G][b#]?))?$", name or "")
    if not m: return []
    root = _pc(m.group(1))
    if root is None: return []
    q = dict(QUALITIES).get(m.group(2))
    if q is None: return []
    return [NAMES[(root + i) % 12] for i in q]


def _pc(n):
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}.get(n[:1])
    if base is None: return None
    return (base + (1 if n[1:] == "#" else -1 if n[1:] == "b" else 0)) % 12


def detect_chord(weights, bass_pc=None):
    """weights: 12 floats (pitch-class weight, beats). -> chord name, or None if there is too little to say."""
    tot = sum(weights)
    if tot <= 0: return None
    best, best_s = None, 0.0
    for root in range(12):
        for suf, ivs in QUALITIES:
            ins = sum(weights[(root + i) % 12] for i in ivs)
            have = sum(1 for i in ivs if weights[(root + i) % 12] > 0)
            s = ins - 0.8 * (tot - ins) + 0.25 * weights[root] * (1.5 if bass_pc == root else 1) + (0.4 if bass_pc == root else 0)
            s -= 0.15 * (len(ivs) - have) * tot
            s -= 0.02 * len(ivs)                      # prefer the simpler chord on a tie
            if s > best_s: best, best_s = (root, suf), s
    if best is None or best_s < 0.35 * tot: return None
    return chord_name(best[0], best[1], bass_pc if bass_pc is not None and bass_pc != best[0] else None)


def detect_chords(notes_by_part, length_beats, bpb, step=None):
    """Chord changes from MIDI. notes_by_part: {part id: [[pitch, start, dur, vel], ...]} (harmonic parts only).
    Looks at one window per half bar; consecutive equal windows merge. -> [{"b": beat, "name": "Em7"}]."""
    step = step or max(bpb / 2, 1)
    out, last = [], None
    n_win = int(length_beats // step) + 1
    allnotes = [n for ns in notes_by_part.values() for n in ns]
    for w in range(n_win):
        t0, t1 = w * step, (w + 1) * step
        wt, low = [0.0] * 12, None
        for p, s, d, *_ in allnotes:
            e = s + max(d, 0.05)
            ov = min(e, t1) - max(s, t0)
            if ov <= 0: continue
            wt[int(p) % 12] += ov
            if low is None or p < low[0]: low = (p, int(p) % 12)
        name = detect_chord(wt, low[1] if low else None)
        if name is None: name = last                  # nothing sounding: the chord rings on
        if name and name != last:
            out.append({"b": round(t0, 3), "name": name}); last = name
    return out


def chords_for(song, read_notes):
    """song.json "chords" ([{b, name}] or [[beat, name]]) when present, else detected. read_notes(part) -> [[p, s, d, v]]."""
    given = song.get("chords")
    if isinstance(given, list) and given:
        out = []
        for c in given:
            if isinstance(c, dict) and "name" in c and ("b" in c or "beat" in c):
                out.append({"b": float(c.get("b", c.get("beat"))), "name": str(c["name"])})
            elif isinstance(c, (list, tuple)) and len(c) >= 2:
                out.append({"b": float(c[0]), "name": str(c[1])})
        out.sort(key=lambda c: c["b"])
        if out: return out, "song"
    ts = song.get("time_signature") or [4, 4]
    bpb = ts[0] * 4 / ts[1]
    length = song.get("length_beats") or max([s["end"] for s in song["sections"]] + [bpb])
    nb = {}
    for p in song["parts"]:
        if p.get("kind") != "midi" or not p.get("midi"): continue
        if p.get("role_hint") not in HARMONIC and (p.get("instrument") or {}).get("type") != "analoglab": continue
        if p.get("role_hint") in ("drums", "fx", "vocal"): continue
        ns = read_notes(p)
        if ns: nb[p["id"]] = ns
    return (detect_chords(nb, length, bpb), "midi") if nb else ([], "none")


def chord_label(chords, beat):
    """index of the chord sounding at beat (or -1)."""
    idx = -1
    for i, c in enumerate(chords):
        if c["b"] <= beat + 1e-6: idx = i
        else: break
    return idx


# ---------- layouts (stage.json at the repo root, so both Macs share the views) ----------

def load_layouts(path):
    try:
        with open(path) as f: d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("performers"), dict): return d
    except (OSError, ValueError):
        pass
    return {"schema": 1, "performers": {}}


def check_layouts(d):
    """Shape check for PUT /api/stage/layouts; raises ValueError. Cheap and strict: this lands in a git-tracked file."""
    if not isinstance(d, dict) or not isinstance(d.get("performers"), dict): raise ValueError("performers must be an object")
    if len(json.dumps(d)) > 400_000: raise ValueError("layout file too large")
    for who, p in d["performers"].items():
        if not isinstance(who, str) or not isinstance(p, dict): raise ValueError("bad performer entry")
        views = p.get("views", [])
        if not isinstance(views, list) or len(views) > 24: raise ValueError("views must be a list (at most 24)")
        for v in views:
            if not isinstance(v, dict) or not isinstance(v.get("id"), str) or not isinstance(v.get("name"), str):
                raise ValueError("a view needs id and name")
            for key in ("wide", "narrow"):
                ws = v.get(key)
                if ws is None: continue
                if not isinstance(ws, list) or len(ws) > 40: raise ValueError(f"{key} must be a list of widgets (at most 40)")
                for w in ws:
                    if not isinstance(w, dict) or not isinstance(w.get("type"), str) or not isinstance(w.get("id"), str):
                        raise ValueError("a widget needs id and type")
                    for k in ("x", "y", "w", "h"):
                        if not isinstance(w.get(k), int) or isinstance(w.get(k), bool) or not 0 <= w[k] <= 60:
                            raise ValueError(f"widget {k} must be a whole number 0-60")
                    if not isinstance(w.get("opts", {}), dict): raise ValueError("widget opts must be an object")
    return d


def save_layouts(path, d):
    check_layouts(d)
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, indent=1, ensure_ascii=False); f.write("\n")
    os.replace(tmp, path)
