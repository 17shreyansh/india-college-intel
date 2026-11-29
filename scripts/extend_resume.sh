#!/usr/bin/env bash
# Newly reachable sources on top of the base build, then re-link, resolve, audit.
set -euo pipefail
cd "$(dirname "$0")/.."
# josaa already loaded
python3 run.py nba
python3 run.py mhtcet
python3 run.py relink
python3 run.py resolve
python3 scripts/audit.py
echo EXTEND_DONE
