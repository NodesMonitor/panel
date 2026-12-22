# NodeMonitor · Панель

Локальный стенд мониторинга Linux. В «Обзоре» доступны состояния парка, графики загрузки CPU и RAM, закреплённые серверы и группы. В карточке сервера можно посмотреть время работы ОС, последний сигнал и версии компонентов. Ctrl/⌘ K открывает поиск по имени и IP.

## Запуск из исходников

Понадобятся Docker с Linux-контейнерами, Compose v2, Python 3 и OpenSSL. В Windows подходит OpenSSL из Git for Windows. Для сборки рядом с panel должны быть frontend, backend и monitoring. Запустите из каталога panel

```sh
python scripts/init-local.py
docker compose -f docker-compose.yml -f compose.local.yml config --quiet
docker compose -f docker-compose.yml -f compose.local.yml up -d --build --wait
docker compose ps
docker compose exec nginx nginx -t
curl --cacert secrets/tls.crt https://localhost:8443/ready
```

Откройте [локальную панель](http://127.0.0.1:8080) в Chrome. Имя пользователя — `admin`. Пароль находится в файле `secrets/admin`. В compose.local.yml дополнительный HTTP-порт привязан к 127.0.0.1 независимо от BIND. Номер порта задаёт LOCAL_HTTP_PORT. Используйте адрес 127.0.0.1 на этом компьютере. Не перенаправляйте локальный порт во внешнюю сеть.

Основной docker-compose.yml публикует только HTTPS. Скрипт создаёт локальный самоподписанный сертификат на 30 дней. Браузер без настроенного доверия покажет предупреждение на https://localhost:8443. Для локального входа по HTTP менять доверенные сертификаты не требуется. Агент по-прежнему подключается через gRPC с TLS.

Скрипт сохраняет существующие .env и секреты. Изменение bootstrap-пароля в файле после первого запуска не меняет пароль в БД. Не теряйте файлы secrets при сохранении томов PostgreSQL. Для остановки без удаления данных выполните `docker compose stop`, для повторного запуска — `docker compose start`.

Основной docker-compose.yml использует ссылки на образы, заданные в .env. Имена в примере зарезервированы для будущих релизов. До публикации образов используйте локальный вариант выше.

## Подключение ноды

1. Настройте DNS и TLS для PANEL_HOST и AGENT_HOST. По умолчанию порт 8443 привязан только к loopback. У тестовой VM должен быть маршрут к Nginx и корректное разрешение имени AGENT_HOST как на хосте, так и в Docker. AGENT_PORT — порт, доступный ноде. В общей тестовой сети Nginx слушает 443. Внешний доступ к служебным портам БД, Redis и внутреннего gRPC не нужен.
2. Соберите и перенесите [комплект Agent](https://github.com/NodesMonitor/agent) нужной архитектуры. Для локального сертификата передайте только публичный secrets/tls.crt под именем ca.crt.
3. Нажмите «Добавить сервер», задайте имя и получите команду с отдельным одноразовым токеном. В каталоге комплекта выполните команду и введите токен по скрытому запросу. Срок действия — 15 минут.
4. В карточке проверьте время последнего сигнала и версии Agent и Helper. При остановке Agent ожидаются Unstable через 45 секунд и Offline через 90 секунд от последнего сигнала. Открытая карточка обновляется каждые 5 секунд.

## Совместимость и миграции

| Компонент | Проверенная версия |
| --- | --- |
| Agent и Helper | 0.1.0, Linux AMD64 |
| Контракт агента | monitoring a5fdf6f, v1 |
| Внутренний контракт Backend и Monitoring | monitoring a7947fa, v1 с ListNodes |
| Backend | 001_accounts, 002_nodes, 003_fleet |
| Monitoring | 001_metrics |

При создании тома PostgreSQL скрипт scripts/init-db.sh создаёт роли, схемы и расширение TimescaleDB. Сервисы применяют свои миграции при старте. Порядок запуска — PostgreSQL и Redis, Backend, Monitoring, веб-интерфейс и Nginx, затем агент. Для перехода на «Обзор» сначала обновите Backend с миграцией 003, затем Monitoring, Frontend и Nginx. Обновление агента не требуется. Готовность Nginx проверяет главную страницу, /api/ready и /ready.

## Состав панели

| Компонент | Назначение |
| --- | --- |
| Nginx | HTTPS, маршрутизация запросов браузера и агентского gRPC |
| [Frontend](https://github.com/NodesMonitor/frontend) | Адаптивный веб-интерфейс |
| [Backend](https://github.com/NodesMonitor/backend) | Проекты, права, серверы, регистрация и инциденты |
| [Monitoring](https://github.com/NodesMonitor/monitoring) | Соединения с агентами, метрики, доступность и WebSocket |
| PostgreSQL с TimescaleDB | Долговременное хранение данных |
| Redis | Кэш и доставка событий между сервисами |

[Agent и Helper](https://github.com/NodesMonitor/agent) устанавливаются на наблюдаемые серверы отдельно.

[Подготовка рабочего места и первая сквозная проверка](docs/development.md)
