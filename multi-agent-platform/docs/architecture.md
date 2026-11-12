# Architecture

> Living document. Each member expands the section for their area. This is the basis of the final System Architecture Document.

```
 Human (CLI: group chat / DM)
        │
        ▼
 Router ──@agent──► single Agent (direct request)
        │
        └─goal──► Controller ──► Planner (LLM, JSON plan: subtasks + assignees + depends_on)
                      │              └─ needs_clarification? → HumanInterface.ask
                      ▼
               run subtasks in dependency order
                      │   (results + shared files of dependencies → next agent's context/inbox)
                      ▼
                 Agent.run_task  ◄──── memory: retrieve lessons → system prompt
                   loop: LLM (DeepSeek function calling)
                     ├─ gateway tools (files/search/git; Python/pytest → sandbox backend)
                     │     └─ critical tool → HumanInterface.approve
                     ├─ ask_human → HITL
                     ├─ delegate → Controller.delegate → another Agent
                     └─ finish → AgentOutcome
                   after: reflect → MemoryRecord appended to the agent's memory.jsonl
                      ▼
               Synthesizer (LLM) → final answer + RunReport (metrics)
```

## 1. Multi-agent routing and delegation (LIU Jiayu)
- **Entry points:** in group chat, `@agent msg` goes straight to that agent. Otherwise the Router makes one LLM call to decide between a single agent (small request) and a team plan. `/dm agent` opens a private 1-on-1 channel (`dm:<agent>`).
- **Planning:** the Planner turns the goal into 1–6 sub-tasks `{id, goal, assignee, depends_on}` with JSON mode. Unknown agents or dependencies are cleaned up.
- **Negotiation:** for plans with 2 or more sub-tasks, each assignee gets a short LLM call to accept or decline (with a reason and a suggested agent). Declined sub-tasks are reassigned, and all of it is posted to the group chat.
- **Execution:** sub-tasks run in dependency waves. Independent sub-tasks in a wave run in parallel (ThreadPoolExecutor, `max_workers`). Results of dependencies go to the next agent as context, and produced files are copied into its `inbox/`.
- **Agent-to-agent delegation:** any agent can call `delegate(agent_id, task)` at runtime, up to `max_delegation_depth`.
- **Recovery:** a failed sub-task is retried (`max_retries`) with the previous error as context. If it still fails, the Planner re-plans the remaining work once. Sub-tasks that are recovered this way are marked as superseded.

## 2. Memory and evolution (GU Tianyang)
- **Per-agent memory:** `runtime/agents/<id>/memory.jsonl`, never shared, plus a generated `playbook.md`.
- **Learn:** after every task, `reflect()` asks the LLM for a summary, the root cause (for failures), a reusable lesson and tags. Near-identical lessons are merged, and a `seen` counter strengthens them.
- **Recall:** before every task, `retrieve()` ranks lessons by TF-IDF cosine × usefulness × failure weight (1.15) + recency. The top-k are injected into the system prompt.
- **Evolution signal:** after the task, `mark_used(ids, success)` updates `uses` and `helped` for each injected lesson, with usefulness = (helped+1)/(uses+2). Lessons that keep appearing in successful runs rise and unhelpful ones sink.
- **Consolidation:** every N lessons (and after each evaluation), the best do's and the pitfalls are written to playbook.md.

## 3. Sandbox and isolation — Member 3: JI Guangning

- **Directory boundary:** every agent uses `runtime/agents/<id>/workspace/`. IDs and paths are validated; absolute paths, parent traversal and symbolic links are rejected. Explicit `sandbox.share()` copies into the receiver's `inbox/`.
- **Execution entry point:** `run_python` and `run_tests` both call `SandboxManager.run_command`. A per-agent reentrant lock serializes execution; different agents can execute concurrently. Inline code and isolated pytest configurations use unique `_scratch` files. Workspace imports are enabled without inheriting the host's `PYTHONPATH`.
- **Backends:** Docker is the normal backend after validation. The explicit `local` backend runs trusted code with a restricted environment, but is not an OS security sandbox. Docker missing, stopped, or missing an image returns a failure and never falls back to host execution. Search and Git remain controlled host tools; they do not execute inside the Python container.
- **Container boundary:** each command starts a disposable non-root container with only that agent's workspace mounted at `/workspace`. The root filesystem is read-only, `/tmp` is a bounded writable tmpfs, networking is disabled by default, capabilities are dropped, and new privileges are forbidden. Defaults are 1 CPU, 512 MiB memory and 128 processes.
- **Timeout and output:** defaults are 60 seconds for Python and 120 seconds for pytest. Reader threads drain both streams while retaining at most 64 KiB each, marking discarded output. Local process groups are terminated on timeout (including descendants); Docker containers are forcibly removed after each invocation. A cleanup failure is reported instead of silently claiming success.
- **Artifacts:** content-hash snapshots before and after execution identify `created`, `modified`, and `deleted` paths, including changes from failed/timed-out programs. Internal directories and symlinks are excluded. `ToolResult.file_changes` and tool logs contain relative changes; `ToolResult.artifacts` contains existing created/modified absolute paths. Task summaries retain partial outputs and filter deleted or invalid paths before dependency sharing.
- **Testing:** normal pytest runs use trusted local fixtures and mock HTTP/LLM responses. The explicit `docker` marker enables real container tests, including a reachable control service for the network-isolation experiment. No real model API or GitHub push is needed.

See [second-batch setup and verification](second_batch_execution.md) for commands, limits and experiment records.

## 4. Human-in-the-loop (LIU Jiayu)
- **Clarification before planning:** the planner sets `needs_clarification` when the result depends on details only the human knows, such as names or preferences. The manager asks before work starts.
- **Clarification during work:** agents have an `ask_human` tool.
- **Permission:** tools listed in `human.critical_tools` (default: delete_file, git_push), plus any tool marked `critical`, need approval through the ToolGateway. The CLI supports `approval_timeout_s` (no answer means deny). Every decision is kept in an audit list.
- **Evaluation mode:** `AutoHuman` approves and answers from a per-task answer dict, so the test set runs unattended.

## 5. Evaluation harness (GU Tianyang)
- **Running it:** `mas eval <tasks.jsonl> [--limit N] [--only ids] [--no-memory]`. Tasks are JSONL `{id, category, goal, mode?, answers?, checks[]}`.
- **Isolation:** workspaces are wiped between tasks, but memory persists, so evolution can be measured. Every exception counts as a failed task (crash), and the suite continues.
- **Checks:** file_exists, file_contains, answer_contains, python_runs, asked_human, approval_requested, success, and llm_judge.
- **Metrics:** goal completion rate, sub-task completion rate, check pass rate, crash rate, and execution time (total, mean, median, p90). Also LLM calls and tokens, retries and re-plans, per-category rates, and memory growth per agent. Output goes to `evaluation/results/<time>/report.md` and `results.json`.
