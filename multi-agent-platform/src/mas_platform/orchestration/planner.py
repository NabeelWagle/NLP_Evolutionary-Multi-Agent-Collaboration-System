"""Decomposes a high-level goal into sub-tasks with agent assignments and dependencies.

Baseline: one JSON-mode LLM call; falls back to a single sub-task for the manager.
TODO(Member 2 - LIU Jiayu): role negotiation (agents bid/accept/decline sub-tasks), use memory of past
plans, re-planning when a sub-task fails, validation of dependency cycles.
"""
from __future__ import annotations

from typing import Any

from ..core.schemas import Plan, SubtaskPlan

PLAN_PROMPT = """You are the planner of a multi-agent team. Break the user's goal into a SMALL number
(1-6) of concrete sub-tasks and assign each to the best agent.

## Agents
{roster}

## Rules
- Each sub-task must be self-contained and verifiable; say which file(s) to produce if relevant.
- Use `depends_on` to list ids of sub-tasks whose results are needed first.
- Simple goals should have just 1 sub-task. Don't invent work.
- Output documents only as .md or .txt.
- If the goal is too ambiguous to start at all, set "needs_clarification" to ONE question for the human
  (otherwise null).

Return a json object:
{{"subtasks": [{{"id": "s1", "goal": "...", "assignee": "<agent id>", "depends_on": []}}],
  "needs_clarification": null}}

## Goal
{goal}
{extra}"""


class Planner:
    def __init__(self, llm: Any, roster_text: str, agent_ids: list[str], fallback_agent: str):
        self.llm = llm
        self.roster_text = roster_text
        self.agent_ids = agent_ids
        self.fallback_agent = fallback_agent

    def plan(self, goal: str, extra_context: str = "") -> Plan:
        extra = f"\n## Extra context\n{extra_context}" if extra_context else ""
        try:
            data = self.llm.chat_json([{"role": "user", "content": PLAN_PROMPT.format(
                roster=self.roster_text, goal=goal, extra=extra)}], temperature=0.0)
            subtasks = []
            for i, s in enumerate(data.get("subtasks") or []):
                assignee = s.get("assignee") if s.get("assignee") in self.agent_ids else self.fallback_agent
                subtasks.append(SubtaskPlan(
                    id=str(s.get("id") or f"s{i + 1}"), goal=str(s.get("goal", goal)),
                    assignee=assignee, depends_on=[str(d) for d in s.get("depends_on") or []],
                ))
            if not subtasks:
                raise ValueError("empty plan")
            return Plan(goal=goal, subtasks=subtasks, needs_clarification=data.get("needs_clarification") or None)
        except Exception:
            return Plan(goal=goal, subtasks=[SubtaskPlan(id="s1", goal=goal, assignee=self.fallback_agent)])
