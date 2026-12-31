"""Retention for the standalone installer. Never prune the Docker daemon globally."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from snapshot import VOLUMES, config, docker, lock, manifest, output, require, storage, verify

KEEP = 2
MIB = 1024**2
ID = re.compile("[0-9a-f]{12}")
IMAGE = re.compile(r"nodemonitor-(?:frontend|backend|monitoring):panel-[a-f0-9]{7,40}(?:-[a-f0-9]{10})?")


def size(path):
    return sum(p.stat().st_size for p in path.rglob("*") if not p.is_symlink() and p.is_file())


def space(budgets):
    # Combine reservations when /opt and Docker share a filesystem.
    disks = {}
    for folder, amount in budgets:
        key = folder.stat().st_dev
        disks[key] = (folder, disks.get(key, (None, 0))[1] + amount)
    for folder, amount in disks.values():
        free = shutil.disk_usage(folder).free
        needed = amount + 384 * MIB
        print(f"{folder}: свободно {free // MIB} МиБ, требуется примерно {needed // MIB} МиБ", flush=True)
        require(free >= needed, "Мало места. Освободите диск перед продолжением.")


def preflight(home, build=None, manual=False):
    data = config(home)
    docker_root = Path(output("info", "-f", "{{.DockerRootDir}}"))
    # Read actual mount sizes for both local volumes. No database credentials.
    volumes = []
    for name in storage(data).values():
        mount = Path(output("volume", "inspect", name, "-f", "{{.Mountpoint}}"))
        amount = int(subprocess.check_output(["du", "-sb", "--", str(mount)]).split()[0])
        volumes.append((mount, amount))
    tags = {s["image"] for s in data["services"].values() if "@" not in s["image"]}
    images = sum(int(output("image", "inspect", tag, "-f", "{{.Size}}")) for tag in tags)
    snapshot_bytes = size(home) + images + sum(n for _, n in volumes)
    budgets = [(home.parent, snapshot_bytes)]
    if not manual:
        budgets += volumes + [(home.parent, size(home) + 128 * MIB)]
    if build is not None:
        budgets += [(home.parent, 384 * MIB), (docker_root, (1024 if build else 2560) * MIB)]
    space(budgets)


def previous(home, key):
    return home.with_name(home.name + ".previous-" + key)


def archive(home, key):
    require(ID.fullmatch(key), "Неизвестный снимок")
    return home.with_name(home.name + ".backup-" + key)


def same_install(home, folder):
    if folder.is_symlink() or not (folder / ".installed").is_file():
        return False
    secret = folder / "secrets" / "control"
    return (not secret.parent.is_symlink() and not secret.is_symlink() and secret.is_file()
            and secret.read_bytes() == (home / "secrets/control").read_bytes())


def inventory(home):
    rows = []
    prefix = home.name + ".backup-"
    for folder in home.parent.glob(prefix + "*"):
        key = folder.name[len(prefix):]
        if not ID.fullmatch(key) or folder.is_symlink() or not folder.is_dir():
            continue
        old = previous(home, key)
        try:
            meta = manifest(folder)
            require(same_install(home, folder / "panel"), "Другая панель")
            require(not old.is_symlink() and (not old.exists() or same_install(home, old)), "Другая версия")
            rows.append(dict(id=key, created=(folder / "manifest.json").stat().st_mtime,
                             compressed=meta["format"] == 2, bytes=size(folder),
                             previous=size(old) if old.exists() else 0))
        except (ValueError, KeyError, TypeError, OSError, RuntimeError):
            rows.append(dict(id=key, created=folder.stat().st_mtime, invalid=True, bytes=size(folder),
                             previous=0))
    return sorted(rows, key=lambda row: (row["created"], row["id"]), reverse=True)


def ready(home):
    data = config(home)
    require(data["name"] == "nodemonitor" and (home / ".installed").is_file(), "Неизвестная установка")
    for service in data["services"]:
        cid = output("compose", "ps", "-q", service, home=home)
        status = "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}"
        require(cid and output("inspect", cid, "-f", status) in ("healthy", "running"),
                f"Очистка отменена. Сервис {service} не готов")
    return data


def old_volumes(folder):
    # Only accept the exact storage override written by update.py.
    override = folder / "docker-compose.override.yml"
    require(not override.is_symlink(), "Ссылка вместо конфигурации")
    text = override.read_text() if override.is_file() else ""
    if not re.search(r"(?m)^volumes:", text):
        return {key: "nodemonitor_" + key for key in VOLUMES.values()}
    match = re.search(r"\n?# NodeMonitor storage\nvolumes:\n  pg:\n    name: nodemonitor_pg_([0-9a-f]{12})\n"
                      r"  cache:\n    name: nodemonitor_cache_\1\n?\Z", text)
    require(match, "Неизвестная конфигурация томов")
    return {key: f"nodemonitor_{key}_{match[1]}" for key in VOLUMES.values()}


def remove_resources(volumes, images, protected_volumes, protected_images):
    existing = set(output("volume", "ls", "-q").splitlines())
    for name, key in volumes.items():
        if name in protected_volumes or name not in existing:
            continue
        labels = json.loads(output("volume", "inspect", name, "-f", "{{json .Labels}}")) or {}
        if (labels.get("com.docker.compose.project") == "nodemonitor"
                and labels.get("com.docker.compose.volume") == key
                and not output("ps", "-aq", "--filter", f"volume={name}")):
            docker("volume", "rm", name)
    tags = set(output("image", "ls", "--format", "{{.Repository}}:{{.Tag}}").splitlines())
    for tag, digest in images.items():
        if not IMAGE.fullmatch(tag) or tag not in tags or tag in protected_images:
            continue
        if (output("image", "inspect", tag, "-f", "{{.Id}}") == digest
                and not output("ps", "-aq", "--filter", f"ancestor={digest}")):
            docker("image", "rm", tag)


def removable(folder):
    require(not folder.is_symlink() and not os.path.ismount(folder), "Нестандартный каталог")
    # ismount() alone misses bind mounts on the same filesystem.
    mounts = Path("/proc/self/mountinfo")
    if mounts.is_file():
        for line in mounts.read_text().splitlines():
            path = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))
            require(not path.is_relative_to(folder), "Вложенное подключение диска")


def rotate(home):
    rows = inventory(home)
    if len(rows) <= KEEP:
        return
    require(not any(r.get("invalid") for r in rows), "Очистка отменена. Проверьте неполные копии")
    live = ready(home)
    protected_volumes = set(storage(live).values())
    protected_images = {s["image"] for s in live["services"].values()}
    for row in rows[:KEEP]:
        folder = archive(home, row["id"])
        protected_images.update(verify(folder)["images"])
        protected_volumes.update(old_volumes(folder / "panel").values())
        old = previous(home, row["id"])
        if old.exists():
            protected_volumes.update(old_volumes(old).values())
    volumes, images, remove = {}, {}, []
    for row in rows[KEEP:]:
        folder, old = archive(home, row["id"]), previous(home, row["id"])
        meta = manifest(folder)
        images.update(meta["images"])
        if old.exists():
            refs = old_volumes(old)
            require(refs == old_volumes(folder / "panel"), "Тома не совпадают с копией")
            volumes.update({name: key for key, name in refs.items()})
            remove.append(old)
        remove.append(folder)
    for folder in remove:
        removable(folder)
    # Keep incomplete upgrade attempts and any unpaired rollback directories intact.
    leftovers = [p for pattern in (".previous-*", ".next-*")
                 for p in home.parent.glob(home.name + pattern) if p not in remove
                 and p not in [previous(home, r["id"]) for r in rows[:KEEP]]]
    for folder in leftovers:
        require(same_install(home, folder), "Проверьте незавершённое обновление")
        protected_volumes.update(old_volumes(folder).values())
        protected_images.update(line.partition("=")[2] for line in (folder / ".env").read_text().splitlines()
                                if "_IMAGE=" in line)
    remove_resources(volumes, images, protected_volumes, protected_images)
    for folder in remove:
        print(f"Удаление {folder.name}", flush=True)
        shutil.rmtree(folder)


if __name__ == "__main__":
    with lock():
        home = Path(sys.argv[1]).resolve()
        rotate(home)
        if sys.argv[2] != "cleanup":
            preflight(home, build=sys.argv[2] == "1")
