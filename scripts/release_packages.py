"""Package the verified Linux binaries for the existing .nmu verifier."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

OPENSSL = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
PREFIX = bytes.fromhex("302a300506032b6570032100")
VERSION = rb"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}"


def keys(directory, supplied=None):
    """External release keys stay offline. Never replace an existing trust anchor."""
    private = directory / "release-signing.pem"
    public = directory / "release.pub"
    if supplied is not None:
        if supplied.name != "release.pub" or len(supplied.read_bytes()) != 32:
            raise ValueError("Нужен открытый ключ release.pub")
        if public.exists() and public.read_bytes() != supplied.read_bytes():
            raise ValueError("Ключ обновлений изменился")
        if not public.exists():
            public.write_bytes(supplied.read_bytes())
    if not private.exists():
        if public.exists():
            return public, None
        pem = subprocess.check_output([OPENSSL, "genpkey", "-algorithm", "ED25519"])
        with os.fdopen(
            os.open(
                private,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0),
                0o600,
            ),
            "wb",
        ) as out:
            out.write(pem)
    der = subprocess.check_output(
        [OPENSSL, "pkey", "-in", str(private), "-pubout", "-outform", "DER"]
    )
    if not der.startswith(PREFIX) or len(der) != len(PREFIX) + 32:
        raise ValueError("Нужен ключ подписи Ed25519")
    if public.exists() and public.read_bytes() != der[-32:]:
        raise ValueError("Закрытый ключ не соответствует установленному release.pub")
    if not public.exists():
        public.write_bytes(der[-32:])
    return public, private


def publish(files, arch, private, destination):
    if private is None:
        return
    versions = re.findall(
        rb"^    image: nodemonitor-agent:(" + VERSION + rb")$",
        files["docker-compose.yml"],
        re.M,
    )
    if len(versions) != 1 or arch not in ("amd64", "arm64"):
        raise ValueError("В комплекте не найдена однозначная версия или архитектура")
    destination.mkdir(exist_ok=True)
    destination.chmod(0o755)
    with tempfile.TemporaryDirectory(dir=destination) as folder:
        temp = Path(folder)
        for component in ("agent", "helper"):
            name = f"{component}-{versions[0].decode()}-{arch}.nmu"
            data = files[component]
            if not 0 < len(data) <= 64 << 20:
                raise ValueError("Некорректный размер компонента")
            digest = hashlib.sha256(data).digest()
            message = temp / "message"
            message.write_bytes(f"NodeMonitor-v1:linux:{name}:".encode() + digest)
            sig = subprocess.check_output(
                [
                    OPENSSL,
                    "pkeyutl",
                    "-sign",
                    "-rawin",
                    "-inkey",
                    str(private),
                    "-in",
                    str(message),
                ]
            )
            if len(sig) != 64:
                raise ValueError("Не удалось подписать пакет")
            package = temp / name
            with package.open("xb") as out:
                out.write(sig)
                out.write(digest)
                out.write(data)
            package.chmod(0o644)
            os.replace(package, destination / name)
