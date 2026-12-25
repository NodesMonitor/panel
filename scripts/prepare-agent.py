"""Собирает два проверяемых архива, без файлов регистрации и закрытых ключей."""
import argparse
from application_key import application_key
from release_packages import keys, publish
import base64
import hashlib
import io
import os
import shutil
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "install"
FILES = ("agent", "helper", "Dockerfile", ".dockerignore", "docker-compose.yml",
         "nodemonitor-helper.service", "nodemonitor-application.service", "nodemonitor-update.service", "install.sh", "SHA256SUMS")


def archive(directory, arch, ca, public_key, signing_key, private):
    target = OUT / f"agent-{arch}.tar.gz"
    files = {name: (directory / name).read_bytes() for name in FILES}
    checks = {name.strip(): digest for digest, name in
              (line.split(maxsplit=1) for line in files["SHA256SUMS"].decode().splitlines())}
    for name in set(FILES) - {"SHA256SUMS", ".dockerignore", "install.sh"}:
        if hashlib.sha256(files[name]).hexdigest() != checks.get(name):
            raise ValueError(f"Неверная контрольная сумма файла {name}")
    for name in ("agent", "helper"):
        header = files[name][:20]
        if header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[18:20], "little") != {"amd64": 62, "arm64": 183}[arch]:
            raise ValueError(f"Неверная архитектура {name}")
    if b"--stdin" not in files["install.sh"]:
        raise ValueError("Нужен комплект с поддержкой --stdin")
    files["application.pub"] = signing_key
    if ca:
        cert = ca.read_bytes()
        if b"PRIVATE KEY" in cert:
            raise ValueError("Требуется открытый сертификат")
        files["ca.crt"] = cert
    if public_key:
        key = public_key.read_bytes()
        if public_key.name != "release.pub" or len(key) != 32:
            raise ValueError("Нужен открытый ключ release.pub")
        files["release.pub"] = key
    publish(files, arch, private, ROOT / "releases")
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        package = Path(tmp) / target.name
        with tarfile.open(package, "w:gz", compresslevel=3) as tar:
            for name, data in files.items():
                entry = tarfile.TarInfo(name)
                entry.mode = 0o755 if name in ("agent", "helper", "install.sh") else 0o644
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
        package.chmod(0o644)
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        os.replace(package, target)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--amd64", type=Path, required=True)
    parser.add_argument("--arm64", type=Path, required=True)
    parser.add_argument("--ca", type=Path, help="Сертификат локального самоподписанного HTTPS-хоста")
    parser.add_argument("--secrets",type=Path,default=ROOT / "secrets")
    parser.add_argument("--public-key", type=Path)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    OUT.chmod(0o755)
    template = (ROOT / "scripts/agent.sh").read_text(encoding="utf-8")
    tls = ""
    if args.ca:
        openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
        pem = subprocess.check_output([openssl, "x509", "-in", str(args.ca), "-pubkey", "-noout"])
        der = subprocess.check_output([openssl, "pkey", "-pubin", "-outform", "DER"], input=pem)
        pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
        tls = "--insecure --pinnedpubkey sha256//" + pin
    signing_key = application_key(args.secrets)
    public, private = keys(args.secrets, args.public_key)
    if private is None:
        print("Используется внешний ключ. Подпишите пакеты обновления отдельно.")
    for arch in ("amd64", "arm64"):
        digest = archive(getattr(args, arch), arch, args.ca, public, signing_key, private)
        template = template.replace("@" + arch.upper() + "@", digest)
    script = OUT / "agent.sh.new"
    script.write_bytes(template.replace("@TLS@", tls).encode())
    script.chmod(0o644)
    os.replace(script, OUT / "agent.sh")


if __name__ == "__main__":
    main()
