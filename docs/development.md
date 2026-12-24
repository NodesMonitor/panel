# Локальная разработка NodeMonitor

Для работы над всеми компонентами создайте обычный каталог NodeMonitor и выполните в нём команды для тех репозиториев, которые нужны для задачи.

```sh
git clone https://github.com/NodesMonitor/panel.git panel
git clone https://github.com/NodesMonitor/frontend.git frontend
git clone https://github.com/NodesMonitor/backend.git backend
git clone https://github.com/NodesMonitor/monitoring.git monitoring
git clone https://github.com/NodesMonitor/agent.git agent
```

У каждого компонента собственная история Git. Сборка релиза и CI должны работать без соседних каталогов. Изменения одного компонента проверяйте из его каталога. Для каждого самостоятельного изменения делайте отдельный коммит, например `fix(heartbeat): ignore duplicate packets`.

## Что потребуется

- Для панели — Docker с Linux-контейнерами и Compose v2.
- Для интерфейса — Node.js, для управляющего API — Python, для мониторинга и агента — Go.
- Для проверки установки агента — изолированная виртуальная машина с Debian или Ubuntu и systemd.

Секреты храните локально. В `.env.example` допустимы только примеры без рабочих паролей, ключей и токенов.

## Проверка установщика в CI

При push и pull request в panel проверяются синтаксис установщиков и обе локальные конфигурации Compose. Для локального HTTP разрешена только публикация Nginx на 127.0.0.1. Проверка не запускает установку и не требует root.

Для сверки версий установите grpcio-tools==1.86.1 в отдельное окружение Python 3.13 и запустите из panel команду «python scripts/check-install.py». Она читает пять пар commit и SHA-256 из install.sh, загружает архивы GitHub и проверяет каждый из них. Файлы установщика из архивов не выполняются. Для Agent сверяются сгенерированные клиенты Go со снимком Monitoring, для Backend заново генерируются клиенты Python из Protobuf этого же снимка. Соседние репозитории и локальные секреты не нужны.

## Первая сквозная проверка

1. Проверить конфигурацию командой `docker compose config --quiet`. На чистой базе применить миграции обоих сервисов и проверить их готовность.
2. Через Nginx войти в панель, создать сервер и получить одноразовый токен.
3. На тестовой машине установить Agent и Helper. Сверить CPU, RAM и время работы ОС в браузере с показаниями хоста.
4. Остановить Agent при исправном Monitoring. Проверить переходы в Unstable и Offline по возрасту последнего свежего сигнала.
5. Запустить Agent. Убедиться, что первый свежий сигнал восстанавливает Online, а повторная доставка истории не создаёт дубликаты.

## Проверки с отдельным томом

Выполните из panel после [локальной сборки](../README.md) в Bash. Проект nmchecks должен быть свободен. Сервис db использует отдельный том, наружу порты не публикуются.

```bash
dc=(docker compose -p nmchecks -f docker-compose.yml -f compose.local.yml)
"${dc[@]}" up -d --wait db
"${dc[@]}" run --no-deps --rm -u 0 -v "$PWD/../backend:/src:ro" -w /src backend \
  sh -ec 'pip install -q -r requirements-test.txt && python -m pytest -q -p no:cacheprovider'
docker run --rm --network nmchecks_default -v "$PWD/secrets/monitoring:/run/secrets/monitoring:ro" \
  -v "$PWD/../monitoring:/src:ro" -w /src -e NM_TEST_DB=1 golang:1.27.4-alpine go test -v ./...
"${dc[@]}" down
```

## Браузерная проверка

Для проверки групп, поиска по IP, редактирования, закрепления и удаления используйте отдельный проект nmchecks. Сценарий работает с временными записями, имя которых содержит случайный суффикс. Из каталога panel выполните в Bash

