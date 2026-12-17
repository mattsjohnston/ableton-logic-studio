"""Show mode: drive a gig from a phone/iPad (the "Show" page, /show) through the running UI server.

The stage show still lives in Live: scenes = sections, the STOP scene, launch quantize 1 bar. This only adds a remote:
the setlist, where you are, and one context-aware "Go" button (AbleSet calls theirs Go too):
  playing                 -> launch the next section (after the last section: the STOP scene)
  stopped, song finished  -> open the next song's set in Live
  stopped, otherwise      -> start the song (or the section it was stopped in)
If the UI server dies mid-show, Live keeps playing; its own scene launch buttons still work.

Pure helpers here (tested without Live); the HTTP side is in lls.ui.server (/api/show/*).
Remote access (phones on the band's Wi-Fi) is a second listener on the LAN with a per-Mac key: see remote_config().
"""
import json, math, os, secrets, socket, subprocess

REMOTE_PORT = 8770


class Tracker:
    """Remembers what played last per loaded set, so Go knows 'song finished' from 'stopped mid-song'."""
    def __init__(self):
        self.key = None            # (slug, lineup) of the set the state belongs to
        self.last_scene = None     # last scene seen playing (section index)
        self.ended = False         # the song played through to its end, or STOP was fired

    def observe(self, key, n_sections, playing, scene):
        if key != self.key:
            self.key, self.last_scene, self.ended = key, None, False
        if playing and scene is not None and 0 <= scene < n_sections:
            self.last_scene = scene
            self.ended = False
        elif not playing or scene is None:
            # nothing playing on the Click track: finished if the last thing playing was the final section
            if self.last_scene is not None and self.last_scene >= n_sections - 1: self.ended = True

    def fired(self, scene, n_sections):
        if scene >= n_sections: self.ended = True          # the STOP scene
        else: self.ended = False


def go_action(n_sections, playing, scene, fired, tracker, has_next):
    """-> ("fire", scene_index) | ("open_next", None) | ("none", reason). Scene n_sections is STOP."""
    if n_sections <= 0: return ("none", "no sections")
    if playing and scene is not None:
        base = fired if (fired is not None and fired != scene and 0 <= fired <= n_sections) else scene
        return ("fire", min(base + 1, n_sections))
    if tracker.ended:
        return ("open_next", None) if has_next else ("none", "end of the setlist")
    start = tracker.last_scene if tracker.last_scene is not None else 0
    return ("fire", start)


def section_rows(song, plan=None, people=None):
    """Sections for the Show page: name, bars, beats, cue text, vamp, and who plays what live (if a plan is given)."""
    ts = song.get("time_signature") or [4, 4]
    bpb = ts[0] * 4 / ts[1]
    live_t = ("live-vocal", "live-midi", "live-looped", "live-drums", "live-guitar")
    rows = []
    for i, s in enumerate(song["sections"]):
        who = {}
        if plan is not None:
            for p in song["parts"]:
                r = (plan.get(p["id"]) or {}).get(s["id"]) or {}
                if (r.get("treatment") or p.get("default_treatment")) in live_t:
                    name = (people or {}).get(r.get("performer"), r.get("performer")) or "?"
                    who.setdefault(name, []).append(p["name"])
        rows.append({"i": i, "id": s["id"], "name": s["name"], "bar": int(s["start"] // bpb) + 1,
                     "beats": s["end"] - s["start"], "bars": round((s["end"] - s["start"]) / bpb, 2),
                     "cue": s.get("cue") or s.get("cue_text") or "", "vamp": bool(s.get("vamp")),
                     "who": [{"who": w, "parts": ps} for w, ps in who.items()]})
    return rows, bpb


def bars_left(offset, section_beats, bpb):
    if offset is None or not section_beats: return None
    return max(0, math.ceil((section_beats - offset) / bpb - 1e-6))


# ---- remote access (phones on the LAN) ----

def remote_config(path):
    """{key, on} kept in out/show-remote.json (out/ is gitignored, so the key never reaches the repo)."""
    try:
        with open(path) as f: c = json.load(f)
        if isinstance(c.get("key"), str) and len(c["key"]) >= 8: return {"key": c["key"], "on": bool(c.get("on"))}
    except (OSError, ValueError):
        pass
    c = {"key": secrets.token_urlsafe(9), "on": False}
    save_remote_config(path, c)
    return c


def save_remote_config(path, c):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(c, f)
    os.chmod(tmp, 0o600); os.replace(tmp, path)


def lan_addresses():
    """[('name.local', ...), ('192.168.x.y', ...)]: ways a phone on the same network can reach this Mac."""
    out = []
    try:
        n = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2).stdout.strip()
        if n: out.append(n + ".local")
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))          # no packet is sent; just picks the LAN interface
        ip = s.getsockname()[0]; s.close()
        if not ip.startswith("127."): out.append(ip)
    except OSError:
        pass
    for exe in ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):   # reachable from anywhere on the tailnet
        try:
            t = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=2).stdout.split()
            if t: out.append(t[0]); break
        except (OSError, subprocess.SubprocessError):
            continue
    return out
