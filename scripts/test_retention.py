import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import retention as r
import snapshot as s


class Retention(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "nodemonitor-panel"
        self.key = "abcdef123456"
        self.image = "nodemonitor-backend:panel-abcdef1-1234567890"
        self.install(self.home, self.key)
        self.live = {"services": {"backend": {"image": "current"}},
                     "volumes": {k: {"name": f"nodemonitor_{k}_{self.key}"} for k in ("pg", "cache")}}

    def install(self, folder, key):
        (folder / "secrets").mkdir(parents=True)
        (folder / "secrets/control").write_bytes(b"fixture")
        (folder / ".installed").touch()
        (folder / "docker-compose.yml").touch()
        (folder / "docker-compose.override.yml").write_text(
            "# NodeMonitor storage\nvolumes:\n  pg:\n    name: nodemonitor_pg_" + key +
            "\n  cache:\n    name: nodemonitor_cache_" + key + "\n")

    def copies(self):
        for i in range(4):
            key = f"{i:012x}"
            folder = r.archive(self.home, key)
            self.install(folder / "panel", key)
            self.install(r.previous(self.home, key), key)
            version = 1 if i < 2 else 2
            for name in ("pg", "cache", "images"):
                (folder / (name + (".tar" if version == 1 else ".tar.gz"))).write_bytes(b"sample")
            meta = dict(format=version, images={self.image if i < 2 else "protected": "abc"},
                        sha256=s.hashes(folder), stores={"db": "db", "redis": "redis"})
            (folder / "manifest.json").write_text(json.dumps(meta))
            s.verify(folder)
        return folder

    @patch("retention.ready")
    @patch("retention.remove_resources")
    def test_only_old_pairs(self, remove, ready):
        ready.return_value = self.live
        self.copies()
        unrelated = self.home.parent / "nodemonitor-panel.backup-special"
        unrelated.mkdir()
        r.rotate(self.home)
        r.rotate(self.home)
        self.assertTrue(unrelated.is_dir())
        self.assertEqual(len(r.inventory(self.home)), 2)
        self.assertEqual(len(list(self.home.parent.glob("*.previous-*"))), 2)
        remove.assert_called_once()
        volumes, images, keep, tags = remove.call_args.args
        self.assertIn("nodemonitor_pg_000000000000", volumes)
        self.assertIn("nodemonitor_pg_000000000003", keep)
        self.assertIn("nodemonitor_pg_" + self.key, keep)
        self.assertEqual(images, {self.image: "abc"})
        self.assertEqual(tags, {"current", "protected"})

    @patch("retention.ready")
    @patch("retention.remove_resources")
    def test_failed_upgrade_keeps_its_resources(self, remove, ready):
        ready.return_value = self.live
        self.copies()
        folder = self.home.with_name(self.home.name + ".next-999999999999")
        self.install(folder, "000000000001")
        (folder / ".env").write_text("BACKEND_IMAGE=" + self.image)
        r.rotate(self.home)
        self.assertTrue(folder.is_dir())
        self.assertIn("nodemonitor_pg_000000000001", remove.call_args.args[2])
        self.assertIn(self.image, remove.call_args.args[3])

    @patch("retention.ready")
    @patch("retention.remove_resources")
    def test_foreign_installation_blocks_rotation(self, remove, ready):
        self.copies()
        (r.previous(self.home, "000000000000") / "secrets/control").write_bytes(b"another")
        with self.assertRaises(RuntimeError):
            r.rotate(self.home)
        remove.assert_not_called()
        self.assertEqual(len(r.inventory(self.home)), 4)

    @patch("retention.ready")
    @patch("retention.remove_resources")
    def test_corruption_stops_delete(self, remove, ready):
        ready.return_value = self.live
        (self.copies() / "cache.tar.gz").write_bytes(b"bad")
        with self.assertRaises(RuntimeError):
            r.rotate(self.home)
        remove.assert_not_called()
        self.assertEqual(len(r.inventory(self.home)), 4)

    @patch("retention.output")
    @patch("retention.docker")
    def test_docker_boundaries(self, docker, output):
        labels = '{"com.docker.compose.project":"nodemonitor","com.docker.compose.volume":"pg"}'
        output.side_effect = ["active\nforeign\nbusy\nunused", "{}", labels, "cid", labels, "",
                              self.image + "\nnginx:1\nprotected", "abc", ""]
        r.remove_resources(dict.fromkeys(["active", "foreign", "busy", "unused"], "pg"),
                           {self.image: "abc", "nginx:1": "abc"}, {"active"}, set())
        self.assertEqual([x.args for x in docker.call_args_list],
                         [("volume", "rm", "unused"), ("image", "rm", self.image)])

    @patch("retention.shutil.disk_usage")
    def test_common_partition(self, usage):
        usage.return_value = Mock(free=500 * r.MIB)
        with self.assertRaises(RuntimeError):
            r.space([(self.home, 80 * r.MIB), (self.home.parent, 80 * r.MIB)])

    @patch("snapshot.subprocess.Popen")
    def test_stream(self, popen):
        proc = popen.return_value.__enter__.return_value
        proc.stdout = io.BytesIO(b"payload")
        proc.wait.return_value = 0
        target = self.home / "images.tar.gz"
        s.compressed(target, "image", "save", "test")
        self.assertEqual(gzip.decompress(target.read_bytes()), b"payload")
        proc.stdout = io.BytesIO()
        proc.wait.return_value = 1
        with self.assertRaises(RuntimeError):
            s.compressed(self.home / "failed", "broken")


if __name__ == "__main__":
    unittest.main()
