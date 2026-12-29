"""Installer, isolation and shell contracts for the explicit catalog."""

from __future__ import annotations

from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from evospec import explicit_integration, integrations
from evospec.cli import main
from evospec.integrations import EXPLICIT
from tests._tempdir import TemporaryDirectory, private_fixture_home

BOTH = ("init", "--agent", "opencode", "--agent", "codex")
SOURCE = str(Path(__file__).resolve().parents[1])


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class ExplicitTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "project Ω"
        self.root.mkdir()
        home = str(private_fixture_home(base))
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home, PYTHONPATH=SOURCE))
        os.environ.pop("CODEX_THREAD_ID", None)

    def cli(self, *args: str, code: int = 0, root: Path | None = None) -> str:
        output = io.StringIO()
        prefix = () if args in (("integrate", "update"), ("integrate", "list")) else ("--project", str(root or self.root))
        self.assertEqual(main((*prefix, *args), output), code, output.getvalue())
        return output.getvalue()

    def test_approval_defaults_only_for_new_installations(self) -> None:
        self.cli(*BOTH)
        self.assertIn("approval: auto (global)", self.cli("integrate", "list"))
        self.cli("integrate", "--approval", "manual")
        self.cli("integrate", "--refresh")
        self.cli("init", "--agent", "codex")
        self.assertIn("approval: manual (project)", self.cli("integrate", "list"))
        existing = self.root.parent / "existing"
        (existing / ".evospec").mkdir(parents=True)
        (existing / ".evospec/continuity.json").write_bytes(b"existing")
        self.cli(*BOTH, root=existing)
        self.assertIn("approval: manual (legacy)", self.cli("integrate", "list"))
        self.assertEqual((existing / ".evospec/continuity.json").read_bytes(), b"existing")
        self.cli("integrate", "--approval", "inherit", root=existing)
        self.assertIn("approval: auto (global)", self.cli("integrate", "list"))

    def test_init_refresh_update_and_selective_removal(self) -> None:
        config = self.root / ".codex/config.toml"
        config.parent.mkdir()
        config.write_bytes(b'[mcp_servers.other]\r\ncommand = "example"\r\n')
        (self.root / "README.md").write_bytes(b"original")
        initial = snapshot(self.root)
        self.assertIn("evospec.adopt.md", self.cli(*BOTH, "--dry-run"))
        self.assertEqual(snapshot(self.root), initial)
        self.cli(*BOTH)
        installed = snapshot(self.root)
        for agent, manifest in EXPLICIT.items():
            hashes = json.loads(installed[manifest])["resources"]
            self.assertEqual(len(hashes), 18 if agent == "opencode" else 36)
            self.assertEqual(hashes, {name: sha256(installed[name]).hexdigest() for name in hashes})
        self.assertEqual(len(installed.keys() - initial.keys()), 57)
        self.assertIn("Authority: UNINITIALIZED", self.cli("doctor"))
        self.assertEqual(self.cli(*BOTH), "CURRENT\n")
        self.assertEqual(self.cli("integrate", "--refresh"), "CURRENT\n")
        self.assertIn("UP TO DATE", self.cli("integrate", "update"))
        self.assertEqual(snapshot(self.root), installed)
        self.cli("integrate", "opencode", "--remove")
        self.assertNotIn("OpenCode", self.cli("doctor"))
        self.assertIn("$evospec-specify", self.cli("doctor"))
        self.cli("integrate", "codex", "--remove")
        self.assertIn("No indexed", self.cli("integrate", "list"))
        remaining = snapshot(self.root)
        self.assertEqual(json.loads(remaining.pop(".evospec/integrations.json"))["providers"], [])
        self.assertEqual(remaining, initial)

    def test_selection_and_foreign_collisions(self) -> None:
        answer = io.StringIO("codex\n")
        with patch("sys.stdin", answer), patch.object(answer, "isatty", return_value=True):
            self.cli("init")
        self.assertFalse((self.root / ".opencode").exists())
        self.assertFalse((self.root / ".codex").exists())
        self.cli("integrate", "codex", "--remove")
        for path, content in ((".opencode/plugins/evospec/index.ts", b"plugin"),
                              (".codex/config.toml", b'[mcp_servers.evospec]\ncommand="foreign"'),
                              (".agents/skills/evospec-test/SKILL.md", b"foreign"),
                              (".opencode/commands/evospec.status.md",
                               explicit_integration._resources("opencode")[".opencode/commands/evospec.status.md"])):
            with self.subTest(path=path):
                file = self.root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
                before = snapshot(self.root)
                self.assertIn(path, self.cli(*BOTH, code=2))
                self.assertEqual(snapshot(self.root), before)
                file.unlink()

    def test_legacy_requires_explicit_removal_and_preserves_history(self) -> None:
        history = self.root / ".evospec/continuity.json"
        history.parent.mkdir()
        history.write_bytes(b'{"sentinel":"preserve verbatim"}\n')
        original_history = history.read_bytes()
        for host in EXPLICIT:
            marker = history.parent / f"{host}-resources.json"
            marker.write_bytes(b"original")
            before = snapshot(self.root)
            for args in (BOTH, ("integrate", host, "--remove"), ("integrate", "--refresh"), ("doctor",)):
                self.assertIn("retired integration", self.cli(*args, code=2))
                self.assertEqual(snapshot(self.root), before)
            marker.unlink()
        self.cli(*BOTH)
        self.assertEqual(history.read_bytes(), original_history)

    def test_missing_manifest_and_duplicate_keys_never_change_modes(self) -> None:
        self.cli("init", "--agent", "opencode")
        manifest = self.root / EXPLICIT["opencode"]
        original = manifest.read_bytes()
        manifest.unlink()
        for corrupt in (None, b'{"schema": 1,' + original[1:], original.replace(b'"schema": 1', b'"schema": true')):
            if corrupt is not None:
                manifest.write_bytes(corrupt)
            before = snapshot(self.root)
            for command in (("integrate", "--refresh"),
                            ("integrate", "opencode", "--remove"), ("init", "--agent", "opencode")):
                self.cli(*command, code=2)
            self.assertEqual(snapshot(self.root), before)

    def test_changed_root_and_edits_block_all_writes(self) -> None:
        self.cli(*BOTH)
        copy = self.root.parent / "copied"
        shutil.copytree(self.root, copy)
        before = snapshot(copy)
        self.cli(*BOTH, root=copy, code=2)
        self.cli("integrate", "--refresh", root=copy, code=2)
        self.cli("integrate", "codex", "--remove", root=copy, code=2)
        self.assertEqual(snapshot(copy), before)
        edited = self.root / ".agents/skills/evospec-plan/SKILL.md"
        edited.write_bytes(b"local edit")
        before = snapshot(self.root)
        for command in (BOTH, ("integrate", "--refresh"), ("integrate", "codex", "--remove"), ("doctor",)):
            self.cli(*command, code=2)
        self.assertEqual(snapshot(self.root), before)

    def test_upgrade_and_rollback_are_atomic_across_hosts(self) -> None:
        resources = explicit_integration._resources

        def old(agent: str) -> dict[str, bytes]:
            return {name: b"old" if name.endswith(".md") else data for name, data in resources(agent).items()
                    if "delegation" not in name}

        with patch.object(explicit_integration, "_resources", old):
            self.cli(*BOTH)
        before = snapshot(self.root)
        self.assertIn("OUTDATED", self.cli("doctor", code=1))
        publish = integrations._publish
        failed = False

        def fault(path: Path, *args, **kwargs) -> None:
            nonlocal failed
            if not failed and path == self.root / EXPLICIT["codex"]:
                failed = True
                raise OSError("injected second host failure")
            publish(path, *args, **kwargs)

        with patch.object(integrations, "_publish", fault):
            self.assertIn("rollback complete", self.cli("integrate", "--refresh", code=2))
        self.assertTrue(failed)
        self.assertEqual(snapshot(self.root), before)
        self.cli("integrate", "update")
        self.assertIn("Readiness: READY", self.cli("doctor"))
        self.assertEqual(self.cli(*BOTH), "CURRENT\n")

    def test_previous_catalog_does_not_own_new_delegation_files(self) -> None:
        resources = explicit_integration._resources
        with patch.object(explicit_integration, "_resources",
                          lambda agent: {k: v for k, v in resources(agent).items() if "delegation" not in k}):
            self.cli(*BOTH)
        path = ".opencode/commands/evospec.delegation.md"
        (self.root / path).write_bytes(b"local command")
        before = snapshot(self.root)
        self.assertIn(path, self.cli("integrate", "--refresh", code=2))
        self.assertEqual(snapshot(self.root), before)

    def test_local_cli_imports_no_providers(self) -> None:
        program = """
import sys
from evospec.cli import main
try:
    code = main(sys.argv[1:])
except SystemExit as error:
    code = error.code
assert code == 0
assert not [m for m in sys.modules if m.startswith(('evospec.codex', 'evospec.opencode', 'evospec.explicit_integration'))]
"""
        for args in (("--help",), ("help",), ("help", "adopt"), ("specify", "--help"),
                     ("list",), ("list", "--json"), ("status",), ("session", "open")):
            output = subprocess.check_output([sys.executable, "-B", "-c", program, *args], cwd=self.root)
            if "--help" in args or "help" in args:
                for phrase in (b"UTF-8", b"stdin", b"1 MiB", b"Exit codes", b"denial", b"--revision"):
                    self.assertIn(phrase, b" ".join(output.split()))
        self.assertEqual(snapshot(self.root), {})

    def test_project_alias_and_redirected_resources(self) -> None:
        alias = self.root.parent / "alias"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable")
        self.cli(*BOTH, code=2, root=alias)
        self.assertEqual(snapshot(self.root), {})
        external = self.root.parent / "external"
        external.mkdir()
        (self.root / ".agents").symlink_to(external, target_is_directory=True)
        self.cli(*BOTH, code=2)
        self.assertEqual(snapshot(external), {})
        self.assertFalse((self.root / ".opencode").exists())

    def test_bash_and_powershell_use_the_same_utf8_and_revision_contract(self) -> None:
        bash = (Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
                if os.name == "nt" else shutil.which("bash"))
        pwsh = shutil.which("pwsh")
        if not pwsh or not bash or not Path(bash).is_file():
            self.skipTest("requires Bash and PowerShell 7")
        spec = {"title": "Informe Ω", "outcome": "Exportación", "criteria": [
            {"description": "Guía", "check_kind": "review", "check_target": "README.md"}]}
        args = "-B -m evospec.cli --session HANDLE specify --revision 0 --data - --json"
        env = dict(os.environ, INTERPRETER=Path(sys.executable).as_posix(), PAYLOAD=json.dumps(spec, ensure_ascii=False))
        for shell in ([str(bash), "--noprofile", "--norc", "-c", 'printf %s "$PAYLOAD" | "$INTERPRETER" ' + args],
                      [pwsh, "-NoProfile", "-NonInteractive", "-Command",
                       '$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n'
                       '$env:PAYLOAD | & $env:INTERPRETER ' + args + '\nexit $LASTEXITCODE']):
            root = self.root.parent / Path(shell[0]).stem
            root.mkdir()
            env["PYTHONIOENCODING"] = "utf-8"
            handle = self.cli("session", "open", root=root).strip()
            shell[-1] = shell[-1].replace("HANDLE", handle)
            for expected in (0, 2):
                result = subprocess.run(shell, cwd=root, env=env, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, expected, result.stderr)
                payload = json.loads(result.stdout.decode("utf8"))
                if expected:
                    self.assertEqual(payload["error"]["code"], "STALE_REVISION")
                else:
                    self.assertEqual(payload["continuity"]["feature"]["title"], spec["title"])
                    self.assertEqual(payload["continuity"]["revision"], 1)
