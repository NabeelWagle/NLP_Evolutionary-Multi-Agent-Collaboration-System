# Architecture

This document introduces the multi-agent spine that is implemented now: how a human task becomes agent work, how agents are isolated, how they remember past runs, and how the harness scores a run.

It matches the code under `src/mas_platform`. Search, GitHub push, a Docker sandbox, and a chat-app UI are specified as extension points and are not implemented yet.

## What a run does

A group task (`mas run`) and a private message (`mas dm`) share the same agent loop. The group path can plan first. The private path skips planning and talks to one agent.

```text
human
  │
  ▼
CLI  ──writes the task to the event log──►  group  or  dm:<agent>
  │
  ▼
Controller
  │
  ├─ Planner (group tasks only)
  │    asks the model for a short list of subtasks and assignees
  │    if that reply is not usable, the whole task goes to the coder
  │
  ▼
for each subtask, in order:
  Router picks the agent
  AgentRunner loops: model reply → tool, question, or final answer
  the agent sees earlier agents' messages, not their files
  new or edited files are copied to runtime/artifacts/<task id>/<agent id>/
  │
  ▼
checks (expected files and substrings, if the task lists any)
metrics and a JSON record of the run
```

`app.py` is the only place that wires these pieces together. Tests pass a scripted model into `build_controller` so they never call the network.

## Where each piece lives

| Concern | Module | Role |
| --- | --- | --- |
| Task, subtask, episode, and run records | `core/schemas.py` | Shared data the rest of the code stores and passes around |
| Group and private transcripts | `core/events.py` | Append-only JSONL event log |
| Keys, model, and limits | `settings.py`, `configs/system.yaml`, `.env` | Environment overrides the YAML file |
| Model call | `llm/client.py` | OpenAI-style chat completions for DeepSeek or HKGAI |
| Who exists, and which tools they may use | `configs/agents.yaml`, `agents/registry.py` | One runner, one sandbox, one memory file per agent |
| One agent's loop | `agents/agent.py` | Reason, call a tool, ask a human, or finish |
| Split and assign | `orchestration/planner.py`, `orchestration/router.py` | Planner proposes assignees; the router accepts only known agents |
| Run a task to a record | `orchestration/controller.py` | Times the run, catches a fatal error, writes outputs |
| Private workspace | `sandbox/manager.py` | One directory per agent, with path checks |
| File and Python tools | `tools/files.py`, `tools/python_exec.py`, `tools/gateway.py` | The only actions an agent can take today |
| Past runs | `memory/store.py`, `memory/retrieval.py`, `memory/reflection.py` | Per-agent JSONL, a few relevant episodes injected next time |
| Clarification and approval | `human/approvals.py` | Interactive prompts, or an unattended policy for the harness |
| Score | `evaluation/checks.py`, `evaluation/metrics.py`, `evaluation/runner.py` | File checks, completion rates, elapsed time |

The current roster is two agents:

- `coder` can list, read, write, and delete files, and can run Python.
- `analyst` can list, read, and write files. It cannot run code or delete files.

Both are limited to `.md`, `.txt`, and `.py`.

## Communication

There is no separate chat server. The transcript is `runtime/events.jsonl`.

- `mas run` posts the human task on the `group` channel, then posts each agent's result, question, answer, and approval on that same channel.
- `mas dm <agent> "..."` uses the channel `dm:<agent id>` and does not call the planner.
- `mas transcript --channel group` prints a channel. `mas agents` prints the roster and each agent's tools.

Later agents on a group task receive earlier agents' final text inside the prompt, under "Results other agents already posted". They do not receive access to those agents' directories. That is the collaboration boundary: agents coordinate by messages, and files stay private.

## Delegation

For a group task, `Planner.plan` sends the roster and the user instruction to the model. The model must answer with JSON:

```json
{"subtasks":[{"id":"s1","assignee":"coder","instruction":"..."}]}
```

The planner keeps at most `max_subtasks` entries (4 by default). An assignee must match an agent id or a unique role in `configs/agents.yaml`. Unknown assignees are dropped. If the model returns nothing usable, or the call fails, the planner assigns the original instruction to the coder. The coder is chosen because it is the agent whose tool list includes `run_python`.

