"""Loop lanes (lls.loops): naming rules, what lls.build writes, the show-set merge, and /api/stage/loop[s] against a fake Live.
Run: python -m unittest tests.test_loops"""
import json, os, shutil, sys, tempfile, threading, unittest, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lls import als, live_engine as LE, live_osc, loops as LP  # noqa: E402
from lls import lineup as LU  # noqa: E402
from lls.ui import server  # noqa: E402
from tests.paths import HAVE_LIVE  # noqa: E402
from tests.test_live_engine import FakeLive, band_json, free_port, setup_song  # noqa: E402

LIVE = "live"


class Rules(unittest.TestCase):
    def test_lane_count_and_names(self):
        band = {"performers": [{"id": "a", "name": "Ann"}, {"id": "b", "name": "Bo", "loops": 3}, {"id": "c", "loops": 0},
                               {"id": "d", "loops": 99}, {"id": "e", "loops": True}]}
        self.assertEqual([LP.lane_count(band, w) for w in "abcde"], [2, 3, 0, 4, 2])
        self.assertEqual(LP.lane_names(band, ["a", "b"]), ["Loop 1 · Ann", "Loop 2 · Ann", "Loop 1 · Bo", "Loop 2 · Bo", "Loop 3 · Bo"])
        self.assertTrue(LP.is_lane("Loop 1 · Ann")); self.assertFalse(LP.is_lane("Loops of Fun")); self.assertFalse(LP.is_lane("Vocal (live: Ann)"))

    def test_options_switch_it_off(self):
        self.assertTrue(LP.enabled({})); self.assertTrue(LP.enabled({"options": {"cues": True}}))
        self.assertFalse(LP.enabled({"options": {"loops": False}}))
        self.assertEqual(LE.expected_scenes({"sections": [{"name": "A", "start": 0}], "time_signature": [4, 4], "options": {"loops": False}}), ["A (bar 1)", "STOP"])

    def test_source_for_prefers_what_is_live_in_the_section(self):
        srcs = [("Matt · Pad", [0, 1, 2, 3]), ("Matt · Lead", [2, 3])]
        self.assertEqual(LP.source_for(srcs), "Matt · Pad")
        self.assertEqual(LP.source_for(srcs, 3), "Matt · Pad")     # both live there: the one live most
        self.assertEqual(LP.source_for([("a", [0]), ("b", [1])], 1), "b")
        self.assertEqual(LP.source_for([("a", [0]), ("b", [1, 2])], 0), "a")
        self.assertIsNone(LP.source_for([]))


