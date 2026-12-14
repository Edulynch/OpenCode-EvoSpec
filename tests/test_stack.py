from __future__ import annotations

import json
import unittest
from hashlib import sha256
from pathlib import Path
from typing import cast
from unittest.mock import patch

from evospec.agent_protocol import execute as protocol
from evospec.continuity import execute
from evospec.continuity_documents import (
    constitution_decision,
    project_decisions_write,
    read_constitution_markdown,
    read_constitution_decision,
    read_project_decisions,
)
from evospec.domain import (
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    PROJECT_STACK_PATH,
    ContinuityConstitution,
    ContinuityError,
    ContinuityStateData,
)
from evospec.lifecycle import _continuity_digest
from evospec.persistence import BinaryFile, FileOperations
from tests._tempdir import TemporaryDirectory
from tests.test_continuity import FailReplace, _tree_snapshot, spec_request


def _request(root: Path, revision: int, data: dict[str, object]) -> dict[str, object]:
    basis = execute(root, "stack", revision, "author")["stack_basis"] if "stack_basis" not in data else data["stack_basis"]
    return execute(root, "stack", revision, "author", {"decision_phase": "preview", **data, "stack_basis": basis})


def _approve(result: dict[str, object], **data: object) -> dict[str, object]:
    proposal = cast(dict[str, object], result["decision_proposal"])
    return {**data, "decision_phase": "apply", "stack_basis": proposal["stack_basis"], "decision_observation": {
        "binding": proposal["binding"], "message_id": "stack-approval",
    }}


def _legacy_fixture(root: Path, choices: list[str] | None = None, *, final_eol: bytes = b"\n") -> None:
    """Model the admitted v0.8 representation, not a route to create it today."""
    revision = execute(root, "constitution", 0, "author", {
        "decision_phase": "preview", "constitution_markdown": "Work offline.",
    })
    proposal = cast(dict[str, object], revision["decision_proposal"])
    execute(root, "constitution", 0, "author", {
        "decision_phase": "apply", "constitution_markdown": "Work offline.",
        "decision_observation": {"binding": proposal["binding"], "message_id": "legacy-version"},
    }, opencode_observed=True)
    marker = root / ".evospec/continuity.json"
    state: ContinuityStateData = json.loads(marker.read_bytes())
    decision = read_project_decisions((root / PROJECT_DECISIONS_PATH).read_bytes())[0]
    terms: ContinuityConstitution = {
        "principles": ["Work offline."], "technology_stack": ["SQLite", "Local files"] if choices is None else choices,
    }
    decision["decision"] = constitution_decision(terms, None)
    ledger, _ = project_decisions_write(None, state, decision)[PROJECT_DECISIONS_PATH]
    constitution = (
        "# Project Constitution\n\n## Principles\n\n- Work offline.\n\n## Technology Stack\n\n"
        + "".join(f"- {choice}\n" for choice in terms.get("technology_stack", []))
        + "\n<!-- evospec-notes:start -->\n## Technology Stack\n\nNotes are not active terms.\n<!-- evospec-notes:end -->"
    ).encode() + final_eol
    for path, content in ((PROJECT_CONSTITUTION_PATH, constitution), (PROJECT_DECISIONS_PATH, ledger)):
        _ = (root / path).write_bytes(content)
        state["documents"][path] = sha256(content).hexdigest()
    admissions = state.get("decision_admissions")
    assert admissions
    admissions[0]["content_digest"] = _continuity_digest(decision)
    _ = marker.write_text(json.dumps(state), encoding="utf-8")


