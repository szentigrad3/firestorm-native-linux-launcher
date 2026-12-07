import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from update import FILES, parse_checksum, source_version, unpack

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = "2.0.0-alpha.12"
        self.archive = self.root / "update.tar.gz"
        self.target = self.root / "payload"
        self.target.mkdir()

    def package(self, extra=None, wrong_version=False):
        with tarfile.open(self.archive, "w:gz") as tar:
            for name in sorted(FILES):
                payload = b"# example\n"
                if name == "launcher.py":
                    payload = ('VERSION = "' + ("1.0.0" if wrong_version else self.version) + '"\n').encode()
                member = tarfile.TarInfo("firestorm-hybrid-" + self.version + "/" + name)
                member.size = len(payload)
                tar.addfile(member, io.BytesIO(payload))
            if extra:
                tar.addfile(extra)

    def test_checksum(self):
        digest = hashlib.sha256(b"example").hexdigest()
        self.assertEqual(parse_checksum((digest + "  package.tar.gz\n").encode(), "package.tar.gz"), digest)
        with self.assertRaises(ValueError):
            parse_checksum((digest + "  different.tar.gz\n").encode(), "package.tar.gz")

    def test_unpack_exact_package(self):
        self.package()
        unpack(self.archive, self.target, self.version)
        self.assertEqual({p.name for p in self.target.iterdir()}, FILES)
        self.assertEqual(source_version(self.target / "launcher.py"), self.version)

    def test_reject_wrong_version(self):
        self.package(wrong_version=True)
        with self.assertRaises(ValueError):
            unpack(self.archive, self.target, self.version)

    def test_reject_traversal(self):
        self.package(tarfile.TarInfo("firestorm-hybrid-" + self.version + "/../../bad"))
        with self.assertRaises(ValueError):
            unpack(self.archive, self.target, self.version)

    def test_reject_duplicate(self):
        self.package(tarfile.TarInfo("firestorm-hybrid-" + self.version + "/launcher.py"))
        with self.assertRaises(ValueError):
            unpack(self.archive, self.target, self.version)

    def test_reject_symlink(self):
        member = tarfile.TarInfo("firestorm-hybrid-" + self.version + "/launcher.py")
        member.type = tarfile.SYMTYPE
        member.linkname = "/etc/passwd"
        self.package(member)
        with self.assertRaises(ValueError):
            unpack(self.archive, self.target, self.version)

if __name__ == "__main__":
    unittest.main()
