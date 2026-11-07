"""Runs evaluation task sets against the platform and records outcomes.

TODO(Member 4 - GU Tianyang): implement
    run_suite(tasks_file: Path, out_dir: Path) -> SuiteReport
  - load tasks from evaluation/dev_tasks/*.jsonl  (one {"id","goal","checks":[...]} per line)
  - for each task: build_platform(human_mode="auto_approve"), report = p.controller.run_goal(goal)
    (wrap in try/except so one crash never stops the suite; a crash = failed task)
  - run checks.py on the result, compute metrics.py, write results JSON + Markdown summary
    to evaluation/results/<timestamp>/
  - add a `mas eval <tasks_file>` sub-command in cli.py
"""
from __future__ import annotations


def run_suite(tasks_file, limit=None, memory=True, only=None, verbose=True, out_dir=None, settings=None, llm=None):
    raise NotImplementedError("The evaluation harness is coming in Member 4's (GU Tianyang) commit.")
