# Test Results and Performance Report

ARIN5202 final project: Evolutionary Multi-Agent Collaboration System.
Team: Nabeel Wagle, LIU Jiayu, JI Guangning, GU Tianyang.
LLM backbone: HKGAI API (`t2_hkgai-v3_fp8_1m_e7`), as required by section 2.6.

This report covers how the system performed on the mid-term test set, our own extra scenarios and the
in-class (final) test. It reports the two required metrics, task completion rate and execution time.
It then explains where and why the system failed, what we changed, and how the agents' memory developed
during testing.

---

## 1. Summary

| | Result |
|---|---|
| Mid-term test set (first official round) | 5 of 6 tasks complete, 27 of 30 sub-tasks (90%) |
| All recorded task runs after the fixes (28 runs, 20–25 Nov) | 28/28 goals (100%), 107/108 sub-tasks (99.1%), 0 crashes |
| In-class final test (Test 9, reusable-cup fact-check) | 1/1 goal, 4/4 sub-tasks, 256 s wall clock, 148 s agent time, 0 retries |
| Automated harness with output checks (22 Nov) | 14/18 goals (77.8%), 28/36 sub-tasks, 0 crashes |
| Execution time per task (28 runs) | median 500 s, mean 739 s, p90 1,660 s wall clock; 63 s average spent waiting for the human |
| Memory at the end of testing | 145 lessons across 7 teams; 137 learned from successes, 8 from failures; average usefulness 0.69 |

The gap between 100% and 77.8% is explained in section 4.4. The run log counts a goal as complete when
every sub-task finished without a crash. The harness also checks the content of the output, which is a
stricter test.

---

## 2. Method

### 2.1 Test sets

| Set | Teams and tasks | How it was run |
|---|---|---|
| Mid-term test set | Software Development Team, Newsroom, Securities Fund; 2 tasks each, posted in order to the same group | Web UI, human answers questions and approves plans |
| Our extra scenarios (`custom_test_cases/`) | Travel Agency, Data Analytics, Course Design; 2 tasks each, the second one changes the first | Web UI, same way |
| In-class final test | Test 9, reusable-cup headline fact-check (newsroom-style team of 4) | Web UI, live in class within the 15-minute limit |
| Development set (`evaluation/dev_tasks/dev.jsonl`) | 12 single tasks: file, code, research, delegation, HITL, git, writing | `mas eval` / `mas eval-test-cases`, automatic checks and an LLM judge |

Each test team was created from the test's role file with `mas import-team`. Agent ids, roles and
prompts were copied word for word, and the first agent became the coordinator. We changed no code on
test days.

### 2.2 Metrics (recorded automatically)

Every request writes one line to `runtime/teams/<team>/logs/runs.jsonl` (`core/runlog.py`).
`mas --team <team> metrics` turns the log into a table, and the UI's *Results and memory* tab shows the
same numbers.

- **Task completion rate.** Goals: requests that finished with every sub-task successful and no fatal
  crash. Sub-tasks: successful sub-tasks out of all planned sub-tasks.
- **Execution time.** Wall clock from the moment the task is posted to the final answer. We also record
  *agent time* (wall clock minus time spent waiting for the human), because a human who answers slowly
  should not count against the agents.
- Also recorded: crashes, retries, re-plans, questions to the human, approvals, LLM calls and tokens.
- **Memory.** The lesson count per agent, how many lessons came from successes and from failures, how
  often each lesson was reused, and its usefulness score `u = (helped + 1) / (uses + 2)`.

---

## 3. Results

### 3.1 Mid-term test set: first official round

| Task | Sub-tasks done | Result |
|---|---|---|
| Software Task 1: meeting-room booking system | 5/5 | ✅ |
| Software Task 2: add a dashboard | 4/4 | ✅ |
| Newsroom Task 1: "AI on HKUST campuses" news report | 6/9 | ⚠️ partial |
| Newsroom Task 2: AI-detector claim check | 4/4 | ✅ |
| Fund Task 1: HKD 1M US-stock proposal | 4/4 | ✅ |
| Fund Task 2: semiconductor outlook as HTML slides | 4/4 | ✅ |
| **Total** | **27/30 (90%)** | **5/6 tasks** |

