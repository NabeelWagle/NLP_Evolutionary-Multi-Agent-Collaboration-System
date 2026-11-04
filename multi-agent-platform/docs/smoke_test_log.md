# Smoke test log

Local checks against the live model. The API key stays in `multi-agent-platform/.env` and is not recorded here. `runtime/` holds the raw sandbox and report for each run, and that directory is gitignored.

## 2026-11-04 — hello-md

Command, from `multi-agent-platform`:

```text
py -3 -m mas_platform run --task evaluation/dev_tasks/hello.json --auto
```

Backend:

- Base URL: `https://api1.hkgai.net/v1`
- Model: `t2_hkgai-v3_fp8_1m_e7`

What happened:

- The planner returned one subtask and assigned it to `coder`.
- The coder called `write_file` and then finished.
- `runtime/sandboxes/coder/workspace/hello.md` contained `hello`.

Result:

| Field | Value |
| --- | --- |
| task_id | hello-md |
| goal_succeeded | true |
| fatal_error | none |
| elapsed_s | 1.424 |
| goal_completion_rate | 1.0 |
| subtask_completion_rate | 1.0 |
| fatal_crashes | 0 |
| subtasks | 1 completed / 1 total |

The same numbers were written to `runtime/evaluation/latest_report.json` on that machine.
