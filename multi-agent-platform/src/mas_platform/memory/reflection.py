"""Post-task reflection: turn a finished task (success or failure) into a reusable lesson.

Baseline: one LLM call that returns {"summary", "lesson", "tags"}; falls back to a plain
record if the LLM call fails.
TODO(Member 4 - GU Tianyang): better reflection prompt (root-cause failures, tool misuse patterns),
periodic "consolidation" that merges many lessons into a short playbook per agent, and
logging of memory growth over time for the final report.
"""
from __future__ import annotations

import json
from typing import Any

from ..core.schemas import AgentOutcome
from .store import MemoryRecord

REFLECT_PROMPT = """You are reviewing your own just-finished task to learn from it.
Task goal: {goal}
Outcome: {status}
Final answer / error: {answer}
Tool calls made (name, ok): {tools}

Return a json object with keys:
  "summary": one sentence of what happened,
  "lesson": one or two sentences of concrete, reusable advice for similar future tasks,
  "tags": 2-5 short keywords.
"""


def reflect(llm: Any, agent_id: str, goal: str, outcome: AgentOutcome) -> MemoryRecord:
    tools = [(c.get("tool"), c.get("ok")) for c in outcome.tool_calls]
    try:
        data = llm.chat_json([{
            "role": "user",
            "content": REFLECT_PROMPT.format(
                goal=goal, status="SUCCESS" if outcome.success else "FAILURE",
                answer=(outcome.answer or outcome.error or "")[:1500], tools=json.dumps(tools)[:1500],
            ),
        }], temperature=0.0, max_tokens=400)
        return MemoryRecord(
            agent_id=agent_id, task_goal=goal, success=outcome.success,
            summary=str(data.get("summary", ""))[:500], lesson=str(data.get("lesson", ""))[:800],
            tags=[str(t) for t in data.get("tags", [])][:5],
            metadata={"steps": outcome.steps, "task_id": outcome.task_id},
        )
    except Exception as e:
        return MemoryRecord(
            agent_id=agent_id, task_goal=goal, success=outcome.success,
            summary=(outcome.answer or outcome.error or "")[:300],
            lesson="(reflection failed)", metadata={"reflection_error": str(e), "task_id": outcome.task_id},
        )