```bash
LOCAL_HTTP_PORT=18080 HTTPS_PORT=18443 docker compose -p nmchecks -f docker-compose.yml -f compose.local.yml up -d --wait --build
docker run --rm --network container:nmchecks-nginx-1 -w /tmp \
  -v "$PWD/secrets/admin:/run/admin:ro" -v "$PWD/scripts/fleet-test.cjs:/tmp/fleet.cjs:ro" node:24-alpine \
  sh -ec 'apk add --no-cache chromium font-noto && npm install playwright-core@1.66.1 && node fleet.cjs'
docker compose -p nmchecks -f docker-compose.yml -f compose.local.yml down
```

Сценарий scripts/browser-test.cjs рассчитан на локальный сертификат, узел Debian-01 и изолированную тестовую панель. Chromium сверяет публичный ключ локального стенда. Для подключённой ноды запустите в Bash

```bash
docker run --rm --network nodemonitor_default -w /tmp \
  -v "$PWD/secrets/admin:/run/admin:ro" -v "$PWD/secrets/tls.crt:/tmp/local.crt:ro" \
  -v "$PWD/scripts/browser-test.cjs:/tmp/test.cjs:ro" node:24-alpine \
  sh -ec 'apk add --no-cache chromium font-noto && npm install playwright-core@1.66.1 && node test.cjs'
```

Для проверки локального HTTP-входа замените `--network nodemonitor_default` на `--network container:nodemonitor-nginx-1 -e LOCAL_HTTP=1`. Тогда Chromium откроет http://127.0.0.1:8080 в сетевом пространстве Nginx. Сценарий проверяет атрибуты cookie сессии, протокол WebSocket и появление измерений.

С Agent и Helper 0.2.0 добавьте `-e RESOURCES=1`. На тестовой ноде нужны сетевой интерфейс, локальная файловая система и блочное устройство. Сценарий проверяет запрос ресурсов при открытии карточки, их наличие в обеих темах на двух размерах экрана и прекращение запросов в мобильном списке. Дождитесь второй точки по дискам. Для сравнения с хостом используйте `cat /proc/loadavg /proc/net/dev /proc/diskstats`, `df -B1`, `free -b`, `uname -r` и `nproc`. При сравнении учитывайте отметку времени замера, резерв файловой системы и передаваемые по сети данные самого SSH.

Для проверки истории добавьте `-e HISTORY=1` вместе с `-e RESOURCES=1`. На тестовом сервере должны быть замеры CPU и RAM за последний час и минимум два полных интервала работы Agent 0.2.0. Сценарий проверяет мини-графики, семь периодов, выбор показателя и ресурса, подсказки, клавиатуру и запрет чтения после выхода. Проверки переноса между уровнями хранения, поздней точки и неполной записи выполняются в Go с NM_TEST_DB=1 на отдельной БД.

Для другого имени добавьте `-e NODE_NAME=имя` к параметрам docker run. В режиме `-e CYCLE=1` дождитесь сообщения `stop agent`, на VM выполните `sudo docker stop nodemonitor-node-agent-1`. При сообщении `start agent` выполните `sudo docker start nodemonitor-node-agent-1`. Проверка отслеживает переходы в той же вкладке и выход из учётной записи.

Режим CREATE_NODE=1 предназначен для первичной регистрации в отдельном тестовом контейнере. Он создаёт сервер, сохраняет токен в /tmp/token с правами 0600 и проверяет ожидание подключения. Передайте файл установщику через stdin по SSH и удалите временный контейнер. Не выводите токен в терминал.

## Проверка досылки

Используйте отдельную тестовую ноду с Agent 0.3.0 и отдельный проект Compose nmchecks. Добавьте к браузерной проверке `-e QUEUE=1 -e RESOURCES=1 -e HISTORY=1`. Дождитесь двух минут работы ноды.

