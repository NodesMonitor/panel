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

## Первая сквозная проверка после реализации

1. Проверить конфигурацию командой `docker compose config --quiet`. На чистой базе применить миграции обоих сервисов и проверить их готовность.
2. Через Nginx войти в панель, создать сервер и получить одноразовый токен.
3. На тестовой машине установить Agent и Helper. Сверить CPU, RAM и время работы ОС в браузере с показаниями хоста.
4. Остановить Agent при исправном Monitoring. Проверить переходы в Unstable и Offline по возрасту последнего свежего сигнала.
5. Запустить Agent. Убедиться, что первый свежий сигнал восстанавливает Online, а повторная доставка истории не создаёт дубликаты.
