from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from hashlib import sha256
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from evospec.cli import _parser, main
from evospec.opencode_integration import (
    MANIFEST, PLUGIN, IntegrationRegistry, OpenCodeIntegrationProvider, _agent_command, _resource_bytes, project_directory_id,
)
from evospec.persistence import (
    RecoveryError, _WindowsACLRejected, assert_windows_private_acl, load_integration_index, save_integration_providers,
    update_integration_index,
)
from evospec.version import source_version
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home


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

class WindowsAclTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows ctypes interface with modeled ACL metadata")
    def test_windows_acl_owner_matrix(self) -> None:
        import ctypes as c
        from ctypes import wintypes as w

        user, admin, system, other = 1, 2, 3, 4
        sid_text = {
            user: w.LPWSTR("S-1-5-21-0-0-0-107"),
            admin: w.LPWSTR("S-1-5-32-544"),
            system: w.LPWSTR("S-1-5-18"),
            other: w.LPWSTR("S-1-5-11"),
        }
        acl = c.create_string_buffer(b"\x02\x00\x18\x00\x01\x00\x00\x00")
        ace = c.create_string_buffer(b"\x00\x00\x10\x00\x02\x00\x00\x00")

        def set_pointer(output: c.Array[c.c_char] | c._CArgObject, value: int | None) -> None:
            c.cast(output, c.POINTER(c.c_void_p))[0] = value

        def token_info(_token, kind, buffer, _size, returned):
            self.assertEqual(kind, 1)  # TokenUser, not TokenOwner.
            c.cast(returned, c.POINTER(w.DWORD))[0] = 64
            if buffer is None:
                return False
            set_pointer(buffer, user)
            return True

        def sid_string(sid, output):
            set_pointer(output, c.cast(sid_text[sid.value], c.c_void_p).value)
            return True

        def security_info(_target, _kind, _flags, owner_out, _group, acl_out, _sacl, _record):
            set_pointer(owner_out, owner)
            set_pointer(acl_out, c.cast(acl, c.c_void_p).value if has_dacl else None)
            return 0

        def get_ace(_acl, _index, output):
            set_pointer(output, c.cast(ace, c.c_void_p).value)
            return True

        with patch.object(c, "WinDLL") as dll:
            native = dll.return_value
            native.GetTokenInformation.side_effect = token_info
            native.ConvertSidToStringSidW.side_effect = sid_string
            native.GetNamedSecurityInfoW.side_effect = security_info
            native.GetAce.side_effect = get_ace
            # The modeled applicable allow ACE grants a mutation right.
            ace_address = c.cast(ace, c.c_void_p).value
            if ace_address is None:
                self.fail("modeled ACE buffer has no address")
            ace_sid_offset = ace_address + 8
            path = Path("fixture-profile/private-index")
            private = {"allow_admin_owner": True}
            for owner, options, has_dacl, grantee, reason in (
                (user, {}, True, admin, None),
                (user, private, True, admin, None),
                (admin, private, True, admin, None),
                (admin, {}, True, admin, "Windows ACL owner mismatch"),
                (system, private, True, admin, "Windows ACL owner mismatch"),
                (other, private, True, admin, "Windows ACL owner mismatch"),
                (admin, private, False, admin, "unsafe Windows ACL: null DACL"),
                (admin, private, True, other, "unsafe Windows ACL: write grant to an untrusted principal"),
            ):
                with self.subTest(owner=owner, options=options, has_dacl=has_dacl, grantee=grantee):
                    sid_text[ace_sid_offset] = sid_text[grantee]
                    if reason is None:
                        assert_windows_private_acl(path, **options)
                    else:
                        with self.assertRaises(OSError) as rejected:
                            assert_windows_private_acl(path, **options)
                        self.assertEqual(str(rejected.exception), reason)


