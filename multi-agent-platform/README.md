# Multi-Agent Collaboration Platform (ARIN5202)

## How to run (Mac / Linux)

**Before the first run:**
1. Install **Python 3.10+** (https://www.python.org/downloads/) and **Docker Desktop**
   (https://www.docker.com/products/docker-desktop/).
2. Have the team's **HKGAI/DeepSeek API key** ready (ask Nabeel; never commit it).

**Every time, just run these 2 commands:**
```bash
cd multi-agent-platform
./start.sh
```

`start.sh` checks everything and only does what's missing:

| Step | If it's already there | If it's missing |
|---|---|---|
| 1. Python 3.10+ | uses it | tells you where to install it |
| 2. `.venv` (virtual environment) | reuses it | creates it |
| 3. Packages (project, UI, tests) | skips | installs them |
| 4. API key in `.env` | uses it | creates `.env` and asks you to paste the key, then run `./start.sh` again |
| 5. Docker running | continues | opens Docker Desktop and waits for it |
| 6. Docker image `mas-agent:latest` | uses it | builds it (first time only, ~5–10 min) |

Then it opens the web UI at **http://127.0.0.1:7860**. Stop it with `Ctrl+C`.

**Other options:**
```bash
./start.sh cli      # terminal group chat instead of the web UI
./start.sh test     # run the unit tests
./start.sh setup    # only check/set up, don't start anything
```

**More commands** (after `./start.sh setup` has run once):
```bash
.venv/bin/mas chat --dm coder                                 # private 1-on-1 chat in the terminal
.venv/bin/mas --human auto_approve run "goal text"            # run one goal, no questions asked
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --limit 3   # evaluation: completion rate + time
.venv/bin/mas trace last                                      # timeline of the last run
```

## Using the web UI
- **Group chat:** type a goal for the team, `@coder ...` / `@writer ...` for one agent, or just say hi.
  Follow-ups ("make it shorter") remember the conversation.
- **DM:** pick an agent on the left for a private 1-on-1 chat. History is kept across restarts.
- **Human-in-the-loop:** when an agent asks a question or wants permission (team plan, delete, push),
  a panel appears with an answer box or ✅ Approve / ❌ Deny buttons.

## Troubleshooting
| Problem | Fix |
|---|---|
| `permission denied: ./start.sh` | run `chmod +x start.sh` once |
| "No API key" | put `LLM_API_KEY=...` in `multi-agent-platform/.env` (or the repo-root `.env`) |
| "Docker did not start" | open Docker Desktop yourself, wait until it shows *running*, run `./start.sh` again |
| Coding tasks fail with "Docker readiness check timed out" on the first try | Docker is slow to answer right after starting; the agent retries automatically |
| You don't want Docker at all | set `backend: local` under `sandbox:` in `configs/system.yaml` (code then runs in each agent's own folder on your machine) |

Runtime data (per-agent workspaces, memory, chat logs, checkpoints) goes to `runtime/` (gitignored).
Docker sandbox details: [execution setup and experiments](docs/second_batch_execution.md).

## Code map
| Area | Files | Owner |
|---|---|---|
| Core contracts, LLM client, agent loop, bus, app/CLI | `core/`, `llm/`, `agents/`, `tools/gateway.py`, `app.py`, `cli.py`, `settings.py` | Member 1 (Nabeel Wagle) |
| Orchestration, delegation/negotiation, HITL policy | `orchestration/`, `human/` | Member 2 (LIU Jiayu) |
| Tools + sandbox isolation | `tools/{search,files,python_exec,git}.py`, `sandbox/`, `docker/` | Member 3 (JI Guangning) |
| Memory/evolution + evaluation harness | `memory/`, `evaluation/`, `evaluation/dev_tasks/` | Member 4 (GU Tianyang) |

See `docs/interfaces.md` for the contracts between these modules and `docs/team_tasks.md` for the task split.
