#!/usr/bin/env bash
# Mac / Linux: run "bash start.sh" from this folder. The first run takes a minute to set itself up.
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Please install Python 3 first: https://www.python.org/downloads/"; exit 1; }
if [ ! -f .venv/.ready ]; then
  echo "Setting up (first time only)..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet -r requirements.txt
  touch .venv/.ready
fi
exec .venv/bin/python app.py "$@"
