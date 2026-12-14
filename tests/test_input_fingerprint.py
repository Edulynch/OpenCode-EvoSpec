from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from evospec.domain import ContinuityError
from evospec.persistence import ContinuityPersistence


class TargetedArtifactTests(unittest.TestCase):
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self.root = Path()

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="evospec-artifact-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_only_target_is_observed(self) -> None:
        (self.root / "report.txt").write_bytes(b"observed")
        unrelated = self.root / "unrelated.txt"
        unrelated.write_bytes(b"unrelated")
        try:
            os.link(unrelated, self.root / "alias.txt")
        except OSError:
            self.skipTest("hard links are unavailable")
        store = ContinuityPersistence(self.root)
        self.assertEqual(store.artifact_hash("report.txt"), hashlib.sha256(b"observed").hexdigest())
        self.assertIsNone(store.artifact_hash("missing.txt"))
        self.assertFalse((self.root / ".evospec").exists())
        with self.assertRaisesRegex(ContinuityError, "aliased"):
            store.artifact_hash("alias.txt")

    def test_symlink_targets_fail_closed(self) -> None:
        target = self.root / "target.txt"
        target.write_text("input")
        link = self.root / "link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable")
        with self.assertRaisesRegex(ContinuityError, "artifact"):
            ContinuityPersistence(self.root).artifact_hash("link.txt")

    def test_directory_is_not_an_artifact(self) -> None:
        (self.root / "directory").mkdir()
        with self.assertRaisesRegex(ContinuityError, "artifact"):
            ContinuityPersistence(self.root).artifact_hash("directory")


if __name__ == "__main__":
    unittest.main()
