"""Sustain pedal + pitch wheel from Logic into Live MIDI clip envelopes. Run: .venv/bin/python -m unittest discover tests"""
import gzip, json, os, shutil, struct, tempfile, unittest, xml.etree.ElementTree as ET

from lls import als, logic_ctl
from lls.build import build
from tests.synth import make_song
from tests.paths import HAVE_LIVE, SAMPLES

WAIT = os.path.join(SAMPLES, "waitnotyet.logicx")


class Lanes(unittest.TestCase):
    def test_decode_record_layout(self):
        """CC: number at +12, value at +11; pitch bend: (+11 << 7) | +12, centred on 0."""
        from logic2ableton import logic_project_data as L

        def unit(status, tick, d11, d12):
            u = bytearray(32); struct.pack_into("<II", u, 0, status, tick); u[11], u[12] = d11, d12
            u[16 + 7] = 0x80  # continuation unit
            return bytes(u)
        body = unit(0xB0, L.SEQUENCE_ORIGIN_TICKS + 960, 94, 64) + unit(0xB0, L.SEQUENCE_ORIGIN_TICKS, 50, 7) \
            + unit(0xE0, L.SEQUENCE_ORIGIN_TICKS, 64, 0) + unit(0xE0, L.SEQUENCE_ORIGIN_TICKS, 127, 127) + struct.pack("<II", 0xF1, 0) + bytes(8)
        data = bytes(36) + body

        class Seq: offset, size = 0, len(body) + 4
        self.assertEqual(logic_ctl.decode_events(data, Seq),
                         [("cc64", 960, 94), ("pitch", 0, 0), ("pitch", 0, 8191)])  # CC7 (volume) ignored

    def test_slice_lane(self):
        line = [[4.0, 94], [6.0, 0], [10.0, 121]]
        self.assertEqual(logic_ctl.slice_lane(line, 0, 8, 0), [[0.0, 0], [4.0, 94], [6.0, 0]])
        self.assertEqual(logic_ctl.slice_lane(line, 5, 12, 0), [[0.0, 94], [1.0, 0], [5.0, 121]])
        self.assertEqual(logic_ctl.slice_lane([], 0, 8, 0), [[0.0, 0]])

    def test_clip_envelope_bound_to_track(self):
        track = ET.fromstring('<MidiTrack><DeviceChain><MainSequencer><ClipSlotList><ClipSlot Id="0"><ClipSlot><Value/>'
                              '</ClipSlot></ClipSlot></ClipSlotList><MidiControllers><ControllerTargets.0 Id="500"/>'
                              '<ControllerTargets.66 Id="566"/></MidiControllers></MainSequencer></DeviceChain></MidiTrack>')
        clip = ET.fromstring("<MidiClip><Envelopes><Envelopes/></Envelopes></MidiClip>")
        als.add_controller_envelope(clip, "cc64", [[0.0, 0], [1.5, 94]])
        als.add_controller_envelope(clip, "pitch", [[0.0, -100]])
        als.fill_slots(track, 1, {0: clip})
        envs = track.findall(".//ClipEnvelope")
        self.assertEqual([e.find("EnvelopeTarget/PointeeId").get("Value") for e in envs], ["566", "500"])
        self.assertEqual([(e.get("Time"), e.get("Value")) for e in envs[0].iter("FloatEvent")],
                         [("-63072000", "0.0"), ("1.5", "0.0"), ("1.5", "94.0")])
        self.assertNotIn(als._PENDING, ET.tostring(track).decode())


@unittest.skipUnless(HAVE_LIVE, "needs Ableton Live 12 (builds copy Live's template)")
class PedalInBuild(unittest.TestCase):
    def test_build_writes_pedal(self):
        tmp = tempfile.mkdtemp()
        try:
            d, song = make_song(tmp)
            for p in song["parts"]:
                if p["id"] == "bass": p["default_treatment"] = "midi-clip"
            json.dump(song, open(os.path.join(d, "song.json"), "w"))
            json.dump({"notes": [[60, 0.0, 1.0, 100], [64, 8.0, 1.0, 100]], "lanes": {"cc64": [[0.5, 127], [2.0, 0]]}},
                      open(os.path.join(d, "midi/bass.json"), "w"))
            out, _ = build(d, out_root=os.path.join(tmp, "sets"))
            root = ET.fromstring(gzip.open(out).read())
            self.assertEqual(als.validate(root), [])
            ids = {e.get("Id"): e.tag for e in root.iter() if e.tag.startswith("ControllerTargets.")}
            targets = [ids.get(e.find("EnvelopeTarget/PointeeId").get("Value")) for e in root.iter("ClipEnvelope")
                       if e.find("EnvelopeTarget/PointeeId").get("Value") in ids]
            self.assertIn("ControllerTargets.66", targets)
        finally:
            shutil.rmtree(tmp)


@unittest.skipUnless(os.path.isdir(WAIT), "needs the WaitNotYet sample project")
class WaitNotYet(unittest.TestCase):
    def test_ambient_mood_pedal(self):
        lanes = logic_ctl.track_lanes(WAIT)["Ambient Mood (Analog Lab)"]
        self.assertEqual(lanes["cc64"][:3], [[116.0, 94], [119.53125, 0], [119.819792, 94]])  # intro (beats 4-116): no pedal
        self.assertTrue(all(-600 < v < 600 for _, v in lanes["pitch"]))  # a slight wobble around centre


if __name__ == "__main__":
    unittest.main()
