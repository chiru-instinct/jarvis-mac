#!/bin/bash
# Run Jarvis in this Terminal window (shows errors). For the normal app, use bash build.sh once.
set -e; cd "$(dirname "$0")"
[ -d .venv ] || { echo "Run bash build.sh first."; exit 1; }
exec .venv/bin/python -m jarvis_mac
