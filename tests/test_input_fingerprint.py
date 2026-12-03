from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from evospec import input_fingerprint
from evospec.input_fingerprint import (
    INPUT_FINGERPRINT_VERSION,
    INPUT_POLICY_DIGEST,
    INPUT_POLICY_ID,
    InputFingerprintError,
    repository_input_snapshot,
    sanitized_test_environment,
    test_environment_profile_digest,
)


def repository_id(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]


class InputFingerprintTests(unittest.TestCase):
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self.root = Path()

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="evospec-r3b-fingerprint-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def snapshot(self):
        return repository_input_snapshot(self.root, repository_id(self.root))

    def test_01_hashes_all_nonexcluded_regular_files_in_canonical_order(self) -> None:
        (self.root / ".git").mkdir()
        (self.root / ".git" / "ignored-by-policy").write_text("git metadata")
        (self.root / ".evospec").mkdir()
        (self.root / ".evospec" / "continuity.json").write_text("managed Continuity state")
        (self.root / ".gitignore").write_text("ignored.txt\n")
        (self.root / "ignored.txt").write_text("still an input")
        (self.root / "z.txt").write_bytes(b"z")
        (self.root / "a.txt").write_bytes(b"a")
        snapshot = self.snapshot()

        self.assertEqual(snapshot.version, INPUT_FINGERPRINT_VERSION)
        self.assertEqual(snapshot.policy_id, INPUT_POLICY_ID)
        self.assertEqual(snapshot.policy_digest, INPUT_POLICY_DIGEST)
        self.assertEqual(snapshot.file_count, 4)
        self.assertEqual(snapshot.total_bytes, sum(len(item.read_bytes()) for item in (
            self.root / ".gitignore", self.root / "ignored.txt", self.root / "z.txt", self.root / "a.txt",
        )))
        entries = []
        for item in (self.root / ".gitignore", self.root / "a.txt", self.root / "ignored.txt", self.root / "z.txt"):
            info = item.stat()
            entries.append([
                item.relative_to(self.root).as_posix(),
                info.st_size,
                bool(info.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)),
                hashlib.sha256(item.read_bytes()).hexdigest(),
            ])
        root_identity = repository_id(self.root)
        expected = hashlib.sha256(json.dumps({
            "version": INPUT_FINGERPRINT_VERSION,
            "policy": {"id": INPUT_POLICY_ID, "digest": INPUT_POLICY_DIGEST},
            "root_identity": root_identity,
            "repository_id": root_identity,
            "files": entries,
            "directories": [],
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        self.assertEqual(snapshot.fingerprint, expected)

    def test_02_ignored_and_untracked_content_and_executable_bit_change_fingerprint(self) -> None:
        source = self.root / "ignored.bin"
        source.write_bytes(b"first")
        first = self.snapshot().fingerprint
        source.write_bytes(b"other")
        second = self.snapshot().fingerprint
        self.assertNotEqual(first, second)
        if os.name != "nt":
            source.chmod(source.stat().st_mode | stat.S_IXUSR)
            self.assertNotEqual(second, self.snapshot().fingerprint)

    def test_02b_empty_directory_presence_changes_fingerprint(self) -> None:
        before = self.snapshot()
        directory = self.root / "empty"
        directory.mkdir()
        after = self.snapshot()
        self.assertNotEqual(before.fingerprint, after.fingerprint)
        self.assertEqual(after.directory_paths, ("empty",))
        directory.rmdir()
        self.assertEqual(self.snapshot().fingerprint, before.fingerprint)

    def test_03_only_exact_root_managed_names_are_excluded(self) -> None:
        (self.root / ".GIT").write_text("included")
        (self.root / ".EVOSPEC").write_text("included")
        self.assertEqual(self.snapshot().file_count, 2)

    def test_04_symlinks_fail_closed(self) -> None:
        target = self.root / "target.txt"
        target.write_text("input")
        link = self.root / "link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable")
        with self.assertRaises(InputFingerprintError):
            self.snapshot()
        link.unlink()

    def test_04b_hardlinks_fail_closed(self) -> None:
        target = self.root / "target.txt"
        target.write_text("input")
        alias = self.root / "alias.txt"
        try:
            os.link(target, alias)
        except OSError:
            self.skipTest("hard links are unavailable")
        with self.assertRaises(InputFingerprintError):
            self.snapshot()
        alias.unlink()

    def test_05_casefold_collisions_fail_closed(self) -> None:
        (self.root / "Case.txt").write_text("one")
        first = self.root / "Case.txt"
        second = self.root / "case.txt"
        second.write_text("two")
        if first.samefile(second):
            self.skipTest("repository filesystem is case-insensitive")
        with self.assertRaises(InputFingerprintError):
            self.snapshot()

    def test_06_special_files_and_unreadable_entries_fail_closed(self) -> None:
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO creation is unavailable")
        os.mkfifo(self.root / "pipe")
        with self.assertRaises(InputFingerprintError):
            self.snapshot()

    def test_07_file_and_entry_limits_fail_without_partial_snapshot(self) -> None:
        (self.root / "input").write_text("bounded")
        with patch.object(input_fingerprint, "MAX_INPUT_FILES", 0):
            with self.assertRaises(InputFingerprintError):
                self.snapshot()
        with patch.object(input_fingerprint, "MAX_INPUT_ENTRIES", 0):
            with self.assertRaises(InputFingerprintError):
                self.snapshot()

    def test_08_byte_and_depth_limits_fail_without_partial_snapshot(self) -> None:
        (self.root / "input").write_bytes(b"too much")
        with patch.object(input_fingerprint, "MAX_INPUT_BYTES", 2):
            with self.assertRaises(InputFingerprintError):
                self.snapshot()
        (self.root / "nested").mkdir()
        (self.root / "nested" / "input").write_bytes(b"x")
        with patch.object(input_fingerprint, "MAX_INPUT_DEPTH", 0):
            with self.assertRaises(InputFingerprintError):
                self.snapshot()

    def test_09_mutation_between_scans_and_wrong_root_identity_fail(self) -> None:
        (self.root / "input").write_text("before")
        original = input_fingerprint._scan_once
        calls = 0

        def mutate_between(root: Path):
            nonlocal calls
            calls += 1
            result = original(root)
            if calls == 1:
                (self.root / "input").write_text("after")
            return result

        with patch.object(input_fingerprint, "_scan_once", side_effect=mutate_between):
            with self.assertRaises(InputFingerprintError):
                self.snapshot()
        with self.assertRaises(InputFingerprintError):
            repository_input_snapshot(self.root, "wrong-root")

    def test_09b_windows_path_and_handle_metadata_keep_identity_checks(self) -> None:
        def file_stat(**changes: int) -> os.stat_result:
            # Simula los dos orígenes de metadatos sin depender del Windows del CI.
            fields = {
                "st_dev": 1,
                "st_ino": 42,
                "st_mode": stat.S_IFREG | stat.S_IREAD,
                "st_size": 10,
                "st_mtime_ns": 200,
                "st_ctime_ns": 100,
                "st_birthtime_ns": 100,
                "st_nlink": 1,
                "st_file_attributes": 0,
            }
            fields.update(changes)
            return cast(os.stat_result, cast(object, SimpleNamespace(**fields)))

        from_path = file_stat()
        from_handle = file_stat(st_ctime_ns=150)
        execute_bits = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        executable_path = file_stat(st_mode=from_path.st_mode | execute_bits)

        with patch.object(input_fingerprint, "_WINDOWS_STAT_DIFFERENCES", True):
            # La creación coincide; solo el ctime del descriptor refleja cambios.
            self.assertTrue(input_fingerprint._same_file(from_path, from_handle, path_to_descriptor=True))
            self.assertFalse(input_fingerprint._same_file(from_path, from_handle))
            self.assertTrue(input_fingerprint._same_file(executable_path, from_handle, path_to_descriptor=True))
            self.assertFalse(input_fingerprint._same_file(from_handle, executable_path, path_to_descriptor=True))
            self.assertFalse(input_fingerprint._same_file(executable_path, from_path))

            partial = file_stat(st_mode=from_path.st_mode | stat.S_IXUSR)
            self.assertFalse(input_fingerprint._same_file(partial, from_handle, path_to_descriptor=True))
            self.assertFalse(input_fingerprint._same_file(executable_path, partial, path_to_descriptor=True))
            directory_mode = stat.S_IFDIR | stat.S_IRUSR
            self.assertFalse(input_fingerprint._same_file(
                file_stat(st_mode=directory_mode | execute_bits),
                file_stat(st_mode=directory_mode),
                path_to_descriptor=True,
            ))

            for field in ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns",
                          "st_birthtime_ns", "st_nlink", "st_file_attributes"):
                with self.subTest(changed_field=field):
                    change = stat.S_IWUSR if field == "st_mode" else 1
                    modified = file_stat(**{field: getattr(from_handle, field) + change, "st_ctime_ns": 150})
                    self.assertFalse(input_fingerprint._same_file(executable_path, modified, path_to_descriptor=True))

            # Sin birthtime no se relaja la comparación: se falla de forma segura.
            without_birthtime = cast(os.stat_result, cast(object, SimpleNamespace(**{
                field: value for field, value in vars(from_handle).items() if field != "st_birthtime_ns"
            })))
            self.assertFalse(input_fingerprint._same_file(from_path, without_birthtime, path_to_descriptor=True))

        with patch.object(input_fingerprint, "_WINDOWS_STAT_DIFFERENCES", False):
            self.assertFalse(input_fingerprint._same_file(from_path, from_handle, path_to_descriptor=True))
            self.assertFalse(input_fingerprint._same_file(executable_path, from_path, path_to_descriptor=True))

    @unittest.skipUnless(os.name == "nt", "Windows-only path/descriptor regression")
    def test_09c_windows_snapshot_accepts_rewritten_regular_file(self) -> None:
        target = self.root / "input.txt"
        target.write_text("first", encoding="utf-8")
        target.write_text("second", encoding="utf-8")
        before = self.snapshot()
        target.write_text("third", encoding="utf-8")
        self.assertNotEqual(before.fingerprint, self.snapshot().fingerprint)

    @unittest.skipUnless(os.name == "nt", "Windows-only executable regression")
    def test_09d_windows_readers_accept_copied_python_executable(self) -> None:
        target = self.root / "input.exe"
        shutil.copyfile(sys.executable, target)
        content = target.read_bytes()
        digest = hashlib.sha256(content).hexdigest()

        with self.subTest(reader="scanner"):
            snapshot = self.snapshot()
            self.assertEqual(snapshot, self.snapshot())
            self.assertEqual(snapshot.file_sha256, ((target.name, digest),))
            entries, _, _ = input_fingerprint._scan_once(self.root)
            self.assertTrue(entries[0].executable)

        with self.subTest(reader="bounded reader"):
            self.assertEqual(
                input_fingerprint.read_repository_file(self.root, target.name, digest, max_bytes=len(content)),
                content,
            )

    def test_09e_readers_reject_path_mode_change_even_with_windows_stat_difference(self) -> None:
        target = self.root.resolve() / "input.txt"
        content = b"unchanged"
        target.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        original_lstat = Path.lstat
        observations = 0

        def lstat_with_mode_change(path: Path) -> os.stat_result:
            nonlocal observations
            info = original_lstat(path)
            if path != target:
                return info
            observations += 1
            if observations != 2:
                return info
            fields = {
                field: getattr(info, field)
                for field in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns",
                              "st_birthtime_ns", "st_nlink", "st_file_attributes")
                if hasattr(info, field)
            }
            fields["st_mode"] = info.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
            return cast(os.stat_result, cast(object, SimpleNamespace(**fields)))

        with (
            patch.object(input_fingerprint, "_WINDOWS_STAT_DIFFERENCES", True),
            patch.object(Path, "lstat", lstat_with_mode_change),
        ):
            with self.subTest(reader="scanner"):
                with self.assertRaisesRegex(InputFingerprintError, "changed during fingerprinting"):
                    self.snapshot()
                self.assertEqual(observations, 2)
            observations = 0
            with self.subTest(reader="bounded reader"):
                with self.assertRaisesRegex(InputFingerprintError, "no longer matches its verified snapshot"):
                    input_fingerprint.read_repository_file(self.root, target.name, digest, max_bytes=len(content))
                self.assertEqual(observations, 2)

    def test_10_environment_profile_excludes_ambient_home_credentials_and_config(self) -> None:
        runtime = str(Path(sys.executable).resolve())
        environment = sanitized_test_environment(
            self.root,
            runtime,
            {
                "PATH": "ambient-path",
                "HOME": "secret-home",
                "APPDATA": "user-config",
                "TOKEN": "secret-token",
            },
        )
        self.assertEqual(environment["PATH"], str(Path(runtime).parent))
        self.assertEqual(environment["TEMP"], str(self.root.resolve()))
        self.assertEqual(environment["TMP"], str(self.root.resolve()))
        self.assertNotIn("HOME", environment)
        self.assertNotIn("APPDATA", environment)
        self.assertNotIn("TOKEN", environment)
        digest = test_environment_profile_digest(environment)
        self.assertEqual(len(digest), 64)
        self.assertNotIn("secret-token", digest)


if __name__ == "__main__":
    unittest.main()
