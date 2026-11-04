"""Decomposes a high-level goal into subtasks and assigns each one to an agent."""

from __future__ import annotations

import re

from mas_platform.core.schemas import AgentSpec, SubTask
from mas_platform.llm.client import ChatClient, LLMError, extract_json_object
from mas_platform.orchestration.router import default_assignee, resolve_agent

_PLAN_PROMPT = """Split the user task into ordered subtasks for this team.
{roster}

Return only JSON with this shape:
{{"subtasks":[{{"id":"s1","assignee":"coder","instruction":"..."}}]}}

Rules:
- Use the fewest subtasks that still cover the task. One is enough for most tasks.
- assignee must be one of: {ids}
- Prefer the coder when the task needs code, file edits, or a simple markdown or text file.
- Use the analyst only for a written report that does not need code.
- Each instruction must be self-contained.
- You are only the planner. Do not solve the task yourself.
"""


class Planner:
    def __init__(self, llm: ChatClient, max_subtasks: int) -> None:
        self.llm = llm
        self.max_subtasks = max_subtasks

    def plan(self, instruction: str, roster: list[AgentSpec]) -> list[SubTask]:
        fallback = [
            SubTask(id="s1", assignee=default_assignee(roster), instruction=instruction)
        ]
        roster_text = "\n".join(
            f"- {agent.id} ({agent.role}): {agent.description} tools={', '.join(agent.tools) or 'none'}"
            for agent in roster
        )
        ids = ", ".join(agent.id for agent in roster)
        try:
            raw = self.llm.chat(
                [
                    {
                        "role": "system",
                        "content": _PLAN_PROMPT.format(roster=roster_text, ids=ids),
                    },
                    {"role": "user", "content": instruction},
                ]
            )
            data = extract_json_object(raw)
        except (LLMError, ValueError, KeyError):
            return fallback

        items = data.get("subtasks")
        if not isinstance(items, list):
            return fallback
        subtasks: list[SubTask] = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            assignee = str(item.get("assignee", "")).strip()
            text = str(item.get("instruction", "")).strip()
            if not assignee or not text:
                continue
            try:
                resolved = resolve_agent(assignee, roster).id
            except KeyError:
                continue
            raw_id = str(item.get("id") or f"s{index}")
            subtasks.append(
                SubTask(
                    id=_safe_id(raw_id, fallback=f"s{index}"),
                    assignee=resolved,
                    instruction=text,
                )
            )
            if len(subtasks) >= self.max_subtasks:
                break
        return subtasks or fallback


def _safe_id(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "-", raw).strip("-")
    return cleaned[:40] or fallback
