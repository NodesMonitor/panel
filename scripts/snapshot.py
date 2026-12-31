"""Offline snapshot of a standalone NodeMonitor installation."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("docker-compose.yml", "docker-compose.override.yml", ".env", ".installed",
         "nginx", "scripts", "compose.loopback.yml", "install", "releases", "secrets", "install.sh", "README.md")
VOLUMES = {"db": "pg", "redis": "cache"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def docker(*args, home=ROOT, **kwargs):
    return subprocess.run(["docker", *args], cwd=home, check=True, **kwargs)


def output(*args, home=ROOT):
    return docker(*args, home=home, stdout=subprocess.PIPE, text=True, encoding="utf-8").stdout.strip()


def config(home):
    data = json.loads(output("compose", "config", "--format", "json", home=home))
    require(set(data["volumes"]) == set(VOLUMES.values()), "Неизвестный состав томов")
    return data


def storage(data):
    return {key: data["volumes"][key]["name"] for key in VOLUMES.values()}


def hashes(root):
    result = {}
    for item in sorted(root.rglob("*")):
        require(not item.is_symlink(), "Ссылки в копии запрещены")
        if item.is_dir():
            continue
        require(item.is_file(), "Необычный тип файла")
        if item != root / "manifest.json":
            digest = hashlib.sha256()
            with item.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            result[item.relative_to(root).as_posix()] = digest.hexdigest()
    return result


@contextmanager
def lock():
    if os.name == "posix":
        import fcntl
        with open("/run/nodemonitor-panel-maintenance.lock", "a") as file:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
    else:
        yield


def copy_runtime(source, dest, parts=PARTS):
    dest.mkdir(mode=0o700, exist_ok=True)
    for name in parts:
        item = source / name
        require(not item.is_symlink(), f"Обнаружена ссылка {name}")
        if item.is_dir():
            shutil.copytree(item, dest / name, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        elif item.is_file():
            shutil.copy2(item, dest / name)


def compressed(path, *args, home=ROOT):
    """Stream without a second, uncompressed copy or a shell pipeline."""
    with path.open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1) as archive:
        with subprocess.Popen(["docker", *args], cwd=home, stdout=subprocess.PIPE) as proc:
            with proc.stdout:
                shutil.copyfileobj(proc.stdout, archive, length=1024 * 1024)
            require(proc.wait() == 0, "Docker не создал архив")


def volume_io(backup, data, restore=False, version=2):
    for service, key in VOLUMES.items():
        name = storage(data)[key]
        labels = json.loads(output("volume", "inspect", name, "-f", "{{json .Labels}}"))
        require(labels.get("com.docker.compose.project") == data["name"] and
                labels.get("com.docker.compose.volume") == key, "Чужой том")
        require(not output("ps", "-q", "--filter", f"volume={name}"), "Том занят")
        args = ["run", "--rm", "--network", "none", "-i", "--entrypoint", "sh",
                "-v", f"{name}:/snapshot" + ("" if restore else ":ro"),
                data["services"][service]["image"], "-ec"]
        path = backup / (key + (".tar.gz" if version == 2 else ".tar"))
        if restore:
            with path.open("rb") as stream:
                flags = "-xzpf" if version == 2 else "-xpf"
                docker(*args, f'cd /snapshot; test -z "$(ls -A)"; tar {flags} -', stdin=stream)
        else:
            compressed(path, *args, "cd /snapshot; tar -cf - .")


def startup(home):
    docker("compose", "up", "-d", "--wait", "--wait-timeout", "150", home=home)
    docker("compose", "exec", "-T", "nginx", "nginx", "-t", home=home)


@contextmanager
def snapshot(dest, home=ROOT, switching=False):
    data = config(home)
    require(not dest.is_relative_to(home), "Храните копию вне каталога панели")
    require((home / "secrets/notifications").is_file(), "Нет ключа уведомлений")
    images = {}
    for service, spec in data["services"].items():
        cid = output("compose", "ps", "-q", service, home=home)
        require(cid, f"Сервис {service} не работает")
        image = spec["image"]
        ident = output("image", "inspect", image, "-f", "{{.Id}}")
        require(output("inspect", cid, "-f", "{{.Image}}") == ident, f"Образ {service} изменился")
        if "@" not in image:
            images[image] = ident
        if service in VOLUMES:
            mounts = json.loads(output("inspect", cid, "-f", "{{json .Mounts}}"))
            require(any(m.get("Name") == storage(data)[VOLUMES[service]] for m in mounts),
                    "Том не соответствует конфигурации")
    dest.mkdir(mode=0o700)
    compressed(dest / "images.tar.gz", "image", "save", *images, home=home)
    start = time.monotonic()
    switched = False
    try:
        docker("compose", "stop", "-t", "90", home=home)
        for service in VOLUMES:
            cid = output("compose", "ps", "-aq", service, home=home)
            require(output("inspect", cid, "-f", "{{.State.ExitCode}}") == "0",
                    f"Нештатная остановка {service}")
        copy_runtime(home, dest / "panel")
        volume_io(dest, data)
        meta = {"format": 2, "images": images, "sha256": hashes(dest),
                "stores": {k: data["services"][k]["image"] for k in VOLUMES}}
        (dest / "manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        yield meta
        switched = switching
    finally:
        if not switched and home.exists():
            startup(home)
        print(f"Окно обслуживания {time.monotonic() - start:.1f} с")


def manifest(source):
    require(not source.is_symlink() and not (source / "manifest.json").is_symlink(), "Ссылка вместо копии")
    meta = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    suffix = {1: ".tar", 2: ".tar.gz"}.get(meta.get("format"))
    require(suffix and meta.get("images") and set(meta.get("stores", {})) == set(VOLUMES) and
            all(name + suffix in meta["sha256"] for name in ("images", "pg", "cache"))
            and "panel/docker-compose.yml" in meta["sha256"], "Копия неполная")
    return meta


def verify(source):
    meta = manifest(source)
    require(hashes(source) == meta["sha256"], "Копия повреждена")
    return meta


def populate(source, home, meta):
    data = config(home)
    require(all(data["services"][k]["image"] == meta["stores"][k] for k in VOLUMES),
            "Версии хранилищ несовместимы")
    require(not output("compose", "ps", "-aq", home=home), "Проект уже существует")
    taken = set(output("volume", "ls", "-q").splitlines())
    require(not taken.intersection(storage(data).values()), "Целевые тома заняты")
    docker("compose", "create", "db", "redis", home=home)
    volume_io(source, data, restore=True, version=meta["format"])


def restore(source, home):
    meta = verify(source)
    require(not home.exists(), "Нужен новый каталог установки")
    copy_runtime(source / "panel", home)
    existing = set(output("image", "ls", "--format", "{{.Repository}}:{{.Tag}}").splitlines())
    for tag, ident in meta["images"].items():
        if tag in existing:
            require(output("image", "inspect", tag, "-f", "{{.Id}}") == ident,
                    f"Тег {tag} занят другим образом")
    if set(meta["images"]) - existing:
        docker("image", "load", "-i", str(source / ("images.tar.gz" if meta["format"] == 2 else "images.tar")))
    for tag, ident in meta["images"].items():
        require(output("image", "inspect", tag, "-f", "{{.Id}}") == ident, "Образ не совпал")
    populate(source, home, meta)
    startup(home)


if __name__ == "__main__":
    os.umask(0o077)
    with lock():
        if len(sys.argv) == 3 and sys.argv[1] == "backup":
            with snapshot(Path(sys.argv[2]).resolve()):
                pass
        elif len(sys.argv) == 4 and sys.argv[1] == "restore":
            restore(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
        elif len(sys.argv) == 3 and sys.argv[1] == "verify":
            verify(Path(sys.argv[2]).resolve())
            print("Контрольные суммы совпадают")
        else:
            sys.exit("snapshot.py backup DIR | verify DIR | restore DIR NEW_INSTALL_DIR")
