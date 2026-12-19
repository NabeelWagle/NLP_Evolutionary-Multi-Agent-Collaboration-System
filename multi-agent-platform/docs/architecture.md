# System Architecture

ARIN5202 group project: an evolutionary multi-agent collaboration platform. A human talks to a team of
LLM agents in a group chat or in private DMs; the team splits the work, bids for roles, delegates, asks
the human when needed, works in isolated sandboxes with real tools, and learns from every task.

Owners: Member 1 Nabeel Wagle (core, teams, UI), Member 2 LIU Jiayu (orchestration, human-in-the-loop; final-code
evaluation, fixes from it and the final version of this document),
Member 3 JI Guangning (tools, sandbox), Member 4 GU Tianyang (memory, evaluation harness).
Changes of 18 Dec: re-approval of revised plans (Nabeel Wagle); memory shared by role, lessons from the
human's feedback and reported recalls (LIU Jiayu).
Code lives in `multi-agent-platform/src/mas_platform/`; contracts between modules are in
[interfaces.md](interfaces.md), how evaluation is run in [evaluation_protocol.md](evaluation_protocol.md).

## 0. Requirements → where they are implemented

| Requirement (project spec) | Implementation |
|---|---|
| 2.1 1-on-1 and group chats | Message bus channels `dm:<agent>` and `group:main` (§3); web UI and CLI |
| 2.1 Autonomous decomposition, role negotiation, delegation | Planner → bidding → dependency waves (§4); `delegate` and `share_file` tools (§4.6) |
| 2.1 Human-in-the-loop: clarification and permission | Planner questions, direct-request clarify, `ask_human`, plan approval, critical-action approval, delete guards (§6) |
| 2.2 Per-agent memory and evolution | `memory.jsonl` per role, shared across teams and chats; reflection after every task and lessons from the human's feedback; TF-IDF recall, usefulness scores, playbook (§7) |
| 2.2 Isolated environments | Private workspace per agent, explicit sharing only, workspace guard for local runs, optional Docker (§8) |
| 2.3 Tools: search, file CRUD, code + tests, git | Tool gateway with 16 tools (§9) |
| 2.4 Plain-text formats | Documents are `.md` / `.txt`; HTML only when the human asks for it or approves it; PDF/Word/PPT/Excel always refused (§9) |
| 2.5 Minimal UI | Gradio page + CLI (§11) |
| 2.6 DeepSeek / HKGAI only | Own httpx client for the OpenAI-compatible API, no OpenAI/Anthropic SDKs (§12) |
| 3 Metrics: completion rate, execution time | `mas eval` harness and per-run log for test-case runs → `metrics.md` (§10) |

## 1. Overview

```
 Human ── web UI (Gradio) / CLI ──────────────────────────────────────────────┐
   │  pick a team · group chat · private DMs · answer questions · approve      │
   ▼                                                                           │
 Platform (one per team: own agents, chat history, workspaces; memory by role) │
   │                                                                           │
   ├─ group message ─► Router ──@agent / small request──► one Agent ──┐        │
   │                     │                                            │        │
   │                     └─ bigger goal ─► Controller                 │        │
   │                          1 Planner: sub-tasks + assignees + deps │        │
   │                            └ needs_clarification? ─► ask human ◄─┼────────┤
   │                          2 Bidding: agents score each sub-task   │        │
   │                          3 Plan approval ──────────────────────► ask human│
   │                          4 Dependency waves (parallel), retries, │        │
   │                            re-plan; results + files passed on    │        │
   │                          5 Synthesis by the coordinator          │        │
   │                                                                  ▼        │
   │                     Agent.run_task (ReAct loop, function calling)         │
   │                       prompt = role + team + environment + lessons + rules │
   │                       tools: gateway (files, search, code, git) ──critical─► approve
   │                              built-ins (finish, ask_human, delegate,      │
   │                                         share_file, send_message)         │
   │                       after: reflect → lesson in its role's memory.jsonl  │
   ├─ DM ──────────────► Agent.chat (same loop, DM history as context)          │
   ▼                                                                           │
 Message bus (logs/messages.jsonl) · run log (logs/runs.jsonl) → metrics ──────┘
```

## 2. Teams and configuration (Nabeel Wagle)

- **Settings** (`settings.py`): `configs/system.yaml` (LLM, limits, HITL policy, sandbox) plus a team.
  Environment variables `LLM_*` override the LLM block; the API key comes from `.env` and is never committed.
