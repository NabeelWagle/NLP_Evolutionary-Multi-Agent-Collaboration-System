"""Single-agent loop: reason, call tools, ask the human, and update memory."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from mas_platform.core.events import EventLog
from mas_platform.core.schemas import clip
from mas_platform.human.approvals import HumanGate
from mas_platform.llm.client import ChatClient, LLMError, extract_json_object
from mas_platform.memory.reflection import build_episode, format_episodes
from mas_platform.memory.retrieval import select_episodes
from mas_platform.memory.store import JsonMemory
from mas_platform.sandbox.artifacts import changed_files
from mas_platform.sandbox.manager import Sandbox
from mas_platform.tools.gateway import Tool, dispatch


@dataclass
class AgentAction:
    kind: str
    name: str | None = None
    arguments: dict = field(default_factory=dict)
    content: str = ""
    question: str = ""


@dataclass
class AgentRun:
    success: bool
    output: str
    tools_used: list[str]
    created_files: list[str]
    questions: list[str]
    error: str | None = None


class AgentRunner:
    def __init__(
        self,
        *,
        agent_id: str,
        role: str,
        description: str,
        sandbox: Sandbox,
        memory: JsonMemory,
        tools: dict[str, Tool],
        llm: ChatClient,
        gate: HumanGate,
        events: EventLog,
        max_steps: int,
        verbose: bool = False,
    ) -> None:
        self.agent_id = agent_id
        self.role = role
        self.description = description
        self.sandbox = sandbox
        self.memory = memory
        self.tools = tools
        self.llm = llm
        self.gate = gate
        self.events = events
        self.max_steps = max_steps
        self.verbose = verbose

    def run(
        self,
        *,
        task_id: str,
        instruction: str,
        group_task: str,
        prior_notes: list[str],
        channel: str,
    ) -> AgentRun:
        before = self.sandbox.fingerprint()
        tools_used: list[str] = []
        questions: list[str] = []
        asks = 0
        memories = format_episodes(select_episodes(self.memory.all(), instruction))
        messages: list[dict] = [
            {"role": "system", "content": self._system_prompt(memories)},
            {
                "role": "user",
                "content": self._user_prompt(group_task, instruction, prior_notes),
            },
        ]
        output = ""
        error: str | None = None
        success = False

        for _ in range(self.max_steps):
            try:
                raw = self.llm.chat(messages)
            except LLMError as exc:
                error = str(exc)
                output = error
                break
            messages.append({"role": "assistant", "content": raw})
            try:
                action = parse_action(raw)
            except ValueError:
                messages.append(
                    {
                        "role": "user",
                        "content": "Reply with one JSON object only, using type tool, final, or ask_human.",
                    }
                )
                continue
            if self.verbose:
                label = action.name or action.kind
                print(f"[{self.agent_id}] {action.kind} {label}".rstrip())

            if action.kind == "final":
                output = action.content or "Finished."
                success = True
                self.events.write(
                    channel=channel,
                    sender=self.agent_id,
                    kind="result",
                    content=output,
                    task_id=task_id,
                )
                break

            if action.kind == "ask_human":
                asks += 1
                question = action.question or action.content or "Need a decision."
                questions.append(question)
                if asks > 2:
                    messages.append(
                        {
                            "role": "user",
                            "content": "Do not ask again. Finish with a final JSON object.",
                        }
                    )
                    continue
                self.events.write(
                    channel=channel,
                    sender=self.agent_id,
                    kind="ask_human",
                    content=question,
                    task_id=task_id,
                )
                answer = self.gate.ask(question)
                self.events.write(
                    channel=channel,
                    sender="human",
                    kind="answer",
                    content=answer,
                    task_id=task_id,
                )
                messages.append({"role": "user", "content": f"Human answer:\n{answer}"})
                continue

            tool_name = action.name or ""
            tool = self.tools.get(tool_name)
            if tool is None:
                available = ", ".join(sorted(self.tools)) or "none"
                messages.append(
                    {
                        "role": "user",
                        "content": f"Unknown tool {tool_name}. Available tools: {available}.",
                    }
                )
                continue
            if tool.requires_approval:
                allowed = self.gate.approve(tool.name, action.arguments)
                self.events.write(
                    channel=channel,
                    sender="human",
                    kind="approval",
                    content=f"{tool.name} approved={allowed}",
                    task_id=task_id,
                )
                if not allowed:
                    messages.append(
                        {
                            "role": "user",
                            "content": f"Human denied {tool.name}. Choose a different action or finish.",
                        }
                    )
                    continue
            result = dispatch(tool, self.sandbox, action.arguments)
            tools_used.append(tool.name)
            messages.append(
                {
                    "role": "user",
                    "content": f"Tool result for {tool.name}:\n{clip(result, 4000)}\nReply with JSON only.",
                }
            )
        else:
            output = f"Stopped after {self.max_steps} steps without a final answer."
            error = output
            success = False

        created = changed_files(before, self.sandbox.fingerprint())
        summary = output or error or "no output"
        self.memory.add(
            build_episode(
                task_id=task_id,
                agent_id=self.agent_id,
                instruction=instruction,
                success=success,
                summary=summary,
                tools_used=tools_used,
                created_files=created,
            )
        )
        return AgentRun(
            success=success,
            output=output,
            tools_used=tools_used,
            created_files=created,
            questions=questions,
            error=error,
        )

    def _system_prompt(self, memories: str) -> str:
        catalog = _catalog(self.tools)
        return f"""You are {self.agent_id}, a {self.role} in a multi-agent team.
{self.description}

