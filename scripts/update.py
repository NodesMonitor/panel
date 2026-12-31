"""Switch standalone panels to new volumes. Keep the previous pair for rollback."""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import uuid
from contextlib import contextmanager
from retention import preflight, rotate

from snapshot import (PARTS, ROOT, config, copy_runtime, docker, lock, populate, require,
                      snapshot, startup, storage, verify)


def merge_releases(source, target):
    target.mkdir(mode=0o755, exist_ok=True)
    target.chmod(0o755)
    for package in source.glob("*.nmu"):
        require(package.is_file() and not package.is_symlink(), "Ожидается обычный файл пакета")
        dest = target / package.name
        require(not dest.is_symlink(), "Ссылка вместо файла обновления")
        shutil.copy2(package, dest)


def prepare(home, stage, version, suffix):
    require((home / ".installed").is_file(), "Требуется установка через install.sh")
    require(re.fullmatch(r"[a-z0-9.-]+", version), "Некорректная версия")
    local = ("secrets", "releases", ".env", ".installed", "docker-compose.override.yml")
    copy_runtime(ROOT, stage, (part for part in PARTS if part not in local))
    copy_runtime(home, stage, ("secrets", "releases", ".env", ".installed"))
    # Merge newly signed releases into the staged copy only. Rollback keeps
    # the previous installation and all its manually provided packages.
    merge_releases(ROOT / "releases", stage / "releases")
    env = stage / ".env"
    value = env.read_text()
    for service in ("backend", "frontend", "monitoring"):
        value, count = re.subn(rf"(?m)^{service.upper()}_IMAGE=.*$",
                               f"{service.upper()}_IMAGE=nodemonitor-{service}:{version}", value)
        require(count == 1, f"Проверьте .env для {service}")
    env.write_text(value)
    override = home / "docker-compose.override.yml"
    previous = override.read_text() if override.is_file() else ""
    custom = previous.partition("# NodeMonitor storage\n")[0].strip()
    require(not custom or custom == (ROOT / "compose.loopback.yml").read_text().strip(),
            "Сначала перенесите локальные изменения Compose")
    name = config(home)["name"]
    base = (ROOT / "compose.loopback.yml").read_text() if custom else ""
    (stage / "docker-compose.override.yml").write_text(
        base + f"\n# NodeMonitor storage\nvolumes:\n  pg:\n    name: {name}_pg_{suffix}\n"
        f"  cache:\n    name: {name}_cache_{suffix}\n")
    data = config(stage)
    for service in ("backend", "frontend", "monitoring"):
        require(data["services"][service]["image"] == f"nodemonitor-{service}:{version}",
                "Проверьте переменные образов в окружении")
    require(data["name"] == name and not set(storage(data).values()).intersection(
        storage(config(home)).values()), "Новые тома не изолированы")


@contextmanager
def checked_backup(dest, home):
    with tempfile.TemporaryDirectory(dir=home.parent, prefix=".nm-upgrade-") as work:
        pending = Path(work) / "snapshot"
        with snapshot(pending, home, switching=True):
            meta = verify(pending)
            pending.rename(dest)
            yield meta


def update(home, version):
    suffix = uuid.uuid4().hex[:12]
    stage = home.with_name(home.name + ".next-" + suffix)
    old = home.with_name(home.name + ".previous-" + suffix)
    dest = home.with_name(home.name + ".backup-" + suffix)
    preflight(home)
    require(not stage.exists() and not stage.is_symlink() and not dest.exists() and not old.exists(),
            "Каталог обновления уже занят")
    try:
        prepare(home, stage, version, suffix)
        print(f"Копия {dest}\nПредыдущая установка {old}", flush=True)
        switch(home, stage, old, dest)
    finally:
        # A failed build/snapshot never ran the staged version. After a switch
        # retain its files for diagnosis, including after a failed migration.
        if not dest.exists() and stage.is_dir():
            shutil.rmtree(stage)
    print("Панель обновлена")
    try:
        rotate(home)
    except Exception as exc:
        print(f"Панель работает, но очистка не завершена: {exc}", file=sys.stderr)


def switch(home, stage, old, dest):
    with checked_backup(dest, home) as meta:
        docker("compose", "down", home=home)
        home.rename(old)
        try:
            stage.rename(home)
            populate(dest, home, meta)
            startup(home)
        except BaseException:
            print("Восстановление предыдущей версии", flush=True)
            try:
                if home.exists():
                    docker("compose", "down", home=home, timeout=120)
            finally:
                if home.exists():
                    home.rename(stage)
                old.rename(home)
            raise


if __name__ == "__main__":
    os.umask(0o077)
    with lock():
        update(Path(sys.argv[1]).resolve(), sys.argv[2])
