import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import snapshot


class SnapshotTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
