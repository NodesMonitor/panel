"""Локальный стенд. Не заменяет существующие пароли и сертификаты."""
import os
from pathlib import Path
import secrets
from application_key import application_key
import shutil
import subprocess

os.chdir(Path(__file__).resolve().parents[1])
os.umask(0o077)
if not Path(".env").exists():
    shutil.copyfile(".env.example", ".env")
root = Path("secrets")
root.mkdir(exist_ok=True)
if not Path("releases").exists():
    Path("releases").mkdir()
    if os.name == "posix":
        Path("releases").chmod(0o755)
application_key(root)
for name in ("postgres", "backend", "monitoring", "admin", "notifications", "control"):
    path = root / name
    if not path.exists():
        with path.open("x") as f:
            f.write(secrets.token_hex(32 if name == "notifications" else 24))
        # Compose монтирует файлы напрямую. Доступ на хосте ограничен каталогом 0700.
        if os.name == "posix":
            path.chmod(0o444)
if not (root / "tls.key").exists() and not (root / "tls.crt").exists():
    openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:3072", "-nodes",
                    "-keyout", "secrets/tls.key", "-out", "secrets/tls.crt",
                    "-days", "30", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost,DNS:agent.nodemonitor.test,IP:127.0.0.1"],
                   check=True, stderr=subprocess.PIPE)
print("Локальная учётная запись admin. Пароль в panel/secrets/admin.")
