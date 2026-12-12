from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Final
from unittest.mock import patch

from tests import installed_runtime_smoke
from tests._tempdir import TemporaryDirectory

ROOT: Final = Path(__file__).parents[1]
WORKFLOW: Final = ROOT / ".github" / "workflows" / "phase4c-validation.yml"
QUALIFICATION: Final = WORKFLOW.with_name("phase4c-qualification.yml")


def job_block(workflow: Path, name: str) -> str:
    text = workflow.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    match = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:|\Z)", text)
    assert match is not None, f"Missing job in {workflow.name}: {name}"
    return match.group(1)


def selected_test_ids(selectors: list[str]) -> list[str]:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(selectors)
    if loader.errors:
        raise AssertionError(loader.errors)

    def flatten(group: unittest.TestSuite) -> list[str]:
        ids: list[str] = []
        for test in group:
            if isinstance(test, unittest.TestSuite):
                ids.extend(flatten(test))
            else:
                ids.append(test.id())
        return ids

    return flatten(suite)


class Phase4CValidationWorkflowTests(unittest.TestCase):
    def test_triggers_manual_input_and_permissions(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        triggers = workflow.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        # Workflow-level filters would leave required PR checks pending.
        automatic, manual = triggers.split("  workflow_dispatch:\n", 1)
        self.assertEqual(automatic, "  pull_request:\n  push:\n    branches: [master]\n")
        smoke = manual.split("      smoke_only:\n", 1)[1]
        for field in ("type: boolean", "required: true", "default: false"):
            self.assertIn(field, smoke)
        qualification = QUALIFICATION.read_text(encoding="utf-8")
        qualification_triggers = qualification.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(
            qualification_triggers.strip("\n"),
            '  push:\n    tags: ["v*"]\n  workflow_call:',
        )
        for text in (workflow, qualification):
            for removed in ("runner_target", "RUNNER_TARGET", "self-hosted", "pull_request_target"):
                self.assertNotIn(removed, text)
            self.assertIn("permissions:\n  contents: read", text)
            self.assertNotIn("contents: write", text)

    def test_all_jobs_use_hosted_runners_and_keep_check_names(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        qualification = QUALIFICATION.read_text(encoding="utf-8")
        self.assertTrue(workflow.startswith("name: Phase 4C validation\n"))
        self.assertTrue(qualification.startswith("name: Phase 4C qualification\n"))
        for path, text, checks in (
            (WORKFLOW, workflow, (
                ("runner-smoke", "Linux runner smoke", "ubuntu-22.04"),
                ("windows-runner-smoke", "Windows runner smoke", "windows-2022"),
                ("validate", "${{ matrix.os }} / Python ${{ matrix.python }}", "${{ matrix.os }}"),
                ("full-qualification", "Full qualification", None),
            )),
            (QUALIFICATION, qualification, (
                ("release-identity", "Exact release tag identity", "ubuntu-22.04"),
                ("build-distribution", "Assemble distribution input", "ubuntu-22.04"),
                ("full-validation", "Full suite / ${{ matrix.os }} / ${{ matrix.shard }} / Python ${{ matrix.python }}", "${{ matrix.os }}"),
                ("release-candidate", "Release candidate", "ubuntu-22.04"),
            )),
        ):
            jobs = text.split("\njobs:\n", 1)[1]
            self.assertEqual(re.findall(r"(?m)^  ([\w-]+):$", jobs), [job for job, _, _ in checks])
            for job, name, runner in checks:
                block = job_block(path, job)
                self.assertEqual(re.findall(r"(?m)^    name: (.+)$", block), [name])
                self.assertEqual(re.findall(r"(?m)^    runs-on: (.+)$", block), [runner] if runner else [])
        ordinary = job_block(WORKFLOW, "validate")
        self.assertIn("fail-fast: false", ordinary)
        self.assertIn("os: [ubuntu-22.04, windows-2022]", ordinary)
        self.assertIn('python: ["3.11"]', ordinary)
        full = job_block(QUALIFICATION, "full-validation")
        strategy = full.split("    strategy:\n", 1)[1].split("    steps:\n", 1)[0]
        self.assertEqual(
            strategy,
            "      fail-fast: false\n      matrix:\n        include:\n"
            '          - { os: ubuntu-22.04, python: "3.11", shard: linux, qualify: true }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-a, qualify: false }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-b, qualify: false }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-c, qualify: true }\n',
        )

    def test_ordinary_matrix_runs_only_the_explicit_source_subset(self) -> None:
        validate = job_block(WORKFLOW, "validate")
        self.assertEqual(
            re.findall(r"(?m)^    if: (.+)$", validate),
            ["${{ github.event_name != 'workflow_dispatch' }}"],
        )
        self.assertNotRegex(validate, r"(?m)^    needs:|continue-on-error:|fetch-depth: 0|fetch-tags: true")
        self.assertEqual(validate.count("      - "), 3)
        command = validate.split("        run: >-\n", 1)[1].split()
        self.assertEqual(
            command,
            (
                "uv run --no-project --python ${{ matrix.python }} python -B -m unittest -v "
                "tests.test_domain tests.test_acceptance tests.test_authority_surface "
                "tests.test_agent_protocol tests.test_release_assets tests.test_phase4c_validation_workflow"
            ).split(),
        )

    def test_manual_smokes_verify_hosted_environment_os_and_architecture(self) -> None:
        linux = job_block(WORKFLOW, "runner-smoke")
        windows = job_block(WORKFLOW, "windows-runner-smoke")
        gate = "if: ${{ github.event_name == 'workflow_dispatch' && inputs.smoke_only }}"
        for job in (linux, windows):
            self.assertIn(gate, job)
            self.assertIn("timeout-minutes: 5", job)
            self.assertEqual(job.count("      - name:"), 1)
            self.assertNotRegex(job, r"uses:|needs:|checkout|install|build|upload|assemble|secrets\.")
            for variable, context in (("RUNNER_OS", "os"), ("RUNNER_ARCH", "arch"), ("RUNNER_ENVIRONMENT", "environment"), ("RUNNER_NAME", "name")):
                self.assertIn(f"{variable}: ${{{{ runner.{context} }}}}", job)
            self.assertNotIn("RUNNER_TARGET", job)
        linux_script = linux.split("        run: |\n")[1]
        self.assertIn('test "$RUNNER_OS" = Linux', linux_script)
        self.assertIn('test "$RUNNER_ARCH" = X64', linux_script)
        self.assertIn('test "$RUNNER_ENVIRONMENT" = github-hosted', linux_script)
        self.assertIn("printf 'name=%s os=%s arch=%s environment=%s\\n'", linux_script)
        windows_script = windows.split("        run: |\n")[1]
        self.assertIn("if ($env:RUNNER_OS -ne 'Windows')", windows_script)
        self.assertIn("if ($env:RUNNER_ARCH -ne 'X64')", windows_script)
        self.assertIn("if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted')", windows_script)
        self.assertIn('Write-Output "name=$env:RUNNER_NAME os=$env:RUNNER_OS arch=$env:RUNNER_ARCH environment=$env:RUNNER_ENVIRONMENT"', windows_script)

    def test_full_dispatch_calls_qualification_and_candidate_excludes_prs(self) -> None:
        dispatch = job_block(WORKFLOW, "full-qualification")
        self.assertEqual(
            dispatch.strip(),
            "name: Full qualification\n"
            "    if: ${{ github.event_name == 'workflow_dispatch' && !inputs.smoke_only }}\n"
            "    uses: ./.github/workflows/phase4c-qualification.yml",
        )
        build = job_block(QUALIFICATION, "build-distribution")
        self.assertIn("if: ${{ github.event_name == 'workflow_dispatch' }}", build)
        candidate = job_block(QUALIFICATION, "release-candidate")
        self.assertIn("needs: [build-distribution, full-validation]", candidate)
        full = job_block(QUALIFICATION, "full-validation")
        self.assertNotRegex(full + candidate, r"(?m)^    if:|^\s+continue-on-error:|\b(?:always|failure|cancelled)\(")

    def test_linux_discovery_and_windows_shards_preserve_source_coverage(self) -> None:
        validate = job_block(QUALIFICATION, "full-validation")
        source = validate.split("      - name: Linux source tests (full discovery)\n", 1)[1]
        source = source.split("      - name: Typecheck\n", 1)[0]
        linux, *windows = re.split(r"(?m)^      - name: Windows source tests \(shard ([A-C])\)\n", source)
        self.assertEqual(
            linux,
            "        if: ${{ runner.os == 'Linux' }}\n"
            "        run: uv run --python ${{ matrix.python }} python -m unittest discover -v\n",
        )
        self.assertEqual(windows[::2], ["A", "B", "C"])
        shards: dict[str, list[str]] = {}
        prefix = "uv run --python ${{ matrix.python }} python -m unittest -v".split()
        for shard, block in zip(windows[::2], windows[1::2], strict=True):
            condition, command = block.split("        run: >-\n", 1)
            self.assertEqual(condition, f"        if: ${{{{ matrix.shard == 'windows-{shard.lower()}' }}}}\n")
            tokens = command.split()
            self.assertEqual(tokens[:len(prefix)], prefix)
            shards[shard] = tokens[len(prefix):]

        a = [f"tests.test_cli.CliTests.{name}" for name in (
            "test_explicit_refresh_replaces_manifest_owned_portable_binding_only",
            "test_worktrees_enroll_separately_and_switching_branch_keeps_the_locator",
        )]
        b = [f"tests.test_cli.CliTests.{name}" for name in (
            "test_integrate_opencode_registers_provider_and_refresh_uses_registration",
            "test_doctor_default_stdout_preserves_unicode_under_legacy_pipe_encoding",
            "test_batch_refuses_unsafe_locator_and_requires_independent_ownership",
        )]
        self.assertCountEqual(shards["A"], a)
        self.assertCountEqual(shards["B"], b)
        self.assertIn("tests.test_persistence_atomic", shards["C"])
        # Preserve the pre-shard selection, including selectors that expand to multiple tests.
        prior = [
            *a, *b,
            "tests.test_input_fingerprint",
            "tests.test_platform_contracts",
            "tests.test_tempdir",
            "tests.test_persistence_atomic",
            "tests.test_cli.WindowsAclTests",
            *(f"tests.test_opencode_integration.OpenCodeIntegrationTests.{name}" for name in (
                "test_context_hook_registers_only_composed_protocol_and_routes_continuity",
                "test_refresh_and_remove_preserve_unregistered_dangling_manifest_symlink",
                "test_unmanifested_v2_target_collision_and_unsafe_hardlink_are_preserved",
                "test_remove_deletes_only_manifest_owned_resources_and_preserves_foreign_material",
                "test_create_is_exclusive_even_if_destination_appears_after_recheck",
                "test_writers_hold_the_shared_lock_once_per_root_including_indexed_refresh",
            )),
            *(f"tests.test_continuity.ContinuityTests.{name}" for name in (
                "test_existing_unusable_lock_fails_closed",
                "test_unlocked_status_discards_stale_projection_after_writer_appears",
                "test_separate_processes_admit_only_one_same_revision_writer",
            )),
        ]
        expanded = selected_test_ids([selector for shard in shards.values() for selector in shard])
        self.assertEqual(len(expanded), len(set(expanded)), "shards must not overlap")
        self.assertCountEqual(expanded, selected_test_ids(prior))

    def test_pinned_checks_qualify_the_same_wheel_and_sdist_on_both_platforms(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        qualification = QUALIFICATION.read_text(encoding="utf-8")
        validate = job_block(QUALIFICATION, "full-validation")
        self.assertIn("needs: build-distribution", validate)
        self.assertIn("uv python install ${{ matrix.python }}", validate)
        download = validate.split("      - name: Download exact distribution input\n", 1)[1]
        download, smoke = download.split("      - name: Isolated uv tool lifecycle and installed artifact smoke\n", 1)
        gate = "        if: ${{ matrix.qualify }}\n"
        self.assertEqual(validate.count(gate), 4)
        bun = validate.split("      - uses: oven-sh/setup-bun@", 1)[1].split("      - uses:", 1)[0]
        self.assertIn(gate, bun)
        self.assertTrue(download.startswith(gate))
        self.assertEqual(validate.count("uses: actions/download-artifact@"), 1)
        self.assertIn("artifact-ids: ${{ needs.build-distribution.outputs.artifact-id }}", download)
        self.assertIn("path: ${{ runner.temp }}/distribution-input", download)
        self.assertEqual(
            smoke,
            gate + "        env:\n"
            "          EXPECTED_MANIFEST: ${{ needs.build-distribution.outputs.manifest-sha256 }}\n"
            "        run: >-\n"
            "          uv run --no-project --python ${{ matrix.python }} python -B tests/installed_runtime_smoke.py\n"
            '          --artifacts "${{ runner.temp }}/distribution-input"\n\n',
        )
        self.assertNotIn("uv build", validate)
        build = job_block(QUALIFICATION, "build-distribution")
        self.assertIn('uv build --python 3.11 --wheel --sdist --no-create-gitignore', build)
        self.assertIn('scripts/assemble_release_assets.py', build)
        self.assertIn('name: distribution-input', build)
        self.assertIn('if-no-files-found: error', build)
        self.assertIn('[[ "$ARTIFACT_ID" =~ ^[1-9][0-9]*$ ]]', build)
        typecheck = validate.split("      - name: Typecheck\n", 1)[1].split("      - name:", 1)[0]
        self.assertTrue(typecheck.startswith(gate))
        self.assertEqual(validate.count("uvx --from basedpyright==1.39.10 basedpyright"), 1)
        self.assertEqual(validate.count("tests/installed_runtime_smoke.py"), 1)
        install_backend, check = typecheck.split("uvx --from basedpyright==1.39.10 basedpyright", 1)
        self.assertIn("shell: bash", install_backend)
        self.assertIn("uv run --no-sync --python ${{ matrix.python }} python -c", install_backend)
        self.assertIn('["build-system"]["requires"]', install_backend)
        self.assertIn('["uv", "pip", "install", "--python", ".venv", *requires], check=True', install_backend)
        self.assertEqual(check.strip(), "")
        for retired in (
            "Composed dashboard contract", "dashboard_acceptance_index.test.mjs",
            "semantic-browser", "playwright install", "tests.test_request_objective_browser",
            "opencode_continuation.test.mjs", "opencode_e1_task_progress.test.mjs",
            "opencode_r3a_criterion_verification.test.mjs",
            "opencode_r3b_slice_auto_acceptance.test.mjs",
            "EVOSPEC_RUN_BROWSER_TESTS", "EVOSPEC_REQUIRE_BROWSER_TESTS",
            "tests.test_r3b_runtime_digest",
        ):
            self.assertNotIn(retired, validate)
        for text, count in ((workflow, 1), (qualification, 4)):
            self.assertEqual(text.count("uses: actions/checkout@"), count)
            self.assertEqual(text.count("persist-credentials: false"), count)
        for forbidden in (
            "action-gh-release", "gh release", "uv publish", "git tag", "build_native_bundle",
            "test_remote_installers", "install-evospec.ps1", "install-evospec.sh",
        ):
            self.assertNotIn(forbidden, workflow + qualification)
        uses = re.findall(r"(?m)^(?:    |      - |        )uses:[ \t]+(\S+)", workflow + qualification)
        actions = [use for use in uses if not use.startswith(("./", "$/"))]
        self.assertTrue(actions)
        for action in actions:
            self.assertRegex(action, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_installed_smoke_requires_exact_checkout_and_manifest_bytes(self) -> None:
        commit = "a" * 40
        manifest_bytes = b"fixture manifest\r\n"
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        with TemporaryDirectory(prefix="evospec-distribution input-") as temporary:
            artifacts = Path(temporary)
            manifest = artifacts / "SHA256SUMS"
            _ = manifest.write_bytes(manifest_bytes)
            for expected_commit, expected_manifest, error in (
                ("", digest, "requires GITHUB_SHA"),
                (commit, "", "requires GITHUB_SHA and EXPECTED_MANIFEST"),
                ("b" * 40, digest, "Checkout commit mismatch"),
                (commit, hashlib.sha256(manifest_bytes.replace(b"\r\n", b"\n")).hexdigest(), "SHA256SUMS digest mismatch"),
                (commit, digest, None),
            ):
                with (
                    self.subTest(error=error),
                    patch.dict(os.environ, GITHUB_SHA=expected_commit, EXPECTED_MANIFEST=expected_manifest),
                    patch.object(installed_runtime_smoke.subprocess, "check_output", return_value=commit + "\n") as git,
                    patch.object(installed_runtime_smoke, "validate_release_assets") as audit,
                ):
                    version = installed_runtime_smoke.source_version(ROOT)
                    if error is None:
                        self.assertEqual(installed_runtime_smoke._validate_qualification_inputs(ROOT, artifacts), version)
                    else:
                        with self.assertRaisesRegex(SystemExit, error):
                            installed_runtime_smoke._validate_qualification_inputs(ROOT, artifacts)
                    if expected_commit and expected_manifest:
                        git.assert_called_once_with(("git", "rev-parse", "--verify", "HEAD"), cwd=ROOT, text=True)
                    else:
                        git.assert_not_called()
                    if expected_commit == commit and expected_manifest:
                        audit.assert_called_once_with(version, artifacts, ROOT)
                    else:
                        audit.assert_not_called()

    def test_release_candidate_round_trip_checks_all_three_uploaded_files(self) -> None:
        candidate = job_block(QUALIFICATION, "release-candidate")
        before_upload, uploaded = candidate.split("      - uses: actions/upload-artifact@", 1)
        upload, after_upload = uploaded.split("      - name: Require uploaded release candidate artifact ID\n", 1)
        guard, after_guard = after_upload.split("      - name: Download uploaded release candidate\n", 1)
        download, after_download = after_guard.split("      - name: Verify downloaded release candidate\n", 1)
        verify, log = after_download.split("while read -r digest file; do", 1)
        self.assertIn('commit="$(git rev-parse HEAD)"', before_upload)
        self.assertIn('test "$commit" = "$(git rev-parse --verify "${GITHUB_SHA}^{commit}")"', before_upload)
        self.assertIn('artifact-ids: ${{ needs.build-distribution.outputs.artifact-id }}', before_upload)
        self.assertIn('test "${checksum%% *}" = "$EXPECTED_MANIFEST"', before_upload)
        self.assertIn('--artifacts "$qualified" --verify', before_upload)
        self.assertIn('sha256sum -- *) | tee "$RUNNER_TEMP/release-candidate.sha256"', before_upload)
        self.assertIn("id: upload-candidate", upload)
        self.assertIn("name: release-candidate", upload)
        self.assertIn("ARTIFACT_ID: ${{ steps.upload-candidate.outputs.artifact-id }}", guard)
        self.assertIn('if [[ ! "$ARTIFACT_ID" =~ ^[1-9][0-9]*$ ]]; then', guard)
        self.assertLess(guard.index("exit 1"), guard.index('printf \'release-candidate artifact-id=%s\\n\' "$ARTIFACT_ID"'))
        self.assertIn("uses: actions/download-artifact@", download)
        self.assertIn("artifact-ids: ${{ steps.upload-candidate.outputs.artifact-id }}", download)
        self.assertNotIn("name:", download)
        self.assertIn("path: ${{ runner.temp }}/release-candidate-download", download)
        self.assertIn("          merge-multiple: true\n", download)
        self.assertIn('downloaded="$RUNNER_TEMP/release-candidate-download"', verify)
        self.assertIn('--artifacts "$downloaded" --verify', verify)
        self.assertIn('(cd "$downloaded" && sha256sum --check "$RUNNER_TEMP/release-candidate.sha256")', verify)
        self.assertIn('bytes="$(wc -c < "$downloaded/$file")"', log)
        self.assertIn(
            "printf 'release-candidate downloaded file=%s bytes=%s sha256=%s\\n' "
            '"$file" "$bytes" "$digest"',
            log,
        )
        self.assertIn('done < "$RUNNER_TEMP/release-candidate.sha256"', log)

    def test_tag_restore_uses_step_scoped_secret_and_safe_environment_ref(self) -> None:
        validate = job_block(QUALIFICATION, "release-identity")
        step = validate.split("      - name: Restore triggering tag object\n", 1)[1].split("\n      - uses:", 1)[0]
        self.assertIn("github.event_name == 'push' && startsWith(github.ref, 'refs/tags/')", validate)
        self.assertIn('test "$TRIGGERING_REF" = "refs/tags/v${version}"', validate)
        self.assertIn("python -B scripts/validate_release_identity.py\n", validate)
        self.assertNotIn("Installed artifact smoke", validate)
        self.assertIn("shell: bash", step)
        self.assertIn("TRIGGERING_REF: ${{ github.ref }}", step)
        self.assertIn("GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}", step)
        run = step.split("        run: |\n", 1)[1]
        self.assertNotIn("${{ github.ref }}", run)
        self.assertIn("set +x", run)
        self.assertNotIn("set -x", run)
        self.assertIn("GIT_CONFIG_COUNT=1", run)
        self.assertIn("GIT_CONFIG_KEY_0='http.https://github.com/.extraheader'", run)
        self.assertIn('GIT_CONFIG_VALUE_0="$auth_header"', run)
        self.assertLess(run.index("::add-mask::"), run.index("git fetch"))
        self.assertIn('git fetch --no-tags origin "+${TRIGGERING_REF}:${TRIGGERING_REF}"', run)

    def test_tag_restore_masks_synthetic_header_before_git_and_treats_shell_ref_as_data(self) -> None:
        validate = job_block(QUALIFICATION, "release-identity")
        step = validate.split("      - name: Restore triggering tag object\n", 1)[1].split("\n      - uses:", 1)[0]
        run = step.split("        run: |\n", 1)[1]
        bash = shutil.which("bash")
        if os.name == "nt":
            git = shutil.which("git")
            git_bash = Path(git).resolve().parent.parent / "bin" / "bash.exe" if git else None
            bash = str(git_bash) if git_bash and git_bash.is_file() else None
        if bash is None:
            self.skipTest("a Bash executable suitable for the workflow shell fixture is required")
        ref = "refs/tags/$(printf${IFS}SHELL_INJECTED)"
        self.assertEqual(
            subprocess.run(("git", "check-ref-format", ref), check=False, capture_output=True).returncode,
            0,
            "synthetic shell-significant ref must be a valid Git ref",
        )
        token = "synthetic-token-only"
        encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        stub = (
            "git() { printf 'GIT_CONFIG_COUNT=%s\n' \"$GIT_CONFIG_COUNT\"; "
            "printf 'GIT_CONFIG_KEY_0=%s\n' \"$GIT_CONFIG_KEY_0\"; "
            "printf 'GIT_CONFIG_VALUE_0=%s\n' \"$GIT_CONFIG_VALUE_0\"; "
            "printf 'ARG=%s\n' \"$@\"; }\n"
        )
        completed = subprocess.run(
            (bash, "-c", stub + run),
            check=False,
            capture_output=True,
            text=True,
            env=os.environ | {"TRIGGERING_REF": ref, "GITHUB_TOKEN": token},
        )
        self.assertEqual(completed.returncode, 0, "synthetic tag-fetch harness failed")
        self.assertEqual(completed.stderr, "", "synthetic tag-fetch harness wrote diagnostics")
        lines = completed.stdout.splitlines()
        expected = [
            f"::add-mask::AUTHORIZATION: basic {encoded}",
            "GIT_CONFIG_COUNT=1",
            "GIT_CONFIG_KEY_0=http.https://github.com/.extraheader",
            f"GIT_CONFIG_VALUE_0=AUTHORIZATION: basic {encoded}",
            "ARG=fetch",
            "ARG=--no-tags",
            "ARG=origin",
            f"ARG=+{ref}:{ref}",
        ]
        self.assertEqual(lines, expected, "masking or shell-safe ref argument order changed")

    def test_ci_documentation_describes_hosted_workflow_and_historical_runners(self) -> None:
        readiness = (ROOT / "docs" / "release-readiness.md").read_text(encoding="utf-8")
        documentation = readiness.split("## GitHub-hosted CI\n", 1)[1].split("\n## ", 1)[0]
        for required in (
            WORKFLOW.name, QUALIFICATION.name, "GitHub-hosted", "ubuntu-22.04", "windows-2022",
            "self-hosted", "does not delete",
        ):
            self.assertIn(required, documentation)
        for obsolete in ("C:\\actions-runners", "Administrator PowerShell", "Get-Service", "Start-Service", "registration token"):
            self.assertNotIn(obsolete, documentation)
        ordinary, qualification = " ".join(documentation.split()).split("**Targeted qualification:**", 1)
        self.assertIn("including docs/specs-only changes, run only the deterministic Python 3.11 unittest subset", ordinary)
        self.assertIn("does not build or upload artifacts", ordinary)
        self.assertNotRegex(ordinary, r"typecheck|wheel/sdist|installed-artifact smoke")
        for required in (
            "runs only on full manual dispatch", "`v*` tag pushes run only the separate exact-tag identity job",
            "Linux runs full unittest discovery", "Windows runs the focused source set in three parallel shards",
            "Only Linux and Windows C typecheck", "After Linux and all three Windows shards pass",
            "exact checkout commit, manifest digest", "isolated uv tool lifecycle",
            "`distribution-input`", "`release-candidate`",
            "`smoke_only: true` runs only", "`smoke_only: false` (the default) calls full qualification",
            "full qualification on the exact final candidate commit",
        ):
            self.assertIn(required, qualification)

    def test_release_readiness_does_not_transfer_native_candidate_evidence(self) -> None:
        readiness = (ROOT / "docs" / "release-readiness.md").read_text(encoding="utf-8")
        for required in (
            "superseded, not passed", "no native campaign", "NATIVE_E2E=NOT_QUALIFIED",
            "evospec-0.7.0-py3-none-any.whl", "evospec-0.7.0.tar.gz", "`SHA256SUMS`",
        ):
            self.assertIn(required, readiness)
