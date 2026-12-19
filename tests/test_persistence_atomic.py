from __future__ import annotations

import errno
import unittest
import os
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import cast
from unittest.mock import patch
from uuid import uuid4

from evospec.continuity import ContinuityError, _empty_state, execute as execute_continuity
from evospec.domain import ContinuityStateData
from evospec.persistence import (
    ContinuityPersistence,
    FileOperations,
    IntegrationRegistryError,
    JsonValue,
    encode_json,
    load_integration_providers,
    load_integration_index,
    save_integration_providers,
    update_integration_index,
)
from tests._tempdir import TemporaryDirectory, private_fixture_home

class FailSecondReplace(FileOperations):
    def __init__(self) -> None:
        self.replace_count = 0

    def replace(self, source: Path, target: Path) -> None:
        self.replace_count += 1
        if self.replace_count == 2:
            raise OSError("injected second replacement failure")
        super().replace(source, target)


class AtomicPersistenceTests(unittest.TestCase):
    @staticmethod
    def _tree_snapshot(root: Path) -> dict[Path, tuple[str, bytes | str | None]]:
        snapshot: dict[Path, tuple[str, bytes | str | None]] = {}
        for path in root.rglob("*"):
            relative = path.relative_to(root)
            if path.is_symlink():
                snapshot[relative] = ("symlink", os.readlink(path))
            elif path.is_dir():
                snapshot[relative] = ("directory", None)
            else:
                snapshot[relative] = ("file", path.read_bytes())
        return snapshot

    @staticmethod
    def _seed_continuity(
        root: Path,
    ) -> tuple[ContinuityPersistence, ContinuityStateData]:
        _ = execute_continuity(root, "specify", 0, "ses_size_bound_123", {
            "title": "Bounded journal",
            "outcome": "A pending journal remains recoverable.",
            "criteria": [{
                "description": "Persistence tests pass.",
                "check_kind": "python-unittest",
                "check_target": "tests.test_persistence_atomic",
            }],
            "increments": [],
            "tasks": [{"title": "Check recovery", "criteria": [0]}],
        })
        store = ContinuityPersistence(root)
        current = store.load()
        if current is None:
            raise AssertionError("expected initialized continuity state")
        return store, current

    def test_denied_journal_creation_is_not_a_name_collision(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            before = self._tree_snapshot(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            denied = PermissionError(errno.EACCES, "fixture refused creation")
            # Windows can report W_OK even when the sandbox rejects every create.
            # Bound the old mkstemp path as well so a regression cannot stall CI.
            with patch.object(tempfile, "TMP_MAX", 4), patch.object(os, "access", return_value=True), \
                    patch.object(os, "open", side_effect=denied) as create:
                with self.assertRaises(ContinuityError) as raised:
                    store.commit(current, candidate, {})
            self.assertEqual(create.call_count, 1)
            self.assertEqual(raised.exception.code, "WRITE_PERMISSION_DENIED")
            self.assertEqual(self._tree_snapshot(root), before)

    def test_staging_retries_only_real_collisions_without_touching_the_other_file(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_integration_providers(root, {"opencode"})
            directory = root / ".evospec"
            occupied = uuid4()
            other = directory / f".integrations.json.{occupied.hex}.tmp"
            other.write_bytes(b"someone else's staging file")
            with patch("evospec.persistence.uuid4", side_effect=[occupied, uuid4()]) as names:
                save_integration_providers(root, {"codex"})
            self.assertEqual(names.call_count, 2)
            self.assertEqual(other.read_bytes(), b"someone else's staging file")
            self.assertEqual(load_integration_providers(root), ("codex",))
            self.assertEqual(list(directory.glob("*.tmp")), [other])
            before = self._tree_snapshot(root)
            with patch("evospec.persistence.uuid4", side_effect=[occupied] * 9) as names:
                with self.assertRaises(IntegrationRegistryError):
                    save_integration_providers(root, {"opencode"})
            self.assertEqual(names.call_count, 8)
            self.assertEqual(self._tree_snapshot(root), before)

    def test_registry_staging_is_private_and_exclusive(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(os, "open", wraps=os.open) as opened:
                save_integration_providers(root, {"opencode"})
            staged = [call.args for call in opened.call_args_list if call.args[1] & os.O_CREAT]
            self.assertEqual(len(staged), 1)
            path, flags, mode = staged[0]
            self.assertEqual(Path(path).parent.resolve(), (root / ".evospec").resolve())
            self.assertTrue(flags & os.O_EXCL)
            self.assertEqual(mode, 0o600)
            self.assertFalse(Path(path).exists())

    def test_directory_sync_denial_after_replacement_still_requires_inspection(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            with patch.object(FileOperations, "fsync_directory", side_effect=PermissionError):
                with self.assertRaises(ContinuityError) as raised:
                    store.commit(current, candidate, {})
            self.assertEqual(raised.exception.code, "PUBLICATION_UNCERTAIN")
            pending = store.load()
            assert pending is not None
            self.assertIsNotNone(pending["pending"])
            store.recover_pending(pending)
            self.assertEqual(store.load(), candidate)

    def test_integration_registry_is_independent_of_composed_authority(self) -> None:
        with TemporaryDirectory(prefix="evospec-composed-integration-registry-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            authority_path = root / ".evospec" / "continuity.json"
            before = authority_path.read_bytes()

            save_integration_providers(root, {"opencode"})

            self.assertEqual(load_integration_providers(root), ("opencode",))
            self.assertEqual(authority_path.read_bytes(), before)
            self.assertEqual(store.load(), current)

    def test_project_index_failed_publication_keeps_prior_snapshot(self) -> None:
        with TemporaryDirectory() as temporary:
            home = private_fixture_home(Path(temporary))
            with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
                self.assertEqual(load_integration_index(), {})
                self.assertEqual(list(home.iterdir()), [])
                one, two = home / "one", home / "two"
                update_integration_index(one, (1, 2), (1, 2, 1, 3, 4))
                snapshot = self._tree_snapshot(home)
                index = next(home.rglob("projects.json"))
                denied = PermissionError(errno.EACCES, "fixture replace denied", str(index))
                with patch.object(os, "replace", side_effect=denied):
                    with self.assertRaisesRegex(IntegrationRegistryError, "could not be updated: fixture replace denied"):
                        update_integration_index(two, (1, 5), (1, 5, 1, 6, 7))
                self.assertEqual(self._tree_snapshot(home), snapshot)
                self.assertEqual(load_integration_index(), {one: (1, 2, 1, 3, 4)})

    def test_project_index_rejects_malformed_json_without_overwriting_it(self) -> None:
        with TemporaryDirectory() as temporary:
            home = private_fixture_home(Path(temporary))
            with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
                update_integration_index(home / "one", (1, 2), (1, 2, 1, 3, 4))
                index = next(home.rglob("projects.json"))
                malformed = b'{"schema": 1, "projects":'
                _ = index.write_bytes(malformed)

                with self.assertRaisesRegex(IntegrationRegistryError, "integration index could not be updated"):
                    update_integration_index(home / "two", (1, 5), (1, 5, 1, 6, 7))
                self.assertEqual(index.read_bytes(), malformed)

    def test_project_index_serializes_process_writers(self) -> None:
        with TemporaryDirectory() as temporary:
            home = private_fixture_home(Path(temporary))
            environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ}
            environment.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home))
            code = """
import sys, time
from pathlib import Path
from evospec.persistence import FileOperations, update_integration_index
original = FileOperations.replace
def delayed(self, source, target):
    time.sleep(0.35)
    original(self, source, target)
FileOperations.replace = delayed
path, inode = Path(sys.argv[1]), int(sys.argv[2])
update_integration_index(path, (1, inode), (1, inode, 1, inode + 1, 4))
"""
            checkout = Path(__file__).resolve().parents[1]
            one, two = home / "one", home / "two"
            with (
                subprocess.Popen((sys.executable, "-B", "-c", code, str(one), "2"), cwd=checkout, env=environment) as first,
                subprocess.Popen((sys.executable, "-B", "-c", code, str(two), "5"), cwd=checkout, env=environment) as second,
            ):
                self.assertEqual(first.wait(timeout=30), 0)
                self.assertEqual(second.wait(timeout=30), 0)
            with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
                self.assertEqual(load_integration_index(), {one: (1, 2, 1, 3, 4), two: (1, 5, 1, 6, 4)})

    def test_legacy_marker_blocks_composed_initialization_and_first_commit_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="evospec-legacy-first-") as temporary:
            root = Path(temporary)
            marker = root / ".evospec" / "state.json"
            marker.parent.mkdir()
            _ = marker.write_bytes(b"\xffhistorical bytes, not JSON")
            before = self._tree_snapshot(root)
            original_tempdir = tempfile.tempdir
            tempfile.tempdir = str(root)
            try:
                store = ContinuityPersistence(root)
                with self.assertRaises(ContinuityError) as raised:
                    _ = store.load()
                self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")

                with self.assertRaises(ContinuityError) as raised:
                    execute_continuity(root, "specify", 0, "ses_legacy_guard_123", {
                        "title": "Must not initialize",
                        "outcome": "Legacy authority remains untouched.",
                        "criteria": [{
                            "description": "Legacy state blocks Composed.",
                            "check_kind": "python-unittest",
                            "check_target": "tests.test_persistence_atomic",
                        }],
                        "increments": [],
                        "tasks": [{"title": "Check the guard", "criteria": [0]}],
                    })
                self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")

                current = _empty_state(root)
                candidate = deepcopy(current)
                candidate["revision"] += 1
                with self.assertRaises(ContinuityError) as raised:
                    store.commit(current, candidate, {})
                self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")
                self.assertEqual(self._tree_snapshot(root), before)
            finally:
                tempfile.tempdir = original_tempdir

    def test_legacy_marker_blocks_pending_recovery_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="evospec-legacy-pending-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            pending_document = "specs/999-legacy-guard/plan.md"
            failing_store = ContinuityPersistence(root, FailSecondReplace())

            with self.assertRaises(ContinuityError) as raised:
                with failing_store.transaction():
                    failing_store.commit(
                        current, candidate, {pending_document: (b"must not recover\n", None)},
                    )
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            continuity_marker = root / ".evospec" / "continuity.json"
            pending_bytes = continuity_marker.read_bytes()
            pending_state = store.load()
            self.assertIsNotNone(pending_state)
            if pending_state is None:
                return
            self.assertIsNotNone(pending_state["pending"])
            document_path = root / pending_document
            self.assertFalse(document_path.exists())

            legacy_marker = root / ".evospec" / "state.json"
            legacy_bytes = b"\xffcorrupt historical marker"
            _ = legacy_marker.write_bytes(legacy_bytes)
            before = self._tree_snapshot(root)

            with self.assertRaises(ContinuityError) as raised:
                store.recover_pending(pending_state)
            self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")
            self.assertEqual(self._tree_snapshot(root), before)

            with self.assertRaises(ContinuityError) as raised:
                execute_continuity(
                    root, "resume", current["revision"], "ses_legacy_resume_123",
                )
            self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")
            self.assertEqual(self._tree_snapshot(root), before)
            self.assertEqual(continuity_marker.read_bytes(), pending_bytes)
            self.assertEqual(legacy_marker.read_bytes(), legacy_bytes)
            self.assertFalse(document_path.exists())

    def test_legacy_symlink_marker_blocks_composed_load_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="evospec-legacy-symlink-") as temporary:
            root = Path(temporary)
            marker = root / ".evospec" / "state.json"
            marker.parent.mkdir()
            target = root / ".evospec" / "historical-target"
            _ = target.write_bytes(b"historical target")
            try:
                marker.symlink_to(target)
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"symlink creation is unavailable: {error}")
            before = self._tree_snapshot(root)

            with self.assertRaises(ContinuityError) as raised:
                _ = ContinuityPersistence(root).load()

            self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")
            self.assertEqual(self._tree_snapshot(root), before)

    def test_oversized_continuity_journal_is_rejected_before_publication(self) -> None:
        with TemporaryDirectory(prefix="evospec-continuity-size-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            content = b"\x01" * 350_000
            writes: dict[str, tuple[bytes, str | None]] = {
                relative: (content, None)
                for relative in (
                    "specs/999-size-bound/spec.md",
                    "specs/999-size-bound/plan.md",
                )
            }
            marker = root / ".evospec" / "continuity.json"
            before_marker = marker.read_bytes()
            failing_store = ContinuityPersistence(root, FailSecondReplace())

            with self.assertRaises(ContinuityError) as raised:
                with failing_store.transaction():
                    failing_store.commit(current, candidate, writes)

            try:
                recovered = store.load()
            except ContinuityError as error:
                load_error = error.code
            else:
                load_error = None
                if (
                    recovered is None
                    or recovered["pending"] is not None
                    or recovered["revision"] != current["revision"]
                ):
                    load_error = "STATE_CHANGED"
            self.assertEqual(
                (
                    raised.exception.code,
                    marker.stat().st_size > 4 * 1024 * 1024,
                    load_error,
                    marker.read_bytes() == before_marker,
                    any((root / relative).exists() for relative in writes),
                ),
                ("LIMIT_EXCEEDED", False, None, True, False),
            )

    def test_continuity_state_reader_accepts_exact_bound_and_rejects_one_byte_over(self) -> None:
        with TemporaryDirectory(prefix="evospec-continuity-reader-bound-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            maximum = 4 * 1024 * 1024
            exact = deepcopy(current)
            documents = dict(exact["documents"])
            initial_path = "specs/999-" + "a" + "/spec.md"
            documents[initial_path] = "0" * 64
            exact["documents"] = documents
            padding = maximum - len(encode_json(cast(JsonValue, cast(object, exact))))
            self.assertGreater(padding, 0)
            _ = documents.pop(initial_path)
            exact_path = "specs/999-" + "a" * (padding + 1) + "/spec.md"
            documents[exact_path] = "0" * 64
            exact_bytes = encode_json(cast(JsonValue, cast(object, exact)))
            self.assertEqual(len(exact_bytes), maximum)

            marker = root / ".evospec" / "continuity.json"
            _ = marker.write_bytes(exact_bytes)
            self.assertEqual(store.load(), exact)

            oversized = deepcopy(exact)
            oversized_documents = dict(oversized["documents"])
            _ = oversized_documents.pop(exact_path)
            oversized_documents[f"{exact_path[:-len('/spec.md')]}a/spec.md"] = "0" * 64
            oversized["documents"] = oversized_documents
            oversized_bytes = encode_json(cast(JsonValue, cast(object, oversized)))
            self.assertEqual(len(oversized_bytes), maximum + 1)
            _ = marker.write_bytes(oversized_bytes)
            with self.assertRaises(ContinuityError) as raised:
                _ = store.load()
            self.assertEqual(raised.exception.code, "CORRUPT_CONTINUITY")

    def test_oversized_continuity_state_is_rejected_without_mutation(self) -> None:
        with TemporaryDirectory(prefix="evospec-continuity-state-size-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            feature_id = next(iter(current["features"]))
            candidate["session_features"] = {
                **current["session_features"],
                **{
                    f"ses_pad_{number:05d}_" + "x" * 240: feature_id
                    for number in range(18_000)
                },
            }
            marker = root / ".evospec" / "continuity.json"
            before_marker = marker.read_bytes()

            with self.assertRaises(ContinuityError) as raised:
                with store.transaction():
                    store.commit(current, candidate, {})

            self.assertEqual(raised.exception.code, "LIMIT_EXCEEDED")
            self.assertIn("4 MiB", str(raised.exception))
            self.assertEqual(marker.read_bytes(), before_marker)
            self.assertEqual(store.load(), current)

    def test_near_bound_interrupted_journal_recovers_to_next_valid_state(self) -> None:
        with TemporaryDirectory(prefix="evospec-continuity-near-bound-") as temporary:
            root = Path(temporary)
            store, current = self._seed_continuity(root)
            candidate = deepcopy(current)
            candidate["revision"] += 1
            content = b"\x01" * 348_000
            writes: dict[str, tuple[bytes, str | None]] = {
                relative: (content, None)
                for relative in (
                    "specs/999-size-bound/spec.md",
                    "specs/999-size-bound/plan.md",
                )
            }
            failing_store = ContinuityPersistence(root, FailSecondReplace())
            with self.assertRaises(ContinuityError) as raised:
                with failing_store.transaction():
                    failing_store.commit(current, candidate, writes)
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")

            marker = root / ".evospec" / "continuity.json"
            journal_bytes = marker.read_bytes()
            self.assertGreater(len(journal_bytes), 4_150_000)
            self.assertLessEqual(len(journal_bytes), 4 * 1024 * 1024)
            pending = store.load()
            if pending is None or pending["pending"] is None:
                self.fail("expected readable interrupted journal")
            self.assertEqual(pending["revision"], current["revision"])
            self.assertEqual(
                pending["pending"]["next_state"]["revision"],
                candidate["revision"],
            )
            with store.transaction():
                store.recover_pending(pending)
            recovered = store.load()
            self.assertIsNotNone(recovered)
            if recovered is None:
                return
            self.assertEqual(recovered["revision"], candidate["revision"])
            self.assertIsNone(recovered["pending"])
            for relative in writes:
                self.assertEqual((root / relative).read_bytes(), content)
