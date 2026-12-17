"""Local web UI for editing songs, lineups and the band, and building Live sets.

    python -m lls ui [--port 8765] [--root .]

Binds 127.0.0.1 only. Stdlib only (numpy is used for audio activity if it's installed).

API (all JSON):
  GET  /api/songs                         -> [{slug, title, tempo, sections, parts, lineups}]
  GET  /api/songs/<slug>                  -> song.json
  PUT  /api/songs/<slug>                  <- song.json  (shape-checked, atomic write, keeps song.json.bak)
  DELETE /api/songs/<slug>                -> {trashed: [paths], setlists: [slugs still listing it]}  moves songs/<slug>
                                             and samples/<slug>.logicx (our working copy) to ~/.Trash; built sets stay
  GET  /api/songs/<slug>/activity         -> per-part, per-bar activity (MIDI notes / audio stem level)
  POST /api/songs/<slug>/validate         <- {lineup_id, song?, band?} -> {issues: [...]}
  POST /api/songs/<slug>/suggest          <- {performers: [ids], song?, band?} -> {lineup: {...}}
  POST /api/songs/<slug>/build            <- {lineup_id} -> {als, report}
  GET  /api/band                          -> band.json
  PUT  /api/band                          <- band.json
  POST /api/open-in-live                  <- {als}  (opens a built set in Live; explicit click only)
  GET  /api/songs/<slug>/stem/<part|_mix>[?pcm16=1]  -> WAV with HTTP Range; pcm16 = 16-bit copy cached in stems/preview/
  GET  /api/songs/<slug>/midi/<part>      -> {notes: [[pitch, start_beat, dur_beats, vel], ...]}  (browser synth preview)
  GET  /api/songs/<slug>/cues.wav[?h=HASH]-> spoken section cues (lls.build.cues_wav), 16-bit mono, HTTP Range; cached as
                                             stems/preview/cues-<hash>.wav (hash: tempo, sections, voice settings). With ?h=
                                             it only serves an already-rendered file.
  POST /api/songs/<slug>/cues.wav         <- {song?} (unsaved edits) -> {hash, url, cues: [[section_id, start_s, end_s]]}
  POST /api/pick                          <- {kind: logicx|folder} -> {path} | {cancelled: true}  (native macOS dialog)
  POST /api/import                        <- {logicx?, slug, export_dir?} -> {job}  (APFS clone -> ingest -> link-stems)
  GET  /api/jobs/<id>?since=N             -> {state, step, lines (from N), next, result, error}
  GET  /api/setlists                      -> [{slug, name, songs}]
  GET|PUT|DELETE /api/setlists/<slug>     <-> setlists/<slug>.json
  POST /api/setlists/<slug>/build         -> {job}   (lls.setlist.build_setlist into out/setlists/)
  GET  /api/setlists/<slug>/running-order -> the built running-order.html
  POST /api/reveal                        <- {path}  (open -R; only paths under the root)
  GET  /api/doctor                        -> lls.doctor.report(): {ok, critical_missing, checks: [{id, label, ok, critical, detail, fix}]}
  POST /api/songs/<slug>/package          <- {reveal?} -> {job}; result {path, size, files}: songs/<slug> as a .llsong in
                                             ~/Downloads (lls.package.export), revealed in Finder when reveal is true
  POST /api/package/import                <- {path, slug?, force?} -> {job} | 409 {exists: true} when the song exists and
                                             force is false; result: lls.package.import_package (lineups kept)
  POST /api/pick  kind=llsong             native dialog for a .llsong file
Live engine (AbletonOSC, lls.live_engine; the OSC reply port is bound on first use, one process at a time):
  GET  /api/live/status?slug=&lineup=     -> {connected, tempo, playing, song_beat, scene, fired, offset, scenes, tracks,
                                              loaded: {slug, title, lineup} | null, song: {scenes_match, lineup_match,
                                              parts: {part: [Live track names]}}, error?}
  POST /api/live/open                     <- {slug, lineup_id, force?} builds if stale, opens in Live, waits (20 s) for the
                                              set to load -> {state: loaded | waiting, message, als, built}
  POST /api/live/fire                     <- {slug, section_id} | {scene_index}  (launches that scene)
  POST /api/live/loop                     <- {slug, section_id, on}  (on: launch it; Session clips loop by themselves)
  POST /api/live/stop                     -> stops all clips and the transport
  POST /api/live/mix                      <- {slug, lineup_id, solo: [part], mute: [part]} | {tracks: {name: {mute, solo}}}
                                              -> {tracks: [{index, name, parts, mute, solo}], unmapped: [part]}
Stage Deck (lls.stage; the /stage page: one screen per musician, widgets on a grid; reads /api/show/state for the position):
  GET  /api/stage/song?slug=&lineup=      -> {sections, parts (+ who plays them live), notes of live MIDI parts, chords (+ chord_src), wave, performers}
  GET  /api/stage/songs                   -> [{slug, title, lineups}]  (preview mode when Live is off)
  GET|PUT /api/stage/layouts              <-> stage.json (per-performer views; shape-checked, atomic)
  POST /api/stage/pad                     <- {slug, lineup, part, mute}  mutes/unmutes the Live tracks one part plays on
  GET  /api/stage/loops?slug=&lineup=&who=  -> {lanes: [{k, track, state, queued}], source}  the player's loop lanes in the open set
                                              (state: empty | recording | playing | stopped; queued = waiting for Live's quantize)
  POST /api/stage/loop                    <- {slug, lineup, who, k, action: "tap"|"clear", section?, song_index?}  one-button loop
                                              station on Live clip slots (lls.loops): tap = record / close+play / stop / play
  Also served on the LAN listener (with the key): /stage, /static/stage*, /static/fonts/*, /api/stage/*.
Show mode (lls.show; the /show page, for a phone or iPad on the music stand):
  GET  /api/show/state?setlist=           -> {setlists, setlist: {slug, name, built, songs: [{i, slug, title, lineup, notes,
                                              tempo, built}]}, live: {connected, playing, tempo, scene, fired}, loaded:
                                              {slug, title, lineup, index} | null, sections: [...], bpb, bars_left, ended,
                                              opening, remote (local requests only): {on, port, urls}}
  POST /api/show/go                       <- {setlist}  context-aware Go: next section / open next song / start the song
  POST /api/show/fire                     <- {scene}    launch a scene of the open set (scene = number of sections: STOP)
  POST /api/show/stop                     -> stops all clips
  POST /api/show/open                     <- {setlist, i, force?}  opens that song's built show set in Live (force: while playing)
  POST /api/show/remote                   <- {on} (local only) starts/stops the LAN listener for phones
  The LAN listener (port 8770, all interfaces) only serves the Show page and /api/show/*, and only with the per-Mac key
  from out/show-remote.json (?k= on the link, then a cookie). The main UI stays on 127.0.0.1.
validate/suggest/build need lls.lineup; without it they answer 501.
"""
import glob, hashlib, hmac, importlib, inspect, itertools, json, os, re, shutil, subprocess, sys, tempfile, threading, time, traceback, wave
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TREATMENTS = {"live-vocal", "backing-audio", "audio-loop", "midi-clip", "live-midi", "live-looped",
              "live-drums", "live-guitar", "click", "dropped"}
RIG_KINDS = {"keys", "drums", "guitar", "bass", "vocal", "grid"}
# The Live app for `open -a` comes from lls.liveapp.find_live() (Suite preferred, newest version; $LIVE_APP overrides).
MAX_BODY = 8 * 1024 * 1024
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json",
        ".woff2": "font/woff2", ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff"}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message); self.status = status; self.message = message


# ---------- shape checks (light: catch UI bugs before they hit disk) ----------

def _num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_song(s):
    if not isinstance(s, dict): raise ApiError(400, "song must be an object")
    for k, t in (("title", str), ("sections", list), ("parts", list)):
        if not isinstance(s.get(k), t): raise ApiError(400, f"song.{k} missing or not a {t.__name__}")
    if not _num(s.get("tempo")) or s["tempo"] <= 0: raise ApiError(400, "song.tempo must be a positive number")
    ids, prev_end = set(), None
    for i, sec in enumerate(s["sections"]):
        if not isinstance(sec, dict) or not isinstance(sec.get("id"), str) or not isinstance(sec.get("name"), str):
            raise ApiError(400, f"sections[{i}] needs string id and name")
        if not (_num(sec.get("start")) and _num(sec.get("end")) and sec["start"] < sec["end"]):
            raise ApiError(400, f"section {sec['id']}: start must be < end")
        if sec["id"] in ids: raise ApiError(400, f"duplicate section id {sec['id']}")
        if prev_end is not None and sec["start"] < prev_end - 1e-6:
            raise ApiError(400, f"section {sec['id']} overlaps the previous one")
        ids.add(sec["id"]); prev_end = sec["end"]
    pids = set()
    for i, p in enumerate(s["parts"]):
        if not isinstance(p, dict) or not isinstance(p.get("id"), str): raise ApiError(400, f"parts[{i}] needs a string id")
        if p["id"] in pids: raise ApiError(400, f"duplicate part id {p['id']}")
        if p.get("default_treatment") not in TREATMENTS:
            raise ApiError(400, f"part {p['id']}: unknown default_treatment {p.get('default_treatment')!r}")
        g = p.get("gain_db")
        if g is not None and (not _num(g) or not -60 <= g <= 6):
            raise ApiError(400, f"part {p['id']}: gain_db must be a number from -60 to 6 (dB)")
        pids.add(p["id"])
    lineups = s.get("lineups", {})
    if not isinstance(lineups, dict): raise ApiError(400, "song.lineups must be an object")
    for lid, lu in lineups.items():
        if not SLUG.match(lid) or not isinstance(lu, dict): raise ApiError(400, f"bad lineup {lid!r}")
        for pid, a in (lu.get("assignments") or {}).items():
            if not isinstance(a, dict): raise ApiError(400, f"lineup {lid}: assignment for {pid} must be an object")
            if a.get("treatment") is not None and a["treatment"] not in TREATMENTS:
                raise ApiError(400, f"lineup {lid}: {pid} has unknown treatment {a['treatment']!r}")
            for sid, t in (a.get("sections") or {}).items():
                if t not in TREATMENTS: raise ApiError(400, f"lineup {lid}: {pid}/{sid} unknown treatment {t!r}")


def check_band(b):
    if not isinstance(b, dict) or not isinstance(b.get("performers"), list): raise ApiError(400, "band needs a performers list")
    if not isinstance(b.get("interface", {}), dict): raise ApiError(400, "band.interface must be an object")
    pids, rids = set(), set()
    for p in b["performers"]:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not SLUG.match(p["id"]):
            raise ApiError(400, f"performer id must be a kebab-case slug: {p.get('id') if isinstance(p, dict) else p!r}")
        if p["id"] in pids: raise ApiError(400, f"duplicate performer id {p['id']}")
        pids.add(p["id"])
        for r in p.get("rigs", []):
            if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not SLUG.match(r["id"]):
                raise ApiError(400, f"{p['id']}: rig id must be a kebab-case slug")
            if r["id"] in rids: raise ApiError(400, f"duplicate rig id {r['id']}")
            if r.get("kind") not in RIG_KINDS: raise ApiError(400, f"rig {r['id']}: kind must be one of {sorted(RIG_KINDS)}")
            ch = r.get("midi_channel")
            if ch is not None and not (isinstance(ch, int) and 1 <= ch <= 16): raise ApiError(400, f"rig {r['id']}: midi_channel 1-16 or null")
            rids.add(r["id"])
            zs = r.get("zones")
            if zs is not None:
                if not isinstance(zs, list) or len(zs) > 8: raise ApiError(400, f"rig {r['id']}: zones must be a list of at most 8")
                zids = set()
                for z in zs:
                    if not isinstance(z, dict) or not isinstance(z.get("id"), str) or not SLUG.match(z["id"]):
                        raise ApiError(400, f"rig {r['id']}: each zone needs a kebab-case id")
                    if z["id"] in zids: raise ApiError(400, f"rig {r['id']}: duplicate zone id {z['id']}")
                    zids.add(z["id"])
                    lo, hi = z.get("lo"), z.get("hi")
                    ok = lambda n: isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 127
                    if not (ok(lo) and ok(hi) and lo <= hi): raise ApiError(400, f"rig {r['id']}, zone {z['id']}: lo and hi must be notes 0-127 with lo <= hi")
        if "access" in p:
            from lls import access as AC
            try: AC.check_access(p["access"])
            except ValueError as e: raise ApiError(400, f"{p['id']}: {e}")


# ---------- files ----------

def read_json(path):
    with open(path, encoding="utf-8") as f: return json.load(f)


def write_json_atomic(path, data):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False); f.write("\n")
        if os.path.exists(path): shutil.copy2(path, path + ".bak")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp): os.unlink(tmp)
        raise


def lineup_module():
    try:
        return importlib.import_module("lls.lineup")
    except ModuleNotFoundError as e:
        if e.name in ("lls.lineup", "lls"): return None
        raise


def _jsonable(x):
    if isinstance(x, tuple): return [_jsonable(v) for v in x]
    if isinstance(x, list): return [_jsonable(v) for v in x]
    if isinstance(x, dict): return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (str, int, float, bool)) or x is None: return x
    return str(x)


# ---------- activity (what plays in each bar) ----------

_act_cache, _act_lock = {}, threading.Lock()
_stage_cache, _stage_lock = {}, threading.Lock()
_cover_cache = {}   # slug -> (mtime key, cover) for song cards


