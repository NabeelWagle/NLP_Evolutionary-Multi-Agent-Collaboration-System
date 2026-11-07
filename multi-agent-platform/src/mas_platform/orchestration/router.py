"""Routes human messages and sub-tasks to the right agent.

Baseline rules:
  - "@coder do X" in a group chat -> direct to that agent
  - otherwise a group message is a goal for the whole team (controller plans it)
TODO(Member 2 - LIU Jiayu): LLM-based routing when no @mention (e.g. pick the most suitable agent for
small requests instead of planning), load balancing, routing by past success rate from memory.
"""
from __future__ import annotations

import re

from ..agents.registry import AgentRegistry

_MENTION = re.compile(r"^@([\w-]+)[\s,:]+(.*)$", re.S)


class Router:
    def __init__(self, registry: AgentRegistry, llm=None):
        self.registry = registry
        self.llm = llm  # TODO(Member 2 - LIU Jiayu): LLM routing

    def parse_mention(self, text: str) -> tuple[str | None, str]:
        """Return (agent_id, message) if the text starts with @agent, else (None, text)."""
        m = _MENTION.match(text.strip())
        if m and self.registry.has(m.group(1)):
            return m.group(1), m.group(2).strip()
        return None, text

    def route(self, text: str) -> tuple[str | None, str]:
        """(agent_id, message) for a single agent, or (None, text) for a team plan.
        Baseline: only @mentions go to a single agent."""
        return self.parse_mention(text)

    def resolve(self, preferred: str | None, fallback: str) -> str:
        return preferred if preferred and self.registry.has(preferred) else fallback