Newsroom Task 1 was the only partial result. Its causes are described in section 4.

### 3.2 Full test runs after the fixes (20 November)

After the mid-term round we fixed the failures in section 4 and ran every scenario again. These are the
latest runs of each task. Every run is listed in the team run logs and its `archive/` folders.

| Team | Task | Sub-tasks | Wall clock (s) | Agent time (s) |
|---|---|---|---|---|
| Software | T1 booking system | 3/3 | 246 | 167 |
| Software | T2 dashboard | 3/3 | 349 | 295 |
| Newsroom | T1 campus AI report | 6/6 | 1,744 | 1,621 |
| Newsroom | T2 AI-detector claim | 4/4 | 2,054 | 2,020 |
| Fund | T1 investment proposal | 5/5 | 706 | 598 |
| Fund | T2 semiconductor HTML slides | 4/4 | 616 | 550 |
| Travel Agency | T1 4-day Tokyo trip | 4/4 | 1,329 | 1,245 |
| Travel Agency | T2 smaller budget, changed plans | 4/4 | 932 | 913 |
| Data Analytics | T1 bubble-tea sales analysis | 4/4 | 228 | 131 |
| Data Analytics | T2 promotion analysis | 3/3 | 500 | 464 |
| Course Design | T1 intro programming course | 4/4 | 552 | 460 |
| Course Design | T2 make 3 quiz questions harder | 1/1 | 176 | 176 |

Over all 28 recorded task runs from 20 to 25 November (three rounds of the six scenarios plus the
in-class test):

| Metric | Value |
|---|---|
| Goal completion rate | **100%** (28/28) |
| Sub-task completion rate | **99.1%** (107/108); one course sub-task failed and was re-planned |
| Crash rate | 0% |
| Wall clock: total / mean / median / p90 | 20,702 s / 739 s / 500 s / 1,660 s |
| Agent time, mean | 676 s |
| Time waiting for the human, mean | 63 s |
| Retries / re-plans | 4 / 1 |
| LLM calls / tokens | 2,478 / 32.7 M |

### 3.3 In-class final test (Test 9)

The task: check the headline "Switching to a reusable cup is always better for the environment than using
disposable cups" using only four mock sources, then produce a verdict, a comparison table and an Instagram
caption.

| Metric | Value |
|---|---|
| Goal / sub-tasks | 1/1, 4/4 |
| Wall clock | 256 s (about 4 minutes) |
| Agent time | 148 s |
| Waiting for the human | 109 s (2 questions, 1 plan approval) |
| Retries / re-plans | 0 / 0 |
| LLM calls / tokens | 53 / 244 k |

Order of work: the chief editor asked two questions, then planned and ran the bidding. The reporter wrote
`evidence_memo.md`, the fact-checker wrote `fact_check_memo.md` and the chief editor wrote
`editorial_brief.md`. The editor then produced `final_fact_check.md`. The verdict was **Half-True**: a
ceramic mug breaks even after about 23 uses and a steel cup after 60–120, so "always" is too strong.

The run also exposed a gap: sub-tasks received only the planner's summary, not the original message, so
the reporter could not see the mock data. Section 4 gives the fix.

### 3.4 Automated harness with output checks (22 November)

`mas eval-test-cases` runs the development set and the mid-term scenarios without a human. It
auto-approves plans and checks each output with file checks and an LLM judge. Full table:
[final_evaluation_metrics.md](final_evaluation_metrics.md).

| Category | Result |
|---|---|
| Development set (12 tasks) | 11/12; failed `plan_doc`, where the answer said the table was saved but did not show it |
| Software scenario | 2/2 |
| Newsroom scenario | 1/2; Task 2 failed in 327 s with 0/6 sub-tasks |
| Fund scenario | 0/2; both tasks failed after about 35 s |
| **Total** | **14/18 goals (77.8%), 28/36 sub-tasks, 0 crashes** |