class StackTests(unittest.TestCase):
    def test_consult_define_and_amend_without_stack_versions_or_stale_overwrite(self) -> None:
        with TemporaryDirectory() as temporary, TemporaryDirectory() as lock:
            root = Path(temporary)
            with patch("evospec.persistence.tempfile.gettempdir", return_value=lock):
                self.assertEqual(execute(root, "stack", None, "author")["stack_status"], "ABSENT")
                self.assertEqual((_tree_snapshot(root), _tree_snapshot(Path(lock))), ({}, {}))
                markdown = "1. SQLite\n2. Python\n3. CSV\n4. Windows\n5. NFC\n6. Local printer\n"
                change: dict[str, object] = {"stack_markdown": markdown}
                approved = _approve(_request(root, 0, change), **change)
                self.assertEqual((_tree_snapshot(root), _tree_snapshot(Path(lock))), ({}, {}))
                payload = json.dumps({
                    "action": "continuity", "operation": "stack", "expected_revision": 0,
                    "session_id": "author", "data": approved,
                })
                self.assertEqual(json.loads(protocol(root, payload))["error"]["code"], "DECISION_AGREEMENT_REQUIRED")
                result = json.loads(protocol(root, payload, opencode_observed=True))["continuity"]
                self.assertTrue(result["stack_changed"])
                self.assertEqual((root / PROJECT_STACK_PATH).read_bytes(), markdown.encode())
                self.assertIn("](stack.md)", (root / "specs/README.md").read_text(encoding="utf-8"))
                self.assertFalse((root / PROJECT_CONSTITUTION_PATH).exists())
                ledger = root / ".evospec/continuity.json"
                self.assertNotIn(PROJECT_STACK_PATH, ledger.read_text(encoding="utf-8"))
                self.assertEqual(_request(root, 1, change)["stack_changed"], False)
                update: dict[str, object] = {"stack_markdown": markdown + "\nKeep it local.\n"}
                approved = _approve(_request(root, 1, update), **update)
                edited = markdown + "\nDirect edit.\n"
                _ = (root / PROJECT_STACK_PATH).write_bytes(edited.encode())
                before = _tree_snapshot(root)
                self.assertEqual(execute(root, "stack", 1, "author")["stack_markdown"], edited)
                with self.assertRaises(ContinuityError) as conflict:
                    execute(root, "stack", 1, "author", approved, opencode_observed=True)
                self.assertEqual(conflict.exception.code, "STALE_STACK")
                self.assertEqual(_tree_snapshot(root), before)
                updated: dict[str, object] = {"stack_markdown": edited + "\nAgreed addition.\n"}
                approved = _approve(_request(root, 1, updated), **updated)
                self.assertEqual(execute(root, "stack", 1, "author", approved, opencode_observed=True)["revision"], 2)
                self.assertEqual((root / PROJECT_STACK_PATH).read_text(encoding="utf-8"), updated["stack_markdown"])

    def test_embedded_separation_is_explicit_recoverable_and_preserves_history(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _legacy_fixture(root)
            constitution = root / PROJECT_CONSTITUTION_PATH
            decisions = (root / PROJECT_DECISIONS_PATH).read_bytes()
            before = _tree_snapshot(root)
            consulted = execute(root, "stack", None, "author")
            self.assertEqual((consulted["stack_status"], consulted["legacy_stack"]), ("LEGACY", ["SQLite", "Local files"]))
            self.assertEqual(_tree_snapshot(root), before)
            version = execute(root, "constitution", None, "author", {"decision_phase": "consult"})
            self.assertEqual(version["constitution_version"], 1)
            change: dict[str, object] = {"separate_stack": True}
            approved = _approve(_request(root, 1, change), **change)
            with self.assertRaises(ContinuityError) as failed:
                execute(root, "stack", 1, "author", approved, FailReplace(4), opencode_observed=True)
            self.assertEqual(failed.exception.code, "RECOVERY_INCOMPLETE")
            self.assertEqual(execute(root, "status", None, "author")["status"], "RECOVERY_REQUIRED")
            execute(root, "resume", 1, "author")
            self.assertEqual(read_constitution_markdown(constitution.read_bytes()), {"principles": ["Work offline."]})
            self.assertIn(b"## Technology Stack\n\nNotes are not active terms.", constitution.read_bytes())
            self.assertEqual((root / PROJECT_DECISIONS_PATH).read_bytes(), decisions)
            self.assertEqual(execute(root, "constitution", None, "author", {"decision_phase": "consult"}), {
                **version, "revision": 2,
                "constitution": {**cast(dict[str, object], version["constitution"]),
                                 "constitution_markdown": constitution.read_bytes().decode()},
            })
            self.assertEqual((root / PROJECT_STACK_PATH).read_text(encoding="utf-8"), "# Technology Stack\n\n- SQLite\n- Local files\n")

    def test_two_sources_require_explicit_reconciliation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _legacy_fixture(root)
            standalone = root / PROJECT_STACK_PATH
            _ = standalone.write_bytes(b"Notes: local printers only.\n")
            snapshot = _tree_snapshot(root)
            self.assertEqual(execute(root, "stack", None, "author")["stack_status"], "CONFLICT")
            requests: tuple[dict[str, object], ...] = ({"stack_markdown": "Overwrite both.\n"}, {"separate_stack": True})
            for data in requests:
                with self.assertRaises(ContinuityError) as conflict:
                    _ = _request(root, 1, data)
                self.assertEqual(conflict.exception.code, "STACK_CONFLICT")
            self.assertEqual(_tree_snapshot(root), snapshot)
            content = "Notes: local printers only.\n\nAgreed legacy choices: SQLite and local files.\n"
            change: dict[str, object] = {"separate_stack": True, "stack_markdown": content}
            approved = _approve(_request(root, 1, change), **change)
            result = execute(root, "stack", 1, "author", approved, opencode_observed=True)
            self.assertEqual(result["stack_status"], "INDEPENDENT")
            self.assertEqual(standalone.read_text(encoding="utf-8"), content)

    def test_stack_preview_rejects_changes_since_consult_including_absence(self) -> None:
        for relative in (PROJECT_STACK_PATH, PROJECT_CONSTITUTION_PATH):
            with self.subTest(relative=relative), TemporaryDirectory() as temporary:
                root = Path(temporary)
                basis = execute(root, "stack", None, "author")["stack_basis"]
                path = root / relative
                path.parent.mkdir()
                _ = path.write_bytes(b"# Charter\n\n## Principles\n\n- Work offline.\n")
                before = _tree_snapshot(root)
                for data in ({}, {"stack_basis": basis}):
                    with self.assertRaises(ContinuityError) as rejected:
                        _ = execute(root, "stack", 0, "author", {
                            "decision_phase": "preview", "stack_markdown": "Local files.\n", **data,
                        })
                    self.assertEqual(rejected.exception.code, "STALE_STACK")
                self.assertEqual(_tree_snapshot(root), before)

    def test_stack_edit_requires_same_target_bytes_after_temporary_flush(self) -> None:
        intended = b"Agreed: SQLite.\n"
        human = b"Concurrent human edit.\n"

        class EditDuringFlush(FileOperations):
            def __init__(self, path: Path) -> None:
                self.path = path
                self.is_stack = False

            def write(self, handle: BinaryFile, data: bytes) -> int:
                self.is_stack = data == intended
                return super().write(handle, data)

            def flush(self, handle: BinaryFile) -> None:
                super().flush(handle)
                if self.is_stack:
                    _ = self.path.write_bytes(human)

        for old in (None, b"Original choice.\n"):
            with self.subTest(old=old), TemporaryDirectory() as temporary:
                root = Path(temporary)
                path = root / PROJECT_STACK_PATH
                if old is not None:
                    path.parent.mkdir()
                    _ = path.write_bytes(old)
                draft: dict[str, object] = {"stack_markdown": intended.decode("utf-8")}
                approved = _approve(_request(root, 0, draft), **draft)
                with self.assertRaises(ContinuityError) as rejected:
                    _ = execute(root, "stack", 0, "author", approved, EditDuringFlush(path), opencode_observed=True)
                self.assertEqual(rejected.exception.code, "DOCUMENT_DIVERGED")
                self.assertEqual(path.read_bytes(), human)
                self.assertEqual(list(path.parent.glob(".stack.md.*.tmp")), [])
                status = execute(root, "status", None, "author")
                self.assertEqual(status["status"], "RECOVERY_REQUIRED")
                self.assertIn(PROJECT_STACK_PATH, cast(dict[str, list[str]], status["publication_recovery"])["conflict_paths"])
                if old is None:
                    path.unlink()
                else:
                    _ = path.write_bytes(old)
                _ = execute(root, "resume", 0, "author")
                self.assertEqual(path.read_bytes(), intended)

    def test_legacy_stack_is_never_replaced_by_a_flexible_constitution_amendment(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            choices = [f"{index}: " + "s" * 210 for index in range(5)]
            _legacy_fixture(root, choices)
            current = cast(dict[str, object], execute(root, "constitution", 1, "author", {
                "decision_phase": "consult",
            })["constitution"])
            path = root / PROJECT_CONSTITUTION_PATH
            original = path.read_bytes()
            edits = {
                "unrelated heading": original + b"\n## Human background\n\nAn unrelated section.\n",
                "indented heading": original.replace(b"## Technology Stack", b"  ## Technology Stack", 1),
                "closing hashes": original.replace(b"## Technology Stack", b"## Technology Stack ##", 1),
            }
            for edit, edited in edits.items():
                with self.subTest(edit=edit):
                    _ = path.write_bytes(edited)
                    stack = execute(root, "stack", 1, "author")
                    self.assertEqual((stack["stack_status"], stack["legacy_stack"]), ("LEGACY", choices))
                    pending = cast(dict[str, object], execute(root, "constitution", 1, "author", {
                        "decision_phase": "consult",
                    })["constitution"])
                    before = _tree_snapshot(root)
                    for operation, data in (
                        ("constitution", {"constitution_markdown": "Replace it.", "supersedes": pending["id"]}),
                        ("stack", {"stack_markdown": "Replace the old choices.", "stack_basis": stack["stack_basis"]}),
                        ("stack", {"separate_stack": True, "stack_basis": stack["stack_basis"]}),
                    ):
                        with self.subTest(operation=operation), self.assertRaises(ContinuityError) as blocked:
                            execute(root, operation, 1, "author", {**data, "decision_phase": "preview"})
                        self.assertEqual(blocked.exception.code, "STACK_CONFLICT")
                    with self.assertRaises(ContinuityError) as blocked:
                        execute(root, "specify", 1, "author", spec_request())
                    self.assertEqual(blocked.exception.code, "STACK_CONFLICT")
                    self.assertEqual(_tree_snapshot(root), before)
            _ = path.write_bytes(original)
            markdown = "# New charter\n\n## Outcomes\n\n" + "A long agreed outcome. " * 140
            draft: dict[str, object] = {"constitution_markdown": markdown, "supersedes": current["id"]}
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as conflict:
                execute(root, "constitution", 1, "author", {**draft, "decision_phase": "preview"})
            self.assertEqual(conflict.exception.code, "STACK_CONFLICT")
            self.assertEqual(_tree_snapshot(root), before)
            change: dict[str, object] = {"separate_stack": True}
            execute(root, "stack", 1, "author", _approve(_request(root, 1, change), **change), opencode_observed=True)
            stack_before = (root / PROJECT_STACK_PATH).read_bytes()
            proposal = cast(dict[str, object], execute(root, "constitution", 2, "author", {
                **draft, "decision_phase": "preview",
            })["decision_proposal"])
            result = execute(root, "constitution", 2, "author", {
                **draft, "decision_phase": "apply",
                "decision_observation": {"binding": proposal["binding"], "message_id": "new-goals"},
            }, opencode_observed=True)
            self.assertEqual(result["constitution_version"], 2)
            self.assertEqual((root / PROJECT_CONSTITUTION_PATH).read_bytes().decode(), markdown)
            self.assertEqual((root / PROJECT_STACK_PATH).read_bytes(), stack_before)
            history = execute(root, "constitution", 3, "author", {"decision_phase": "history"})
            prior = cast(list[dict[str, object]], history["constitution_history"])[0]
            prior_terms = cast(ContinuityConstitution, prior["terms"])
            assert "technology_stack" in prior_terms
            self.assertEqual(prior_terms["technology_stack"], choices)
            record = read_project_decisions((root / PROJECT_DECISIONS_PATH).read_bytes())[0]
            with self.assertRaisesRegex(ContinuityError, "malformed terms"):
                _ = read_constitution_decision({**record, "decision": '{"terms":{"principles":[]}}'})

    def test_separated_stack_allows_pending_constitution_with_fenced_heading(self) -> None:
        for final_eol in (b"\n", b"", b"\r"):
            with self.subTest(final_eol=final_eol), TemporaryDirectory() as temporary:
                root = Path(temporary)
                _legacy_fixture(root, final_eol=final_eol)
                change: dict[str, object] = {"separate_stack": True}
                execute(root, "stack", 1, "author", _approve(_request(root, 1, change), **change), opencode_observed=True)
                path = root / PROJECT_CONSTITUTION_PATH
                separated = path.read_bytes()
                self.assertTrue(separated.endswith(b"<!-- evospec-notes:end -->" + final_eol))
                stack_path = root / PROJECT_STACK_PATH
                stack_before = stack_path.read_bytes()
                example = b"\n```md\n  ## Technology Stack\n\nExample only, not technology choices.\n```\n"
                _ = path.write_bytes(b"# Replacement without the recorded projection\n" + example)
                before = _tree_snapshot(root)
                with self.assertRaises(ContinuityError) as blocked:
                    execute(root, "specify", 2, "author", spec_request())
                self.assertEqual(blocked.exception.code, "STACK_CONFLICT")
                self.assertEqual(_tree_snapshot(root), before)
                _ = path.write_bytes(separated + example)
                stack = execute(root, "stack", 2, "author")
                self.assertEqual((stack["stack_status"], stack["legacy_stack"]), ("INDEPENDENT", None))
                self.assertEqual(execute(root, "specify", 2, "author", spec_request())["revision"], 3)
                self.assertEqual(path.read_bytes(), separated + example)
                self.assertEqual(stack_path.read_bytes(), stack_before)
                old_page = execute(root, "constitution", 3, "author", {"decision_phase": "history"})
                (old,) = cast(list[dict[str, object]], old_page["constitution_history"])
                self.assertEqual(old["terms"], {"principles": ["Work offline."], "technology_stack": ["SQLite", "Local files"]})

    def test_unadmitted_markdown_example_is_not_legacy_stack(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / PROJECT_CONSTITUTION_PATH
            path.parent.mkdir()
            markdown = b"# Charter\n\n## Examples\n\n```md\n## Technology Stack\n\nExample text, not choices.\n```\n"
            _ = path.write_bytes(markdown)
            before = _tree_snapshot(root)
            stack = execute(root, "stack", 0, "author")
            self.assertEqual((stack["stack_status"], stack["legacy_stack"]), ("ABSENT", None))
            self.assertEqual(_tree_snapshot(root), before)
            saved = execute(root, "specify", 0, "author", spec_request())
            self.assertEqual(saved["revision"], 1)
            current = cast(dict[str, object], execute(root, "constitution", 1, "author", {
                "decision_phase": "consult",
            })["constitution"])
            self.assertEqual((current["source"], current["constitution_markdown"]), ("MARKDOWN", markdown.decode()))
            self.assertEqual(path.read_bytes(), markdown)
            self.assertFalse((root / PROJECT_STACK_PATH).exists())

    def test_unadmitted_legacy_shape_still_allows_explicit_separation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / PROJECT_CONSTITUTION_PATH
            path.parent.mkdir()
            _ = path.write_bytes(b"# Charter\n\n## Principles\n\n- Work offline.\n\n## Technology Stack\n\n- SQLite\n")
            stack = execute(root, "stack", 0, "author")
            self.assertEqual((stack["stack_status"], stack["legacy_stack"]), ("LEGACY", ["SQLite"]))
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as blocked:
                execute(root, "specify", 0, "author", spec_request())
            self.assertEqual(blocked.exception.code, "STACK_CONFLICT")
            self.assertEqual(_tree_snapshot(root), before)
            change: dict[str, object] = {"separate_stack": True}
            execute(root, "stack", 0, "author", _approve(_request(root, 0, change), **change), opencode_observed=True)
            self.assertNotIn(b"## Technology Stack", path.read_bytes())
            self.assertIn(b"- SQLite\n", (root / PROJECT_STACK_PATH).read_bytes())
            self.assertEqual(execute(root, "specify", 1, "author", spec_request())["revision"], 2)
