#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 run.py naac
python3 run.py aicte-mirror
python3 run.py relink
python3 run.py resolve
python3 scripts/audit.py
echo EXTEND3_DONE
