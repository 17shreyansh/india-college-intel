#!/usr/bin/env bash
# Alternate-route sources (AISHE mirror already loaded), then relink, derive, resolve, audit.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 run.py ugc
python3 run.py relink
python3 run.py resolve
python3 scripts/audit.py
echo EXTEND2_DONE
