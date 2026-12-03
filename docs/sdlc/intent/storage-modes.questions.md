# Questions — storage-modes
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. В режимите с база (2, 3): какво от горещото състояние, което hooks четат при всяко извикване (state.json, session.json, decision.json, consent.jsonl, handoff.md), влиза в базата?
asked: 2026-12-02T09:46:43Z · stage: intent
A. Всичко влиза в локалната SQLite; hooks я четат със stdlib sqlite3, нищо от състоянието не остава като файл (recommended)
B. Горещото състояние остава файлове под .ai/local/ (git-ignored); в базата влизат записите: logs, reports/task.md, journal, questions, intent, plans
C. Като A, но consent.jsonl (доказателството за съгласие) остава append-only файл
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:03:57Z

## Q2. Коя база за споделения режим (3)?
asked: 2026-12-02T09:46:43Z · stage: intent
A. PostgreSQL като отдалечено копие: локалната SQLite остава работното копие, state.py синхронизира записите през съществуващия outbox; psycopg е незадължителна зависимост само за sync, hooks никога не стигат до мрежата (recommended)
B. libSQL/Turso (съвместим със SQLite, през HTTP със stdlib urllib, без зависимост)
C. PostgreSQL през psql CLI като subprocess (без Python зависимост)
D. PostgreSQL директно за всичко, включително hooks
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:03:57Z

## Q3. Plans и intent в режимите с база?
asked: 2026-12-02T09:46:43Z · stage: intent
A. specs, constitution, policies, rules, .ai/project остават файлове винаги; plans, intent и въпросите влизат в базата, а state.py export ги дава като .md за четене (recommended)
B. plans и intent остават файлове (хората ги редактират); в базата влиза само записът по време на работа
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-02T10:03:57Z

## Q4. Кой избира режим, който споделя (1.3 файлове пълно, 3 отдалечена база)?
asked: 2026-12-02T09:46:43Z · stage: intent
A. Диалогът на /rr-setup избира локалните режими (1.1, 1.2, 2); споделящите режими минават само през командата на човека в неговия терминал, както --share git днес (recommended)
B. Диалогът може да избере всеки режим (behaviour 2, STRONG review)
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-02T10:03:57Z

## Q5. Превключване на режим в проект, който вече има записи?
asked: 2026-12-02T10:03:57Z · stage: intent
A. state.py storage migrate --to <mode>: dry-run първо, backup, идемпотентно, при прекъсване продължава от където е спряло; старите файлове се трият само след успешна проверка (recommended)
B. Новият режим важи само за нови записи; старите остават където са
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:08:16Z

## Q6. Къде стои адресът (DSN) и паролата на отдалечената база?
asked: 2026-12-02T10:03:57Z · stage: intent
A. В env променлива RISKRAILS_DB_URL или в .ai/local/storage.json (git-ignored, права 0600); никога в git и никога в контекста на модела (recommended)
B. Само в env променлива
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:08:16Z

## Q7. F2: Какъв режим получава нов проект по подразбиране?
asked: 2026-12-02T10:29:37Z · stage: intent
A. Днешният (като 1.2: знанието и въпросите в git, записът локален) — нищо не се променя (recommended)
B. files-local (1.1) — и въпросите по теми излизат от git
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:34:04Z

## Q8. F9: В db-shared кога се изпраща записът към Postgres?
asked: 2026-12-02T10:29:37Z · stage: intent
A. Автоматично при close — изборът на db-shared е постоянното съгласие и описанието на опцията го казва (recommended)
B. Само когато човекът пусне state.py storage sync
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-02T10:34:04Z
