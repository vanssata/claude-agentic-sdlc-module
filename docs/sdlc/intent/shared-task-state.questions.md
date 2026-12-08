# Questions — shared-task-state
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. Workers for shared-task-state? Up to 4 parallel light-model workers (BALANCED writes code, FAST reads) do the work; every decision stays with this session.
asked: 2026-12-08T16:38:05Z · stage: intent · by: choice ask
key: workers
A. Workers for the whole task
B. Current model for the whole task
C. Ask me at every stage
D. Workers for the whole task, and make it this project's default
X. Other — answer as `X: <text>`
[Answer]: B — by unknown via prose at 2026-12-08T18:06:05Z

## Q2. Deep research before the intent of shared-task-state? Up to 4 parallel FAST readers; this session writes the conclusions.
asked: 2026-12-08T16:38:05Z · stage: intent · by: choice ask
key: research.intent
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: B — by unknown via prose at 2026-12-08T18:06:05Z

## Q3. Какво от горещото състояние пътува до Postgres, за да продължи текущата задача на друга машина?
asked: 2026-12-08T16:38:19Z · stage: intent
context: storage-modes.md Design 1: hot state е 'DB, never synced'; ред 145: 'consent must never travel'.
A. state.json, decision.json и handoff.md; session.json и consent.jsonl остават локални (recommended)
B. Всичко горещо, включително consent.jsonl (хеш веригата пътува с него)
C. Само handoff.md: другата машина започва задачата отначало, но с бележките
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q4. Кой е потребителят на споделеното състояние?
asked: 2026-12-08T16:38:19Z · stage: intent
A. Един човек, който сменя своя машина и облачни сесии (Claude Code on the web, CI) (recommended)
B. Екип: задачата минава от човек на човек
C. И двете
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q5. Две копия (clones) на една задача едновременно?
asked: 2026-12-08T16:38:19Z · stage: intent
A. Наем (lease) в Postgres: една машина държи задачата; друга я поема само с изрична команда take-over, старата спира (recommended)
B. Последният запис печели
C. Другите машини само четат, не пишат
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q6. Кога state.py качва текущата задача?
asked: 2026-12-08T16:38:19Z · stage: intent
context: Ограничение от storage-modes: hooks са stdlib-only, без мрежа.
A. При всеки преход на state.py (step, handoff, questions) и при Stop; hooks никога не стигат до мрежата (recommended)
B. Само при handoff
C. Само с ръчно state.py storage sync
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q7. Одобрения (consent), дадени на машина A, важат ли на машина B?
asked: 2026-12-08T16:38:19Z · stage: intent
context: Ако B: behaviour 2, променя пътя на одобрение (CLAUDE.md).
A. Не: всяка машина иска свое одобрение за гейтовете; пътува само фактът, че е одобрено, за четене (recommended)
B. Да: ledger-ът пътува и одобрението важи навсякъде
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q8. Как нова облачна сесия взима задачата?
asked: 2026-12-08T16:38:19Z · stage: intent
A. state.py storage resume --task <id>, пуснат от човека или от SessionStart hook на облачната среда; RISKRAILS_DB_URL от средата (recommended)
B. Автоматично при първото извикване на state.py, ако в Postgres има задача на този проект
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q9. Как облачна сесия без терминал минава човешките проверки (storage set, take-over)?
asked: 2026-12-08T16:38:19Z · stage: intent
context: AI_UNATTENDED се чете на 6 места: hooks/guard/{runtime_budget,dialog,paths}.py, rr_update/gate.py, rr_state/fs.py, rr-setup/setup.py.
A. През диалога (dialog.json), а AI_UNATTENDED само за launcher без човек; първо една обща функция ai_unattended() с тест за копията (recommended)
B. Облачната сесия винаги се води AI_UNATTENDED
X. Other — answer as `X: <text>`
[Answer]: A — by unknown via prose at 2026-12-08T18:06:05Z

## Q10. Deep research before the spec of shared-task-state? Up to 4 parallel FAST readers; this session writes the conclusions.
asked: 2026-12-08T18:06:05Z · stage: intent · by: choice ask
key: research.spec
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: B — by unknown via prose at 2026-12-08T18:06:08Z
