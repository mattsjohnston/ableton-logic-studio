# Ableton Logic Studio: notes for Claude Code

A band tool. It converts Logic Pro songs into Ableton Live 12 Session sets, with one Live set per song and a re-mappable lineup. Python package `lls` plus a local web UI (`python -m lls ui`, http://127.0.0.1:8765). Mac only. The stage show must run in Live **without this tool running**.

## Who uses this: two Macs, one repo
Two bandmates run this locally, each on their own Mac. There is no server. Code and song data move between them only through this GitHub repo (`origin`, branch `main`):
- **Matt J** (Matt Johnston) owns the repo and writes code. His Mac user is `mattjohnston`, his git user is "Matt Johnston" and his GitHub account is `mattsjohnston`.
- **Matt T** is the other bandmate. **He is not a coder.** If `whoami` isn't `mattjohnston`, assume you're talking to Matt T.

Changes made on one Mac reach the other when they're pushed and the other Mac runs `Update.command`, which pulls and restarts the app. Work on `main` directly, with no branches or PRs. Never force-push.

### Working with Matt T
- Talk in plain language, in band and music terms rather than git or code terms. Say what you'll change and why. Don't show diffs or git output unless he asks.
- **Before a code change**, sync first (see below) so you're working on the latest version.
- **After a code change**, run the tests and check that it works. Then ask: *"Want me to save this so Matt J gets it too?"*
  - If yes: commit with a plain one-line message (e.g. "Fix: Logic projects can be picked in the import dialog (Matt T)"), sync, then push. Tell him it's saved.
  - If no: leave it uncommitted. Tell him the change is only on his Mac for now and that he can ask you to save it later.
- If the push is refused for permissions, Matt T needs collaborator access on the repo from Matt J, plus `gh auth login` on his Mac. Walk him through the login. He should text Matt J about the access.

### Syncing and conflicts (on either Mac; handle them yourself, don't hand them to Matt T)
- Sync: commit what should be saved, then `git pull --rebase --autostash`, then push if there's something to push.
- **Code conflicts**: resolve them yourself so both sides' intent is kept. Run the tests before continuing.
- **Song and band data conflicts** (`songs/*/song.json`, `band.json`, `setlists/*.json`) are band decisions:
  - Merge field by field when the two sides changed different things.
  - When both sides changed the *same* value (a section name, who plays a part, a tempo), ask in plain words which to keep and show both values.
  - Check that the JSON still parses afterwards.
- Never leave the repo mid-rebase or with conflict markers. If you're stuck, `git rebase --abort` restores the previous state.
- Never throw away either person's changes (`reset --hard`, `checkout --`, `stash drop`, `clean`) without an explicit OK.
- `Update.command` does fast-forward first, then rebase with autostash. If it can't combine the changes automatically, it rolls back and tells the user to ask Claude Code. When you see that message, do the steps above. If an autostash is still in `git stash list`, apply it and resolve the conflicts.

## First-time setup on a new Mac (do this when asked to "set it up")
1. Check prerequisites: Ableton Live 12 (Suite preferred) in /Applications, Arturia Analog Lab V (`/Library/Audio/Plug-Ins/Components/Analog Lab V.component`), Logic Pro. Missing ones are the user's to install. Tell them and don't try.
2. Run `./Setup.command` (non-interactive: `yes "" | ./Setup.command`). It builds `.venv` from Python ≥3.11 and installs `requirements.txt`. If no Python ≥3.11 exists it installs `uv` from astral.sh, then the AbletonOSC Remote Script (pinned commit, bound to 127.0.0.1).
3. Run `./.venv/bin/python -m lls doctor` and fix what it reports.
4. These steps happen in Live's GUI. Walk the user through them (you can't click Live's dropdowns): restart Live; Settings → Tempo & MIDI → Control Surface 1 = AbletonOSC; turn on Track for input ports they play; Settings → Plug-Ins → AU v2 on + Rescan.
5. Run the tests: `./.venv/bin/python -m unittest discover tests` (tests needing the sample project skip on other machines).
6. Start the UI with `./LLS.command` (or `.venv/bin/python -m lls ui`).

Full user guide: `docs/SETUP.md`. Architecture and data model: `README.md`, `docs/model.md`, `docs/STATUS.md`.

## Rules
- **Never modify the user's original `.logicx` projects.** Import makes an APFS clone into `samples/` and reads only that. Never open or save a user's Logic project yourself.
- Don't install big things (Live, Logic sound library packs, Max) without asking. Disk space may be tight.
- Song data lives in `songs/<slug>/` (`song.json` is the source of truth). Stems, samples and built sets are gitignored and stay local. Share songs between Macs with song packages (`python -m lls package export|import`).
- Built sets go to `out/sets/…` with timestamped filenames, so Live's "Save changes?" prompt can't overwrite a new build. Don't change that.
- `.als` generation follows strict ID rules (see `lls/als.py` and `docs/02-spike-als.md`). Always run `als.validate` / the tests after builder changes.

## Common commands
```bash
.venv/bin/python -m lls doctor                      # environment check
.venv/bin/python -m lls ingest <copy.logicx> songs/<slug>
.venv/bin/python -m lls link-stems songs/<slug> <logic export folder>
.venv/bin/python -m lls lineup suggest songs/<slug> <performer ids…> --save <lineup>
.venv/bin/python -m lls build songs/<slug> <lineup>
.venv/bin/python -m lls setlist build setlists/<name>.json
.venv/bin/python -m lls package export songs/<slug>   # → .llsong to send to a bandmate
```
