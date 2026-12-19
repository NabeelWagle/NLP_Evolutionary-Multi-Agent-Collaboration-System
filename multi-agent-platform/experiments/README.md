# Experiment scripts

Scripts and logs behind the numbers in the report. Run them from `multi-agent-platform/` with the project's own
`.venv`. They read and call the platform's code and do not change it.

## Where the report's numbers come from

| Numbers | Source |
|---|---|
| Final runs, 18–19 Dec (R5) | `final_runs_table.py`, `memory_evidence.py`, notes in `final_runs_notes.md` |
| Trial with memory on and off, 19 Dec | `results/memory_onoff_protocol.md` (rules), `results/memory_onoff.md` (every run) |
| Runs with a human, 17 Dec (R4) | `test_log_2026-12-17.md` |
| Automated re-run, 17 Dec | `results_baseline/` |
| Isolation test | `isolation_probe.py`, `results/isolation.json` |
| Round and time figures | `make_dec17_figures.py` |

## The automated pipeline

```bash
bash experiments/run_all.sh                     # real model, uses the API
LLM_PROVIDER=mock bash experiments/run_all.sh   # dry run with a fake model, no API
```

| Step | What it does | Uses the API |
|---|---|---|
| 1 | `isolation_probe.py`: are 17 escape attempts blocked? | no |
| 2 | `collect_stats.py`: questions, approvals, denials and waiting time from existing logs | no |
| 3 | `run_memory_ablation.py`: every test scenario in the normal setting | yes |
| 4 | `run_memory_ablation.py`: Software and Fund with memory off and with pre-loaded memory | yes |
| 5 | `judge_outputs.py`: blind LLM score of every output | yes |
| 6 | `make_report_assets.py`: tables, numbers and figures | no |

The report does not use step 4. Its memory comparison is the separate trial in the first table.

Optional variables: `REPEATS=2` (runs per condition), `JOBS=3` (scenarios in parallel), `SCEN_DIR=../Mid_Test` (folder
with the mid-term scenarios; it is not in the repository) and `INCLASS` (folder of Test 9; empty to skip it).
Finished jobs are skipped when you run the script again, so delete `experiments/results/ablation/` after a dry run.