`mas run --no-decompose` skips that call and sends the original instruction straight to the coder. Use it while debugging, when a planning call is not worth the API spend.

Subtasks run in the listed order. Each agent also sees the original group task, so a short subtask instruction cannot drop the user's constraints.

## The agent loop

`AgentRunner` gives the model a system prompt with its role, its allowed tools, and a few past episodes. The user prompt contains the group task, this subtask, and any earlier results.

The model must reply with one JSON object:

- `{"type":"tool","name":"...","arguments":{...}}` runs one tool.
- `{"type":"final","content":"..."}` ends the subtask successfully.
- `{"type":"ask_human","question":"..."}` pauses for a person.

Fenced JSON is accepted. A reply that is not one of those actions is sent back with a reminder, and the step is retried. The loop stops after `max_agent_steps` (8 by default). Stopping that way marks the subtask failed. It is not recorded as a fatal crash.

An agent can ask at most two questions. A third attempt is told to finish. A tool the agent is not allowed to use returns an error string listing the tools it does have, and the loop continues.

## Human in the loop

Two situations pause for a person:

- The model emits `ask_human` because some missing fact would change the result.
- The model calls `delete_file` or `run_python`. Those two tools are marked `requires_approval` in the gateway. The file is not deleted, and Python does not start, until the gate says yes.

`human_mode` in `configs/system.yaml` chooses the gate:

- `interactive` is the default. The CLI prints the question or the tool arguments and waits for input. Approval defaults to no unless you answer `y` or `yes`.
- `auto` is for the harness. Questions receive a fixed instruction to proceed with a reasonable assumption, and critical tools are allowed. `mas suite` always uses this mode. `mas run --auto` uses it for one task.

Every question, answer, and approval is written to the event log, including auto-mode decisions.

## Sandbox

Each agent owns one directory:

```text
runtime/sandboxes/<agent id>/workspace/
```

`Sandbox.resolve` rejects absolute paths and any relative path that lands outside that directory, including `../` escapes. Tools never receive a raw path from the model. They resolve it first. A failed check comes back as an `error:` string so the agent can try a different path instead of crashing the run.

Python runs as a subprocess of the current interpreter, with `-I`, a timeout (`python_timeout_s`, 20 seconds), and a working directory set to that agent's workspace. Environment variables whose names contain `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, or `CREDENTIAL` are removed before the process starts, so the API key is not visible to generated code.

This is process-and-directory isolation on the host machine. `docker/Dockerfile.agent` is still only a note. A container per agent would be a stricter sandbox and is left for a later change.

After a subtask, files whose contents changed are copied to `runtime/artifacts/<task id>/<agent id>/`, and the run record is written to `manifest.json` beside them. The sandbox directory remains the place the agent actually worked.

## Tools

`build_tool_map` is the only registry. An agent can call a tool only if both the map and its entry in `configs/agents.yaml` include it. A name that is in the YAML but not in the map produces a warning and is omitted.

| Tool | Approval | Behavior |
| --- | --- | --- |
| `list_files` | no | Lists up to 200 relative paths in the sandbox |
| `read_file` | no | Reads a `.md`, `.txt`, or `.py` file |
| `write_file` | no | Creates or replaces one of those files. Content is capped at 200,000 characters |
| `delete_file` | yes | Deletes one file. Directories are refused |
| `run_python` | yes | Writes optional source to a `.py` file, then executes it. Returns the exit code, stdout, and stderr |

`tools/search.py` and `tools/git.py` document the signatures for web search and for commit-and-push. They are not registered, so the model cannot call them. Adding one means implementing `run`, registering a `Tool` in `build_tool_map`, and listing the name on an agent in `configs/agents.yaml`.

## Memory and evolution

Each agent has its own log:

```text
runtime/memory/<agent id>.jsonl
```

When a subtask ends, success or failure, the runner appends an episode: the task id, the instruction, whether it finished, a short summary, the tools it used, and the files it changed. The log reader keeps the last 200 lines and skips a corrupt line.

