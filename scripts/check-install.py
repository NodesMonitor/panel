"""Проверка закреплённых архивов и клиентов без установки или запуска сервисов."""

import hashlib
import io
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REPOS = {"panel", "frontend", "backend", "monitoring", "agent"}
PIN = re.compile(r"fetch ([a-z]+) ([0-9a-f]{40}) ([0-9a-f]{64})")


def pins(script):
    result = {}
    for line in script.splitlines():
        if not re.match(r"fetch\s", line.strip()):
            continue
        match = PIN.fullmatch(line.strip())
        if not match or match[1] in result or match[1] not in REPOS:
            raise ValueError(f"Некорректная или повторная запись: {line}")
        result[match[1]] = match[2], match[3]
    if set(result) != REPOS:
        raise ValueError(f"Пропущены репозитории: {sorted(REPOS - result.keys())}")
    return result


def files(repo, commit, digest):
    url = f"https://codeload.github.com/nodesmonitor/{repo}/tar.gz/{commit}"
    with urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Не совпала контрольная сумма {repo} {commit}")
    print(f"{repo} {commit}: SHA-256 OK")
    prefix = f"{repo}-{commit}/"
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        return {
            member.name.removeprefix(prefix): archive.extractfile(member).read()
            for member in archive
            if member.isfile()
            and member.name.startswith(prefix)
            and member.name.endswith((".proto", ".pb.go", "_pb2.py", "_pb2_grpc.py"))
        }


def compare(expected, actual, component):
    if not expected or actual != expected:
        names = sorted(
            k
            for k in expected.keys() | actual.keys()
            if expected.get(k) != actual.get(k)
        )
        raise ValueError(f"{component}: несовпадение клиентов {names}")
    print(f"{component}: сверено файлов {len(expected)}")


def clients(sources):
    monitor = sources["monitoring"]
    agent = sources["agent"]
    prefix = "third_party/monitoring/"
    compare(
        {
            k: v
            for k, v in monitor.items()
            if k.startswith(("gen/common/", "gen/agent/"))
        },
        {
            k.removeprefix(prefix): v
            for k, v in agent.items()
            if k.startswith(prefix + "gen/")
        },
        "Agent",
    )
    # Generate only the backend bindings. Never unpack or execute fetched scripts.
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        proto = root / "proto"
        messages = ["common/v1/update.proto"]
        services = [
            "backend/v1/access.proto",
            "backend/v1/configuration.proto",
            "common/v1/identity.proto",
        ]
        for name in messages + services:
            path = proto / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(monitor["proto/" + name])
        protoc = [
            sys.executable,
            "-m",
            "grpc_tools.protoc",
            "-I",
            "proto",
            "--python_out=.",
        ]
        subprocess.run(
            [*protoc, "--grpc_python_out=.", *services], cwd=root, check=True
        )
        subprocess.run([*protoc, *messages], cwd=root, check=True)
        compare(
            {
                p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*.py")
            },
            {
                k: v
                for k, v in sources["backend"].items()
                if k.startswith(("backend/", "common/"))
            },
            "Backend",
        )


if __name__ == "__main__":
    versions = pins((ROOT / "install.sh").read_text(encoding="utf-8"))
    clients({repo: files(repo, *pin) for repo, pin in versions.items()})
