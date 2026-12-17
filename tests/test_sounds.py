"""Sound alternates (lls.sounds): naming rules, what lls.build writes (muted clone tracks), and /api/stage/sound[s] against a fake Live.
Run: python -m unittest tests.test_sounds"""
import json, os, plistlib, shutil, sys, tempfile, threading, time, unittest, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lls import als, live_engine as LE, live_osc, lineup as LU, sounds as SN  # noqa: E402
from lls.ui import server  # noqa: E402
from tests.paths import HAVE_LIVE  # noqa: E402
from tests.test_live_engine import FakeLive, free_port, setup_song  # noqa: E402

LIVE = "live"
ALTS = [{"preset": "Warm Pad", "state": "instruments/bass.alt1.aupreset"}, {"preset": "Glass", "state": "instruments/bass.alt2.aupreset"}]


def aupreset(name):
    return plistlib.dumps({"name": name, "Controller State": b"x" * 32, "data": b"", "manufacturer": 1, "subtype": 2, "type": 3, "version": 0})


def with_alternates(song_dir, alts=ALTS):
    """Make the fixture's live bass an Analog Lab part with alternates (state files are placeholders: nothing loads them here)."""
    os.makedirs(os.path.join(song_dir, "instruments"), exist_ok=True)
    for f, name in [("bass.aupreset", "Main")] + [(os.path.basename(a["state"]), a["preset"]) for a in alts]:
        open(os.path.join(song_dir, "instruments", f), "wb").write(aupreset(name))
    p = os.path.join(song_dir, "song.json"); s = json.load(open(p))
    bass = next(x for x in s["parts"] if x["id"] == "bass")
    bass["instrument"] = {"type": "analoglab", "preset": "Main", "state": "instruments/bass.aupreset"}
    bass["alternates"] = alts
    json.dump(s, open(p, "w"))


class Rules(unittest.TestCase):
    def test_names_round_trip(self):
        n = SN.alt_name("Matt · Lead", 2, "Da Fonk")
        self.assertEqual(n, "Matt · Lead ~2 Da Fonk")
        self.assertEqual(SN.split_name(n), ("Matt · Lead", 2))
        self.assertEqual(SN.split_name("Matt · Lead"), ("Matt · Lead", 0))
        self.assertEqual(SN.split_name("Loop 1 · Matt"), ("Loop 1 · Matt", 0))

    def test_alternates_are_filtered(self):
        al = {"instrument": {"type": "analoglab"}, "alternates": [{"preset": "A", "state": "a"}, {"preset": "B"}, "junk", {"preset": "C", "state": "c"},
                                                                  {"preset": "D", "state": "d"}, {"preset": "E", "state": "e"}]}
        self.assertEqual([a["preset"] for a in SN.alternates(al)], ["A", "C", "D"])             # malformed dropped, at most MAX_ALTS
        self.assertEqual(SN.alternates({"instrument": {"type": "logic-builtin"}, "alternates": al["alternates"]}), [])   # Analog Lab parts only
        self.assertEqual(SN.alternates({}), [])
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "c"), "w").write("x")
            self.assertEqual([a["preset"] for a in SN.alternates(al, d)], ["C"])                 # with a folder: files that exist

    def test_pick_active(self):
        self.assertEqual(SN.pick_active([False, True, True]), 0)
        self.assertEqual(SN.pick_active([True, False, True]), 1)
        self.assertEqual(SN.pick_active([True, True, True], remembered=2), 2)    # the whole part is muted: the sound chosen last
        self.assertEqual(SN.pick_active([True, True], remembered=9), 0)
        self.assertEqual(SN.pick_active([None, False]), 1)

    def test_pool_and_copy(self):
        with tempfile.TemporaryDirectory() as root:
            for slug, preset in (("one", "Alpha"), ("two", "Beta"), ("three", "Alpha")):
                d = os.path.join(root, slug); os.makedirs(os.path.join(d, "instruments"))
                open(os.path.join(d, "instruments", "p.aupreset"), "wb").write(aupreset(preset))
                json.dump({"title": slug.title(), "parts": [{"id": "p", "name": "Pad", "instrument": {"type": "analoglab", "preset": preset,
                           "state": "instruments/p.aupreset"}}]}, open(os.path.join(d, "song.json"), "w"))
            got = SN.pool(root)
            self.assertEqual(sorted(x["preset"] for x in got), ["Alpha", "Beta"])        # the same state in two songs shows once
            rel = SN.copy_state(os.path.join(root, "two"), "p", got[0]["state"])
            self.assertEqual(rel, "instruments/p.alt1.aupreset")
            self.assertEqual(SN.copy_state(os.path.join(root, "two"), "p", got[0]["state"]), "instruments/p.alt2.aupreset")
            self.assertTrue(os.path.isfile(os.path.join(root, "two", rel)))


