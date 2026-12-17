"""Blind LLM-as-a-judge scoring of what each task actually produced.

The harness counts a scenario task as passed when every sub-task finished. That says nothing about whether the
output is any good, so this script asks the LLM to grade the deliverable (final answer + the files the task
created or changed) against the task text, on a fixed rubric. The judge never sees the condition (memory
off/cold/warm), the run time or the job name; each task is graded `--samples` times and averaged.

Usage (from multi-agent-platform/):
  .venv/bin/python experiments/judge_outputs.py --ablation experiments/results/ablation
Writes judge.json next to every job.json (skips jobs already judged unless --force).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import RESULTS_ROOT, require_api_key, write_json  # noqa: E402

TEXT_EXT = {".md", ".txt", ".py", ".json", ".csv", ".html", ".htm", ".yaml", ".yml", ".js", ".css", ".toml", ".ini",
            ".sql", ".sh"}
MAX_FILE_CHARS = 6000
MAX_TOTAL_CHARS = 30000

RUBRIC = """You are a strict, impartial grader of work delivered by a team of AI agents.

TASK GIVEN TO THE TEAM
<<<
{task}
>>>

THE TEAM'S FINAL ANSWER
<<<
{answer}
>>>

FILES THE TEAM CREATED OR CHANGED FOR THIS TASK ({n_files} files; long files are truncated)
{files}

Grade the deliverable against the task only. Score each criterion from 1 (very poor) to 10 (excellent):
- completeness: every explicit requirement of the task is addressed
- correctness: facts, numbers and code are right and consistent (code that obviously would not run scores low)
- usefulness: the requester could use the result as delivered, without redoing work
- format: the requested format and constraints are respected (plain Markdown/text unless HTML was asked for)
Then give "overall" (1-10, not an average: your holistic judgement) and up to three short "issues".
Return only a json object: {{"completeness": int, "correctness": int, "usefulness": int, "format": int,
"overall": int, "issues": [str]}}"""

KEYS = ("completeness", "correctness", "usefulness", "format", "overall")


def _files_block(runtime: Path, files: list[str]) -> tuple[str, int]:
    parts, total = [], 0
    for f in files:
        agent, _, rel = f.partition("/")
        p = runtime / "agents" / agent / "workspace" / rel
        if not p.is_file() or p.suffix.lower() not in TEXT_EXT:
            parts.append(f"--- {rel} (binary or missing, not shown)")
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + f"\n[... truncated, {len(text)} chars in total]"
        if total + len(text) > MAX_TOTAL_CHARS:
            parts.append(f"--- {rel} (not shown: size budget reached)")
            continue
        total += len(text)
        parts.append(f"--- {rel}\n{text}")       # file name without the agent id: no hint about the team
    return ("\n".join(parts) or "(no files)"), len(files)


def judge_task(llm, runtime: Path, task: dict[str, Any], samples: int) -> dict[str, Any]:
    files, n = _files_block(runtime, task.get("files", []))
    prompt = RUBRIC.format(task=task["goal"][:6000], answer=(task.get("answer") or "(none)")[:6000],
                           files=files, n_files=n)
    scores, issues, errors = [], [], []
    for _ in range(samples):
        try:
            data = llm.chat_json([{"role": "user", "content": prompt}], temperature=0.0, max_tokens=1500)
            s = {k: max(1, min(10, int(data.get(k)))) for k in KEYS}
            scores.append(s)
            issues += [str(x)[:200] for x in (data.get("issues") or [])][:3]
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    agg = {k: round(sum(s[k] for s in scores) / len(scores), 2) for k in KEYS} if scores else None
    return {"task": task["task"], "scores": agg, "n_samples": len(scores), "issues": issues[:5], "errors": errors}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ablation", default=str(RESULTS_ROOT / "ablation"))
    ap.add_argument("--samples", type=int, default=2, help="judge calls per task (averaged)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)

    require_api_key()
    from mas_platform.llm import make_llm_client
    from mas_platform.settings import load_settings
    llm = make_llm_client(load_settings().llm)

    jobs = sorted(Path(args.ablation).glob("jobs/*/job.json"))
    if not jobs:
        raise SystemExit(f"no finished jobs under {args.ablation}/jobs")

    def one(job_file: Path) -> str:
        out = job_file.parent / "judge.json"
        if out.exists() and not args.force:
            return f"{job_file.parent.name}: already judged"
        job = json.loads(job_file.read_text(encoding="utf-8"))
        runtime = job_file.parent / "runtime"
        res = [judge_task(llm, runtime, t, args.samples) for t in job["tasks"]]
        write_json(out, {"job": job["job"], "samples": args.samples, "tasks": res})
        return f"{job_file.parent.name}: " + ", ".join(
            f"{r['task']}={r['scores']['overall'] if r['scores'] else 'n/a'}" for r in res)

    with ThreadPoolExecutor(max_workers=max(1, args.threads)) as pool:
        for line in pool.map(one, jobs):
            print(line, flush=True)


if __name__ == "__main__":
    main()
