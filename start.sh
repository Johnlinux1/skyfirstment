#!/bin/bash
# Double-click this (macOS) or run:  bash start.command
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed."
  echo "Get it from https://www.python.org/downloads/ then run this again."
  read -r -p "Press return to close." _; exit 1
fi

if [ ! -d .venv ]; then
  echo "Setting up for the first time. This takes a minute..."
  python3 -m venv .venv || { echo "Could not create the environment."; read -r _; exit 1; }
  ./.venv/bin/pip -q install --upgrade pip
  ./.venv/bin/pip -q install telethon || { echo "Could not install Telethon."; read -r _; exit 1; }
  echo "Done."
  echo
fi

./.venv/bin/python firstment.py "$@"
echo
read -r -p "Press return to close." _
