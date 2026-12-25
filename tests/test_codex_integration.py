"""Project-scoped Codex resources, co-installation, refresh and rollback."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tomllib
import unittest
from unittest.mock import Mock, patch

from evospec import integrations, opencode_integration as oc
from evospec.cli import main
from evospec.codex_integration import CONFIG, MANIFEST, SKILL, CodexIntegrationProvider
from evospec.persistence import load_integration_index, load_integration_providers
from tests._tempdir import TemporaryDirectory, private_fixture_home
from tests.opencode_native_smoke import wait_for_skill


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class CodexIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory(prefix="evospec-codex-"))).resolve()
        self.root = base / "mi proyecto Ω"
        self.root.mkdir()
        self.home = private_fixture_home(base)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                                     LOCALAPPDATA=str(self.home), CODEX_HOME=str(self.home / "codex")))
        self.config = self.root / CONFIG
        self.skill = self.root / SKILL
        self.manifest = self.root / MANIFEST

    def cli(self, *args: str, code: int = 0) -> str:
        out = io.StringIO()
        project = () if args[:2] in (("integrate", "list"), ("integrate", "update")) else (
            "--project", str(self.root),
        )
        status = main((*project, *args), out)
        self.assertEqual(status, code, out.getvalue())
        return out.getvalue()

    def test_install_dry_run_binding_doctor_and_remove(self) -> None:
        for name in (CONFIG, SKILL, MANIFEST):
            self.assertIn(name, self.cli("integrate", "codex", "--dry-run"))
        self.assertEqual(snapshot(self.root), {})
        self.assertEqual(snapshot(self.home), {})
        self.cli("integrate", "codex")
        self.assertEqual(load_integration_providers(self.root), ("codex",))
        self.assertEqual(set(load_integration_index()), {self.root})
        self.assertFalse((self.root / ".opencode").exists())
        self.assertTrue(self.skill.read_text(encoding="utf8").startswith("---\nname: evospec\n"))
        self.assertIn('opencode/autoinvoke: "false"', self.skill.read_text(encoding="utf8").split("---")[1])
        server = tomllib.loads(self.config.read_text(encoding="utf8"))["mcp_servers"]["evospec"]
        self.assertEqual(Path(server["command"]), Path(sys.executable).resolve(strict=True))
        self.assertEqual(server["args"][:4], ["-I", "-S", "-B", "-c"])
        self.assertIn("evospec.codex_mcp", server["args"][4])
        self.assertEqual(server["args"][-3:], [str(self.root), *map(str, oc.project_directory_id(self.root))])
        self.assertEqual(server["default_tools_approval_mode"], "writes")
        self.assertNotIn("cwd", server)
        before = snapshot(self.root)
        self.assertIn("CURRENT", self.cli("integrate", "codex"))
        self.assertIn("CURRENT", self.cli("integrate", "--refresh"))
        self.assertIn("Codex: UP TO DATE", self.cli("integrate", "list"))
        self.assertIn("UP TO DATE", self.cli("integrate", "update"))
        doctor = self.cli("doctor")
        self.assertIn("Codex readiness: READY", doctor)
        self.assertIn("$evospec", doctor)
        self.assertNotIn("OpenCode", doctor)
        self.assertIn(CONFIG, self.cli("integrate", "codex", "--remove", "--dry-run"))
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "codex", "--remove")
        self.assertFalse(any(p.exists() for p in (self.skill, self.manifest, self.config)))
        self.assertFalse((self.root / ".evospec/continuity.json").exists())
        self.assertFalse((self.home / "codex").exists())
        self.assertEqual(load_integration_index(), {})

    def test_foreign_settings_round_trip_even_without_final_newline(self) -> None:
        self.config.parent.mkdir()
        for original in (b"", b"# project", b'[mcp_servers.other]\r\ncommand="local"\r\n', b'model = "mine"'):
            with self.subTest(original=original):
                self.config.write_bytes(original)
                self.cli("integrate", "codex")
                self.assertTrue(self.config.read_bytes().startswith(original))
                self.cli("integrate", "codex", "--remove")
                self.assertEqual(self.config.read_bytes(), original)

    def test_user_sections_added_later_remain_active(self) -> None:
        self.config.parent.mkdir()
        self.config.write_bytes(b'model = "mine"')
        self.cli("integrate", "codex")
        self.config.write_bytes(self.config.read_bytes() + b'[features]\r\napps = false\r\n')
        self.cli("integrate", "--refresh")
        self.cli("integrate", "codex", "--remove")
        self.assertEqual(self.config.read_bytes(), b'model = "mine"\n[features]\r\napps = false\r\n')

    def test_no_implicit_claim_of_unmanaged_project_files(self) -> None:
        self.config.parent.mkdir()
        self.skill.parent.mkdir(parents=True)
        for target, payload in (
            (self.skill, b"# user skill"), (self.config, b"broken = ["),
            (self.config, b'[mcp_servers.evospec]\ncommand = "user"\n'),
            (self.config, b'mcp_servers.evospec.command = "user"\n'),
            (self.config, b'\n# >>> EvoSpec managed MCP >>>\n'),
            (self.config, b"\xff"),
        ):
            with self.subTest(payload=payload):
                target.write_bytes(payload)
                before = snapshot(self.root)
                self.cli("integrate", "--refresh")
                self.assertIn("conflict", self.cli("integrate", "codex", code=2))
                self.assertEqual(snapshot(self.root), before)
                target.unlink()

    def test_modified_and_ambiguous_files_block_every_publisher(self) -> None:
        self.cli("integrate", "codex")
        original = self.config.read_bytes()
        for path, edited in (
            (self.skill, b"modified"), (self.manifest, b'{"schema":1,"schema":1}'),
            (self.manifest, self.manifest.read_bytes().replace(b'"schema": 1', b'"schema": true')),
            (self.config, original.replace(b'"writes"', b'"never"')),
            (self.config, original + original),
            (self.config, original + b'[mcp_servers.evospec.env]\nUSER="x"\n'),
        ):
            with self.subTest(path=path):
                saved = path.read_bytes()
                path.write_bytes(edited)
                before = snapshot(self.root)
                for args in (("codex",), ("codex", "--remove"), ("--refresh",), ("update",)):
                    self.cli("integrate", *args, code=2)
                self.assertIn("Codex readiness: BLOCKED", self.cli("doctor", code=2))
                self.assertEqual(snapshot(self.root), before)
                path.write_bytes(saved)

    def test_indexed_refresh_cannot_recreate_missing_ownership_or_resources(self) -> None:
        self.cli("integrate", "codex")
        for path in (self.skill, self.config, self.manifest):
            original = path.read_bytes()
            path.unlink()
            before = snapshot(self.root)
            self.assertIn("SKIPPED", self.cli("integrate", "update", code=2))
            self.assertEqual(snapshot(self.root), before)
            if path != self.manifest:
                self.cli("integrate", "--refresh")
                self.assertEqual(path.read_bytes(), original)
            else:
                self.cli("integrate", "codex", code=2)
                self.assertEqual(snapshot(self.root), before)

    def test_dual_host_inventory_refresh_and_independent_removal(self) -> None:
        for first, second in (("opencode", "codex"), ("codex", "opencode")):
            with self.subTest(first=first):
                self.cli("integrate", first)
                self.cli("integrate", second)
                self.assertEqual(load_integration_providers(self.root), ("codex", "opencode"))
                self.assertIn("OpenCode: UP TO DATE | Codex: UP TO DATE", self.cli("integrate", "list"))
                self.assertIn("OpenCode readiness: READY", self.cli("doctor"))
                self.assertIn("Codex readiness: READY", self.cli("doctor"))
                before = snapshot(self.root)
                self.cli("integrate", "update")
                self.assertEqual(snapshot(self.root), before)
                self.cli("integrate", first, "--remove")
                self.assertEqual(load_integration_providers(self.root), (second,))
                self.assertEqual(set(load_integration_index()), {self.root})
                self.assertEqual(self.config.exists(), second == "codex")
                self.assertEqual((self.root / oc.PLUGIN).exists(), second == "opencode")
                self.assertIn("UP TO DATE", self.cli("integrate", "update"))
                self.cli("integrate", second, "--remove")
                self.assertFalse(load_integration_index())

    def test_native_inventory_waits_for_the_opencode_skill_in_a_shared_project(self) -> None:
        self.cli("integrate", "codex", "--direct")
        self.cli("integrate", "opencode")
        self.cli("integrate", "--refresh")
        before = snapshot(self.root)
        native = self.root / oc.SKILL
        self.assertIn("evospec_continuity", native.read_text(encoding="utf8"))
        self.assertNotIn("opencode/autoinvoke", native.read_text(encoding="utf8").split("---")[1])
        self.assertIn('opencode/autoinvoke: "false"', self.skill.read_text(encoding="utf8").split("---")[1])

        def skill(path: Path) -> dict[str, str]:
            content = path.read_text(encoding="utf8").split("\n---\n", 1)[1]
            return {"id": "evospec", "path": str(path), "content": content}

        correct = skill(native)
        compatibility = {**skill(self.skill), "autoinvoke": False}
        location = {"directory": str(self.root)}
        replies = [
            [], [{"id": "opencode"}, {"id": "report"}], [compatibility],
            [{**correct, "path": str(self.skill)}], [{**correct, "autoinvoke": False}],
            [{**correct, "content": "stale"}], [compatibility, correct], [correct],
        ]
        inventory = Mock(side_effect=[{"location": location, "data": rows} for rows in replies])
        with patch("tests.opencode_native_smoke.time.sleep"):
            counts = wait_for_skill(self.root, True, inventory)
        self.assertEqual(counts, [0, 2, 1, 1, 1, 1, 2, 1])
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "opencode", "--remove")
        self.assertFalse(native.exists())
        self.assertEqual(self.skill.read_bytes(), before[SKILL])
        only_codex = Mock(return_value={"location": location, "data": [compatibility]})
        self.assertEqual(wait_for_skill(self.root, False, only_codex), [1])
        self.assertFalse(self.config.exists())

    def test_native_inventory_rejects_the_wrong_project_and_bounds_empty_results(self) -> None:
        self.cli("integrate", "opencode")
        wrong = Mock(return_value={"location": {"directory": str(self.home)}, "data": []})
        with self.assertRaisesRegex(AssertionError, "different project"):
            wait_for_skill(self.root, True, wrong)
        wrong.assert_called_once()
        empty = Mock(return_value={"location": {"directory": str(self.root)}, "data": []})
        with patch("tests.opencode_native_smoke.time.monotonic", side_effect=[0, 0, 1, 1]), \
                patch("tests.opencode_native_smoke.time.sleep"):
            with self.assertRaisesRegex(AssertionError, "did not load"):
                wait_for_skill(self.root, True, empty, timeout=1)
        empty.assert_called_once_with(1)

    def test_refresh_both_is_a_single_guarded_transaction(self) -> None:
        self.cli("integrate", "opencode")
        self.cli("integrate", "codex")
        previous = snapshot(self.root)
        replacement = {**oc._resource_bytes(), oc.SKILL: b"new OpenCode skill"}
        new_block = self.config.read_bytes().replace(b'"writes"', b'"always"')
        publish = integrations._publish

        def fault(path, *args, **kwargs):
            if path == self.config:
                raise OSError("fixture fault")
            return publish(path, *args, **kwargs)

        with patch.object(oc, "_resource_bytes", return_value=replacement), patch(
            "evospec.codex_integration._config", return_value=new_block,
        ):
            self.assertIn("OUTDATED", self.cli("doctor", code=1))
            self.assertIn("WOULD REFRESH", self.cli("integrate", "update", "--dry-run"))
            self.assertEqual(snapshot(self.root), previous)
            with patch.object(integrations, "_publish", side_effect=fault):
                self.assertIn("rollback complete", self.cli("integrate", "--refresh", code=2))
            self.assertEqual(snapshot(self.root), previous)
            self.skill.write_bytes(b"conflict")
            self.cli("integrate", "update", code=2)
            self.assertEqual((self.root / oc.SKILL).read_bytes(), previous[oc.SKILL])
            self.skill.write_bytes(previous[SKILL])
            self.assertIn("REFRESHED", self.cli("integrate", "update"))
            self.assertEqual((self.root / oc.SKILL).read_bytes(), replacement[oc.SKILL])
            self.assertEqual(self.config.read_bytes(), new_block)
            self.assertEqual(CodexIntegrationProvider().inspect(self.root).state, "CURRENT")

    def test_no_redirected_config_or_hardlinked_skill(self) -> None:
        foreign = self.home / "foreign"
        foreign.write_bytes(b"# not ours")
        self.skill.parent.mkdir(parents=True)
        os.link(foreign, self.skill)
        self.cli("integrate", "codex", code=2)
        self.assertEqual(foreign.read_bytes(), b"# not ours")
        self.skill.unlink()
        try:
            self.config.parent.symlink_to(self.home, target_is_directory=True)
        except OSError:
            self.skipTest("directory links unavailable on host")
        self.cli("integrate", "codex", code=2)
        self.assertFalse((self.home / "config.toml").exists())

    def test_copied_registry_cannot_redirect_a_codex_batch(self) -> None:
        self.cli("integrate", "codex")
        registry = self.root / ".evospec/integrations.json"
        copy = registry.with_suffix(".copy")
        copy.write_bytes(registry.read_bytes())
        copy.replace(registry)
        before = snapshot(self.root)
        self.assertIn("Codex provider registry was replaced", self.cli("integrate", "update", code=2))
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "--refresh")
        self.assertIn("UP TO DATE", self.cli("integrate", "update"))

    def test_registry_and_user_profiles_remain_distinct(self) -> None:
        self.cli("integrate", "codex")
        manifest = json.loads(self.manifest.read_text(encoding="utf8"))
        self.assertEqual(manifest["integration"], "codex")
        self.assertNotIn(str(self.home), self.config.read_text(encoding="utf8"))
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertFalse((self.root / "specs").exists())
        self.assertFalse((self.home / ".codex").exists())

    def test_direct_install_refresh_and_removal_never_write_codex_config_or_hooks(self) -> None:
        dry = self.cli("integrate", "codex", "--direct", "--dry-run")
        self.assertIn(SKILL, dry)
        self.assertIn(MANIFEST, dry)
        self.assertNotIn(CONFIG, dry)
        self.assertEqual(snapshot(self.root), {})
        self.assertEqual(snapshot(self.home), {})
        self.cli("integrate", "codex", "--direct")
        self.assertFalse((self.root / ".codex").exists())
        skill = self.skill.read_text(encoding="utf8")
        self.assertTrue(skill.startswith("---\nname: evospec\n"))
        self.assertIn("evospec --client codex status --json", skill)
        self.assertIn("evospec --client codex test --revision", skill)
        self.assertNotIn("evospec direct write", skill)
        self.assertNotIn("evospec direct read status", skill)
        self.assertIn("CONFIRMATION_REQUIRED", skill)
        self.assertNotIn(str(self.root), skill)
        self.assertIn('opencode/autoinvoke: "false"', skill.split("---")[1])
        doc = json.loads(self.manifest.read_bytes())
        self.assertEqual((doc["schema"], doc["transport"]), (2, "direct"))
        self.assertNotIn("block_sha256", doc)
        self.assertIn("Direct, experimental", self.cli("integrate", "list"))
        report = self.cli("doctor")
        self.assertIn("Protected decisions remain pending by default", report)
        self.assertIn("direct confirm clarify", report)
        before = snapshot(self.root)
        for args in (("codex", "--direct"), ("--refresh",), ("update",)):
            self.cli("integrate", *args)
            self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "codex", "--remove", "--dry-run")
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "codex", "--remove")
        self.assertFalse(self.skill.exists() or self.manifest.exists() or (self.root / ".codex").exists())
        self.assertFalse(load_integration_index())
        self.assertFalse((self.home / ".codex").exists())
        self.assertFalse((self.home / "codex").exists())

    def test_switch_requires_explicit_removal_and_preserves_other_host(self) -> None:
        self.config.parent.mkdir()
        self.config.write_bytes(b'[mcp_servers.local]\r\ncommand = "user"')
        hooks = self.config.with_name("hooks.json")
        hooks.write_bytes(b'{"hooks":{}}')
        self.cli("integrate", "opencode")
        initial = snapshot(self.root)
        for install, conflict in ((("--direct",), ()), ((), ("--direct",))):
            self.cli("integrate", "codex", *install)
            if install:
                self.assertEqual(self.config.read_bytes(), initial[CONFIG])
            self.assertIn("OpenCode: UP TO DATE | Codex: UP TO DATE", self.cli("integrate", "list"))
            before = snapshot(self.root)
            self.assertIn("switch modes", self.cli("integrate", "codex", *conflict, code=2))
            self.cli("integrate", "update")
            self.cli("integrate", "--refresh")
            self.assertEqual(snapshot(self.root), before)
            self.cli("integrate", "codex", "--remove")
            self.assertEqual(snapshot(self.root), initial)
            self.assertEqual(load_integration_providers(self.root), ("opencode",))

    def test_direct_never_claims_or_removes_a_foreign_server(self) -> None:
        self.config.parent.mkdir()
        foreign = b'mcp_servers.evospec.command = "user"\n'
        self.config.write_bytes(foreign)
        self.cli("integrate", "codex", "--direct", code=2)
        self.assertEqual(snapshot(self.root), {CONFIG: foreign})
        self.config.unlink()
        self.cli("integrate", "codex", "--direct")
        self.config.write_bytes(foreign)
        before = snapshot(self.root)
        self.assertIn("BLOCKED", self.cli("doctor", code=2))
        self.cli("integrate", "--refresh", code=2)
        self.cli("integrate", "update", code=2)
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "codex", "--remove")
        self.assertEqual(self.config.read_bytes(), foreign)
        self.assertFalse(self.skill.exists() or self.manifest.exists())

    def test_direct_missing_manifest_cannot_silently_install_mcp(self) -> None:
        self.cli("integrate", "codex", "--direct")
        self.skill.unlink()
        before = snapshot(self.root)
        self.assertIn("SKIPPED", self.cli("integrate", "update", code=2))
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "--refresh")
        self.assertIn("Direct", self.skill.read_text(encoding="utf8"))
        self.skill.unlink()
        self.manifest.unlink()
        before = snapshot(self.root)
        for args in (("--refresh",), ("update",), ("codex",)):
            self.cli("integrate", *args, code=2)
            self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "codex", "--remove")
        self.assertFalse(self.config.exists())

    def test_direct_manifest_tampering_and_changed_skill_fail_closed(self) -> None:
        self.cli("integrate", "codex", "--direct")
        doc = json.loads(self.manifest.read_bytes())
        for changes in ({"transport": "mcp"}, {"schema": True}, {"binding_sha256": "broken"},
                        {"created_config": True}, {"skill_sha256": "f" * 64}):
            self.manifest.write_bytes(json.dumps({**doc, **changes}).encode())
            before = snapshot(self.root)
            for args in (("codex", "--direct"), ("--refresh",), ("update",), ("codex", "--remove")):
                self.cli("integrate", *args, code=2)
                self.assertEqual(snapshot(self.root), before)
        self.manifest.write_bytes(json.dumps(doc).encode())
        self.skill.write_bytes(b"edited")
        self.cli("integrate", "codex", "--remove", code=2)
        self.assertEqual(self.skill.read_bytes(), b"edited")

    def test_direct_refresh_rebinds_only_its_owned_resources_and_rolls_back(self) -> None:
        self.cli("integrate", "opencode")
        self.cli("integrate", "codex", "--direct")
        original = snapshot(self.root)
        self.skill.unlink()
        before = snapshot(self.root)
        publish = integrations._publish

        def fault(path, *args, **kwargs):
            if path == self.manifest:
                raise OSError("fixture fault")
            return publish(path, *args, **kwargs)

        with patch.object(sys, "executable", str(Path(__file__).resolve())):
            with patch.object(integrations, "_publish", side_effect=fault):
                self.assertIn("rollback complete", self.cli("integrate", "--refresh", code=2))
            self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "--refresh")
        self.assertEqual(snapshot(self.root), original)
        with patch("evospec.codex_integration._direct_manifest", return_value=original[MANIFEST] + b"\n"):
            self.assertIn("OUTDATED", self.cli("doctor", code=1))
            self.assertIn("WOULD REFRESH", self.cli("integrate", "update", "--dry-run"))
            self.assertEqual(snapshot(self.root), original)
            self.assertIn("REFRESHED", self.cli("integrate", "update"))
            self.assertFalse(self.config.exists())
        self.cli("integrate", "--refresh")
        self.assertEqual(snapshot(self.root), original)

    def test_doctor_recommends_direct_when_registration_is_lost(self) -> None:
        self.cli("integrate", "codex", "--direct")
        before = snapshot(self.root)
        (self.root / ".evospec/integrations.json").unlink()
        self.assertIn("Remediation: evospec integrate codex --direct", self.cli("doctor", code=1))
        self.cli("integrate", "codex", "--direct")
        self.assertEqual(snapshot(self.root), before)
