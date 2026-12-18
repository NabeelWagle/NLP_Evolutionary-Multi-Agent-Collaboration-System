# Second audit of the ARIN5202 reports (18 Dec 2026)

Documents audited: `ARIN5202_report_restructured18Dec.pdf` / `ARIN5202_Test_Results_Report_main.tex`, `ARIN5202_System_Architecture18Dec.pdf` / `ARIN5202_System_Architecture_main.tex`, evaluation log (§7 corrections).
Checked against: the code in `multi-agent-platform/src`, every `runs.jsonl` / `messages.jsonl` / `memory.jsonl` under `runtime/teams/`, the checkpoints, `experiments/results_baseline/`, `docs/performance_report.md` and the git history.

Chat shorthand:
- T9 = `chat_160c…`
- NT1 = `chat_9f7c…`
- NT2 = `chat_e8eb…`
- SW = `chat_56d2…`
- FD = `chat_9e9a…`
- FDpm = `chat_1b7f…`
- N0 = `chat_c9ec…`
- N1 = `chat_b641…`

## Pass 1: previous findings

| Finding | Old verdict | New status | Evidence |
|---|---|---|---|
| R4 totals kept first attempt only for Software T2 | CONTRADICTED | **FIXED** | "On first attempts 5 of 7 goals and 24 of 35 sub-tasks completed (GCR 71%, SCR 69%)". Sub-tasks 5+4+2+1+6+1+5 = 24; 5+4+7+1+6+7+5 = 35. Goals: SW T2 and Fund T1 (`run_eec499ee`, `success:false`) failed |
| All R4 runs on the final code | CONTRADICTED | **FIXED** | "two of the three fixes … committed at 15:44 … came after the final-test run and the first two Newsroom attempts". Commits 8b47abd/cae0212 at 15:44:30; T9 14:52, N0 15:14, N1 15:19 |
| November per-task time comparison | CONTRADICTED | **FIXED** (comparison removed) | "We do not compare single tasks with November". The reason given for this is wrong; see Pass 2 |
| R3 includes own scenarios | CONTRADICTED | **FIXED** | Tab. 1: "28 HITL runs of the test-set teams and our own scenarios". Tab. 2 caption and Sec. 3 say the same |
| Abstract "51 recalls" | CONTRADICTED | **FIXED** | "100 lesson uses in the Software chat". Σuses = 39+3+38+20 = 100 |
| Usefulness "usually" (m+1)/(m+2) | CONTRADICTED | **FIXED** | "this was the case for 27 of the 53 lessons used in R4". Recount: 27/53 |
| Software re-run "two approvals" | CONTRADICTED | **FIXED** | "five approvals (one HTML file, four deletions of test data)". SW `messages.jsonl`: approved 22:32 (HTML), 22:33, 22:34, 22:35, 22:46 |
| Env-var lesson attributed to the failures; paraphrased quotes | CONTRADICTED | **FIXED** | The quotes were removed. "it wrote lessons to reset or isolate the test database": those lessons have `run_id: run_728fc05d`, `success:false` |
| "Human approves every plan" | CONTRADICTED | **FIXED** in text | Report Sec. 2: "a denied plan is re-planned once and then runs without a second approval or new bidding". Arch. Sec. 3 and Sec. 5 "Permission" say the same, plus limitation (8). Matches `controller.py` `run_goal`: the denial branch calls `planner.plan()` with no `approve()` or `negotiate()`. Fig. 1 still labels the stage "human signs off the plan" (minor) |
| Architecture: s_i < 0.05 dropped | CONTRADICTED | **FIXED** | "Lessons with c_i < 0.05 are dropped before scoring" (`retrieval.py:55`) |
| "Every agent bids" | CONTRADICTED | **PARTLY FIXED** | Report text: "(the coordinator only on those the planner gave it)" (`planner.py:127-132`). Fig. 1 in both documents still says "Bid: every agent scores 0–10" |
| "Each agent has … 16 tools" | CONTRADICTED | **FIXED** | "the platform has 16 tools, of which each agent gets 11–15". `configs/teams/*.yaml`: 11, 12 or 15 tools per agent |
| SCR = "final plan" | CONTRADICTED | **FIXED** | "goal g created S_g sub-tasks during the run (including retried ones and those added by a re-plan)… a successful goal can have O_g < S_g". Matches `controller.py` (`subtasks_total: len(subtasks)`) |
| "85% or more on final code" | CONTRADICTED | **FIXED** | Removed. Now 69% (24/35) |
| Architecture: changes "each with unit tests" | CONTRADICTED | **FIXED** | "the last three have unit tests". No hkchat test; tests exist for search, delegate and paging |
| R1 5/6, 27/30 | NOT CHECKABLE | **NOW CORRECTLY LABELLED AS UNVERIFIED** | Appendix: "R1–R3 numbers … are taken from the November performance report … their raw logs … are not all in the repository" |
| R3 aggregates (739/500, 676, 8.5%, 89, 1.2 M) | NOT CHECKABLE | **NOW CORRECTLY LABELLED AS UNVERIFIED** | Same appendix sentence. They match `performance_report.md:105-112` |
| Harness 14/18, 19/19 | NOT CHECKABLE | **NOW CORRECTLY LABELLED AS UNVERIFIED** | Same appendix sentence. `evaluation/results/` is still empty |
| 145 lessons / 324 reuses | NOT CHECKABLE | **FIXED / LABELLED** | "The November performance report records 145 lessons … 8 of them from failures". 324 was removed |
| November reviewer lesson | NOT CHECKABLE | **NOW CORRECTLY LABELLED AS UNVERIFIED** | "The November report describes the same pattern in a Course Design run". `performance_report.md:242` "In the first Course Design run, the reviewer…" |
| dev 29 / QA 19 recalls | NOT CHECKABLE | **NOW CORRECTLY LABELLED AS UNVERIFIED** | "(the evaluation log records 29 and 19 uses at that point; memory keeps only cumulative counts)". Lesson counts 10/4 and 7/4 are verified by `run_id` |
| QA lessons "4–5 times in the re-run" | NOT CHECKABLE | **FIXED** | "used 3–5 times each by the end of the chat". Cumulative uses of the database lessons: 5, 4, 3 |
| Fund "recalled 1–4 Task 1 lessons in Task 2" | NOT CHECKABLE | **FIXED** | "each agent's Task 1 lessons were used 1–4 times by the end of Task 2". Task 1 lessons' uses: FM 2, mkt 1, research 1, risk 2+1+1 = 4 |
| Clarifying question 21 s vs 3 s | NOT CHECKABLE | **FIXED** (removed) | No longer in the report |
| "~3 min per drop"; "largely retries and longer plans" | NOT CHECKABLE | **FIXED** (removed) | Replaced by "about 1.8 times as many LLM calls (159 against 89)"; see Pass 2 |
| T9 revision "all fixed"; NT1 revision "quotes verified" | NOT CHECKABLE | **NOT FIXED** | Tab. 3 still states both as facts. The eval log records independent post-revision checks only for the Software revisions |
| Newsroom T2 review findings | NOT CHECKABLE | **NOT FIXED** (unchanged) | Still rests on the eval log; the papers aren't in the repo. Acceptable if read as the reviewer's finding |
| Human checks "improved" deliveries; "every denial … changed the outcome" | NOT CHECKABLE | **FIXED** | "though we did not measure the effect separately"; now "The denials and revisions produced four agents instead of one, …" |
| "Seams, not reasoning" | NOT CHECKABLE | **NOT FIXED** (interpretation) | Unchanged; there is still no classification data behind it |