def _wav_levels(path, tempo, bpb, nbars):
    """Peak level per bar of a WAV file, or None if it can't be read."""
    try:
        with wave.open(path) as w:
            ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
    except (OSError, wave.Error, EOFError):
        return None
    try:
        import numpy as np
    except ImportError:
        np = None
    fpb = bpb * 60.0 / tempo * sr  # frames per bar
    out = []
    if np is not None and sw in (2, 3, 4):
        if sw == 3:
            b = np.frombuffer(raw, np.uint8)[: (len(raw) // 3) * 3].reshape(-1, 3).astype(np.int32)
            a = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16); a = np.where(a & 0x800000, a - 0x1000000, a) / 8388608.0
        else:
            a = np.frombuffer(raw, "<i2" if sw == 2 else "<i4") / (32768.0 if sw == 2 else 2147483648.0)
        a = np.abs(a[: (len(a) // ch) * ch].reshape(-1, ch)).max(axis=1)
        for i in range(nbars):
            seg = a[int(i * fpb):int((i + 1) * fpb)]
            out.append(float(seg.max()) if seg.size else 0.0)
        return out
    if sw != 2: return None
    import array
    a = array.array("h"); a.frombytes(raw[: (len(raw) // 2) * 2])
    step = max(1, ch * 64)  # stride sampling keeps the pure-Python path quick
    for i in range(nbars):
        lo, hi = int(i * fpb) * ch, int((i + 1) * fpb) * ch
        seg = a[lo:hi:step]
        out.append(max((abs(v) for v in seg), default=0) / 32768.0)
    return out


def song_activity(song_dir, song):
    tempo = song["tempo"]; ts = song.get("time_signature") or [4, 4]
    bpb = ts[0] * 4 / ts[1]
    length = song.get("length_beats") or max([s["end"] for s in song["sections"]] + [bpb])
    nbars = int(-(-length // bpb))
    parts = {}
    for p in song["parts"]:
        src, path = None, None
        if p.get("kind") == "midi" and p.get("midi"): src, path = "midi", os.path.join(song_dir, p["midi"])
        else:
            for k in ("stem", "raw_stem"):
                if p.get(k) and os.path.exists(os.path.join(song_dir, p[k])): src, path = "audio", os.path.join(song_dir, p[k]); break
        if not path or not os.path.exists(path):
            parts[p["id"]] = {"source": "unknown", "bars": None}; continue
        key = (path, os.path.getmtime(path), tempo, bpb, nbars)
        with _act_lock: hit = _act_cache.get(key)
        if hit is None:
            if src == "midi":
                cov = [0.0] * nbars
                try:
                    notes = read_json(path).get("notes", [])
                except (OSError, ValueError):
                    notes = []
                for n in notes:
                    st, du = float(n[1]), max(float(n[2]), 0.01)
                    b0, b1 = int(st // bpb), int((st + du - 1e-6) // bpb)
                    for b in range(max(b0, 0), min(b1, nbars - 1) + 1):
                        cov[b] += min(st + du, (b + 1) * bpb) - max(st, b * bpb)
                peak = max(cov) or 1.0
                hit = [round(c / peak, 3) if c > 0 else 0 for c in cov]
            else:
                lv = _wav_levels(path, tempo, bpb, nbars)
                if lv is None: hit = None
                else:
                    peak = max(lv) or 1.0
                    hit = [round(v / peak, 3) if v > 1e-4 else 0 for v in lv]
            with _act_lock: _act_cache[key] = hit
        parts[p["id"]] = {"source": src if hit is not None else "unknown", "bars": hit}
    return {"bars": nbars, "beats_per_bar": bpb, "parts": parts}


# ---------- background jobs (import, setlist build) ----------

class _ThreadStdout:
    """sys.stdout proxy: writes from a job thread go to that job's log, everything else to the real stdout."""
    def __init__(self, real): self.real, self.local = real, threading.local()
    def write(self, s):
        job = getattr(self.local, "job", None)
        if job is None: return self.real.write(s)
        job.feed(s); return len(s)
    def flush(self):
        if getattr(self.local, "job", None) is None: self.real.flush()
    def __getattr__(self, k): return getattr(self.real, k)


_router_lock = threading.Lock()


def _router():
    with _router_lock:
        if not isinstance(sys.stdout, _ThreadStdout): sys.stdout = _ThreadStdout(sys.stdout)
        return sys.stdout


class Job:
    _ids = itertools.count(1)

    def __init__(self, kind, key, fn):
        self.id, self.kind, self.key, self.fn = f"j{next(self._ids)}", kind, key, fn
        self.state, self.step, self.lines, self.result, self.error = "running", "", [], None, None
        self.started, self.ended, self._part, self._lock = time.time(), None, "", threading.Lock()

    def feed(self, s):
        with self._lock:
            buf = (self._part + s).replace("\r", "\n").split("\n")
            self._part = buf.pop()
            self.lines += [l for l in buf if l.strip()]

    def log(self, line): self.feed(line + "\n")

    def set_step(self, step): self.step = step; self.log(f"▸ {step}")

    def run(self):
        out = _router(); out.local.job = self
        try:
            self.result = self.fn(self); self.state = "done"
        except Exception as e:  # noqa: BLE001 — reported to the UI
            self.error = f"{type(e).__name__}: {e}"; self.state = "error"
            self.feed("".join(traceback.format_exception(e))[-4000:])
        finally:
            if self._part: self.feed("\n")
            out.local.job = None; self.ended = time.time()

    def view(self, since=0):
        with self._lock: lines = self.lines[since:]; n = len(self.lines)
        return {"id": self.id, "kind": self.kind, "key": self.key, "state": self.state, "step": self.step,
                "lines": lines, "next": n, "result": self.result if self.state == "done" else None, "error": self.error,
                "elapsed": round((self.ended or time.time()) - self.started, 1)}


class Jobs:
    def __init__(self): self.all, self.lock = {}, threading.Lock()

    def start(self, kind, key, fn):
        with self.lock:
            if any(j.key == key and j.state == "running" for j in self.all.values()):
                raise ApiError(409, f"a {kind} job for {key} is already running")
            j = Job(kind, key, fn); self.all[j.id] = j
        threading.Thread(target=j.run, daemon=True, name=f"lls-{j.id}").start()
        return j

    def get(self, jid):
        j = self.all.get(jid)
        if j is None: raise ApiError(404, f"no job {jid!r}")
        return j


# ---------- import (copy -> ingest -> link-stems) ----------

def clone_logicx(src, dst, log=print):
    """APFS clone of the .logicx package (cp -cR falls back to a plain copy off APFS). Only reads `src`."""
    if os.path.exists(dst): shutil.rmtree(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = subprocess.run(["cp", "-cR", src, dst], capture_output=True, text=True)
    if r.returncode != 0:
        log(f"cp -cR failed ({r.stderr.strip()}); copying instead")
        if os.path.exists(dst): shutil.rmtree(dst)
        shutil.copytree(src, dst, symlinks=True)


def _classify_link(what):
    if what == "full mix": return "mix"
    if "NEW part" in what: return "new"
    if what.startswith("⚠"): return "missing"
    return "matched"


def import_summary(song, link_report=None):
    parts = song.get("parts", [])
    return {"title": song.get("title"), "tempo": song.get("tempo"), "time_signature": song.get("time_signature"),
            "length_beats": song.get("length_beats"), "mix": song.get("mix"),
            "sections": [{"id": s["id"], "name": s["name"], "start": s["start"], "end": s["end"]} for s in song.get("sections", [])],
            "parts": [{"id": p["id"], "name": p.get("name", p["id"]), "kind": p.get("kind"),
                       "instrument": (p.get("instrument") or {}).get("type"), "preset": (p.get("instrument") or {}).get("preset"),
                       "default_treatment": p.get("default_treatment"), "stem": p.get("stem"), "raw_stem": p.get("raw_stem"),
                       "origin": p.get("origin")} for p in parts],
            "link": None if link_report is None else [{"file": f, "what": w, "status": _classify_link(w)} for f, w in link_report],
            "ignored_tracks": song.get("ignored_tracks", []), "warnings": song.get("warnings", [])}


# ---------- audio preview ----------

def pcm16_preview(song_dir, src, rel):
    """16-bit copy of a stem for browsers that can't decode the original. Cached in stems/preview/."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", rel.replace("/", "__"))
    dst = os.path.join(song_dir, "stems", "preview", os.path.splitext(name)[0] + ".wav")
    if os.path.isfile(dst) and os.path.getmtime(dst) >= os.path.getmtime(src): return dst
    return _write_pcm16(src, dst)


def _write_pcm16(src, dst, mono=False):
    """WAV (8/16/24/32-bit int) -> 16-bit WAV at dst (atomic). mono=True averages the channels."""
    import numpy as np
    with wave.open(src) as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 3:
        b = np.frombuffer(raw, np.uint8)[: (len(raw) // 3) * 3].reshape(-1, 3)
        a = (b[:, 0].astype(np.int32) << 8 | b[:, 1].astype(np.int32) << 16 | b[:, 2].astype(np.int32) << 24) >> 16
        pcm = a.astype("<i2")
    elif sw == 4: pcm = (np.frombuffer(raw, "<i4") >> 16).astype("<i2")
    elif sw == 2: pcm = np.frombuffer(raw, "<i2")
    elif sw == 1: pcm = ((np.frombuffer(raw, np.uint8).astype(np.int16) - 128) << 8).astype("<i2")
    else: raise ApiError(415, f"unsupported sample width {sw}")
    if mono and ch > 1:
        pcm = pcm[: (len(pcm) // ch) * ch].reshape(-1, ch).astype(np.int32).mean(axis=1).astype("<i2"); ch = 1
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    os.replace(tmp, dst)
    return dst


CUES_SR = 22050      # speech only: a quarter of the bytes of 44.1k stereo
CUES_KEEP = 4        # rendered cue files kept per song (undo/redo flips between recent versions)
_cue_locks, _cue_locks_lock = {}, threading.Lock()
_spoken, _spoken_lock = {}, threading.Lock()   # (speak fn, voice settings, sr, text) -> audio: an edit re-speaks only what changed


def _speak_all(B, texts, sr):
    """Speak the unique cue texts in parallel (`say` is ~1 s each) and memoise them. Returns a speak(text, sr) for cues_wav."""
    fn = B._speak
    key = lambda t: (id(fn), tuple(B.CUE_VOICES), B.CUE_RATE, sr, t)
    with _spoken_lock: todo = [t for t in dict.fromkeys(texts) if key(t) not in _spoken]
    if todo:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(6, len(todo))) as ex:
            for t, audio in zip(todo, ex.map(lambda t: fn(t, sr), todo)):
                with _spoken_lock:
                    if len(_spoken) > 512: _spoken.clear()
                    _spoken[key(t)] = audio
    with _spoken_lock: got = {t: _spoken[key(t)] for t in texts}
    return lambda text, _sr: got[text]


def cues_hash(song):
    """What the rendered cues depend on: timing, section names/starts/cue text, and the voice settings."""
    from lls import build as B
    ts = song.get("time_signature") or [4, 4]
    key = {"v": 1, "tempo": song["tempo"], "ts": ts, "sr": CUES_SR,
           "len": song.get("length_beats") or max([s["end"] for s in song["sections"]] + [0]),
           "sections": [[s["name"], s["start"], B.cue_text(s)] for s in song["sections"]],
           "voices": list(B.CUE_VOICES), "rate": B.CUE_RATE, "gain": B.CUE_GAIN}
    return hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()[:12]


def cues_preview(song_dir, song):
    """Render (or reuse) stems/preview/cues-<hash>.wav for this song. Returns (path, hash, placed)."""
    from lls import build as B
    h = cues_hash(song)
    pdir = os.path.join(song_dir, "stems", "preview")
    dst = os.path.join(pdir, f"cues-{h}.wav")
    with _cue_locks_lock: lock = _cue_locks.setdefault(dst, threading.Lock())
    with lock:
        if os.path.isfile(dst): return dst, h, None
        s = dict(song, sample_rate=CUES_SR, time_signature=song.get("time_signature") or [4, 4])
        if not s.get("length_beats"): s["length_beats"] = max([x["end"] for x in song["sections"]] + [0])
        os.makedirs(pdir, exist_ok=True)
        tmp = os.path.join(pdir, f".cues-{h}-24.wav")
        try:
            bpb = s["time_signature"][0] * 4 / s["time_signature"][1]
            texts = [B.cue_text(x) for x in s["sections"] if x["start"] - bpb >= 0]   # as cues_wav: none before bar 2
            placed = B.cues_wav(tmp, s, speak=_speak_all(B, texts, CUES_SR))
            _write_pcm16(tmp, dst, mono=True)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        old = sorted((f for f in os.listdir(pdir) if f.startswith("cues-") and f.endswith(".wav") and f != os.path.basename(dst)),
                     key=lambda f: os.path.getmtime(os.path.join(pdir, f)), reverse=True)
        for f in old[CUES_KEEP - 1:]:
            try: os.unlink(os.path.join(pdir, f))
            except OSError: pass
        return dst, h, placed


def parse_range(header, size):
    """'bytes=a-b' -> (start, end) inclusive, None for no/ignored range; raises ApiError(416) when unsatisfiable."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header or "")
    if not m or (not m.group(1) and not m.group(2)): return None
    a, b = m.group(1), m.group(2)
    if a == "": start, end = max(0, size - int(b)), size - 1
    else: start, end = int(a), min(int(b), size - 1) if b else size - 1
    if start >= size or start > end: raise ApiError(416, f"range not satisfiable (size {size})")
    return start, end


_live_cache, _live_cache_lock = {}, threading.Lock()   # (song dir, song.json mtime, band.json mtime) -> expected Live names


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "lls-ui/1"
    root = "."                      # repo root (songs/, band.json, out/)
    open_cmd = None                 # None -> ["open", "-a", <detected Live 12 app>]; tests inject one
    downloads_dir = os.path.expanduser("~/Downloads")   # where song packages are exported
    reveal_cmd = ["open", "-R"]
    trash_dir = os.path.expanduser("~/.Trash")           # where deleted songs go
    osascript = ["osascript"]
    jobs = None                     # Jobs(), one per server
    quiet = False
    live_link = None                # None -> lls.live_engine.link() (process-wide OSC client); tests inject one
    live_open_timeout = 20.0        # POST /api/live/open: seconds to wait for Live to load the set
    show = None                     # shared show-mode state (make_server); the LAN listener's handler shares it
    remote_key = None               # set only on the LAN listener's handler class
    member = None                   # per request on the LAN listener: performer id from a join link, "guest" for the shared key, None = host
    REMOTE_PATHS = ("/", "/show", "/stage", "/static/show.js", "/static/show.css")
    JOIN_PREFIX = "/join/"
    REMOTE_PREFIXES = ("/api/show/", "/api/stage/", "/static/stage", "/static/fonts/")

    def log_message(self, fmt, *args):
        if not self.quiet: sys.stderr.write("[ui] " + fmt % args + "\n")

    # paths
    @property
    def songs_dir(self): return os.path.join(self.root, "songs")
    @property
    def band_path(self): return os.path.join(self.root, "band.json")
    @property
    def out_root(self): return os.path.join(self.root, "out", "sets")
    @property
    def setlists_dir(self): return os.path.join(self.root, "setlists")
    @property
    def setlists_out(self): return os.path.join(self.root, "out", "setlists")

    def setlist_path(self, slug, must_exist=True):
        if not SLUG.match(slug): raise ApiError(404, f"bad setlist slug {slug!r}")
        p = os.path.join(self.setlists_dir, slug + ".json")
        if must_exist and not os.path.isfile(p): raise ApiError(404, f"no setlist {slug!r}")
        return p

    def song_dir(self, slug):
        if not SLUG.match(slug): raise ApiError(404, f"bad song slug {slug!r}")
        d = os.path.join(self.songs_dir, slug)
        if not os.path.isfile(os.path.join(d, "song.json")): raise ApiError(404, f"no song {slug!r}")
        return d

    # responses
    def send_json(self, status, obj):
        body = json.dumps(_jsonable(obj), ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY: raise ApiError(413, "request too large")
        raw = self.rfile.read(n) if n else b""
        if not raw: return {}
        try:
            return json.loads(raw)
        except ValueError as e:
            raise ApiError(400, f"invalid JSON: {e}")

    def local_only(self):
        # Refuse requests whose Host isn't loopback (DNS-rebinding guard for a local tool).
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if host in ("127.0.0.1", "localhost", "::1"): return
        # Reached through `tailscale serve` (it proxies from loopback and stamps who is calling): allow the people listed in
        # out/tailnet.json ({"logins": [...]}) and nobody else on the tailnet.
        if host.endswith(".ts.net") and self.client_address[0] in ("127.0.0.1", "::1"):
            who = (self.headers.get("Tailscale-User-Login") or "").lower()
            try: ok = [x.lower() for x in read_json(os.path.join(self.root, "out", "tailnet.json")).get("logins", [])]
            except (OSError, ValueError, AttributeError): ok = []
            if who and who in ok: return
        raise ApiError(403, "local requests only")

    def check_access(self, path):
        self.member = None
        if not self.remote_key: return self.local_only()
        # LAN listener. Two ways in: a personal join link (/join/<token> -> cookie), which identifies a performer and carries
        # that person's permissions; or the shared Show key (?k=, cookie), the old phone remote, which gets guest rights.
        if path.startswith(self.JOIN_PREFIX): return    # handled in dispatch
        if not (path in self.REMOTE_PATHS or path.startswith(self.REMOTE_PREFIXES)): raise ApiError(404, "not found")
        cookie = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        from lls import access as AC
        who = AC.find(self.access_path, cookie.get("lls_member"))
        if who:
            self.member = who
            self.show["seen"][who] = time.time()
            return
        given = self.query.get("k") or cookie.get("lls_show") or ""
        if not hmac.compare_digest(given.encode(), self.remote_key.encode()):
            raise ApiError(403, "This link is missing its key. Ask the host for your join link (Band page).")
        self.member = "guest"
        if self.query.get("k"): self._set_cookie = True

    @property
    def access_path(self): return os.path.join(self.root, "out", "access.json")

    def perms(self):
        """Permission ids for this request: everything for the host Mac, the guest set for the shared key, else the person's."""
        from lls import access as AC
        if not self.remote_key: return set(AC.PERM_IDS)
        if self.member == "guest": return set(AC.GUEST)
        perf = next((p for p in (self._band_doc().get("performers") or []) if p.get("id") == self.member), None)
        return AC.effective(perf)

    def need(self, perm, what):
        if perm not in self.perms(): raise ApiError(403, f"You don't have permission to {what}. Ask the host to change it on the Band page.")

    def _band_doc(self):
        try: return read_json(os.path.join(self.root, "band.json"))
        except (OSError, ValueError): return {}

    def dispatch(self, method):
        u = urlparse(self.path)
        path, self.query = u.path, {k: v[-1] for k, v in parse_qs(u.query).items()}
        self._set_cookie = False
        try:
            self.check_access(path)
            if self.remote_key and path.startswith(self.JOIN_PREFIX): return self.join(path[len(self.JOIN_PREFIX):])
            if path.startswith("/api/"):
                return self.api(method, [unquote(p) for p in path[5:].split("/") if p])
            if method != "GET": raise ApiError(405, "method not allowed")
            return self.static(path)
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception as e:  # noqa: BLE001 — report, don't kill the server
            traceback.print_exc()
            self.send_json(500, {"error": f"{type(e).__name__}: {e}"})

    def join(self, token):
        """A musician opens their personal link: remember it in a cookie and go to the stage screen."""
        from lls import access as AC
        who = AC.find(self.access_path, token.strip("/"))
        if not who: raise ApiError(403, "This join link isn't valid any more. Ask the host for a new one.")
        self.send_response(302)
        self.send_header("Set-Cookie", f"lls_member={token.strip('/')}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly")
        self.send_header("Location", "/stage")
        self.send_header("Content-Length", "0"); self.end_headers()

    def do_GET(self): self.dispatch("GET")
    def do_PUT(self): self.dispatch("PUT")
    def do_POST(self): self.dispatch("POST")
    def do_DELETE(self): self.dispatch("DELETE")
    def do_HEAD(self): self.dispatch("HEAD")

    def send_file(self, full, ctype=None, ranged=False):
        size = os.path.getsize(full)
        rng = None
        if ranged:
            try:
                rng = parse_range(self.headers.get("Range"), size)
            except ApiError:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0"); self.end_headers(); return
        start, end = rng or (0, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype or MIME.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(end - start + 1 if size else 0))
        if ranged: self.send_header("Accept-Ranges", "bytes")
        if rng: self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Last-Modified", self.date_time_string(int(os.path.getmtime(full))))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if self.command == "HEAD" or not size: return
        try:
            with open(full, "rb") as f:
                f.seek(start); left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser aborted (seek / reload)

    def static(self, path):
        if path == "/show" or (self.remote_key and path == "/"): rel = "show.html"
        elif path == "/stage": rel = "stage.html"
        else: rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        if rel.startswith("static/"): rel = rel[7:]
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
            raise ApiError(404, "not found")
        with open(full, "rb") as f: data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(full)[1], "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        if self._set_cookie:
            self.send_header("Set-Cookie", f"lls_show={self.remote_key}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers(); self.wfile.write(data)

    # ---- API ----
    def api(self, method, seg):
        if method == "GET" and seg == ["songs"]: return self.send_json(200, self.list_songs())
        if seg[:1] == ["access"]: return self.api_access(method, seg[1:])
        if seg[:1] == ["songs"] and len(seg) >= 2:
            d = self.song_dir(seg[1])
            sp = os.path.join(d, "song.json")
            if len(seg) == 2 and method == "GET": return self.send_json(200, read_json(sp))
            if len(seg) == 3 and seg[2] == "cover" and method == "GET": return self.send_json(200, self.song_cover(seg[1], d, sp))
            if len(seg) == 2 and method == "PUT":
                song = self.body(); check_song(song)
                try:  # protect hand-edited sections from being renamed/re-split by a later re-ingest
                    prev = json.load(open(sp))
                    key = lambda ss: [(x.get("name"), x.get("start"), x.get("end")) for x in ss]
                    if key(prev.get("sections", [])) != key(song.get("sections", [])): song["sections_edited"] = True
                except (OSError, ValueError):
                    pass
                write_json_atomic(sp, song)
                return self.send_json(200, {"ok": True})
            if len(seg) == 2 and method == "DELETE": return self.api_delete_song(seg[1], d)
            if len(seg) == 3 and method == "GET" and seg[2] == "activity":
                return self.send_json(200, song_activity(d, read_json(sp)))
            if len(seg) == 3 and method == "POST" and seg[2] == "sound-copy":
                return self.api_sound_copy(d, self.body())
            if len(seg) == 3 and method == "POST" and seg[2] in ("validate", "suggest", "build"):
                return getattr(self, "api_" + seg[2])(d, sp, self.body())
            if len(seg) == 4 and method in ("GET", "HEAD") and seg[2] == "stem":
                return self.api_stem(d, read_json(sp), seg[3])
            if len(seg) == 4 and method == "GET" and seg[2] == "midi":
                return self.api_midi(d, read_json(sp), seg[3])
            if len(seg) == 3 and seg[2] == "cues.wav" and method in ("GET", "HEAD", "POST"):
                return self.api_cues(d, sp, method)
            if len(seg) == 3 and seg[2] == "package" and method == "POST":
                return self.api_package_export(d, self.body())
        if seg == ["sounds", "pool"] and method == "GET":   # every Analog Lab sound in any song: what a part can borrow as an alternate
            from lls import sounds as SN
            return self.send_json(200, [{k: v for k, v in x.items() if k != "state"} for x in SN.pool(self.songs_dir)])
        if seg == ["jobs"] and method == "GET":
            return self.send_json(200, [j.view(len(j.lines)) for j in self.jobs.all.values()])
        if seg[:1] == ["jobs"] and len(seg) == 2 and method == "GET":
            try: since = max(0, int(self.query.get("since", 0)))
            except ValueError: since = 0
            return self.send_json(200, self.jobs.get(seg[1]).view(since))
        if seg == ["import"] and method == "POST": return self.api_import(self.body())
        if seg == ["pick"] and method == "POST": return self.api_pick(self.body())
        if seg == ["reveal"] and method == "POST": return self.api_reveal(self.body())
        if seg == ["doctor"] and method == "GET":
            return self.send_json(200, importlib.import_module("lls.doctor").report())
        if seg == ["package", "import"] and method == "POST": return self.api_package_import(self.body())
        if seg == ["setlists"] and method == "GET": return self.send_json(200, self.list_setlists())
        if seg[:1] == ["setlists"] and len(seg) >= 2:
            return self.api_setlist(method, seg[1], seg[2:])
        if seg == ["band"] and method == "GET":
            return self.send_json(200, read_json(self.band_path) if os.path.exists(self.band_path)
                                  else {"schema": 1, "interface": {}, "performers": []})
        if seg == ["band"] and method == "PUT":
            band = self.body(); check_band(band); write_json_atomic(self.band_path, band)
            return self.send_json(200, {"ok": True})
        if seg == ["open-in-live"] and method == "POST": return self.api_open(self.body())
        if seg[:1] == ["live"] and len(seg) == 2: return self.api_live(method, seg[1])
        if seg[:1] == ["show"] and len(seg) == 2: return self.api_show(method, seg[1])
        if seg[:1] == ["stage"] and len(seg) == 2: return self.api_stage(method, seg[1])
        raise ApiError(404, f"no route {method} /api/{'/'.join(seg)}")

    def list_songs(self):
        out = []
        if not os.path.isdir(self.songs_dir): return out
        for slug in sorted(os.listdir(self.songs_dir)):
            sp = os.path.join(self.songs_dir, slug, "song.json")
            if not (SLUG.match(slug) and os.path.isfile(sp)): continue
            try:
                s = read_json(sp)
                lus = s.get("lineups") or {}
                out.append({"slug": slug, "title": s.get("title", slug), "tempo": s.get("tempo"),
                            "sections": len(s.get("sections", [])), "parts": len(s.get("parts", [])),
                            "lineups": list(lus.keys()),
                            "lineup_names": {k: (v.get("name") if isinstance(v, dict) else None) or k for k, v in lus.items()}})
            except (OSError, ValueError) as e:
                out.append({"slug": slug, "title": slug, "error": str(e)})
        return out

    def song_cover(self, slug, d, sp):
        """What a song card needs for its thumbnail: section ribbon + a coarse mix waveform (None without a mix stem).
        Cached on the mtimes of song.json and the mix, so the grid is cheap after the first look."""
        song = read_json(sp)
        mix = os.path.join(d, song["mix"]) if song.get("mix") else None
        key = (slug, os.path.getmtime(sp), os.path.getmtime(mix) if mix and os.path.isfile(mix) else 0)
        with _stage_lock: hit = _cover_cache.get(slug)
        if hit and hit[0] == key: return hit[1]
        ts = song.get("time_signature") or [4, 4]
        bpb = ts[0] * 4 / ts[1]
        secs = [{"name": x.get("name"), "start": x.get("start"), "end": x.get("end")} for x in song.get("sections", [])]
        length = song.get("length_beats") or max([x["end"] for x in secs] or [bpb])
        wave = None
        try: wave = self._stage_wave(d, song, bpb)
        except Exception: wave = None   # a bad/odd WAV just means a cover without a waveform
        if wave and len(wave) > 160:    # thumbnails don't need 4 points a bar: average down to <= 160 bars of height
            step = -(-len(wave) // 160)
            wave = [round(sum(wave[i:i + step]) / len(wave[i:i + step]), 3) for i in range(0, len(wave), step)]
        out = {"sections": secs, "length": length, "wave": wave}
        with _stage_lock: _cover_cache[slug] = (key, out)
        return out

    def api_delete_song(self, slug, d):
        trash = self.trash_dir
        os.makedirs(trash, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        trashed = []
        for src in (d, os.path.join(self.root, "samples", slug + ".logicx")):
            if not os.path.exists(src): continue
            name = os.path.basename(src)
            dst = os.path.join(trash, name)
            if os.path.exists(dst):
                base, ext = os.path.splitext(name)
                dst = os.path.join(trash, f"{base} {stamp}{ext}")
            shutil.move(src, dst)
            trashed.append(dst)
        still = []
        for sl in self.list_setlists():
            try: songs = read_json(self.setlist_path(sl["slug"])).get("songs") or []
            except (ApiError, OSError, ValueError): continue
            if any(isinstance(e, dict) and e.get("song") == slug for e in songs): still.append(sl["name"])
        return self.send_json(200, {"trashed": trashed, "setlists": still})

    def _need_lineup(self):
        m = lineup_module()
        if m is None:
            raise ApiError(501, "lls.lineup is not installed yet (the lineup engine is being written); "
                                "validate/suggest/build need it")
        return m

    def _band(self, body):
        band = body.get("band")
        if band is not None: check_band(band); return band
        m = lineup_module()
        if m is not None and hasattr(m, "load_band") and os.path.exists(self.band_path): return m.load_band(self.band_path)
        return read_json(self.band_path) if os.path.exists(self.band_path) else {"schema": 1, "performers": []}

    def _song(self, sp, body):
        song = body.get("song")
        if song is not None: check_song(song); return song
        return read_json(sp)

    def api_validate(self, d, sp, body):
        m = self._need_lineup()
        song, band = self._song(sp, body), self._band(body)
        lid = body.get("lineup_id") or "default"
        if lid not in (song.get("lineups") or {}): raise ApiError(400, f"no lineup {lid!r} in song")
        issues = m.validate(song, band, lid)
        return self.send_json(200, {"lineup_id": lid, "issues": issues})

    def api_suggest(self, d, sp, body):
        m = self._need_lineup()
        perf = body.get("performers")
        if not isinstance(perf, list) or not all(isinstance(p, str) for p in perf):
            raise ApiError(400, "performers must be a list of performer ids")
        lineup = m.suggest(self._song(sp, body), self._band(body), perf)
        return self.send_json(200, {"lineup": lineup})

    def api_build(self, d, sp, body):
        self._need_lineup()
        lid = body.get("lineup_id") or "default"
        song = read_json(sp)
        if lid not in (song.get("lineups") or {}): raise ApiError(400, f"no lineup {lid!r} in song (save first?)")
        als, report, acc = self._build(d, lid)
        return self.send_json(200, {"als": als, "report": report, "accounted_for": acc})

    def _build(self, d, lid):
        from lls import build as build_mod
        fn = build_mod.build
        kw = {"out_root": self.out_root}
        try:
            if "band_path" in inspect.signature(fn).parameters and os.path.exists(self.band_path): kw["band_path"] = self.band_path
        except (TypeError, ValueError):
            pass
        res = fn(d, lid, **kw)
        als, report = (res if isinstance(res, tuple) and len(res) == 2 else (None, res))
        if isinstance(res, dict): als, report = res.get("als"), res.get("report", res)
        acc = None
        if als:
            p = os.path.join(os.path.dirname(os.path.dirname(als)), "accounted-for.md")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f: acc = f.read()
        return als, report, acc

    def api_open(self, body):
        als = body.get("als")
        if not isinstance(als, str) or not als.endswith(".als"): raise ApiError(400, "als must be a path to a .als file")
        full = os.path.realpath(als)
        root = os.path.realpath(self.out_root)
        if not full.startswith(root + os.sep): raise ApiError(403, "only sets built under out/sets can be opened")
        if not os.path.isfile(full): raise ApiError(404, "set not found (build it first)")
        self.open_set(full)
        return self.send_json(200, {"ok": True, "opened": full})

    def open_set(self, path):
        """Open a built set in Live. Tests (open_cmd injected) just run the command; otherwise lls.live_open starts Live
        first if it's closed and confirms the load in Live's log (a cold `open -a Live set.als` can lose the set)."""
        if self.open_cmd:
            return subprocess.Popen(list(self.open_cmd) + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        from lls import liveapp, live_open
        try: app = liveapp.find_live()
        except liveapp.LiveNotFound as e: raise ApiError(503, str(e))
        discard = False
        if os.environ.get("LLS_KEEP_SAVE_PROMPT") != "1":      # opt out: Live's own "Save changes?" prompt stays
            snap = self._snap()
            discard = bool(snap.get("connected")) and live_open.looks_built(snap.get("tracks"), snap.get("scenes"))
        return live_open.open_set_async(path, app=app.path, discard_prompt=discard)

    # ---- Live engine (AbletonOSC; lls.live_engine) ----
    def _link(self):
        from lls import live_engine as LE
        return self.live_link or LE.link()

    def _snap(self, names_ttl=None):
        from lls import live_engine as LE
        try:
            return self._link().snapshot(names_ttl)
        except LE.LiveBusy as e:
            return {"connected": False, "busy": True, "error": e.strerror or str(e)}

    def _snap_connected(self, names_ttl=None):
        snap = self._snap(names_ttl)
        if snap.get("busy"): raise ApiError(409, snap["error"])
        if not snap.get("connected"): raise ApiError(503, "Live is not answering: is it running with AbletonOSC selected as a Control Surface?")
        return snap

    def _live_song(self, slug):
        """Expected scene names and, per lineup, track names of this song's built sets (cached on file mtimes)."""
        from lls import live_engine as LE
        LU = self._need_lineup()
        d = self.song_dir(slug); sp = os.path.join(d, "song.json")
        bm = os.path.getmtime(self.band_path) if os.path.exists(self.band_path) else 0
        key = (d, os.path.getmtime(sp), bm)
        with _live_cache_lock: hit = _live_cache.get(key)
        if hit is None:
            song = LU.load_song(d); band = self._band({})
            tracks = {}
            for lid in song.get("lineups") or {}:
                try: tracks[lid] = LE.expected_tracks(song, band, lid)
                except Exception as e:  # noqa: BLE001 — a broken lineup shouldn't hide the others
                    tracks[lid] = ([], {}); sys.stderr.write(f"[ui] live: lineup {lid}: {e}\n")
            hit = {"slug": slug, "dir": d, "song": song, "scenes": LE.expected_scenes(song), "tracks": tracks}
            with _live_cache_lock:
                if len(_live_cache) > 64: _live_cache.clear()
                _live_cache[key] = hit
        return hit

    def _live_loaded(self, snap):
        """Which built set is open in Live: the song whose scene names match, and its lineup whose track names match."""
        from lls import live_engine as LE
        if not snap.get("connected"): return None
        for s in self.list_songs():
            if s.get("error"): continue
            try: info = self._live_song(s["slug"])
            except ApiError: return None
            if info["scenes"] != snap["scenes"]: continue
            lid = next((l for l, (names, _) in info["tracks"].items() if LE.same_names(names, snap["tracks"])), None)
            return {"slug": s["slug"], "title": info["song"].get("title"), "lineup": lid}
        return None

    def _als_path(self, song, lid):
        """Newest build of this song+lineup (builds are versioned by timestamp; see build.build)."""
        t = song["title"]
        proj = os.path.join(self.out_root, t, lid, f"{t} Project")
        try:
            cands = [os.path.join(proj, f) for f in os.listdir(proj) if f.endswith(".als")]
        except OSError:
            cands = []
        return max(cands, key=os.path.getmtime) if cands else os.path.join(proj, f"{t}.als")

    def api_typing(self, body, LE):
        """Musical typing into Live: start (aim the virtual keyboard at a part's track), note / cc / bend, stop (restore the track)."""
        from lls import midi_out as MO
        act = body.get("action")
        num = lambda k, lo, hi: (lambda v: v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else self._bad(k))(body.get(k))
        if act == "note":
            MO.note(bool(body.get("on")), num("pitch", 0, 127), num("vel", 0, 127) if body.get("on") else 0)
            return self.send_json(200, {"ok": True})
        if act == "cc":
            MO.cc(num("controller", 0, 127), num("value", 0, 127)); return self.send_json(200, {"ok": True})
        if act == "bend":
            MO.bend(num("value", 0, 16383)); return self.send_json(200, {"ok": True})
        link = self._link()
        if act == "stop":
            MO.all_off()
            try: link.typing_stop()
            except OSError: pass
            return self.send_json(200, {"ok": True})
        if act != "start": raise ApiError(400, "action must be start, stop, note, cc or bend")
        if not MO.available(): raise ApiError(503, f"virtual MIDI isn't available here: {MO.error()}")
        snap = self._snap_connected()
        slug, lid, pid = body.get("slug") or "", body.get("lineup_id") or "", body.get("part") or ""
        info = self._live_song(slug)
        if lid not in info["tracks"]: raise ApiError(400, f"no lineup {lid!r} in song")
        names, by_part = info["tracks"][lid]
        if not LE.same_names(names, snap["tracks"]): raise ApiError(409, "This song's set isn't the one open in Live. Open it from the Arrange transport (Engine: Live).")
        want = by_part.get(pid) or []
        idx = [i for i, n in enumerate(snap["tracks"]) if n in want]
        if not idx: raise ApiError(400, "That part has no track in Live (nothing plays it from the laptop or a live rig).")
        try: i = link.typing_start(idx)
        except LookupError:
            raise ApiError(409, f"Live doesn't list “{MO.PORT_NAME}” yet. In Live: Settings → Link, Tempo & MIDI → turn on Track for the input “{MO.PORT_NAME}”.")
        except ValueError: raise ApiError(400, "That part is an audio track, so there's no instrument to play. Pick a MIDI part.")
        MO.all_off()
        return self.send_json(200, {"ok": True, "track": snap["tracks"][i], "index": i})

    def _bad(self, k):
        raise ApiError(400, f"{k} is missing or out of range")

    def api_live(self, method, what):
        from lls import live_engine as LE
        if what == "status" and method == "GET":
            snap = self._snap()
            slug, lid = self.query.get("slug"), self.query.get("lineup")
            if snap.get("connected"):
                snap["loaded"] = self._live_loaded(snap)
                if slug:
                    info = self._live_song(slug)
                    names, by_part = info["tracks"].get(lid, (None, {}))
                    have = set(snap["tracks"] or [])
                    snap["song"] = {"slug": slug, "lineup": lid, "scenes_match": info["scenes"] == snap["scenes"],
                                    "lineup_match": LE.same_names(names, snap["tracks"]),
                                    "parts": {pid: [n for n in ns if n in have] for pid, ns in by_part.items()}}
            return self.send_json(200, snap)
        if what == "typing" and method == "GET":   # is the virtual keyboard there, and does Live list it?
            from lls import midi_out as MO
            self._snap_connected()
            ports, _ = self._link().midi_inputs()
            return self.send_json(200, {"available": MO.available(), "error": MO.error(), "port": MO.PORT_NAME,
                                        "live_sees": MO.PORT_NAME in ports})
        if what == "ports" and method == "GET":   # what Live can route MIDI from, to fill the Band page's port picker
            self._snap_connected()
            ports, chans = self._link().midi_inputs()
            skip = {"All Ins", "No Input", "Computer Keyboard"}
            return self.send_json(200, {"ports": [p for p in ports if p not in skip and not p[:1].isdigit()], "all": ports, "channels": chans})
        if method != "POST": raise ApiError(405, "method not allowed")
        body = self.body()
        if what == "typing":
            return self.api_typing(body, LE)
        if what == "level":      # a part's level changed in the editor: push it to the open set (the project already has it)
            from lls import mix as MX
            snap = self._snap_connected()
            slug, lid, pid = body.get("slug") or "", body.get("lineup_id") or "", body.get("part") or ""
            db = body.get("db")
            if not _num(db) or not -60 <= db <= 6: raise ApiError(400, "db must be a number from -60 to 6")
            info = self._live_song(slug)
            names, by_part = info["tracks"].get(lid, (None, {}))
            if not names or not LE.same_names(names, snap["tracks"]):
                return self.send_json(200, {"applied": False, "reason": "That song's set isn't the one open in Live; the level is in the project for the next Build."})
            own = MX.owned_tracks(info["song"], by_part, pid)
            idx = [i for i, n in enumerate(snap["tracks"]) if n in own]
            if not idx: return self.send_json(200, {"applied": False, "reason": "That part shares its track with others, so its level only applies in the browser preview."})
            self._link().set_levels([(i, db) for i in idx])
            return self.send_json(200, {"applied": True, "tracks": [snap["tracks"][i] for i in idx]})
        if what == "stop":
            self._snap_connected(); self._link().stop()
            return self.send_json(200, {"ok": True})
        if what in ("fire", "loop"):
            snap = self._snap_connected()
            if body.get("section_id") is not None:
                info = self._live_song(body.get("slug") or "")
                ids = [s["id"] for s in info["song"]["sections"]]
                if body["section_id"] not in ids: raise ApiError(400, f"no section {body['section_id']!r}")
                if info["scenes"] != snap["scenes"]:
                    raise ApiError(409, "Live has a different set open: open this song in Live first")
                idx = ids.index(body["section_id"])
            elif what == "fire" and isinstance(body.get("scene_index"), int) and not isinstance(body["scene_index"], bool):
                idx = body["scene_index"]
                if not 0 <= idx < len(snap["scenes"] or []): raise ApiError(400, f"scene_index out of range (Live has {len(snap['scenes'] or [])} scenes)")
            else:
                raise ApiError(400, "section_id (with slug) or scene_index required")
            link = self._link()
            if what == "loop" and not body.get("on", True):
                link.loop = None
                return self.send_json(200, {"ok": True, "loop": None})
            link.fire(idx)
            if what == "loop": link.loop = {"slug": body.get("slug"), "section_id": body.get("section_id"), "scene": idx}
            elif link.loop and link.loop["scene"] != idx: link.loop = None
            return self.send_json(200, {"ok": True, "scene": idx, "loop": link.loop})
        if what == "mix":
            snap = self._snap_connected()
            if isinstance(body.get("tracks"), dict):
                want = body["tracks"]
                plan = [{"index": i, "name": n, "parts": [], "mute": bool((want[n] or {}).get("mute")), "solo": bool((want[n] or {}).get("solo"))}
                        for i, n in enumerate(snap["tracks"]) if n in want]
                unmapped = [n for n in want if n not in snap["tracks"]]
            else:
                info = self._live_song(body.get("slug") or "")
                lid = body.get("lineup_id") or "default"
                if lid not in info["tracks"]: raise ApiError(400, f"no lineup {lid!r} in song")
                solo, mute = body.get("solo") or [], body.get("mute") or []
                if not all(isinstance(x, str) for x in list(solo) + list(mute)): raise ApiError(400, "solo/mute must be lists of part ids")
                plan, unmapped = LE.mix_plan(snap["tracks"], info["tracks"][lid][1], solo, mute)
            if not isinstance(body.get("tracks"), dict):
                held = self._held_variants(body)   # sound alternates other than the chosen one stay muted
                for t in plan:
                    if t["index"] in held: t["mute"] = True
            self._link().set_mix(plan)
            return self.send_json(200, {"tracks": plan, "unmapped": unmapped})
        if what == "open":
            info = self._live_song(body.get("slug") or "")
            song, lid = info["song"], body.get("lineup_id") or "default"
            if lid not in info["tracks"]: raise ApiError(400, f"no lineup {lid!r} in song (save first?)")
            ok = lambda s: s.get("connected") and s["scenes"] == info["scenes"] and LE.same_names(info["tracks"][lid][0], s["tracks"])
            snap = self._snap(0)
            if snap.get("busy"): raise ApiError(409, snap["error"])
            als = self._als_path(song, lid)
            opened = getattr(type(self), "_last_opened", {}).get((body.get("slug"), lid))
            if ok(snap) and not body.get("force") and opened == als and os.path.isfile(als):
                return self.send_json(200, {"state": "loaded", "already": True, "als": als, "built": False,
                                            "message": "This set is already open in Live"})
            newest = max([os.path.getmtime(os.path.join(info["dir"], "song.json"))]
                         + ([os.path.getmtime(self.band_path)] if os.path.exists(self.band_path) else []))
            built = not os.path.isfile(als) or os.path.getmtime(als) < newest
            if built: als = self._build(info["dir"], lid)[0] or als
            if not os.path.isfile(als): raise ApiError(500, f"build did not produce {als}")
            self.open_set(als)
            if not hasattr(type(self), "_last_opened"): type(self)._last_opened = {}
            type(self)._last_opened[(body.get("slug"), lid)] = als
            end = time.time() + self.live_open_timeout
            while time.time() < end:
                time.sleep(min(0.5, self.live_open_timeout / 10))
                if ok(self._snap(0)):
                    return self.send_json(200, {"state": "loaded", "als": als, "built": built, "message": "Open in Live"})
            return self.send_json(202, {"state": "waiting", "als": als, "built": built,
                                        "message": "Waiting for Live (check for a save dialog)"})
        raise ApiError(404, f"no route {method} /api/live/{what}")

    # ---- Show mode (lls.show) ----
    def _show_setlist(self, slug):
        """(all setlists, the chosen one): its songs and the Live files of its built show. Files come from the build's
        show.json (any mode); for shows built before show.json existed, one file per song is assumed."""
        S = self.show
        sls = [x for x in self.list_setlists() if not x.get("error")]
        slug = slug or S["setlist"]
        if not any(x["slug"] == slug for x in sls): slug = sls[0]["slug"] if sls else None
        if not slug: return sls, None
        S["setlist"] = slug
        sl = read_json(self.setlist_path(slug)); base = self.built_setlist_dir(sl, slug)
        songs = []
        for i, e in enumerate(sl.get("songs") or []):
            try: song = read_json(os.path.join(self.songs_dir, e["song"], "song.json"))
            except (OSError, ValueError, ApiError): song = None
            songs.append({"i": i, "slug": e["song"], "title": song["title"] if song else e["song"],
                          "lineup": e.get("lineup") or "default", "notes": e.get("notes") or "",
                          "tempo": song.get("tempo") if song else None, "built": False, "missing": song is None,
                          "file": None, "n_sections": len(song["sections"]) if song else 0})
        files = []
        try: man = read_json(os.path.join(base, "show.json"))
        except (OSError, ValueError, ApiError): man = None
        if man and [x.get("slug") for f in man.get("files", []) for x in f.get("songs", [])] == [x["slug"] for x in songs]:
            for f in man["files"]:
                p = os.path.join(base, f["als"])
                files.append({"als": p, "scenes": f.get("scenes"), "songs": [{"i": x["i"], "first_scene": x["first_scene"],
                                                                              "n_sections": x["n_sections"]} for x in f["songs"]]})
        else:   # older per-song build (no show.json): NN <Title> Project/*.als, scene names from the song
            from lls import live_engine as LE
            for x in songs:
                proj = os.path.join(base, f"{x['i'] + 1:02d} {_safe_name(x['title'])} Project")
                als = sorted(glob.glob(os.path.join(glob.escape(proj), "*.als")), key=os.path.getmtime)
                if not als or x["missing"]: continue
                try: scenes = LE.expected_scenes(self._live_song(x["slug"])["song"])
                except ApiError: scenes = None
                files.append({"als": als[-1], "scenes": scenes, "songs": [{"i": x["i"], "first_scene": 0, "n_sections": x["n_sections"]}]})
        for fi, f in enumerate(files):
            if not os.path.isfile(f["als"]): continue
            for x in f["songs"]:
                songs[x["i"]].update(built=True, file=fi, first_scene=x["first_scene"])
        return sls, {"slug": slug, "name": sl.get("name") or slug, "mode": sl.get("mode") or "per-song", "songs": songs,
                     "_files": files, "built": os.path.isfile(os.path.join(base, "running-order.html"))}

    def _show_state(self, slug):
        from lls import show as SH
        S = self.show
        sls, sl = self._show_setlist(slug)
        snap = self._snap()
        live = {k: snap.get(k) for k in ("connected", "busy", "error", "playing", "tempo", "scene", "fired", "offset")}
        st = {"setlists": sls, "setlist": sl, "live": live, "loaded": None, "sections": [], "bpb": 4, "bars_left": None,
              "ended": False, "opening": None, "foreign": None, "scene": None, "fired": None}
        files = (sl or {}).get("_files") or []
        fi = self._show_match(sl, snap)
        n = 0
        if fi is not None:
            f = files[fi]
            sc, fired = snap.get("scene") if snap.get("playing") else None, snap.get("fired")
            mine = lambda x, s: s is not None and x["first_scene"] <= s <= x["first_scene"] + x["n_sections"]
            cur = next((x for x in f["songs"] if mine(x, sc)), None)
            with S["lock"]:
                if cur is None: cur = next((x for x in f["songs"] if x["i"] == S["current"]), f["songs"][0])
                S["current"] = cur["i"]
            e = sl["songs"][cur["i"]]
            first = cur["first_scene"]
            local = lambda s: s - first if mine(cur, s) else None
            st["loaded"] = {"slug": e["slug"], "title": e["title"], "lineup": e["lineup"], "index": cur["i"], "file": fi,
                            "songs_in_file": len(f["songs"])}
            st["scene"], st["fired"] = local(sc), local(fired)
            try:
                info = self._live_song(e["slug"])
                try: plan = self._need_lineup().resolve(info["song"], self._band({}), e["lineup"])
                except Exception:  # noqa: BLE001 — who-plays-what is a nicety
                    plan = None
                people = {p["id"]: p.get("name") or p["id"] for p in self._band({}).get("performers", [])}
                rows, bpb = SH.section_rows(info["song"], plan, people)
            except ApiError:
                rows, bpb = [], 4
            n = len(rows)
            st.update(sections=rows, bpb=bpb)
            if st["scene"] is not None and st["scene"] < n:
                st["bars_left"] = SH.bars_left(snap.get("offset"), rows[st["scene"]]["beats"], bpb)
        elif snap.get("connected"):
            other = self._live_loaded(snap)
            st["foreign"] = other["title"] if other else None
        with S["lock"]:
            if st["loaded"]:
                S["tracker"].observe((sl["slug"], fi, st["loaded"]["index"]), n, snap.get("playing") and st["scene"] is not None, st["scene"])
            st["ended"] = bool(st["loaded"]) and S["tracker"].ended
            op = S["opening"]
            if op and ((fi is not None and fi == op["file"] and sl["slug"] == op["setlist"]) or time.time() - op["at"] > 90):
                S["opening"] = op = None
            st["opening"] = {k: v for k, v in op.items() if k != "at"} if op else None
            st["_act"] = act = self._show_go_plan(st, sl, n)
        st["go"] = {"action": act[0], "label": act[2], "sub": act[3]}
        if not self.remote_key:
            st["remote"] = {"on": S["remote_srv"] is not None, "port": S["remote_port"],
                            "urls": [f"http://{a}:{S['remote_port']}/?k={S['remote_cfg']['key']}" for a in SH.lan_addresses()]
                            if S["remote_srv"] is not None else [],
                            "stage_urls": [f"http://{a}:{S['remote_port']}/stage?k={S['remote_cfg']['key']}" for a in SH.lan_addresses()]
                            if S["remote_srv"] is not None else []}
        return st, sl

    def _show_match(self, sl, snap):
        """Index of the show file open in Live (by scene names). Identical files (the same song twice): prefer the one
        being opened, then the current song's."""
        if not sl or not snap.get("connected"): return None
        files = sl.get("_files") or []
        m = [k for k, f in enumerate(files) if f["scenes"] and f["scenes"] == snap.get("scenes")]
        if len(m) <= 1: return m[0] if m else None
        S = self.show
        for i in ((S["opening"] or {}).get("i"), S["current"]):
            if i is not None and i < len(sl["songs"]) and sl["songs"][i]["file"] in m: return sl["songs"][i]["file"]
        return m[0]

    def _show_go_plan(self, st, sl, n):
        """What Go would do now: (action, arg, label, sub). fire's arg is a scene of the open file. Call with show["lock"] held."""
        from lls import show as SH
        live, loaded, songs = st["live"], st["loaded"], (sl or {}).get("songs") or []
        if not live.get("connected"): return ("none", None, "Go", "Live isn't connected")
        if st["opening"]: return ("none", None, "Building…" if st["opening"].get("building") else "Loading…", st["opening"]["title"])
        if not loaded:
            if songs: return ("open", 0, "Load first song", songs[0]["title"])
            return ("none", None, "Go", "pick a setlist")
        idx, first = loaded["index"], songs[loaded["index"]]["first_scene"]
        has_next = idx + 1 < len(songs)
        playing = bool(live.get("playing")) and st["scene"] is not None
        a, arg = SH.go_action(n, playing, st["scene"], st["fired"], self.show["tracker"], has_next)
        if a == "fire":
            if arg >= n: return ("fire", first + arg, "End song", "stops at the next bar")
            return ("fire", first + arg, "Next section" if playing else "Start", st["sections"][arg]["name"])
        if a == "open_next":
            nxt = songs[idx + 1]
            if nxt["file"] is not None and nxt["file"] == loaded["file"]:
                return ("fire", nxt["first_scene"], "Next song", nxt["title"])
            return ("open", idx + 1, "Load next song", nxt["title"])
        return ("none", None, "Go", arg)

    def _show_open(self, sl, i, force=False):
        """Bring setlist song i up: open its Live file, or, when that file is already open, select it (and start it
        right away if Live is playing and force is set, so a jump inside one file stays gapless)."""
        S = self.show
        if not sl: raise ApiError(400, "pick a setlist first")
        if not (isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(sl["songs"])): raise ApiError(400, "no such song in the setlist")
        e = sl["songs"][i]
        if e["missing"]: raise ApiError(409, f"song {e['slug']!r} is not on this Mac")
        snap = self._snap()
        playing = snap.get("playing") and snap.get("scene") is not None
        files = sl["_files"]
        if e["file"] is not None and self._show_match(sl, snap) == e["file"]:
            with S["lock"]: S["current"] = i; S["tracker"] = type(S["tracker"])()
            if playing and force:
                self._link().fire(e["first_scene"])
                return {"ok": True, "started": e["title"]}
            return {"ok": True, "selected": e["title"]}
        if playing and not force:
            raise ApiError(409, "Live is playing: stop first (or confirm to switch anyway)")
        als = files[e["file"]]["als"] if e["file"] is not None else None
        if not als:   # not in the built show: the song's own newest build for that lineup
            try:
                cand = self._als_path(self._live_song(e["slug"])["song"], e["lineup"])
                als = cand if os.path.isfile(cand) else None
            except ApiError:
                als = None
        if not als: return self._show_build_then_open(sl, i, e)
        self.open_set(als)
        with S["lock"]:
            S["current"] = i
            S["opening"] = {"i": i, "title": e["title"], "setlist": sl["slug"], "file": e["file"], "at": time.time()}
        return {"ok": True, "opening": e["title"], "als": als}

    def _show_build_then_open(self, sl, i, e):
        """The song has no build yet: build just that song (lls.build, its own lineup) in a background job, then open it in
        Live, so tapping Load/Go on a fresh song works without a trip to the Setlists tab. Builds take about a minute."""
        S = self.show
        slug, lineup, title, handler = e["slug"], e["lineup"], e["title"], self
        song_dir = self.song_dir(slug)
        def run(job):
            from lls import build as B
            job.set_step(f"Building {title}")
            als, _ = B.build(song_dir, lineup, out_root=self.out_root, band_path=self.band_path)
            job.set_step(f"Opening {title} in Live")
            with S["lock"]:
                if S["opening"] and S["opening"].get("i") == i: S["opening"].pop("building", None); S["opening"]["at"] = time.time()
            handler.open_set(als)
            return {"als": als}
        try: self.jobs.start("show-build", f"song:{slug}:{lineup}", run)
        except ApiError: pass                       # already building it: just keep showing "building"
        with S["lock"]:
            S["current"] = i
            S["opening"] = {"i": i, "title": title, "setlist": sl["slug"], "file": None, "at": time.time(), "building": True}
        return {"ok": True, "opening": title, "building": True}

    def api_show(self, method, what):
        S = self.show
        if what == "state" and method == "GET":
            self.need("view", "see the show")
            st, _ = self._show_state(self.query.get("setlist"))
            st.pop("_act", None)
            if st["setlist"]: st["setlist"] = {k: v for k, v in st["setlist"].items() if k != "_files"}
            return self.send_json(200, st)
        if method != "POST": raise ApiError(405, "method not allowed")
        body = self.body()
        if what == "remote":
            if self.remote_key: raise ApiError(403, "only from the laptop")
            set_remote(type(self), bool(body.get("on")))
            st, _ = self._show_state(body.get("setlist"))
            return self.send_json(200, st["remote"])
        if what == "stop":
            self.need("transport", "stop the show")
            self._snap_connected(); self._link().stop()
            return self.send_json(200, {"ok": True})
        if what == "open":
            self.need("song", "change song")
            _, sl = self._show_setlist(body.get("setlist"))
            return self.send_json(200, self._show_open(sl, body.get("i"), bool(body.get("force"))))
        if what in ("fire", "go"):
            self.need("section" if what == "fire" else "transport", "jump to a section" if what == "fire" else "move the show on")
            st, sl = self._show_state(body.get("setlist"))
            if not st["live"].get("connected"):
                raise ApiError(409 if st["live"].get("busy") else 503, st["live"].get("error") or "Live is not answering")
            if st["opening"]: return self.send_json(200, {"ok": True, "action": "none", "reason": "loading"})
            n = len(st["sections"])
            if what == "fire":   # scene: a section of the current song (n = its STOP row)
                sc = body.get("scene")
                if not (isinstance(sc, int) and not isinstance(sc, bool)) or not 0 <= sc <= n or not st["loaded"]:
                    raise ApiError(400, "no such section in the open set")
                act = ("fire", sl["songs"][st["loaded"]["index"]]["first_scene"] + sc)
            else:
                act = st["_act"]
            if act[0] == "fire":
                first = sl["songs"][st["loaded"]["index"]]["first_scene"]
                local = act[1] - first
                self._link().fire(act[1])
                with S["lock"]:
                    if 0 <= local <= n: S["tracker"].fired(local, n)
                label = (act[3] if what == "go" and len(act) > 3 and act[2] == "Next song"
                         else "STOP" if local >= n else st["sections"][local]["name"] if 0 <= local < n else str(act[1]))
                return self.send_json(200, {"ok": True, "action": "fire", "scene": act[1], "label": label})
            if act[0] == "open":
                r = self._show_open(sl, act[1])
                return self.send_json(200, {**r, "action": "open"})
            return self.send_json(200, {"ok": True, "action": "none", "reason": act[3] if len(act) > 3 else act[1]})
        raise ApiError(404, f"no route {method} /api/show/{what}")

    # ---- Stage Deck (lls.stage): the per-musician screen at /stage ----
    def _stage_song(self, slug, lineup):
        """Everything the screen draws for one song (sections, who plays what, per-bar activity, wave, chords, the notes
        of live MIDI parts). Cached on the files' mtimes; the live position comes separately from /api/show/state."""
        from lls import show as SH, stage as ST
        info = self._live_song(slug); song, d = info["song"], info["dir"]
        lineup = lineup if lineup in (song.get("lineups") or {}) else ("default" if "default" in (song.get("lineups") or {}) else None)
        band = self._band({})
        mt = max([os.path.getmtime(os.path.join(d, "song.json")), os.path.getmtime(self.band_path) if os.path.exists(self.band_path) else 0]
                 + [os.path.getmtime(os.path.join(d, p["midi"])) for p in song["parts"] if p.get("midi") and os.path.exists(os.path.join(d, p["midi"]))])
        key = (d, lineup, mt)
        with _stage_lock: hit = _stage_cache.get(key)
        if hit: return hit
        people = {q["id"]: q.get("name") or q["id"] for q in band.get("performers", [])}
        try: plan = self._need_lineup().resolve(song, band, lineup) if lineup else None
        except Exception: plan = None  # noqa: BLE001 — who-plays-what is a nicety
        rows, bpb = SH.section_rows(song, plan, people)
        live_t = ("live-vocal", "live-midi", "live-looped", "live-drums", "live-guitar")
        read = lambda p: read_json(os.path.join(d, p["midi"])).get("notes", [])
        act = song_activity(d, song)["parts"]
        parts, notes = [], {}
        for p in song["parts"]:
            per = {}
            for sc in song["sections"]:
                r = ((plan or {}).get(p["id"]) or {}).get(sc["id"]) or {}
                t = r.get("treatment") or p.get("default_treatment")
                if t in live_t: per[sc["id"]] = {"who": r.get("performer"), "rig": r.get("rig"), "t": t}
            ins = p.get("instrument") or {}
            parts.append({"id": p["id"], "name": p["name"], "role": p.get("role_hint") or "", "kind": p.get("kind"),
                          "instrument": ins.get("preset") or ins.get("name") or ins.get("type") or "",
                          "live": per, "bars": (act.get(p["id"]) or {}).get("bars")})
            if p.get("kind") == "midi" and p.get("midi") and any(v["t"] in ("live-midi", "live-looped") for v in per.values()):
                try: notes[p["id"]] = [[n[0], round(n[1], 3), round(n[2], 3)] for n in read(p)]
                except (OSError, ValueError): pass
        chords, csrc = ST.chords_for(song, read)
        performers = [{"id": q["id"], "name": q.get("name") or q["id"], "roles": q.get("roles") or [],
                       "rigs": [{k: r.get(k) for k in ("id", "kind", "controller", "midi_channel", "split") if k in r} for q in [q] for r in q.get("rigs", [])]}
                      for q in band.get("performers", [])]
        known = {q["id"] for q in performers}   # a lineup can name someone band.json doesn't have (renamed/removed): still show them
        for p in parts:
            for v in p["live"].values():
                if v.get("who") and v["who"] not in known:
                    known.add(v["who"]); performers.append({"id": v["who"], "name": v["who"] + " (not in band.json)", "roles": [], "rigs": [], "orphan": True})
        out = {"slug": slug, "title": song["title"], "tempo": song.get("tempo"), "ts": song.get("time_signature") or [4, 4], "bpb": bpb,
               "length": song.get("length_beats") or max(s["end"] for s in song["sections"]), "lineup": lineup,
               "sections": [{**r, "start": s["start"], "end": s["end"]} for r, s in zip(rows, song["sections"])],
               "parts": parts, "notes": notes, "chords": chords, "chord_src": csrc, "wave": self._stage_wave(d, song, bpb),
               "performers": performers}
        with _stage_lock:
            if len(_stage_cache) > 24: _stage_cache.clear()
            _stage_cache[key] = out
        return out

    def _stage_wave(self, d, song, bpb):
        """Loudness of the finished mix, 4 points a bar (0..1), for the song-overview waveform; None without a mix stem."""
        rel = song.get("mix")
        path = os.path.join(d, rel) if rel else None
        if not path or not os.path.isfile(path): return None
        length = song.get("length_beats") or max(s["end"] for s in song["sections"])
        nbars = int(-(-length // bpb))
        lv = _wav_levels(path, song["tempo"], bpb / 4, nbars * 4)
        if not lv: return None
        peak = sorted(lv)[int(len(lv) * 0.98)] or max(lv) or 1.0
        return [round(min(1.0, v / peak), 3) for v in lv]

    def api_stage(self, method, what):
        from lls import stage as ST
        path = os.path.join(self.root, "stage.json")
        if what == "me" and method == "GET":
            from lls import access as AC
            perf = next((x for x in (self._band_doc().get("performers") or []) if x.get("id") == self.member), None)
            return self.send_json(200, {"host": not self.remote_key, "guest": self.member == "guest",
                                        "who": perf["id"] if perf else None, "name": perf.get("name") if perf else None,
                                        "role": AC.role_of(perf) if perf else None,
                                        "perms": sorted(self.perms())})
        self.need("view", "see the stage screen")
        if what == "song" and method == "GET":
            return self.send_json(200, self._stage_song(self.query.get("slug") or "", self.query.get("lineup")))
        if what == "songs" and method == "GET":
            return self.send_json(200, [{"slug": x["slug"], "title": x["title"], "lineups": x.get("lineups") or []} for x in self.list_songs()])
        if what == "layouts":
            if method == "GET": return self.send_json(200, ST.load_layouts(path))
            if method == "PUT":
                self.need("layout", "change layouts")
                body = self.body()
                if self.remote_key:   # over the network: merge in only what the caller may change, never replace the whole file
                    try: cur = ST.load_layouts(path)
                    except Exception: cur = {"schema": 1, "performers": {}}
                    sent = (body.get("performers") or {}) if isinstance(body, dict) else {}
                    if self.member == "guest": take = sent                          # shared key: they pick who they are on the screen
                    else: take = {self.member: sent[self.member]} if self.member in sent else {}   # joined by link: only their own views
                    if not take: raise ApiError(400, "nothing of yours to save")
                    cur.setdefault("performers", {}).update(take)
                    body = cur
                try: ST.save_layouts(path, body)
                except ValueError as e: raise ApiError(400, str(e))
                return self.send_json(200, {"ok": True})
        if what == "pad" and method == "POST":   # toggle (mute) the Live tracks one part plays on
            self.need("mute", "mute parts")
            from lls import live_engine as LE
            body = self.body()
            snap = self._snap_connected()
            info = self._live_song(body.get("slug") or "")
            lid = body.get("lineup") if body.get("lineup") in info["tracks"] else (next(iter(info["tracks"]), None))
            by_part = (info["tracks"].get(lid) or ([], {}))[1]
            names = by_part.get(body.get("part") or "")
            if names is None: raise ApiError(400, "no such part")
            idx = [i for i, n in enumerate(snap["tracks"] or []) if n in names]
            if not idx: raise ApiError(409, "that part has no track in the open set")
            if not body.get("mute"):   # unmuting a part: its sound alternates other than the chosen one stay muted
                held = self._held_variants(body)
                idx = [i for i in idx if i not in held] or idx
            self._link().set_mute([(i, bool(body.get("mute"))) for i in idx])
            return self.send_json(200, {"ok": True, "tracks": len(idx)})
        if what in ("loops", "loop"):
            return self.api_stage_loops(method, what)
        if what in ("sounds", "sound"):
            return self.api_stage_sounds(method, what)
        raise ApiError(404, f"no route {method} /api/stage/{what}")

    # ---- sound alternates (lls.sounds): flip between prepared sounds of a live keys part ----
    def _sound_groups(self, args, only_who=None):
        """(snap, [{"part", "name", "who", "idx": [Live track index | None per variant, main first], "labels", "key"}], remembered)
        for the open set: the live keys parts that list alternates, optionally only one player's."""
        from lls import sounds as SN
        snap = self._snap_connected()
        info = self._live_song(args.get("slug") or "")
        lid = args.get("lineup") if args.get("lineup") in info["tracks"] else next(iter(info["tracks"]), None)
        if not lid: return snap, [], {}
        band = self._band({})
        res = self._need_lineup().resolve(info["song"], band, lid)
        nn, tracks, out = args.get("song_index"), snap["tracks"] or [], []
        pre = f"{int(nn) + 1:02d} " if isinstance(nn, int) and not isinstance(nn, bool) else None   # a whole-show set prefixes "NN "
        for pid, g in SN.groups(info["song"], band, res).items():
            if only_who and g["who"] != only_who: continue
            idx = []
            for n in g["names"]:
                cands = [n] + ([pre + n] if pre else [])
                idx.append(next((tracks.index(c) for c in cands if c in tracks), None))
            out.append({"part_id": pid, "name": g["part"], "who": g["who"], "idx": idx, "labels": g["labels"], "key": (args.get("slug"), lid, pid)})
        return snap, out, self.show.setdefault("sound_pick", {})

    def _held_variants(self, args):
        """Live track indexes of alternates that are NOT the chosen sound of their part: whole-part mute/unmute must leave them muted."""
        from lls import sounds as SN
        try: snap, groups, picks = self._sound_groups(args)
        except ApiError: return set()
        held = set()
        for g in groups:
            here = [(k, i) for k, i in enumerate(g["idx"]) if i is not None]
            if len(here) < 2: continue
            mutes = self._link().mute_states([i for _, i in here])
            by_k = dict(zip([k for k, _ in here], mutes))
            act = SN.pick_active([by_k.get(k) for k in range(len(g["idx"]))], picks.get(g["key"], 0))
            held |= {i for k, i in here if k != act}
        return held

    def api_stage_sounds(self, method, what):
        from lls import live_engine as LE, sounds as SN
        try:
            if what == "sounds" and method == "GET":
                q = dict(self.query)
                if q.get("song_index", "").lstrip("-").isdigit(): q["song_index"] = int(q["song_index"])
                else: q.pop("song_index", None)
                who = q.get("who") or ""
                self._own_only(who, "Those are another player's sounds.")
                snap, groups, picks = self._sound_groups(q, only_who=who)
                parts = []
                for g in groups:
                    here = [(k, i) for k, i in enumerate(g["idx"]) if i is not None]
                    act, loaded = 0, bool(here)
                    if here:
                        mutes = self._link().mute_states([i for _, i in here]); by_k = dict(zip([k for k, _ in here], mutes))
                        act = SN.pick_active([by_k.get(k) for k in range(len(g["idx"]))], picks.get(g["key"], 0))
                        muted_all = all(by_k.values())
                    else: muted_all = False
                    parts.append({"part": g["part_id"], "name": g["name"], "active": act, "loaded": loaded, "muted": muted_all,
                                  "variants": [{"k": k, "label": lb, "here": g["idx"][k] is not None} for k, lb in enumerate(g["labels"])]})
                return self.send_json(200, {"parts": parts})
            if what == "sound" and method == "POST":
                self.need("instruments", "switch instruments")
                body = self.body()
                who = body.get("who") or ""
                self._own_only(who, "That's another player's sound.")
                snap, groups, picks = self._sound_groups(body, only_who=who)
                g = next((x for x in groups if x["part_id"] == body.get("part")), None)
                if g is None: raise ApiError(404, "No such sound switch for you in this song.")
                k = body.get("k")
                if not isinstance(k, int) or isinstance(k, bool) or not 0 <= k < len(g["idx"]): raise ApiError(400, "k must be a variant number")
                if g["idx"][k] is None: raise ApiError(409, "That sound isn't in the open set: rebuild the song (Setlists / Load) to add it.")
                here = [i for i in g["idx"] if i is not None]
                self._link().set_sound(here, here.index(g["idx"][k]))
                picks[g["key"]] = k
                return self.send_json(200, {"ok": True, "active": k})
        except LE.LiveBusy as e: raise ApiError(503, e.strerror or "Live didn't answer")
        raise ApiError(404, f"no route {method} /api/stage/{what}")

    def _own_only(self, who, msg):
        if self.remote_key and self.member not in (None, "guest") and who != self.member and "song" not in self.perms():
            raise ApiError(403, msg)

    def _loop_lanes(self, args, choose=False):
        """(snap, who, [(k, live track index)], LOOPS row, source track name or None) for one player in the open set."""
        from lls import live_engine as LE, loops as LP
        self.need("loops", "use loops")
        snap = self._snap_connected()
        info = self._live_song(args.get("slug") or "")
        lid = args.get("lineup") if args.get("lineup") in info["tracks"] else next(iter(info["tracks"]), None)
        who = args.get("who") or ""
        if self.remote_key and self.member not in (None, "guest") and who != self.member and "song" not in self.perms():
            raise ApiError(403, "Those are another player's loops.")
        band = self._band({})
        tracks, scenes = snap["tracks"] or [], snap["scenes"] or []
        row = max((i for i, n in enumerate(scenes) if n == LP.SCENE), default=None)
        lanes = [(k, tracks.index(LP.lane_name(band, who, k))) for k in range(1, LP.lane_count(band, who) + 1)
                 if LP.lane_name(band, who, k) in tracks]
        srcs = LP.sources(info["song"], band, self._need_lineup().resolve(info["song"], band, lid)).get(who) if lid else None
        want = LP.source_for(srcs, args.get("section"))
        src = None
        if want:
            nn = args.get("song_index")
            if choose: want = self._chosen_sound(args, want, tracks) or want   # a part with sound alternates: record the one that sounds
            cands = [want] + ([f"{int(nn) + 1:02d} {want}"] if isinstance(nn, int) and not isinstance(nn, bool) else [])
            src = next((c for c in cands if c in tracks), None)
        return snap, who, lanes, row, src

    def _chosen_sound(self, args, want, tracks):
        """The Live track name of the sounding variant when `want` (a main track's name) is a part with sound alternates, else None."""
        from lls import sounds as SN
        try: snap, groups, picks = self._sound_groups(args)
        except ApiError: return None
        nn = args.get("song_index")
        cands = [want] + ([f"{int(nn) + 1:02d} {want}"] if isinstance(nn, int) and not isinstance(nn, bool) else [])
        main = next((tracks.index(c) for c in cands if c in tracks), None)
        for g in groups:
            if main is None or g["idx"][0] != main: continue
            here = [(k, i) for k, i in enumerate(g["idx"]) if i is not None]
            if len(here) < 2: return None
            by_k = dict(zip([k for k, _ in here], self._link().mute_states([i for _, i in here])))
            act = SN.pick_active([by_k.get(k) for k in range(len(g["idx"]))], picks.get(g["key"], 0))
            return tracks[g["idx"][act]] if g["idx"][act] is not None else None
        return None

    def api_stage_loops(self, method, what):
        from lls import live_engine as LE
        try: return self._api_stage_loops(method, what)
        except LE.LiveBusy as e: raise ApiError(503, e.strerror or "Live didn't answer")

    def _api_stage_loops(self, method, what):
        link = self._link()
        if what == "loops" and method == "GET":
            q = dict(self.query)
            for k in ("section", "song_index"):
                if q.get(k, "").lstrip("-").isdigit(): q[k] = int(q[k])
                else: q.pop(k, None)
            _, who, lanes, row, src = self._loop_lanes(q)
            if row is None or not lanes: return self.send_json(200, {"lanes": [], "source": src})
            st = link.loop_states([i for _, i in lanes], row)
            return self.send_json(200, {"lanes": [{"k": k, "track": s["track"], "state": s["state"], "queued": s["queued"]}
                                                  for (k, _), s in zip(lanes, st)], "source": src})
        if what == "loop" and method == "POST":
            body = self.body()
            _, who, lanes, row, src = self._loop_lanes(body, choose=True)
            k = body.get("k")
            lane = next((i for kk, i in lanes if kk == k), None)
            if row is None or lane is None: raise ApiError(409, "That loop lane isn't in the open set: rebuild the set (loops are on by default).")
            act = body.get("action")
            if act == "clear": link.loop_clear(lane, row)
            elif act == "tap":
                state = link.loop_states([lane], row)[0]["state"]
                if state == "empty" and src is None: raise ApiError(409, "Nothing of yours is sounding to record: no live track for you in this song.")
                link.loop_tap(lane, row, state, src)
            else: raise ApiError(400, "action must be tap or clear")
            return self.send_json(200, {"ok": True})
        raise ApiError(404, f"no route {method} /api/stage/{what}")

    # ---- who can join, and what they may do (host only) ----
    def api_access(self, method, seg):
        if self.remote_key: raise ApiError(403, "only from the laptop")
        from lls import access as AC, show as SH
        band, path, S = self._band_doc(), self.access_path, self.show
        if method == "GET" and not seg:
            remote_on = S["remote_srv"] is not None
            addrs = SH.lan_addresses() if remote_on else []
            now, out = time.time(), []
            for p in band.get("performers") or []:
                st, tok = AC.state(path, p["id"]), AC.token_of(path, p["id"])
                out.append({"id": p["id"], "name": p.get("name") or p["id"], "roles": p.get("roles") or [], "role": AC.role_of(p),
                            "can": (p.get("access") or {}).get("can") or {}, "perms": sorted(AC.effective(p)),
                            "link": st, "urls": [f"http://{a}:{S['remote_port']}{self.JOIN_PREFIX}{tok}" for a in addrs] if tok else [],
                            "seen": (now - S["seen"][p["id"]]) if p["id"] in S["seen"] else None})
            return self.send_json(200, {"remote": remote_on, "perms": [{"id": i, "label": l} for i, l in AC.PERMS],
                                        "roles": {r: sorted(v) for r, v in AC.ROLES.items()}, "people": out})
        if method == "POST" and len(seg) == 2 and seg[1] == "link":
            who = seg[0]
            if who not in [p.get("id") for p in band.get("performers") or []]: raise ApiError(404, "no such performer")
            act = self.body().get("action")
            if act in ("create", "rotate"): AC.issue(path, who)
            elif act == "revoke": AC.revoke(path, who)
            else: raise ApiError(400, "action must be create, rotate or revoke")
            S["seen"].pop(who, None)
            return self.send_json(200, {"ok": True, "link": AC.state(path, who)})
        raise ApiError(404, f"no route {method} /api/access")

    # ---- preview audio ----
    def api_sound_copy(self, d, body):
        """Copy a pool sound into this song as the next alternate file of a part. The page then lists it in the part's
        "alternates" and saves song.json the usual way, so unsaved edits are never overwritten from here."""
        from lls import sounds as SN
        pid, key = body.get("part"), body.get("key")
        song = read_json(os.path.join(d, "song.json"))
        part = next((p for p in song.get("parts", []) if p.get("id") == pid), None)
        if part is None: raise ApiError(404, f"no part {pid!r}")
        if (part.get("instrument") or {}).get("type") != "analoglab": raise ApiError(400, "only Analog Lab parts can have sound alternates")
        src = next((x for x in SN.pool(self.songs_dir) if x["key"] == key), None)
        if src is None: raise ApiError(404, "that sound isn't in any song any more")
        return self.send_json(200, {"preset": src["preset"], "state": SN.copy_state(d, pid, src["state"])})

    def api_stem(self, d, song, pid):
        if pid == "_mix": rel = song.get("mix")
        else:
            part = next((p for p in song.get("parts", []) if p.get("id") == pid), None)
            if part is None: raise ApiError(404, f"no part {pid!r}")
            rel = part.get("stem") or part.get("raw_stem")
        if not isinstance(rel, str) or not rel: raise ApiError(404, f"{pid}: no stem")
        rel = os.path.normpath(rel)
        if os.path.isabs(rel) or rel.startswith(".."): raise ApiError(403, "stem path must stay inside the song folder")
        full = os.path.join(d, rel)
        if os.path.splitext(full)[1].lower() not in (".wav", ".aif", ".aiff"): raise ApiError(415, "not an audio file")
        if not os.path.isfile(full): raise ApiError(404, f"{pid}: stem file missing ({rel}); run link-stems")
        if self.query.get("pcm16") and full.lower().endswith(".wav"): full = pcm16_preview(d, full, rel)
        return self.send_file(full, ranged=True)

    def api_midi(self, d, song, pid):
        part = next((p for p in song.get("parts", []) if p.get("id") == pid), None)
        if part is None: raise ApiError(404, f"no part {pid!r}")
        rel = part.get("midi")
        if not isinstance(rel, str) or not rel: raise ApiError(404, f"{pid}: no MIDI")
        rel = os.path.normpath(rel)
        if os.path.isabs(rel) or rel.startswith(".."): raise ApiError(403, "midi path must stay inside the song folder")
        full = os.path.join(d, rel)
        if not os.path.isfile(full): raise ApiError(404, f"{pid}: MIDI file missing ({rel})")
        notes = read_json(full).get("notes", [])
        return self.send_json(200, {"part": pid, "notes": notes})

    def api_cues(self, d, sp, method):
        if method == "POST":
            body = self.body()
            song = body.get("song") or read_json(sp)
            if body.get("song") is not None: check_song(song)
            if not song.get("sections"): raise ApiError(400, "song has no sections")
            path, h, placed = cues_preview(d, song)
            return self.send_json(200, {"hash": h, "url": f"/api/songs/{os.path.basename(d)}/cues.wav?h={h}",
                                        "cues": None if placed is None else [[song["sections"][i]["id"], a, b] for i, a, b in placed]})
        h = self.query.get("h")
        if h is not None:
            if not re.fullmatch(r"[0-9a-f]{12}", h): raise ApiError(400, "bad cue hash")
            path = os.path.join(d, "stems", "preview", f"cues-{h}.wav")
            if not os.path.isfile(path): raise ApiError(404, "cues not rendered (POST first)")
        else:
            song = read_json(sp)
            if not song.get("sections"): raise ApiError(400, "song has no sections")
            path = cues_preview(d, song)[0]
        return self.send_file(path, "audio/wav", ranged=True)

    # ---- native pickers / Finder ----
    def _osascript(self, script):
        r = subprocess.run(list(self.osascript) + ["-e", script], capture_output=True, text=True, timeout=600)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def api_pick(self, body):
        kind = body.get("kind")
        prompts = {"logicx": "Choose a Logic project (.logicx)", "folder": "Choose the folder with Logic's exported stems",
                   "llsong": "Choose a song package (.llsong)"}
        if kind not in prompts: raise ApiError(400, "kind must be logicx, folder or llsong")
        if kind == "folder":
            tries = [f'POSIX path of (choose folder with prompt "{prompts[kind]}")']
        elif kind == "llsong":
            tries = [f'POSIX path of (choose file of type {{"llsong"}} with prompt "{prompts[kind]}")',
                     f'POSIX path of (choose file with prompt "{prompts[kind]}")']
        else:  # .logicx is a package (UTI com.apple.logicx.project); "logicx" matches by extension if the UTI isn't registered
            tries = [f'POSIX path of (choose file of type {{"com.apple.logicx.project", "logicx"}} with prompt "{prompts[kind]}")',
                     f'POSIX path of (choose file with prompt "{prompts[kind]}")',
                     f'POSIX path of (choose folder with prompt "{prompts[kind]}")']
        err = ""
        for script in tries:
            code, out, err = self._osascript(script)
            if code == 0 and out:
                path = out.rstrip("/") if out != "/" else out
                if kind == "logicx" and not path.lower().endswith(".logicx"):
                    raise ApiError(400, f"not a Logic project (.logicx): {path}")
                if kind == "llsong" and not path.lower().endswith(".llsong"):
                    raise ApiError(400, f"not a song package (.llsong): {path}")
                return self.send_json(200, {"path": path})
            if "-128" in err or "User canceled" in err: return self.send_json(200, {"cancelled": True})
        raise ApiError(500, f"file dialog failed: {err or 'no path returned'}")

    def api_reveal(self, body):
        p = body.get("path")
        if not isinstance(p, str) or not p: raise ApiError(400, "path required")
        full = os.path.realpath(p if os.path.isabs(p) else os.path.join(self.root, p))
        if not (full == os.path.realpath(self.root) or full.startswith(os.path.realpath(self.root) + os.sep)):
            raise ApiError(403, "only paths inside the project can be revealed")
        if not os.path.exists(full): raise ApiError(404, "path not found")
        subprocess.Popen(list(self.reveal_cmd) + [full], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self.send_json(200, {"ok": True, "revealed": full})

    # ---- song packages (lls.package) ----
    def api_package_export(self, d, body):
        slug, out_dir, reveal = os.path.basename(d), self.downloads_dir, bool(body.get("reveal"))
        reveal_cmd = list(self.reveal_cmd)

        def run(job):
            P = importlib.import_module("lls.package")
            job.set_step(f"Packing songs/{slug} (song.json, MIDI, instruments, stems)")
            os.makedirs(out_dir, exist_ok=True)
            path, m = P.export(d, os.path.join(out_dir, slug + P.EXT), log=job.log)
            size = os.path.getsize(path)
            job.log(f"{len(m['files'])} files, {size / 1e6:.1f} MB -> {path}")
            if reveal: subprocess.Popen(reveal_cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            job.set_step("Done")
            return {"path": path, "size": size, "files": len(m["files"]), "title": m["title"]}

        job = self.jobs.start("package-export", "song:" + slug, run)
        return self.send_json(202, {"job": job.id})

    def api_package_import(self, body):
        P = importlib.import_module("lls.package")
        path, slug, force = body.get("path"), body.get("slug") or None, bool(body.get("force"))
        if not isinstance(path, str) or not path: raise ApiError(400, "path to a .llsong required")
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path): raise ApiError(404, f"package not found: {path}")
        try:
            m = P.read_manifest(path)
        except P.PackageError as e:
            raise ApiError(400, str(e))
        slug = slug or m.get("slug")
        if not isinstance(slug, str) or not SLUG.match(slug): raise ApiError(400, f"bad song slug {slug!r}")
        if os.path.exists(os.path.join(self.songs_dir, slug)) and not force:
            return self.send_json(409, {"error": f"song {slug!r} already exists", "exists": True, "slug": slug,
                                        "title": m.get("title")})
        songs_dir = self.songs_dir

        def run(job):
            job.set_step(f"Checking and unpacking {os.path.basename(path)} ({len(m['files'])} files)")
            r = P.import_package(path, songs_dir, slug=slug, force=force, log=job.log)
            job.set_step("Done")
            return r

        job = self.jobs.start("package-import", "song:" + slug, run)
        return self.send_json(202, {"job": job.id, "slug": slug})

    # ---- import ----
    def api_import(self, body):
        slug, logicx, export_dir = body.get("slug"), body.get("logicx") or None, body.get("export_dir") or None
        reimport = bool(body.get("reimport"))
        if not isinstance(slug, str) or not SLUG.match(slug): raise ApiError(400, "slug must be kebab-case (a-z, 0-9, -)")
        song_dir = os.path.join(self.songs_dir, slug)
        exists = os.path.isfile(os.path.join(song_dir, "song.json"))
        if exists and not reimport: raise ApiError(409, f"song {slug!r} already exists; use Re-import on it instead")
        if logicx is not None:
            if not isinstance(logicx, str): raise ApiError(400, "logicx must be a path")
            logicx = os.path.abspath(os.path.expanduser(logicx.rstrip("/")))
            if not logicx.lower().endswith(".logicx"): raise ApiError(400, "the Logic project must be a .logicx")
            if not os.path.isdir(logicx): raise ApiError(400, f"Logic project not found: {logicx}")
        elif not exists: raise ApiError(400, "choose a Logic project (.logicx)")
        if export_dir is not None:
            if not isinstance(export_dir, str): raise ApiError(400, "export_dir must be a path")
            export_dir = os.path.abspath(os.path.expanduser(export_dir))
            if not os.path.isdir(export_dir): raise ApiError(400, f"export folder not found: {export_dir}")
        if logicx is None and export_dir is None: raise ApiError(400, "nothing to do: choose a Logic project and/or an export folder")
        copy = os.path.join(self.root, "samples", slug + ".logicx")

        def run(job):
            song = None
            if logicx:
                if os.path.realpath(logicx) == os.path.realpath(copy):
                    job.set_step("Using the existing working copy"); job.log(copy)
                else:
                    job.set_step("Cloning the project (APFS copy; the original is only read)")
                    job.log(f"{logicx}\n  → {copy}")
                    clone_logicx(logicx, copy, job.log)
                job.set_step("Ingesting the copy")
                song = importlib.import_module("lls.ingest").ingest(copy, song_dir)
                src = song.setdefault("source", {})
                if os.path.realpath(logicx) != os.path.realpath(copy):
                    src["original"] = logicx
                    # the parser falls back to the file name, which is now the slug: keep the project's real name
                    if song.get("title") == slug: song["title"] = os.path.splitext(os.path.basename(logicx))[0]
                src["logicx"] = copy
                if export_dir: src["export_dir"] = export_dir
                write_json_atomic(os.path.join(song_dir, "song.json"), song)
                job.log(f"{song['title']}: {len(song['parts'])} parts, {len(song['sections'])} sections")
            report = None
            if export_dir:
                job.set_step("Linking exported stems")
                report = importlib.import_module("lls.stems").link(song_dir, export_dir)
                for f, what in report: job.log(f"  {f}  {what}")
                if not logicx:
                    s = read_json(os.path.join(song_dir, "song.json"))
                    s.setdefault("source", {})["export_dir"] = export_dir
                    write_json_atomic(os.path.join(song_dir, "song.json"), s)
            job.set_step("Done")
            return {"slug": slug, "song_dir": song_dir, "copy": copy if logicx else None,
                    **import_summary(read_json(os.path.join(song_dir, "song.json")), report)}

        job = self.jobs.start("import", "song:" + slug, run)
        return self.send_json(202, {"job": job.id})

    # ---- setlists ----
    def list_setlists(self):
        out = []
        if not os.path.isdir(self.setlists_dir): return out
        for f in sorted(os.listdir(self.setlists_dir)):
            slug, ext = os.path.splitext(f)
            if ext != ".json" or not SLUG.match(slug): continue
            try:
                sl = read_json(os.path.join(self.setlists_dir, f))
                built = os.path.join(self.setlists_out, _safe_name(sl.get("name") or slug))
                out.append({"slug": slug, "name": sl.get("name") or slug, "songs": len(sl.get("songs") or []),
                            "built": os.path.isfile(os.path.join(built, "running-order.html"))})
            except (OSError, ValueError) as e:
                out.append({"slug": slug, "name": slug, "error": str(e)})
        return out

    def check_setlist(self, sl):
        if not isinstance(sl, dict): raise ApiError(400, "setlist must be an object")
        if not isinstance(sl.get("name"), str) or not sl["name"].strip(): raise ApiError(400, "setlist needs a name")
        if not isinstance(sl.get("songs"), list): raise ApiError(400, "setlist.songs must be a list")
        if "band" in sl and not isinstance(sl["band"], str): raise ApiError(400, "setlist.band must be a path string")
        for i, e in enumerate(sl["songs"]):
            if not isinstance(e, dict) or not isinstance(e.get("song"), str) or not SLUG.match(e["song"]):
                raise ApiError(400, f"songs[{i}] needs a song slug")
            if not os.path.isfile(os.path.join(self.songs_dir, e["song"], "song.json")):
                raise ApiError(400, f"songs[{i}]: no song {e['song']!r}")
            if "lineup" in e and not (isinstance(e["lineup"], str) and e["lineup"]): raise ApiError(400, f"songs[{i}]: bad lineup")
            if "notes" in e and not isinstance(e["notes"], str): raise ApiError(400, f"songs[{i}]: notes must be text")
            if "break_after" in e and not isinstance(e["break_after"], bool): raise ApiError(400, f"songs[{i}]: break_after must be true/false")
        if sl.get("mode", "per-song") not in ("per-song", "single", "blocks"):
            raise ApiError(400, "setlist.mode must be per-song, single or blocks")

    def built_setlist_dir(self, sl, slug):
        return os.path.join(self.setlists_out, _safe_name(sl.get("name") or slug))

    def api_setlist(self, method, slug, rest):
        if not rest and method == "GET": return self.send_json(200, read_json(self.setlist_path(slug)))
        if not rest and method == "PUT":
            sl = self.body(); self.check_setlist(sl)
            os.makedirs(self.setlists_dir, exist_ok=True)
            write_json_atomic(self.setlist_path(slug, must_exist=False), sl)
            return self.send_json(200, {"ok": True})
        if not rest and method == "DELETE":
            os.remove(self.setlist_path(slug))
            return self.send_json(200, {"ok": True})
        if rest == ["build"] and method == "POST":
            path = self.setlist_path(slug); sl = read_json(path)
            if not sl.get("songs"): raise ApiError(400, "add songs to the setlist first")
            root, out = self.root, self.setlists_out

            def run(job):
                job.set_step(f"Building {len(sl['songs'])} song(s): Live sets, running order, phone fallback")
                r = importlib.import_module("lls.setlist").build_setlist(path, out_root=out, root=root)
                for p in r.get("projects", []): job.log(f"  {p}")
                rep = os.path.join(r["dir"], "fallback", "fallback-report.md")
                fb_md = None
                if os.path.isfile(rep):
                    with open(rep, encoding="utf-8") as f: fb_md = f.read()
                job.set_step("Done")
                return {"dir": r["dir"], "projects": r.get("projects", []), "running_order": r.get("running_order"),
                        "running_order_html": f"/api/setlists/{slug}/running-order",
                        "fallback": r.get("fallback", []),
                        "fallback_report": fb_md}

            job = self.jobs.start("setlist", "setlist:" + slug, run)
            return self.send_json(202, {"job": job.id})
        if rest == ["running-order"] and method == "GET":
            sl = read_json(self.setlist_path(slug))
            f = os.path.join(self.built_setlist_dir(sl, slug), "running-order.html")
            if not os.path.isfile(f): raise ApiError(404, "not built yet: click Build show")
            return self.send_file(f, "text/html; charset=utf-8")
        raise ApiError(404, f"no route {method} /api/setlists/{slug}/{'/'.join(rest)}")


def _safe_name(s):
    return re.sub(r'[/\\:*?"<>|]+', "-", s).strip()  # same as lls.setlist.safe


def set_remote(handler_cls, on):
    """Start/stop the LAN listener for phones (Show page only, key required) and remember the choice."""
    from lls import show as SH
    S = handler_cls.show
    with S["lock"]:
        srv = S["remote_srv"]
        if on and srv is None:
            remote = type("LlsShowRemote", (handler_cls,), {"remote_key": S["remote_cfg"]["key"]})
            try:
                srv = ThreadingHTTPServer((S["remote_host"], S["remote_port"]), remote)
            except OSError as e:
                raise ApiError(409, f"couldn't open port {S['remote_port']} for phones: {e.strerror or e}")
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True, name="lls-show-remote").start()
            S["remote_srv"] = srv
        elif not on and srv is not None:
            srv.shutdown(); srv.server_close(); S["remote_srv"] = None
        if S["remote_cfg_path"] and S["remote_cfg"]["on"] != on:
            S["remote_cfg"]["on"] = on
            SH.save_remote_config(S["remote_cfg_path"], S["remote_cfg"])


def make_server(root=".", port=8765, host="127.0.0.1", quiet=False, open_cmd=None, reveal_cmd=None, osascript=None,
                live_link=None, live_open_timeout=None, downloads_dir=None, trash_dir=None,
                remote_port=None, remote_host="0.0.0.0", remote_cfg=None):
    """remote_port: the Show page's LAN listener (default lls.show.REMOTE_PORT; started now if out/show-remote.json says on,
    or later from the Show page). remote_cfg: {key, on} instead of reading/writing out/show-remote.json (tests)."""
    from lls import show as SH
    cfg_path = None if remote_cfg else os.path.join(os.path.abspath(root), "out", "show-remote.json")
    show = {"lock": threading.RLock(), "tracker": SH.Tracker(), "setlist": None, "opening": None, "remote_srv": None, "current": None, "seen": {},
            "remote_port": SH.REMOTE_PORT if remote_port is None else remote_port, "remote_host": remote_host,
            "remote_cfg": remote_cfg or SH.remote_config(cfg_path), "remote_cfg_path": cfg_path}
    handler = type("LlsHandler", (Handler,), {"root": os.path.abspath(root), "quiet": quiet, "jobs": Jobs(), "show": show,
                                              **({"live_link": live_link} if live_link else {}),
                                              **({"live_open_timeout": live_open_timeout} if live_open_timeout else {}),
                                              **({"open_cmd": open_cmd} if open_cmd else {}),
                                              **({"reveal_cmd": reveal_cmd} if reveal_cmd else {}),
                                              **({"osascript": osascript} if osascript else {}),
                                              **({"downloads_dir": downloads_dir} if downloads_dir else {}),
                                              **({"trash_dir": trash_dir} if trash_dir else {})})
    srv = ThreadingHTTPServer((host, port), handler)
    if show["remote_cfg"].get("on"):
        try: set_remote(handler, True)
        except ApiError as e: sys.stderr.write(f"[ui] show remote: {e.message}\n")
    return srv


def main(argv):
    port, root = 8765, "."
    it = iter(argv)
    for a in it:
        if a == "--port": port = int(next(it))
        elif a == "--root": root = next(it)
        else: raise SystemExit(f"unknown option {a}\nusage: python -m lls ui [--port 8765] [--root DIR]")
    srv = make_server(root, port)
    print(f"lls ui → http://127.0.0.1:{srv.server_address[1]}/   (root {os.path.abspath(root)}; Ctrl-C to stop)")
    if srv.RequestHandlerClass.show["remote_srv"] is not None:
        print(f"Show remote for phones: port {srv.RequestHandlerClass.show['remote_port']} (link on the Show page)")
    from lls import liveapp
    try:
        print(f"Live: {liveapp.find_live().describe()}  ({liveapp.find_live().path})")
        liveapp.warn_if_old()
    except liveapp.LiveNotFound as e:
        print(f"WARNING: {e}  (python -m lls doctor for the full checklist)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
