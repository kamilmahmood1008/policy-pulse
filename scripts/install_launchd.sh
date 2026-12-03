#!/bin/bash
# Optional macOS scheduler: one Live sweep every 4 hours. Run this yourself, in your own terminal.
#   bash scripts/install_launchd.sh           writes the job file and prints the command that starts it
#   bash scripts/install_launchd.sh --print   only shows the job file; writes nothing
# It never starts the job. The simpler alternative is: CLASSIFY_LLM=1 .venv/bin/python sweep.py --loop --every 4h
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.policypulse.sweep"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$ROOT/data/live/sweep.log"

job_file() {
  cat <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$ROOT/.venv/bin/python</string>
    <string>$ROOT/sweep.py</string>
    <string>--once</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>CLASSIFY_LLM</key><string>1</string>
    <key>MOCK_MODE</key><string>1</string>
  </dict>
  <key>StartInterval</key><integer>14400</integer>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
XML
}

if [ "${1:-}" = "--print" ]; then
  job_file
  exit 0
fi

mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"
job_file > "$PLIST"
echo "Wrote $PLIST (not started)."
echo
echo "Start it:    launchctl load $PLIST"
echo "Stop it:     launchctl unload $PLIST"
echo "Remove it:   rm $PLIST"
echo "Watch it:    tail -f $LOG"
echo
echo "Note: macOS may block scheduled jobs from reading ~/Documents. If the log shows"
echo "'Operation not permitted', use the --loop command in a terminal tab instead."
