"""Создание ключа подписания заданий для одной установки панели."""
import os
import shutil
import subprocess


def application_key(directory):
    openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    private = directory / "applications"
    if not private.exists():
        key = subprocess.check_output([openssl, "genpkey", "-algorithm", "ED25519"])
        with private.open("xb") as file:
            file.write(key)
        if os.name == "posix":
            private.chmod(0o444)  # Compose bind mount inside private directory
    der = subprocess.check_output([openssl, "pkey", "-in", str(private), "-pubout", "-outform", "DER"])
    if len(der) != 44 or der[:12].hex() != "302a300506032b6570032100":
        raise ValueError("Для заданий нужен ключ Ed25519")
    return der[12:]
