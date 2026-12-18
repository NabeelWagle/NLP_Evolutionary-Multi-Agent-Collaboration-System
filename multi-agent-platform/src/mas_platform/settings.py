"""Typed settings loader for env vars and YAML configs (LLM keys, paths, runtime limits)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, model_validator

# multi-agent-platform/ (the folder that holds configs/, src/, runtime/)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEAM = "general"   # configs/agents.yaml; other teams live in configs/teams/<name>.yaml


class LLMSettings(BaseModel):
    provider: Literal["hkgai", "deepseek", "mock"] = "deepseek"
    base_url: str = "https://api.deepseek.com"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.2
    max_tokens: int = 4096
    timeout_s: float = 120
    max_retries: int = 3

    @model_validator(mode="after")
    def validate_backbone(self) -> LLMSettings:
        if self.provider == "mock":
            return self
        url = urlsplit(self.base_url)
        hostname = (url.hostname or "").lower()
        if url.scheme != "https" or url.username or url.password:
            raise ValueError("The LLM API must use HTTPS and must not include URL credentials.")
        if self.provider == "hkgai":
            allowed = hostname.endswith((".hkgai.net", ".hkchat.app")) or hostname in ("hkgai.net", "hkchat.app")
        else:
            allowed = hostname == "api.deepseek.com"
        if not allowed:
            raise ValueError(f"LLM provider '{self.provider}' must use its official API host.")
        return self


class RuntimeSettings(BaseModel):
    root_dir: str = "runtime"
    max_agent_steps: int = 15
    max_delegation_depth: int = 2


class HumanSettings(BaseModel):
    mode: str = "cli"                      # cli | auto_approve
    critical_tools: list[str] = Field(default_factory=lambda: ["delete_file", "git_push"])
    approval_timeout_s: int = 0            # 0 = wait forever (CLI); >0 = deny after timeout
    approve_plans: bool = True             # human approves the team plan before agents start
    clarify_direct: bool = True            # ambiguity check for direct (@agent) and DM requests


class SandboxSettings(BaseModel):
    backend: Literal["local", "docker"] = "local"                 # local | docker
    docker_image: str = "mas-agent:latest"
    python_timeout_s: int = Field(default=60, gt=0)
    pytest_timeout_s: int = Field(default=120, gt=0)
    output_limit_bytes: int = Field(default=65536, gt=0, le=1048576)
    docker_cpus: float = Field(default=1, gt=0)
    docker_memory_mb: int = Field(default=512, ge=64)
    docker_pids_limit: int = Field(default=128, gt=0)
    max_file_kb: int = 512
    network: bool = False                  # docker only


class OrchestrationSettings(BaseModel):
    negotiate: bool = True                 # agents accept/decline assignments
    parallel: bool = True                  # run independent sub-tasks concurrently
    max_workers: int = 3
    max_retries: int = 1                   # retries per failed sub-task
    replan_on_failure: bool = True
    llm_routing: bool = True               # router decides single-agent vs team plan


class MemorySettings(BaseModel):
    enabled: bool = True
    # chat: per conversation; team: shared by a team's conversations; role: shared by every team that has a
    # role with the same agent id (e.g. all newsroom fact-checkers), across teams and conversations
    scope: Literal["chat", "team", "role"] = "role"
    top_k: int = 5
    consolidate_every: int = 10            # write playbook.md every N new lessons


class AgentSpec(BaseModel):
    id: str
    role: str
    description: str = ""
    tools: list[str] = Field(default_factory=list)
    system_prompt: str | None = None


class Settings(BaseModel):
    llm: LLMSettings = Field(default_factory=LLMSettings)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    human: HumanSettings = Field(default_factory=HumanSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    orchestration: OrchestrationSettings = Field(default_factory=OrchestrationSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    agents: list[AgentSpec] = Field(default_factory=list)
    team: str = DEFAULT_TEAM               # which team (group of agents) this platform runs
    team_title: str = "General team"
    coordinator: str | None = None         # agent that plans, talks to the human and sums up

    @property
    def runtime_path(self) -> Path:
        p = Path(self.runtime.root_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p


def _load_dotenv() -> None:
    """Minimal .env loader (no extra dependency). Looks in project folder, then repo root.
    Existing environment variables win."""
    for candidate in (PROJECT_ROOT / ".env", PROJECT_ROOT.parent / ".env"):
        if not candidate.exists():
            continue
        for line in candidate.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text()) or {}


def list_teams(config_dir: str | Path | None = None) -> list[tuple[str, str]]:
    """[(name, title)] for the default team plus every configs/teams/*.yaml."""
    cfg_dir = Path(config_dir) if config_dir else PROJECT_ROOT / "configs"
    teams = [(DEFAULT_TEAM, "General team")]
    for f in sorted((cfg_dir / "teams").glob("*.yaml")):
        data = _read_yaml(f)
        teams.append((data.get("name", f.stem), data.get("title", f.stem)))
    return teams


def load_settings(config_dir: str | Path | None = None, team: str | None = None) -> Settings:
    """Load settings. `team` picks configs/teams/<team>.yaml; each such team gets its own runtime folder
    (runtime/teams/<team>/) so chat history, workspaces and memory never mix between teams."""
    _load_dotenv()
    cfg_dir = Path(config_dir) if config_dir else PROJECT_ROOT / "configs"
    data = _read_yaml(cfg_dir / "system.yaml")
    team = team or os.environ.get("MAS_TEAM") or DEFAULT_TEAM
    if team == DEFAULT_TEAM:
        data["agents"] = _read_yaml(cfg_dir / "agents.yaml").get("agents", [])
    else:
        team_file = cfg_dir / "teams" / f"{team}.yaml"
        if not team_file.exists():
            known = ", ".join(name for name, _ in list_teams(cfg_dir))
            raise ValueError(f"Unknown team '{team}'. Known teams: {known}")
        tdata = _read_yaml(team_file)
        data["agents"] = tdata.get("agents", [])
        data["team_title"] = tdata.get("title", team)
        data["coordinator"] = tdata.get("coordinator")
        runtime = data.setdefault("runtime", {})
        runtime["root_dir"] = str(Path(runtime.get("root_dir", "runtime")) / "teams" / team)
        for key in ("llm", "runtime", "sandbox", "orchestration"):   # per-team overrides (e.g. more steps)
            data.setdefault(key, {}).update(tdata.get(key, {}) or {})
    data["team"] = team

    llm = data.setdefault("llm", {})
    env_map = {
        "LLM_PROVIDER": "provider",
        "LLM_BASE_URL": "base_url",
        "LLM_API_KEY": "api_key",
        "LLM_MODEL": "model",
    }
    for env_key, field in env_map.items():
        if os.environ.get(env_key):
            llm[field] = os.environ[env_key]
    return Settings.model_validate(data)
