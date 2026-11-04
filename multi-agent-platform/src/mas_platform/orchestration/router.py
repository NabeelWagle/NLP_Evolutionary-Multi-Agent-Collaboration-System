"""Maps an assignee id or role onto one agent in the roster."""

from __future__ import annotations

from mas_platform.core.schemas import AgentSpec


def resolve_agent(assignee: str, roster: list[AgentSpec]) -> AgentSpec:
    needle = assignee.strip().lower()
    by_id = {agent.id.lower(): agent for agent in roster}
    if needle in by_id:
        return by_id[needle]
    matches = [agent for agent in roster if agent.role.lower() == needle]
    if len(matches) == 1:
        return matches[0]
    known = ", ".join(agent.id for agent in roster)
    raise KeyError(f"no agent for {assignee}. known agents: {known}")


def default_assignee(roster: list[AgentSpec]) -> str:
    for agent in roster:
        if "run_python" in agent.tools:
            return agent.id
    return roster[0].id
