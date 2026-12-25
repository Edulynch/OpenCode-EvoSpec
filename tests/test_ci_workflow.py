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

from tests import installed_runtime_smoke, linux_suite
from tests._tempdir import TemporaryDirectory

ROOT: Final = Path(__file__).parents[1]
WORKFLOW: Final = ROOT / ".github" / "workflows" / "ci.yml"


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


class CIWorkflowTests(unittest.TestCase):
    def test_triggers_and_permissions(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        triggers = workflow.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(
            triggers.split("  workflow_call:", 1)[0].strip("\n"),
            '  pull_request:\n  push:\n    branches: [master]\n    tags: ["v*"]\n  workflow_dispatch:',
        )
        for removed in (
            "runner_target", "RUNNER_TARGET", "self-hosted", "pull_request_target",
            "smoke_only", "Verify runner identity",
        ):
            self.assertNotIn(removed, workflow)
        self.assertIn("\npermissions:\n  contents: read\n\njobs:\n", workflow)
        self.assertEqual(re.findall(r"(?m)^[ \t]*permissions:", workflow), ["permissions:", "    permissions:"])
        self.assertIn("    permissions:\n      contents: read\n      actions: read\n", job_block(WORKFLOW, "release-candidate"))
        self.assertNotIn("contents: write", workflow)
        for old_workflow in ("phase4c-validation.yml", "phase4c-qualification.yml"):
            self.assertFalse(WORKFLOW.with_name(old_workflow).exists())

    def test_all_jobs_use_hosted_runners_and_keep_check_names(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertTrue(workflow.startswith("name: CI\n"))
        checks = (
            ("validate", "${{ matrix.os }} / Python ${{ matrix.python }}", "${{ matrix.os }}"),
            ("fast", "FAST / Windows", "windows-2022"),
            ("release-identity", "Exact release tag identity", "ubuntu-22.04"),
            ("build-distribution", "Assemble distribution input", "ubuntu-22.04"),
            ("full-validation", "Full suite / ${{ matrix.os }} / ${{ matrix.shard }} / Python ${{ matrix.python }}", "${{ matrix.os }}"),
            ("installed-smoke", "Typecheck and installed smoke / ${{ matrix.os }}", "${{ matrix.os }}"),
            ("release-candidate", "Release candidate", "ubuntu-22.04"),
        )
        jobs = workflow.split("\njobs:\n", 1)[1]
        self.assertEqual(re.findall(r"(?m)^  ([\w-]+):$", jobs), [job for job, _, _ in checks])
        for job, name, runner in checks:
            block = job_block(WORKFLOW, job)
            self.assertEqual(re.findall(r"(?m)^    name: (.+)$", block), [name])
            self.assertEqual(re.findall(r"(?m)^    runs-on: (.+)$", block), [runner])
        for job in ("validate", "installed-smoke"):
            block = job_block(WORKFLOW, job)
            strategy = block.split("    strategy:\n", 1)[1].split("    steps:\n", 1)[0]
            self.assertEqual(
                strategy,
                '      fail-fast: false\n      matrix:\n        os: [ubuntu-22.04, windows-2022]\n'
                '        python: ["3.11"]\n',
            )
        full = job_block(WORKFLOW, "full-validation")
        strategy = full.split("    strategy:\n", 1)[1].split("    steps:\n", 1)[0]
        self.assertEqual(
            strategy,
            "      fail-fast: false\n      matrix:\n        include:\n"
            '          - { os: ubuntu-22.04, python: "3.11", shard: linux }\n'
            '          - { os: ubuntu-22.04, python: "3.11", shard: linux-integration }\n'
            '          - { os: ubuntu-22.04, python: "3.11", shard: linux-mandate }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-a }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-b }\n'
            '          - { os: windows-2022, python: "3.11", shard: windows-c }\n',
        )

    def test_required_checks_keep_source_and_metadata_separate(self) -> None:
        fast = job_block(WORKFLOW, "fast")
        self.assertIn("needs: validate", fast)
        self.assertIn("always() && (github.event_name == 'pull_request'", fast)
        self.assertIn("RESULT: ${{ needs.validate.result }}", fast)
        self.assertIn('run: test "$RESULT" = success', fast)
        self.assertNotIn("uses:", fast)
        guard = WORKFLOW.with_name("promotion-guard.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request_target:\n    branches: [master]", guard)
        self.assertIn("permissions: {}", guard)
        self.assertEqual(re.findall(r"(?m)^ +([\w-]+): write$", guard), ["statuses"])
        self.assertNotRegex(guard, r"(?m)^\s+(?:- )?uses:")
        self.assertIn("group: promotion-source-${{ github.event.number }}", guard)
        self.assertNotIn("${{ github.event.", guard.split("jobs:", 1)[1])
        self.assertIn('repository = "Edulynch/OpenCode-EvoSpec"', guard)
        self.assertIn('head_repo.casefold() == repository.casefold()', guard)
        self.assertIn('head_ref not in ("@", "master")', guard)
        self.assertIn('"context": "Promotion source"', guard)

    def test_ordinary_matrix_runs_only_the_explicit_source_subset(self) -> None:
        validate = job_block(WORKFLOW, "validate")
        self.assertNotRegex(validate, r"fetch-depth: 0|fetch-tags: true")
        self.assertEqual(validate.count("      - "), 3)
        command = validate.split("        run: >-\n", 1)[1].split()
        self.assertEqual(
            command,
            (
                "uv run --no-project --python ${{ matrix.python }} python -B -m unittest -v "
                "tests.test_domain tests.test_action_catalog tests.test_explicit_integration tests.test_explicit_workflow "
                "tests.test_continuity.ContinuityTests.test_terminal_review_batch_and_completion "
                "tests.test_continuity.ContinuityTests.test_grouped_review_rolls_back_if_any_report_is_stale_and_rejects_replay "
                "tests.test_acceptance tests.test_authority_surface "
                "tests.test_agent_protocol tests.test_codex_direct tests.test_private_desktop tests.test_codex_integration tests.test_codex_mcp "
                "tests.test_release_assets tests.test_ci_workflow tests.test_release_promotion"
            ).split(),
        )

    def test_event_routing_dependencies_and_non_success_blocking(self) -> None:
        qualification = "(github.event_name == 'workflow_dispatch' || github.event_name == 'workflow_run')"
        guarded_jobs = (
            ("validate", "github.event_name == 'pull_request' || "
             "(github.event_name == 'push' && github.ref == 'refs/heads/master')", []),
            ("release-identity", "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')", []),
            ("build-distribution", qualification, []),
            ("full-validation", qualification, []),
            ("installed-smoke", qualification + " && success()", ["build-distribution"]),
            ("release-candidate", qualification + " && success()", ["[build-distribution, full-validation, installed-smoke]"]),
        )
        for name, condition, needs in guarded_jobs:
            with self.subTest(job=name):
                block = job_block(WORKFLOW, name)
                self.assertEqual(re.findall(r"(?m)^    if: (.+)$", block), [f"${{{{ {condition} }}}}"])
                self.assertEqual(re.findall(r"(?m)^    needs: (.+)$", block), needs)
                self.assertNotRegex(block, r"(?m)^\s+continue-on-error:|\b(?:always|failure|cancelled)\(")

    def test_linux_discovery_and_windows_shards_preserve_source_coverage(self) -> None:
        validate = job_block(WORKFLOW, "full-validation")
        source = validate.split("      - name: Linux source tests (full discovery)\n", 1)[1].rstrip() + "\n"
        linux, *windows = re.split(r"(?m)^      - name: Windows source tests \(shard ([A-C])\)\n", source)
        self.assertEqual(
            linux,
            "        if: ${{ runner.os == 'Linux' }}\n"
            "        run: uv run --python ${{ matrix.python }} python -m tests.linux_suite ${{ matrix.shard }}\n",
        )
        self.assertIn("fetch-depth: ${{ matrix.shard == 'linux' && '0' || '1' }}", validate)
        lanes = re.findall(r'os: ubuntu-22.04, python: "3.11", shard: ([\w-]+)', validate)
        self.assertCountEqual(lanes, linux_suite.LANES)
        groups = linux_suite.partition()
        selected = [case.id() for lane in lanes for case in linux_suite.cases(groups[lane])]
        all_cases = [case.id() for case in linux_suite.cases(unittest.TestLoader().discover("."))]
        self.assertCountEqual(selected, all_cases)
        self.assertEqual(len(selected), len(set(selected)))
        self.assertEqual(groups["linux-mandate"].countTestCases(), 1)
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

    def test_linux_discovery_rejects_partial_or_ambiguous_groups(self) -> None:
        with patch.object(unittest.TestLoader, "discover", return_value=unittest.TestSuite()):
            with self.assertRaisesRegex(RuntimeError, "Empty Linux test group"):
                _ = linux_suite.partition()
        repeated = unittest.TestSuite([self, self])
        with patch.object(unittest.TestLoader, "discover", return_value=repeated):
            with self.assertRaisesRegex(RuntimeError, "Duplicate test ID"):
                _ = linux_suite.partition()
        with patch("tests.linux_suite.unittest.TestLoader") as loader:
            loader.return_value.errors = ["failed to import a module"]
            with self.assertRaisesRegex(RuntimeError, "Linux discovery failed"):
                _ = linux_suite.partition()

    def test_pinned_checks_qualify_the_same_wheel_and_sdist_on_both_platforms(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        source = job_block(WORKFLOW, "full-validation")
        self.assertIn("uv python install ${{ matrix.python }}", source)
        bun = source.split("      - uses: oven-sh/setup-bun@", 1)[1].split("      - uses:", 1)[0]
        self.assertIn("if: ${{ runner.os == 'Linux' || matrix.shard == 'windows-c' }}", bun)
        self.assertIn('bun-version: "1.3.11"', bun)
        smoke = job_block(WORKFLOW, "installed-smoke")
        before_download, after_download = smoke.split("      - name: Download exact distribution input\n", 1)
        download, lifecycle = after_download.split("      - name: Isolated uv tool lifecycle and installed artifact smoke\n", 1)
        self.assertNotRegex(smoke, r"(?m)^        if:")
        self.assertEqual(smoke.count("uses: actions/download-artifact@"), 1)
        self.assertIn("artifact-ids: ${{ needs.build-distribution.outputs.artifact-id }}", download)
        self.assertIn("path: ${{ runner.temp }}/distribution-input", download)
        self.assertIn("merge-multiple: true", download)
        self.assertEqual(
            lifecycle,
            "        env:\n"
            "          EXPECTED_MANIFEST: ${{ needs.build-distribution.outputs.manifest-sha256 }}\n"
            "        run: >-\n"
            "          uv run --no-project --python ${{ matrix.python }} python -B tests/installed_runtime_smoke.py\n"
            '          --artifacts "${{ runner.temp }}/distribution-input"\n\n',
        )
        build = job_block(WORKFLOW, "build-distribution")
        self.assertEqual(workflow.count("uv build"), 1)
        self.assertIn('uv build --python 3.11 --wheel --sdist --no-create-gitignore', build)
        self.assertIn('test "$(git rev-parse HEAD)" = "$(git rev-parse --verify "${GITHUB_SHA}^{commit}")"', build)
        self.assertIn('scripts/assemble_release_assets.py', build)
        self.assertIn("artifact-id: ${{ steps.upload.outputs.artifact-id }}", build)
        self.assertIn("manifest-sha256: ${{ steps.assemble.outputs.manifest-sha256 }}", build)
        self.assertIn('checksum="$(sha256sum "$RUNNER_TEMP/distribution-input/SHA256SUMS")"', build)
        self.assertIn('>> "$GITHUB_OUTPUT"', build)
        self.assertIn('name: distribution-input', build)
        self.assertIn('if-no-files-found: error', build)
        self.assertIn('[[ "$ARTIFACT_ID" =~ ^[1-9][0-9]*$ ]]', build)
        typecheck = before_download.split("      - name: Typecheck\n", 1)[1]
        self.assertEqual(workflow.count("uvx --from basedpyright==1.39.10 basedpyright"), 1)
        self.assertEqual(workflow.count("tests/installed_runtime_smoke.py"), 1)
        install_backend, check = typecheck.split("uvx --from basedpyright==1.39.10 basedpyright", 1)
        self.assertIn("shell: bash", install_backend)
        self.assertIn("uv venv --python ${{ matrix.python }}", install_backend)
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
            self.assertNotIn(retired, workflow)
        self.assertEqual(workflow.count("uses: actions/checkout@"), 6)
        self.assertEqual(workflow.count("persist-credentials: false"), 6)
        for forbidden in (
            "action-gh-release", "gh release", "uv publish", "git tag", "build_native_bundle",
            "test_remote_installers", "install-evospec.ps1", "install-evospec.sh",
        ):
            self.assertNotIn(forbidden, workflow)
        uses = re.findall(r"(?m)^(?:    |      - |        )uses:[ \t]+(\S+)", workflow)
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
        candidate = job_block(WORKFLOW, "release-candidate")
        before_upload, uploaded = candidate.split("      - uses: actions/upload-artifact@", 1)
        upload, after_upload = uploaded.split("      - name: Require uploaded release candidate artifact ID\n", 1)
        guard, after_guard = after_upload.split("      - name: Download uploaded release candidate\n", 1)
        download, after_download = after_guard.split("      - name: Verify downloaded release candidate\n", 1)
        verify, log = after_download.split("while read -r digest file; do", 1)
        self.assertIn('commit="$(git rev-parse HEAD)"', before_upload)
        self.assertIn('test "$commit" = "$(git rev-parse --verify "${GITHUB_SHA}^{commit}")"', before_upload)
        self.assertIn('artifact-ids: ${{ needs.build-distribution.outputs.artifact-id }}', before_upload)
        self.assertIn("EXPECTED_MANIFEST: ${{ needs.build-distribution.outputs.manifest-sha256 }}", before_upload)
        self.assertIn('test "${checksum%% *}" = "$EXPECTED_MANIFEST"', before_upload)
        self.assertIn('--artifacts "$qualified" --verify', before_upload)
        self.assertIn('sha256sum -- *) | tee "$RUNNER_TEMP/release-candidate.sha256"', before_upload)
        self.assertIn("id: upload-candidate", upload)
        self.assertIn("name: release-candidate", upload)
        self.assertIn("ARTIFACT_ID: ${{ steps.upload-candidate.outputs.artifact-id }}", guard)
        self.assertIn('if [[ ! "$ARTIFACT_ID" =~ ^[1-9][0-9]*$ ]]; then', guard)
        self.assertLess(guard.index("exit 1"), guard.index('printf \'release-candidate artifact-id=%s\\n\' "$ARTIFACT_ID"'))
        self.assertIn("actions/runs/$GITHUB_RUN_ID/artifacts", guard)
        self.assertIn("github-token: ${{ github.token }}", download)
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
        validate = job_block(WORKFLOW, "release-identity")
        step = validate.split("      - name: Restore triggering tag object\n", 1)[1].split("\n      - uses:", 1)[0]
        self.assertIn("github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')", validate)
        self.assertIn('test "$TRIGGERING_REF" = "refs/tags/v${version}"', validate)
        self.assertIn('test "$(git rev-parse HEAD)" = "$(git rev-parse --verify "${GITHUB_SHA}^{commit}")"', validate)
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
        validate = job_block(WORKFLOW, "release-identity")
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
            WORKFLOW.name, "GitHub-hosted", "ubuntu-22.04", "windows-2022",
            "self-hosted", "does not delete",
        ):
            self.assertIn(required, documentation)
        for obsolete in (
            "C:\\actions-runners", "Administrator PowerShell", "Get-Service", "Start-Service", "registration token",
            "Phase 4C", "phase4c-", "smoke_only", "workflow_call",
        ):
            self.assertNotIn(obsolete, documentation)
        ordinary, qualification = " ".join(documentation.split()).split("**Targeted qualification:**", 1)
        self.assertIn("including docs/specs-only changes, run only the deterministic Python 3.11 unittest subset", ordinary)
        self.assertIn("does not build or upload artifacts", ordinary)
        self.assertNotRegex(ordinary, r"typecheck|wheel/sdist|installed-artifact smoke")
        for required in (
            "runs on manual dispatch with no inputs or during automatic release", "`v*` tag pushes run only the exact-tag identity job",
            "Linux runs full unittest discovery", "Windows runs the focused source set in three parallel shards",
            "While the build runs", "Independent Linux and Windows jobs wait only for the build",
            "typecheck the checkout", "After the build, all six source lanes, and both installed-smoke jobs pass",
            "exact checkout commit, manifest digest", "isolated uv tool lifecycle",
            "`distribution-input`", "`release-candidate`",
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
