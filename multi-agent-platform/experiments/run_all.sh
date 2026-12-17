#!/usr/bin/env bash
# Re-run every test on the current code, then regenerate the report's tables and figures.
# From multi-agent-platform/:   bash experiments/run_all.sh
# Quick dry check without the API (fake LLM):   LLM_PROVIDER=mock REPEATS=1 bash experiments/run_all.sh
#   (afterwards: rm -rf experiments/results/ablation && .venv/bin/python experiments/make_report_assets.py)
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
OUT=experiments/results
SCEN_DIR=${SCEN_DIR:-../Mid_Test}
INCLASS=${INCLASS:-Final_Test/task_package_9_reusable_cup}   # in-class final test (Test 9); empty to skip
REPEATS=${REPEATS:-2}
JOBS=${JOBS:-3}

$PY -m pip install -q matplotlib
mkdir -p $OUT && echo "code: $(git rev-parse --short HEAD) on $(git rev-parse --abbrev-ref HEAD), $(date)" | tee $OUT/code.txt

echo "== 1/6 isolation probes (seconds, no API)"
$PY experiments/isolation_probe.py --out $OUT/isolation.json

echo "== 2/6 HITL / time / memory statistics from existing logs (no API)"
if ls runtime/teams/*/logs/runs.jsonl >/dev/null 2>&1; then
  $PY experiments/collect_stats.py runtime/teams --since "${SINCE:-2026-11-20}" --out $OUT/stats.json
else
  echo "   no runtime/teams logs on this machine: skipped"
fi

ALL=(--scenario "$SCEN_DIR/scenario_1_software_engineering" --scenario "$SCEN_DIR/scenario_2_newsroom"
     --scenario "$SCEN_DIR/scenario_3_securities_fund")
if [ -n "$INCLASS" ] && [ -f "$INCLASS/01_role_initialization.md" ]; then ALL+=(--scenario "$INCLASS"); fi
SUBSET=(--scenario "$SCEN_DIR/scenario_1_software_engineering" --scenario "$SCEN_DIR/scenario_3_securities_fund")

echo "== 3/6 re-run of every test scenario on the current code, normal setting (uses the API)"
$PY experiments/run_memory_ablation.py "${ALL[@]}" --conditions cold --repeats "$REPEATS" --jobs "$JOBS" --out $OUT/ablation

echo "== 4/6 memory ablation on Software and Fund: memory off / pre-loaded (uses the API)"
$PY experiments/run_memory_ablation.py "${SUBSET[@]}" --conditions off,warm --repeats "$REPEATS" --jobs "$JOBS" --out $OUT/ablation

echo "== 5/6 blind LLM judge of every output (uses the API)"
$PY experiments/judge_outputs.py --ablation $OUT/ablation

echo "== 6/6 report tables, macros and figures"
$PY experiments/make_report_assets.py --ablation $OUT/ablation --stats $OUT/stats.json \
    --isolation $OUT/isolation.json --report docs/report
echo "done: compile docs/report/main.tex"
