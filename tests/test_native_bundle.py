from __future__ import annotations

import ast
import io
import json
import os
import runpy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).parents[1]
WINDOWS_EXECUTABLES = frozenset(
    {"evospec.exe", "evospec-agent.exe", "evospec-agent-protocol.exe"}
)
POSIX_EXECUTABLES = frozenset({"evospec", "evospec-agent", "evospec-agent-protocol"})


class NativeBundleContractTests(unittest.TestCase):
    def test_native_smoke_checks_only_the_composed_protocol_command(self) -> None:
        from tests.native_bundle_smoke import verify_native_commands

        bundle, suffix = self._native_command_fixture()
        agent = bundle / f"evospec-agent{suffix}"
        plugin = f"const AGENT_COMMAND = {json.dumps([str(agent)])}\n"

        verify_native_commands(plugin, bundle, suffix)

    def test_native_smoke_rejects_legacy_cli_command_adapter(self) -> None:
        from tests.native_bundle_smoke import verify_native_commands

        bundle, suffix = self._native_command_fixture()
        agent = bundle / f"evospec-agent{suffix}"
        plugin = (
            f"const AGENT_COMMAND = {json.dumps([str(agent)])}\n"
            'const CLI_COMMAND = ["evospec"]\n'
        )

        with self.assertRaisesRegex(AssertionError, "legacy CLI command adapter"):
            verify_native_commands(plugin, bundle, suffix)

    def test_native_smoke_rejects_python_protocol_module_command(self) -> None:
        from tests.native_bundle_smoke import verify_native_commands

        bundle, suffix = self._native_command_fixture()
        plugin = 'const AGENT_COMMAND = ["python", "-m", "evospec.agent_protocol"]\n'

        with self.assertRaisesRegex(AssertionError, "exactly one nonempty string"):
            verify_native_commands(plugin, bundle, suffix)

    def test_native_smoke_preserves_native_executable_identity_checks(self) -> None:
        from tests.native_bundle_smoke import verify_native_commands

        bundle, suffix = self._native_command_fixture()
        agent = bundle / f"evospec-agent{suffix}"
        wrong = bundle / f"wrong{suffix}"
        wrong.touch()

        missing_agent = (
            f"const AGENT_COMMAND = {json.dumps([str(bundle / f'evospec-agent{suffix}')])}\n"
        )
        agent.unlink()
        with self.assertRaisesRegex(AssertionError, "missing native agent"):
            verify_native_commands(missing_agent, bundle, suffix)
        agent.touch()

        wrong_agent = (
            f"const AGENT_COMMAND = {json.dumps([str(wrong)])}\n"
        )
        with self.assertRaisesRegex(AssertionError, "wrong native agent basename"):
            verify_native_commands(wrong_agent, bundle, suffix)

    def _native_command_fixture(self) -> tuple[Path, str]:
        temporary = self.enterContext(self._temporary_directory())
        bundle = Path(temporary)
        suffix = ".exe" if os.name == "nt" else ""
        for name in (f"evospec{suffix}", f"evospec-agent{suffix}"):
            (bundle / name).touch()
        return bundle, suffix

    def test_spec_uses_one_shared_multiprogram_collection_with_resources(self) -> None:
        # Given: the checked-in native bundle specification
        specification = (ROOT / "packaging" / "evospec.spec").read_text(encoding="utf-8")

        # When: its PyInstaller targets are inspected without invoking a build
        tree = ast.parse(specification)
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        names = [node.func.id for node in calls if isinstance(node.func, ast.Name)]

        # Then: three launchers share one collection and carry package resources
        self.assertEqual(names.count("Analysis"), 3)
        self.assertEqual(names.count("EXE"), 3)
        self.assertEqual(names.count("MERGE"), 1)
        self.assertEqual(names.count("COLLECT"), 1)
        self.assertIn("evospec/resources/opencode", specification)
        for installer in ("install-evospec.ps1", "install-evospec.sh"):
            self.assertIn(f'scripts/{installer}', specification)
        self.assertNotIn("evospec/resources/dashboard", specification)
        self.assertNotIn("_MEIPASS", specification)

    def test_entrypoints_delegate_to_the_declared_runtime_mains(self) -> None:
        # Given: the thin native entrypoint wrappers
        expected_targets = {
            "evospec_cli.py": ("evospec.cli", "main"),
            "evospec_agent.py": ("evospec.agent_protocol", "main"),
            "evospec_agent_protocol.py": ("evospec.agent_protocol", "main"),
        }

        # When: each wrapper module is parsed
        imported_targets = {
            path.name: {
                (node.module, alias.name)
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                if isinstance(node, ast.ImportFrom) and node.module is not None
                for alias in node.names
            }
            for path in (ROOT / "packaging" / "entrypoints").glob("*.py")
        }

        # Then: no wrapper owns application behavior beyond its declared main
        self.assertEqual(set(imported_targets), set(expected_targets))
        for filename, target in expected_targets.items():
            self.assertIn(target, imported_targets[filename])

    def test_direct_spec_refuses_invalid_source_authority_before_pyinstaller_import(self) -> None:
        temporary = self.enterContext(self._temporary_directory())
        root = Path(temporary)
        (root / "evospec").mkdir()
        (root / "evospec/version.py").write_bytes((ROOT / "evospec/version.py").read_bytes())
        (root / "pyproject.toml").write_text('[project]\nname = "evospec"\ndynamic = ["version"]\n', encoding="utf-8")
        spec = ROOT / "packaging/evospec.spec"
        for data in (None, b"v0.06.0"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "missing or invalid version authority"):
                if data is not None:
                    (root / ".project-version").write_bytes(data)
                runpy.run_path(str(spec), init_globals={"SPECPATH": str(root / "packaging")})

    def test_source_and_frozen_protocol_reject_invalid_identity_before_dispatch(self) -> None:
        from evospec import agent_protocol, version

        temporary = self.enterContext(self._temporary_directory())
        root = Path(temporary)
        (root / "pyproject.toml").write_text('[project]\nname = "evospec"\ndynamic = ["version"]\n', encoding="utf-8")
        for data in (None, b"v0.6.0\n"):
            if data is not None:
                (root / ".project-version").write_bytes(data)
            for frozen in (False, True):
                target = io.BytesIO()
                with (
                    self.subTest(data=data, frozen=frozen),
                    patch.object(version, "__file__", str(root / "evospec/version.py")),
                    patch.object(sys, "frozen", frozen, create=True),
                    patch.object(sys, "stdout", SimpleNamespace(buffer=target)),
                    patch.object(agent_protocol, "execute") as dispatch,
                ):
                    self.assertEqual(agent_protocol.main(("--root", str(root))), 2)
                    self.assertEqual(json.loads(target.getvalue())["error"]["code"], "INVALID_RUNTIME_IDENTITY")
                    self.assertFalse((root / ".evospec").exists())
                    dispatch.assert_not_called()

    def test_source_protocol_rejects_wrong_toml_shapes_before_dispatch(self) -> None:
        from evospec import agent_protocol, version

        root = Path(self.enterContext(self._temporary_directory()))
        (root / ".project-version").write_bytes(b"v0.6.0")
        project = '[project]\nname = "evospec"\ndynamic = ["version"]\n'
        (root / "pyproject.toml").write_text(project, encoding="utf-8")
        self.assertEqual(version.source_version(root), "0.6.0")
        for config in (
            "project = []",
            "tool = false\n" + project,
            project + "[tool]\nsetuptools = 7\n",
            project + "[tool.setuptools]\ndynamic = []\n",
            project + '[tool.setuptools.dynamic]\nversion = {attr = "other.version"}\n',
            project.replace('["version"]', '"version"'),
            project.replace('["version"]', "[true]"),
            project.replace('"evospec"', "42"),
        ):
            (root / "pyproject.toml").write_text(config, encoding="utf-8")
            target = io.BytesIO()
            with (
                self.subTest(config=config),
                patch.object(version, "__file__", str(root / "evospec/version.py")),
                patch.object(sys, "frozen", False, create=True),
                patch.object(sys, "stdout", SimpleNamespace(buffer=target)),
                patch.object(agent_protocol, "execute") as dispatch,
            ):
                self.assertEqual(agent_protocol.main(("--root", str(root))), 2)
                self.assertEqual(json.loads(target.getvalue())["error"]["code"], "INVALID_RUNTIME_IDENTITY")
                dispatch.assert_not_called()
                self.assertFalse((root / ".evospec").exists())

    def test_driver_validates_target_architecture_suffix_and_public_layout(self) -> None:
        # Given: platform-specific public native bundle layouts
        from scripts.build_native_bundle import (
            executable_suffix,
            host_platform,
            validate_public_layout,
        )

        # When: each supported host architecture and layout is validated
        self.assertEqual(host_platform("Windows", "AMD64"), "windows-x86_64")
        self.assertEqual(host_platform("Linux", "x86_64"), "linux-x86_64")
        self.assertEqual(host_platform("Darwin", "arm64"), "macos-arm64")
        self.assertEqual(host_platform("Darwin", "x86_64"), "macos-x86_64")
        self.assertEqual(executable_suffix("windows-x86_64"), ".exe")
        self.assertEqual(executable_suffix("linux-x86_64"), "")
        windows = self._layout(WINDOWS_EXECUTABLES, executable=True)
        posix = self._layout(POSIX_EXECUTABLES, executable=True)

        # Then: only the target-specific public executables are accepted
        self.assertEqual(validate_public_layout(windows, "windows-x86_64"), WINDOWS_EXECUTABLES)
        if os.name != "nt":
            self.assertEqual(validate_public_layout(posix, "linux-x86_64"), POSIX_EXECUTABLES)
        with self.assertRaises(ValueError):
            _ = host_platform("Linux", "aarch64")
        with self.assertRaises(ValueError):
            _ = validate_public_layout(self._layout(POSIX_EXECUTABLES | {"unexpected"}, executable=True), "macos-arm64")
        with self.assertRaises(ValueError):
            _ = validate_public_layout(windows, "linux-x86_64")

    def _layout(self, names: frozenset[str], *, executable: bool) -> Path:
        temporary = self.enterContext(self._temporary_directory())
        root = Path(temporary)
        for name in names:
            path = root / name
            path.touch()
            if executable:
                path.chmod(0o755)
        return root

    def _temporary_directory(self):
        from tests._tempdir import TemporaryDirectory

        return TemporaryDirectory()
