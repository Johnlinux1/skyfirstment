#!/bin/bash
set -u
RES="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="$HOME/Library/Application Support"
HOME_DIR="$SUPPORT/SkysFirstComment"
# carry over settings from the earlier name, if they are there
[ -d "$SUPPORT/Skyfirstment" ] && [ ! -d "$HOME_DIR" ] && mv "$SUPPORT/Skyfirstment" "$HOME_DIR"
[ -d "$SUPPORT/Firstment" ] && [ ! -d "$HOME_DIR" ] && mv "$SUPPORT/Firstment" "$HOME_DIR"
mkdir -p "$HOME_DIR"
export FIRSTMENT_HOME="$HOME_DIR"
VENV="$HOME_DIR/.venv"

clear 2>/dev/null || true
if ! command -v python3 >/dev/null 2>&1; then
  echo "  This needs Python 3."
  echo "  Install it from https://www.python.org/downloads/ then open the app again."
  echo; read -r -p "  Press return to close. " _; exit 1
fi

if [ ! -x "$VENV/bin/python" ]; then
  echo "  Setting up for the first time. One minute..."
  python3 -m venv "$VENV" >/dev/null 2>&1 || { echo "  Setup failed."; read -r _; exit 1; }
  "$VENV/bin/pip" -q install --upgrade pip >/dev/null 2>&1
  "$VENV/bin/pip" -q install telethon || { echo "  Could not install Telethon."; read -r _; exit 1; }
  clear 2>/dev/null || true
fi

"$VENV/bin/python" "$RES/firstment.py" "$@"
echo
read -r -p "  Stopped. Press return to close. " _
