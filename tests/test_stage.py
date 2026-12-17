"""Stage Deck: chord detection, layout storage, /api/stage/* (against a fake Live) and the LAN listener's allow-list.
Run: python -m unittest tests.test_stage"""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lls import live_engine as LE, live_osc, stage as ST  # noqa: E402
from lls import lineup as LU  # noqa: E402
from lls.ui import server  # noqa: E402
from tests.test_live_engine import FakeLive, free_port, setup_song  # noqa: E402


class Chords(unittest.TestCase):
    def test_names_and_notes(self):
        self.assertEqual(ST.chord_notes("Em7"), ["E", "G", "B", "D"])
        self.assertEqual(ST.chord_notes("G/B"), ["G", "B", "D"])
        self.assertEqual(ST.chord_notes("Bbmaj7"), ["Bb", "D", "F", "A"])
        self.assertEqual(ST.chord_notes("nonsense"), [])

    def test_detects_triads_sevenths_and_inversions(self):
        n = lambda *ps: [[p, 0, 4, 100] for p in ps]
        one = lambda *ps: ST.detect_chords({"k": n(*ps)}, 4, 4)[0]["name"]
        self.assertEqual(one(60, 64, 67), "C")
        self.assertEqual(one(57, 60, 64), "Am")
        self.assertEqual(one(52, 55, 59, 62), "Em7")
        self.assertEqual(one(43, 59, 62), "G")
        self.assertEqual(one(40, 55, 60, 64), "C/E")

    def test_changes_merge_and_silence_rings_on(self):
        notes = [[60, 0, 4, 90], [64, 0, 4, 90], [67, 0, 4, 90], [65, 4, 4, 90], [69, 4, 4, 90], [72, 4, 4, 90]]
        ch = ST.detect_chords({"k": notes}, 16, 4, step=4)
        self.assertEqual([(c["b"], c["name"]) for c in ch], [(0.0, "C"), (4.0, "F")])      # later windows are silent: F rings on

    def test_song_chords_win_over_detection(self):
        song = {"chords": [{"b": 8, "name": "G"}, [0, "Am"]], "sections": [{"end": 16}], "parts": []}
        ch, src = ST.chords_for(song, lambda p: [])
        self.assertEqual((src, [c["name"] for c in ch]), ("song", ["Am", "G"]))
        self.assertEqual(ST.chords_for({"sections": [{"end": 16}], "parts": []}, lambda p: [])[1], "none")
        self.assertEqual(ST.chord_label(ch, 9), 1); self.assertEqual(ST.chord_label(ch, -1), -1)