1. На VM отключите от внешней сети только контейнер Agent, сохранив доступ по SSH. Через два интервала проверьте наличие файлов в /opt/nodemonitor/data/queue. Перезапустите контейнер, сохраняя изоляцию, и убедитесь, что к старым пакетам добавляются новые.
2. Верните исходную сеть. В monitoring.samples отсортируйте записи ноды по received_at. Первый новый пакет должен иметь historical=false, за ним должны идти накопленные пакеты с исходными measured_at, session_id и sequence. Проверьте отсутствие повторных сочетаний node_id, session_id и sequence. В monitoring.latest должен остаться свежий сигнал. Следующий замер должен показать уменьшение очереди.
3. На отдельном стенде остановите Backend и Redis после регистрации тестовой ноды. Проверьте продолжение записи, затем повторите проверку после рестарта Monitoring. Отзовите ключ тестовой ноды в изолированной БД и убедитесь, что новые измерения больше не принимаются. Восстановите сервисы. Отзыв требует повторной регистрации тестовой ноды.
4. В каталоге agent выполните `go test ./...`. Тесты очереди проверяют вытеснение, повреждение, прерванную запись и потерю подтверждения на малом лимите.

## Доступность и инциденты

1. На отдельном проекте nmchecks запустите db, redis, backend, worker и monitoring с новыми миграциями. Оставьте список нод пустым. Из panel выполните `python scripts/replay-test.py`. Скрипт создаёт временную ноду, проверяет доставку открытия и восстановления, останавливает тестовый worker, воспроизводит повторную доставку без подтверждения, запускает worker и удаляет ноду. Проверка не подключается к внешним адресам.
2. Для проверки отказа Redis подключите отдельную тестовую ноду. Остановите только тестовый Redis и Agent. Дождитесь Offline и проверьте появление open в monitoring.event_outbox. Остановите тестовые backend и worker, запустите Agent и дождитесь recovered в той же очереди. Восстановите Redis, backend и worker. В backend.incidents должна остаться одна запись с заполненным ended_at, а в monitoring.event_outbox не должно остаться её событий.
3. К браузерному сценарию scripts/browser-test.cjs добавьте `-e AVAILABILITY=1`. При наличии закрытого инцидента Heartbeat последним событием для проверяемой ноды добавьте `-e RECOVERED=1`. Проверяются все четыре периода, навигация, переход к серверу и доступ после выхода. Сценарий `-e CYCLE=1` ждёт ручной остановки и запуска агента по сообщениям в консоли.
4. Для проверки TCP задайте в TCP_TARGETS публичный IP и порт согласованной тестовой службы. Укажите эту же пару в карточке. Остановите только тестовую службу, оставив Agent на связи. Проверьте открытие инцидента TCP при Online по Heartbeat. После запуска службы проверьте восстановление TCP. Удалите цель из карточки и из настроек тестового стенда.

## Правила и уведомления

Перед проверкой выполните `python scripts/init-local.py`. В отдельном пустом проекте nmchecks запустите все сервисы, как для проверки групп. В проекте не должно быть подключённых нод и бота. Из panel выполните проверки по очереди в Bash.

```bash
docker run --rm --network container:nmchecks-nginx-1 -w /tmp \
  -v "$PWD/secrets/admin:/run/admin:ro" -v "$PWD/scripts/notification-test.cjs:/tmp/test.cjs:ro" node:24-alpine \
  sh -ec 'apk add --no-cache chromium font-noto && npm install playwright-core@1.66.1 && node test.cjs'

docker run --rm --network nmchecks_default -e NM_RULE_TEST=1 \
  -v "$PWD/secrets/admin:/run/admin:ro" -v "$PWD/secrets/tls.crt:/run/local.crt:ro" \
  -v "$PWD/../monitoring:/src:ro" -w /src golang:1.27.4-alpine \
  go test -count=1 -v -run '^TestThresholdsThroughNginx$' .
```

Браузер сохраняет и возвращает прежний порог CPU, создаёт и удаляет выключенный тестовый канал. Сквозная проверка регистрирует временную ноду по TLS через Nginx, проверяет превышение трёх порогов, досылку истории, отключение правила и восстановление по двум замерам. В конце восстанавливаются настройки и удаляется тестовая нода. Для автоматической проверки очереди с подменёнными ответами Telegram выполните pytest на отдельной БД с остановленными backend, worker и monitoring.
