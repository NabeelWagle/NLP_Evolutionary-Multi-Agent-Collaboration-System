# Interfaces

The contracts between modules. If you need to change one, tell the team first and update this file.
Architecture and reasons: [architecture.md](architecture.md).

## Settings and teams — `settings.py`, `teams.py`
- `load_settings(config_dir=None, team=None) -> Settings`: `configs/system.yaml` + the team
  (`general` = `configs/agents.yaml`, otherwise `configs/teams/<team>.yaml`). Fields used elsewhere:
  `llm`, `runtime.max_agent_steps`, `human.*`, `sandbox.*`, `orchestration.*`, `memory.*`, `agents: [AgentSpec]`,
  `team`, `team_title`, `coordinator`, and the property `runtime_path` (`runtime/` or `runtime/teams/<team>/`).
- `list_teams() -> [(name, title)]`.
- `AgentSpec(id, role, description, tools, system_prompt?)`.
- `teams.import_team(source, name=None, llm=None, force=False) -> (team_dict, path)`; also `parse_role_file(text)`,
  `build_team(text, llm, name)`, `tools_for(role, prompt)`, `write_team(team, force)`.

## Data models — `core/schemas.py`
- `Message(channel, sender, content, kind, task_id, metadata, ts)`. Channels are `dm:<agent_id>` (1-on-1 with the
  human) or `group:<name>` (default `group:main`). Kinds: chat, task_assign, task_result, question,
  approval_request, system.
- `Task(id, goal, parent_id, assignee, created_by, depends_on, status, result, error, artifacts, metadata, started_at, finished_at)`
- `Plan(goal, subtasks: [SubtaskPlan(id, goal, assignee, depends_on)], needs_clarification)`
- `ToolResult(ok, output, error, artifacts, file_changes)`
- `AgentOutcome(task_id, agent_id, success, answer, steps, tool_calls, error)`

## Message bus — `core/events.py`
`bus.post(channel, sender, content, kind=...)`, `bus.subscribe(channel | "*", fn)`, `bus.history(channel)`,
`bus.transcript(channel, limit, max_chars)`. Every message is appended to `<runtime>/logs/messages.jsonl` and
reloaded at start.

