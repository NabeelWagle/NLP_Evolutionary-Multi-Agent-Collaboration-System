# Evaluation

- `dev_tasks/dev.jsonl`: our practice set (12 tasks across file, code, research, multi-agent, delegation, HITL, git, writing).
- When the official test set is released, convert it to the same JSONL format in `test_tasks/` and run it the same way.

```bash
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl                 # full run (memory on)
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --limit 3       # quick check
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --no-memory     # ablation: memory off
```

Results go to `results/<timestamp>/report.md` and `results.json`, which hold the completion rate, execution time, memory evolution and failure modes.
To show evolution, run the suite twice with memory on (the second run benefits from lessons learned) and compare against a `--no-memory` run.
