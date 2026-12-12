"""Repository text policy; not a check on consumer projects or fixtures."""

from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TextHygieneTests(unittest.TestCase):
    def test_tracked_ordinary_text(self) -> None:
        if not (ROOT / ".git").exists():
            self.skipTest("text hygiene requires a source checkout")
        records = subprocess.check_output(
            ("git", "ls-files", "--eol", "-z"), cwd=ROOT,
        ).decode("utf-8").split("\0")
        for record in filter(None, records):
            metadata, name = record.split("\t", 1)
            index, worktree, attrs = metadata.split(maxsplit=2)
            if attrs.strip() == "attr/-text":  # Explicit byte-sensitive exceptions.
                continue
            with self.subTest(path=name):
                self.assertIn(index, {"i/lf", "i/none"}, "Git index must have LF text")
                self.assertIn(attrs.strip(), {"attr/text eol=lf", "attr/text=auto eol=lf"})
                content = (ROOT / name).read_bytes()
                # Allow old autocrlf checkouts, but not mixed line endings.
                if index == "i/lf" and worktree == "w/crlf":
                    content = content.replace(b"\r\n", b"\n")
                self.assertNotIn(b"\r", content, "unexpected carriage return")
                self.assertNotIn(b"\0", content, "binary files should declare -text")
                self.assertFalse(content.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM")
                self.assertTrue(not content or content.endswith(b"\n"), "missing final LF")
                try:
                    _ = content.decode("utf-8")
                except UnicodeDecodeError as error:
                    self.fail(str(error))
