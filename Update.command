#!/bin/bash
# Ableton Logic Studio: get the latest version and restart the app. Double-click this file in Finder (or run ./Update.command).
cd "$(dirname "$0")"
echo ""
echo "=== Ableton Logic Studio · update ==="
echo ""
if [ ! -x .venv/bin/python ]; then
  echo "First run Setup.command (double-click it)."; read -r -p "Press Return to close." _; exit 1
fi

# 1. Pull the latest code. Plain fast-forward first; if this Mac has its own changes, replay them on top of the update.
#    Anything that can't be combined automatically is rolled back, so nothing is lost, and Claude Code sorts it out (see CLAUDE.md).
OLD="$(git rev-parse HEAD)"
ask_claude() {
  echo ""
  echo "Couldn't combine the update with changes made on this Mac. Nothing was lost: your copy is as it was."
  echo "Open Claude Code in this folder and say: \"Update.command couldn't pull, sort it out without losing my changes\"."
  read -r -p "Press Return to close." _; exit 1
}
if ! git pull --ff-only -q 2>/dev/null; then
  echo "• This Mac has its own changes: combining them with the update…"
  if ! git pull --rebase --autostash -q; then
    git rebase --abort 2>/dev/null
    ask_claude
  fi
  if [ -n "$(git diff --name-only --diff-filter=U)" ] || git stash list | grep -q autostash; then ask_claude; fi
fi
NEW="$(git rev-parse HEAD)"
if [ "$OLD" = "$NEW" ]; then
  echo "• Already up to date."
else
  echo "• Updated: $(git log --oneline "$OLD..$NEW" | wc -l | tr -d ' ') new change(s)"
  git log --format='    - %s' "$OLD..$NEW" | head -15
  # 2. New Python packages, if requirements.txt changed
  if ! git diff --quiet "$OLD" "$NEW" -- requirements.txt; then
    echo "• Installing updated packages…"
    .venv/bin/python -m pip install -q -r requirements.txt
  fi
fi

# 3. Stop the running app (only our own server, on the ports LLS.command uses) so the new code loads
PORT="${LLS_PORT:-8765}"
for p in "$PORT" $((PORT + 1)); do
  for pid in $(lsof -ti ":$p" -sTCP:LISTEN 2>/dev/null); do
    if ps -o command= -p "$pid" | grep -q "lls ui"; then
      echo "• Stopping the running app (port $p)"; kill "$pid"
    fi
  done
done
sleep 1

# 4. Start it again
echo ""
exec ./LLS.command
