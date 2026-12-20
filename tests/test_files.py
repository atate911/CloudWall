"""Files are written whole, through core.files.write_whole: never in place."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cloudwall.core import files

import support

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network

ROOT = Path(__file__).resolve().parent.parent / "cloudwall"
WRITES = re.compile(r"""\.write_(text|bytes)\(|\b(fd)?open\([^)]*["'][wax]b?\+?["']|mode=["'][wax](b|:|\+|["'])"""
                    r"""|O_WRONLY|O_RDWR|json\.dump\(|shutil\.copy""")
# written another way on purpose: file -> (lines that write, why)
ALLOWED = {
    "core/files.py": (2, "writes everything else"),
    "operate/backup.py": (5, "an archive streamed into a .part file, renamed once whole; a restore's files "
                             "streamed into temporary ones, swapped in once all are checked; a scratch copy"),
    "operate/system.py": (2, "a release copied into a .part folder, renamed once whole; the pretend "
                             "machine's record of its users"),
    "radio/segment.py": (1, "a recording built in memory"),
}


class NothingWrittenInPlaceTest(unittest.TestCase):
    def test_every_write_goes_through_write_whole(self):
        found, counted = [], {}
        for p in sorted(ROOT.rglob("*.py")):
            rel = p.relative_to(ROOT).as_posix()
            for n, line in enumerate(p.read_text().splitlines(), 1):
                if WRITES.search(line):
                    counted[rel] = counted.get(rel, 0) + 1
                    if rel not in ALLOWED:
                        found.append(f"{rel}:{n}: {line.strip()}")
        self.assertEqual(found, [], "write these with core.files.write_whole")
        # a new write in an allowed file is looked at too
        self.assertEqual({k: counted.get(k, 0) for k in ALLOWED}, {k: v[0] for k, v in ALLOWED.items()})


class WriteWholeTest(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = Path(held.name)

    def leftovers(self):
        return sorted(p.name for p in self.dir.iterdir() if p.name.endswith(".tmp"))

    def test_replaces_text_or_bytes_and_leaves_nothing_behind(self):
        p = self.dir / "a.json"
        files.write_whole(p, "first")
        files.write_whole(p, b"second", sync=False)
        self.assertEqual(p.read_bytes(), b"second")
        self.assertEqual(self.leftovers(), [])

    def test_gives_the_mode_asked(self):
        p = self.dir / "keys"
        files.write_whole(p, "secret", 0o600)
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_makes_the_folder(self):
        p = self.dir / "new" / "deeper.txt"
        files.write_whole(p, "x")
        self.assertEqual(p.read_text(), "x")

    def test_a_failed_write_leaves_the_old_file(self):
        p = self.dir / "config.toml"
        files.write_whole(p, "old")
        with mock.patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            files.write_whole(p, "new")
        self.assertEqual(p.read_text(), "old")
        self.assertEqual(self.leftovers(), [])

    def test_exclusive_never_writes_over_a_file_or_through_a_link(self):
        p, elsewhere = self.dir / "result.json", self.dir / "elsewhere"
        files.write_whole(p, "first", exclusive=True)
        with self.assertRaises(FileExistsError):
            files.write_whole(p, "second", exclusive=True)
        self.assertEqual(p.read_text(), "first")
        link = self.dir / "planted.json"
        link.symlink_to(elsewhere)
        with self.assertRaises(FileExistsError):
            files.write_whole(link, "through", exclusive=True)
        self.assertFalse(elsewhere.exists())
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
