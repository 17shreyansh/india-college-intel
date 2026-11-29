#!/usr/bin/env bash
# Full deterministic rebuild from the raw store (no re-crawl). Order matters: AISHE-coded spine first.
set -euo pipefail
cd "$(dirname "$0")/.."
export CID_REPLAY=1
python3 run.py prescan  # learned same-name families
python3 run.py pmvl
python3 run.py nirf
python3 run.py nmc
python3 run.py mhtcet
python3 run.py aishe-mirror
python3 run.py ugc
python3 run.py naac
python3 run.py aicte-mirror
python3 run.py josaa
python3 run.py nba
python3 run.py nirf-pdf --years 2025 2024 2023 2022 2021 2020 2019 2018 2017 2016 --stored-only --new-only --workers 4
python3 run.py relink
python3 run.py resolve
python3 scripts/audit.py
echo REBUILD_DONE
