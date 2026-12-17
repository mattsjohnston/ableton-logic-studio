"""Show mode: Go logic (lls.show), /api/show/* against a fake Live, and the LAN listener's key check.
Run: python -m unittest tests.test_show"""
import json, os, shutil, sys, tempfile, threading, time, unittest, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lls import live_engine as LE, live_osc, show as SH  # noqa: E402
from lls import lineup as LU  # noqa: E402
from lls.ui import server  # noqa: E402
from tests.test_live_engine import FakeLive, free_port, setup_song  # noqa: E402


class Go(unittest.TestCase):
    def test_playing_moves_to_next_section_then_stop(self):
        t = SH.Tracker()
        self.assertEqual(SH.go_action(3, True, 0, None, t, True), ("fire", 1))
        self.assertEqual(SH.go_action(3, True, 2, None, t, True), ("fire", 3))      # last section -> STOP scene
        self.assertEqual(SH.go_action(3, True, 0, 1, t, True), ("fire", 2))         # already queued 1 -> next after it

    def test_stopped_starts_or_resumes(self):
        t = SH.Tracker()
        self.assertEqual(SH.go_action(3, False, None, None, t, True), ("fire", 0))
        t.observe(("a", "x"), 3, True, 1); t.observe(("a", "x"), 3, False, None)
        self.assertFalse(t.ended)
        self.assertEqual(SH.go_action(3, False, None, None, t, True), ("fire", 1))  # stopped mid-song: that section again

    def test_finished_song_opens_next(self):
        t = SH.Tracker()
        t.observe(("a", "x"), 3, True, 2); t.observe(("a", "x"), 3, False, None)    # played out the last section
        self.assertTrue(t.ended)
        self.assertEqual(SH.go_action(3, False, None, None, t, True), ("open_next", None))
        self.assertEqual(SH.go_action(3, False, None, None, t, False)[0], "none")   # end of the setlist
        t2 = SH.Tracker(); t2.fired(3, 3)
        self.assertTrue(t2.ended)                                                   # STOP fired
        t.observe(("b", "x"), 4, False, None)
        self.assertFalse(t.ended)                                                   # a new set resets

    def test_bars_left_and_rows(self):
        self.assertEqual(SH.bars_left(2.5, 16, 4), 4)
        self.assertEqual(SH.bars_left(15.9, 16, 4), 1)
        self.assertIsNone(SH.bars_left(None, 16, 4))
        song = {"time_signature": [4, 4], "sections": [{"id": "s1", "name": "Verse", "start": 0, "end": 32, "cue": "Go"}],
                "parts": [{"id": "v", "name": "Vox", "default_treatment": "backing-audio"}]}
        rows, bpb = SH.section_rows(song, {"v": {"s1": {"treatment": "live-vocal", "performer": "m"}}}, {"m": "Matt"})
        self.assertEqual((bpb, rows[0]["bars"], rows[0]["cue"]), (4, 8, "Go"))
        self.assertEqual(rows[0]["who"], [{"who": "Matt", "parts": ["Vox"]}])

    def test_remote_config_kept_private(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "out", "show-remote.json")
            c = SH.remote_config(p)
            self.assertGreaterEqual(len(c["key"]), 8); self.assertFalse(c["on"])
            self.assertEqual(SH.remote_config(p)["key"], c["key"])
            self.assertEqual(os.stat(p).st_mode & 0o077, 0)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._lu = sys.modules.get("lls.lineup")
        sys.modules["lls.lineup"] = LU
        cls.tmp = tempfile.mkdtemp(prefix="lls-show-")
        cls.song_dir = setup_song(cls.tmp)
        os.makedirs(os.path.join(cls.tmp, "setlists"))
        with open(os.path.join(cls.tmp, "setlists", "gig.json"), "w") as f:
            json.dump({"name": "Gig", "songs": [{"song": "tiny-song", "lineup": "live", "notes": "opener"},
                                                {"song": "tiny-song", "lineup": "default"}]}, f)
        for i, lid in ((1, "live"), (2, "default")):     # stand-ins for a built show
            proj = os.path.join(cls.tmp, "out", "setlists", "Gig", f"{i:02d} Tiny Song Project")
            os.makedirs(proj); open(os.path.join(proj, "Tiny Song.als"), "w").close()
        song = LU.load_song(cls.song_dir)
        band = LU.load_band(os.path.join(cls.tmp, "band.json"))
        cls.tracks_live, _ = LE.expected_tracks(song, band, "live")
        cls.reply = free_port()
        cls.fake = FakeLive(cls.reply, scenes=LE.expected_scenes(song), tracks=cls.tracks_live)
        cls.link = LE.LiveLink(factory=lambda: live_osc.Live(timeout=0.4, port=cls.fake.port, reply_port=cls.reply))
        cls.opened = []
        cls.srv = server.make_server(cls.tmp, 0, quiet=True, open_cmd=["true"], live_link=cls.link,
                                     remote_port=0, remote_host="127.0.0.1", remote_cfg={"key": "secret-key-123", "on": False})
        cls.srv.RequestHandlerClass.open_set = lambda self, p: cls.opened.append(p)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        server.set_remote(cls.srv.RequestHandlerClass, False)
        cls.srv.shutdown(); cls.srv.server_close(); cls.link.close(); cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if cls._lu is None: sys.modules.pop("lls.lineup", None)
        else: sys.modules["lls.lineup"] = cls._lu

    def setUp(self):
        self.fake.playing, self.fake.slot = False, -1
        self.fake.tracks = list(self.tracks_live)
        S = self.srv.RequestHandlerClass.show
        S["tracker"] = SH.Tracker(); S["opening"] = None; S["current"] = None
        self.link.names_at = 0
        self.opened.clear()

    def req(self, method, path, body=None, base=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if data else {}
        h.update(headers or {})
        r = urllib.request.Request((base or self.base) + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if resp.headers.get_content_type() == "application/json" else raw), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    def test_opening_an_unbuilt_song_builds_it_then_opens_it(self):
        from unittest import mock
        with open(os.path.join(self.tmp, "setlists", "fresh.json"), "w") as f:
            json.dump({"name": "Fresh", "songs": [{"song": "tiny-song", "lineup": "live"}]}, f)
        out = os.path.join(self.tmp, "built.als"); open(out, "w").close()
        built = []
        def fake_build(song_dir, lineup, out_root=None, band_path=None, **kw):
            built.append((os.path.basename(song_dir), lineup)); time.sleep(0.3); return out, []
        with mock.patch("lls.build.build", fake_build):
            st, r, _ = self.req("POST", "/api/show/open", {"setlist": "fresh", "i": 0})
            self.assertEqual(st, 200); self.assertTrue(r["building"]); self.assertEqual(r["opening"], "Tiny Song")
            _, s, _ = self.req("GET", "/api/show/state?setlist=fresh")
            self.assertTrue(s["opening"]["building"]); self.assertEqual(s["go"]["label"], "Building…")
            for _ in range(40):
                if self.opened: break
                time.sleep(0.1)
        self.assertEqual(self.opened, [out]); self.assertEqual(built, [("tiny-song", "live")])
        _, s, _ = self.req("GET", "/api/show/state?setlist=fresh")
        self.assertFalse(s["opening"].get("building"))                       # now it is just loading in Live

    def test_state_knows_the_song_and_where_it_is(self):
        st, r, _ = self.req("GET", "/api/show/state?setlist=gig")
        self.assertEqual(st, 200)
        self.assertEqual(r["setlist"]["slug"], "gig")
        self.assertEqual([s["built"] for s in r["setlist"]["songs"]], [True, True])
        self.assertEqual(r["loaded"]["index"], 0)
        self.assertEqual(r["go"]["label"], "Start")
        self.assertIn("remote", r)
        self.req("POST", "/api/show/fire", {"setlist": "gig", "scene": 1})
        _, r, _ = self.req("GET", "/api/show/state?setlist=gig")
        self.assertTrue(r["live"]["playing"]); self.assertEqual(r["live"]["scene"], 1)
        self.assertEqual(r["bars_left"], SH.bars_left(2.5, r["sections"][1]["beats"], r["bpb"]))

    def test_go_walks_the_song_then_loads_the_next(self):
        n = len(LU.load_song(self.song_dir)["sections"])   # the STOP scene (LOOPS comes after it)
        _, r, _ = self.req("POST", "/api/show/go", {"setlist": "gig"})
        self.assertEqual((r["action"], r["scene"]), ("fire", 0))
        for want in range(1, n + 1):
            self.req("GET", "/api/show/state?setlist=gig")
            _, r, _ = self.req("POST", "/api/show/go", {"setlist": "gig"})
            self.assertEqual((r["action"], r["scene"]), ("fire", want))
        self.assertEqual(r["label"], "STOP")
        self.fake.playing, self.fake.slot = False, -1        # the STOP scene stopped everything
        _, r, _ = self.req("GET", "/api/show/state?setlist=gig")
        self.assertTrue(r["ended"]); self.assertEqual(r["go"]["action"], "open")
        _, r, _ = self.req("POST", "/api/show/go", {"setlist": "gig"})
        self.assertEqual(r["action"], "open")
        self.assertTrue(self.opened[-1].endswith(os.path.join("02 Tiny Song Project", "Tiny Song.als")))
        _, r, _ = self.req("GET", "/api/show/state?setlist=gig")
        # the fake Live already shows that (identical) file, so it counts as loaded: song 2, ready to start
        self.assertIsNone(r["opening"]); self.assertEqual(r["loaded"]["index"], 1); self.assertEqual(r["go"]["label"], "Start")

    def test_open_refuses_while_playing_unless_forced(self):
        self.req("POST", "/api/show/fire", {"setlist": "gig", "scene": 0})
        st, r, _ = self.req("POST", "/api/show/open", {"setlist": "gig", "i": 1})
        self.assertEqual(st, 409); self.assertIn("playing", r["error"])
        st, r, _ = self.req("POST", "/api/show/open", {"setlist": "gig", "i": 1, "force": True})
        self.assertEqual(st, 200); self.assertEqual(len(self.opened), 1)
        st, _, _ = self.req("POST", "/api/show/open", {"setlist": "gig", "i": 7})
        self.assertEqual(st, 400)

    def test_one_file_show_goes_to_the_next_song_without_loading(self):
        song = LU.load_song(self.song_dir)
        n = len(song["sections"])
        one = [f"01 · {x}" for x in LE.expected_scenes(song)[:-1]] + ["01 ■ STOP"] \
            + [f"02 · {x}" for x in LE.expected_scenes(song)[:-1]] + ["02 ■ STOP"]
        base = os.path.join(self.tmp, "out", "setlists", "One")
        os.makedirs(os.path.join(base, "One Project"), exist_ok=True)
        open(os.path.join(base, "One Project", "One.als"), "w").close()
        with open(os.path.join(self.tmp, "setlists", "one.json"), "w") as f:
            json.dump({"name": "One", "mode": "single", "songs": [{"song": "tiny-song", "lineup": "live"}, {"song": "tiny-song", "lineup": "live"}]}, f)
        with open(os.path.join(base, "show.json"), "w") as f:
            json.dump({"name": "One", "mode": "single", "files": [{"als": "One Project/One.als", "scenes": one, "songs": [
                {"i": 0, "slug": "tiny-song", "first_scene": 0, "n_sections": n},
                {"i": 1, "slug": "tiny-song", "first_scene": n + 1, "n_sections": n}]}]}, f)
        self.fake.scenes = one
        try:
            _, r, _ = self.req("GET", "/api/show/state?setlist=one")
            self.assertEqual((r["loaded"]["index"], r["loaded"]["songs_in_file"]), (0, 2))
            self.req("POST", "/api/show/fire", {"setlist": "one", "scene": n - 1})       # last section of song 1
            _, r, _ = self.req("POST", "/api/show/go", {"setlist": "one"})
            self.assertEqual((r["scene"], r["label"]), (n, "STOP"))
            self.fake.playing, self.fake.slot = False, -1
            _, r, _ = self.req("GET", "/api/show/state?setlist=one")
            self.assertEqual((r["go"]["action"], r["go"]["label"]), ("fire", "Next song"))
            _, r, _ = self.req("POST", "/api/show/go", {"setlist": "one"})
            self.assertEqual((r["action"], r["scene"]), ("fire", n + 1))               # a scene launch, not a file load
            self.assertEqual(self.opened, [])
            _, r, _ = self.req("GET", "/api/show/state?setlist=one")
            self.assertEqual((r["loaded"]["index"], r["scene"]), (1, 0))               # song 2, its first section
            _, r, _ = self.req("POST", "/api/show/fire", {"setlist": "one", "scene": 1})
            self.assertEqual(r["scene"], n + 2)                                       # taps are per song
        finally:
            self.fake.scenes = LE.expected_scenes(song)

    def test_lan_listener_needs_the_key_and_serves_only_the_show(self):
        st, r, _ = self.req("POST", "/api/show/remote", {"on": True})
        self.assertEqual(st, 200); self.assertTrue(r["on"])
        port = self.srv.RequestHandlerClass.show["remote_srv"].server_address[1]
        lan = f"http://127.0.0.1:{port}"
        st, _, _ = self.req("GET", "/api/show/state", base=lan)
        self.assertEqual(st, 403)
        st, body, h = self.req("GET", "/?k=secret-key-123", base=lan)
        self.assertEqual(st, 200); self.assertIn(b"show.js", body)
        self.assertIn("lls_show=secret-key-123", h.get("Set-Cookie"))
        ck = {"Cookie": "lls_show=secret-key-123"}
        st, r, _ = self.req("GET", "/api/show/state?setlist=gig", base=lan, headers=ck)
        self.assertEqual(st, 200); self.assertNotIn("remote", r)
        for path in ("/api/songs", "/api/band", "/static/app.js", "/index.html"):
            st, _, _ = self.req("GET", path, base=lan, headers=ck)
            self.assertEqual(st, 404, path)
        st, _, _ = self.req("POST", "/api/show/remote", {"on": False}, base=lan, headers=ck)
        self.assertEqual(st, 403)
        st, _, _ = self.req("GET", "/api/show/state", base=lan, headers={"Cookie": "lls_show=wrong"})
        self.assertEqual(st, 403)
        st, r, _ = self.req("POST", "/api/show/remote", {"on": False})
        self.assertFalse(r["on"])


if __name__ == "__main__":
    unittest.main()
