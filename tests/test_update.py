from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
import unittest
from email.message import Message
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from zipfile import ZipFile

from evospec import update
from tests._tempdir import TemporaryDirectory

_OLD = "1" * 40
_NEW = "2" * 40


def _release(version: str = "0.9.2") -> dict[str, object]:
    return {
        "tag_name": f"v{version}",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-01T12:00:00Z",
        "html_url": f"{update._REPO}/releases/tag/v{version}",
    }


class UpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace = Path(self.enterContext(TemporaryDirectory())).resolve(strict=True)
        self.root = self.workspace / "tools" / "evospec"
        self.bin = self.workspace / "bin"
        self.site = self.root / "site-packages"
        self.scripts = self.root / ("Scripts" if os.name == "nt" else "bin")
        self.suffix = ".exe" if os.name == "nt" else ""
        self.name = "evospec" + self.suffix
        self.receipt = self.root / "uv-receipt.toml"
        self.python = self.workspace / "python"
        self.uv = self.workspace / "uv"
        for directory in (self.bin, self.site / "evospec", self.scripts):
            directory.mkdir(parents=True)
        for file in (self.python, self.uv, self.site / "evospec" / "update.py"):
            file.touch()
        _ = (self.site / "evospec" / "version.py").write_text("# fixture\n", encoding="utf-8")
        _ = (self.root / "pyvenv.cfg").write_text("uv = 0.12.5\n", encoding="utf-8")
        for name in update._SCRIPTS:
            filename = name + self.suffix
            source, exported = self.scripts / filename, self.bin / filename
            _ = source.write_bytes(b"existing launcher")
            if os.name == "nt":
                _ = exported.write_bytes(source.read_bytes())
            else:
                exported.symlink_to(source)
        self._dist("0.9.1")
        self.output = io.StringIO()

    def _dist(self, version: str, *, pinned: bool = False) -> None:
        revision = _NEW if pinned else f"v{version}"
        info = self.site / f"evospec-{version}.dist-info"
        info.mkdir()
        _ = (info / "METADATA").write_bytes(f"Name: evospec\nVersion: {version}\n".encode())
        _ = (info / "INSTALLER").write_text("uv\n", encoding="utf-8")
        _ = (info / "direct_url.json").write_text(json.dumps({
            "url": update._REPO + ".git",
            "vcs_info": {"requested_revision": revision, "commit_id": _NEW if pinned else _OLD, "vcs": "git"},
        }), encoding="utf-8")
        self._record(info)
        requirement = f"{update._REPO}.git?rev={revision}" + (f"#{revision}" if pinned else "")
        entries = ",\n".join(
            f'{{name="{name}", from="evospec", install-path={json.dumps((self.bin / (name + self.suffix)).as_posix())}}}'
            for name in update._SCRIPTS
        )
        _ = self.receipt.write_text(
            f'[tool]\nrequirements=[{{name="evospec", git="{requirement}"}}]\nentrypoints=[\n{entries}\n]\n',
            encoding="utf-8",
        )

    def _record(self, info: Path) -> None:
        files = [self.site / "evospec" / "version.py", *(self.scripts / (name + self.suffix) for name in update._SCRIPTS),
                 *(info / name for name in ("METADATA", "INSTALLER", "direct_url.json"))]
        with (info / "RECORD").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            for file in files:
                content = file.read_bytes()
                relative = Path(os.path.relpath(file, self.site)).as_posix()
                _ = writer.writerow((relative, update._record_digest(content), len(content)))

    def _archive(self, version: str) -> bytes:
        payload = io.BytesIO()
        with ZipFile(payload, "w") as wheel:
            for file in (self.site / "evospec").iterdir():
                wheel.write(file, file.relative_to(self.site).as_posix())
            wheel.writestr(f"evospec-{version}.dist-info/METADATA", f"Name: evospec\nVersion: {version}\n")
            wheel.writestr(f"evospec-{version}.dist-info/RECORD", "")
        return payload.getvalue()

    def _wheel(self, *, recorded: bool, copy: bool = False) -> tuple[Path, str]:
        path = self.workspace / "evospec-0.9.1-py3-none-any.whl"
        raw = self._archive("0.9.1")
        _ = path.write_bytes(raw)
        digest = sha256(raw).hexdigest()
        self._wheel_source(path, "0.9.1", digest if recorded else None, copy=copy)
        return path, digest

    def _wheel_source(self, path: Path, version: str, digest: str | None, *, copy: bool) -> None:
        info = self.site / f"evospec-{version}.dist-info"
        _ = (info / "direct_url.json").write_text(json.dumps({
            "url": path.as_uri(), "archive_info": {"hashes": {"sha256": digest}} if digest is not None else {},
        }), encoding="utf-8")
        self._record(info)
        original = self.receipt.read_text(encoding="utf-8").partition("[tool.options]")[0].splitlines()
        original[1] = f'requirements=[{{name="evospec", path={json.dumps(path.as_posix())}}}]'
        options = 'no-index=true\nlink-mode="copy"\n' if copy else "no-index=true\n"
        _ = self.receipt.write_text("\n".join([*original, "[tool.options]", options]), encoding="utf-8")

    def _execute(self, launcher_result: str, *, copy: bool = False) -> int:
        old = self.site / "evospec-0.9.1.dist-info"
        copy_options = '[tool.options]\nlink-mode = "copy"\n'
        if copy:
            _ = self.receipt.write_text(self.receipt.read_text(encoding="utf-8") + copy_options, encoding="utf-8")

        def run(
            argv: tuple[str, ...], *, cwd: Path, env: dict[str, str],
            check: bool, timeout: int, **_options: object,
        ) -> subprocess.CompletedProcess[str]:
            self.assertEqual(cwd, self.python.parent)
            self.assertTrue(check and timeout > 0)
            self.assertEqual(env["UV_TOOL_DIR"], str(self.root.parent))
            self.assertEqual(env["UV_TOOL_BIN_DIR"], str(self.bin))
            if argv[0] == str(self.uv):
                self.assertIn(f"evospec @ git+{update._REPO}.git@{_NEW}", argv)
                self.assertIn("--reinstall-package", argv)
                self.assertNotIn("--force", argv)
                self.assertNotIn("--no-index", argv)
                if copy:
                    self.assertEqual(argv[argv.index("--link-mode") + 1], "copy")
                else:
                    self.assertNotIn("--link-mode", argv)
                for file in old.iterdir():
                    file.unlink()
                old.rmdir()
                self._dist("0.9.2", pinned=True)
                if copy:
                    _ = self.receipt.write_text(self.receipt.read_text(encoding="utf-8") + copy_options, encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, "not proof of the version")
            self.assertEqual(argv, (str(self.bin / self.name), "--version"))
            return subprocess.CompletedProcess(argv, 0, launcher_result if not old.exists() else "0.9.1\n")

        with (
            patch("evospec.update._tag_commit", side_effect=lambda version: {"0.9.1": _OLD, "0.9.2": _NEW}[version]),
            patch("evospec.update.subprocess.run", side_effect=run) as commands,
        ):
            try:
                result = update._perform(
                    self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output,
                )
            except update.UpdateError as error:
                result = update._failure(error, self.output)
        self.assertEqual(commands.call_count, 3)
        return result

    def test_update_verifies_exact_post_install_launcher(self) -> None:
        self.assertEqual(self._execute("0.9.2\n", copy=True), 0)
        self.assertIn("Updated EvoSpec to 0.9.2; verified", self.output.getvalue())
        self.assertIn("Project integrations were not changed", self.output.getvalue())

    def test_zero_uv_exit_is_not_an_update_if_the_executable_reports_old_version(self) -> None:
        self.assertEqual(self._execute("0.9.1\n"), 2)
        self.assertIn("executable did not report 0.9.2", self.output.getvalue())
        self.assertNotIn("Updated EvoSpec", self.output.getvalue())

    def test_current_and_ahead_do_not_touch_uv(self) -> None:
        with patch("evospec.update._latest_version", return_value="0.9.2"), patch("evospec.update._find_uv") as uv:
            for current in ("0.9.2", "0.10.0"):
                with self.subTest(current=current):
                    self.assertEqual(update.update_runtime(current, self.output), 0)
            uv.assert_not_called()
        self.assertIn("is current", self.output.getvalue())
        self.assertIn("ahead", self.output.getvalue())

    def test_release_lookup_only_accepts_the_exact_published_stable_release(self) -> None:
        with patch("evospec.update.urlopen") as opened:
            response = opened.return_value.__enter__.return_value
            response.geturl.return_value = update._LATEST
            response.read.return_value = json.dumps(_release()).encode()
            self.assertEqual(update._latest_version(), "0.9.2")
            for overrides in (
                {"draft": True}, {"prerelease": True}, {"draft": 0}, {"tag_name": "v0.9.2-rc.1"},
                {"tag_name": "v09.2.0"}, {"tag_name": None}, {"html_url": "https://example.org/release"},
                {"published_at": None}, {"published_at": "not a dateZ"},
            ):
                with self.subTest(overrides=overrides):
                    response.read.return_value = json.dumps({**_release(), **overrides}).encode()
                    with self.assertRaisesRegex(update.UpdateError, "invalid or non-stable"):
                        update._latest_version()

    def test_network_or_missing_uv_gives_actionable_fallback(self) -> None:
        with patch("evospec.update.urlopen", side_effect=HTTPError(update._LATEST, 429, "", Message(), None)):
            self.assertEqual(update.update_runtime("0.9.1", self.output), 2)
        with patch("evospec.update._latest_version", return_value="0.9.2"), patch("evospec.update._search_paths", return_value=([], ())):
            self.assertEqual(update.update_runtime("0.9.1", self.output), 2)
        for text in ("HTTP 429", "uv was not found", "verified-wheel"):
            self.assertIn(text, self.output.getvalue())

    def test_newer_release_is_bound_to_the_running_uv_environment(self) -> None:
        _ = self.receipt.write_text(self.receipt.read_text(encoding="utf-8") + '[tool.options]\nlink-mode = "copy"\n', encoding="utf-8")
        with (
            patch("evospec.update._latest_version", return_value="0.9.2"),
            patch("evospec.update._find_uv", return_value=self.uv),
            patch("evospec.update._command", side_effect=[str(self.root.parent), str(self.bin)] * 3),
            patch("evospec.update._tag_commit", return_value=_OLD),
            patch.object(sys, "_base_executable", str(self.python)),
            patch.object(update, "__file__", str(self.site / "evospec" / "update.py")),
            patch("evospec.update._perform", return_value=0) as perform,
            patch("evospec.update.subprocess.Popen") as spawn,
        ):
            with patch.object(sys, "prefix", str(self.workspace / "consumer-venv")):
                self.assertEqual(update.update_runtime("0.9.1", self.output), 2)
                perform.assert_not_called()
                spawn.assert_not_called()
            with patch.object(sys, "prefix", str(self.root)):
                if os.name == "nt":
                    self.assertEqual(update.update_runtime("0.9.1", self.output), 3)
                    self.assertIn("No update started", self.output.getvalue())
                    self.assertIn("_finish_windows", self.output.getvalue())
                    perform.assert_not_called()
                    self.assertNotIn("Updated EvoSpec", self.output.getvalue())
                else:
                    self.assertEqual(update.update_runtime("0.9.1", self.output), 0)
                    perform.assert_called_once()
            if os.name == "nt":
                with (
                    patch.object(sys, "prefix", sys.base_prefix),
                    patch.object(sys, "executable", str(self.python)),
                    patch("evospec.update.runtime_version", return_value="0.9.1"),
                ):
                    self.assertEqual(update._finish_windows("0.9.1", "0.9.2"), 0)
                    perform.assert_called_once()
            spawn.assert_not_called()

    def test_uv_never_uses_implicit_or_project_path(self) -> None:
        project = self.workspace / "project"
        cwd = project / "nested"
        cwd.mkdir(parents=True)
        (project / ".git").mkdir()
        private_bin = project / "bin"
        private_bin.mkdir()
        for directory in (cwd, private_bin, self.workspace):
            executable = directory / ("uv.exe" if os.name == "nt" else "uv")
            executable.touch()
            executable.chmod(0o700)
        trusted = self.workspace / ("uv.exe" if os.name == "nt" else "uv")
        path = os.pathsep.join(("", ".", str(cwd), str(private_bin), str(self.workspace)))
        paths, excluded = update._search_paths(cwd, path)
        self.assertEqual(update._find_uv(paths, excluded), trusted)
        paths, excluded = update._search_paths(cwd, os.pathsep.join(("", ".", str(cwd), str(private_bin))))
        with self.assertRaisesRegex(update.UpdateError, "uv was not found"):
            _ = update._find_uv(paths, excluded)
        with (
            patch.object(Path, "cwd", return_value=cwd),
            patch.dict(os.environ, PATH=os.pathsep.join((".", str(private_bin)))),
            patch("evospec.update._latest_version", return_value="0.9.2"),
            patch("evospec.update._command") as command,
        ):
            self.assertEqual(update.update_runtime("0.9.1", self.output), 2)
        command.assert_not_called()

    def test_changed_release_invalidates_a_printed_foreground_command_before_uv(self) -> None:
        with patch("evospec.update._latest_version", return_value="0.9.3"), patch("evospec.update._find_uv") as uv:
            self.assertEqual(update.update_runtime("0.9.1", self.output, foreground_release="0.9.2"), 2)
        uv.assert_not_called()
        self.assertIn("latest stable release changed", self.output.getvalue())

    def test_official_tag_lookup_peels_annotated_tag_and_rejects_wrong_object(self) -> None:
        ref = {"ref": "refs/tags/v0.9.2", "object": {"type": "tag", "sha": "a" * 40}}
        annotated = {"tag": "v0.9.2", "sha": "a" * 40, "object": {"type": "commit", "sha": _NEW}}
        with patch("evospec.update._api", side_effect=[ref, annotated]) as api:
            self.assertEqual(update._tag_commit("0.9.2"), _NEW)
        self.assertEqual([call.args[0] for call in api.call_args_list], [
            f"{update._API}/git/ref/tags/v0.9.2", f"{update._API}/git/tags/{'a' * 40}",
        ])
        with patch("evospec.update._api", side_effect=[ref, {**annotated, "tag": "v0.9.3"}]):
            with self.assertRaisesRegex(update.UpdateError, "tag identity"):
                _ = update._tag_commit("0.9.2")
        with patch("evospec.update._api", return_value={**ref, "object": {"type": "commit", "sha": _NEW}}):
            self.assertEqual(update._tag_commit("0.9.2"), _NEW)

    def test_matching_git_text_is_not_proof_of_the_installed_commit(self) -> None:
        with (
            patch("evospec.update._tag_commit", return_value="a" * 40),
            patch("evospec.update.subprocess.run") as run,
        ):
            with self.assertRaisesRegex(update.UpdateError, "commit does not match"):
                _ = update._perform(
                    self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output,
                )
            run.assert_not_called()

    def test_wheel_recorded_digest_must_match_the_official_asset(self) -> None:
        _, digest = self._wheel(recorded=True)
        valid = self.receipt.read_text(encoding="utf-8")
        _ = self.receipt.write_text(valid.replace("no-index=true", "no-index=1"), encoding="utf-8")
        self._blocked_before_uv()
        _ = self.receipt.write_text(valid, encoding="utf-8")
        with patch("evospec.update._wheel_digest", return_value=digest):
            owned = update._owned_install(self.root, self.bin, self.site, "0.9.1")
            self.assertEqual(owned.launcher, self.bin / self.name)
            self.assertTrue(owned.wheel_backed)

    def test_wheel_updates_to_verified_wheel_without_an_index_and_can_update_again(self) -> None:
        _, old_digest = self._wheel(recorded=True, copy=True)
        old = self.site / "evospec-0.9.1.dist-info"
        raw = self._archive("0.9.2")
        latest_digest = sha256(raw).hexdigest()
        staged: list[Path] = []

        def run(argv: tuple[str, ...], **_options: object) -> subprocess.CompletedProcess[str]:
            if argv[0] != str(self.uv):
                self.assertEqual(argv, (str(self.bin / self.name), "--version"))
                return subprocess.CompletedProcess(argv, 0, "0.9.1\n" if old.exists() else "0.9.2\n")
            self.assertIn("--no-index", argv)
            self.assertIn("--offline", argv)
            self.assertNotIn("--force", argv)
            self.assertEqual(argv[argv.index("--link-mode") + 1], "copy")
            wheel = Path(argv[-1])
            self.assertEqual(wheel.name, "evospec-0.9.2-py3-none-any.whl")
            self.assertEqual(wheel.read_bytes(), raw)
            staged.append(wheel)
            for file in old.iterdir():
                file.unlink()
            old.rmdir()
            self._dist("0.9.2")
            self._wheel_source(wheel, "0.9.2", None, copy=True)
            return subprocess.CompletedProcess(argv, 0, "")

        with (
            patch("evospec.update._wheel_digest", side_effect=lambda version, _name: {"0.9.1": old_digest, "0.9.2": latest_digest}[version]),
            patch("evospec.update._fetch", return_value=raw) as fetch,
            patch("evospec.update._tag_commit") as git,
            patch("evospec.update.subprocess.run", side_effect=run) as commands,
        ):
            self.assertEqual(update._perform(self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output), 0)
            self.assertEqual(len(staged), 1)
            self.assertFalse(staged[0].exists())
            fetch.assert_called_once()
            self.assertTrue(update._owned_install(self.root, self.bin, self.site, "0.9.2").wheel_backed)
            self.assertEqual(fetch.call_count, 2)  # Retry eligibility is re-proved with the official wheel.
            git.assert_not_called()
            self.assertEqual(commands.call_count, 3)

    def test_mismatched_wheel_hash_or_installed_payload_refuses_replacement(self) -> None:
        _ = self._wheel(recorded=True)
        with patch("evospec.update._wheel_digest", return_value="a" * 64), patch("evospec.update.subprocess.run") as run:
            with self.assertRaisesRegex(update.UpdateError, "installed wheel SHA-256"):
                _ = update._owned_install(self.root, self.bin, self.site, "0.9.1")
            run.assert_not_called()
        path, digest = self._wheel(recorded=True)
        with patch("evospec.update._wheel_digest", return_value=digest), patch("evospec.update.subprocess.run") as run:
            self.assertEqual(update._owned_install(self.root, self.bin, self.site, "0.9.1").launcher, self.bin / self.name)
            file = self.site / "evospec" / "update.py"
            original = file.read_bytes()
            _ = file.write_bytes(b"not part of the official install")
            with self.assertRaisesRegex(update.UpdateError, "payload does not match"):
                _ = update._perform(self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output)
            _ = file.write_bytes(original)
            for extra in (self.site / "evospec" / "foreign.py", self.site / "evospec-0.9.1.dist-info" / "foreign.txt", self.site / "foreign.pth"):
                with self.subTest(extra=extra):
                    extra.touch()
                    with self.assertRaisesRegex(update.UpdateError, "unexpected file"):
                        _ = update._perform(self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output)
                    extra.unlink()
            _ = path.write_bytes(b"not the official archive")
            with self.assertRaisesRegex(update.UpdateError, "wheel SHA-256 does not match"):
                _ = update._perform(self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output)
            run.assert_not_called()

    def test_replacement_wheel_with_wrong_hash_never_reaches_uv(self) -> None:
        _, old_digest = self._wheel(recorded=False)
        with (
            patch("evospec.update._wheel_digest", side_effect=[old_digest, "a" * 64]),
            patch("evospec.update._fetch", return_value=b"changed download"),
            patch("evospec.update.subprocess.run", return_value=subprocess.CompletedProcess([self.name], 0, "0.9.1\n")) as commands,
        ):
            with self.assertRaisesRegex(update.UpdateError, "wheel SHA-256 does not match"):
                _ = update._perform(self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output)
        self.assertEqual(commands.call_count, 1)
        invocation = commands.call_args
        assert invocation is not None
        self.assertEqual(invocation.args[0], (str(self.bin / self.name), "--version"))

    def test_missing_asset_digest_requires_one_official_sums_record(self) -> None:
        name = "evospec-0.9.1-py3-none-any.whl"
        digest = "a" * 64
        url = f"{update._REPO}/releases/download/v0.9.1"
        release = {**_release("0.9.1"), "assets": [
            {"name": name, "browser_download_url": f"{url}/{name}", "state": "uploaded", "digest": None},
            {"name": "SHA256SUMS", "browser_download_url": f"{url}/SHA256SUMS", "state": "uploaded"},
        ]}
        row = f"{digest}  {name}\n".encode()
        with patch("evospec.update._api", return_value=release), patch("evospec.update._fetch", return_value=row) as fetch:
            self.assertEqual(update._wheel_digest("0.9.1", name), digest)
            fetch.assert_called_once_with(f"{url}/SHA256SUMS", asset=True)
            fetch.return_value = row * 2
            with self.assertRaisesRegex(update.UpdateError, "duplicate"):
                _ = update._wheel_digest("0.9.1", name)

    def test_official_asset_digest_does_not_require_a_sums_download(self) -> None:
        name = "evospec-0.9.1-py3-none-any.whl"
        digest = "a" * 64
        release = {**_release("0.9.1"), "assets": [{
            "name": name, "browser_download_url": f"{update._REPO}/releases/download/v0.9.1/{name}",
            "state": "uploaded", "digest": f"sha256:{digest}",
        }]}
        with patch("evospec.update._api", return_value=release), patch("evospec.update._fetch") as fetch:
            self.assertEqual(update._wheel_digest("0.9.1", name), digest)
        fetch.assert_not_called()

    def test_drifted_or_custom_installations_are_not_replaced(self) -> None:
        original = self.receipt.read_text(encoding="utf-8")
        for bad_receipt in (
            original.replace(update._REPO, "https://example.org/fork"),
            original.replace("?rev=v0.9.1", "?rev=main"),
            original.replace('from="evospec"', 'from="other"', 1),
            original.replace(self.bin.as_posix(), self.workspace.as_posix(), 1),
            original + '[tool.options]\nno-index=true\n',
            original + '[tool.options]\nlink-mode="hardlink"\n',
            original + '[tool.options]\nlink-mode="copy"\nno-binary=true\n',
        ):
            with self.subTest(bad_receipt=bad_receipt):
                _ = self.receipt.write_text(bad_receipt, encoding="utf-8")
                self._blocked_before_uv()

        _ = self.receipt.write_text(original, encoding="utf-8")
        direct = self.site / "evospec-0.9.1.dist-info" / "direct_url.json"
        vcs_bytes = direct.read_bytes()
        _ = direct.write_text('{"url":"file:///manual.whl","archive_info":{}}', encoding="utf-8")
        self._blocked_before_uv()
        _ = direct.write_bytes(vcs_bytes)
        internal = self.scripts / self.name
        bytes_before = internal.read_bytes()
        _ = internal.write_bytes(b"unrelated launcher")
        if os.name == "nt":
            _ = (self.bin / self.name).write_bytes(b"unrelated launcher")
        self._blocked_before_uv()
        _ = internal.write_bytes(bytes_before)
        exported = self.bin / self.name
        exported.unlink()
        _ = exported.write_bytes(b"unrelated launcher")
        self._blocked_before_uv()
        self.assertEqual(exported.read_bytes(), b"unrelated launcher")

    def _blocked_before_uv(self) -> None:
        with patch("evospec.update.subprocess.run") as run, patch("evospec.update._tag_commit", return_value=_OLD):
            with self.assertRaises((ValueError, OSError)):
                _ = update._perform(
                    self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output,
                )
            run.assert_not_called()

    def test_uv_failure_does_not_run_a_second_installer_or_claim_success(self) -> None:
        with (
            patch("evospec.update._tag_commit", return_value=_OLD),
            patch("evospec.update.subprocess.run", side_effect=[
                subprocess.CompletedProcess([self.name], 0, "0.9.1\n"), subprocess.CalledProcessError(7, "uv"),
            ]) as run,
        ):
            with self.assertRaisesRegex(update.UpdateError, r"uv tool install failed \(exit 7\)"):
                _ = update._perform(
                    self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output,
                )
        self.assertEqual(run.call_count, 2)
        self.assertNotIn("Updated EvoSpec", self.output.getvalue())

    def test_bad_current_launcher_version_stops_before_uv_install(self) -> None:
        with (
            patch("evospec.update._tag_commit", return_value=_OLD),
            patch("evospec.update.subprocess.run", return_value=subprocess.CompletedProcess([self.name], 0, "0.1.0\n")) as run,
        ):
            with self.assertRaisesRegex(update.UpdateError, "current EvoSpec launcher did not report"):
                _ = update._perform(
                    self.uv, self.root, self.bin, self.site, self.python, "0.9.1", "0.9.2", {}, self.output,
                )
            invocation = run.call_args
            assert invocation is not None
            self.assertEqual(invocation.args[0], (str(self.bin / self.name), "--version"))
            self.assertEqual(run.call_count, 1)
