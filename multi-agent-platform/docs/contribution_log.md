# Contribution Log

Team change log for design decisions, experiments, and milestone work.

| Member | Area |
|---|---|
| Nabeel Wagle | Core runtime (LLM client, agent loop, bus, CLI, integration) |
| LIU Jiayu | Orchestration and human-in-the-loop |
| JI Guangning | Tools and sandbox isolation |
| GU Tianyang | Memory/evolution and evaluation harness |

## Log
| Date | Member | What | Why |
|---|---|---|---|
| 2026-11-07 | Nabeel Wagle | Base framework: core schemas, bus, LLM client (HKGAI/DeepSeek), agent loop, baseline modules, CLI | Give every member a running system to extend |
| 2026-11-08 | LIU Jiayu | Routing, HITL policy, negotiation, parallel waves, retry/re-plan | Orchestration slice |
| 2026-11-10 | JI Guangning | Web search/fetch, git, file tools, Docker sandbox, execution tests | Tools and isolation slice |
| 2026-11-11 | GU Tianyang | Memory evolution (TF-IDF, usefulness, playbooks) and eval harness | Memory and evaluation slice |
| 2026-11-12 | GU Tianyang | Development evaluation set; memory and evaluation docs | Practice tasks for the harness |
| 2026-11-12 | Nabeel Wagle | 2.1 collaboration (chat memory, bidding, clarification, plan approval) + Gradio UI | Spec 2.1 and a usable interface |
| 2026-11-13 | Nabeel Wagle | Delete guards (emptying files, deletes from code), short answers, larger token limits | Live tests showed silent deletes and cut-off JSON from the reasoning model |
| 2026-11-13 | Nabeel Wagle | Local backend by default (Docker optional), new UI | Team asked to run without Docker |
| 2026-11-15 | Nabeel Wagle | Mid Test teams, team picker, share_file, workspace guard, export | Mid test set released; isolation without Docker |
| 2026-11-16 | Nabeel Wagle | Team import from role files, run log + scenario metrics, reset; coordinator asks when invited | Final test set may have new roles; spec section 3 metrics for test runs |
| 2026-11-16 | Nabeel Wagle | Architecture document, evaluation protocol, interfaces updated | Final deliverable documents |
| 2026-11-16 | LIU Jiayu | share_file and dependency hand-off keep folder paths in the inbox | Software-team test: same-name files overwrote each other and project layout was lost |
| 2026-11-16 | LIU Jiayu | copy_files tool; git_commit hints when the work is still in inbox/ | Release manager could not commit the project the developer shared |
| 2026-11-16 | LIU Jiayu | git_tag, git_pull, tag support in git_push | Release manager needs versions and must be able to sync before pushing |
| 2026-11-19 | Nabeel Wagle | Step-budget warning and progress note; retry continues instead of restarting | Newsroom test: fact_checker and editor hit the 40-step limit and the retry redid all the work |
| 2026-11-19 | GU Tianyang | Search falls back DuckDuckGo → Bing → Wikipedia; only HKGAI/DeepSeek hosts accepted; plain-text format checks in file tools, sharing and export | Close the remaining spec gaps (2.3 search reliability, 2.4 formats, 2.6 LLM backbone) |
| 2026-11-20 | Nabeel Wagle | API outage shown clearly; save-early rule, stronger step warning, fallback progress note; every agent gets run_python | Full test run: course reviewer ran out of steps, an empty progress note, budget role without Python |
| 2026-11-20 | Nabeel Wagle | Human's answers reach every sub-task and the final answer; planner keeps a question asked before any steps | Second full test run: analytics lead said it had no context; course summary said no questions were asked |
| 2026-11-20 | Nabeel Wagle | HTML only when the human asks for it or approves it; PDF/Word/PPT/Excel stay blocked | Mid Test Fund Task 2 requires HTML slides; blocking HTML completely made it impossible |
| 2026-11-22 | GU Tianyang | `mas eval-test-cases`: runs the dev set and every scenario, aggregates goal/sub-task completion and execution time; first full results | Spec section 3: one command for the full test-set metrics |
| 2026-11-25 | Nabeel Wagle | In-class final test (Test 9) run live: 4/4 sub-tasks in 256 s | Final test set; found the missing-original-request and reviewer-edit gaps |
| 2026-12-05 | LIU Jiayu | Sub-tasks receive files from every upstream step, not only direct dependencies | Software-team test: release (after fix) would not get the code written in the build step |
| 2026-12-05 | LIU Jiayu | Every sub-task gets the human's original request verbatim | In-class test 9: the reporter could not see the mock materials (planner summary + chat cut to 600 chars) |
| 2026-12-05 | LIU Jiayu | A reviewer's edits to a teammate's file are handed back to the author's original | In-class test 9: the editor-in-chief fixed its inbox copy, the article itself never changed |
| 2026-12-05 | Nabeel Wagle | Test Results and Performance Report, commit-history screenshots | Final deliverables (spec section 4) |
| 2026-12-17 | LIU Jiayu | Connected the platform to the course's new HKGAI gateway (`test-new-api.hkchat.app`); host allow-list extended | TA announcement: the new key returned 401 on the old host |
| 2026-12-17 | LIU Jiayu | Evaluation tooling: memory ablation, output judge, isolation probe, statistics and report figures (`experiments/`) | Final deliverables: test results, failure modes, memory evolution |
| 2026-12-17 | LIU Jiayu | Ran every official task (mid-term set and final Test 9) on the final code as the human requester, and reviewed each delivery against the task and its sources (R4) | Spec section 3: completion rate, execution time, failure modes, memory evolution |
| 2026-12-17 | LIU Jiayu | Search: course SerpAPI first, per-process cache, a slow or failing backend skipped for 2 min | Automated re-run: searches took 12–13 s each under parallel load |
| 2026-12-17 | LIU Jiayu | `delegate` sends the files named in the task with it | Newsroom: the fact-checker was delegated a check without the reporter's memo and redid the research |
| 2026-12-17 | LIU Jiayu | `fetch_url` reads long pages in parts (`offset`) | Newsroom: agents retried with ever larger limits until the step limit |
| 2026-12-17 | LIU Jiayu | Re-ran the failed Software Task 2 in the same chat; completed and verified after one revision | Tests whether the team improves after a failure (memory evolution) |
| 2026-12-17 | LIU Jiayu | Evaluation log (`experiments/test_log_2026-12-17.md`), final Test Results and Performance Report, System Architecture Document updated to the final code | Final deliverables (spec section 4) |
| 2026-12-18 | Nabeel Wagle | A revised plan goes back to the human: bidding and approval for every version, at most three versions | R4: a plan changed after a denial ran without a second approval |
| 2026-12-18 | LIU Jiayu | Memory shared by role across teams and chats; lessons from the human's plan feedback and corrections; every recall shown with its origin; `experiments/memory_evidence.py` | R4: each new chat started empty and the human's corrections were not turned into lessons |
| 2026-12-19 | Nabeel Wagle | Ran the 10-task final evaluation dataset and the mid-term set on the updated model (R5) in the web UI under fixed rules; Final Test Results document; R5 parts of the report; imported teams get 60 steps | Final evaluation dataset and new model released by the course |
| 2026-12-19 | Nabeel Wagle | Trial with memory on and off: 60 first plans and 16 full runs, with a planner that reads the coordinator's lessons (`experiments/results/memory_onoff.md`) | There was no run without memory, so we could not say whether memory helps |
