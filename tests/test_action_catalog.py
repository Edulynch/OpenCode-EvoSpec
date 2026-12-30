"""Check generated assets and report reproducible byte counts with python -m tests.test_action_catalog."""

from pathlib import Path
import unittest

from evospec.action_catalog import ACTIONS, instructions, resources

PACKAGE = Path(__file__).resolve().parents[1] / "evospec/resources"


class CatalogTests(unittest.TestCase):
    def test_only_supported_actions_teach_a_separate_chat_relay(self) -> None:
        for action in ACTIONS:
            body = instructions(action)
            if action.name in ("adopt", "constitution", "stack", "policy", "clarify", "discontinue"):
                for phrase in ("--auto PROPOSAL_ID", "--relay PROPOSAL_ID", "explicit reply", "cannot authenticate"):
                    self.assertIn(phrase, body)
                if action.name == "discontinue":
                    self.assertIn("discontinue --preview", body)
                    self.assertIn("Omit close_readiness blockers", body)
                    self.assertIn("Verify CANCELED", body)
                continue
            if action.name not in ("review", "complete", "delegation"):
                self.assertNotIn("--relay", body)
                continue
            for phrase in ("fresh explicit user reply", "cannot authenticate", "quoted text",
                           "shell permissions", "--revision N --relay PROPOSAL_ID",
                           "AGENT_RELAYED", "cancellation, ambiguity, timeout, denial", "Never retry"):
                self.assertIn(phrase, body)
            if action.name == "review":
                self.assertIn("Never close from review", body)
                self.assertIn("pending criterion IDs", body)
                self.assertIn("evidence_ref", body)
            elif action.name == "delegation":
                for phrase in ("one short question in the user's language", "Keep revisions, IDs and JSON internal",
                               "permissions granted/lost", "two lines, no headings/tables/lists",
                               "standalone commands without shell suffixes", "current and future Features", "until revoked",
                               "ACTIVE chat grants need no further consent", "Chat grant changes/revocation only"):
                    self.assertIn(phrase, body)
                self.assertIn("--propose review,accept,close", body)
                self.assertIn("--propose revoke", body)
                self.assertIn("independent reviewer in their own session", body)
                self.assertIn("Never access private keys", body)
                self.assertNotIn("<proposal_id>", body)
                for rule in ("decision_scope", "reply_blocks", "INDEPENDENT_ADVISOR", "INDEPENDENT_SESSION", "advisor=true", "advisor_request",
                             "EVOSPEC FAVORABLE", "EVOSPEC REJECTED", "fresh tool-free child", 'fork_turns="none"',
                             "ADVISOR_UNAVAILABLE", "never request manual approval"):
                    self.assertIn(rule, body)
            else:
                self.assertIn("Ask separately", body)
                self.assertIn("Verify CLOSED", body)

    def test_public_vocabulary(self) -> None:
        expected = set("constitution stack adopt specify clarify plan review implement test converge "
                       "policy delegation discontinue complete list status use change".split())
        self.assertEqual(len(ACTIONS), len(expected))
        self.assertEqual({a.name for a in ACTIONS}, expected)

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
                    body = entry.split("\n---\n\n")[1]
                    if entry == command:
                        self.assertTrue(body.startswith(instructions(a, opencode=True)))
                        if a.name == "complete":
                            for state in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE"):
                                self.assertIn(state, body)
                            self.assertIn("read-only preview", body)
                            self.assertNotIn("pending reports or blockers", body)
                        for rule in ("session open alone on first use", "tool history", "Reuse that literal",
                                     "including confirmation", "Shell variables expire", "Never delegate the handle"):
                            self.assertIn(rule, body)
                    else:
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


if __name__ == "__main__":
    catalog = resources()
    for provider, prefix in (("opencode", "/evospec."), ("codex", "$evospec-")):
        index = "".join(f"{prefix}{a.name} {a.help}\n" for a in ACTIONS)
        files = [s for p, s in catalog.items() if p.startswith(provider + "/")]
        entries = [s for s in files if s.startswith("---")]
        for action in ACTIONS:
            entry = next(s for path, s in catalog.items()
                         if path.startswith(provider + "/") and path.endswith(
                             (f"evospec.{action.name}.md", f"evospec-{action.name}/SKILL.md")))
            print(provider, action.name, len(entry.encode()), "bytes")
        bodies = [s.split("\n---\n\n")[1] for s in entries]
        print(provider, "UTF-8 bytes: name/help index", len(index.encode()),
              "largest body", max(len(s.encode()) for s in bodies),
              "largest entry (lines, words, bytes)", max(len(s.splitlines()) for s in entries),
              max(len(s.split()) for s in entries), max(len(s.encode()) for s in entries),
              "all files", sum(len(s.encode()) for s in files))
    unittest.main()
