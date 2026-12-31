"""Local host endpoint for the panel's fixed backup operations."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import socket
import socketserver
import struct
import tempfile
import threading
import time
import traceback
import uuid

from retention import KEEP, ID, archive, inventory, preflight, ready, rotate
from snapshot import ROOT, lock, require, snapshot, verify

STATUS = None


def run_job(action, key):
    global STATUS
    result = {"action": action, "id": key, "running": False}
    try:
        # The installer holds this separate lock throughout the build.
        with open("/run/nodemonitor-panel-install.lock", "a") as installing, lock():
            fcntl.flock(installing, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if action == "verify":
                verify(archive(ROOT, key))
            elif action == "cleanup":
                rotate(ROOT)
            elif action == "create":
                ready(ROOT)
                preflight(ROOT, manual=True)
                # Let the accepted response reach the browser before shutdown.
                time.sleep(2)
                with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix=".nm-backup-") as tmp:
                    new = Path(tmp) / "snapshot"
                    with snapshot(new):
                        verify(new)
                    new.rename(archive(ROOT, key))
                result["created"] = True
                rotate(ROOT)
            result["ok"] = True
    except BlockingIOError:
        result["error"] = "Панель уже обслуживается. Повторите позже."
    except Exception:
        traceback.print_exc()
        result["error"] = (
            "Копия создана, но очистка не завершена." if result.get("created") else
            "Контрольные суммы не удалось подтвердить." if action == "verify" else
            "Операция не завершена. Проверьте место, состояние сервисов и журнал nodemonitor-backups."
        )
    STATUS = result


def handle(data):
    global STATUS
    action, key = data.get("action"), data.get("id")
    if action == "list":
        disk = shutil.disk_usage(ROOT)
        return dict(enabled=True, copies=inventory(ROOT), keep=KEEP, free=disk.free,
                    total=disk.total, job=STATUS)
    if STATUS and STATUS["running"]:
        return {"error": "Дождитесь завершения операции"}
    if action == "verify":
        require(isinstance(key, str) and ID.fullmatch(key), "Invalid id")
    else:
        require(action in ("cleanup", "create") and data.get("confirmed") is True
                and key is None, "Invalid action")
        if action == "create":
            key = uuid.uuid4().hex[:12]
    STATUS = dict(action=action, id=key, running=True)
    threading.Thread(target=run_job, args=(action, key)).start()
    return {"ok": True}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(3)
        _, uid, _ = struct.unpack("3i", self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in (0, 65532):
            return
        try:
            request = json.loads(self.rfile.readline(512))
            response = handle(request)
        except Exception:
            response = {"error": "Не удалось обработать запрос обслуживания"}
        self.wfile.write(json.dumps(response).encode() + b"\n")


if __name__ == "__main__":
    os.umask(0o077)
    directory = ROOT / "maintenance"
    require(not directory.is_symlink(), "Invalid socket directory")
    directory.mkdir(exist_ok=True)
    directory.chmod(0o755)
    path = directory / "control.sock"
    if path.is_socket():
        path.unlink()
    with socketserver.UnixStreamServer(str(path), Handler) as server:
        path.chmod(0o600)
        os.chown(path, 65532, 0)
        server.serve_forever()