class Layouts(unittest.TestCase):
    good = {"schema": 1, "performers": {"matt-t": {"views": [{"id": "perform", "name": "Perform",
            "wide": [{"id": "a", "type": "section", "x": 0, "y": 0, "w": 4, "h": 3, "opts": {}}]}]}}}

    def test_check_accepts_good_and_rejects_bad(self):
        ST.check_layouts(self.good)
        for bad in ({}, {"performers": []}, {"performers": {"x": {"views": [{"id": 1, "name": "n"}]}}},
                    {"performers": {"x": {"views": [{"id": "v", "name": "n", "wide": [{"id": "a", "type": "t", "x": -1, "y": 0, "w": 1, "h": 1}]}]}}},
                    {"performers": {"x": {"views": [{"id": "v", "name": "n", "wide": [{"id": "a", "type": "t", "x": 0, "y": 0, "w": 1.5, "h": 1}]}]}}},
                    {"performers": {"x": {"views": [{"id": "v", "name": "n", "wide": [{"id": "a", "type": "t", "x": 0, "y": 0, "w": 1, "h": 1, "opts": 3}]}]}}}):
            with self.assertRaises(ValueError, msg=bad): ST.check_layouts(bad)

    def test_roundtrip_is_atomic_and_missing_file_is_empty(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "stage.json")
            self.assertEqual(ST.load_layouts(p), {"schema": 1, "performers": {}})
            ST.save_layouts(p, self.good); self.assertEqual(ST.load_layouts(p), self.good)
            self.assertFalse(os.path.exists(p + ".tmp"))
            with self.assertRaises(ValueError): ST.save_layouts(p, {"performers": 5})
            self.assertEqual(ST.load_layouts(p), self.good)                       # a refused save leaves the old file alone
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._lu = sys.modules.get("lls.lineup"); sys.modules["lls.lineup"] = LU
        cls.tmp = tempfile.mkdtemp(prefix="lls-stage-")
        cls.song_dir = setup_song(cls.tmp)
        song = LU.load_song(cls.song_dir); band = LU.load_band(os.path.join(cls.tmp, "band.json"))
        tracks, cls.by_part = LE.expected_tracks(song, band, "live")
        cls.reply = free_port()
        cls.fake = FakeLive(cls.reply, scenes=LE.expected_scenes(song), tracks=tracks)
        cls.link = LE.LiveLink(factory=lambda: live_osc.Live(timeout=0.4, port=cls.fake.port, reply_port=cls.reply))
        cls.srv = server.make_server(cls.tmp, 0, quiet=True, open_cmd=["true"], live_link=cls.link,
                                     remote_port=0, remote_host="127.0.0.1", remote_cfg={"key": "secret-key-123", "on": False})
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        server.set_remote(cls.srv.RequestHandlerClass, False)
        cls.srv.shutdown(); cls.srv.server_close(); cls.link.close(); cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if cls._lu is None: sys.modules.pop("lls.lineup", None)
        else: sys.modules["lls.lineup"] = cls._lu

    def req(self, method, path, body=None, base=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if data else {}; h.update(headers or {})
        r = urllib.request.Request((base or self.base) + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if resp.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_song_payload(self):
        st, j = self.req("GET", "/api/stage/song?slug=tiny-song&lineup=live")
        self.assertEqual(st, 200)
        self.assertEqual((j["lineup"], j["bpb"], len(j["sections"])), ("live", 4, 2))
        self.assertTrue(all(k in j for k in ("parts", "chords", "chord_src", "performers", "notes", "wave")))
        bass = next(p for p in j["parts"] if p["id"] == "bass")
        self.assertEqual({v["who"] for v in bass["live"].values()}, {"matt"})
        self.assertIn("bass", j["notes"])                                    # a live MIDI part carries its notes for the keys widget
        self.assertEqual(self.req("GET", "/api/stage/song?slug=nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/stage/song?slug=tiny-song&lineup=zzz")[1]["lineup"], "default")   # unknown lineup falls back

    def test_layouts_put_get_and_validation(self):
        doc = Layouts.good
        self.assertEqual(self.req("PUT", "/api/stage/layouts", doc)[0], 200)
        self.assertEqual(self.req("GET", "/api/stage/layouts")[1], doc)
        self.assertEqual(self.req("PUT", "/api/stage/layouts", {"performers": []})[0], 400)
        self.assertEqual(self.req("GET", "/api/stage/layouts")[1], doc)

    def test_pad_mutes_the_tracks_of_a_part(self):
        self.fake.mute.clear(); self.fake.log.clear()
        self.req("GET", "/api/live/status")                                  # connect + learn track names
        st, r = self.req("POST", "/api/stage/pad", {"slug": "tiny-song", "lineup": "live", "part": "bass", "mute": True})
        self.assertEqual(st, 200, r)
        want = self.fake.tracks.index(self.by_part["bass"][0])
        self.assertEqual(self.fake.mute.get(want), 1)
        self.req("POST", "/api/stage/pad", {"slug": "tiny-song", "lineup": "live", "part": "bass", "mute": False})
        self.assertEqual(self.fake.mute.get(want), 0)
        self.assertEqual(self.req("POST", "/api/stage/pad", {"slug": "tiny-song", "lineup": "live", "part": "ghost", "mute": True})[0], 400)

    def test_midi_ports_come_from_live(self):
        self.req("GET", "/api/live/status")
        st, r = self.req("GET", "/api/live/ports")
        self.assertEqual(st, 200, r)
        self.assertEqual(r["ports"], ["Impulse (MIDI)"]); self.assertEqual(r["channels"][:2], ["All Channels", "Ch. 1"])

    def test_lan_listener_serves_stage_with_the_key_only(self):
        self.assertEqual(self.req("POST", "/api/show/remote", {"on": True})[0], 200)
        port = self.srv.RequestHandlerClass.show["remote_srv"].server_address[1]
        lan = f"http://127.0.0.1:{port}"; ck = {"Cookie": "lls_show=secret-key-123"}
        for path in ("/stage", "/static/stage.js", "/static/stage.css", "/static/stage-grid.js", "/static/stage-widgets.js", "/static/fonts/Outfit.woff2",
                     "/api/stage/song?slug=tiny-song", "/api/stage/layouts"):
            self.assertEqual(self.req("GET", path, base=lan)[0], 403, path)                 # no key: refused
            self.assertEqual(self.req("GET", path, base=lan, headers=ck)[0], 200, path)
        self.assertEqual(self.req("GET", "/api/songs", base=lan, headers=ck)[0], 404)       # the rest of the app stays local-only
        self.assertEqual(self.req("GET", "/static/app.js", base=lan, headers=ck)[0], 404)


class GridJs(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_grid_logic(self):
        r = subprocess.run(["node", "--no-warnings", os.path.join(ROOT, "tests", "js", "stage_grid.test.mjs")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