## Run log — `core/runlog.py`
`run_clock(human, llm)` → start marker; `stop_clock(start, human, llm)` → `{started, finished, duration_s,
human_wait_s, agent_time_s, llm_calls, tokens}`; `append_run(path, record)`, `read_runs(path)`,
`runs_path(runtime_root)` = `<runtime>/logs/runs.jsonl`; `record_single(...)` for @agent requests and DMs.
Field meanings: [evaluation_protocol.md](evaluation_protocol.md#what-is-recorded).

## LLM — `llm/client.py`
`llm.chat(messages, tools=None, json_mode=False, **kw) -> LLMResponse(content, tool_calls)`,
`llm.chat_json(messages, **kw) -> dict`, `llm.usage` (`calls`, `prompt_tokens`, `completion_tokens`, `as_dict()`).
`MockLLMClient(script | [responses])` is for offline tests: `script(messages, tools) -> LLMResponse`.

## Tools — `tools/gateway.py`
Subclass `Tool` (`name`, `description`, `parameters` JSON schema, `critical`, `run(ctx, **args) -> ToolResult`),
register it in `tools/__init__.py:default_tools()` and allow it per agent in the team file.
`ToolContext` gives the tool `agent_id`, `workspace`, `sandbox`, `settings`, `human`, and `task_id`.
`ToolGateway.dispatch(ctx, name, args, allowed)` checks permission, asks `human.approve()` for critical tools and for
writes that would empty an existing file, and logs the call. Tools must never raise: return
`ToolResult(ok=False, error=...)`.

## Sandbox — `sandbox/manager.py`
`sandbox.workspace(agent_id) -> Path`, `sandbox.resolve(agent_id, rel_path)` (raises `SandboxViolation` on escape),
`sandbox.share(from, rel_path, to)` (copies into `<to>/workspace/inbox/<from>/`), `sandbox.list_outputs(agent_id)
-> [(rel_path, size)]` (own files, not inbox or `_scratch`), `sandbox.run_command(agent_id, argv, timeout) ->
CommandResult(exit_code, stdout, stderr, timed_out, backend, file_changes)`. The local backend loads
`sandbox/guard/sitecustomize.py` in every Python process it starts (workspace-only file access).

## Human-in-the-loop — `human/approvals.py`, `human/clarify.py`, `ui/web.py`
`HumanInterface.ask(agent_id, question, channel) -> str`, `HumanInterface.approve(agent_id, action, channel) -> bool`,
attribute `wait_s` (seconds spent waiting for the human). Implementations: `CLIHuman`, `AutoHuman` (evaluation),
`WebHuman` (UI; `respond(answer, request_id)` answers only the request it was shown for).
`clarifying_question(llm, agent_id, text, history) -> str | None` for direct requests and DMs.

## Memory — `memory/`
- `JsonMemoryStore(agent_id, path)`: `.add(MemoryRecord)` (dedupes), `.all()`, `.mark_used(ids, success)`,
  `.consolidate()` (writes `playbook.md`), `.stats()`
- `MemoryRecord(agent_id, task_goal, success, summary, lesson, tags, metadata, ts, uses, helped, seen)`,
  property `usefulness`
- `retrieve(store, query, k) -> list[MemoryRecord]`, `format_lessons(records) -> str`
- `reflect(llm, agent_id, goal, outcome) -> MemoryRecord` (called after every task)

## Agent — `agents/agent.py`
`agent.run_task(task, context="", channel=..., depth=0) -> AgentOutcome`, `agent.chat(text) -> str` (DM, logged to the
run log), `agent.clarify(text, history, channel) -> str`. Built-in LLM tools: `finish`, `ask_human`, `delegate`,
`share_file`, `send_message`.

## Orchestration — `orchestration/`
- `Router(registry, llm, coordinator).route(text, history) -> (agent_id | None, text)`
- `Planner.plan(goal, extra_context) -> Plan`, `Planner.negotiate(plan, specs, post) -> Plan` (bidding),
  `Planner.replan(goal, done, failed) -> [SubtaskPlan]`
- `controller.run_goal(goal, channel, context) -> RunReport(run_id, goal, success, final_answer, subtasks_total,
  subtasks_succeeded, duration_s, tasks, plan, error, retries, replanned)`; also appends a line to the run log.
- `controller.delegate(from, to, goal, depth) -> AgentOutcome` (wired as every agent's `delegate_fn`).

## App — `app.py`
`build_platform(settings=None, llm=None, human_mode=None, human=None, team=None) -> Platform` (settings, llm, bus,
sandbox, gateway, registry, router, controller, human). `platform.handle_group_message(text)` is the group-chat entry
point; `platform.team_files()` lists what every agent has produced.

## Evaluation and export — `evaluation/`, `export.py`
- `run_suite(tasks_file, limit, memory, only, verbose)` (harness), `compute_metrics(results)`, `report_markdown(...)`
- `scenario_metrics(runs, messages, memory) -> dict`, `scenario_report_markdown(title, metrics, runs) -> str`
- `export.team_metrics(settings) -> (metrics, markdown)`, `export.export_team(settings) -> (folder, zip)`,
  `export.reset_team(settings, wipe_memory=False) -> archive_folder`

## CLI — `cli.py`
`mas [--team T] [--human cli|auto_approve] <command>`: `chat [--dm agent]`, `run "goal"`, `agents`, `teams`,
`import-team <file|folder> [--name] [--force]`, `ui [--port] [--share]`, `eval <tasks.jsonl> [...]`,
`trace [run_id|last]`, `metrics`, `export`, `reset [--wipe-memory]`.


## Web dashboard and progress data

- Task progress reads live snapshots and historical checkpoints, with message events as a fallback for
  direct requests. An unfinished checkpoint without a live worker is displayed as Interrupted.
- Controller.current_store is the latest team run's TaskStore; store.snapshot() returns detached JSON
  data. Checkpoints are replaced atomically. Subtask metadata includes run_id, local_id and live attempts.
- Agent messages carry task_started, tool_started and tool_finished metadata with run/task ids. Completed
  tool events include status, error and elapsed time. The UI puts these events in Tool activity, outside chat.
- WebHuman.task_context(task_id) binds a pending request to its calling task with thread-local storage.
  TeamSessions.try_start claims a team before a worker starts, preventing duplicate submissions.
- New memory metadata keeps run_id, task_id and sources (run/task/timestamp). Deduplication merges sources.
  Legacy task ids can be resolved through checkpoints; unidentified lessons remain under All runs.
- Results preserve scenario_metrics definitions, filter by run and agent, and exclude unfinished requests
  from completion statistics. The views read existing runtime data without migrating it.
- Tool execution binds its run/task with a ContextVar. Delegated tasks inherit the parent run and are
  checkpointed under their calling task, so their progress and lessons remain visible under that run.
  Grading metrics continue counting planned root subtasks, while progress also displays nested delegation.
