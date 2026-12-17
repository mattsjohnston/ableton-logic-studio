"""lls.live_open: cold-start-safe 'open in Live' (fake Live: a Popen stub that appends to a temp Log.txt)."""
import os, tempfile, unittest

from lls import live_open as LO


class FakeLive:
    def __init__(self, log, running=False, drop=0):
        self.log, self.running, self.drop, self.calls = log, running, drop, []

    def popen(self, cmd, **kw):
        self.calls.append(cmd[3:])
        with open(self.log, "a") as f:
            if not cmd[3:]:                       # `open -a Live`: Live starts and loads its default set
                self.running = True
                f.write('info: Loading document "/x/DefaultLiveSet.als"\ninfo: Loaded document was created by Live\n')
            elif self.drop:                       # document lost (startup dialog etc.)
                self.drop -= 1
            else:
                f.write(f'info: Loading document "{cmd[3]}"\n')


class OpenSet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "Live 12.4.7", "Log.txt")
        os.makedirs(os.path.dirname(self.log))
        with open(self.log, "w") as f: f.write("old: Loading document \"/old.als\"\n")
        self.als = os.path.realpath(os.path.join(self.tmp, "Song 1.als"))
        with open(self.als, "w"): pass

    def run_open(self, live, **kw):
        watch = lambda: LO.LogWatch(os.path.join(self.tmp, "Live */Log.txt"))
        return LO.open_set(self.als, "/Applications/Ableton Live 12 Suite.app", running=lambda app: live.running, popen=live.popen, watch=watch,
                           sleep=lambda s: None, startup_timeout=0, confirm_timeout=0, settle=0, **kw)

    def test_cold_start_launches_live_alone_first(self):
        live = FakeLive(self.log)
        self.assertTrue(self.run_open(live))
        self.assertEqual(live.calls, [[], [self.als]])

    def test_running_live_gets_the_set_directly(self):
        live = FakeLive(self.log, running=True)
        self.assertTrue(self.run_open(live))
        self.assertEqual(live.calls, [[self.als]])

    def test_dropped_open_is_resent(self):
        live = FakeLive(self.log, running=True, drop=1)
        self.assertTrue(self.run_open(live))
        self.assertEqual(live.calls, [[self.als], [self.als]])

    def test_gives_up_after_attempts(self):
        live = FakeLive(self.log, running=True, drop=99)
        self.assertFalse(self.run_open(live, attempts=2))
        self.assertEqual(len(live.calls), 2)

    def test_save_prompt_is_answered_only_when_asked_to(self):
        calls = []
        for flag in (False, True):
            live = FakeLive(self.log, running=True)
            self.run_open(live, discard_prompt=flag, dismiss=lambda: calls.append(flag))
        import time; time.sleep(0.2)
        self.assertEqual(calls, [True])                      # once, and only for the run that asked

    def test_looks_built(self):
        self.assertTrue(LO.looks_built(["Vocal", "Click", "Cues"], ["Verse (bar 1)", "STOP", "LOOPS"]))
        self.assertTrue(LO.looks_built(["Click"], ["01 Song ▸ Verse", "01 ■ STOP · end of Song"]))      # a whole-show set
        self.assertFalse(LO.looks_built(["1-MIDI", "2-MIDI", "3-Audio", "4-Audio"], ["", "", ""]))       # Live's default set: never discard
        self.assertFalse(LO.looks_built(None, None)); self.assertFalse(LO.looks_built(["Click"], ["A", "B"]))

    def test_dismiss_presses_d_only_once_a_dialog_is_there(self):
        replies = iter(["none", "none", "dialog"]); log = []
        def run(cmd, **kw):
            log.append(cmd[-1])
            class R: returncode = 0; stderr = ""
            R.stdout = next(replies) if "AXDialog" in cmd[-1] else ""
            return R
        self.assertTrue(LO.dismiss_save_prompt(timeout=5, run=run, sleep=lambda s: None))
        self.assertEqual(sum('keystroke "d"' in c for c in log), 1)
        self.assertEqual(sum("AXDialog" in c for c in log), 3)

    def test_dismiss_gives_up_quietly_without_a_dialog_or_permission(self):
        quiet = lambda cmd, **kw: type("R", (), {"returncode": 0, "stdout": "none", "stderr": ""})()
        self.assertFalse(LO.dismiss_save_prompt(timeout=0.01, run=quiet, sleep=lambda s: None, poll=0))
        denied = lambda cmd, **kw: type("R", (), {"returncode": 1, "stdout": "", "stderr": "not allowed assistive access"})()
        self.assertFalse(LO.dismiss_save_prompt(timeout=5, run=denied, sleep=lambda s: None))

    def test_old_log_lines_do_not_count(self):
        w = LO.LogWatch(os.path.join(self.tmp, "Live */Log.txt"))
        self.assertFalse(w.wait_for('Loading document "/old.als"', 0, sleep=lambda s: None))


if __name__ == "__main__":
    unittest.main()
