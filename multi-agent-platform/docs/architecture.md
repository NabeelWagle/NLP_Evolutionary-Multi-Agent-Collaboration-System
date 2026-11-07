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
                     ├─ gateway tools (files, python, search, git) → inside own sandbox
                     │     └─ critical tool → HumanInterface.approve
                     ├─ ask_human → HITL
                     ├─ delegate → Controller.delegate → another Agent
                     └─ finish → AgentOutcome
                   after: reflect → MemoryRecord appended to the agent's memory.jsonl
                      ▼
               Synthesizer (LLM) → final answer + RunReport (metrics)
```

## 1. Multi-agent routing and delegation — Member 2: LIU Jiayu
- Group chat messages go to the controller as a team goal; `@agent ...` goes straight to one agent; `/dm agent` opens a private 1-on-1 chat.
- The planner breaks the goal into 1–6 sub-tasks with assignees and dependencies.
- Agents can delegate further with the `delegate` tool, up to `max_delegation_depth`.

## 2. Memory and evolution — Member 4: GU Tianyang
- Each agent has its own `runtime/agents/<id>/memory.jsonl`.
- After every task, a reflection writes `{summary, lesson, success, tags}`.
- Before every task, the top-k relevant lessons go into the system prompt, so agents learn from both successes and failures.

## 3. Sandbox and isolation — Member 3: JI Guangning
- Each agent has a private workspace, `runtime/agents/<id>/workspace`, and every path is resolved inside it.
- The only cross-agent data flow is the explicit `sandbox.share` into `inbox/`.
- Python runs as a subprocess with cwd set to the workspace and a timeout. Planned: a Docker container per agent.

## 4. Human-in-the-loop — Member 2: LIU Jiayu
- `ask_human` handles clarification.
- Planner `needs_clarification` asks before planning.
- `critical=True` tools (delete, push) need approval.

## 5. Evaluation — Member 4: GU Tianyang
- `RunReport` gives success, sub-task counts, and `duration_s`.
- `llm.usage` gives token counts.
