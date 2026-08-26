#!/bin/bash
# Run this ON THE VPS, from inside the firstment folder, as a normal user (not root).
set -euo pipefail
cd "$(dirname "$0")/.."

command -v python3 >/dev/null || { echo "install python3 first: sudo apt install -y python3 python3-venv"; exit 1; }
python3 -m venv .venv
./.venv/bin/pip -q install --upgrade pip
./.venv/bin/pip -q install telethon
echo
echo "installed. now check you are close to Telegram:"
echo "  ./.venv/bin/python firstment.py --check"
echo
echo "if config.json and drop.session are not here yet, copy them from your Mac:"
echo "  scp config.json drop.session USER@SERVER:~/firstment/"
