# test_cases evaluation — 20261122-194554

Config: dataset=test_cases, memory=True, suites=4

> Note: the memory-evolution table is empty because this harness run did not report
> per-agent lessons. The Fund failures (about 35 s each) happened at the planning step, most likely
> during an HKGAI API outage. See [performance_report.md](performance_report.md) sections 3.4 and 5 for the
> analysis and the memory results from the UI runs.

## Core metrics

| Metric | Value |
|---|---|
| Goal completion rate | **77.8%** (14/18) |
| Sub-task completion rate | 77.8% (28/36) |
| Check pass rate | 84.6% |
| Crash rate | 0.0% |
| Execution time total / mean / median / p90 | 4683.6s / 260.2s / 23.4s / 1141.7s |
| LLM calls / tokens | 642 / 8407542 |
| Retries / re-plans | 8 / 0 |

## By category

| Category | Completion |
|---|---|
| 1_software_dev_team | 100.0% |
| 2_newsroom | 50.0% |
| 3_securities_fund | 0.0% |
| code | 100.0% |
| delegation | 100.0% |
| file | 100.0% |
| git | 100.0% |
| hitl | 100.0% |
| multi-agent | 100.0% |
| research | 100.0% |
| writing | 0.0% |

## Per task

| id | category | pass | time (s) | sub-tasks | failed checks |
|---|---|---|---|---|---|
| file_hello | file | ✅ | 10.3 | 1/1 |  |
| code_fib | code | ✅ | 9.3 | 1/1 |  |
| code_tests | code | ✅ | 10.3 | 1/1 |  |
| code_report | multi-agent | ✅ | 29.6 | 2/2 |  |
| research_python | research | ✅ | 51.0 | 2/2 |  |
| research_write | multi-agent | ✅ | 141.4 | 2/2 |  |
| delegation | delegation | ✅ | 9.0 | 1/1 |  |
| file_crud | file | ✅ | 13.4 | 1/1 |  |
| ambiguous | hitl | ✅ | 17.1 | 1/1 |  |
| git_commit | git | ✅ | 6.9 | 1/1 |  |
| csv_analysis | code | ✅ | 13.5 | 1/1 |  |
| plan_doc | writing | ❌ | 7.2 | 1/1 | llm_judge: It only summarizes that a file was saved; it does not provide the required Markdown table with Day, Topic, Exercise or actual exercises. |
| 1_software_dev_team/02_task_1 | 1_software_dev_team | ✅ | 1101.2 | 3/3 |  |
| 1_software_dev_team/03_task_2 | 1_software_dev_team | ✅ | 1236.2 | 4/4 |  |
| 2_newsroom/02_task_1 | 2_newsroom | ✅ | 1630.3 | 6/6 |  |
| 2_newsroom/03_task_2 | 2_newsroom | ❌ | 326.5 | 0/6 | success: goal failed |
| 3_securities_fund/02_task_1 | 3_securities_fund | ❌ | 35.2 | 0/1 | success: goal failed |
| 3_securities_fund/03_task_2 | 3_securities_fund | ❌ | 35.1 | 0/1 | success: goal failed |

## Memory evolution

| Agent | lessons before | lessons after | avg usefulness after |
|---|---|---|---|

## Failure modes (auto-extracted)

- **plan_doc**: Saved `study_plan.md` — a 3-day Git basics plan as a Markdown table (columns Day, Topic, Exercise): Day 1 covers core concepts/init/commit, Day 2 diffs/staging/.gitignore, Day 3 branching/merging/remo
- **2_newsroom/03_task_2**: ### [failed] reporter: Scan recent news, studies, and policy developments to identify 2-3 recent events/cases relevant to the reliability of AI-writing detectors (e.g., university misconduct cases, de
- **3_securities_fund/02_task_1**: ### [failed] fund_manager: I am 25 years old, have HKD 1,000,000, and would like to invest in US stocks. Please research and develop a simulated investment proposal for me, explain the reasons for the
- **3_securities_fund/03_task_2**: ### [failed] fund_manager: Taking an end-of-2026 perspective, prepare an analytical presentation for our fund team on the future of the semiconductor industry. Deliver it as HTML slides that can be op

## Evaluation wall time

4688.9s including harness overhead. Core task execution time is 4683.6s.