Both Fund tasks failed within 35 seconds. The plan became a single step assigned to `fund_manager`, which
is the planner's fallback when it cannot read the LLM's plan. That step then failed, before any agent did
real work. The harness log does not keep the underlying error. The same day, our general team's log
records HKGAI returning HTTP 502 errors, so an API problem is the most likely cause. The same two Fund
tasks passed in all three UI rounds (sections 3.1 and 3.2). We report this run as it is rather than
dropping it.

---

## 4. Failure modes and what we changed

### 4.1 Newsroom Task 1 in the mid-term round (6/9)

1. **Step limit.** The fact-checker and the editor each used all 40 tool steps before saving their work,
   so the result was lost. A retry then started the work again from scratch.
2. **Re-plan cap.** After the retry failed, the controller is allowed only one re-plan, and that limit had
   been reached, so the last three sub-tasks were dropped.
3. **Work not counted.** Some files had been written, but the sub-task was marked failed because the
   agent's final message never arrived.

**Fix (20 Nov):**
- A warning at step 35 ("save now").
- A save-early rule in the prompt.
- A progress note written when the limit is reached.
- A retry continues from that note instead of starting over.

After the fix, Newsroom Task 1 finished 6/6 (section 3.2).

### 4.2 Other failure modes found during testing

| Failure | Where we saw it | Fix |
|---|---|---|
| Agent tried to empty a file with `write_file` | Early general-team tests | Writes that would empty a file now need approval; deletes from code are detected, and the files are restored if the human denies |
| Router and planner JSON cut off | HKGAI is a reasoning model and uses tokens for thinking | Higher `max_tokens` for structured calls (router 800, bids 2,000, reflection 1,500) |
| Shared files overwrote each other, so the project layout was lost | Software team | `share_file` keeps folder paths; `copy_files` tool added |
| Release manager could not tag or sync | Software team | `git_tag`, `git_pull`, tag support in `git_push` |
| Agent said it had no context | Analytics team | The human's answers now reach every sub-task and the final answer |
| HTML blocked completely | Fund Task 2 asks for HTML slides | HTML allowed only when the human asks for it or approves it; PDF, Word and PowerPoint stay blocked |
| API outage looked like an agent failure | HTTP 502 from HKGAI | The UI says the AI service is not responding, instead of reporting a vague failure |
| Sub-task did not see the original message | In-class Test 9 | Every sub-task now gets the human's original request word for word (#11, 5 Dec) |
| Later steps lost earlier files | Software release step | Files from every upstream step are passed on, not only from direct dependencies (#10, 5 Dec) |
| Reviewer fixed its own copy, so the article never changed | In-class Test 9 | A reviewer's edits go back to the author's original file (#12, 5 Dec) |

### 4.3 Problems that remain

- **Duplicated work.** Two agents sometimes research the same thing because the planner splits a goal
  into overlapping sub-tasks. This costs time but not correctness.
- **Long tasks are slow.** Research-heavy tasks (Newsroom, Travel) take 15–35 minutes, mostly in repeated
  web searches and page fetches.
- **Success can be over-reported.** "All sub-tasks finished" is not the same as "the output is right".
  The stricter harness (77.8%) shows the difference. A grader should read the final files, which
  `mas export` collects.

### 4.4 Why the run log and the harness disagree

| | Run log (UI runs) | Harness |
|---|---|---|
| Counts a goal as done when | every sub-task finished, no crash | the output also passes file checks and the LLM judge |
| Human | real answers and approvals | auto-approve, no answers |
| Result | 100% goals (28 runs) | 77.8% goals (18 tasks) |

The harness is the stricter measure. Its failures were an API outage (Fund), one newsroom task, and one
answer that described a file instead of showing it.

---

## 5. Memory evolution

### 5.1 How it works

After every sub-task, the agent writes one lesson into its own `memory.jsonl`, from a success or a
failure. Before a new task it recalls the most relevant lessons using TF-IDF similarity × usefulness, with
extra weight for lessons from failures. The best five go into its prompt. If the task then succeeds, each
recalled lesson's `helped` count goes up, so lessons that keep working rise in the ranking.

### 5.2 Memory at the end of testing

| Team | Lessons | From success / failure | Times reused | Times it helped | Avg usefulness |
|---|---|---|---|---|---|
| Software | 28 | 27 / 1 | 74 | 73 | 0.71 |
| Newsroom | 30 | 26 / 4 | 83 | 75 | 0.70 |
| Fund | 31 | 31 / 0 | 80 | 80 | 0.73 |
| Travel Agency | 15 | 15 / 0 | 21 | 21 | 0.67 |
| Data Analytics | 14 | 14 / 0 | 19 | 19 | 0.67 |
| Course Design | 21 | 18 / 3 | 45 | 36 | 0.65 |
| In-class (Test 9) | 6 | 6 / 0 | 2 | 2 | 0.56 |

A new lesson starts at 0.5. Teams that ran more tasks have higher averages because their lessons were
reused and helped. The in-class team ran only once, so it is still close to 0.5.

### 5.3 Examples

**Learning from failure (course reviewer).** In the first Course Design run, the reviewer used up its
step budget on repeated searches. It failed, and the controller needed 2 retries and 1 re-plan (6/7
sub-tasks, 1,106 s). The lesson it wrote:

> For document-review tasks, first read the required source files directly, then draft and write the
> deliverable early; use search only to locate files or verify specific claims, and avoid repeated broad
> searches that consume the step budget.

That lesson was reused 6 times and helped 4 times. In the next run of the same task, the team finished
4/4 with no retries in 552 s, half the time. The step-limit fix (section 4.1) shipped between the two
runs, so not all of the gain is due to memory.

**Most-reused lessons.**
- `dev` (Software), reused 8 times, helped 8: write a single-file deliverable in one pass, then test the
  logic with one small script instead of driving a browser.
- `fund_manager` (Fund), reused 7 times, helped 7: gather all inputs first, then do every calculation in
  one Python script before writing the proposal.

### 5.4 Limits of this evidence

Each scenario ran only two or three times, and code changed between rounds, so we cannot fully separate
the effect of memory from the effect of our fixes. The harness supports a controlled comparison
(`mas eval ... --no-memory` against a second run with memory on). We did not run that comparison on the
full set because of API time.

---

## 6. Commit history and contributions

The repository is
[NabeelWagle/NLP_Evolutionary-Multi-Agent-Collaboration-System](https://github.com/NabeelWagle/NLP_Evolutionary-Multi-Agent-Collaboration-System).
Work was done on feature branches and merged through pull requests from 20 October to 5 December.

![Git commit history of every branch on GitHub](images/git_commit_history.png)

![Commits per author](images/git_commits_per_author.png)

GitHub user names: `nabeel` / `Nabeel Wagle` = Nabeel Wagle; `Thomasliu04` / `Jiayu Liu` = LIU Jiayu;
`tguaf` = GU Tianyang; `UMJISHEN` = JI Guangning.

| Member | Area | Main contributions |
|---|---|---|
| Nabeel Wagle | Core runtime and integration | LLM client, agent loop, message bus, CLI, Gradio UI, bidding and plan approval, team import, run log and metrics, file-delete guards, workspace guard |
| LIU Jiayu | Orchestration and HITL | LLM routing, HITL approval policy, negotiation, parallel waves, retry and re-plan, file hand-off between agents, `copy_files`, `git_tag`/`git_pull`, in-class fixes #10–#12 |
| JI Guangning | Tools and sandbox | Web search and fetch, file tools, git tools with workspace isolation, Python and pytest execution in bounded sandboxes (Docker and local) |
| GU Tianyang | Memory and evaluation | Memory evolution (TF-IDF, usefulness, playbooks), evaluation harness, development set, `eval-test-cases` and the final metrics |

The dated log of design decisions is in [contribution_log.md](contribution_log.md).

---

## 7. How to reproduce

```bash
cd multi-agent-platform
.venv/bin/mas import-team "path/to/scenario_folder" --name lab   # create the team from the role file
./start.sh ui lab                                                 # post the tasks in order, answer the agents
.venv/bin/mas --team lab metrics                                  # completion rate, execution time, memory
.venv/bin/mas --team lab export                                   # transcript, outputs, memory and metrics for grading
.venv/bin/mas eval-test-cases ../test_cases                       # automated harness with output checks
./start.sh test                                                   # unit tests (offline)
```