## Pass 2: new issues

| Claim | Where | Verdict | Evidence | Note |
|---|---|---|---|---|
| November protocols: "human-in-the-loop on 20 Nov, harness on 22 Nov" | Report Sec. 5 "Web search and the service" | **CONTRADICTED** | The 22 Nov runs in `runtime/teams/{software,newsroom,fund}/logs/runs.jsonl` have `human_wait_s` 43–121 s. On 22 Nov `messages.jsonl` holds free-text human answers: software 2, newsroom 3, fund 2 (e.g. "1. We have 5 rooms: Harbour…") | These are UI runs with a human, not harness runs. The harness also ran that day, but its results are separate. Dropping the comparison is fine; the stated reason is wrong. |
| Fig. 4 commits per author: nabeel 19, Thomasliu04 12, Jiayu Liu 10, tguaf 9, UMJISHEN 2 (`git shortlog -sn --remotes=origin --no-merges`) | Report Fig. 4, p. 8 | **CONTRADICTED** | The same command on the local remote-tracking refs gives 28 / 23 / 14 / 10 / 3. No cut-off date reproduces the figure (`--until=2026-12-10` gives 22/12/10/9/2; `--until=2026-12-01` gives 19/9/9/7/2) | The screenshot is out of date, and its caption gives no date. A fresh fetch failed (no credentials), so GitHub may now have even more commits. The figure also splits LIU Jiayu over two names (12+10). |
| Fig. 3 label "1083" for Final test 9 | Report Fig. 3 | **CONTRADICTED** (trivial) | 688.45 + 393.66 = 1082.1 s (eval log 1082). The label adds rounded parts: 650 + 39 + 394 | — |
| Fig. 1 "Bid: every agent scores 0–10"; "Approve: human signs off the plan" | Report Fig. 1; Architecture Fig. 1 | **CONTRADICTED** (minor) | `planner.py:127-132`; `controller.py` denial branch | The text is now correct; only the figure labels are left. |
| T9 revision "all fixed"; NT1 revision "quotes verified" | Tab. 3 Revision column | NOT CHECKABLE | No independent post-revision review in the eval log for these two | Carried over from Pass 1. |
| "the human added such a check to four plans" | Sec. 6 | NOT CHECKABLE | Check-related denials or answers: T9 14:53, NT1 15:55, FD 21:58 and 22:04, SW 22:31, NT2 answer 21:39. The count depends on what counts as a "check" | Minor. |
| Newsroom T1 first attempt counted as a completed goal | Tab. 3, Sec. 4 | SUPPORTED (as logged), with a caveat | N0 `t_185cc874`: `success:true`, 1/1, 180.13 s. Its only result (15:17:50): "I've presented the three options above", and no options message exists in the chat | The report discloses this. By its own review this attempt delivered nothing, so a review-based count would be 4/7. |
| First-attempt totals 5/7, 24/35, 4889 s | Tab. 3 total; Fig. 2; abstract | SUPPORTED | 688.45 + 511.39 + 525.89 + 180.13 + 996.78 + 1285.90 + 700.08 = 4888.62 | — |
| Tab. 2 R4 column: 698/688, agent 640, wait 8.4%, 159 calls, 2.3 M tokens | Tab. 2 | SUPPORTED | Mean 4888.6/7 = 698.4. Median of {180, 511, 526, 688, 700, 997, 1286} = 688. Agent 4479.7/7 = 640.0. Wait 408.9/4888.6 = 8.36%. Calls (58+156+340+8+358+60+131)/7 = 158.7. Tokens 15.88 M/7 = 2.27 M | — |
| "about 1.8 times as many LLM calls (159 against 89)" | Sec. 5 | SUPPORTED | 158.7/88.5 = 1.79 | The R3 figure comes from `performance_report.md`, as labelled. |
| Newsroom T1 rows: 180 (158); attempt 2 not logged; attempt 3 468 (453) | Tab. 3 | SUPPORTED | N0 `runs.jsonl` 180.13/158.0. N1 has no runs line; fact-checker asked for the memo at 15:32:07 and hit "Step limit (40)" at 15:40:45. NT1 `t_91a5090f` 467.87/452.72 | — |
| Fund T1 1/7, 1286 (1254), four drops, failure reported | Tab. 3; Sec. 5 | SUPPORTED | FDpm `run_eec499ee` 1285.9/1253.57, 1/7. Four fund_manager "FAILED: LLMError … Server disconnected" results (16:20–16:31), then 16:32 "Only the research phase succeeded…" | — |
| Fund T1 re-run 285 (247) in a new chat; Fund T2 after the re-run | Tab. 3 | SUPPORTED | FD `run_1a98eea9` 284.67/246.8, then `run_3db710bb` in the same chat | — |
| Revisions "4 asked, 4 completed"; Software T1 revision "logged 3/6 but successful" | Tab. 3 | SUPPORTED | `run_469fd55b` 3/3, `run_ab89c3a0` 3/6, `run_74647330` 4/4, `run_2beff4f3` 3/3; all `success:true` | — |
| The two first-attempt failures came from the service and from step limits | Abstract, Sec. 4, Conclusion | SUPPORTED | FDpm LLMError results. SW T2 checkpoint `run_728fc05d`: dev and QA tasks at 40 steps, release never attempted | — |
| Search medians 12.5 s (n = 319) and 0.9 s (n = 351, 90% under 2.7 s) | Sec. 5 | SUPPORTED | `tool_finished` events for `web_search`: baseline median 12.549 s, n = 319. R4 chats median 0.924 s, p90 2.682 s, n = 351 | "60 searches → about 12 minutes" is arithmetic only (60 × 12.5 s = 12.5 min); no such sub-task was located. |
| HITL counts: 16 questions (5 automatic), 20 approvals (9 plans, 11 deletes), 5 denials; re-run 2 denials and 5 approvals | Sec. 6 | SUPPORTED | `messages.jsonl` for T9, NT1, NT2, FD and SW before 22:30: questions 2+2+4+4+4 = 16, of which 5 are "What should I change in the plan?". Approvals 2+1+1+2+14 = 20. Denials 5. After 22:30: denied 22:31 and 22:42; approved ×5 | — |
| New failure mode and limitation (8): a re-made plan runs without a second approval or new bidding | Tab. 4; Arch. Sec. 3, 5 and 11 | SUPPORTED | `controller.py` `run_goal`: after a denial, `plan = self.planner.plan(...)` and no `approve()` or `negotiate()` follows. Logs: T9 and FD denials have no second plan request | — |
| Memory: 100 uses (51 helped); 27 of 53; k = 1 throughout; database lessons 3–5 uses; Fund 1–4 | Sec. 7 | SUPPORTED | `memory.jsonl` sums; the maximum `seen` is 1 in every R4 chat | — |
| "each agent gets 11–15" tools | Sec. 2 | SUPPORTED | `configs/teams/*.yaml` per-agent tool lists | — |
| Fig. 2 R4 and automated bars (5/7, 24/35; 7/7, 25/25) | Fig. 2 | SUPPORTED | As above; `results_baseline` 3+5+3+5+4+4+1 = 25 | The other bars come from `performance_report.md`, as labelled. |
| November reviewer example is from a Course Design run | Sec. 7 | SUPPORTED (as a citation) | `docs/performance_report.md:242` | — |

