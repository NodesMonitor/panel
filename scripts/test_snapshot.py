import tempfile
from contextlib import contextmanager
import unittest
from pathlib import Path
from unittest.mock import patch

import snapshot
import update


class SnapshotTest(unittest.TestCase):
    def test_partial_archive_never_enters_retention(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "panel.backup-0123456789ab"

            @contextmanager
            def partial(path, *args, **kwargs):
                path.mkdir()
                (path / "pg.tar.gz").write_bytes(b"unfinished")
                yield

            with patch.object(update, "snapshot", partial), self.assertRaises(FileNotFoundError):
                with update.checked_backup(dest, Path(folder)):
                    self.fail("Incomplete backup published")
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_incomplete_or_corrupt_snapshot_rejected_before_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            (source / "manifest.json").write_text('{"format":1,"sha256":{}}')
            (source / "pg.tar").write_bytes(b"corrupt")
            with self.assertRaises(RuntimeError):
                snapshot.restore(source, source / "target")
            self.assertFalse((source / "target").exists())

    @patch("snapshot.docker")
    @patch("snapshot.config")
    @patch("snapshot.output", side_effect=["", "panel_pg"])
    def test_existing_volume_is_never_imported(self, output, config, docker):
        config.return_value = {"volumes": {k: {"name": "panel_" + k} for k in ("pg", "cache")},
                               "services": {k: {"image": k} for k in snapshot.VOLUMES}}
        with self.assertRaisesRegex(RuntimeError, "тома заняты"):
            snapshot.populate(None, None, {"stores": {k: k for k in snapshot.VOLUMES}})
        docker.assert_not_called()


    def test_failed_upgrade_restores_previous_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "panel"
            home.mkdir()
            (home / ".installed").write_text("old")

            def build(current, stage, version, suffix):
                stage.mkdir()
                (stage / ".installed").write_text("new")

            @contextmanager
            def snapshot_context(dest, *args, **kwargs):
                dest.mkdir()
                try:
                    yield
                finally:
                    self.assertEqual((home / ".installed").read_text(), "old")

            def fail(path):
                self.assertEqual((path / ".installed").read_text(), "new")
                raise RuntimeError("not ready")

            with patch.object(update, "preflight"), patch.object(update, "prepare", build), patch.object(update, "snapshot", snapshot_context), \
                    patch.object(update, "verify"), patch.object(update, "populate"), \
                    patch.object(update, "docker"), patch.object(update, "startup", fail):
                with self.assertRaisesRegex(RuntimeError, "not ready"):
                    update.update(home, "test")


if __name__ == "__main__":
    unittest.main()
