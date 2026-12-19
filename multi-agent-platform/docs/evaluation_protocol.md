# Evaluation Protocol

How we run the evaluation and produce the numbers for the Test Results & Performance Report:
**Task Completion Rate** and **Execution Time** (project spec, section 3), plus failure modes and memory
evolution. Two kinds of evaluation exist; both record the same core metrics automatically.

| | A. Test-case runs (mid / final test set) | B. Harness runs (`mas eval`) |
|---|---|---|
| Input | a role file + tasks posted in order to the same group | JSONL tasks with automatic checks |
| Human | the requester answers questions and approvals in the UI | `AutoHuman` (approves, answers from a list) |
| Run by | web UI (or `mas chat`) | `mas eval <file>` |
| Output | `export/<time>/` with `metrics.md`, `transcript.md`, outputs, memory | `evaluation/results/<time>/report.md`, `results.json` |

## A. Test-case runs (how the mid and final test sets are run)

The test set gives, per scenario, a role file (`01_role_initialization.md`) and tasks (`02_task_1.md`,
`03_task_2.md`). The human posts Task 1, answers the agents, then posts Task 2 to the **same group** so the team
continues with its context. Quality is graded by giving the full dialogue and outputs to an LLM.

### Procedure (per scenario)
```bash
cd multi-agent-platform
.venv/bin/mas import-team "<scenario folder>" --name <team>   # 1. create the team (ids and prompts verbatim)
.venv/bin/mas --team <team> reset                             # 2. only if the team was used before (memory kept)
./start.sh ui <team>                                          # 3. post Task 1, answer, approve; then Task 2
.venv/bin/mas --team <team> export                            # 4. transcript + outputs + memory + metrics (zip)
```
Rules we follow so runs are comparable:
- Post the task text exactly as given. Answer questions the way a real requester would, briefly; don't steer
  the technical approach unless asked.
- Approve plans that are reasonable; if a plan is denied, say why (this is part of the dialogue).
- Don't restart the server in the middle of a scenario; one scenario at a time.
- Keep the default settings (`configs/system.yaml` + the team file); note any change in the report.
- If a task requests an unsupported document format, follow the platform boundary and provide the
  deliverable as Markdown (`.md`) or plain text (`.txt`); do not change the supplied task text.

### What is recorded
Every request is a line in `runtime/teams/<team>/logs/runs.jsonl`:

| Field | Meaning |
|---|---|
| `kind` | `team` (planned by the team), `direct` (`@agent`), `dm` (private chat), `crash` |
| `success` | team: every sub-task succeeded (possibly after a retry, or replaced by a successful re-plan); direct/DM: the agent finished with success |
| `crashed` | an unexpected error escaped the request workflow; handled sub-task failures are not fatal crashes |
| `subtasks_total`, `subtasks_succeeded` | all sub-tasks of the run, with failed ones and those added by a re-plan, and how many succeeded |
| `duration_s` | wall clock from the request to the final answer |
| `human_wait_s` | time the agents were waiting for the human's answers / approvals |
| `agent_time_s` | `duration_s − human_wait_s`: the system's own execution time |
| `retries`, `replanned` | recovery used |
| `llm_calls`, `tokens` | LLM usage for this request |

## B. Harness runs (`mas eval`)

```bash
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl              # memory on
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --no-memory  # ablation
.venv/bin/mas eval evaluation/dev_tasks/dev.jsonl --limit 3    # quick check
```
Task format: `{"id", "category", "goal", "mode"?: "@agent", "answers"?: {...}, "checks": [...]}`. Checks:
`file_exists`, `file_contains`, `answer_contains`, `python_runs`, `asked_human`, `approval_requested`, `success`,
`llm_judge`. A task passes when all its checks pass. Workspaces are wiped between tasks, memory is kept;
every exception counts as a crash and the suite continues.

To run the complete course dataset, including the ordered role-based scenarios, use:

```bash
.venv/bin/mas eval-test-cases ../test_cases
```

This produces one aggregate `results.json` and `report.md`. It excludes the duplicated
`course_original` reference folder and preserves team state between Task 1 and Task 2.

## Metric definitions (both kinds)

| Metric | Definition |
|---|---|
| Task completion rate | goals succeeded / goals attempted (DMs not counted as tasks in A) |
| Sub-task completion rate | sub-tasks succeeded / sub-tasks planned |
| Crash rate | requests that ended in an unhandled error / requests |
| Execution time | total, mean, median and p90 of `duration_s`; in A also of `agent_time_s` (without human waiting) |
| Check pass rate (B) | automatic checks passed / checks run |
| Human-in-the-loop | questions asked, approvals requested |
| Recovery | retries, re-plans |
| Cost | LLM calls, tokens |
| Memory evolution | per agent: lessons before the first run vs after, from successes vs failures, times used, mean usefulness `(helped+1)/(uses+2)` |

Where to read them: `metrics.md` / `metrics.json` in each export (A), `report.md` / `results.json` (B), the UI
"Results and memory" tab, or `mas --team <team> metrics`.

## Failure analysis (for the report)

For every failed or retried request, classify the root cause from `transcript.md`, the run log and the agent
lessons (which include a `root_cause`):

| Category | Example |
|---|---|
| Step limit | agent ran out of steps (`Step limit (N) reached`) |
| Tool error | search blocked, file too large, code crashed, tests failed |
| Wrong assignment | sub-task went to an agent without the needed tools |
| Missing information | should have asked the human, or the answer was not used |
| LLM output | malformed JSON / cut-off answer, misunderstood goal |
| Permission denied | human denied an action (expected behaviour, not a failure of the system) |
| Infrastructure | API timeout or rate limit |

## Memory evolution (for the report)

- Run the scenarios in order with memory kept; compare each agent's lessons before and after (metrics table).
- Quote 2-3 lessons that were reused (`times used` > 0) and whether the task they were used in succeeded.
- For the harness: compare a memory-on run after a warm-up run against a `--no-memory` run.

## Reporting checklist
- [ ] Per scenario: task completion rate, sub-task rate, wall-clock and agent-only time, questions/approvals
- [ ] Overall table across scenarios (and harness results if run)
- [ ] Failure modes with counts and examples
- [ ] Memory evolution table + example lessons
- [ ] Settings used (model, limits, sandbox backend) and anything changed
- [ ] Exports (zips) kept as evidence
