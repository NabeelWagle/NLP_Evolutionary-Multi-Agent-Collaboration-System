"""Controlled memory ablation on role-based scenarios (same code, same tasks, only memory changes).

Conditions
  off   memory disabled: no lessons recalled, none written.
  cold  memory on, starting empty: Task 2 can use the lessons written during Task 1 (the normal setting).
  warm  memory on, pre-loaded with the memory a `cold` run ended with (as if the team had done this
        scenario once before). Tests whether accumulated experience makes a repeat faster/cheaper/better.

Every job runs the scenario's tasks in order with the harness's AutoHuman (plans auto-approved, questions get
the scenario's canned answer), exactly like `mas eval-test-cases`, but also records per task: memory before /
after, recalls, questions and approvals, and the files the task produced (for the LLM judge).

Usage (from multi-agent-platform/):
  .venv/bin/python experiments/run_memory_ablation.py \
      --scenario ../Mid_Test/scenario_1_software_engineering \
      --scenario ../Mid_Test/scenario_3_securities_fund \
      --conditions off,cold,warm --repeats 2 --jobs 3

Re-running with the same --out skips jobs that already finished (safe to resume after an API outage).
Then:  experiments/judge_outputs.py --ablation <out>   and   experiments/make_report_assets.py
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import shutil
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (RESULTS_ROOT, api_failure, files_touched_since, memory_snapshot,  # noqa: E402
                     read_jsonl, require_api_key, write_json)

CONDITIONS = ("off", "cold", "warm")


def job_name(scenario: Path, condition: str, rep: int) -> str:
    return f"{scenario.name}__{condition}__r{rep}"


def _subtask_view(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in tasks or []:
        if not t.get("parent_id"):
            continue                                   # the root goal itself
        md = t.get("metadata") or {}
        out.append({"assignee": t.get("assignee"), "status": t.get("status"),
                    "attempts": md.get("attempts", 1), "duration_s": round(
                        (t.get("finished_at") or 0) - (t.get("started_at") or 0), 1) if t.get("started_at") else None,
                    "goal": (t.get("goal") or "")[:300]})
    return out


def _approval_kind(action: str) -> str:
    a = action.lower()
    if "start this plan" in a:
        return "plan"
    if "push" in a:
        return "git_push"
    if "deleted or emptied" in a or "empty" in a:
        return "empty_or_code_delete"
    if "delete" in a:
        return "delete_file"
    if "html" in a or "file '" in a and "allow" in a:
        return "format"
    return "other"


def run_job(scenario: str, condition: str, rep: int, out_dir: str, seed_runtime: str | None) -> dict[str, Any]:
    """One scenario, one condition, one repeat. Runs in its own process."""
    from mas_platform.app import build_platform
    from mas_platform.evaluation.test_cases import _canned_answer, _scenario_settings, _task_text

    folder = Path(scenario).resolve()
    jdir = Path(out_dir) / "jobs" / job_name(folder, condition, rep)
    if (jdir / "job.json").exists():
        return {"job": jdir.name, "skipped": True}
    if jdir.exists():
        shutil.rmtree(jdir)                           # unfinished earlier attempt: start clean
    runtime = jdir / "runtime"
    runtime.mkdir(parents=True)

    seeded = {}
    if condition == "warm":
        if not seed_runtime:
            raise ValueError("warm needs a finished cold run as seed")
        for mem in sorted((Path(seed_runtime) / "agents").glob("*/memory.jsonl")):
            dst = runtime / "agents" / mem.parent.name / "memory.jsonl"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mem, dst)
            seeded[mem.parent.name] = len(read_jsonl(mem))

    settings = _scenario_settings(folder, runtime, memory=(condition != "off"))
    platform = build_platform(settings=settings, human_mode="auto_approve")
    human = platform.human
    human.default_answer = _canned_answer(folder)

    job: dict[str, Any] = {
        "job": jdir.name, "scenario": folder.name, "condition": condition, "rep": rep,
        "model": settings.llm.model, "seed_lessons": seeded, "started": time.time(), "tasks": [],
    }
    for path in sorted(folder.glob("[0-9][0-9]_task_*.md")):
        goal = _task_text(path)
        mem0 = memory_snapshot(runtime)
        q0, a0 = len(human.questions_asked), len(human.approvals_requested)
        u0 = platform.llm.usage.as_dict()
        t0 = time.time()
        rec: dict[str, Any] = {"task": path.stem, "goal": goal}
        try:
            report = platform.controller.run_goal(goal)
            rec.update(passed=bool(report.success) and not report.crashed, crashed=bool(report.crashed),
                       error=report.error, subtasks_total=report.subtasks_total,
                       subtasks_succeeded=report.subtasks_succeeded, retries=report.retries,
                       replanned=report.replanned, answer=report.final_answer or "",
                       subtasks=_subtask_view(report.tasks), run_id=report.run_id)
        except Exception as exc:                       # a fatal crash still counts as a (failed) task
            rec.update(passed=False, crashed=True, error=f"{type(exc).__name__}: {exc}",
                       traceback=traceback.format_exc()[-3000:], subtasks_total=0, subtasks_succeeded=0,
                       retries=0, replanned=False, answer="", subtasks=[])
        u1 = platform.llm.usage.as_dict()
        mem1 = memory_snapshot(runtime)
        approvals = human.approvals_requested[a0:]
        rec.update(
            duration_s=round(time.time() - t0, 2),
            llm_calls=int(u1["llm_calls"] - u0["llm_calls"]),
            tokens=int((u1["prompt_tokens"] + u1["completion_tokens"]) - (u0["prompt_tokens"] + u0["completion_tokens"])),
            questions=len(human.questions_asked) - q0,
            approvals={k: sum(_approval_kind(a) == k for _, a in approvals)
                       for k in {_approval_kind(a) for _, a in approvals}},
            memory_before=mem0, memory_after=mem1,
            lessons_recalled=sum(v["uses"] for v in mem1.values()) - sum(v["uses"] for v in mem0.values()),
            lessons_written=sum(v["lessons"] for v in mem1.values()) - sum(v["lessons"] for v in mem0.values()),
            files=files_touched_since(runtime, t0),
        )
        job["tasks"].append(rec)
        write_json(jdir / "job.partial.json", job)
        if api_failure(rec):     # do not record API outages as results: leave the job unfinished so it reruns
            print(f"[{jdir.name}] {path.stem}: stopped, LLM API error: {str(rec.get('error'))[:200]}", flush=True)
            raise RuntimeError("LLM API error; this job will be rerun next time")
        print(f"[{jdir.name}] {path.stem}: {'PASS' if rec['passed'] else 'FAIL'} "
              f"{rec['duration_s']:.0f}s, {rec['llm_calls']} calls, recalled {rec['lessons_recalled']}", flush=True)
    job["finished"] = time.time()
    write_json(jdir / "job.json", job)
    (jdir / "job.partial.json").unlink(missing_ok=True)
    return {"job": jdir.name, "skipped": False}


def _run_batch(specs: list[tuple], jobs: int) -> None:
    if not specs:
        return
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=max(1, jobs), mp_context=ctx) as pool:
        futs = {pool.submit(run_job, *s): s for s in specs}
        for f in as_completed(futs):
            s = futs[f]
            try:
                r = f.result()
                print(f"== {r['job']} {'(already done)' if r['skipped'] else 'done'}", flush=True)
            except Exception as exc:
                print(f"!! {Path(s[0]).name} {s[1]} r{s[2]} failed: {type(exc).__name__}: {exc}", flush=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", action="append", required=True,
                    help="scenario folder with 01_role_initialization.md and NN_task_*.md (repeatable)")
    ap.add_argument("--conditions", default="off,cold,warm")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--jobs", type=int, default=3, help="scenario runs in parallel (mind the API rate limit)")
    ap.add_argument("--out", default=str(RESULTS_ROOT / "ablation"))
    args = ap.parse_args(argv)

    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    if bad := set(conditions) - set(CONDITIONS):
        raise SystemExit(f"unknown condition(s): {bad}")
    scenarios = [Path(s).resolve() for s in args.scenario]
    for s in scenarios:
        if not (s / "01_role_initialization.md").exists() or not list(s.glob("[0-9][0-9]_task_*.md")):
            raise SystemExit(f"not a scenario folder: {s}")
    require_api_key()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "config.json", {"scenarios": [str(s) for s in scenarios], "conditions": conditions,
                                     "repeats": args.repeats, "started": time.strftime("%Y-%m-%d %H:%M:%S")})

    # Phase 1: off and cold (independent). The cold r1 runs must finish before warm can be seeded.
    phase1 = [(str(s), c, r, str(out), None) for s in scenarios for c in conditions if c != "warm"
              for r in range(1, args.repeats + 1)]
    phase1.sort(key=lambda x: (x[2], x[1] != "cold"))   # cold r1 first so warm can start early next phase
    _run_batch(phase1, args.jobs)

    if "warm" in conditions:
        phase2 = []
        for s in scenarios:
            seed = out / "jobs" / job_name(s, "cold", 1)
            if not (seed / "job.json").exists():
                if "cold" not in conditions:              # warm alone: run the seed now
                    _run_batch([(str(s), "cold", 1, str(out), None)], 1)
                if not (seed / "job.json").exists():
                    print(f"!! no finished cold r1 for {s.name}; skipping warm", flush=True)
                    continue
            phase2 += [(str(s), "warm", r, str(out), str(seed / "runtime")) for r in range(1, args.repeats + 1)]
        _run_batch(phase2, args.jobs)
    print(f"\nResults in {out}\nNext: .venv/bin/python experiments/judge_outputs.py --ablation {out}")


if __name__ == "__main__":
    main()
