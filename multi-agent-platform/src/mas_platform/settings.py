"""Typed settings loader for env vars and YAML configs (LLM keys, paths, runtime limits)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv


@dataclass
class Settings:
    project_root: Path
    llm_provider: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_timeout_s: float
    llm_temperature: float
    llm_max_tokens: int
    runtime_dir: Path
    max_agent_steps: int
    max_subtasks: int
    python_timeout_s: float
    decompose: bool
    human_mode: str
    agents_config: Path


def find_project_root() -> Path:
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "configs" / "system.yaml").exists():
        return candidate
    cwd = Path.cwd()
    for item in [cwd, *cwd.parents]:
        if (item / "configs" / "system.yaml").exists() and (item / "src" / "mas_platform").exists():
            return item
    return candidate


def load_settings(root: Path | None = None) -> Settings:
    root = root or find_project_root()
    load_dotenv(root / ".env")
    system = _load_yaml(root / "configs" / "system.yaml")
    llm = system.get("llm") or {}
    runtime = system.get("runtime") or {}
    if not isinstance(llm, dict) or not isinstance(runtime, dict):
        raise ValueError("configs/system.yaml must contain llm and runtime mappings")

    provider = _env("LLM_PROVIDER", str(llm.get("provider") or "deepseek")).lower()
    default_url, default_model = _provider_defaults(provider)
    base_url = _env("LLM_BASE_URL", str(llm.get("base_url") or default_url))
    model = _env("LLM_MODEL", str(llm.get("model") or default_model))
    key = (
        os.getenv("LLM_API_KEY")
        or os.getenv("DEEPSEEK_API_KEY")
        or os.getenv("HKGAI_API_KEY")
        or ""
    )
    runtime_dir = Path(_env("RUNTIME_DIR", str(runtime.get("dir") or "runtime")))
    if not runtime_dir.is_absolute():
        runtime_dir = root / runtime_dir

    return Settings(
        project_root=root,
        llm_provider=provider,
        llm_api_key=key.strip(),
        llm_base_url=base_url.strip(),
        llm_model=model.strip(),
        llm_timeout_s=float(llm.get("timeout_s") or 90),
        llm_temperature=float(llm.get("temperature") or 0.2),
        llm_max_tokens=int(llm.get("max_tokens") or 2048),
        runtime_dir=runtime_dir,
        max_agent_steps=int(runtime.get("max_agent_steps") or 8),
        max_subtasks=int(runtime.get("max_subtasks") or 4),
        python_timeout_s=float(runtime.get("python_timeout_s") or 20),
        decompose=_env_bool("DECOMPOSE", bool(runtime.get("decompose", True))),
        human_mode=_env("HUMAN_MODE", str(runtime.get("human_mode") or "interactive")),
        agents_config=root / "configs" / "agents.yaml",
    )


def _provider_defaults(provider: str) -> tuple[str, str]:
    if provider == "deepseek":
        return "https://api.deepseek.com", "deepseek-chat"
    return "", ""


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must be a mapping")
    return loaded


def _env(name: str, fallback: str) -> str:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return fallback
    return value


def _env_bool(name: str, fallback: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return fallback
    return value.strip().lower() in {"1", "true", "yes", "on"}
