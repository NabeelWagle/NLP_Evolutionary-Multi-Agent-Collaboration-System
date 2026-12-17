"""Human-in-the-loop, execution-time and memory statistics from the logs that runs already left behind.

Reads every runs.jsonl / messages.jsonl / memory.jsonl under the given runtime folders (a team folder such
as runtime/teams/software, its archive/<time>/ sub-folders from `mas reset`, or an ablation job's runtime/),
so the numbers in the report come straight from the logs. No LLM calls.

Usage (from multi-agent-platform/):
  .venv/bin/python experiments/collect_stats.py runtime/teams          # every imported team, all archives
  .venv/bin/python experiments/collect_stats.py runtime/teams/software runtime/teams/newsroom --since 2026-11-20
Writes experiments/results/stats.json (+ prints a summary).

Who should run it: whoever ran the human-in-the-loop test rounds (their runtime/ folder holds those logs;
runtime/ is not in git).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import RESULTS_ROOT, mean, median, pctl, read_jsonl, write_json  # noqa: E402


def approval_kind(text: str) -> str:
    a = text.lower()
    if "start this plan" in a:
        return "plan"
    if "push" in a:
        return "git_push"
    if "deleted or emptied" in a or "empty" in a:
        return "empty_or_code_delete"
    if "delete" in a:
        return "delete_file"
    if "html" in a:
        return "format"
    return "other"


def decision_of(text: str) -> str | None:
    t = text.lower()
    if "timeout" in t:
        return "timeout"
    if "denied" in t or "❌" in text:
        return "denied"
    if "approved" in t or "✅" in text:
        return "approved"
    return None


def find_roots(paths: list[str]) -> list[Path]:
    """Every folder that has logs/runs.jsonl (team folders and their archives)."""
    roots = []
    for p in paths:
        p = Path(p).resolve()
        for runs in sorted(p.rglob("logs/runs.jsonl")):
            roots.append(runs.parent.parent)
    return sorted(set(roots))


def team_of(root: Path) -> str:
    parts = root.parts
    if "archive" in parts:
        return parts[parts.index("archive") - 1]
    if "jobs" in parts:                                 # ablation job: <scenario>__<cond>__rN/runtime
        return root.parent.name.split("__")[0]
    return root.name


def hitl_from_messages(msgs: list[dict[str, Any]], t_from: float, t_to: float) -> dict[str, Any]:
    q = Counter()
    appr = Counter()
    dec = Counter()
    by_channel_pending: dict[str, list[str]] = defaultdict(list)
    for m in msgs:
        ts = float(m.get("ts") or 0)
        if ts < t_from or ts > t_to:
            continue
        kind, ch, text = m.get("kind"), m.get("channel", ""), m.get("content", "")
        if kind == "question":
            q[m.get("sender", "?")] += 1
        elif kind == "approval_request":
            k = approval_kind(text)
            appr[k] += 1
            by_channel_pending[ch].append(k)
        elif m.get("sender") == "human" and by_channel_pending.get(ch):
            d = decision_of(text)
            if d:
                k = by_channel_pending[ch].pop(0)
                dec[f"{k}:{d}"] += 1
    return {"questions": sum(q.values()), "questions_by_agent": dict(q),
            "approvals": dict(appr), "decisions": dict(dec)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--since", default=None, help="only runs started on/after this date (YYYY-MM-DD)")
    ap.add_argument("--until", default=None, help="only runs started before this date (YYYY-MM-DD)")
    ap.add_argument("--kinds", default="team", help="run kinds to include: team,direct,dm (default team)")
    ap.add_argument("--out", default=str(RESULTS_ROOT / "stats.json"))
    args = ap.parse_args(argv)

    t_from = time.mktime(time.strptime(args.since, "%Y-%m-%d")) if args.since else 0.0
    t_to = time.mktime(time.strptime(args.until, "%Y-%m-%d")) if args.until else 1e12
    kinds = {k.strip() for k in args.kinds.split(",")}

    roots = find_roots(args.paths)
    if not roots:
        raise SystemExit("no logs/runs.jsonl found under the given paths")
    runs_out, hitl_runs = [], []
    memory: dict[str, Any] = {}
    for root in roots:
        team = team_of(root)
        msgs = read_jsonl(root / "logs" / "messages.jsonl")
        for r in read_jsonl(root / "logs" / "runs.jsonl"):
            st = float(r.get("started") or 0)
            if r.get("kind", "team") not in kinds or not (t_from <= st < t_to):
                continue
            h = hitl_from_messages(msgs, st - 1, float(r.get("finished") or st) + 1)
            runs_out.append({
                "team": team, "source": str(root), "run_id": r.get("run_id"), "kind": r.get("kind"),
                "goal": (r.get("goal") or "")[:160], "started": st,
                "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(st)) if st else None,
                "success": bool(r.get("success")) and not r.get("crashed"), "crashed": bool(r.get("crashed")),
                "subtasks_total": int(r.get("subtasks_total") or 0),
                "subtasks_succeeded": int(r.get("subtasks_succeeded") or 0),
                "duration_s": r.get("duration_s"), "agent_time_s": r.get("agent_time_s"),
                "human_wait_s": r.get("human_wait_s"), "retries": int(r.get("retries") or 0),
                "replanned": bool(r.get("replanned")), "llm_calls": int(r.get("llm_calls") or 0),
                "tokens": int(r.get("tokens") or 0), **h,
            })
        # memory lives in the live team folder (archives keep it only with --wipe-memory)
        for mem in sorted((root / "agents").glob("*/memory.jsonl")):
            recs = read_jsonl(mem)
            if not recs:
                continue
            key = f"{team}" if "archive" not in root.parts else f"{team}@{root.name}"
            m = memory.setdefault(key, {"team": team, "agents": {}, "timeline": []})
            us = [(int(x.get("helped", 0)) + 1) / (int(x.get("uses", 0)) + 2) for x in recs]
            m["agents"][mem.parent.name] = {
                "lessons": len(recs), "from_failure": sum(not x.get("success") for x in recs),
                "uses": sum(int(x.get("uses", 0)) for x in recs), "helped": sum(int(x.get("helped", 0)) for x in recs),
                "avg_u": round(sum(us) / len(us), 3),
                "top": sorted(({"lesson": x.get("lesson", "")[:300], "uses": x.get("uses", 0),
                                "helped": x.get("helped", 0), "success": x.get("success")} for x in recs),
                              key=lambda d: -int(d["uses"]))[:3]}
            m["timeline"] += [float(x.get("ts") or 0) for x in recs]

    for m in memory.values():
        m["timeline"] = sorted(m["timeline"])
        a = m["agents"].values()
        m["total"] = {"lessons": sum(x["lessons"] for x in a), "from_failure": sum(x["from_failure"] for x in a),
                      "uses": sum(x["uses"] for x in a), "helped": sum(x["helped"] for x in a),
                      "avg_u": mean(x["avg_u"] for x in a for _ in range(x["lessons"]))}

    def agg(rs: list[dict[str, Any]]) -> dict[str, Any]:
        dur = [r["duration_s"] for r in rs]
        appr = Counter()
        dec = Counter()
        for r in rs:
            appr.update(r["approvals"])
            dec.update(r["decisions"])
        return {
            "runs": len(rs), "goals_succeeded": sum(r["success"] for r in rs),
            "subtasks_total": sum(r["subtasks_total"] for r in rs),
            "subtasks_succeeded": sum(r["subtasks_succeeded"] for r in rs),
            "crashes": sum(r["crashed"] for r in rs), "retries": sum(r["retries"] for r in rs),
            "replans": sum(r["replanned"] for r in rs),
            "time_total_s": round(sum(d or 0 for d in dur), 1), "time_mean_s": mean(dur),
            "time_median_s": median(dur), "time_p90_s": pctl(dur, 0.9),
            "agent_time_mean_s": mean(r["agent_time_s"] for r in rs),
            "human_wait_mean_s": mean(r["human_wait_s"] for r in rs),
            "llm_calls": sum(r["llm_calls"] for r in rs), "tokens": sum(r["tokens"] for r in rs),
            "questions": sum(r["questions"] for r in rs),
            "runs_with_question": sum(r["questions"] > 0 for r in rs),
            "approvals": dict(appr), "decisions": dict(dec),
        }

    by_team = defaultdict(list)
    for r in runs_out:
        by_team[r["team"]].append(r)
    payload = {"generated": time.strftime("%Y-%m-%d %H:%M"), "paths": args.paths, "since": args.since,
               "until": args.until, "kinds": sorted(kinds), "overall": agg(runs_out),
               "by_team": {t: agg(rs) for t, rs in sorted(by_team.items())}, "runs": runs_out, "memory": memory}
    write_json(Path(args.out), payload)

    o = payload["overall"]
    print(f"{o['runs']} runs from {len(roots)} log folders: {o['goals_succeeded']}/{o['runs']} goals, "
          f"{o['subtasks_succeeded']}/{o['subtasks_total']} sub-tasks, {o['crashes']} crashes")
    print(f"time mean/median/p90 {o['time_mean_s']}/{o['time_median_s']}/{o['time_p90_s']} s; "
          f"human wait mean {o['human_wait_mean_s']} s")
    print(f"questions {o['questions']} (runs with a question: {o['runs_with_question']}); approvals {o['approvals']}; "
          f"decisions {o['decisions']}")
    for k, m in memory.items():
        print(f"memory {k}: {m['total']}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
