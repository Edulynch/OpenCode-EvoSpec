"""Check generated assets and report reproducible byte counts with python -m tests.test_action_catalog."""

from pathlib import Path
import re
import unittest

from evospec.action_catalog import ACTIONS, instructions, resources
from tests._tempdir import TemporaryDirectory
from tests.explicit_native_smoke import PACKAGE, stage


class CatalogTests(unittest.TestCase):
    def test_public_vocabulary_and_legacy_parity(self) -> None:
        expected = set("constitution stack adopt specify clarify plan review implement test converge "
                       "policy discontinue complete list status use change".split())
        self.assertEqual(len(ACTIONS), len(expected))
        self.assertEqual({a.name for a in ACTIONS}, expected)
        plugin = (PACKAGE / "opencode/plugins/evospec/index.ts").read_text("utf8")
        table = plugin.split("const COMMANDS = [", 1)[1].split("\n]", 1)[0]
        legacy = re.findall(r'\["evospec\.(\w+)"', table.replace("COMPLETE_NAME", '"evospec.complete"'))
        self.assertCountEqual(legacy, expected)

    def test_exact_packaged_content_and_budget(self) -> None:
        actual = {p.relative_to(PACKAGE).as_posix(): p.read_bytes()
                  for folder in ("opencode/commands", "codex/skills")
                  for p in (PACKAGE / folder).rglob("*") if p.is_file()}
        self.assertEqual(actual, {name: text.encode() for name, text in resources().items()})
        self.assertEqual(len(actual), 3 * len(ACTIONS))
        for a in ACTIONS:
            with self.subTest(action=a.name):
                command = actual[f"opencode/commands/evospec.{a.name}.md"].decode()
                folder = f"codex/skills/evospec-{a.name}"
                skill = actual[f"{folder}/SKILL.md"].decode()
                policy = actual[f"{folder}/agents/openai.yaml"].decode()
                self.assertEqual(policy, "policy:\n  allow_implicit_invocation: false\n")
                self.assertIn(f"\nname: evospec-{a.name}\n", skill)
                self.assertIn('\nmetadata:\n  opencode/autoinvoke: "false"\n---', skill)
                self.assertTrue(command.endswith("User arguments: $ARGUMENTS\n"))
                self.assertEqual(command.count("$ARGUMENTS"), 1)
                for entry in (command, skill):
                    self.assertIn(f'description: "{a.help}"', entry)
                    self.assertLessEqual(len(entry.splitlines()), 50)
                    self.assertLessEqual(len(entry.split()), 400)
                    self.assertLessEqual(len(entry.encode()), 3072)
                    body = entry.split("\n---\n\n")[1].removesuffix("\nUser arguments: $ARGUMENTS\n")
                    self.assertEqual(body, instructions(a))
                    for field in (a.inputs, a.effect, a.authority, a.unsupported, "authorized project root",
                                  "host permissions", "--revision N", "recovery", "Never replay blindly"):
                        self.assertTrue(field)
                        self.assertIn(field, body)
                    self.assertNotRegex(entry.lower(), r"olympus|mcp|plugin|!\x60|@\S+")
        test = instructions(next(a for a in ACTIONS if a.name == "test"))
        self.assertIn("Do not invoke CLI test", test)
        self.assertIn("Never change source, production data, selection or workflow records", test)
        self.assertIn("Report observations only", test)

    def test_fixture_refuses_collisions_before_copying(self) -> None:
        for provider, name in (("opencode", ".opencode/commands/evospec.status.md"),
                               ("codex", ".agents/skills/evospec-status/SKILL.md")):
            with TemporaryDirectory() as folder:
                root = Path(folder)
                foreign = root / name
                foreign.parent.mkdir(parents=True)
                foreign.write_bytes(b"user")
                with self.assertRaises(FileExistsError):
                    stage(root, provider)
                self.assertEqual([p for p in root.rglob("*") if p.is_file()], [foreign])
                self.assertEqual(foreign.read_bytes(), b"user")


if __name__ == "__main__":
    for provider, prefix, legacy in (("opencode", "/evospec.", "opencode/skills/evospec/SKILL.md"),
                                     ("codex", "$evospec-", "codex/DIRECT.md")):
        index = "".join(f"{prefix}{a.name} {a.help}\n" for a in ACTIONS)
        files = [s for p, s in resources().items() if p.startswith(provider + "/")]
        entries = [s for s in files if s.startswith("---")]
        bodies = [s.split("\n---\n\n")[1] for s in entries]
        print(provider, "UTF-8 bytes: name/help index", len(index.encode()),
              "largest body", max(len(s.encode()) for s in bodies),
              "largest entry (lines, words, bytes)", max(len(s.splitlines()) for s in entries),
              max(len(s.split()) for s in entries), max(len(s.encode()) for s in entries),
              "all files", sum(len(s.encode()) for s in files), "legacy", (PACKAGE / legacy).stat().st_size)
    unittest.main()