Before the next subtask, `select_episodes` picks up to three episodes. It prefers episodes whose instruction or summary shares words with the new instruction. If nothing overlaps, it uses the three most recent. Those lines are placed in the system prompt as past experience, with an explicit success or failure label. The instruction in the prompt tells the agent to treat a failed tool sequence as a warning.

There is no vector database and no extra model call that rewrites the lesson. The evolution step is retrieval of the raw record into the next prompt. A vector index can replace `select_episodes` later without changing the episode file format.

## Model client

`HttpChatClient` posts to `<LLM_BASE_URL>/chat/completions`. A base URL that already ends in `/chat/completions` is used as given, so both `https://api.deepseek.com` and a versioned `/v1` root work.

The key is read from `LLM_API_KEY`, then `DEEPSEEK_API_KEY`, then `HKGAI_API_KEY`. The default model in `configs/system.yaml` is `deepseek-chat`. This team's handout is HKGAI, so `.env` sets `LLM_BASE_URL=https://api1.hkgai.net/v1` and `LLM_MODEL=t2_hkgai-v3_fp8_1m_e7`. The client then calls `https://api1.hkgai.net/v1/chat/completions`. `.env` is gitignored. `.env.example` lists the variable names and does not contain a key.

A missing key, an HTTP error, or an empty completion raises `LLMError`. During a subtask that error fails that subtask. During planning it triggers the coder fallback instead of aborting the run. The key is not included in the error text.

`ScriptedChatClient` returns queued strings. The unit tests use it.

## Evaluation

A task file is JSON:

```json
{
  "id": "hello-md",
  "instruction": "Create hello.md containing hello",
  "expect_files": ["hello.md"],
  "expect_substrings": {"hello.md": "hello"}
}
```

`expect_files` and `expect_substrings` are optional. When they are present, the goal succeeds only if every subtask finished and those checks pass in some agent's sandbox. `evaluation/dev_tasks/hello.json` is a sample. The closed course test set is not in the repo. Drop its JSON files in a directory and run `mas suite` on that directory.

The report written to `runtime/evaluation/latest_report.json` contains:

- `goal_completion_rate`: share of tasks that succeeded and did not hit a fatal error.
- `subtask_completion_rate`: share of subtasks whose agent loop finished with a final answer.
- `fatal_crashes`: runs where an unexpected exception escaped the per-subtask handler.
- `mean_elapsed_s`: average wall time from task start to the saved record.
- `runs`: one compact entry per task, including elapsed seconds and a clipped final output.

A subtask that runs out of steps, gets a model error, or fails a file check counts as not completed. It counts as a fatal crash only when something outside that handling raises. Each full record is also appended to `runtime/metrics.jsonl` and stored under `runtime/tasks/<task id>.json`.

`mas suite` returns exit code 0 only when every goal succeeded and there were no fatal crashes.

## Commands

From `multi-agent-platform`, after `py -3 -m pip install -e .` and a filled-in `.env`:

```text
py -3 -m mas_platform agents
py -3 -m mas_platform run "Write notes.md explaining the project"
py -3 -m mas_platform run --task evaluation/dev_tasks/hello.json --auto
py -3 -m mas_platform run --no-decompose "Create hello.md that says hello"
py -3 -m mas_platform dm coder "Create hello.md that says hello"
py -3 -m mas_platform suite evaluation/dev_tasks
py -3 -m mas_platform transcript --channel group
```

`runtime/` is gitignored. It holds sandboxes, memory, transcripts, artifacts, and reports from local runs.

## Not in this slice

These stay open so other people can take a piece without rewriting the spine:

- Internet search (`tools/search.py`).
- Commit and push (`tools/git.py`), which still needs an approval step and a token that is not stored in the repo.
- A container sandbox instead of a host directory plus a subprocess.
- A Telegram, Slack, or Gradio front end. The CLI is the UI this slice ships.
- A vector store. JSONL memory is the mechanism the course allows, and it is what the prompt uses today.
