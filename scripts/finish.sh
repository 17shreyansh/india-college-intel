#!/usr/bin/env bash
# Tail of the build: extract all stored NIRF data PDFs, re-link review queue, resolve, export, audit.
set -euo pipefail
cd "$(dirname "$0")/.."
export CID_REPLAY=1
python3 run.py nirf-pdf --years 2025 2024 2023 2022 2021 2020 2019 2018 2017 2016 --stored-only --new-only --workers 4
python3 run.py relink
python3 run.py resolve
python3 scripts/audit.py
echo REBUILD_DONE
