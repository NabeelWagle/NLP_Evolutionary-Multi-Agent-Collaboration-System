# mas_platform

How to install and run the project: see the [main README](../README.md#how-to-run-mac--linux) (short version: `./start.sh`).
How a test case is run: [main README](../README.md#running-a-test-case-role-file--tasks) and
[docs/evaluation_protocol.md](docs/evaluation_protocol.md).

## Code map (`src/mas_platform/`)
| Area | Files | Owner |
|---|---|---|
| Core contracts, LLM client, agent loop, bus, run log, app/CLI, settings | `core/`, `llm/`, `agents/`, `tools/gateway.py`, `app.py`, `cli.py`, `settings.py` | Member 1 (Nabeel Wagle) |
| Teams (scenario teams, import from a role file), web UI, export/metrics for test runs, workspace guard | `teams.py`, `configs/teams/`, `ui/`, `export.py`, `sandbox/guard/` | Member 1 (Nabeel Wagle) |
| Orchestration: routing, planning, bidding, parallel waves, retry/re-plan; HITL policy | `orchestration/`, `human/` | Member 2 (LIU Jiayu) |
| Tools + sandbox isolation (local and Docker backends) | `tools/{search,files,python_exec,git}.py`, `sandbox/`, `docker/` | Member 3 (JI Guangning) |
| Memory/evolution + evaluation harness and metrics | `memory/`, `evaluation/`, `evaluation/dev_tasks/` | Member 4 (GU Tianyang) |

## Documents (`docs/`)
| File | What it is |
|---|---|
| [architecture.md](docs/architecture.md), [architecture/](docs/architecture/) | System Architecture Document (Markdown, and LaTeX + PDF): routing, negotiation, HITL, memory/evolution, sandbox, metrics |
| [report/](docs/report/) | Test Results and Performance Report (LaTeX + PDF) |
| [performance_report.md](docs/performance_report.md) | November test results (first attempts and re-runs) |
| [interfaces.md](docs/interfaces.md) | Contracts between modules (classes, functions, file formats) |
| [evaluation_protocol.md](docs/evaluation_protocol.md) | How test cases and the harness are run, metric definitions, failure analysis |
| [first_batch_tools.md](docs/first_batch_tools.md), [second_batch_execution.md](docs/second_batch_execution.md) | Tool and sandbox design notes and experiments |
| [team_tasks.md](docs/team_tasks.md), [contribution_log.md](docs/contribution_log.md) | Task split, schedule, decisions log |

## Evaluation (`experiments/`)
| File | What it is |
|---|---|
| [test_log_2026-12-17.md](experiments/test_log_2026-12-17.md) | Every final-code run (17 Dec), its review, the findings and the fixes |
| [manual_runs.md](experiments/manual_runs.md) | Official task texts and the requester's answers used in those runs |
| [audit_report_2026-12-17.md](experiments/audit_report_2026-12-17.md), [audit_report_2026-12-18_round2.md](experiments/audit_report_2026-12-18_round2.md) | Independent audits of the report and architecture document against the code and logs |
| [README.md](experiments/README.md) | Evaluation scripts (ablation, judge, isolation probe, statistics, figures) and their results |

## Tests
`.venv/bin/pytest -q` runs the offline unit tests (mock LLM, no API key). `-m docker` adds the real-container tests.
