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
| [architecture.md](docs/architecture.md) | System Architecture Document: routing, negotiation, HITL, memory/evolution, sandbox, metrics |
| [interfaces.md](docs/interfaces.md) | Contracts between modules (classes, functions, file formats) |
| [evaluation_protocol.md](docs/evaluation_protocol.md) | How test cases and the harness are run, metric definitions, failure analysis |
| [first_batch_tools.md](docs/first_batch_tools.md), [second_batch_execution.md](docs/second_batch_execution.md) | Tool and sandbox design notes and experiments |
| [team_tasks.md](docs/team_tasks.md), [contribution_log.md](docs/contribution_log.md) | Task split, schedule, decisions log |

## Tests
`.venv/bin/pytest -q` runs the offline unit tests (mock LLM, no API key). `-m docker` adds the real-container tests.
