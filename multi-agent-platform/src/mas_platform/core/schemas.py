"""Pydantic models for tasks, messages, agent state, and tool I/O."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    sender: str
    role: str
    content: str
    channel: str = "group"
    task_id: str | None = None


class SubTask(BaseModel):
    id: str
    assignee: str
    instruction: str


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    instruction: str
    expect_files: list[str] = Field(default_factory=list)
    expect_substrings: dict[str, str] = Field(default_factory=dict)


class AgentSpec(BaseModel):
    id: str
    role: str
    description: str
    tools: list[str] = Field(default_factory=list)


class Episode(BaseModel):
    task_id: str
    agent_id: str
    instruction: str
    success: bool
    summary: str
    tools_used: list[str] = Field(default_factory=list)
    created_files: list[str] = Field(default_factory=list)


class SubTaskResult(BaseModel):
    subtask_id: str
    assignee: str
    success: bool
    output: str
    created_files: list[str] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    error: str | None = None


class RunRecord(BaseModel):
    task_id: str
    instruction: str
    started_at: str
    finished_at: str
    elapsed_s: float
    goal_succeeded: bool
    fatal_error: str | None = None
    subtasks: list[SubTaskResult] = Field(default_factory=list)
    final_output: str = ""
    check_notes: str = ""


def clip(text: str, limit: int = 8000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated]"


def json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    return {}
