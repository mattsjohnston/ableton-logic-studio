import json, os, shutil, tempfile, unittest
from lls import setlist
from tests.synth import make_song

from tests.paths import SAMPLE, HAVE_SAMPLE, HAVE_LIVE


class Setlist(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        make_song(self.tmp, "tiny-song", "Tiny Song")
        make_song(self.tmp, "second", "Second: Tune")
        json.dump({"schema": 1, "performers": [{"id": "matt", "name": "Matt", "roles": ["vocal"], "rigs": []}]},
                  open(os.path.join(self.tmp, "band.json"), "w"))
        os.makedirs(os.path.join(self.tmp, "setlists"))
        self.sl = os.path.join(self.tmp, "setlists", "show.json")
        json.dump({"name": "show", "band": "band.json", "songs": [
            {"song": "tiny-song", "lineup": "default", "notes": "Open <loud>"},
            {"song": "second"}]}, open(self.sl, "w"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_build(self):
        r = setlist.build_setlist(self.sl, out_root=os.path.join(self.tmp, "out"), m4a=False)
        names = sorted(os.listdir(r["dir"]))
        self.assertIn("01 Tiny Song Project", names)
        self.assertIn("02 Second- Tune Project", names)
        self.assertNotIn(".staging", names)
        self.assertTrue(os.path.isfile(os.path.join(r["dir"], "01 Tiny Song Project", "Tiny Song.als")))
        self.assertTrue(os.path.isfile(os.path.join(r["dir"], "fallback", "01 Tiny Song.wav")))
        self.assertTrue(os.path.isfile(os.path.join(r["dir"], "fallback", "02 Second- Tune click-left.wav")))
        md = open(r["running_order"]).read()
        self.assertIn("## 01. Tiny Song", md)
        self.assertIn("120 BPM", md)
        self.assertIn("| 1 | Verse |", md)
        self.assertIn("| 3 | Chorus |", md)  # 8 beats = 2 bars -> bar 3
        h = open(os.path.join(r["dir"], "running-order.html")).read()
        self.assertIn("Open &lt;loud&gt;", h)
        self.assertIn("@media print", h)
        rep = open(os.path.join(r["dir"], "fallback", "fallback-report.md")).read()
        self.assertIn("Missing from fallback", rep)

    def test_empty_setlist_rejected(self):
        json.dump({"name": "x", "songs": []}, open(self.sl, "w"))
        with self.assertRaises(ValueError): setlist.load(self.sl)

    @unittest.skipUnless(HAVE_SAMPLE, "sample project not present (samples/ or $LLS_SAMPLE_PROJECT)")
    def test_sample_song(self):
        from lls.ingest import ingest
        shutil.rmtree(os.path.join(self.tmp, "songs", "second"))
        ingest(SAMPLE, os.path.join(self.tmp, "songs", "thoughts-for-the-night"))
        json.dump({"name": "s", "songs": [{"song": "thoughts-for-the-night"}]}, open(self.sl, "w"))
        r = setlist.build_setlist(self.sl, out_root=os.path.join(self.tmp, "out"), m4a=False)
        self.assertTrue(r["fallback"][0]["included"])
        self.assertTrue(r["fallback"][0]["missing"])  # MIDI-only parts without stems


class Modes(unittest.TestCase):
    """mode: per-song / single / blocks -> which songs share a Live file; single/blocks merge them (lls.showset)."""
    def test_groups(self):
        sl = {"songs": [{"song": "a"}, {"song": "b", "break_after": True}, {"song": "c"}, {"song": "d", "break_after": True}]}
        self.assertEqual(setlist.groups(sl), [[0], [1], [2], [3]])
        self.assertEqual(setlist.groups({**sl, "mode": "single"}), [[0, 1, 2, 3]])
        self.assertEqual(setlist.groups({**sl, "mode": "blocks"}), [[0, 1], [2, 3]])   # a break after the last song is ignored

    @unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
    def test_single_file_show(self):
        from lls import als, showset
        tmp = tempfile.mkdtemp()
        try:
            make_song(tmp, "tiny-song", "Tiny Song"); make_song(tmp, "second", "Second")
            band = {"schema": 1, "performers": [{"id": "matt", "name": "Matt", "roles": ["keys"], "rigs": [
                {"id": "k", "kind": "keys", "midi_port": None, "midi_channel": 1}]}]}
            json.dump(band, open(os.path.join(tmp, "band.json"), "w"))
            sp = os.path.join(tmp, "songs", "second", "song.json"); song = json.load(open(sp))
            song["lineups"]["live"] = {"name": "Live", "performers": ["matt"], "assignments": {
                "bass": {"treatment": "live-midi", "performer": "matt", "rig": "k"}}}
            json.dump(song, open(sp, "w"))
            os.makedirs(os.path.join(tmp, "setlists"))
            p = os.path.join(tmp, "setlists", "one.json")
            json.dump({"name": "One", "mode": "single", "songs": [{"song": "tiny-song"}, {"song": "second", "lineup": "live"}]}, open(p, "w"))
            r = setlist.build_setlist(p, out_root=os.path.join(tmp, "out"), fallback=False)
            self.assertEqual(sorted(x for x in os.listdir(r["dir"]) if x.endswith("Project")), ["One Project"])
            man = json.load(open(os.path.join(r["dir"], "show.json")))
            self.assertEqual(man["mode"], "single"); self.assertEqual(len(man["files"]), 1)
            f = man["files"][0]
            n1 = f["songs"][0]["n_sections"]
            self.assertEqual([x["first_scene"] for x in f["songs"]], [0, n1 + 1])
            self.assertEqual(f["scenes"][n1], "01 ■ STOP · end of Tiny Song")
            self.assertTrue(f["scenes"][n1 + 1].startswith("02 Second ▸ "))
            root = als.load_gz(os.path.join(r["dir"], f["als"]))
            self.assertEqual(als.validate(root), [])
            names = [t.find("Name/EffectiveName").get("Value") for t in root.find("LiveSet/Tracks") if t.tag != "ReturnTrack"]
            self.assertEqual(names.count("Click"), 1)                      # merged: one click track for the whole show
            self.assertIn("01 Pad", names); self.assertIn("02 Pad", names)
            click = next(t for t in root.find("LiveSet/Tracks") if t.find("Name/EffectiveName").get("Value") == "Click")
            slots = click.find("DeviceChain/MainSequencer/ClipSlotList")
            self.assertEqual(len(slots), len(f["scenes"]))
            has = [len(s.find("ClipSlot/Value")) > 0 for s in slots]
            self.assertTrue(has[0] and has[n1 + 1]); self.assertFalse(has[n1])   # STOP rows stay empty
            keys = next(t for t in root.find("LiveSet/Tracks") if t.find("Name/EffectiveName").get("Value").startswith("02 Matt"))
            self.assertEqual(keys.find("DeviceChain/MainSequencer/Recorder/IsArmed").get("Value"), "true")
            ks = keys.find("DeviceChain/MainSequencer/ClipSlotList")
            other = [ks[i].find("ClipSlot/Value/MidiClip/Name") for i in range(n1 + 1)]
            self.assertTrue(all(c is not None and c.get("Value") == "(other song)" for c in other))  # silent in song 1
            for fr in root.iter("FileRef"):
                rel = fr.find("RelativePath").get("Value") or ""
                if fr.find("RelativePathType").get("Value") == "1" and rel.startswith("Samples/"):
                    self.assertTrue(os.path.isfile(os.path.join(r["dir"], "One Project", rel)), rel)
            self.assertEqual(showset.scene_names(os.path.join(r["dir"], f["als"])), f["scenes"])
            # loop lanes: one shared set, first met in song 2, one LOOPS scene after the last song, stop buttons only on STOP rows
            self.assertEqual(f["scenes"][-1], "LOOPS"); self.assertEqual(f["scenes"].count("LOOPS"), 1)
            lanes = [t for t in root.find("LiveSet/Tracks") if t.find("Name/EffectiveName").get("Value").startswith("Loop ")]
            self.assertEqual([t.find("Name/EffectiveName").get("Value") for t in lanes], ["Loop 1 · Matt", "Loop 2 · Matt"])
            stops = {x["first_scene"] + x["n_sections"] for x in f["songs"]} | {len(f["scenes"]) - 1}   # each STOP row + LOOPS
            for t in lanes:
                ls_ = t.find("DeviceChain/MainSequencer/ClipSlotList")
                self.assertEqual(len(ls_), len(f["scenes"]))
                self.assertEqual({i for i, sl in enumerate(ls_) if sl.find("HasStop").get("Value") == "true"}, stops)
                self.assertEqual(t.find("DeviceChain/MainSequencer/MonitoringEnum").get("Value"), str(als.MONITOR_OFF))
            ids_ = [t.get("Id") for t in root.find("LiveSet/Tracks")]
            self.assertEqual(len(ids_), len(set(ids_)))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
