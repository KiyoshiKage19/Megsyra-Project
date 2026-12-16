#!/usr/bin/env bash
# Run the Automated Reporting Engine. Keep this next to reporting_engine.py.
#
#   bash run_reporting_engine.sh                  sample week report
#   bash run_reporting_engine.sh report [args]    e.g. report --last-days 7
#   bash run_reporting_engine.sh serve            start the web API
set -euo pipefail
cd "$(dirname "$0")"

[ -f reporting_engine.py ] || { echo "reporting_engine.py not found in $(pwd)" >&2; exit 1; }
PY=python3
"$PY" -c "" 2>/dev/null || PY=python

mode="${1:-demo}"
[ $# -gt 0 ] && shift

case "$mode" in
  demo)
    [ -f operations.csv ] || "$PY" reporting_engine.py sample
    "$PY" reporting_engine.py run operations --start 2026-12-08 --end 2026-12-14
    ;;
  report)
    "$PY" reporting_engine.py run operations "$@"
    ;;
  serve)
    : "${REPORTING_API_KEY:?Set it first: export REPORTING_API_KEY=a-long-random-key}"
    [ -d .venv ] || "$PY" -m venv .venv
    VPY=.venv/bin/python
    [ -x "$VPY" ] || VPY=.venv/Scripts/python.exe   # Git Bash on Windows
    "$VPY" -m pip install -q fastapi uvicorn
    "$VPY" reporting_engine.py serve
    ;;
  *)
    echo "Usage: bash run_reporting_engine.sh [demo|report|serve]" >&2
    exit 1
    ;;
esac
