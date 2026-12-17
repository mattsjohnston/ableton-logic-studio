"""Open a built set in Ableton Live without losing it on a cold start.

`open -a Live set.als` while Live is closed can drop the document: Live starts, may show a startup dialog
(e.g. "Audio is disabled"), and loads its default set instead. So:
  1. if Live isn't running, start it on its own and wait until its Log.txt says the startup set has loaded;
  2. send the set, then confirm in Log.txt that Live began loading *that* file; resend (max `attempts`) if not.
When the set being replaced is one of ours (looks_built), its "Save changes?" prompt is answered with Don't Save
(dismiss_save_prompt); a set you made by hand is never discarded.
Runs in a background thread (open_set_async) so the web UI answers at once. The show never depends on this.
"""
import glob, os, subprocess, sys, threading, time

LOG_GLOB = os.path.expanduser("~/Library/Preferences/Ableton/Live */Log.txt")
STARTED = "Loaded document"          # Live logs this once its startup (default/template) set is in


def live_running(app):
    """Is the Live at this .app path running?"""
    return subprocess.run(["pgrep", "-f", f"{app}/Contents/MacOS/Live"], stdout=subprocess.DEVNULL).returncode == 0


class LogWatch:
    """New text appended to any Live Log.txt since construction (a Live update starts a new versioned folder)."""
    def __init__(self, pattern=LOG_GLOB):
        self.pattern = pattern
        self.start = {p: self._size(p) for p in glob.glob(pattern)}

    @staticmethod
    def _size(p):
        try: return os.path.getsize(p)
        except OSError: return 0

    def new_text(self):
        out = []
        for p in glob.glob(self.pattern):
            try:
                with open(p, "rb") as f:
                    f.seek(self.start.get(p, 0)); out.append(f.read().decode("utf-8", "replace"))
            except OSError:
                pass
        return "".join(out)

    def wait_for(self, needle, timeout, sleep=time.sleep, poll=0.5):
        end = time.monotonic() + timeout
        while True:
            if needle in self.new_text(): return True
            if time.monotonic() >= end: return False
            sleep(poll)


def looks_built(tracks, scenes):
    """Is the set open in Live one of ours (lls.build / lls.showset)? Every built set has a Click track and a STOP scene.
    Only then is it safe to throw away its unsaved changes: they are only mutes, arms and recorded loops, never your work."""
    return bool(tracks and scenes and "Click" in tracks and any("STOP" in s for s in scenes))


_FIND_DIALOG = '''tell application "System Events" to tell process "Live"
  repeat with w in windows
    if subrole of w is "AXDialog" then return "dialog"
  end repeat
  return "none"
end tell'''


def dismiss_save_prompt(timeout=12.0, run=subprocess.run, sleep=time.sleep, poll=0.5):
    """Answer Live's "Save changes?" prompt with Don't Save. Live draws that dialog itself, so macOS can't see its buttons;
    the only handle is that it is a dialog window of Live (found via System Events) and that "d" is Don't Save.
    Needs Accessibility permission for the process running this. Returns True if a dialog was dismissed."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = run(["osascript", "-e", _FIND_DIALOG], capture_output=True, text=True)
        if r.returncode != 0:
            sys.stderr.write("[live] can't look for Live's save prompt (grant Accessibility to this app in System Settings → Privacy & Security): "
                             f"{(r.stderr or '').strip()[:120]}\n")
            return False
        if r.stdout.strip() == "dialog":
            run(["osascript", "-e", 'tell application "System Events" to tell process "Live" to keystroke "d"'], capture_output=True, text=True)
            return True
        sleep(poll)
    return False


def open_set(als, app, running=live_running, popen=subprocess.Popen,
             watch=LogWatch, startup_timeout=90.0, confirm_timeout=15.0, attempts=3, settle=1.5, sleep=time.sleep,
             discard_prompt=False, dismiss=None):
    """app: path to the Live .app (lls.liveapp.find_live().path). Returns True once Live's log shows it loading `als`, False if it never did (message on stderr)."""
    als = os.path.realpath(als)
    run = lambda *args: popen(["open", "-a", app, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not running(app):
        w = watch(); run()
        if not w.wait_for(STARTED, startup_timeout, sleep):
            sys.stderr.write("[live] Live didn't report a loaded startup set; sending the set anyway\n")
        sleep(settle)
    w = watch()
    dismiss = dismiss or dismiss_save_prompt
    for n in range(attempts):
        run(als)
        if discard_prompt and n == 0:   # the open stops at "Save changes?" until it is answered, so answer it (while the log wait runs below)
            threading.Thread(target=dismiss, daemon=True, name="lls-dismiss-save").start()
        if w.wait_for(f'Loading document "{als}"', confirm_timeout, sleep): return True
    sys.stderr.write(f"[live] Live never started loading {als} (a dialog open in Live?)\n")
    return False


def open_set_async(als, **kw):
    t = threading.Thread(target=open_set, args=(als,), kwargs=kw, daemon=True, name="lls-open-in-live")
    t.start()
    return t
