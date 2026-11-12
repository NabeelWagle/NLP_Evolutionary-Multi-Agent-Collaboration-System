# mas_platform

How to install and run the project: see the [main README](../README.md#how-to-run-mac--linux) (short version: `./start.sh`).

## Code map
| Area | Files | Owner |
|---|---|---|
| Core contracts, LLM client, agent loop, bus, app/CLI | `core/`, `llm/`, `agents/`, `tools/gateway.py`, `app.py`, `cli.py`, `settings.py` | Member 1 (Nabeel Wagle) |
| Orchestration, delegation/negotiation, HITL policy | `orchestration/`, `human/` | Member 2 (LIU Jiayu) |
| Tools + sandbox isolation | `tools/{search,files,python_exec,git}.py`, `sandbox/`, `docker/` | Member 3 (JI Guangning) |
| Memory/evolution + evaluation harness | `memory/`, `evaluation/`, `evaluation/dev_tasks/` | Member 4 (GU Tianyang) |

See `docs/interfaces.md` for the contracts between these modules and `docs/team_tasks.md` for the task split.
