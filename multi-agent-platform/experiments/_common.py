"""Shared helpers for the report experiments (no LLM calls here)."""
from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
PLATFORM_ROOT = HERE.parent                      # multi-agent-platform/
RESULTS_ROOT = HERE / "results"

SKIP_PARTS = {"inbox", "_scratch", "__pycache__"}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def write_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def memory_snapshot(runtime_root: Path) -> dict[str, dict[str, Any]]:
    """Per-agent memory statistics read straight from runtime/agents/<id>/memory.jsonl."""
    out: dict[str, dict[str, Any]] = {}
    agents = Path(runtime_root) / "agents"
    if not agents.is_dir():
        return out
    for mem in sorted(agents.glob("*/memory.jsonl")):
        recs = read_jsonl(mem)
        uses = sum(int(r.get("uses", 0)) for r in recs)
        helped = sum(int(r.get("helped", 0)) for r in recs)
        us = [(int(r.get("helped", 0)) + 1) / (int(r.get("uses", 0)) + 2) for r in recs]
        out[mem.parent.name] = {
            "lessons": len(recs),
            "from_success": sum(bool(r.get("success")) for r in recs),
            "from_failure": sum(not bool(r.get("success")) for r in recs),
            "uses": uses, "helped": helped,
            "avg_u": round(sum(us) / len(us), 3) if us else None,
        }
    return out


def files_touched_since(runtime_root: Path, since: float) -> list[str]:
    """'agent/rel/path' of every agent-owned file created or modified after `since`."""
    out = []
    agents = Path(runtime_root) / "agents"
    if not agents.is_dir():
        return out
    for ws in sorted(agents.glob("*/workspace")):
        for p in ws.rglob("*"):
            try:
                rel = p.relative_to(ws)
            except ValueError:
                continue
            if (not p.is_file() or p.is_symlink() or any(x in SKIP_PARTS or x.startswith(".") for x in rel.parts)):
                continue
            if p.stat().st_mtime >= since - 1:
                out.append(f"{ws.parent.name}/{rel.as_posix()}")
    return out


def mean(xs: Iterable[float]) -> float | None:
    xs = [float(x) for x in xs if x is not None]
    return round(statistics.fmean(xs), 2) if xs else None


def sd(xs: Iterable[float]) -> float | None:
    xs = [float(x) for x in xs if x is not None]
    return round(statistics.stdev(xs), 2) if len(xs) > 1 else None


def median(xs: Iterable[float]) -> float | None:
    xs = [float(x) for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def pctl(xs: Iterable[float], q: float) -> float | None:
    xs = sorted(float(x) for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 2)


def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def require_api_key() -> None:
    """Fail early (before hours of runs) if no LLM key is configured, unless the mock provider is used."""
    from mas_platform.settings import load_settings
    llm = load_settings().llm
    if llm.provider == "mock":
        return
    if not getattr(llm, "api_key", None):
        raise SystemExit("No API key found: put LLM_API_KEY in multi-agent-platform/.env (as for ./start.sh).")
    # One tiny call before hours of runs: a bad key or an outage should stop here, not fail every task.
    from mas_platform.llm import make_llm_client
    try:
        make_llm_client(llm).chat([{"role": "user", "content": "Reply with the word ok."}], max_tokens=20)
    except Exception as exc:
        msg = str(exc)
        hint = ("The API key was rejected (401/403): ask for the current key and update LLM_API_KEY in .env."
                if any(c in msg for c in ("401", "403", "Invalid token")) else
                "The API did not answer; check the network or try again in a few minutes.")
        raise SystemExit(f"LLM check failed ({llm.provider}, {llm.model}): {msg[:300]}\n{hint}")


API_DOWN = ("not responding", "HTTP 401", "HTTP 403", "Invalid token", "LLM call failed")


def api_failure(task_record: dict) -> bool:
    """A task that failed because the API was unreachable says nothing about the system: rerun it later."""
    err = str(task_record.get("error") or "") + str(task_record.get("answer") or "")[:500]
    return not task_record.get("passed") and any(s in err for s in API_DOWN)