class Fixture:
    @classmethod
    def fixture(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lls-sounds-")
        cls.song_dir = setup_song(cls.tmp)
        with_alternates(cls.song_dir)
        cls.song = LU.load_song(cls.song_dir); cls.band = LU.load_band(os.path.join(cls.tmp, "band.json"))


class Planning(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.fixture()

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_groups_follow_the_lineup(self):
        res = LU.resolve(self.song, self.band, LIVE)
        g = SN.groups(self.song, self.band, res)
        self.assertEqual(list(g), ["bass"])
        self.assertEqual(g["bass"]["names"], ["Matt · Bass", "Matt · Bass ~1 Warm Pad", "Matt · Bass ~2 Glass"])
        self.assertEqual(g["bass"]["labels"], ["Main", "Warm Pad", "Glass"])
        self.assertEqual(g["bass"]["who"], "matt")
        self.assertEqual(SN.groups(self.song, self.band, LU.resolve(self.song, self.band, "default")), {})   # nobody plays it live there

    def test_expected_tracks_list_the_alternates_next_to_the_main_track(self):
        names, by_part = LE.expected_tracks(self.song, self.band, LIVE)
        i = names.index("Matt · Bass")
        self.assertEqual(names[i:i + 3], ["Matt · Bass", "Matt · Bass ~1 Warm Pad", "Matt · Bass ~2 Glass"])
        self.assertEqual(by_part["bass"], names[i:i + 3])

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_build_writes_muted_clones_with_the_main_tracks_slots(self):
        from lls.build import build
        out, report = build(self.song_dir, LIVE, out_root=os.path.join(self.tmp, "sets"), band_path=os.path.join(self.tmp, "band.json"))
        root = als.load_gz(out)
        self.assertEqual(als.validate(root), [])
        ls = root.find("LiveSet")
        tracks = {t.find("Name/EffectiveName").get("Value"): t for t in ls.find("Tracks")}
        names, _ = LE.expected_tracks(self.song, self.band, LIVE)
        self.assertEqual(sorted(k for k, t in tracks.items() if t.tag in ("MidiTrack", "AudioTrack")), sorted(names))
        speaker = lambda t: t.find("DeviceChain/Mixer/Speaker/Manual").get("Value")
        self.assertEqual(speaker(tracks["Matt · Bass"]), "true")
        self.assertEqual([speaker(tracks[n]) for n in ("Matt · Bass ~1 Warm Pad", "Matt · Bass ~2 Glass")], ["false", "false"])   # muted
        slots = lambda t: [s.find("HasStop").get("Value") for s in t.find("DeviceChain/MainSequencer/ClipSlotList")]
        self.assertEqual(slots(tracks["Matt · Bass ~1 Warm Pad"]), slots(tracks["Matt · Bass"]))
        ids = [e.get("Id") for e in root.iter("MidiTrack")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue([r for r in report if r[1] == "sound-alternates"])

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_a_missing_state_file_is_skipped_with_a_warning(self):
        from lls.build import build
        os.remove(os.path.join(self.song_dir, "instruments", "bass.alt2.aupreset"))
        try:
            out, _ = build(self.song_dir, LIVE, out_root=os.path.join(self.tmp, "sets3"), band_path=os.path.join(self.tmp, "band.json"))
            names = [t.find("Name/EffectiveName").get("Value") for t in als.load_gz(out).find("LiveSet/Tracks")]
            self.assertIn("Matt · Bass ~1 Warm Pad", names); self.assertNotIn("Matt · Bass ~2 Glass", names)
            self.assertEqual(LE.expected_tracks(LU.load_song(self.song_dir), self.band, LIVE)[0].count("Matt · Bass ~2 Glass"), 0)   # same count
        finally:
            open(os.path.join(self.song_dir, "instruments", "bass.alt2.aupreset"), "wb").write(aupreset("Glass"))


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
        cls.main, cls.alt1, cls.alt2 = (cls.tracks.index(n) for n in ("Matt · Bass", "Matt · Bass ~1 Warm Pad", "Matt · Bass ~2 Glass"))

    @classmethod
    def tearDownClass(cls):
        server.set_remote(cls.srv.RequestHandlerClass, False)
        cls.srv.shutdown(); cls.srv.server_close(); cls.link.close(); cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if cls._lu is None: sys.modules.pop("lls.lineup", None)
        else: sys.modules["lls.lineup"] = cls._lu

    def setUp(self):
        self.fake.mute.clear(); self.fake.slots.clear(); self.fake.arm.clear(); self.fake.inputs.clear(); self.fake.log.clear()
        self.fake.mute.update({self.alt1: 1, self.alt2: 1})          # as built: the alternates start muted
        self.srv.RequestHandlerClass.show.get("sound_pick", {}).clear()      # the server's memory of the sound chosen last
        self.link.names_at = 0

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=20) as resp: return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def muted(self, want, tries=40):
        """The fake Live handles OSC on its own thread and sets are not acknowledged: wait (briefly) for the mutes to land."""
        got = None
        for _ in range(tries):
            got = [self.fake.mute.get(i) for i in (self.main, self.alt1, self.alt2)]
            if got == want: break
            time.sleep(0.025)
        return got

    def sounds(self, **kw):
        q = "&".join(f"{k}={v}" for k, v in {"slug": "tiny-song", "lineup": LIVE, "who": "matt", **kw}.items())
        return self.req("GET", "/api/stage/sounds?" + q)

    def pick(self, k, **kw):
        return self.req("POST", "/api/stage/sound", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "part": "bass", "k": k, **kw})

    def test_lists_the_players_sounds_and_which_one_is_on(self):
        st, r = self.sounds()
        self.assertEqual(st, 200)
        (p,) = r["parts"]
        self.assertEqual((p["part"], p["name"], p["active"], p["loaded"]), ("bass", "Bass", 0, True))
        self.assertEqual([(v["k"], v["label"], v["here"]) for v in p["variants"]], [(0, "Main", True), (1, "Warm Pad", True), (2, "Glass", True)])
        self.assertEqual(self.sounds(who="nobody")[1]["parts"], [])

    def test_picking_a_sound_mutes_the_others(self):
        self.assertEqual(self.pick(2)[0], 200)
        self.assertEqual(self.muted([1, 1, 0]), [1, 1, 0])
        self.assertEqual(self.sounds()[1]["parts"][0]["active"], 2)
        self.pick(0)
        self.assertEqual(self.muted([0, 1, 1]), [0, 1, 1])
        self.assertEqual(self.sounds()[1]["parts"][0]["active"], 0)

    def test_picking_errors(self):
        self.assertEqual(self.pick(7)[0], 400)
        self.assertEqual(self.pick(True)[0], 400)
        self.assertEqual(self.pick(1, part="nope")[0], 404)
        self.assertEqual(self.pick(1, who="nobody")[0], 404)

    def test_a_pad_unmuting_the_part_leaves_the_unchosen_alternates_muted(self):
        self.pick(1)
        pad = lambda mute: self.req("POST", "/api/stage/pad", {"slug": "tiny-song", "lineup": LIVE, "part": "bass", "mute": mute})
        self.assertEqual(pad(True)[0], 200)
        self.assertEqual(self.muted([1, 1, 1]), [1, 1, 1])
        self.assertEqual(self.sounds()[1]["parts"][0]["active"], 1)               # all muted: the sound chosen last is still the one
        self.assertEqual(pad(False)[0], 200)
        self.assertEqual(self.muted([1, 0, 1]), [1, 0, 1])

    def test_the_pool_lists_sounds_and_copying_one_makes_a_new_alternate_file(self):
        st, pool = self.req("GET", "/api/sounds/pool")
        self.assertEqual(st, 200)
        self.assertEqual([x["preset"] for x in pool], ["Main"])
        self.assertNotIn("state", pool[0])                                        # no file paths over the API
        st, r = self.req("POST", "/api/songs/tiny-song/sound-copy", {"part": "bass", "key": pool[0]["key"]})
        self.assertEqual((st, r["preset"], r["state"]), (200, "Main", "instruments/bass.alt3.aupreset"))
        self.assertTrue(os.path.isfile(os.path.join(self.song_dir, r["state"])))
        os.remove(os.path.join(self.song_dir, r["state"]))
        self.assertEqual(self.req("POST", "/api/songs/tiny-song/sound-copy", {"part": "bass", "key": "nope"})[0], 404)
        self.assertEqual(self.req("POST", "/api/songs/tiny-song/sound-copy", {"part": "vox", "key": pool[0]["key"]})[0], 400)   # not Analog Lab

    def test_loops_record_the_sound_that_is_on(self):
        lane = self.tracks.index("Loop 1 · Matt")
        self.pick(2)
        self.req("POST", "/api/stage/loop", {"slug": "tiny-song", "lineup": LIVE, "who": "matt", "k": 1, "action": "tap", "section": 1})
        want = LE.LP.source_for(LE.LP.sources(self.song, self.band, LU.resolve(self.song, self.band, LIVE))["matt"], 1)
        self.assertEqual(want, "Matt · Bass")                                      # the plan names the main track...
        self.assertEqual(self.fake.inputs[lane], "Matt · Bass ~2 Glass")           # ...the lane records the variant that sounds


if __name__ == "__main__":
    unittest.main()
