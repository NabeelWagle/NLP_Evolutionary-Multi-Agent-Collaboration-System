# Evolutionary Multi-Agent Collaboration System

A platform where a human works with a **team of AI agents**, either in a group chat or in private 1-on-1 chats.
You give the team a goal. The agents split it into sub-tasks, bid for the parts that fit their roles, pass work
to each other, ask you when something is unclear or risky, run real tools in their own private sandboxes, and
**learn from every task** so they do better next time.

Built for ARIN5202 (HKUST) on the **HKGAI** LLM API (DeepSeek also works). The UI is minimal (Gradio); the
work is in the orchestration backend.

**Submission documents (PDF, final versions of 18 Dec 2026):**
[System Architecture Document](ARIN5202_Architecture_Document.pdf) ·
[Test Results and Performance Report](ARIN5202_Final_Report.pdf)
(LaTeX sources in `multi-agent-platform/docs/architecture/` and `multi-agent-platform/docs/report/`).

**Results at a glance** (every official task of the mid-term set and the final test, run on the final code with a
human requester on 17 Dec; details in the report):
- *Completion:* first attempts completed 5 of 7 tasks (24 of 35 sub-tasks); the two failures came from a service
  outage and from step limits, and every task was completed on a later attempt. No run crashed.
- *Correctness:* checking each delivery against the task and its sources found a factual error or a broken
  requirement in 6 of 7; the human's plan denials and revision requests corrected them. Common mistakes:
  unsupported content, dropped requirements, misread numbers, reports that claim more than was done, unfinished steps.
- *Memory:* in those runs lessons accumulated and were reused within a chat, including lessons from failures
  (100 uses in the Software chat), but each new chat started empty.

Changes of 18 Dec, made after these runs: a revised plan is bid on again and goes back to the human for approval
(Nabeel Wagle); memory is shared by role across teams and chats, the human's plan feedback and corrections become
lessons, and every recall is shown in the chat with where each lesson came from (LIU Jiayu).

Evidence: the evaluation log [`experiments/test_log_2026-12-17.md`](multi-agent-platform/experiments/test_log_2026-12-17.md)
records every run, review and fix; two independent audits of the documents against the code and logs are in
[`experiments/`](multi-agent-platform/experiments/); exports of example runs are in [`evaluation-exports/`](evaluation-exports/).

---

## What it does

