# Memory on and off: results (19 December 2026)

Rules: [memory_onoff_protocol.md](memory_onoff_protocol.md). Raw numbers: [memory_onoff.json](memory_onoff.json).

These runs came after the final runs (9/10 and 5/6) and do not change them. They use a trial version of the
final code with one change: the planner also reads the coordinator's lessons (up to three pieces of human feedback on
earlier plans first, then the best matches, five in all).

## First plans (60, judged without knowing memory on or off)

Good plan: somebody other than the author checks the final file, and a step applies what a check finds.

| Task | Memory | Plan-feedback lessons per plan | Final file checked | Findings applied | Both |
|---|---|---|---|---|---|
| t01_equipment_lending | off | 0 | 3/3 | 0/3 | 0/3 |
| t01_equipment_lending | on | 0 | 2/3 | 1/3 | 0/3 |
| t02_reimbursement_claims | off | 0 | 2/3 | 1/3 | 0/3 |
| t02_reimbursement_claims | on | 0 | 3/3 | 0/3 | 0/3 |
| t03_campus_accessibility | off | 0 | 1/3 | 1/3 | 0/3 |
| t03_campus_accessibility | on | 2 | 3/3 | 2/3 | 2/3 |
| t04_hall_housing_fact_check | off | 0 | 1/3 | 0/3 | 0/3 |
| t04_hall_housing_fact_check | on | 2 | 3/3 | 3/3 | 3/3 |
| t05_portfolio_adjustment | off | 0 | 0/3 | 0/3 | 0/3 |
| t05_portfolio_adjustment | on | 3 | 3/3 | 3/3 | 3/3 |
| t06_retirement_withdrawals | off | 0 | 0/3 | 0/3 | 0/3 |
| t06_retirement_withdrawals | on | 3 | 2/3 | 3/3 | 2/3 |
| t07_workshop_registration | off | 0 | 3/3 | 0/3 | 0/3 |
| t07_workshop_registration | on | 0 | 3/3 | 0/3 | 0/3 |
| t08_lost_and_found | off | 0 | 2/3 | 1/3 | 0/3 |
| t08_lost_and_found | on | 0 | 3/3 | 0/3 | 0/3 |
| t09_reusable_cups_fact_check | off | 0 | 1/3 | 2/3 | 1/3 |
| t09_reusable_cups_fact_check | on | 1 | 3/3 | 3/3 | 3/3 |
| t10_clinic_cost_briefing | off | 0 | 0/3 | 2/3 | 0/3 |
| t10_clinic_cost_briefing | on | 2 | 3/3 | 3/3 | 3/3 |
| **all** | on | | 28/30 | 18/30 | 16/30 |
| **all** | off | | 13/30 | 7/30 | 1/30 |

## Full runs (16)

| Task | Memory | Run | Correct | Sub-tasks | Step-limit stops | Retries | Agent min | LLM calls | Lessons recalled | Note |
|---|---|---|---|---|---|---|---|---|---|---|
| t01_equipment_lending | off | 1 | correct | 4/4 | 1 | 2 | 13.0 | 120 | 0 |  |
| t01_equipment_lending | off | 2 | correct | 4/4 | 2 | 2 | 26.1 | 248 | 0 |  |
| t01_equipment_lending | on | 1 | correct | 4/4 | 0 | 0 | 15.5 | 163 | 20 |  |
| t01_equipment_lending | on | 2 | correct | 4/4 | 1 | 1 | 16.0 | 167 | 26 |  |
| t02_reimbursement_claims | off | 1 | correct | 4/4 | 1 | 1 | 8.9 | 139 | 0 |  |
| t02_reimbursement_claims | off | 2 | correct | 4/4 | 4 | 3 | 23.0 | 436 | 0 | app never shows that members are mock, README does |
| t02_reimbursement_claims | on | 1 | correct | 6/6 | 2 | 2 | 20.2 | 305 | 44 |  |
| t02_reimbursement_claims | on | 2 | correct | 5/5 | 1 | 1 | 21.6 | 258 | 33 |  |
| t05_portfolio_adjustment | off | 1 | partial | 4/4 | 1 | 1 | 19.2 | 169 | 0 | three options instead of the two asked for; says the current portfolio cannot fund tuition under stress (it can, by selling) |
| t05_portfolio_adjustment | off | 2 | correct | 4/4 | 1 | 1 | 18.9 | 206 | 0 |  |
| t05_portfolio_adjustment | on | 1 | correct | 6/6 | 2 | 2 | 42.7 | 481 | 60 |  |
| t05_portfolio_adjustment | on | 2 | correct | 6/6 | 1 | 1 | 37.3 | 407 | 60 |  |
| t07_workshop_registration | off | 1 | correct | 4/4 | 4 | 1 | 27.8 | 544 | 0 | mock label only at first start and in README |
| t07_workshop_registration | off | 2 | correct | 5/5 | 2 | 2 | 13.1 | 289 | 0 |  |
| t07_workshop_registration | on | 1 | correct | 4/8 (re-planned) | 2 | 1 | 27.8 | 447 | 46 | app correct; separate QA sign-off and release packaging not finished (final answer says so) |
| t07_workshop_registration | on | 2 | correct | 4/4 | 0 | 0 | 14.1 | 123 | 21 |  |
| **total** | on | | 8/8 | | 9 | 8 | 195 | 2351 | 310 | |
| **total** | off | | 7/8 | | 16 | 13 | 150 | 2151 | 0 | |

Mock labels in the four Test 1 deliveries: memory off, run 1: banner and menu title every time, and README; memory off, run 2: README and manager item list; member list does not; memory on, run 1: README only; app never says mock; memory on, run 2: README and message on first start.

## Limits

- Two runs per task and setting; no significance test.
- Lessons learned in the same task were removed before each run, so Test 1 did not get the earlier correction about mock labels.
- The answer of one Test 7 delivery showed its sub-task count, so its check was not fully blind.
- Every plan was approved automatically and no correction was sent.