- **Teams**: the default `general` team is `configs/agents.yaml` (manager, researcher, coder, writer).
  Other teams are `configs/teams/<name>.yaml`: `title`, `coordinator`, `agents[{id, role, description, tools}]`
  and optional overrides of `llm`, `runtime`, `sandbox`, `orchestration`. Only the general team ships with
  the repository; scenario teams are created by importing a test's role file and stay on the local machine
  (`configs/teams/*.yaml` is gitignored). Imported teams get more room than the general team (60 steps with a warning at 55,
  16k-token replies, longer code timeouts). The Mid Test teams (`software`, `newsroom`, `fund`) were built this
  way.
- **Per-team runtime**: a team other than `general` runs in `runtime/teams/<name>/`, so chat history,
  workspaces and metrics never mix between teams. Memory is shared by role across teams (§7).
- **Per-chat runtime (web UI)**: each "New chat" of a team has its own folder
  `runtime/teams/<team>/conversations/<chat>/` with its own history, workspaces and run log
  (`ui/conversations.py`). A second task posted in the same chat builds on the first; a new chat starts clean.
  Data from before this change is kept as the `legacy` chat. `load_settings(team=...)`, `mas --team X ...`,
  `MAS_TEAM`, or the team picker in the UI choose the team.
- **Coordinator**: the team's `coordinator` (first agent of an imported team, `manager` in the general team)
  replaces any hard-coded manager: it receives small talk, asks the planner's questions, requests plan
  approval, runs the bidding and writes the final summary.