You work only inside your private sandbox. Paths are relative. You cannot read other agents' files.
Allowed outputs are .md, .txt, and .py. Never create PDF, DOCX, or PPTX files.

Tools:
{catalog}

Past experience:
{memories}

Reply with one JSON object and no other text.
Tool call: {{"type":"tool","name":"<tool>","arguments":{{}}}}
Finish: {{"type":"final","content":"<what you did and which files you wrote>"}}
Ask the human: {{"type":"ask_human","question":"<one concrete question>"}}

Ask the human only when a missing fact would change the result.
delete_file and run_python wait for human approval after you call them.
When the assignment is done, finish. Do not keep calling tools after the files are correct.
Use past failures as warnings. Do not repeat a tool sequence that already failed.
"""

    def _user_prompt(self, group_task: str, instruction: str, prior_notes: list[str]) -> str:
        parts = [
            f"Group task:\n{group_task}",
            f"Your assignment:\n{instruction}",
        ]
        if prior_notes:
            clipped = [clip(note, 1500) for note in prior_notes]
            parts.append("Results other agents already posted:\n" + "\n\n".join(clipped))
        return "\n\n".join(parts)


def parse_action(text: str) -> AgentAction:
    data = extract_json_object(text)
    kind = str(data.get("type") or data.get("kind") or "").strip().lower()
    if kind in {"finish", "done"}:
        kind = "final"
    if kind in {"ask", "human"}:
        kind = "ask_human"
    if kind not in {"tool", "final", "ask_human"}:
        raise ValueError(f"unsupported action type: {kind}")
    arguments = data.get("arguments") or data.get("args") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    name = data.get("name") or data.get("tool")
    content = str(data.get("content") or "")
    question = str(data.get("question") or "")
    return AgentAction(
        kind=kind,
        name=str(name) if name else None,
        arguments=arguments,
        content=content,
        question=question,
    )


def _catalog(tools: dict[str, Tool]) -> str:
    if not tools:
        return "No tools."
    lines = []
    for tool in tools.values():
        approval = " requires human approval" if tool.requires_approval else ""
        lines.append(
            f"- {tool.name}: {tool.description} arguments={json.dumps(tool.parameters)}{approval}"
        )
    return "\n".join(lines)