## The 5 most important remaining problems

None of the remaining problems are significant. Every 17 Dec number now reproduces from the logs, the code descriptions now match the code, and the unverifiable November numbers are labelled as coming from the November report. What a grader could still notice:

1. **The commits-per-author figure (Fig. 4) is out of date.** It shows 19/12/10/9/2, while the repository history gives 28/23/14/10/3. It also splits LIU Jiayu across two names. Re-run the command after a fetch and add the date to the caption, or merge the two names.
2. **The wrong reason for dropping the November comparison.** The 22 Nov runs were human-in-the-loop UI runs (human waits of 43–121 s, typed answers), not harness runs. Change the sentence to something like "the November runs of each task differ (20 and 22 Nov) and the trend depends on which is taken".
3. **Revision outcomes stated as verified with no recorded check.** "All fixed" (T9) and "quotes verified" (NT1) have no recorded independent check. Mark them as the team's or the fact-checker's claim, or note that they weren't independently re-checked.
4. **Newsroom T1's first attempt counts as complete.** The report's own review says it delivered nothing. This is disclosed in the text, but the total row and the abstract still say 5/7. A footnote on the total ("4/7 if Newsroom T1's empty first delivery is counted as failed") would pre-empt the objection.
5. **Small leftovers.** Fig. 1 in both documents still labels "every agent scores 0–10" and "human signs off the plan". Fig. 3's Final test label says 1083 where the logs give 1082 s.
