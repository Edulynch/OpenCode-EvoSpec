from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from typing import Final
from unittest.mock import patch

from tests._tempdir import TemporaryDirectory
from evospec import agent_protocol, version
from evospec.version import read_version, source_version
from scripts.validate_release_identity import GitResult, validate_release_identity

ROOT: Final = Path(__file__).resolve().parents[1]


class ReleaseIdentityTests(unittest.TestCase):
    def test_source_protocol_rejects_bad_identity_before_dispatch(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        project = '[project]\nname = "evospec"\ndynamic = ["version"]\n'
        for config, marker in (
            (project, None),
            (project, b"v0.6.0\n"),
            *((config, b"v0.6.0") for config in (
                "project = []",
                "tool = false\n" + project,
                project + "[tool]\nsetuptools = 7\n",
                project + "[tool.setuptools]\ndynamic = []\n",
                project + '[tool.setuptools.dynamic]\nversion = {attr = "other.version"}\n',
                project.replace('["version"]', '"version"'),
                project.replace('["version"]', "[true]"),
                project.replace('"evospec"', "42"),
            )),
        ):
            (root / "pyproject.toml").write_text(config, encoding="utf-8")
            if marker is not None:
                (root / ".project-version").write_bytes(marker)
            target = io.BytesIO()
            with (
                self.subTest(config=config, marker=marker),
                patch.object(version, "__file__", str(root / "evospec/version.py")),
                patch.object(sys, "stdout", SimpleNamespace(buffer=target)),
                patch.object(agent_protocol, "execute") as dispatch,
            ):
                self.assertEqual(agent_protocol.main(("--root", str(root))), 2)
                self.assertEqual(json.loads(target.getvalue())["error"]["code"], "INVALID_RUNTIME_IDENTITY")
                dispatch.assert_not_called()
                self.assertFalse((root / ".evospec").exists())

    def test_identity_accepts_exact_stable_authority_at_annotated_head(self) -> None:
        with TemporaryDirectory() as temporary:
            repository = self._repository(Path(temporary), "0.1.0")
            self._git(repository, "tag", "-a", "v0.1.0", "-m", "release")
            self.assertIsNone(validate_release_identity(repository))

    def test_version_authority_rejects_missing_malformed_and_second_declaration(self) -> None:
        marker = (ROOT / ".project-version").read_bytes()
        self.assertRegex(marker, rb"\Av(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}\Z")
        self.assertEqual(source_version(ROOT), marker[1:].decode("ascii"))
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "missing or invalid"):
                read_version(root)
            for data in (b"0.6.0", b"v0.06.0", b"v0.6.0\n", b"\xef\xbb\xbfv0.6.0", b"v0.6.0+local", b"v0.6.0rc1", b"v0.6.0 v1.2.3"):
                with self.subTest(data=data), self.assertRaisesRegex(ValueError, "missing or invalid"):
                    (root / ".project-version").write_bytes(data)
                    read_version(root)
            (root / ".project-version").write_bytes(b"v0.6.0")
            (root / "pyproject.toml").write_text('[project]\nname = "evospec"\nversion = "9.8.7"\ndynamic = ["version"]\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must derive"):
                source_version(root)

    def test_installed_version_deduplicates_only_the_same_metadata_location(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            module = root / "evospec/version.py"
            module.parent.mkdir()
            module.touch()
            first = root / "evospec-1.2.3.dist-info"
            distinct = root / "evospec-1.2.4.dist-info"
            for owner in (first, distinct):
                owner.mkdir()
                (owner / "RECORD").write_text("evospec/version.py,,\n", encoding="utf-8")
                (owner / "METADATA").write_text("Name: evospec\nVersion: 1.2.3\n", encoding="utf-8")
            original = metadata.Distribution.at(first)
            alias = metadata.Distribution.at(first / ".." / first.name)
            with (
                patch.object(version, "__file__", str(module)),
                patch.object(metadata, "distributions", return_value=(original, alias)) as discover,
            ):
                self.assertEqual(version.runtime_version(), "1.2.3")
                with (
                    patch.object(type(original), "files", original.files),
                    patch.object(original, "locate_file", return_value=None),
                    self.assertRaisesRegex(ValueError, "not a filesystem path"),
                ):
                    version.runtime_version()
                discover.return_value = (original, metadata.Distribution.at(distinct))
                with self.assertRaisesRegex(ValueError, "ambiguous EvoSpec distribution metadata"):
                    version.runtime_version()
                discover.return_value = (original, alias)
                for field in ("Version: invalid\n", "", "Version: 1.2.3\nVersion: 9.8.7\n"):
                    (first / "METADATA").write_text(f"Name: evospec\n{field}", encoding="utf-8")
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, "stable MAJOR.MINOR.PATCH"):
                        version.runtime_version()

    def test_tag_validation_requires_exact_committed_version_authority(self) -> None:
        repository = self._repository(Path(self.enterContext(TemporaryDirectory())), "1.2.3")
        commit = "a" * 40
        tag = b"v1.2.3"
        reference = f"refs/tags/{tag.decode('ascii')}"
        marker = ".project-version"
        regular = f"100644 blob {'b' * 40}\t{marker}\n".encode("ascii")
        replies: dict[tuple[str, ...], GitResult] = {
            ("cat-file", "-t", reference): GitResult(0, b"tag\n", b""),
            ("cat-file", "tag", reference): GitResult(0, b"tag " + tag + b"\n\nRelease\n", b""),
            ("rev-parse", f"{reference}^{{commit}}"): GitResult(0, commit.encode("ascii") + b"\n", b""),
            ("rev-parse", "HEAD"): GitResult(0, commit.encode("ascii") + b"\n", b""),
        }
        for entry, blob, error in (
            (regular, tag, None),
            (regular, b"v9.8.7", "disagrees with the working authority"),
            (regular, tag + b"\n", "disagrees with the working authority"),
            (regular, None, "requires a readable committed"),
            (b"", None, "requires a committed regular"),
            (regular.replace(b"100644", b"120000", 1), tag, "requires a committed regular"),
        ):
            replies[("ls-tree", commit, "--", marker)] = GitResult(0, entry, b"")
            replies[("cat-file", "blob", f"{commit}:{marker}")] = GitResult(0, blob, b"") if blob is not None else GitResult(128, b"", b"")
            with (
                self.subTest(entry=entry, blob=blob),
                patch("scripts.validate_release_identity._git", side_effect=lambda _, *args: replies[args]),
            ):
                result = validate_release_identity(repository)
                if error is None:
                    self.assertIsNone(result)
                else:
                    self.assertIn(error, result or "")

    def test_identity_rejects_lightweight_matching_tag(self) -> None:
        # Given: a repository with a lightweight tag that otherwise matches its version
        with TemporaryDirectory() as temporary:
            repository = self._repository(Path(temporary), "1.2.3")
            self._git(repository, "tag", "v1.2.3")

            # When: release identity is validated
            result = validate_release_identity(repository)

            # Then: an annotated tag is required
            self.assertEqual(result, "release tag v1.2.3 must be annotated")

    def test_identity_rejects_malformed_or_mismatched_tag_name(self) -> None:
        # Given: repositories whose HEAD tags omit the v prefix or use another version
        for tag in ("1.2.3", "v1.2.4"):
            with self.subTest(tag=tag), TemporaryDirectory() as temporary:
                repository = self._repository(Path(temporary), "1.2.3")
                self._git(repository, "tag", "-a", tag, "-m", "release")

                # When: release identity is validated
                result = validate_release_identity(repository)

                # Then: only the exact v<pyproject version> tag can satisfy the gate
                self.assertEqual(result, "missing release tag v1.2.3")

    def test_identity_rejects_annotated_matching_tag_not_pointing_at_head(self) -> None:
        # Given: a matching annotated tag on an earlier commit
        with TemporaryDirectory() as temporary:
            repository = self._repository(Path(temporary), "1.2.3")
            self._git(repository, "tag", "-a", "v1.2.3", "-m", "release")
            _ = (repository / "release.txt").write_text("later commit\n", encoding="utf-8")
            self._git(repository, "add", "release.txt")
            self._git(repository, "commit", "-m", "later")

            # When: release identity is validated
            result = validate_release_identity(repository)

            # Then: the annotated tag must point to HEAD
            self.assertEqual(result, "release tag v1.2.3 must point at HEAD")

    def test_identity_rejects_matching_ref_with_different_embedded_tag_name(self) -> None:
        with TemporaryDirectory() as temporary:
            repository = self._repository(Path(temporary), "1.2.3")
            self._git(repository, "tag", "-a", "v1.2.4", "-m", "tag v1.2.3")
            self._git(repository, "update-ref", "refs/tags/v1.2.3", "refs/tags/v1.2.4")
            self.assertEqual(validate_release_identity(repository), "release tag v1.2.3 must embed the same tag name")

    @staticmethod
    def _repository(root: Path, version: str) -> Path:
        ReleaseIdentityTests._git(root, "init")
        ReleaseIdentityTests._git(root, "config", "user.name", "Release Test")
        ReleaseIdentityTests._git(root, "config", "user.email", "release@example.invalid")
        _ = (root / "pyproject.toml").write_text(
            '[project]\nname = "evospec"\ndynamic = ["version"]\n', encoding="utf-8"
        )
        (root / ".project-version").write_bytes(f"v{version}".encode("ascii"))
        ReleaseIdentityTests._git(root, "add", "pyproject.toml", ".project-version")
        ReleaseIdentityTests._git(root, "commit", "-m", "initial")
        return root

    @staticmethod
    def _git(repository: Path, *arguments: str) -> None:
        _ = subprocess.run(("git", *arguments), cwd=repository, check=True)
