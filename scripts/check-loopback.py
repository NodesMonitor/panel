"""Проверка локальной публикации портов из docker compose config --format json."""

import json
import sys


def check(config):
    http = False
    for name, service in config["services"].items():
        for port in service.get("ports", []):
            if name != "nginx" or port.get("host_ip") != "127.0.0.1":
                raise ValueError(f"Недопустимая публикация порта {name}: {port}")
            if port["target"] == 8080 and port.get("published"):
                http = True
    if not http:
        raise ValueError("Локальная точка входа Nginx по HTTP недоступна")


if __name__ == "__main__":
    check(json.load(sys.stdin))
