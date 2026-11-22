# Evaluation

- `dev_tasks/dev.jsonl`: our practice set (12 tasks across file, code, research, multi-agent, delegation, HITL, git, writing).
- The mid/final test sets are scenario files (a role file + tasks posted in order). They are run through the UI, not
  converted: `mas import-team`, run, `mas --team <team> export` (see [docs/evaluation_protocol.md](../docs/evaluation_protocol.md)).
  The export's `metrics.md` has the completion rate and execution time.

```bash
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl                 # full run (memory on)
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --limit 3       # quick check
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --no-memory     # ablation: memory off
```

Results go to `results/<timestamp>/report.md` and `results.json`, which hold the completion rate, execution time, memory evolution and failure modes.
To show evolution, run the suite twice with memory on (the second run benefits from lessons learned) and compare against a `--no-memory` run.

## Complete `test_cases` dataset

Run all active cases (the general JSONL suite plus every normalized role-based scenario) and aggregate the
required goal/sub-task completion rates and end-to-end execution time:

```bash
.venv/bin/mas eval-test-cases ../test_cases
```

The command excludes `test_cases/course_original` because it duplicates the normalized scenario folders.
It writes `evaluation/results/test_cases-<timestamp>/results.json` and `report.md`. Fatal failures are recorded
as failed goals and evaluation continues. Scenario tasks share team state in their documented order.
