# mas_platform — quick start

```bash
cd multi-agent-platform
uv venv .venv && uv pip install -p .venv -e ".[dev]"     # or: python -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env                                      # put the DeepSeek/HKGAI key in it
.venv/bin/pytest -q                                       # offline tests (mock LLM, no key needed)
LLM_PROVIDER=mock .venv/bin/mas agents                    # list agents without a key
.venv/bin/mas chat                                        # group chat (type a goal, or "@coder ...")
.venv/bin/mas chat --dm researcher                        # private 1-on-1 chat
.venv/bin/mas --human auto_approve run "goal text"        # one-shot, non-interactive
```

Runtime data (per-agent workspaces, memory, logs, checkpoints) goes to `runtime/` (gitignored).

## Code map
| Area | Files | Owner |
|---|---|---|
| Core contracts, LLM client, agent loop, bus, app/CLI | `core/`, `llm/`, `agents/`, `tools/gateway.py`, `app.py`, `cli.py`, `settings.py` | Member 1 (Nabeel Wagle) |
| Orchestration, delegation/negotiation, HITL policy | `orchestration/`, `human/` | Member 2 (LIU Jiayu) |
| Tools + sandbox isolation | `tools/{search,files,python_exec,git}.py`, `sandbox/`, `docker/` | Member 3 (JI Guangning) |
| Memory/evolution + evaluation harness | `memory/`, `evaluation/`, `evaluation/dev_tasks/` | Member 4 (GU Tianyang) |

See `docs/interfaces.md` for the contracts between these modules and `docs/team_tasks.md` for the task split.

## Python/pytest execution sandbox

Docker is the normal execution backend. Install and start Docker Desktop, then build:

```bash
docker build -t mas-agent:latest -f docker/Dockerfile.agent .
.venv/bin/python -m pytest -q -m docker
```

Normal pytest runs exclude the real-container tests. Docker failures never fall back
to local execution. See [execution setup and experiments](docs/second_batch_execution.md).