class CliTests(unittest.TestCase):
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self.index_home: Path

    def _use_private_profile(self) -> None:
        self.index_home = private_fixture_home(Path(self.enterContext(TemporaryDirectory(prefix="evospec-index-home-"))))
        self.enterContext(patch.dict(
            os.environ, HOME=str(self.index_home), USERPROFILE=str(self.index_home), LOCALAPPDATA=str(self.index_home),
        ))

    def test_cli_exposes_only_retained_standalone_commands(self) -> None:
        parser = _parser()
        action = next(item for item in parser._actions if isinstance(item, argparse._SubParsersAction))
        self.assertEqual(set(action.choices), {"status", "doctor", "integrate", "version", "update", "upgrade"})

        with TemporaryDirectory(prefix="evospec-retired-cli-") as temporary:
            root = Path(temporary)
            before = _files(root)
            for command in (
                "init", "new", "change", "clarify", "continue", "review",
                "accept-slice", "upgrade-e1-schema", "uninstall", "ui",
            ):
                with self.subTest(command=command):
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exited:
                        main(("--project", temporary, command), io.StringIO())
                    self.assertEqual(exited.exception.code, 2)
            self.assertEqual(_files(root), before)

    def test_global_doctor_reports_runtime_without_project_or_network(self) -> None:
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        (home / ".opencode").mkdir()
        consumer = home / "outside-project"
        consumer.mkdir()
        isolated_profile = home / "isolated-profile"
        isolated_profile.mkdir()
        prior = Path.cwd()
        with (
            patch.object(Path, "home", return_value=isolated_profile),
            patch("socket.getaddrinfo") as resolve,
            patch("evospec.cli.WorkflowService.open") as project,
        ):
            try:
                os.chdir(consumer)
                output = io.StringIO()
                self.assertEqual(main(("doctor",), output), 0)
                self.assertIn(f"Runtime: evospec {source_version(Path(__file__).resolve().parents[1])}\n", output.getvalue())
                self.assertIn("Project: not selected", output.getvalue())
                self.assertIn("runtime only", output.getvalue())
            finally:
                os.chdir(prior)
            project.assert_not_called()
            resolve.assert_not_called()
        self.assertEqual(list(consumer.iterdir()), [])

    def test_nested_doctor_uses_nearest_project_and_respects_explicit_root(self) -> None:
        with TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            (parent / ".opencode").mkdir()
            project = parent / "worktree"
            child = project / "src" / "component"
            child.mkdir(parents=True)
            # Worktrees use a file, not necessarily a .git directory.
            _ = (project / ".git").write_text("worktree marker\n", encoding="utf-8")
            _ = _specify_composed(WorkflowService.open(project))
            before = _files(parent)
            previous = Path.cwd()
            try:
                os.chdir(child)
                discovered = io.StringIO()
                self.assertEqual(main(("doctor",), discovered), 1)
                self.assertIn(f"Project: USABLE {project}", discovered.getvalue())
                self.assertIn("Authority: COMPOSED", discovered.getvalue())
                explicit = io.StringIO()
                self.assertEqual(main(("--project", str(parent), "doctor"), explicit), 1)
                self.assertIn(f"Project: USABLE {parent}\n", explicit.getvalue())
                self.assertIn("Authority: UNINITIALIZED", explicit.getvalue())
            finally:
                os.chdir(previous)
            self.assertEqual(_files(parent), before)

    def test_doctor_blocks_unverifiable_binding_and_preserves_authority_diagnostics(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _ = _specify_composed(WorkflowService.open(root))
            before = _files(root)
            with patch.object(sys, "executable", str(root / "missing-python")):
                with self.assertRaisesRegex(OSError, "resolvable Python executable"):
                    _agent_command()
                output = io.StringIO()
                self.assertEqual(main(("--project", temporary, "doctor"), output), 2)
            self.assertIn("OpenCode binding: UNAVAILABLE", output.getvalue())
            self.assertIn("Authority: COMPOSED", output.getvalue())
            self.assertIn("Readiness: BLOCKED", output.getvalue())
            self.assertEqual(_files(root), before)

    def test_update_aliases_only_print_guidance(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        with (
            patch("subprocess.run") as run,
            patch("socket.getaddrinfo") as resolve,
            patch("evospec.cli.WorkflowService.open") as project,
        ):
            messages: list[str] = []
            for alias in ("update", "upgrade"):
                output = io.StringIO()
                self.assertEqual(main((alias,), output), 0)
                messages.append(output.getvalue())
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exited:
                    main(("--project", str(root), alias), io.StringIO())
                self.assertEqual(exited.exception.code, 2)
            self.assertEqual(messages[0], messages[1])
            self.assertIn("uv tool install --no-index <newer-wheel-URL>", messages[0])
            self.assertIn("evospec integrate --refresh", messages[0])
            run.assert_not_called()
            resolve.assert_not_called()
            project.assert_not_called()
        self.assertEqual(list(root.iterdir()), [])

    def test_version_aliases_are_exact_and_offline_from_consumer_directory(self) -> None:
        expected = source_version(Path(__file__).resolve().parents[1]) + "\n"
        with TemporaryDirectory() as temporary, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary)
            (root / ".project-version").write_bytes(b"v9.8.7")
            before = _files(root)
            prior = Path.cwd()
            try:
                os.chdir(temporary)
                for argument in ("version", "--version", "-v"):
                    output = io.StringIO()
                    with self.subTest(argument=argument), redirect_stdout(output):
                        if argument == "version":
                            self.assertEqual(main((argument,)), 0)
                        else:
                            with self.assertRaises(SystemExit) as exited:
                                main((argument,))
                            self.assertEqual(exited.exception.code, 0)
                    self.assertEqual(output.getvalue(), expected)
            finally:
                os.chdir(prior)
            resolve.assert_not_called()
            self.assertEqual(_files(root), before)

    def test_explicit_refresh_replaces_manifest_owned_portable_binding_only(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            portable = root.parent / ("evospec-agent.exe" if os.name == "nt" else "evospec-agent")
            with patch("evospec.opencode_integration._agent_command", return_value=(str(portable),)):
                self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            _ = _specify_composed(WorkflowService.open(root))
            foreign = root / ".opencode" / "commands" / "user.md"
            _ = foreign.write_bytes(b"user-owned command")
            before = _files(root)
            self.assertIn(json.dumps([str(portable)]).encode(), before[Path(PLUGIN)])
            diagnose = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), diagnose), 1)
            self.assertIn("OpenCode: OUTDATED", diagnose.getvalue())
            self.assertEqual(_files(root), before)
            self.assertEqual(main(("--project", temporary, "integrate", "--refresh"), io.StringIO()), 0)
            after = _files(root)
            self.assertEqual(after.keys(), before.keys())
            self.assertEqual({path for path in after if before[path] != after[path]}, {Path(PLUGIN), Path(MANIFEST)})
            self.assertIn(json.dumps(_agent_command()).encode(), after[Path(PLUGIN)])

    def test_doctor_reports_recovery_and_integration_states_without_mutation(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            before = _files(root)

            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)
            self.assertEqual(_files(root), before)
            self.assertIn("Authority: UNINITIALIZED", output.getvalue())
            self.assertNotIn("revision 0", output.getvalue())
            self.assertIn("CLI: READY", output.getvalue())
            self.assertIn("OpenCode: NOT INTEGRATED", output.getvalue())
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())

            _specify_composed(WorkflowService.open(root))
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), output), 1)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("CLI: READY", output.getvalue())
            self.assertIn("Workflow: CLI Composed Feature / OPEN", output.getvalue())
            self.assertIn("OpenCode: NOT INTEGRATED", output.getvalue())
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())
            self.assertIn("Remediation: evospec integrate opencode", output.getvalue())

            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            integrated_before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
            self.assertEqual(main(("--project", temporary, "doctor"), output), 0)
            self.assertEqual({path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}, integrated_before)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("CLI: READY", output.getvalue())
            self.assertIn("OpenCode: UP TO DATE", output.getvalue())
            self.assertIn("OpenCode readiness: READY", output.getvalue())

            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), output), 0)
            self.assertIn("Authority: COMPOSED revision 1", output.getvalue())
            self.assertIn("OpenCode: UP TO DATE", output.getvalue())

    def test_doctor_default_stdout_preserves_unicode_under_legacy_pipe_encoding(self) -> None:
        self._use_private_profile()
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
        self._use_private_profile()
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
        self._use_private_profile()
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
            self.assertIn("OpenCode: UP TO DATE", output.getvalue())
            self.assertIn("OpenCode readiness: READY", output.getvalue())
            self.assertIn("Workflow: UNAVAILABLE - Composed authority rejected (RECOVERY_REQUIRED)", output.getvalue())
            self.assertEqual(_files(root), before)

    def test_doctor_identifies_integrated_but_uninitialized_project(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)

            self.assertEqual(main(("--project", temporary, "doctor"), output), 0)

            self.assertIn("Authority: UNINITIALIZED", output.getvalue())
            self.assertIn("OpenCode: UP TO DATE", output.getvalue())
            self.assertIn("Workflow: not started", output.getvalue())
            self.assertIn("Readiness: READY", output.getvalue())
            self.assertNotIn("Remediation:", output.getvalue())

    def test_locator_acl_failure_explains_stage_without_undoing_local_integration(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            project = ("--project", temporary)
            for reason, expected_result in (
                ("Windows ACL owner mismatch", PLUGIN),
                ("unsafe Windows ACL: write grant to an untrusted principal", "CURRENT"),
            ):
                with self.subTest(reason=reason), patch(
                    "evospec.persistence.assert_windows_private_acl", side_effect=_WindowsACLRejected(reason),
                ):
                    applied, listing, batch = io.StringIO(), io.StringIO(), io.StringIO()
                    self.assertEqual(main((*project, "integrate", "opencode"), applied), 0)
                    self.assertEqual(main(("integrate", "list"), listing), 2)
                    self.assertEqual(main(("integrate", "update"), batch), 2)
                    rejection = f"integration index profile directory rejected: {reason}"
                    warning, result_line = applied.getvalue().splitlines()
                    self.assertTrue(
                        warning.startswith(f"WARNING project operation completed; inventory not confirmed: {rejection}"),
                    )
                    self.assertIn(expected_result, result_line.split(" | "))
                    for result in (listing, batch):
                        self.assertTrue(result.getvalue().startswith(f"ERROR {rejection}"))
                    for result in (applied, listing, batch):
                        self.assertNotIn(str(self.index_home), result.getvalue())
                    self.assertEqual(_files(self.index_home), {})
            inspected = OpenCodeIntegrationProvider().inspect(Path(temporary))
            self.assertEqual(inspected.state, "CURRENT")

    def test_doctor_reports_stale_opencode_as_refresh_required_without_mutation(self) -> None:
        self._use_private_profile()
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
            self.assertIn("OpenCode: OUTDATED", output.getvalue())
            self.assertIn(
                "Your project's EvoSpec integration is outdated. Update it to use the installed EvoSpec version.",
                output.getvalue().splitlines(),
            )
            self.assertIn("OpenCode readiness: REFRESH_REQUIRED", output.getvalue())
            self.assertIn("Remediation: evospec integrate --refresh", output.getvalue())
            self.assertEqual(
                {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                before,
            )

    def test_doctor_reports_conflicted_opencode_as_blocked_without_mutation(self) -> None:
        self._use_private_profile()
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
            self.assertIn("OpenCode: CONFLICT DETECTED", output.getvalue())
            self.assertIn("OpenCode readiness: BLOCKED", output.getvalue())
            self.assertIn("Readiness: BLOCKED", output.getvalue())
            self.assertIn("Remediation: manual review required", output.getvalue())
            self.assertNotIn("Next: new", output.getvalue())
            self.assertEqual(
                {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                before,
            )

    def test_doctor_distinguishes_unowned_retired_conflict_from_owned_cleanup(self) -> None:
        self._use_private_profile()
        retired = ".opencode/commands/evospec.init.md"
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / retired
            path.parent.mkdir(parents=True)
            path.write_bytes(b"unowned retired command\n")
            before = _files(root)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "doctor"), output), 2)

            self.assertIn("OpenCode: CONFLICT DETECTED", output.getvalue())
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

            self.assertIn("OpenCode: OUTDATED", output.getvalue())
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
        self._use_private_profile()
        # Given: a project with no integration registry
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()

            self.assertEqual(main(("--project", temporary, "integrate", "opencode", "--dry-run"), output), 0)
            self.assertEqual(main(("integrate", "list"), output), 0)
            self.assertEqual(list(root.iterdir()), [])
            self.assertEqual(list(self.index_home.iterdir()), [])

            # When: OpenCode is explicitly integrated then refreshed without a provider
            installed = main(("--project", temporary, "integrate", "opencode"), output)
            (root / ".opencode" / "plugins" / "evospec" / "index.ts").unlink()
            refreshed = main(("--project", temporary, "integrate", "--refresh"), output)

            # Then: the provider is durable and refresh dispatches it from the registry
            self.assertEqual(installed, 0)
            self.assertEqual(refreshed, 0)
            self.assertEqual(set(load_integration_index()), {root.resolve()})
            self.assertEqual(
                json.loads((root / ".evospec" / "integrations.json").read_text(encoding="utf-8")),
                {"providers": ["opencode"], "schema": 1},
            )
            self.assertTrue((root / ".opencode" / "plugins" / "evospec" / "index.ts").is_file())

    def test_integrate_remove_unregisters_provider(self) -> None:
        self._use_private_profile()
        # Given: an explicitly registered OpenCode integration
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), output), 0)

            # When: the provider is removed
            removed = main(("--project", temporary, "integrate", "opencode", "--remove"), output)

            # Then: provider registration is removed with its managed resources
            self.assertEqual(removed, 0)
            self.assertEqual(load_integration_index(), {})
            self.assertEqual(
                json.loads((root / ".evospec" / "integrations.json").read_text(encoding="utf-8")),
                {"providers": [], "schema": 1},
            )
            self.assertFalse((root / ".opencode" / "plugins" / "evospec" / "index.ts").exists())

    def test_refresh_refuses_legacy_v1_resources_and_ignores_arbitrary_config(self) -> None:
        self._use_private_profile()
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
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            alias = root.parent / "missing-parent" / ".." / root.name
            self.assertEqual(alias.resolve(), root.resolve())
            output = io.StringIO()

            self.assertEqual(main(("--project", str(alias), "integrate", "--refresh"), output), 0)

            self.assertEqual(output.getvalue().strip(), "CURRENT")
            self.assertFalse((root / ".evospec" / "integrations.json").exists())
            self.assertFalse((root / ".opencode").exists())

    def test_local_refresh_enrolls_existing_integration_but_dry_run_does_not(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            registry = IntegrationRegistry((OpenCodeIntegrationProvider(),))
            self.assertEqual(registry.integrate(root, "opencode", dry_run=False, remove=False).conflicts, ())
            before = _files(root)
            refresh = ("--project", str(root), "integrate", "--refresh")
            self.assertEqual(main((*refresh, "--dry-run"), io.StringIO()), 0)
            self.assertEqual(list(self.index_home.iterdir()), [])
            self.assertEqual(main(refresh, io.StringIO()), 0)
            self.assertEqual(set(load_integration_index()), {root})
            self.assertEqual(_files(root), before)

    def test_batch_refresh_preserves_unsafe_roots_and_continues(self) -> None:
        self._use_private_profile()
        parent = Path(self.enterContext(TemporaryDirectory())).resolve()
        missing, reoccupied, conflict, incomplete, unregistered, valid = (
            parent / name for name in ("a-absent", "b-reoccupied", "c-edited", "d-incomplete", "e-unregistered", "z-current")
        )
        for root in (missing, reoccupied, conflict, incomplete, unregistered, valid):
            root.mkdir()
            if root == valid:
                _specify_composed(WorkflowService.open(root))
            self.assertEqual(main(("--project", str(root), "integrate", "opencode"), io.StringIO()), 0)
        missing.rename(parent / "moved-absent")
        moved = reoccupied.rename(parent / "moved-reoccupied")
        shutil.copytree(moved, reoccupied)
        (conflict / PLUGIN).write_bytes(b"locally changed")
        (incomplete / PLUGIN).unlink()
        (unregistered / ".evospec/integrations.json").unlink()
        before = _files(parent)
        index_before = _files(self.index_home)
        updated = _resource_bytes()
        updated[PLUGIN] += b"\n// updated packaged plugin\n"
        with patch("evospec.opencode_integration._resource_bytes", return_value=updated):
            listing = io.StringIO()
            self.assertEqual(main(("integrate", "list"), listing), 0)
            self.assertIn(f"{valid}: OUTDATED", listing.getvalue())
            self.assertIn(f"{conflict}: CONFLICT DETECTED", listing.getvalue())
            dry_run = io.StringIO()
            self.assertEqual(main(("integrate", "update", "--dry-run"), dry_run), 2)
            self.assertIn(f"{valid}: WOULD REFRESH", dry_run.getvalue())
            self.assertEqual(_files(parent), before)
            self.assertEqual(_files(self.index_home), index_before)
            output = io.StringIO()
            self.assertEqual(main(("integrate", "update"), output), 2)
            for skipped in (missing, reoccupied, conflict, incomplete, unregistered):
                self.assertIn(f"{skipped}: SKIPPED", output.getvalue())
            self.assertIn(f"{valid}: REFRESHED", output.getvalue())
        after = _files(parent)
        changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        self.assertEqual(changed, {Path(valid.name) / name for name in (PLUGIN, MANIFEST)})
        self.assertEqual((valid / PLUGIN).read_bytes(), updated[PLUGIN])
        self.assertEqual(_files(self.index_home), index_before)

    def test_batch_refresh_adds_new_commands_but_rejects_missing_owned_commands(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            healthy, damaged = parent / "healthy", parent / "damaged"
            prefix = ".opencode/commands/evospec."
            added = {f"{prefix}{name}.md" for name in ("review", "converge", "complete", "list")}
            retired = {f"{prefix}{name}.md" for name in ("tasks", "verify", "pause", "close")}
            candidate = _resource_bytes()
            previous = {path: content for path, content in candidate.items() if path not in added}
            previous.update({path: f"previous {path}\n".encode() for path in retired})
            with patch("evospec.opencode_integration._resource_bytes", return_value=previous), patch(
                "evospec.opencode_integration._RETIRED_RESOURCES", frozenset(),
            ):
                for root in (healthy, damaged):
                    root.mkdir()
                    self.assertEqual(main(("--project", str(root), "integrate", "opencode"), io.StringIO()), 0)

            missing = f"{prefix}status.md"
            (damaged / missing).unlink()
            before = _files(parent)
            index_before = _files(self.index_home)
            dry_run, applied = io.StringIO(), io.StringIO()
            self.assertEqual(main(("integrate", "update", "--dry-run"), dry_run), 2)
            self.assertIn(f"{healthy}: WOULD REFRESH", dry_run.getvalue())
            self.assertIn(f"{damaged}: SKIPPED", dry_run.getvalue())
            self.assertIn(missing, dry_run.getvalue())
            self.assertEqual(_files(parent), before)
            self.assertEqual(_files(self.index_home), index_before)

            self.assertEqual(main(("integrate", "update"), applied), 2)
            self.assertIn(f"{healthy}: REFRESHED", applied.getvalue())
            self.assertIn(f"{damaged}: SKIPPED", applied.getvalue())
            after = _files(parent)
            changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
            self.assertEqual(changed, {Path(healthy.name) / path for path in added | retired | {MANIFEST}})
            for path in added:
                self.assertEqual((healthy / path).read_bytes(), candidate[path])
            self.assertEqual(_files(self.index_home), index_before)

    def test_batch_refuses_unsafe_locator_and_requires_independent_ownership(self) -> None:
        self._use_private_profile()
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        save_integration_providers(root, {"opencode"})
        directory = project_directory_id(root)
        registration = (root / ".evospec/integrations.json").lstat()
        entry = (*directory, registration.st_dev, registration.st_ino, registration.st_ctime_ns)
        with patch("evospec.persistence.assert_windows_private_acl", wraps=assert_windows_private_acl) as acl:
            update_integration_index(root, directory, entry)
            self.assertEqual(set(load_integration_index()), {root})
        index = next(self.index_home.rglob("projects.json"))
        lock = index.with_name("projects.lock")
        ancestors = {path for path in index.parent.parents if path.is_relative_to(self.index_home)}
        self.assertEqual(acl.call_args_list[0].args, (self.index_home,))
        self.assertEqual(
            {(check.args[0], check.kwargs["allow_admin_owner"]) for check in acl.call_args_list},
            {(path, False) for path in ancestors} | {(path, True) for path in (index.parent, index, lock)},
        )
        self.assertEqual({index, lock}, {
            check.args[0] for check in acl.call_args_list if "descriptor" in check.kwargs
        })
        before = _files(root)
        output = io.StringIO()
        self.assertEqual(main(("integrate", "update"), output), 2)
        self.assertIn(f"unsafe or missing resources: {MANIFEST}", output.getvalue())
        self.assertEqual(_files(root), before)
        if os.name == "posix":
            index.chmod(0o666)
            with patch("evospec.cli.check_indexed_project") as inspect_root:
                self.assertEqual(main(("integrate", "list"), io.StringIO()), 2)
                inspect_root.assert_not_called()
        else:
            def refuse_locator(
                path: Path, *, descriptor: int | None = None, allow_admin_owner: bool = False,
            ) -> None:
                if path == index:
                    raise OSError("fixture: unsafe index ACL")
                assert_windows_private_acl(path, descriptor=descriptor, allow_admin_owner=allow_admin_owner)

            with (
                patch("evospec.persistence.assert_windows_private_acl", side_effect=refuse_locator),
                patch("evospec.cli.check_indexed_project") as inspect_root,
            ):
                self.assertEqual(main(("integrate", "list"), io.StringIO()), 2)
                inspect_root.assert_not_called()
        self.assertEqual(_files(root), before)

    def test_worktrees_enroll_separately_and_switching_branch_keeps_the_locator(self) -> None:
        git = shutil.which("git")
        if git is None:
            self.skipTest("Git is required for the disposable worktree fixture")
        self._use_private_profile()
        parent = Path(self.enterContext(TemporaryDirectory())).resolve()
        root, linked = parent / "project", parent / "linked"
        root.mkdir()
        environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ}
        environment.update(
            HOME=str(self.index_home), LOCALAPPDATA=str(self.index_home),
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
        )

        def run_git(*arguments: str) -> None:
            subprocess.run((git, *arguments), cwd=root, env=environment, capture_output=True, check=True, timeout=30)

        run_git("init", "--template=", "-b", "primary")
        run_git("commit", "--allow-empty", "-m", "Baseline")
        run_git("worktree", "add", "-b", "linked", str(linked))
        self.assertEqual(main(("--project", str(root), "integrate", "opencode"), io.StringIO()), 0)
        identity = load_integration_index()
        self.assertEqual(set(identity), {root})
        self.assertFalse((linked / ".evospec").exists())
        run_git("switch", "-c", "other")
        (root / "branch-data").write_bytes(b"changed root directory contents")
        run_git("add", "branch-data")
        run_git("commit", "-m", "Branch data")
        run_git("switch", "primary")
        self.assertFalse((root / "branch-data").exists())
        output = io.StringIO()
        self.assertEqual(main(("integrate", "list"), output), 0)
        self.assertIn(f"{root}: UP TO DATE", output.getvalue())
        self.assertEqual(load_integration_index(), identity)
        self.assertEqual(main(("--project", str(linked), "integrate", "opencode"), io.StringIO()), 0)
        self.assertEqual(set(load_integration_index()), {root, linked})
        self.assertFalse((linked / ".evospec/continuity.json").exists())

    def test_doctor_reports_unverifiable_manifest_offline_without_writes(self) -> None:
        self._use_private_profile()
        with TemporaryDirectory() as temporary, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary)
            self.assertEqual(main(("--project", temporary, "integrate", "opencode"), io.StringIO()), 0)
            (root / MANIFEST).write_bytes(b"not an ownership manifest")
            before, index_before = _files(root), _files(self.index_home)
            output = io.StringIO()
            self.assertEqual(main(("--project", temporary, "doctor"), output), 2)
            self.assertIn("OpenCode: UNABLE TO VERIFY", output.getvalue())
            self.assertIn("manual review required", output.getvalue())
            resolve.assert_not_called()
            self.assertEqual(_files(root), before)
            self.assertEqual(_files(self.index_home), index_before)

    def test_integrate_rejects_provider_with_refresh(self) -> None:
        self._use_private_profile()
        # Given: the public CLI facade
        output = io.StringIO()

        # When/Then: refresh cannot be combined with an explicit provider
        with self.assertRaises(SystemExit):
            main(("integrate", "opencode", "--refresh"), output)

    def test_integrate_rejects_redundant_batch_and_project_selection(self) -> None:
        self._use_private_profile()
        for command in (
            ("integrate", "--refresh", "--all"),
            ("--project", ".", "integrate", "update"),
            ("integrate", "update", "--refresh"),
            ("integrate", "update", "--remove"),
        ):
            with self.subTest(command=command), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exited:
                main(command, io.StringIO())
            self.assertEqual(exited.exception.code, 2)
        self.assertEqual(list(self.index_home.iterdir()), [])

    def test_integrate_rejects_refresh_with_remove_without_mutation(self) -> None:
        self._use_private_profile()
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
