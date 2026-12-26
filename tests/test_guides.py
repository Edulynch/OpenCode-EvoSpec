"""Exercise the published onboarding examples in disposable projects."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from evospec.action_catalog import ACTIONS
from evospec.cli import main
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home
from tests.test_explicit_integration import snapshot
from tests.test_explicit_workflow import spec

ROOT = Path(__file__).resolve().parents[1]
LANGS = (".md", ".ES.md")


def guide(name: str, suffix: str) -> str:
    return (ROOT / (name + suffix)).read_text("utf8")


def commands(name: str, suffix: str) -> list[str]:
    return [line for block in re.findall(r"```sh\n(.*?)```", guide(name, suffix), re.S)
            for line in block.splitlines() if line]


class GuideTests(unittest.TestCase):
    def test_catalog_navigation_and_links(self) -> None:
        for name in ("README", "docs/opencode", "docs/codex", "docs/migration", "docs/standalone-cli"):
            anchors = []
            for suffix in LANGS[:1] if name.endswith("cli") else LANGS:
                path = ROOT / (name + suffix)
                body = guide(name, suffix)
                anchors.append(re.findall(r'<a id="([^"]+)"', body))
                if name == "README":
                    pairs = re.findall(r"`/evospec\.(\w+)` \| `\$evospec-(\w+)`", body)
                    self.assertEqual(pairs, [(a.name, a.name) for a in ACTIONS])
                prose = re.sub(r"```.*?```", "", body, flags=re.S)
                for line in prose.splitlines():
                    if not line.startswith("[") or "]: https://" not in line:
                        self.assertLessEqual(len(line), 120, line)
                refs = dict(re.findall(r"^\[([^\]]+)\]: (\S+)", prose, re.M))
                for ref in re.findall(r"\]\[([^\]]+)\]", prose):
                    self.assertIn(ref, refs, path)
                for link in [*refs.values(), *re.findall(r'\]\(([^)]+)\)|src="([^"]+)"', prose)]:
                    url = link if isinstance(link, str) else "".join(link)
                    if "://" in url:
                        continue
                    file, _, fragment = url.partition("#")
                    target = path.parent / file if file else path
                    self.assertTrue(target.is_file(), (path, url))
                    if fragment:
                        text = target.read_text("utf8")
                        headings = re.findall(r"^#+ (.+)", text, re.M)
                        slugs = [re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings]
                        self.assertTrue(fragment in slugs or f'id="{fragment}"' in text, (path, url))
            self.assertEqual(anchors[0], anchors[-1])

    def test_examples_and_disconnect_preserve_authority(self) -> None:
        for suffix in LANGS:
            for name in ("README", "docs/opencode", "docs/codex"):
                with self.subTest(name=name, suffix=suffix), TemporaryDirectory() as temp:
                    base = Path(temp).resolve()
                    root = base / "project"
                    root.mkdir()
                    home = str(private_fixture_home(base))
                    with chdir(root), patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home):
                        os.environ.pop("CODEX_THREAD_ID", None)
                        if name != "README":
                            config = root / ".codex/config.toml"
                            config.parent.mkdir()
                            config.write_bytes(b'[mcp_servers.other]\ncommand = "other"\n')
                        initial = snapshot(root)
                        for line in commands(name, suffix):
                            self.run_line(root, line)
                        self.assertFalse((root / ".evospec/continuity.json").exists())
                        service = WorkflowService.open(root)
                        _ = service.continuity("specify", 0, "fixture", spec("Guide"))
                        before = snapshot(root)
                        for line in commands("docs/migration", suffix):
                            if "--remove" in line and name != "README" and name.split("/")[-1] != line.split()[2]:
                                continue
                            self.run_line(root, line)
                        after = snapshot(root)
                        for key, value in before.items():
                            if key in initial or key.startswith("specs/") or key == ".evospec/continuity.json":
                                self.assertEqual(after[key], value)
                        self.assertFalse(any("-actions.json" in path for path in after))

    def run_line(self, root: Path, line: str) -> None:
        before = snapshot(root)
        binary, *args = line.split()
        self.assertEqual(binary, "evospec")
        output = StringIO()
        with patch("sys.stdin", StringIO("both\n")) as stdin, patch.object(stdin, "isatty", return_value=True):
            self.assertEqual(main(args, output), 0, (line, output.getvalue()))
        if "--dry-run" in args:
            self.assertEqual(snapshot(root), before)
        if args == ["doctor"]:
            self.assertIn("Readiness: READY", output.getvalue())

    def test_help_and_removed_commands(self) -> None:
        for args in (["init", "--help"], ["implement", "--help"], ["integrate", "--help"]):
            with redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as exit_code:
                main(args)
            self.assertEqual(exit_code.exception.code, 0)
            self.assertNotIn("--direct", out.getvalue())
        self.assertEqual(main(("help", "implement"), StringIO()), 0)
        for args in (["direct", "read", "status", "--ordinary"], ["integrate", "codex", "--direct"],
                     ["integrate", "codex"], ["integrate", "opencode"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as rejected:
                main(args)
            self.assertEqual(rejected.exception.code, 2)
