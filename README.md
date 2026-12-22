# NodeMonitor · Панель

Здесь будет собрана установка NodeMonitor для мониторинга Linux-серверов. Планируемый способ запуска — Docker Compose с готовыми образами компонентов. Для штатной установки достаточно этого репозитория и доступа к образам.

Сейчас подготовлена документация для разработки. Файла Compose и установщика пока нет.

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