| Capability | What you see |
|---|---|
| **Group chat and DMs** | One group chat with all agents, and a private chat with each agent. History survives restarts. |
| **Autonomous teamwork** | A goal is planned into sub-tasks. The agents bid 0-10 on the sub-tasks and the best fit wins. Independent sub-tasks run in parallel. Agents can `delegate` work to a specialist and `share_file` with each other. |
| **Human in the loop** | Agents ask you when key information is missing, and you approve the team's plan before work starts (if you deny it, you say what to change; the team re-plans, bids again and asks you again, up to three versions). Deleting files, emptying files, deletes done by code, and git pushes always need your permission. |
| **Memory and evolution** | After every task, each agent writes a lesson (from success or failure) into its role's memory, which agents with the same role share across teams and chats. Your plan feedback and corrections become lessons too. Before a new task an agent recalls the most relevant lessons (the chat shows how many and where they came from), and lessons that keep helping rank higher over time. |
| **Isolated sandboxes** | Each agent has its own private folder. Its code can't read other agents' files or the API key, and files only move when an agent shares them. |
| **Real tools** | Web search (the course's SerpAPI first, with free fallbacks) and page fetching (long pages in parts); reading, writing, updating and deleting files; running Python and pytest; git commit, tag, pull and push. |
| **Any team** | The general team ships with the project. Any other team is created by importing a test's role file (roles, prompts, tools) in one step. |
| **Metrics** | Every request is logged with task completion rate and execution time, and the export includes the full transcript, outputs, memory and metrics. |

Documents are plain text (`.md` / `.txt`). A self-contained `.html` file is made only when you ask for it
(e.g. "HTML slides") or when the task can't be done in text (e.g. an interactive app); in that case the agent
asks you first. PDF, Word, PowerPoint and Excel are never generated.

---

## How it works

```
 You ─ web UI / CLI ─► Team (its own chat history and private folders; memory shared by role)
                         │
   group message ──► Router ──@agent or small request──► one agent
                         │
                         └─ bigger goal ─► Controller
                               1. Planner: sub-tasks + who + dependencies   (asks you first if needed)
                               2. Bidding: agents score the sub-tasks, best fit wins
                               3. You approve the plan (or deny it with feedback: re-planned once)
                               4. Sub-tasks run in dependency waves (parallel), results and files passed on;
                                  failed steps are retried, then re-planned
                               5. The coordinator writes a short final answer
                         │
   each agent: LLM loop with function calling
     prompt = role + team + environment + recalled lessons + rules
     tools  = files, web, Python/pytest, git   (risky actions ask you first)
     after the task → reflect → new lesson in its role's memory
```

- **Coordinator:** each team has one, for example the technical lead, the editor-in-chief or the fund manager.
  It answers small talk, asks the planner's questions, runs the bidding and sums up the result.
- **Context between tasks:** every request gets the recent conversation plus a list of the files the team has
  already produced. So Task 2 ("add a dashboard to the booking system") builds on Task 1.
- **Memory recall:** TF-IDF similarity × usefulness score × extra weight for lessons from failures.
  Usefulness = (times it helped + 1) / (times used + 2). Memory is kept per role (`memory.scope: role` in
  `configs/system.yaml`, stored in `runtime/memory/roles/<id>/`), so a lesson learned in one chat or team reaches
  the same role elsewhere; `experiments/memory_evidence.py` summarises what was recalled and learned.
- **Sandbox:** by default, code runs locally inside the agent's folder. A guard loaded into every Python process
  blocks file access outside that folder and blocks starting other programs. Docker can be switched on for
  stronger isolation.

Full design: [System Architecture Document](multi-agent-platform/docs/architecture.md) ([PDF](multi-agent-platform/docs/architecture/main.pdf)) ·
module contracts: [interfaces](multi-agent-platform/docs/interfaces.md) ·
evaluation: [evaluation protocol](multi-agent-platform/docs/evaluation_protocol.md) ·
results: [Test Results and Performance Report](multi-agent-platform/docs/report/main.pdf) and the
[evaluation log](multi-agent-platform/experiments/test_log_2026-12-17.md)
(the November results are in [performance_report.md](multi-agent-platform/docs/performance_report.md)).

---

## How to run (Mac / Linux)

### 1. Prerequisites
- **Python 3.10 or newer**: check with `python3 --version`, or install it from https://www.python.org/downloads/
- An **HKGAI or DeepSeek API key**. Never commit it.
- Docker is **not** needed.

### 2. Get the code
```bash
git clone https://github.com/NabeelWagle/NLP_Evolutionary-Multi-Agent-Collaboration-System.git
```
```bash
cd NLP_Evolutionary-Multi-Agent-Collaboration-System/multi-agent-platform
```

### 3. First start (sets everything up)
```bash
./start.sh
```
`start.sh` checks each step and only does what's missing:

| Step | Already there | Missing |
|---|---|---|
| Python 3.10+ | uses it | tells you where to get it |
| Virtual environment `.venv` | reuses it | creates it |
| Packages (project, UI, tests) | skips | installs them |
| API key in `.env` | uses it | creates `.env` and stops so you can add the key |
| Docker | skipped | only used if you turn on the Docker sandbox |

### 4. Add your API key (first time only)
Open `multi-agent-platform/.env`, which `start.sh` just created, and paste your key:
```
LLM_API_KEY=your-key
```
HKGAI (`https://test-new-api.hkchat.app`) is already the default in `configs/system.yaml`. For faster web search,
also add the course's search key as `SERPAPI_API_KEY=...`; without it the free search engines are used. For DeepSeek, also set
`LLM_BASE_URL=https://api.deepseek.com` and `LLM_MODEL=deepseek-chat` (see `.env.example`).

### 5. Start it
```bash
./start.sh
```
Your browser opens **http://127.0.0.1:7860**. To stop, press `Ctrl+C` in the terminal.

### Other ways to start
```bash
./start.sh ui lab          # open the UI directly on a team you imported (here: lab)
./start.sh cli             # group chat in the terminal instead of the browser
./start.sh test            # run the unit tests (offline, no API key needed)
./start.sh setup           # only check and set up, don't start
```
If you get `permission denied`, run `chmod +x start.sh` once.

---

## Using the web UI

1. **Pick a team** at the top left: the general team (manager, researcher, coder, writer) or a team you imported.
2. **Group chat:** type a goal for the whole team, `@agent ...` to ask one agent, or just say hi.
3. **Private chat:** pick an agent under the channels for a 1-on-1 DM.
4. **Answer the agents:** when an agent asks a question or needs permission, a yellow card appears with an
   answer box or **Approve / Deny**. The status tag shows *Ready*, *Agents working…* or *Waiting for you*.
5. **Files tab:** preview anything the agents produced, open HTML pages and slides in a new browser tab,
   download files, or **Export this chat** (dialogue, files, memory and metrics).
6. **Task progress tab:** follow the latest run or select an earlier one. See each task's owner, dependencies,
   status, elapsed time and retry count. Select a row for details and expand **Tool activity**.
7. **Results tab:** **Overview** shows completion/time/token cards; **Execution history** lists requests;
   **Agent memory** filters lessons by agent. The run picker scopes all three sections. Paths are under
   **Storage and isolation**; older lessons with unidentified sources remain under **All runs**.
8. **Chat layout:** the conversation uses the available window height, with the input at the bottom of
   the chat panel. Empty chats show a short prompt to enter a question or deliverable.
9. **Import a team** (sidebar): upload a role file to create a new team.
10. **New chat / History** (sidebar): start an independent conversation, or select a previous one to
    view and continue it. Titles come from the first message and appear in compact single-line rows
    without timestamps; hover to read a truncated title. History survives restarts. Each chat has
    its own group chat, DMs, files, task progress, results and agent memory. The chat's clear icon also
    starts a new conversation, keeping the previous one in History. Background work continues when
    you switch chats; a waiting chat is marked in the list.

Existing team data is retained in place as the original history entry. New conversations are stored
under that team's `runtime/.../conversations/chat_<id>/`. Use **Export this chat** for a selected web
conversation; CLI commands continue to use the original team runtime.

---

## Running a test case (role file + tasks)

A test gives a role file such as `01_role_initialization.md` and tasks that you post one after another to the
same group. All commands run inside `multi-agent-platform/`.

**1. Create the team from the role file**, or use *Import a team* in the UI:
```bash
.venv/bin/mas import-team "path/to/scenario_folder" --name lab
```
Agent ids, roles and prompts are copied word for word, and the first agent becomes the coordinator. Tools
are chosen per role. Check the result in `configs/teams/lab.yaml`.

In the web UI, post Task 2 in the **same chat** as Task 1: context is kept per chat (memory is shared by role across chats).

**2. Clean start** (only needed if the team was used before; memory is kept):
```bash
.venv/bin/mas --team lab reset
```

**3. Run it:** post Task 1, answer the agents, wait for the final answer, then post Task 2:
```bash
./start.sh ui lab
```

**4. Export** the transcript, outputs, memory and metrics (a folder and a `.zip`):
```bash
.venv/bin/mas --team lab export
```

To see the metrics at any time (also shown in the UI's *Results* tab):
```bash
.venv/bin/mas --team lab metrics
```

`metrics.md` reports the task completion rate (goals and sub-tasks), the crash rate, and the execution time.
Time is given both as wall clock and as **agent-only time**, which leaves out time spent waiting for you. It also
counts questions and approvals, and shows how each agent's memory grew.

Imported teams stay on your machine (`configs/teams/` is not in git). Each teammate imports the role file of the
test case they run; on a fresh clone the team picker shows only the general team until then.

---

## All commands

Run inside `multi-agent-platform/`. Every command takes `--team <name>` (default: `general`).

| Command | What it does |
|---|---|
| `.venv/bin/mas ui` | web UI |
| `.venv/bin/mas chat` / `.venv/bin/mas chat --dm coder` | group chat / private chat in the terminal |
| `.venv/bin/mas run "goal"` | run one goal and print the report |
| `.venv/bin/mas teams` | list the teams |
| `.venv/bin/mas agents` | list the team's agents |
| `.venv/bin/mas import-team <file or folder> --name X` | create a team from a role file |
| `.venv/bin/mas metrics` | completion rate and execution time so far |
| `.venv/bin/mas export` | transcript, outputs, memory and metrics as a folder and zip |
| `.venv/bin/mas reset` | archive chat, runs and files for a clean run (memory kept; `--wipe-memory` to clear it) |
| `.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl` | automatic evaluation harness (`--limit 3`, `--no-memory`) |
| `.venv/bin/mas eval-test-cases ../test_cases` | run the complete course dataset and aggregate completion/time metrics |
| `.venv/bin/mas trace last` | timeline of the last team run |
| `.venv/bin/pytest -q` | unit tests (offline, mock LLM) |

---

## Configuration

| File | What's in it |
|---|---|
| `multi-agent-platform/.env` | API key (`LLM_API_KEY`), optional `LLM_BASE_URL`, `LLM_MODEL`, `SERPAPI_API_KEY` for web search, `GITHUB_TOKEN` for git push. Never committed. |
| `configs/system.yaml` | model, step limits, parallelism, human-in-the-loop policy (plan approval, critical tools), sandbox backend and timeouts, memory |
| `configs/agents.yaml` | the general team |
| `configs/teams/<name>.yaml` | imported teams: title, coordinator, agents (id, role, prompt, tools), optional limits. Created by the import, kept on your machine (not in git) |

**Optional Docker sandbox:** install Docker Desktop and set `backend: docker` under `sandbox:` in
`configs/system.yaml`. `./start.sh` then starts Docker and builds the image.

All runtime data goes to `multi-agent-platform/runtime/`, which is gitignored: chat logs, run log,
per-agent workspaces and memory, exports. Each imported team uses `runtime/teams/<team>/`.

---

## Project structure

```
multi-agent-platform/
├─ start.sh                 one-command setup and start
├─ configs/                 system.yaml, agents.yaml, teams/*.yaml
├─ src/mas_platform/
│  ├─ core/                 message bus, schemas, run log, traces
│  ├─ llm/                  HKGAI / DeepSeek client (httpx, function calling, JSON mode)
│  ├─ agents/               agent loop, built-in tools, registry
│  ├─ orchestration/        router, planner + bidding, controller (waves, retry, re-plan)
│  ├─ human/                question/approval interfaces, clarification check
│  ├─ memory/               per-agent store, reflection, TF-IDF recall, playbooks
│  ├─ tools/                gateway + files, web, Python/pytest, git
│  ├─ sandbox/              workspaces, local backend + guard, Docker backend
│  ├─ evaluation/           eval harness, checks, metrics
│  ├─ ui/                   Gradio web UI
│  ├─ teams.py              import a team from a role file
│  ├─ export.py             export, metrics, reset
│  ├─ app.py, cli.py, settings.py
├─ evaluation/dev_tasks/    practice task set for the harness
├─ experiments/             evaluation scripts, results, the 17 Dec evaluation log and the audits
├─ docs/                    architecture, report (LaTeX + PDF), interfaces, evaluation protocol, design notes
├─ docker/                  image for the optional Docker sandbox
└─ tests/                   unit tests (mock LLM, no network)
```

---

## Team

| Member | Area |
|---|---|
| Nabeel Wagle | core runtime (LLM client, agent loop, bus, CLI), teams and import, web UI, metrics and export, workspace guard |
| LIU Jiayu | orchestration (routing, planning, negotiation, parallel execution, recovery) and human-in-the-loop; final-code evaluation, the fixes it led to, and the final report and architecture document |
| JI Guangning | tools (web, files, code, git) and sandbox isolation (Docker backend) |
| GU Tianyang | memory and evolution, evaluation harness |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `permission denied: ./start.sh` | `chmod +x start.sh` |
| "No API key" | put `LLM_API_KEY=...` in `multi-agent-platform/.env` (or `.env` at the repo root) |
| `401` / `404` from the API | check the key; the course's HKGAI keys use `https://test-new-api.hkchat.app` (the default); the base URL is the server only, `/v1` is added automatically |
| Web search is slow | add `SERPAPI_API_KEY` to `.env`; without it, parallel agents can get the free search engines throttled |
| Port 7860 already in use | stop the old UI (`Ctrl+C` in its terminal), or `.venv/bin/mas ui --port 7861` |
| An agent says it hit the step limit | the controller retries automatically; raise `runtime.max_agent_steps` in the team file if it keeps happening |
| Tests are slow or time out | antivirus software that scans every new process (e.g. Surfshark's) slows them down; pause it and rerun |
