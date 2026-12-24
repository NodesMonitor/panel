"""Проверка повторной доставки только на отдельном стенде nmchecks."""
from pathlib import Path
import subprocess
import time
from uuid import uuid4

PANEL = Path(__file__).resolve().parents[1]


def compose(*args):
    return subprocess.check_output(
        ["docker", "compose", "-p", "nmchecks", "-f", "docker-compose.yml",
         "-f", "compose.local.yml", *args], cwd=PANEL, text=True, encoding="utf-8"
    ).strip()


def db(sql):
    return compose("exec", "-T", "db", "psql", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", "nodemonitor", "-Atq", "-c", sql)


def redis(*args):
    return compose("exec", "-T", "redis", "redis-cli", "--raw", *args)


def wait_for(sql, expected):
    for _ in range(25):
        if db(sql) == expected:
            return
        time.sleep(1)
    raise RuntimeError("Не получен ожидаемый результат проверки")


def main():
    if db("SELECT count(*) FROM backend.nodes") != "0":
        raise RuntimeError("Используйте тестовый проект nmchecks без нод")
    node, incident, event = map(str, (uuid4(), uuid4(), uuid4()))
    stream = "nm:availability"
    db(f"""INSERT INTO backend.nodes(id,project_id,name)
            SELECT '{node}',project_id,'replay-test' FROM backend.users WHERE login='admin'""")
    try:
        # Seed the durable transport without dialing a real TCP endpoint.
        db(f"""INSERT INTO monitoring.event_outbox
                (event_id,incident_id,node_id,source,target,action,effective,detected)
                VALUES ('{event}','{incident}','{node}','tcp','fixture','open',now(),now())""")
        wait_for(f"SELECT count(*) FROM backend.incidents WHERE id='{incident}'", "1")
        db(f"""INSERT INTO monitoring.event_outbox
                (incident_id,node_id,source,target,action,effective,detected)
                VALUES ('{incident}','{node}','tcp','fixture','recovered',now(),now())""")
        wait_for(f"SELECT resolution FROM backend.incidents WHERE id='{incident}'", "recovered")
        wait_for(f"SELECT count(*) FROM monitoring.event_outbox WHERE node_id='{node}'", "0")

        compose("stop", "worker")
        try:
            mid = redis("XADD", stream, "*", "event_id", event, "incident_id", incident,
                        "node_id", node, "source", "tcp", "target", "fixture", "action", "open",
                        "effective", "2026-01-01T00:00:00Z", "detected", "2026-01-01T00:00:00Z")
            pending = redis("XREADGROUP", "GROUP", "incidents", "backend", "STREAMS", stream, ">")
            if mid not in pending or event not in pending:
                raise RuntimeError("Не удалось воспроизвести потерю подтверждения")
        finally:
            compose("start", "worker")

        for _ in range(20):
            if redis("XRANGE", stream, mid, mid) == "":
                break
            time.sleep(1)
        else:
            raise RuntimeError("Событие осталось неподтверждённым")
        wait_for(f"SELECT count(*) FROM backend.incidents WHERE node_id='{node}'", "1")
        wait_for(f"SELECT resolution FROM backend.incidents WHERE id='{incident}'", "recovered")
        print("Повтор события после перезапуска обработчика не открыл закрытый инцидент")
    finally:
        db(f"DELETE FROM backend.nodes WHERE id='{node}'")


if __name__ == "__main__":
    main()
