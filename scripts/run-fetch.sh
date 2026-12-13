#!/bin/sh
# Called by Windows Task Scheduler via: wsl.exe -d Ubuntu -- <repo>/scripts/run-fetch.sh
# The scheduler's shell does not read .bashrc, so use absolute paths.
set -eu
cd "$(dirname "$0")/.."
exec /usr/bin/python3 -m rotracker fetch