- **Importing a team** (`teams.py`, `mas import-team`, UI "Import a team"): reads a test's role file
  (`# Scenario N: Title`, a table of `` `id` | Role ``, and one ```text prompt per role), keeps ids, roles and
  prompts verbatim, and gives every agent files, web search, `run_python` and `run_tests` (code runs in the
  agent's guarded sandbox), so a role no rule knows can still calculate and test. Only the risky tools depend on
  the role's wording (whole-word rules): developer roles add `delete_file`; release/version/deploy roles add
  `git_commit`/`git_tag`/`git_pull`/`git_push`. Both still ask the human before acting.
  If a file doesn't follow that format, one LLM call extracts the same fields. Existing teams are never
  overwritten without `--force`.

## 3. Communication (Nabeel Wagle)

- **Message bus** (`core/events.py`): every message has a channel, sender, content and kind
  (`chat`, `task_assign`, `task_result`, `question`, `approval_request`, `system`). Channels: `group:main`
  (all agents + the human) and `dm:<agent>` (private 1-on-1). Everything is appended to
  `logs/messages.jsonl` and reloaded on start, so conversations survive restarts.
- **Context**: `bus.transcript()` gives the recent human-visible conversation (status lines left out). A group
  request gets the last 16 messages; a DM gets its own DM history. Follow-ups ("make it shorter") work because
  of this.
- **Work carried between tasks**: every group request also gets a list of the files each agent has already
  produced (`Platform.team_files()`), so a second task ("extend the booking system") builds on the first.
- **Agents talking to each other**: assignments, bids, results and delegations are posted in the group chat,
  so the human sees the collaboration; `send_message` lets an agent post to a channel itself.

## 4. Orchestration: routing, planning, negotiation, delegation (LIU Jiayu; plan re-approval by Nabeel Wagle)

### 4.1 Routing (`orchestration/router.py`)
`@agent message` goes straight to that agent. Otherwise one JSON LLM call (with the recent conversation)
returns the coordinator for greetings and small talk, the agent who did earlier work for follow-ups, a single
agent for a one-step request, or `team` for anything that needs several specialists or steps.

### 4.2 Planning (`orchestration/planner.py`)
One JSON-mode call turns the goal (plus conversation and produced files) into 1-6 sub-tasks
`{id, goal, assignee, depends_on}`; unknown agents fall back to the coordinator and bad dependencies are
removed. The planner decides first whether to ask the human (§6.1). If the human said they want to discuss a
choice that needs research first (e.g. which story to cover), the plan includes a coordinator step that
presents 2-3 options and confirms one with the human.

### 4.3 Role negotiation by bidding
Every agent receives the sub-task list with its own role, prompt and tools, and bids 0-10 on each sub-task
with a short reason (posted as "My bids: ..."). Each sub-task goes to the highest bidder; the planner's pick
gets +0.5; bids may have decimals, so another agent needs a bid more than 0.5 higher to take the sub-task. The coordinator runs the auction and only bids on sub-tasks the planner gave it,
so a tech lead keeps its spec step but can't take specialists' work. Winners are announced
("s1 → @research with 10/10").

### 4.4 Plan approval and execution (`orchestration/controller.py`)
The human approves the plan, or denies it and says what to change. The feedback is added to the planner's
context, the planner makes a new plan, every agent bids on it again, and the new version goes back to the human
(Nabeel Wagle, 18 Dec; before that, a re-made plan ran without a second approval or new bidding). After three
denied versions (`max_plan_revisions`) the run stops before any work starts and is logged as failed, not as a
crash. The feedback is also stored as a lesson for the coordinator (§7). Sub-tasks then
run in dependency waves; independent ones run in parallel (`max_workers`). Each sub-task gets the results of
its direct dependencies as context. The files produced by every earlier step it builds on (directly or
through other steps) are copied into its `inbox/<agent>/`, oldest first so a later version of a file wins.
It also gets the human's original request word for word (up to 20,000 characters), so materials and rules
in the request (data, word limits, "use only these sources") reach the agent doing the work, not only the
planner.
When a step edits a teammate's file in its inbox (e.g. a reviewer correcting the editor's article), the
edits are copied back to the author's file at the end of the step; the author's previous version is kept in
`_scratch/before-<task>/`. If the author changed the file during that step, the edits are not applied and the
group is told.

### 4.5 Recovery and synthesis
A failed sub-task is retried (`max_retries`, default 1) with the previous error as context. When the
failure was the step limit, the retry instead gets the agent's progress note and continues from it (files it
saved stay in its workspace) rather than starting over. If it still fails, the planner re-plans only the remaining work once. The coordinator then writes a short final answer
(outcome, key results, files, what failed) and a `RunReport` is produced and logged (§10).
The human's answers to the coordinator's questions (and feedback on a denied plan) are passed to every
sub-task and to the final answer, not only to the planner, so the agents doing the work see what the human
said. If the planner asks a question before proposing any steps, the question is kept and asked. If the
AI service itself fails during planning, the run stops with a clear "AI service is not responding" message
instead of a made-up one-step plan.

### 4.6 Agent-to-agent work
- `delegate(agent_id, task)`: any agent can hand a sub-task to a specialist at runtime (depth limit
  `max_delegation_depth`, no self-delegation). Files that the task names and that exist in the delegating
  agent's workspace (outside `_scratch/`; a bare file name counts if it is unique) are shared with the
  specialist, and the task text lists them ("Files sent to you with this task …"), so the specialist does not
  redo earlier work. Files the specialist creates or changes are copied back to the delegating agent's inbox
  automatically.
- `share_file(path, agent_id)`: explicitly gives one of your files to a teammate (e.g. code to the tester).
  This and the controller's dependency copies are the only ways data crosses workspaces.

## 5. The agent (Nabeel Wagle)

- **Loop** (`agents/agent.py`): native function calling, up to `max_agent_steps` (15 general, 60 scenario
  teams). If the model answers in plain text it is nudged once to call `finish`. Agents are told to save a
  first version of a deliverable early. Five steps before the limit the agent is told to stop researching,
  write its file and finish (with `success=false` and what is left if incomplete); it is never told to claim
  success. If it still reaches the limit, one extra call without tools (up to 4000 tokens) writes a short
  progress note (found, saved, still left) that becomes the failed attempt's answer; if that note is empty,
  a note is built from the workspace files and the last tool calls. Long histories are trimmed by
  shortening old tool outputs (context guard).
- **System prompt**: identity and role prompt, the team roster (for `delegate`), the environment (private
  workspace, inbox, file formats, deliverables must run without installing anything), the tools, the most
  relevant lessons from memory, and the rules:
  verify your work; ask the human when information is missing; critical actions need approval; delete only
  with `delete_file`, never from code; after a denial, stop instead of trying another way; never use one tool
  as a substitute for one you don't have; delegate what belongs to a specialist; the `finish` answer is the
  reply to the human, short and result-first (1-5 lines, paths and key facts, no step-by-step story).
- **Built-in tools**: `finish(answer, success)`, `ask_human(question)`, `delegate(agent_id, task)`,
  `share_file(path, agent_id)`, `send_message(channel, content)`.

## 6. Human-in-the-loop (LIU Jiayu)

### 6.1 Clarification
- **Before team work**: the planner asks one message with 1-3 numbered questions when the human invited
  discussion, or when a good result depends on things only the human knows (names, audience, goals, time
  horizon, risk tolerance, which repo). The answer is added to the planning context.
- **Direct and DM requests**: `human/clarify.py` makes one cheap check before the agent starts
  ("write a poem for my friend" → "What's your friend's name...?"); requests of 3 words or fewer skip it.
- **During work**: agents can call `ask_human` at any time.

### 6.2 Permission
- **Plan approval** before the team starts (`human.approve_plans`): every version of the plan, up to three.
- **Critical tools**: `delete_file`, `git_push` (config `human.critical_tools`, plus tools marked critical)
  always need approval through the ToolGateway.
- **Emptying a file counts as deleting it**: a `write_file`/`update_file` that would leave an existing
  non-empty file empty is shown as "EMPTY file ..." and needs approval.
- **Deletes done by code**: before `run_python`/`run_tests`, the workspace is backed up (up to 50 MB).
  If the code deleted or emptied files, the human is asked to keep the change; on deny the files are restored
  from the backup. This works for `os.remove`, `shutil.rmtree`, `rm` in a subprocess, or truncating a file.
- **No accidental answers**: each UI request has an id; a button click only answers the request it was shown
  for. Approvals time out to "deny" if configured (`approval_timeout_s`); every decision is kept.

### 6.3 Human interfaces
`WebHuman` (UI: the agent blocks until the human answers in the browser, at most one open request per team),
`CLIHuman` (terminal), `AutoHuman` (evaluation: approves and answers from a per-task answer list).
All of them record how long the human took (`wait_s`), so it can be left out of agent execution time.

## 7. Memory and evolution (GU Tianyang; shared role memory and human-feedback lessons by LIU Jiayu)

- **Where memory lives** (`memory/scope.py`, 18 Dec, LIU Jiayu): `memory.scope` in `configs/system.yaml`
  chooses `chat` (one file per agent and chat: `<chat>/agents/<id>/memory.jsonl`), `team` (per agent and team:
  `runtime/teams/<team>/agents/<id>/memory.jsonl`) or `role` (the default: `runtime/memory/roles/<id>/memory.jsonl`,
  shared by every agent with that id in every team and chat). The four role ids are the same in all teams of one
  type (Newsroom `chief_editor`, `reporter`, `fact_checker`, `editor`; Software `lead`, `dev`, `qa`, `release`;
  Fund `fund_manager`, `research`, `risk`, `marketing`), so what a role learns in one task is available in the
  next task of that type. Only lessons are shared; workspaces, chat history and run logs stay per chat. Each
  lesson records the team, chat and run it was learned in. Agents writing the same file at the same time take a
  lock per file. A `playbook.md` summary is generated from it. Until 18 Dec each agent had its own memory per
  chat; the R4 results in the Test Results Report were measured that way.
- **Learn**: after every task, `reflect()` asks the LLM for a summary, the root cause (for failures), one
  reusable lesson and tags. A lesson whose word set overlaps an existing one from the same kind of outcome by
  at least 75% (Jaccard similarity) strengthens it (`seen` counter) instead of being added again.
- **Learning from the human** (18 Dec, LIU Jiayu): when the human denies a plan, the feedback becomes a lesson
  in the coordinator's memory. When a group-chat message after a delivered run corrects the work (it contains
  words such as "revise", "fix", "wrong", "missing" or "do not say"; `looks_like_correction`), it becomes a lesson
  for every agent of the team. Both are stored as lessons from failures (weight 1.15) tagged `human-feedback`;
  messages shorter than 12 characters are ignored.
- **Recall**: before every task, `retrieve()` compares the goal with each lesson's record (lesson text, the task
  it came from and its tags) by TF-IDF cosine over the lessons in its memory file, and scores lesson i of n (oldest first) as
  `cos(goal, lesson) × (0.5 + usefulness) × (1.15 if from a failure else 1) × (1 + 0.1·min(seen − 1, 5))
  + 0.05·(i − 1)/(n − 1)`; lessons whose cosine is below 0.05 are dropped before scoring, and the top-k (5) go
  into the system prompt. The recency term is 0 when n = 1; a new lesson starts at usefulness 1/2. Pure Python, because DeepSeek/HKGAI have no embeddings endpoint.
- **Evolution signal**: after the task, `mark_used(ids, success)` updates each injected lesson:
  usefulness = (helped + 1) / (uses + 2). Lessons that keep helping rise, unhelpful ones sink.
- **Consolidation**: every 10 new lessons (and after an evaluation run), the most useful do's and the
  pitfalls are written to `playbook.md`.
- **Visible to the human**: the UI "Results" tab lists each agent's latest lessons with usage and
  usefulness; exports include `memory/<agent>.md`; metrics show lessons before/after a run (§10).
- **Visible recall** (18 Dec, LIU Jiayu): when lessons go into a prompt, the agent posts "Recalled N lesson(s)
  from memory: X from earlier tasks or chats, Y from failures, Z from the human's feedback" in the chat, with a
  `lessons_recalled` event listing each lesson and its origin (team, chat, run). `experiments/memory_evidence.py`
  turns these events and the role memory files into `experiments/results/memory_evidence.md`: a per-run table
  (recalls and where they came from) and a per-role table (lessons, failures, human feedback, teams, uses).

## 8. Workspace isolation and sandbox (JI Guangning; workspace guard by Nabeel Wagle)

- **Directory boundary**: every agent works in `agents/<id>/workspace/`. Ids and paths are validated;
  absolute paths, `..` traversal and symbolic links are rejected (`SandboxViolation`). Files from others only
  arrive as copies in `inbox/<sender>/` (§4.6).
- **Execution entry point**: `run_python` and `run_tests` both call `SandboxManager.run_command`; a per-agent
  lock serializes one agent's commands, different agents run concurrently. Inline code and pytest configs use
  unique files in `_scratch/`. The environment is scrubbed (no API keys or tokens are passed to child
  processes).
- **Local backend (default, no Docker needed)** with a workspace guard: the guard folder is put first on
  `PYTHONPATH`, so the agent's scripts, pytest and normal Python children load
  `sandbox/guard/sitecustomize.py`, which installs an audit hook (cannot be removed from Python) that
  - allows writing, deleting and renaming only inside the agent's own workspace (`TMPDIR` is inside it too),
  - allows reading only the workspace, Python's own installation and read-only system folders, so other
    agents' folders, the user's home and the project's `.env` are blocked,
  - blocks starting programs other than Python (`cat`, `rm`, shells, `os.system`).
  It is an application-level boundary, not an OS sandbox, and it has known gaps: a child Python started with
  `-I` or an empty environment does not load the hook and can read other agents' files, `sqlite3.connect` can
  create a database outside the workspace, `ctypes` can open any file, and the network is open. Use Docker
  where isolation has to hold.
- **Docker backend (optional, stronger)**: each command runs in a disposable non-root container with only the
  agent's workspace mounted at `/workspace`; read-only root filesystem, bounded writable `/tmp`, no network by
  default, capabilities dropped, no new privileges, 1 CPU / 512 MiB / 128 processes. If Docker or the image is
  missing it fails instead of falling back to the host. `./start.sh` builds the image when
  `sandbox.backend: docker`.
- **Timeout and output**: 60 s for Python and 120 s for pytest (120/180 s for scenario teams); at most 64 KiB
  per stream is kept; process groups (local) or containers (Docker) are killed on timeout.
- **Artifacts**: content-hash snapshots before and after execution give `created`, `modified` and `deleted`
  files, also for failed or timed-out programs; created/modified files become the task's artifacts.
- Details and experiments: [second_batch_execution.md](second_batch_execution.md),
  tools: [first_batch_tools.md](first_batch_tools.md).

## 9. Tools (JI Guangning)

| Tool | What it does | Notes |
|---|---|---|
| `web_search`, `fetch_url` | SerpAPI (course key) first, then DuckDuckGo, Bing and Wikipedia; fetch a page as text | results cached per process; a failing or slow (> 8 s) backend is skipped for 2 min; `fetch_url` returns ≤ 20,000 characters per call and reads on with `offset` |
| `read_file`, `write_file`, `append_file`, `update_file`, `list_files`, `search_files` | file operations inside the workspace | size limit `max_file_kb`; PDF/Word/PPT/Excel refused; a new `.html` file needs the human's request or approval; emptying a file needs approval |
| `copy_files` | copy a file or folder inside the workspace, keeping its layout (e.g. a shared project out of `inbox/` so it can be committed) | same path checks; refuses unsupported document formats or emptying a non-empty file |
| `delete_file` | delete a file | critical: always asks the human |
| `run_python`, `run_tests` | run a script / pytest in the sandbox | file changes reported; deletes by code need approval |
| `git_commit`, `git_push` | commit in the workspace repo, push a branch (and optionally a tag) to GitHub | push is critical; token from `GITHUB_TOKEN`, scrubbed from all output and logs; a rejected push tells the agent to pull first |
| `git_tag` | mark the latest commit with a version (`v1.0.0`) and a release note, or list tags | local only; an existing tag is never moved |
| `git_pull` | bring GitHub commits and tags into the workspace repo, or get an existing project into an empty folder | fast-forward only: stops on diverged history or when it would overwrite uncommitted work |

Every tool call goes through `ToolGateway.dispatch`: unknown tools and tools the agent isn't allowed to use
are refused, arguments are checked, approvals are requested, exceptions become `ToolResult(ok=False)`, and the
call is logged. Agents only see the tools listed for them in their team file.

Documents are Markdown or plain text (`sandbox/formats.py`). PDF, Word, PowerPoint and Excel are always
refused by the file tools, copying and sharing, and omitted from review/export. HTML is allowed only per
request: if the human's message (or an answer to an agent's question) names it ("HTML slides", "a web page",
"in a browser"), creating `.html` is allowed for that request; otherwise the first new `.html` file, whether
written by a file tool or created by code, asks the human "Allow HTML for this task?". Approval lasts for
the rest of the request; a denial removes the file and tells the agent to deliver Markdown/text. Editing an
existing `.html` file needs no new approval, so a follow-up task can extend an app it already made.

Search (`tools/search.py`): with `SERPAPI_API_KEY` in `.env`, `web_search` uses SerpAPI's Google results; without
it, or when it fails, the next backend answers. The last backend is always tried. `fetch_url` ends a cut page with
`[truncated: characters a–b of N; read on with offset=b]`, so an agent reads a long page in parts instead of
retrying with ever larger limits.

## 10. Evaluation and metrics (GU Tianyang; scenario metrics by Nabeel Wagle)

- **Harness** (`mas eval <tasks.jsonl> [--limit N] [--only ids] [--no-memory]`): JSONL tasks with checks
  (`file_exists`, `file_contains`, `answer_contains`, `python_runs`, `asked_human`, `approval_requested`,
  `success`, `llm_judge`); workspaces wiped between tasks, memory kept (so evolution can be measured, and
  `--no-memory` gives the ablation); every exception counts as a crash and the suite continues. Output:
  `evaluation/results/<time>/report.md` and `results.json`.
- **Test-case runs** (the mid/final test sets are run through the UI): every request is appended to
  `logs/runs.jsonl` with kind (team / direct / dm / crash), success, sub-tasks done/total, retries, re-plan,
  wall-clock time, time waiting for the human, agent-only time, LLM calls and tokens.
- **Metrics** (`evaluation/metrics.py: scenario_metrics`): task completion rate (goals) and sub-task
  completion rate, crash rate, execution time total/mean/median/p90 both wall clock and agents-only,
  human waiting time, questions and approvals, retries and re-plans, LLM calls and tokens, and memory
  evolution per agent (lessons before the first run vs now, from successes/failures, times used, usefulness).
  Shown in the UI "Results" tab, printed by `mas --team X metrics`, and saved in every export.
- **Export for grading** (`mas --team X export` or the UI button): `transcript.md` (whole dialogue), `metrics.md`
  and `metrics.json`, `team.md`, `outputs/<agent>/...`, `memory/<agent>.md`, plus a zip.
- **Clean runs**: `mas --team X reset` (UI "Start fresh") archives chat, run log, checkpoints and workspaces to
  `archive/<time>/`, keeping memory so its evolution across the test set is visible; role memory lies outside
  the team folder and is never archived.

## 11. User interface (Nabeel Wagle)

`./start.sh [ui|cli|setup|test] [team]` checks Python, the virtual environment, packages, the API key and
(only for the Docker backend) Docker, then starts. The Gradio page (`ui/web.py`, `mas ui`) has a team picker
and "Import a team", the group chat and one DM per agent, a status tag (ready / working / waiting for you),
a question/permission card, a **Files** tab (preview and download supported files, export, start fresh) and a
**Results** tab. Agents run in a background thread;
the page polls the bus once per second. The CLI (`mas chat`, `mas chat --dm <agent>`, `mas run`) offers the
same chats in a terminal.

## 12. LLM backbone (Nabeel Wagle)

`llm/client.py` calls the OpenAI-compatible `/v1/chat/completions` of HKGAI (default model
`t2_hkgai-v3_fp8_1m_e7` at `https://test-new-api.hkchat.app`) or DeepSeek with httpx: function calling, JSON mode (`chat_json`), retries with
backoff, timeouts and token/latency accounting (`llm.usage`). HKGAI's model reasons before answering, so every
structured call gets enough output tokens (clarify/route 800, bids 2000, reflection 1500); with smaller limits
the JSON was cut off and the step silently skipped, which was found and fixed during testing.
Configuration accepts only HTTPS hosts of HKGAI (`*.hkgai.net`, `*.hkchat.app`) and DeepSeek (plus the mock client for tests);
`MockLLMClient` replays scripted responses for the offline unit tests (no API key needed).

## 13. Runtime layout

```
multi-agent-platform/runtime/                 (gitignored)
├─ memory/roles/<id>/memory.jsonl                            role memory (default scope), shared by all teams
├─ agents/<id>/workspace/ , playbook.md                      general team
├─ logs/messages.jsonl , logs/runs.jsonl
├─ checkpoints/<run>.json                                    task state of each team run
├─ export/<time>/ (+ .zip)                                   exports for grading
└─ teams/<team>/  same layout per scenario team, plus archive/<time>/ after a reset
   └─ conversations/index.json , conversations/<chat>/  one full runtime per web-UI chat
```

## 14. Changes from testing and known limitations

Changes made on 17 Dec (LIU Jiayu) and 18 Dec (member named) after the final evaluation runs; all but the first
have unit tests; the evidence is in
the Test Results and Performance Report (`docs/report/`) and `experiments/test_log_2026-12-17.md`:

| Problem found | Change |
|---|---|
| New HKGAI key rejected (401) | base URL `https://test-new-api.hkchat.app`; host allow-list extended (`settings.py`) |
| Searches took 12–13 s under parallel load | SerpAPI first, cache, skip a slow or failing backend; now 0.4–3 s |
| Delegated tasks arrived without their files | files named in the task travel with it (§4.6) |
| Pages silently cut at 20,000 characters | `fetch_url` paging with `offset` |
| A re-made plan ran without approval (R4) | every version re-bid and re-approved; stop after three (18 Dec, Nabeel Wagle) |
| A new chat started with empty memory | memory per role across teams and chats (18 Dec, LIU Jiayu) |
| Human corrections were not learned | plan feedback and corrections stored as lessons (18 Dec, LIU Jiayu) |
| Memory use was not visible | recalls posted with each lesson's origin; `experiments/memory_evidence.py` (18 Dec, LIU Jiayu) |

Known limitations:

- The final answer is written by the coordinator from the agents' reports, not from the run log, so it can
  claim work that did not happen; the human's review is still needed for correctness.
- A verification step can find errors that no later step fixes, because plans do not end with check → fix →
  re-check.
- Each agent edits its own copy of shared files, so a fix made in one copy can be lost.
- Reflection summarises the agent's own sub-task, so a lesson reaches only agents with the same role id, not
  teammates, and a correction is recognised by keywords, so one phrased without them is not learned.
- The local workspace guard is an application-level boundary (Python audit hook) with known gaps (§8);
  Docker is the stronger option when it is available.
- `git_push` needs a `GITHUB_TOKEN`; it is unit-tested with fake remotes.
- Shared role memory can bring a lesson from one task into an unrelated one; only the relevance threshold
  filters it. The planner does not read lessons. In a trial where it did (`experiments/results/memory_onoff.md`), memory
  gave better plans and fewer step-limit stops but took more time.
- Long scenario steps can reach the step limit (15 in the general team, 60 in scenario teams); the step warning
  and the progress note keep the retry short, but a retry still costs time.
- Execution time depends on the HKGAI service's latency and disconnects, which vary during the day.