class Fixture:
    @classmethod
    def fixture(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lls-loops-")
        cls.song_dir = setup_song(cls.tmp)
        cls.song = LU.load_song(cls.song_dir); cls.band = LU.load_band(os.path.join(cls.tmp, "band.json"))


class Planning(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.fixture()

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_sources_of_the_live_lineup(self):
        res = LU.resolve(self.song, self.band, LIVE)
        src = LP.sources(self.song, self.band, res)
        self.assertEqual(list(src), ["matt"])
        self.assertEqual([n for n, _ in src["matt"]], ["Vocal (live: Matt)", "Matt · ⚠ Bass"])
        names, _ = LE.expected_tracks(self.song, self.band, LIVE)
        self.assertEqual(names[-3:], ["Loop 1 · Matt", "Loop 2 · Matt", "Click"])
        self.assertTrue(all(n in names for n, _ in src["matt"]))
        # no live performer, no lanes
        names, _ = LE.expected_tracks(self.song, self.band, "default")
        self.assertFalse([n for n in names if LP.is_lane(n)])

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_build_writes_lanes_that_loop_through_sections(self):
        from lls.build import build
        out, report = build(self.song_dir, LIVE, out_root=os.path.join(self.tmp, "sets"), band_path=os.path.join(self.tmp, "band.json"))
        root = als.load_gz(out); ls = root.find("LiveSet")
        self.assertEqual(als.validate(root), [])
        scenes = [s.find("Name").get("Value") for s in ls.find("Scenes")]
        self.assertEqual(scenes[-2:], ["STOP", "LOOPS"])
        lanes = [t for t in ls.find("Tracks") if t.tag == "AudioTrack" and LP.is_lane(t.find("Name/EffectiveName").get("Value"))]
        self.assertEqual(len(lanes), 2)
        stop = len(self.song["sections"])
        for t in lanes:
            ms = t.find("DeviceChain/MainSequencer")
            self.assertEqual(ms.find("MonitoringEnum").get("Value"), str(als.MONITOR_OFF))
            self.assertEqual(ms.find("Recorder/IsArmed").get("Value"), "true")
            self.assertEqual(t.find("DeviceChain/AudioInputRouting/Target").get("Value"), "AudioIn/None")
            slots = ms.find("ClipSlotList")
            self.assertEqual(len(slots), len(scenes))
            self.assertEqual([s.find("HasStop").get("Value") for s in slots],
                             ["true" if i in (stop, stop + 1) else "false" for i in range(len(scenes))])
            self.assertEqual([i for i, s in enumerate(slots) if len(s.find("ClipSlot/Value"))], [])    # empty: the player records
        # every other track still stops on any scene launch
        other = next(t for t in ls.find("Tracks") if t.find("Name/EffectiveName").get("Value") == "Click")
        self.assertTrue(all(s.find("HasStop").get("Value") == "true" for s in other.find("DeviceChain/MainSequencer/ClipSlotList")))
        self.assertTrue(any(r[1] == "loop-lane" for r in report))

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_loops_off_builds_the_old_set(self):
        from lls.build import build
        s = json.load(open(os.path.join(self.song_dir, "song.json"))); s.setdefault("options", {})["loops"] = False
        json.dump(s, open(os.path.join(self.song_dir, "song.json"), "w"))
        try:
            out, _ = build(self.song_dir, LIVE, out_root=os.path.join(self.tmp, "sets2"), band_path=os.path.join(self.tmp, "band.json"))
            ls = als.load_gz(out).find("LiveSet")
            self.assertEqual([x.find("Name").get("Value") for x in ls.find("Scenes")][-1], "STOP")
            self.assertFalse([t for t in ls.find("Tracks") if LP.is_lane(t.find("Name/EffectiveName").get("Value"))])
        finally:
            s["options"].pop("loops"); json.dump(s, open(os.path.join(self.song_dir, "song.json"), "w"))


class Api(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._lu = sys.modules.get("lls.lineup"); sys.modules["lls.lineup"] = LU
        cls.fixture()
        cls.tracks, _ = LE.expected_tracks(cls.song, cls.band, LIVE)
        cls.reply = free_port()
        cls.fake = FakeLive(cls.reply, scenes=LE.expected_scenes(cls.song), tracks=cls.tracks)
        cls.link = LE.LiveLink(factory=lambda: live_osc.Live(timeout=0.4, port=cls.fake.port, reply_port=cls.reply))
        cls.srv = server.make_server(cls.tmp, 0, quiet=True, open_cmd=["true"], live_link=cls.link,
                                     remote_port=0, remote_host="127.0.0.1", remote_cfg={"key": "secret-key-123", "on": False})
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.row = len(cls.song["sections"]) + 1                      # the LOOPS scene
        cls.lane1, cls.lane2 = cls.tracks.index("Loop 1 · Matt"), cls.tracks.index("Loop 2 · Matt")

    @classmethod
    def tearDownClass(cls):
        server.set_remote(cls.srv.RequestHandlerClass, False)
        cls.srv.shutdown(); cls.srv.server_close(); cls.link.close(); cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if cls._lu is None: sys.modules.pop("lls.lineup", None)
        else: sys.modules["lls.lineup"] = cls._lu

    def setUp(self):
        self.fake.slots.clear(); self.fake.arm.clear(); self.fake.inputs.clear(); self.fake.log.clear()
        self.link.names_at = 0

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=20) as resp: return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def loops(self, **kw):
        q = "&".join(f"{k}={v}" for k, v in {"slug": "tiny-song", "lineup": LIVE, "who": "matt", **kw}.items())
        return self.req("GET", "/api/stage/loops?" + q)

    def tap(self, k=1, **kw):
        return self.req("POST", "/api/stage/loop", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "k": k, "action": "tap", **kw})

    def test_lists_the_players_lanes(self):
        st, r = self.loops()
        self.assertEqual(st, 200)
        self.assertEqual([(x["k"], x["state"], x["queued"]) for x in r["lanes"]], [(1, "empty", False), (2, "empty", False)])
        self.assertIn(r["source"], ("Vocal (live: Matt)", "Matt · ⚠ Bass"))
        self.assertEqual(self.loops(who="nobody")[1]["lanes"], [])

    def test_one_button_cycles_record_play_stop_play(self):
        st, _ = self.tap(1, section=0)
        self.assertEqual(st, 200)
        want = LP.source_for(LP.sources(self.song, self.band, LU.resolve(self.song, self.band, LIVE))["matt"], 0)
        self.assertEqual(self.fake.inputs[self.lane1], want)                      # pointed at the player's sound first
        self.assertTrue(self.fake.arm[self.lane1])
        self.assertIn(("/live/clip_slot/fire", (self.lane1, self.row)), self.fake.log)
        state = lambda: self.loops()[1]["lanes"][0]["state"]
        self.assertEqual(state(), "recording")
        self.tap(1); self.assertEqual(state(), "playing")                          # second tap closes the loop and plays it
        self.tap(1); self.assertEqual(state(), "stopped")                          # toggled off
        self.assertTrue(self.loops()[1]["lanes"][0]["state"] == "stopped")
        self.tap(1); self.assertEqual(state(), "playing")                          # and on again
        self.assertEqual(self.loops()[1]["lanes"][1]["state"], "empty")           # lane 2 is a separate layer, untouched

    def test_clear_empties_the_lane(self):
        self.tap(2); self.tap(2)
        self.assertEqual(self.loops()[1]["lanes"][1]["state"], "playing")
        self.assertEqual(self.req("POST", "/api/stage/loop", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "k": 2, "action": "clear"})[0], 200)
        self.assertEqual(self.loops()[1]["lanes"][1]["state"], "empty")

    def test_source_follows_the_section_on_a_shared_keyboard(self):
        res = LU.resolve(self.song, self.band, LIVE)
        srcs = LP.sources(self.song, self.band, res)["matt"]
        sec = next(i for i, _ in enumerate(self.song["sections"]) if LP.source_for(srcs, i) == "Matt · ⚠ Bass")
        self.tap(1, section=sec)
        self.assertEqual(self.fake.inputs[self.lane1], "Matt · ⚠ Bass")

    def test_errors(self):
        self.assertEqual(self.req("POST", "/api/stage/loop", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "k": 9, "action": "tap"})[0], 409)
        self.assertEqual(self.req("POST", "/api/stage/loop", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "k": 1, "action": "dance"})[0], 400)
        self.assertEqual(self.tap(1, who="nobody")[0], 409)


if __name__ == "__main__":
    unittest.main()
