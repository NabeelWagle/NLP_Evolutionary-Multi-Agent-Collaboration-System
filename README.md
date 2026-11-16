# NLP_Evolutionary-Multi-Agent-Collaboration-System

## How to run (Mac / Linux)

All commands start from the repository root.

**Before the first run:**
1. Install **Python 3.10+** (https://www.python.org/downloads/). Docker is **not** needed.
2. Have the team's **HKGAI/DeepSeek API key** ready (ask Nabeel; never commit it).
3. Get the code:
   ```bash
   git clone https://github.com/NabeelWagle/NLP_Evolutionary-Multi-Agent-Collaboration-System.git
   cd NLP_Evolutionary-Multi-Agent-Collaboration-System
   ```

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
| 5–6. Docker | skipped (the default sandbox runs code locally) | only used if you switch to `backend: docker` |

Then it opens the web UI at **http://127.0.0.1:7860**. Stop it with `Ctrl+C`.

**Other options:**
```bash
./start.sh cli      # terminal group chat instead of the web UI
./start.sh test     # run the unit tests
./start.sh setup    # only check/set up, don't start anything
```

**More commands** (run inside `multi-agent-platform/`, after `./start.sh setup` has run once):
```bash
.venv/bin/mas chat --dm coder                                 # private 1-on-1 chat in the terminal
.venv/bin/mas --human auto_approve run "goal text"            # run one goal, no questions asked
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --limit 3   # evaluation: completion rate + time
.venv/bin/mas trace last                                      # timeline of the last run
```

## Running a test case (mid / final test set)
Each test gives a role file (e.g. `01_role_initialization.md`) and tasks to post one after another.
```bash
cd multi-agent-platform
.venv/bin/mas import-team "path/to/scenario_folder" --name lab   # 1. create the team (or: UI sidebar > Import a team)
.venv/bin/mas --team lab reset                                   # 2. clean start (only if the team was used before)
./start.sh ui lab                                                # 3. post Task 1, answer the agents, then Task 2
.venv/bin/mas --team lab export                                  # 4. transcript + outputs + memory + metrics (.zip)
```
`metrics.md` in the export has the task completion rate (goals and sub-tasks) and the execution time
(wall clock, and the agents' own time without waiting for the human), plus how each agent's memory grew.
`mas --team lab metrics` prints the same at any time; in the UI it's the **Results and memory** tab.

## Using the web UI
- **Group chat:** type a goal for the team, `@coder ...` / `@writer ...` for one agent, or just say hi.
  Follow-ups ("make it shorter") remember the conversation.
- **DM:** pick an agent on the left for a private 1-on-1 chat. History is kept across restarts.
- **Human-in-the-loop:** when an agent asks a question or wants permission (team plan, delete, push),
  a panel appears with an answer box or ✅ Approve / ❌ Deny buttons.

## Troubleshooting
| Problem | Fix |
|---|---|
| `permission denied: ./start.sh` | run `chmod +x multi-agent-platform/start.sh` once |
| "No API key" | put `LLM_API_KEY=...` in `.env` at the repo root (or in `multi-agent-platform/.env`) |
| Want the extra-isolated Docker sandbox (optional) | install Docker Desktop and set `backend: docker` under `sandbox:` in `multi-agent-platform/configs/system.yaml`; `./start.sh` then builds the image for you |

Runtime data (per-agent workspaces, memory, chat logs, checkpoints) goes to `multi-agent-platform/runtime/` (gitignored).
Docker sandbox details: [execution setup and experiments](multi-agent-platform/docs/second_batch_execution.md).

## Overview
The Evolutionary Multi-Agent Collaboration System is a multi-agent platform designed to bridge human instructions and autonomous AI execution. It brings together heterogeneous agents that communicate, collaboratively decompose complex tasks, interact with humans, execute code, and improve their capabilities through experience.

The project focuses on backend AI engineering, including agent orchestration, tool integration, memory management, isolated execution, and human oversight. Development follows a collaborative workflow with a preferred team size of two to four members.
 
## Communication and Collaboration

### Direct and Group Communication
The platform supports private, one-to-one communication between humans and agents, as well as group conversations involving multiple agents and human participants. These communication channels enable task assignment, coordination, clarification, and progress reporting.

### Autonomous Task Delegation
When a human assigns a high-level task, the agent collective autonomously decomposes it into manageable subtasks, negotiates responsibilities, and delegates work according to agent specializations. Individual agents can also assign subtasks to other specialized agents.

### Human-in-the-Loop Interaction
Human oversight is integrated into the execution workflow. Agents pause and proactively request clarification when instructions are ambiguous or seek permission before performing critical actions.

## Agent Memory and Evolution
Each agent maintains an independent memory mechanism, such as a vector database or local JSON logs, to retain information from previous task executions.

The system uses these records to support experience-based improvement. Agents draw on prior successes and failures to refine their approach to future tasks.

## Workspace Isolation
Each agent operates within a private execution sandbox and maintains a dedicated file system. This separation is designed to prevent unintended data leakage between agents and support independent task execution.

## Tool Integration
Agents interact with external resources through tools that support:
- Internet search and data retrieval.
- File operations, including reading, generating, updating, and deleting files.
- Code writing, testing, and execution, including Python scripts.
- Version control operations, including committing and pushing code to GitHub.

## Document Formats
All document-related tasks and outputs use plain-text formats:
- Markdown (.md)
- Plain text (.txt)

Parsing and generation of complex document formats, including PDF, Word/DOCX, and PowerPoint/PPT, are outside the project scope.

## User Interface
The interface remains minimal and functional, with implementation options including:
- A command-line interface.
- Telegram or Slack bot integrations.
- A basic Gradio or Streamlit text interface.

The primary engineering focus is the AI orchestration backend rather than elaborate frontend design.

## Language Model Backend
The system uses the DeepSeek or HKGAI API as its language model backend to support standardized performance benchmarking across teams. OpenAI and Anthropic APIs are excluded from the project configuration.

Dedicated API keys are provided to each team later in the semester.

## Evaluation

An automated evaluation harness tracks and reports the following metrics:

| Metric | Description |
| --- | --- |
| Task Completion Rate | The percentage of subtasks and overall goals successfully completed without fatal crashes. |
| Execution Time | The total elapsed time from task assignment to final output generation. |

The final evaluation uses a standardized, previously undisclosed test set released to all teams three weeks before the final submission deadline. The system is evaluated against this dataset to produce its final performance metrics.

Performance analysis also examines failure modes and how agent memory evolves during testing.