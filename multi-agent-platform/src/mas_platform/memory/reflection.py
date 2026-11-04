"""Turns a finished subtask into the episode the agent will see next time."""

from __future__ import annotations

from mas_platform.core.schemas import Episode, clip


def build_episode(
    *,
    task_id: str,
    agent_id: str,
    instruction: str,
    success: bool,
    summary: str,
    tools_used: list[str],
    created_files: list[str],
) -> Episode:
    return Episode(
        task_id=task_id,
        agent_id=agent_id,
        instruction=instruction,
        success=success,
        summary=clip(summary, 500),
        tools_used=list(tools_used),
        created_files=list(created_files),
    )


def format_episodes(episodes: list[Episode]) -> str:
    if not episodes:
        return "No past tasks."
    lines: list[str] = []
    for episode in episodes:
        state = "success" if episode.success else "failure"
        tools = ", ".join(episode.tools_used) or "no tools"
        lines.append(
            f"- [{state}] task={episode.instruction[:180]} "
            f"result={episode.summary[:240]} tools={tools}"
        )
    return "\n".join(lines)
