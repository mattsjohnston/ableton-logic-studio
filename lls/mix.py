"""Per-part levels: the mixer volume each part's track gets in the built Live set (and the browser preview).

song.json: part["gain_db"] (optional number). It is RELATIVE to how the set is built: 0 = as built (audio tracks at 0 dB, instrument
tracks at the template's -4 dB), so existing balances don't move. Live's mixer Volume/Manual in the .als is linear gain (1.0 = 0 dB,
range 0.000316 .. 1.995), so the build multiplies the track's default by 10^(dB/20).

Two ways a change reaches Live (the app's rule): always saved to the project, so the next Build has it; and, when the set is
already open in Live, pushed over OSC right away (LiveLink.set_levels). AbletonOSC's track volume is Live's fader position, not
linear gain: 0.85 = 0 dB and 1.0 = +6 dB, with 0.025 per dB in between (checked against the built values: 1.0 -> 0.85,
0.631 (-4 dB) -> 0.75). Below about -20 dB the real curve bends; api_to_db / db_to_api approximate it.

A track takes its part's level only when that part owns the track alone. Shared tracks (the live-input track a vocal group
plays through, the drum group) keep Live's default, because one part's fader can't speak for several.
"""
from __future__ import annotations

import math

MIN_DB, MAX_DB = -60.0, 6.0


def db_to_gain(db: float) -> float:
    return 10 ** (db / 20)


API_UNITY, API_PER_DB, API_KNEE = 0.85, 0.025, 0.35   # fader position of 0 dB, fader units per dB, and where the straight part ends (-20 dB)


def api_to_db(v: float) -> float:
    """Live fader position (0..1) -> dB."""
    if v >= API_KNEE: return (v - API_UNITY) / API_PER_DB
    return -20.0 - (API_KNEE - max(v, 0.0)) / API_KNEE * 40.0


def db_to_api(db: float) -> float:
    if db >= -20.0: return max(0.0, min(1.0, API_UNITY + API_PER_DB * db))
    return max(0.0, API_KNEE * (1.0 - (-20.0 - db) / 40.0))


def part_db(part: dict) -> float:
    v = part.get("gain_db")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): return 0.0
    return max(MIN_DB, min(MAX_DB, float(v)))


def track_levels(song: dict, by_part: dict) -> dict:
    """{track name: dB} for the tracks a single part owns (by_part: part id -> track names, from live_engine.expected_tracks)."""
    owners: dict = {}
    for p in song.get("parts", []):
        for n in by_part.get(p["id"], []):
            if "(live:" in n: continue            # shared live-input / drum-group tracks
            owners.setdefault(n, []).append(p)
    return {n: part_db(ps[0]) for n, ps in owners.items() if len(ps) == 1 and part_db(ps[0]) != 0.0}


def owned_tracks(song: dict, by_part: dict, pid: str) -> list:
    """Track names that part `pid` owns alone (the ones its level moves)."""
    mine = [n for n in by_part.get(pid, []) if "(live:" not in n]
    others = {n for p in song.get("parts", []) if p["id"] != pid for n in by_part.get(p["id"], [])}
    return [n for n in mine if n not in others]


def apply(tracks, levels: dict) -> list:
    """Multiply Volume/Manual of the XML tracks named in levels by their dB. Returns [(name, dB)] applied."""
    done = []
    for t in tracks:
        n = t.find("Name/EffectiveName")
        name = n.get("Value") if n is not None else None
        if name in levels:
            vol = t.find("DeviceChain/Mixer/Volume/Manual")
            if vol is None: continue
            vol.set("Value", f"{float(vol.get('Value')) * db_to_gain(levels[name]):.8g}")
            done.append((name, levels[name]))
    return done
