from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import unittest
from hashlib import sha256
from contextlib import redirect_stderr, redirect_stdout
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

from evospec.cli import _parser, _version, main
from evospec.opencode_integration import MANIFEST, PLUGIN, _resource_bytes
from evospec.persistence import RecoveryError
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory


def _files(root: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }

def _specify_composed(workflow: WorkflowService) -> dict[str, object]:
    return workflow.continuity("specify", 0, "cli-test-session", {
        "title": "CLI Composed Feature",
        "outcome": "The Composed status is authoritative.",
        "criteria": [{
            "description": "The focused CLI checks pass.",
            "check_kind": "python-unittest",
            "check_target": "tests.test_cli",
        }],
        "increments": [{"title": "Read status", "outcome": "Show current authority."}],
        "tasks": [{
            "title": "Render the status projection",
            "description": "Keep status read-only.",
            "increment_index": 0,
            "criteria": [0],
        }],
        "plan": "Read Composed authority without recovery writes.",
    })

class CliTests(unittest.TestCase):
    def test_cli_exposes_only_retained_standalone_commands(self) -> None:
        parser = _parser()
        action = next(item for item in parser._actions if isinstance(item, argparse._SubParsersAction))
        self.assertEqual(set(action.choices), {"status", "doctor", "ui", "integrate"})

        with TemporaryDirectory(prefix="evospec-retired-cli-") as temporary:
            root = Path(temporary)
            before = _files(root)
            for command in (
                "init", "new", "change", "clarify", "continue", "review",
                "accept-slice", "upgrade-e1-schema",
            ):
                with self.subTest(command=command):
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exited:
                        main(("--project", temporary, command), io.StringIO())
                    self.assertEqual(exited.exception.code, 2)
            self.assertEqual(_files(root), before)

    def test_cli_version_option_prints_resolved_version(self) -> None:
        # Given: installed package metadata with a distinct release version
        output = io.StringIO()

        # When: the public CLI version option is invoked
        with patch("evospec.cli.metadata.version", return_value="9.8.7"), redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            _parser().parse_args(("--version",))

        # Then: argparse exits successfully after printing the resolved version
        self.assertEqual(exited.exception.code, 0)
        self.assertEqual(output.getvalue(), "9.8.7\n")

    def test_cli_short_version_option_prints_resolved_version(self) -> None:
        # Given: installed package metadata with a distinct release version
        output = io.StringIO()

        # When: the short public version option is invoked
        with patch("evospec.cli.metadata.version", return_value="9.8.7"), redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            _parser().parse_args(("-v",))

        # Then: argparse exits successfully after printing the resolved version
        self.assertEqual(exited.exception.code, 0)
        self.assertEqual(output.getvalue(), "9.8.7\n")

    def test_cli_version_uses_installed_package_metadata(self) -> None:
        # Given: installed package metadata with a distinct release version
        output = io.StringIO()

        # When: the version option is parsed
        with patch("evospec.cli.metadata.version", return_value="9.8.7"), redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            _parser().parse_args(("--version",))

        # Then: the console surface reports the installed package metadata version
        self.assertEqual(exited.exception.code, 0)
        self.assertEqual(output.getvalue(), "9.8.7\n")

    def test_cli_version_falls_back_to_source_package_metadata(self) -> None:
        # Given: a source checkout without installed package metadata
        with patch("evospec.cli.metadata.version", side_effect=metadata.PackageNotFoundError):

            # When: the CLI resolves its version
            version = _version()

        # Then: the canonical project metadata remains the source fallback
        self.assertEqual(version, "0.6.0")

    def test_cli_version_falls_back_when_installed_metadata_is_empty(self) -> None:
        # Given: an installed metadata provider with no usable version
        with patch("evospec.cli.metadata.version", return_value=None):

            # When: the CLI resolves its version
            version = _version()

        # Then: the canonical project metadata remains the source fallback
        self.assertEqual(version, "0.6.0")

    def test_doctor_reports_recovery_and_integration_states_without_mutation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            before = _files(root)

            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)
            self.assertEqual(_files(root), before)
            self.assertIn("Authority: UNINITIALIZED", output.getvalue())
            self.assertNotIn("revision 0", output.getvalue())
            self.assertIn("CLI: ACTION_REQUIRED", output.getvalue())
            self.assertIn("OpenCode: MISSING", output.getvalue())
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())

            _specify_composed(WorkflowService.open(root))
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("CLI: READY", output.getvalue())
            self.assertIn("Workflow: CLI Composed Feature / OPEN", output.getvalue())
            self.assertIn("OpenCode: MISSING", output.getvalue())
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())
            self.assertIn("Remediation: evospec integrate --refresh", output.getvalue())

            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            integrated_before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
            self.assertEqual(main(("--project", temporary, "doctor"), output), 0)
            self.assertEqual({path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}, integrated_before)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("CLI: READY", output.getvalue())
            self.assertIn("OpenCode: CURRENT", output.getvalue())
            self.assertIn("OpenCode readiness: READY", output.getvalue())

            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), output), 0)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("OpenCode: CURRENT", output.getvalue())

    def test_doctor_default_stdout_preserves_unicode_under_legacy_pipe_encoding(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "repository cafe\u0301 \u6f22\u5b57"
            root.mkdir()
            _ = _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", str(root), "integrate", "opencode"), io.StringIO()), 0)
            before = _files(root)
            repo = Path(__file__).resolve().parents[1]
            environment = os.environ.copy()
            _ = environment.pop("PYTHONUTF8", None)
            environment.update(PYTHONIOENCODING="cp1252", PYTHONDONTWRITEBYTECODE="1")

            # Prove the child process uses the intended legacy codec, regardless of the runner.
            encoding = subprocess.run(
                (sys.executable, "-c", "import sys; print(sys.stdout.encoding)"),
                capture_output=True,
                check=True,
                cwd=repo,
                env=environment,
            )
            self.assertEqual(encoding.stdout.splitlines(), [b"cp1252"])

            doctor = subprocess.run(
                (sys.executable, "-m", "evospec.cli", "--project", str(root), "doctor"),
                capture_output=True,
                check=False,
                cwd=repo,
                env=environment,
            )

            self.assertEqual(_files(root), before)
            self.assertEqual(
                doctor.returncode, 0,
                f"stdout={doctor.stdout!r}; stderr={doctor.stderr!r}",
            )
            doctor_output = doctor.stdout.decode("utf-8")
            resolved_project = str(root.resolve())
            self.assertIn("\u0301", resolved_project)
            self.assertIn("\u6f22\u5b57", resolved_project)
            self.assertIn(f"Project: USABLE {resolved_project}", doctor_output.splitlines())
            self.assertIn("Authority: COMPOSED revision 1", doctor_output)

    def test_doctor_rejects_corrupt_composed_authority_without_mutation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / ".evospec" / "continuity.json"
            state.parent.mkdir()
            state.write_bytes(b"not json composed authority")
            before = _files(root)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "doctor"), output), 2)

            self.assertEqual(_files(root), before)
            self.assertIn("Authority: REJECTED (CORRUPT_CONTINUITY)", output.getvalue())
            self.assertIn("CLI: BLOCKED", output.getvalue())
            self.assertIn("Readiness: BLOCKED", output.getvalue())

    def test_doctor_preserves_integration_diagnostics_when_composed_read_fails(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            before = _files(root)
            output = io.StringIO()

            with patch("evospec.cli._composed_status", side_effect=RecoveryError("injected read failure")):
                result = main(("--project", temporary, "doctor"), output)

            self.assertEqual(result, 2)
            self.assertIn("Authority: RECOVERY_REQUIRED", output.getvalue())
            self.assertIn("OpenCode: CURRENT", output.getvalue())
            self.assertIn("OpenCode readiness: READY", output.getvalue())
            self.assertIn("Workflow: UNAVAILABLE - Composed authority rejected (RECOVERY_REQUIRED)", output.getvalue())
            self.assertEqual(_files(root), before)

    def test_doctor_identifies_integrated_but_uninitialized_project(self) -> None:
        with TemporaryDirectory() as temporary:
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)

            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)

            self.assertIn("Authority: UNINITIALIZED", output.getvalue())
            self.assertIn("OpenCode: CURRENT", output.getvalue())

    def test_doctor_reports_stale_opencode_as_refresh_required_without_mutation(self) -> None:
        # Given: an initialized integration whose manifest-owned plugin is an older packaged version
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
            output = io.StringIO()

            updated = dict(_resource_bytes())
            updated[PLUGIN] += b"\n// newer packaged plugin\n"
            with patch("evospec.opencode_integration._resource_bytes", return_value=updated):
                # When: doctor observes an older but unmodified manifest-owned plugin
                exit_code = main(("--project", temporary, "doctor"), output)

            # Then: refresh is required and doctor leaves every byte unchanged
            self.assertEqual(exit_code, 1)
            self.assertIn("OpenCode: STALE", output.getvalue())
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())
            self.assertIn("Remediation: evospec integrate --refresh", output.getvalue())
            self.assertEqual(
                {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                before,
            )

    def test_doctor_reports_conflicted_opencode_as_blocked_without_mutation(self) -> None:
        # Given: initialized authority with an OpenCode resource that becomes conflicting
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            plugin = root / PLUGIN
            plugin.write_bytes(plugin.read_bytes() + b"\nstale\n")
            before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
            output = io.StringIO()

            # When: doctor observes the conflicting resource
            exit_code = main(("--project", temporary, "doctor"), output)

            # Then: blocked OpenCode state is exit 2, asks for manual review, and stays read-only
            self.assertEqual(exit_code, 2)
            self.assertIn("OpenCode: CONFLICT", output.getvalue())
            self.assertIn("OpenCode readiness: BLOCKED", output.getvalue())
            self.assertIn("Readiness: BLOCKED", output.getvalue())
            self.assertIn("Remediation: manual review required", output.getvalue())
            self.assertNotIn("Next: new", output.getvalue())
            self.assertEqual(
                {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                before,
            )

    def test_doctor_distinguishes_unowned_retired_conflict_from_owned_cleanup(self) -> None:
        retired = ".opencode/commands/evospec.init.md"
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / retired
            path.parent.mkdir(parents=True)
            path.write_bytes(b"unowned retired command\n")
            before = _files(root)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "doctor"), output), 2)

            self.assertIn("OpenCode: CONFLICT", output.getvalue())
            self.assertIn(f"OpenCode retired resources: RETIRED_CONFLICT {retired}", output.getvalue())
            self.assertEqual(_files(root), before)

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            path = root / retired
            path.write_bytes(b"owned retired command\n")
            manifest_path = root / MANIFEST
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(path.read_bytes()).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            before = _files(root)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)

            self.assertIn("OpenCode: STALE", output.getvalue())
            self.assertIn(f"OpenCode retired resources: RETIRED_OWNED {retired}", output.getvalue())
            self.assertEqual(_files(root), before)

    def test_status_renders_fresh_and_composed_projection_without_legacy_state(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "status"), output), 0)
            self.assertIn("Authority: UNINITIALIZED", output.getvalue())
            self.assertIn("Status: no Composed authority exists", output.getvalue())
            self.assertNotIn("Revision: 0", output.getvalue())

            composed = _specify_composed(WorkflowService.open(root))
            self.assertEqual(composed["mode"], "COMPOSED")
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "status"), output), 0)
            self.assertIn("Authority: COMPOSED", output.getvalue())
            self.assertIn(f"Revision: {composed['revision']}", output.getvalue())
            self.assertIn("Selected Feature: CLI Composed Feature", output.getvalue())
            self.assertIn("Feature acceptance: NOT_RECORDED", output.getvalue())
            self.assertIn("Criterion evidence:", output.getvalue())
            self.assertFalse((root / ".evospec" / "state.json").exists())

    def test_status_rejects_legacy_or_mixed_authority_without_mutation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / ".evospec" / "state.json"
            legacy.parent.mkdir()
            legacy.write_bytes(b"historical marker bytes")
            before = _files(root)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "status"), output), 2)

            self.assertIn("Authority: REJECTED (MIXED_AUTHORITY)", output.getvalue())
            self.assertEqual(_files(root), before)

    def test_cli_exposes_project_help_and_rejects_root(self) -> None:
        # Given: the public CLI parser and captured usage output
        parser = _parser()
        error = io.StringIO()

        # When: the renamed selector is inspected and its predecessor is supplied
        help_text = parser.format_help()
        with redirect_stderr(error), self.assertRaises(SystemExit) as exited:
            parser.parse_args(("--root", ".", "status"))

        # Then: only the documented project selector is accepted
        self.assertIn("--project PROJECT", help_text)
        self.assertIn("Project directory (default: current directory)", help_text)
        self.assertNotIn("--root", help_text)
        self.assertEqual(exited.exception.code, 2)
        self.assertIn("usage:", error.getvalue())

    def test_integrate_opencode_registers_provider_and_refresh_uses_registration(self) -> None:
        # Given: a project with no integration registry
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()

            # When: OpenCode is explicitly integrated then refreshed without a provider
            installed = main(("--project", temporary, "integrate", "opencode"), output)
            (root / ".opencode" / "plugins" / "evospec" / "index.ts").unlink()
            refreshed = main(("--project", temporary, "integrate", "--refresh"), output)

            # Then: the provider is durable and refresh dispatches it from the registry
            self.assertEqual(installed, 0)
            self.assertEqual(refreshed, 0)
            self.assertEqual(
                json.loads((root / ".evospec" / "integrations.json").read_text(encoding="utf-8")),
                {"providers": ["opencode"], "schema": 1},
            )
            self.assertTrue((root / ".opencode" / "plugins" / "evospec" / "index.ts").is_file())

    def test_integrate_remove_unregisters_provider(self) -> None:
        # Given: an explicitly registered OpenCode integration
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), output), 0)

            # When: the provider is removed
            removed = main(("--project", temporary, "integrate", "opencode", "--remove"), output)

            # Then: provider registration is removed with its managed resources
            self.assertEqual(removed, 0)
            self.assertEqual(
                json.loads((root / ".evospec" / "integrations.json").read_text(encoding="utf-8")),
                {"providers": [], "schema": 1},
            )
            self.assertFalse((root / ".opencode" / "plugins" / "evospec" / "index.ts").exists())

    def test_refresh_refuses_legacy_v1_resources_and_ignores_arbitrary_config(self) -> None:
        # Given: an unmanifested V1 resource and a separate project with only user configuration
        with TemporaryDirectory() as temporary, TemporaryDirectory() as unrelated_temporary:
            root = Path(temporary)
            unrelated = Path(unrelated_temporary)
            output = io.StringIO()
            legacy = root / ".opencode" / "tools" / "evospec.ts"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("// EvoSpec-managed: opencode-v1\nexport default {}\n", encoding="utf-8")
            arbitrary_config = unrelated / "opencode.json"
            arbitrary_config.write_text('{"instructions": []}\n', encoding="utf-8")
            legacy_before = legacy.read_bytes()
            config_before = arbitrary_config.read_bytes()

            # When: provider-less refresh observes V1 residue and arbitrary configuration
            refused = main(("--project", temporary, "integrate", "--refresh"), output)
            ignored = main(("--project", unrelated_temporary, "integrate", "--refresh"), output)

            # Then: V1 files remain untouched, while config alone neither adopts nor mutates OpenCode
            self.assertEqual(refused, 2)
            self.assertEqual(ignored, 0)
            self.assertEqual(legacy.read_bytes(), legacy_before)
            self.assertFalse((root / ".evospec" / "integrations.json").exists())
            self.assertFalse((unrelated / ".evospec" / "integrations.json").exists())
            self.assertEqual(arbitrary_config.read_bytes(), config_before)

    def test_refresh_does_not_adopt_clean_root_through_parent_alias(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            alias = root.parent / "missing-parent" / ".." / root.name
            self.assertEqual(alias.resolve(), root.resolve())
            output = io.StringIO()

            self.assertEqual(main(("--project", str(alias), "integrate", "--refresh"), output), 0)

            self.assertEqual(output.getvalue().strip(), "CURRENT")
            self.assertFalse((root / ".evospec" / "integrations.json").exists())
            self.assertFalse((root / ".opencode").exists())

    def test_integrate_rejects_provider_with_refresh(self) -> None:
        # Given: the public CLI facade
        output = io.StringIO()

        # When/Then: refresh cannot be combined with an explicit provider
        with self.assertRaises(SystemExit):
            main(("integrate", "opencode", "--refresh"), output)

    def test_integrate_rejects_refresh_with_remove_without_mutation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / "user-resource.md"
            legacy.write_text("user-owned\n", encoding="utf-8")
            before = legacy.read_bytes()
            with self.assertRaises(SystemExit) as exited:
                main(("--project", temporary, "integrate", "--refresh", "--remove"), io.StringIO())

            self.assertEqual(exited.exception.code, 2)
            self.assertEqual(legacy.read_bytes(), before)
            self.assertFalse((root / ".evospec" / "integrations.json").exists())
