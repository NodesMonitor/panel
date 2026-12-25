import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

from release_packages import OPENSSL, PREFIX, keys, publish
from update import merge_releases


class ReleasePackagesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = {
            "docker-compose.yml": b"    image: nodemonitor-agent:0.5.1\n",
            "agent": b"test agent",
            "helper": b"test helper",
        }

    def test_signed_packets_survive_upgrade(self):
        public, private = keys(self.root)
        pinned = public.read_bytes()
        src = self.root / "artifacts"
        for arch in ("amd64", "arm64"):
            publish(self.files, arch, private, src)
        previous = self.root / "previous"
        previous.mkdir()
        (previous / "manual.nmu").write_bytes(b"existing")
        merge_releases(src, previous)
        self.assertEqual((previous / "manual.nmu").read_bytes(), b"existing")
        self.assertEqual(len(list(previous.glob("*.nmu"))), 5)
        pub, key = keys(self.root, public)
        self.assertEqual(pub.read_bytes(), pinned)
        self.assertEqual(key, private)
        for component in ("helper", "agent"):
            name = f"{component}-0.5.1-amd64.nmu"
            packet = (previous / name).read_bytes()
            self.assertEqual(packet[96:], self.files[component])
            self.assertEqual(packet[64:96], hashlib.sha256(packet[96:]).digest())
            (self.root / "public.der").write_bytes(PREFIX + pinned)
            (self.root / "sig").write_bytes(packet[:64])
            (self.root / "message").write_bytes(
                f"NodeMonitor-v1:linux:{name}:".encode() + packet[64:96]
            )
            subprocess.run(
                [
                    OPENSSL,
                    "pkeyutl",
                    "-verify",
                    "-rawin",
                    "-pubin",
                    "-keyform",
                    "DER",
                    "-inkey",
                    "public.der",
                    "-sigfile",
                    "sig",
                    "-in",
                    "message",
                ],
                check=True,
                cwd=self.root,
            )

    def test_external_key_is_never_replaced(self):
        directory = self.root / "secrets"
        directory.mkdir()
        pinned = self.root / "release.pub"
        pinned.write_bytes(b"a" * 32)
        public, private = keys(directory, pinned)
        self.assertIsNone(private)
        self.assertEqual(keys(directory), (public, None))
        pinned.write_bytes(b"b" * 32)
        with self.assertRaises(ValueError):
            keys(directory, pinned)
        self.assertEqual(public.read_bytes(), b"a" * 32)

    def test_bad_version_fails_closed(self):
        _, private = keys(self.root)
        self.files["docker-compose.yml"] = b"    image: nodemonitor-agent:dev\n"
        with self.assertRaises(ValueError):
            publish(self.files, "amd64", private, self.root / "packages")


if __name__ == "__main__":
    unittest.main()
