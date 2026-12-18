# Memory evidence

Lessons placed in agents' prompts during each run, and where they were learned (memory scope: role, shared across teams and chats).

| # | Team | Run goal | OK | Lessons recalled | from other tasks | from failures | from human feedback | learned in |
|---|---|---|---|---|---|---|---|---|
| 1 | newsroom | We want to produce a news report on “AI on HKUST University Campuses”  | yes | 5 | 0 | 3 | 1 | this chat |
| 2 | newsroom | Fix the length: the web article is about 1,130 words and the newslette | no | 1 | 0 | 1 | 1 | this chat |
| 3 | newsroom | Please investigate the following claim: "AI-writing detectors can reli | no | 35 | 0 | 22 | 9 | this chat |
| 4 | newsroom | This is wrong: your summary describes the Task 1 article, and the AI-d | yes | 34 | 0 | 20 | 8 | this chat |
| 5 | t09_reusable_cups_fact_check | Our campus newsroom is considering this headline: “Switching to a reus | yes | 36 | 36 | 16 | 4 | newsroom (25), t09_reusable_cups_fact_check (11) |
| 6 | t03_campus_accessibility | We want a news report for students, staff, and campus visitors on whet | yes | 23 | 23 | 9 | 5 | newsroom (12), t03_campus_accessibility (1), t09_reusable_cups_fact_check (10) |
| 7 | t04_hall_housing_fact_check | A reader asks our campus newsroom to check this claim: “The university | yes | 29 | 29 | 7 | 4 | newsroom (13), t03_campus_accessibility (5), t04_hall_housing_fact_check (2), t09_reusable_cups_fact_check (9) |
| 8 | t10_clinic_cost_briefing | Prepare a briefing for new students on what a visit to the on-campus h | yes | 30 | 30 | 7 | 4 | newsroom (10), t03_campus_accessibility (4), t04_hall_housing_fact_check (5), t09_reusable_cups_fact_check (8), t10_clinic_cost_briefing (3) |
| 9 | software | Our team currently manages meeting rooms using a shared spreadsheet. W | no | 18 | 0 | 11 | 0 | this chat |
| 10 | software | Keep it without login, as agreed. Don't show other people's email addr | yes | 17 | 0 | 13 | 4 | this chat |
| 11 | software | Extend the meeting room booking system with an interactive dashboard f | yes | 22 | 0 | 13 | 3 | this chat |
| 12 | t01_equipment_lending | Our student society lends about 30 items of equipment, such as cameras | yes | 58 | 58 | 28 | 5 | software (41), t01_equipment_lending (17) |
| 13 | t01_equipment_lending | The task asks for clearly labelled mock items, but nothing a member se | no | 26 | 26 | 8 | 0 | t01_equipment_lending (26) |
| 14 | t02_reimbursement_claims | Our student society reimburses small member expenses through chat mess | yes | 43 | 43 | 23 | 0 | software (13), t01_equipment_lending (19), t02_reimbursement_claims (11) |
| 15 | t07_workshop_registration | Our student society runs small workshops and takes registrations throu | yes | 37 | 37 | 17 | 0 | software (2), t01_equipment_lending (17), t02_reimbursement_claims (15), t07_workshop_registration (3) |
| 16 | t08_lost_and_found | Our student society runs a lost-and-found through chat messages. Item  | yes | 18 | 18 | 8 | 0 | t01_equipment_lending (7), t02_reimbursement_claims (5), t07_workshop_registration (6) |
| 17 | fund | I am 25 years old, have HKD 1,000,000, and would like to invest in US  | yes | 5 | 0 | 3 | 3 | this chat |
| 18 | fund | The client introduction and the allocation memo still give figures you | yes | 16 | 0 | 6 | 6 | this chat |
| 19 | fund | Taking an end-of-2026 perspective, prepare an analytical presentation  | no | 43 | 0 | 13 | 7 | this chat |
| 20 | fund | The task is not finished: there are no HTML slides. Fix the required c | no | 33 | 0 | 18 | 8 | this chat |
| 21 | t05_portfolio_adjustment | I am 30 years old and have a simulated investment portfolio worth HKD  | yes | 43 | 43 | 17 | 12 | fund (35), t05_portfolio_adjustment (8) |
| 22 | t06_retirement_withdrawals | I am 58 years old and have a simulated investment portfolio worth HKD  | yes | 29 | 29 | 8 | 5 | fund (12), t05_portfolio_adjustment (14), t06_retirement_withdrawals (3) |

Runs with recalled lessons: 22; lessons recalled: 601, of which 372 were learned in an earlier task or chat.

## Shared memory per role

| Role | Lessons | from failures | from human feedback | Teams that wrote to it | Times used (helped) |
|---|---|---|---|---|---|
| chief_editor | 10 | 4 | 4 | 5 | 23 (23) |
| dev | 24 | 9 | 1 | 5 | 102 (70) |
| editor | 18 | 8 | 2 | 5 | 66 (41) |
| fact_checker | 21 | 4 | 2 | 5 | 81 (76) |
| fund_manager | 12 | 5 | 5 | 3 | 30 (28) |
| lead | 5 | 1 | 1 | 4 | 6 (6) |
| marketing | 9 | 4 | 2 | 3 | 24 (15) |
| qa | 21 | 9 | 1 | 5 | 83 (54) |
| release | 13 | 6 | 1 | 5 | 48 (31) |
| reporter | 10 | 2 | 2 | 5 | 23 (23) |
| research | 12 | 5 | 2 | 3 | 28 (10) |
| risk | 22 | 6 | 2 | 3 | 87 (67) |
