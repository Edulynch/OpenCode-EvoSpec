from __future__ import annotations

import base64
import json
import os
import subprocess
import unicodedata
import unittest
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import patch

import evospec.adoption as adoption
from evospec.adoption import fields as adoption_fields
from evospec.agent_protocol import execute as protocol
from evospec.continuity import execute
from evospec.domain import PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_STACK_PATH, ContinuityError
from tests._tempdir import TemporaryDirectory
from tests.test_continuity import FailReplace, _tree_snapshot, constitution_request, spec_request

_PIN = "be4b9e9a2ec1075109278539476c4d9a0a26be94"
_HISTORICAL = {
    "ROADMAP.md": ("cb783a546bc77d73c40d2c1eee1be1004ac56b13", "f53ce24c3625c927dbb8678ce4d47ac17ec91f4216402e151071c1218b5d4d88", "HISTORY", "Roadmap statements are historical notes, not later host qualification."),
    "docs/ac4-r1-legacy-retirement.md": ("039f2636b2e15e35a91953da369b39d585396bc9", "d2d54736d6343ea3a3df563b35cdbed8c706828205972c4a19b4322b280562c6", "DECISION", "AC4.R1 records retirement of the legacy State runtime, not permission to convert it."),
    "docs/ac0-consolidated-mvp.md": ("71a3d38aabfc8e4bd2c32902a46a086dbc3ce7fe", "1209821948339aada409c7b07f766966e25df1dbba3926ef66e210e468ee35a3", "FEATURE", "The AC0 document describes the earlier Composed MVP contract."),
    "docs/e0-v2-validation.md": ("0dc9bc2f7219adac0c66aa21bdcc25a7be5c991e", "7f7527538f07e12135d799b57667895a06c25f658f91041e15fd90c2b9e96821", "EVIDENCE", "The validation document records a historical methodology review, not current runtime acceptance."),
}


def _write(root: Path, path: str, data: bytes) -> Path:
    destination = root / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return destination


def _discover(root: Path, sources: list[str]) -> Any:
    return execute(root, "adopt", None, "session", {"decision_phase": "discover", "adoption": {"sources": sources}})["adoption_inventory"]


def _draft(root: Path, sources: list[str]) -> dict[str, Any]:
    snapshot = _discover(root, sources)
    return {
        **constitution_request(),
        "adoption": {
            "sources": sources, "snapshot_id": snapshot["id"],
            "limitations": ["Only selected project records were observed; no network or unbounded research was used."],
        },
    }


def _approval(root: Path, draft: dict[str, Any]) -> dict[str, Any]:
    proposal: Any = execute(root, "adopt", 0, "session", {"decision_phase": "preview", **draft})["decision_proposal"]
    return {
        "decision_phase": "apply", **draft,
        "decision_observation": {"binding": proposal["binding"], "message_id": "tool-adoption"},
    }


class AdoptionTests(unittest.TestCase):
    def assert_error(self, code: str, root: Path, operation: str, revision: int | None, data: dict[str, Any], **extra: Any) -> None:
        with self.assertRaises(ContinuityError) as caught:
            execute(root, operation, revision, "session", data, **extra)
        self.assertEqual(caught.exception.code, code)

    def test_adoption_only_publishes_explicit_independent_choices(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = _write(root, "history.md", b"Operator used an old remote service.\n")
            index = _write(root, "specs/README.md", b"# Local notes\n\nKeep this text.\n")
            draft = _draft(root, [original.name])
            self.assertNotIn("stack.md", json.dumps(execute(root, "adopt", 0, "session", {
                **draft, "decision_phase": "preview",
            })))
            basis = execute(root, "stack", 0, "session")["stack_basis"]
            requested = {**draft, "stack_basis": basis, "stack_markdown": "Agreed: local SQLite.\n\nUse files for exports.\n"}
            approved = _approval(root, requested)
            blocker = _write(root, PROJECT_STACK_PATH, b"Keep existing choice.\n")
            self.assert_error("STALE_STACK", root, "adopt", 0, approved, opencode_observed=True)
            self.assert_error("STALE_STACK", root, "adopt", 0, {"decision_phase": "preview", **requested})
            current_basis = execute(root, "stack", 0, "session")["stack_basis"]
            self.assert_error("DOCUMENT_DIVERGED", root, "adopt", 0, {
                "decision_phase": "preview", **requested, "stack_basis": current_basis,
            })
            self.assertEqual(blocker.read_bytes(), b"Keep existing choice.\n")
            blocker.unlink()
            execute(root, "adopt", 0, "session", approved, opencode_observed=True)
            self.assertEqual(blocker.read_text(encoding="utf-8"), requested["stack_markdown"])
            self.assertTrue(index.read_bytes().startswith(b"# Local notes\n\nKeep this text.\n"))
            self.assertIn(b"](stack.md)", index.read_bytes())
            self.assertEqual(original.read_bytes(), b"Operator used an old remote service.\n")
            self.assertEqual((root / PROJECT_CONSTITUTION_PATH).read_bytes().decode(), draft["constitution_markdown"])
            archive = (root / PROJECT_ADOPTION_PATH).read_bytes()
            self.assertNotIn(b"local SQLite", archive)
            self.assertIn(PROJECT_STACK_PATH, json.loads(archive)["targets"])
            self.assertEqual(json.loads(archive)["constitution_markdown"], draft["constitution_markdown"])

    def test_spec_kit_discovery_proposal_and_exact_approval_preserve_sources(self) -> None:
        with TemporaryDirectory() as temporary, TemporaryDirectory() as lock:
            root = Path(temporary)
            original = "# Constitución 2025-08-02\r\n\r\nReglas históricas.\r\n".encode()
            path = ".specify/memory/constitution.md"
            _write(root, path, original)
            _write(root, "specs/001-original/tasks.md", b"- [x] T001 Reported complete in Spec Kit\n")
            sources = [
                path, "specs/001-original/tasks.md",
            ]
            before = _tree_snapshot(root)
            with patch("evospec.persistence.tempfile.gettempdir", return_value=lock):
                inventory = _discover(root, sources)
                self.assertEqual(inventory["framework"], "SPEC_KIT")
                chosen = next(row for row in inventory["sources"] if row["selector"].get("path") == path)
                self.assertEqual(chosen["sha256"], sha256(original).hexdigest())
                self.assertEqual(chosen["spec_kit_candidates"], ["CONSTITUTION"])
                self.assertEqual(chosen["id"], next(row["id"] for row in _discover(root, list(reversed(sources)))["sources"] if row["selector"].get("path") == path))
                page: Any = execute(root, "adopt", 0, "session", {
                    "decision_phase": "source", "adoption": {
                        "sources": sources, "snapshot_id": inventory["id"], "source_id": chosen["id"], "offset": 0,
                    },
                })["adoption_source"]
                self.assertEqual(page["content"].encode(), original)
                draft = _draft(root, sources)
                approved = _approval(root, draft)
                self.assertEqual((_tree_snapshot(root), _tree_snapshot(Path(lock))), (before, {}))
                self.assert_error("DECISION_AGREEMENT_REQUIRED", root, "adopt", 0, approved)
                self.assert_error("DECISION_AGREEMENT_REQUIRED", root, "adopt", 0, {
                    **approved, "decision_observation": {"binding": "0" * 64, "message_id": "reject"},
                }, opencode_observed=True)
                self.assertEqual(_tree_snapshot(root), before)
                saved = execute(root, "adopt", 0, "session", approved, opencode_observed=True)
                self.assertEqual(saved["revision"], 1)
                self.assert_error("STALE_REVISION", root, "adopt", 0, approved, opencode_observed=True)
                changed = {**draft, "rationale": "Change approved governance silently."}
                self.assert_error("ADOPTION_EXISTING_AUTHORITY", root, "adopt", 1, {"decision_phase": "preview", **changed})
                status = execute(root, "status", None, "session")
                self.assertEqual(status["constitution_id"], saved["recorded_decision_id"])
                self.assertEqual(status["features"], [])
                self.assertNotIn("SOURCE_CLAIM", json.dumps(status))
                ledger = json.loads((root / ".evospec/continuity.json").read_bytes())
                self.assertEqual(ledger["decision_admissions"][0]["source"], "OPENCODE_TOOL_PERMISSION")
                self.assertEqual(ledger["decision_admissions"][0]["message_id"], "tool-adoption")
                self.assertNotIn("adoption_issuance", ledger["decision_admissions"][0])
                self.assertEqual((ledger["attempts"], ledger["checks"], ledger.get("acceptances", []), ledger.get("mandates", {})), ([], [], [], {}))
                archive = json.loads((root / PROJECT_ADOPTION_PATH).read_bytes())
                self.assertEqual(base64.b64decode(archive["originals"][chosen["id"]]), original)
                self.assertEqual(len(archive["snapshot"]["sources"]), 2)
                for relative, (kind, content) in before.items():
                    if kind == "file":
                        self.assertEqual((root / relative).read_bytes(), content)

    def test_custom_gaps_are_attributable_and_only_relevant_work_is_held(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write(root, "docs/adr.md", b"# 2020-04-09\nKeep decimal sorting.\n")
            _write(root, "docs/operator.md", b"Operators report lexical sorting without an explanation.\n")
            _write(root, "src/sort.py", b"def sort(items):\n    return sorted(items)\n")
            sources = ["docs/adr.md", "docs/operator.md", "src/sort.py"]
            draft = _draft(root, sources)
            ids = [item["id"] for item in _discover(root, sources)["sources"]]
            gaps: list[dict[str, Any]] = [
                {"question": "Why did the project choose the historical sort order?", "paths": ["src/sort.py", "docs/adr.md"], "assessments": [
                    {"status": "CONFLICTING", "sources": ids[:2], "findings": "Available descriptions disagree.", "missing": "Original decision rationale."},
                    {"status": "INDETERMINABLE", "sources": ids, "findings": "Neither document nor the behavior explains the historical choice.", "missing": "Attributable rationale."},
                ]},
                {"question": "Why are ties stable?", "paths": ["src/sort.py"], "assessments": [
                    {"status": "UNDOCUMENTED", "sources": ids, "findings": "Code shows the behavior, but no selected document explains it.", "missing": "Whether stable ties were intended."},
                ]},
            ]
            for gap in gaps:
                gap["paths"] = sorted(gap["paths"])
                gap["id"] = "GAP-" + adoption._digest([gap["question"], gap["paths"]])
            material = adoption.material

            def legacy_material(*args: Any, **kwargs: Any) -> dict[str, object]:
                return {**material(*args, **kwargs), "version": 1, "gaps": gaps, "mappings": []}
            with patch("evospec.adoption.material", side_effect=legacy_material):
                saved = execute(root, "adopt", 0, "session", _approval(root, draft), opencode_observed=True)
            review = {"id": saved["recorded_decision_id"], "status": "COMPATIBLE"}
            original_archive = (root / PROJECT_ADOPTION_PATH).read_bytes()
            scope: dict[str, object] = {"decision_phase": "impact", "adoption": {"paths": ["src/sort.py"]}}
            impact: Any = execute(root, "adopt", 1, "session", scope)["adoption_impact"]
            self.assertEqual([entry["status"] for entry in impact], ["INDETERMINABLE", "UNDOCUMENTED"])
            self.assertEqual([entry["paths"] for entry in impact], [["docs/adr.md", "src/sort.py"], ["src/sort.py"]])
            self.assertTrue(all(entry["hold_if_material"] for entry in impact))
            self.assert_error("ADOPTION_GAP_REVIEW_REQUIRED", root, "specify", 1, {
                **spec_request(), "constitution_review": review, "adoption_paths": ["src/sort.py"],
            })
            unrelated = execute(root, "specify", 1, "session", {
                **spec_request("Unrelated work"), "constitution_review": review, "adoption_paths": ["src/other.py"],
            })
            self.assertEqual(unrelated["revision"], 2)
            before_initial_rule = _tree_snapshot(root)
            active = []
            for revision, entry in enumerate(impact, start=2):
                future = {
                    "decision_scope": "PROJECT", "constitution_review": review,
                    "question": entry["decision_question"], "decision": "Use stable lexical ordering for future work.",
                    "adoption_paths": list(reversed(entry["paths"])),
                }
                if revision == 2:
                    self.assert_error("INVALID_DECISION_REFERENCE", root, "clarify", revision, {
                        "decision_phase": "preview", **future, "adoption_paths": ["src/other.py"],
                    })
                    self.assert_error("INVALID_DECISION_REFERENCE", root, "clarify", revision, {
                        "decision_phase": "preview", **future, "adoption_paths": ["src/sort.py"],
                    })
                    self.assert_error("INVALID_REQUEST", root, "clarify", revision, {
                        "decision_phase": "preview", **{key: value for key, value in future.items() if key != "adoption_paths"},
                    })
                else:
                    self.assert_error("ADOPTION_GAP_REVIEW_REQUIRED", root, "specify", revision, {
                        **spec_request(), "constitution_review": review, "adoption_paths": ["src/sort.py"],
                    })
                current: Any = execute(root, "clarify", revision, "session", {"decision_phase": "preview", **future})["decision_proposal"]
                self.assertEqual(current["adoption_paths"], entry["paths"])
                payload: dict[str, object] = {"decision_phase": "apply", **future, "decision_observation": {
                    "binding": current["binding"], "message_id": f"future-rule-{revision}",
                }}
                self.assert_error("DECISION_AGREEMENT_REQUIRED", root, "clarify", revision, payload)
                if revision == 2:
                    self.assert_error("INVALID_DECISION_REFERENCE", root, "clarify", revision, {
                        **payload, "adoption_paths": ["src/sort.py"],
                    }, opencode_observed=True)
                    self.assertEqual(_tree_snapshot(root), before_initial_rule)
                    for path in entry["paths"]:
                        still_held: Any = execute(root, "adopt", revision, "session", {
                            "decision_phase": "impact", "adoption": {"paths": [path]},
                        })["adoption_impact"]
                        self.assertTrue(any(item["gap_id"] == entry["gap_id"] and item["hold_if_material"] for item in still_held))
                active.append(execute(root, "clarify", revision, "session", payload, opencode_observed=True)["recorded_decision_id"])
                if revision == 2:
                    for path in entry["paths"]:
                        projected: Any = execute(root, "adopt", revision + 1, "session", {
                            "decision_phase": "impact", "adoption": {"paths": [path]},
                        })["adoption_impact"]
                        self.assertEqual(
                            [(item["gap_id"], item["hold_if_material"]) for item in projected],
                            [(entry["gap_id"], False)] + ([(impact[1]["gap_id"], True)] if path == "src/sort.py" else []),
                        )
            updated: Any = execute(root, "adopt", 4, "session", scope)["adoption_impact"]
            self.assertEqual([entry["status"] for entry in updated], ["INDETERMINABLE", "UNDOCUMENTED"])
            self.assertEqual([entry["current_decision_id"] for entry in updated], active)
            self.assertTrue(all(not entry["hold_if_material"] for entry in updated))
            replacement = {
                "decision_scope": "PROJECT", "constitution_review": review,
                "question": impact[0]["decision_question"], "adoption_paths": ["src/sort.py", "docs/adr.md"],
                "decision": "Use stable numeric ordering for future work.", "supersedes": active[0],
            }
            before = _tree_snapshot(root)
            self.assert_error("INVALID_DECISION_REFERENCE", root, "clarify", 4, {
                "decision_phase": "preview", **replacement, "question": "What is the style for release notes?",
            })
            self.assert_error("INVALID_DECISION_REFERENCE", root, "clarify", 4, {
                "decision_phase": "preview", **replacement, "supersedes": active[1],
            })
            self.assertEqual(_tree_snapshot(root), before)
            proposal: Any = execute(root, "clarify", 4, "session", {"decision_phase": "preview", **replacement})["decision_proposal"]
            self.assertEqual(proposal["supersedes"], active[0])
            replacement_payload: dict[str, object] = {"decision_phase": "apply", **replacement, "decision_observation": {
                "binding": proposal["binding"], "message_id": "replace-gap-rule",
            }}
            self.assert_error("STALE_REVISION", root, "clarify", 3, replacement_payload, opencode_observed=True)
            self.assert_error("DECISION_AGREEMENT_REQUIRED", root, "clarify", 4, replacement_payload)
            self.assertEqual(_tree_snapshot(root), before)
            replaced = execute(root, "clarify", 4, "session", replacement_payload, opencode_observed=True)
            projected = execute(root, "adopt", 5, "session", scope)["adoption_impact"]
            self.assertEqual([entry["current_decision_id"] for entry in projected], [replaced["recorded_decision_id"], active[1]])
            self.assertEqual((root / PROJECT_ADOPTION_PATH).read_bytes(), original_archive)
            new = execute(root, "specify", 5, "session", {
                **spec_request("Apply the future rule"), "constitution_review": review, "adoption_paths": ["src/sort.py"],
            })
            self.assertEqual(new["revision"], 6)
            unrelated: Any = execute(root, "adopt", 6, "session", {
                "decision_phase": "impact", "adoption": {"paths": ["src/other.py"]},
            })
            self.assertEqual(unrelated["adoption_impact"], [])

    def test_unicode_source_retains_exact_spelling_and_bytes_without_aliasing(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = "história/Constitución del proyecto.md"
            content = "Decisión histórica: conservar la información.\r\n".encode()
            _write(root, path, content)
            source = path
            inventory = _discover(root, [source])
            self.assertEqual(inventory["sources"][0]["selector"]["path"], path)
            for other in (path.upper().replace(".MD", ".md"), unicodedata.normalize("NFD", path)):
                self.assert_error("ADOPTION_IDENTITY_CONFLICT", root, "adopt", None, {
                    "decision_phase": "discover", "adoption": {"sources": [source, other]},
                })
            for excluded in ("história/../Constitución.md", "história/COM¹.md", "história/nota:adjunta.md"):
                self.assert_error("UNSAFE_PATH", root, "adopt", None, {
                    "decision_phase": "discover", "adoption": {"sources": [excluded]},
                })
            execute(root, "adopt", 0, "session", _approval(root, _draft(root, [source])), opencode_observed=True)
            archive = json.loads((root / PROJECT_ADOPTION_PATH).read_bytes())
            row = archive["snapshot"]["sources"][0]
            self.assertEqual(row["selector"]["path"], path)
            self.assertEqual(row["sha256"], sha256(content).hexdigest())
            self.assertEqual(base64.b64decode(archive["originals"][row["id"]]), content)

    def test_pinned_evospec_history_is_retrievable_then_new_work_uses_real_evidence(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository = Path(__file__).resolve().parents[1]
            sources, expected = [], {}
            for path, (blob, digest, _, _) in _HISTORICAL.items():
                result = subprocess.run(("git", "show", f"{_PIN}:{path}"), cwd=repository, capture_output=True, check=False)
                if result.returncode != 0:  # Shallow checkouts can still contain the exact pinned blobs.
                    result = subprocess.run(("git", "cat-file", "blob", blob), cwd=repository, capture_output=True, check=False)
                if result.returncode != 0:
                    self.skipTest(f"pinned history blob not available locally: {path}")
                self.assertEqual(sha256(result.stdout).hexdigest(), digest)
                _write(root, path, result.stdout)
                expected[path] = result.stdout
                sources.append(path)
            draft = _draft(root, sources)
            saved = execute(root, "adopt", 0, "session", _approval(root, draft), opencode_observed=True)
            status = execute(root, "status", None, "session")
            summary = execute(root, "adopt", 1, "session", {"decision_phase": "history"})
            status_bytes, summary_bytes = (len(json.dumps(item).encode("utf-8")) for item in (status, summary))
            self.assertLess(status_bytes, 2048)
            self.assertLess(summary_bytes, 4096)
            head = saved["recorded_decision_id"]
            sample_page = page_count = 0
            for offset in range(len(sources)):
                entry: Any = execute(root, "adopt", 1, "session", {
                    "decision_phase": "history", "adoption": {"view": "sources", "offset": offset},
                })["adoption_history"]
                row = entry["items"][0]
                page_offset: int | None = 0
                original = bytearray()
                while page_offset is not None:
                    page = execute(root, "adopt", 1, "session", {
                        "decision_phase": "history", "adoption": {"view": "source", "source_id": row["id"], "offset": page_offset},
                    })
                    sample_page = max(sample_page, len(json.dumps(page).encode()))
                    page_count += 1
                    source_page = adoption_fields(
                        page["adoption_source"], {"source_id", "encoding", "offset", "bytes", "content", "next_offset"},
                    )
                    content = source_page["content"]
                    next_offset = source_page["next_offset"]
                    assert isinstance(content, str)
                    assert next_offset is None or type(next_offset) is int
                    original.extend(content.encode("utf-8"))
                    page_offset = next_offset
                self.assertEqual(original, expected[row["selector"]["path"]])
            self.assertLess(sample_page, 4608)
            if os.environ.get("EVOSPEC_ADOPTION_MEASURE") == "1":
                print(json.dumps({
                    "raw_original_bytes": sum(map(len, expected.values())),
                    "archive_bytes": (root / PROJECT_ADOPTION_PATH).stat().st_size,
                    "status_bytes": status_bytes, "summary_bytes": summary_bytes,
                    "max_source_page_bytes": sample_page, "source_pages": page_count,
                }, sort_keys=True))
            review = {"id": head, "status": "COMPATIBLE"}
            work: Any = execute(root, "specify", 1, "session", {
                **spec_request("Produce a new result"), "increments": [],
                "criteria": [{"description": "A new result exists.", "check_kind": "artifact-present", "check_target": "result.txt"}],
                "tasks": [{"title": "Produce the result", "criteria": [0]}],
                "constitution_review": review, "adoption_paths": ["result.txt"],
            })
            task, criterion = work["selected_feature"]["tasks"][0], work["selected_feature"]["criteria"][0]
            begun = execute(root, "implement", 2, "session", {"task_id": task["id"], "phase": "begin", "constitution_review": review})
            _write(root, "result.txt", b"New artifact; not historical evidence.\n")
            begun_revision = begun["revision"]
            assert type(begun_revision) is int
            reported = execute(root, "implement", begun_revision, "session", {
                "task_id": task["id"], "phase": "report", "result": "SUCCEEDED", "report": "Created the result.",
            })
            reported_revision = reported["revision"]
            assert type(reported_revision) is int
            verified: Any = execute(root, "verify", reported_revision, "session", {
                "task_id": task["id"], "criterion_id": criterion["id"],
                "check_kind": "artifact-present", "check_target": "result.txt",
            })
            self.assertEqual(verified["selected_feature"]["criteria"][0]["check"]["source"], "CORE_OBSERVED")
            accepted: Any = execute(root, "accept", verified["revision"], "session", {
                "feature_id": work["selected_feature"]["id"], "reason": "The new result has fresh artifact evidence.",
            })
            self.assertEqual(accepted["selected_feature"]["acceptance"]["status"], "CURRENT")

    def test_foreign_state_stale_snapshot_and_conflicting_source_ids_fail_closed(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = _write(root, "README.md", b"# Original\n")
            draft = _draft(root, ["README.md"])
            approved = _approval(root, draft)
            for payload in (
                {**approved, "decision_observation": {"binding": "c" * 64, "message_id": "incorrect"}},
                {**approved, "rationale": "Unapproved normalization."},
            ):
                self.assert_error("DECISION_AGREEMENT_REQUIRED", root, "adopt", 0, payload, opencode_observed=True)
            self.assert_error("STALE_REVISION", root, "adopt", 2, approved, opencode_observed=True)
            source.write_bytes(b"# Third version\n")
            self.assert_error("ADOPTION_SOURCE_DRIFT", root, "adopt", 0, approved, opencode_observed=True)
            source.write_bytes(b"# Original\n")
            self.assert_error("ADOPTION_IDENTITY_CONFLICT", root, "adopt", None, {
                "decision_phase": "discover", "adoption": {"sources": ["README.md", "readme.md"]},
            })
            for path in ("../README.md", ".env.md", ".evospec/state.json"):
                self.assert_error("UNSAFE_PATH", root, "adopt", None, {
                    "decision_phase": "discover", "adoption": {"sources": [path]},
                })
            outsider = _write(root, PROJECT_ADOPTION_PATH, b"Foreign archive; must not be claimed.\n")
            protected = _tree_snapshot(root)
            self.assert_error("DOCUMENT_DIVERGED", root, "adopt", 0, approved, opencode_observed=True)
            self.assertEqual(_tree_snapshot(root), protected)
            outsider.unlink()
            _write(root, ".evospec/state.json", b"unread legacy authority")
            protected = _tree_snapshot(root)
            self.assert_error("MIXED_AUTHORITY", root, "adopt", None, {"decision_phase": "discover"})
            self.assertEqual(_tree_snapshot(root), protected)

    def test_interrupted_publication_restores_exact_inputs_and_resumes_once(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = _write(root, "README.md", b"Project history.\n")
            approved = _approval(root, _draft(root, ["README.md"]))
            self.assert_error("RECOVERY_INCOMPLETE", root, "adopt", 0, approved, operations=FailReplace(3), opencode_observed=True)
            self.assert_error("RECOVERY_REQUIRED", root, "adopt", 0, approved, opencode_observed=True)
            self.assertEqual(execute(root, "status", None, "session")["status"], "RECOVERY_REQUIRED")
            archive = root / PROJECT_ADOPTION_PATH
            intended = archive.read_bytes()
            archive.write_bytes(b"third version")
            diagnostics: Any = execute(root, "status", None, "session")["publication_recovery"]
            self.assertNotIn("third version", json.dumps(diagnostics))
            before = _tree_snapshot(root)
            self.assert_error("PENDING_RESOLUTION_UNSAFE", root, "resume", 0, {
                "publication_resolution": diagnostics["token"], "preserve_current_paths": [PROJECT_ADOPTION_PATH],
            })
            self.assert_error("DOCUMENT_DIVERGED", root, "resume", 0, {})
            self.assertEqual(_tree_snapshot(root), before)
            archive.write_bytes(intended)
            source.write_bytes(b"source changed after journal admission")
            before = _tree_snapshot(root)
            self.assert_error("ADOPTION_SOURCE_DRIFT", root, "resume", 0, {})
            self.assertEqual(_tree_snapshot(root), before)
            source.write_bytes(b"Project history.\n")
            recovered = execute(root, "resume", 0, "session")
            self.assertEqual(recovered["revision"], 1)
            self.assertEqual(recovered["features"], [])
            self.assert_error("STALE_REVISION", root, "adopt", 0, approved, opencode_observed=True)

    def test_legacy_archive_and_pending_recovery_keep_original_selector_and_pages(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = _write(root, "README.md", "Historical café.\r\n".encode())
            draft = _draft(root, ["README.md"])
            material = adoption.material

            def legacy_material(snapshot: dict[str, object], originals: dict[str, str],
                                proposal: dict[str, object], markdown: str, rationale: str,
                                stack: bytes | None = None) -> dict[str, object]:
                history = material(snapshot, originals, proposal, markdown, rationale, stack)
                old_snapshot, old_originals = adoption.observe(root, str(snapshot["repository_id"]), [{
                    "kind": "LOCAL", "path": "README.md", "role": "DOCUMENT", "disposition": "SELECTED",
                }])
                self.assertEqual(originals, old_originals)
                return {**history, "version": 1, "snapshot": old_snapshot, "mappings": [], "gaps": []}

            with patch("evospec.adoption.material", side_effect=legacy_material):
                approved = _approval(root, draft)
                self.assert_error("RECOVERY_INCOMPLETE", root, "adopt", 0, approved, operations=FailReplace(3), opencode_observed=True)
            source.write_bytes(b"drift")
            self.assert_error("ADOPTION_SOURCE_DRIFT", root, "resume", 0, {})
            source.write_bytes("Historical café.\r\n".encode())
            self.assertEqual(execute(root, "resume", 0, "session")["revision"], 1)
            archived = json.loads((root / PROJECT_ADOPTION_PATH).read_bytes())
            source_id = archived["snapshot"]["sources"][0]["id"]
            page: Any = execute(root, "adopt", 1, "session", {
                "decision_phase": "history", "adoption": {"view": "source", "source_id": source_id, "offset": 0},
            })["adoption_source"]
            self.assertEqual(page["encoding"], "base64")
            self.assertEqual(base64.b64decode(page["content"]), source.read_bytes())

    def test_new_source_pages_are_text_on_utf8_boundaries_and_old_input_is_rejected(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            content = ("x" * 3071 + "é" + "tail").encode()
            _write(root, "README.md", content)
            sources = ["README.md"]
            snapshot = _discover(root, sources)
            source_id = snapshot["sources"][0]["id"]
            request = {"sources": sources, "snapshot_id": snapshot["id"], "source_id": source_id, "offset": 0}
            first: Any = execute(root, "adopt", 0, "session", {
                "decision_phase": "source", "adoption": request,
            })["adoption_source"]
            self.assertEqual((first["encoding"], first["next_offset"]), ("utf-8", 3071))
            second: Any = execute(root, "adopt", 0, "session", {
                "decision_phase": "source", "adoption": {**request, "offset": first["next_offset"]},
            })["adoption_source"]
            self.assertEqual((first["content"] + second["content"]).encode(), content)
            self.assert_error("INVALID_REQUEST", root, "adopt", 0, {
                "decision_phase": "source", "adoption": {**request, "offset": 3072},
            })
            self.assert_error("INVALID_REQUEST", root, "adopt", None, {
                "decision_phase": "discover", "adoption": {"sources": [
                    {"kind": "LOCAL", "path": "README.md", "role": "DOCUMENT", "disposition": "SELECTED"},
                ]},
            })

    def test_governed_mandate_and_markdown_recovery_require_admitted_archive(self) -> None:
        governance_paths = (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH)
        for operation in ("implement", "plan"):
            with self.subTest(operation=operation), TemporaryDirectory() as temporary:
                root = Path(temporary)
                _write(root, "README.md", b"Historical source.\n")
                approved = _approval(root, _draft(root, ["README.md"]))
                saved = execute(root, "adopt", 0, "session", approved, opencode_observed=True)
                review = {"id": saved["recorded_decision_id"], "status": "COMPATIBLE"}
                created: Any = execute(root, "specify", 1, "session", {
                    **spec_request(), "constitution_review": review,
                })
                feature = created["selected_feature"]
                payload = {"feature_id": feature["id"], "constitution_review": review}
                failure = "PUBLICATION_UNCERTAIN"
                if operation == "implement":
                    payload.update(phase="start", mode="ALL")
                else:
                    spec = root / "specs" / feature["directory"] / "spec.md"
                    content = spec.read_bytes()
                    revised = content.replace(
                        b"Three increment Feature", b"Three reviewed increments",
                    )
                    self.assertNotEqual(content, revised)
                    spec.write_bytes(revised)
                    payload["plan"] = "Confirm only the affected behavior."
                    failure = "RECOVERY_INCOMPLETE"
                archive = root / PROJECT_ADOPTION_PATH
                original = archive.read_bytes()
                archive.write_bytes(b"Foreign bytes before publication.")
                dirty = _tree_snapshot(root)
                self.assert_error("DOCUMENT_DIVERGED", root, operation, 2, payload)
                self.assertEqual(_tree_snapshot(root), dirty)
                archive.write_bytes(original)
                self.assert_error(failure, root, operation, 2, payload, operations=FailReplace(2))
                marker = root / ".evospec/continuity.json"
                journal = json.loads(marker.read_bytes())
                for relative in governance_paths:
                    self.assertEqual(journal["pending"]["read_set"][relative], sha256((root / relative).read_bytes()).hexdigest())
                encoded = marker.read_bytes()
                stripped = json.loads(encoded)
                del stripped["pending"]["read_set"][PROJECT_ADOPTION_PATH]
                marker.write_text(json.dumps(stripped), encoding="utf-8")
                before = _tree_snapshot(root)
                self.assert_error("CORRUPT_CONTINUITY", root, "resume", 2, {})
                self.assertEqual(_tree_snapshot(root), before)
                marker.write_bytes(encoded)
                if operation == "plan":
                    # An old-format journal must prove all three dependencies from admitted state.
                    del journal["pending"]["read_set"]
                    marker.write_text(json.dumps(journal), encoding="utf-8")
                    old_format = marker.read_bytes()
                    mismatched = json.loads(old_format)
                    mismatched["pending"]["next_state"]["documents"][PROJECT_DECISIONS_PATH] = sha256(
                        b"Unproven future digest.",
                    ).hexdigest()
                    marker.write_text(json.dumps(mismatched), encoding="utf-8")
                    before = _tree_snapshot(root)
                    self.assert_error("CORRUPT_CONTINUITY", root, "resume", 2, {})
                    self.assertEqual(_tree_snapshot(root), before)
                    marker.write_bytes(old_format)
                for relative in governance_paths if operation == "plan" else (PROJECT_ADOPTION_PATH,):
                    protected = root / relative
                    admitted = protected.read_bytes()
                    for present in (False, True):
                        with self.subTest(path=relative, present=present):
                            if present:
                                protected.write_bytes(b"Third version; do not adopt.")
                            else:
                                protected.unlink()
                            before = _tree_snapshot(root)
                            self.assert_error("DOCUMENT_DIVERGED", root, "resume", 2, {})
                            status: Any = execute(root, "status", None, "session")
                            diagnostics = status["publication_recovery"]
                            self.assertEqual(status["revision"], 2)
                            self.assertEqual(diagnostics["conflict_paths"], [relative])
                            self.assert_error("PENDING_RESOLUTION_UNSAFE", root, "resume", 2, {
                                "publication_resolution": diagnostics["token"], "preserve_current_paths": [relative],
                            })
                            self.assertEqual(_tree_snapshot(root), before)
                    protected.write_bytes(admitted)
                self.assertEqual(execute(root, "resume", 2, "session")["revision"], 3)
                self.assertEqual(archive.read_bytes(), original)

    def test_ledger_checks_regular_file_and_opened_identity_before_reading(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / ".evospec/continuity.json"
            marker.mkdir(parents=True)
            with patch("evospec.persistence.os.open", side_effect=AssertionError("unsafe ledger was opened")):
                self.assert_error("UNSAFE_PATH", root, "status", None, {})
            marker.rmdir()
            _write(root, "README.md", b"Historical source.\n")
            execute(root, "adopt", 0, "session", _approval(root, _draft(root, ["README.md"])), opencode_observed=True)
            original = marker.read_bytes()
            with patch("evospec.persistence.os.fstat", return_value=(root / "README.md").stat()):
                self.assert_error("UNSAFE_PATH", root, "status", None, {})
            self.assertEqual(marker.read_bytes(), original)
            self.assertEqual(execute(root, "status", None, "session")["revision"], 1)

    def test_provider_neutral_reads_but_cannot_record_observed_approval(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write(root, "issue-copy.md", b"# Original issue capture\n2026-06-01: A maintainer reports completed work.\n")
            source = "issue-copy.md"
            draft = _draft(root, [source])
            item = _discover(root, [source])["sources"][0]
            self.assertEqual(item["observation"], "LOCAL_BYTES")
            approval_data: dict[str, object] = _approval(root, draft)
            request: dict[str, object] = {
                "action": "continuity", "operation": "adopt", "expected_revision": 0, "session_id": "session",
                "data": approval_data,
            }
            rejected = json.loads(protocol(root, json.dumps(request)))
            self.assertEqual(rejected["error"]["code"], "DECISION_AGREEMENT_REQUIRED")
            self.assertFalse((root / ".evospec").exists())
            approved = json.loads(protocol(root, json.dumps(request), opencode_observed=True))["continuity"]
            original = _tree_snapshot(root)
            request.update(expected_revision=1, data={"decision_phase": "history"})
            with patch("evospec.persistence.ContinuityPersistence.transaction", side_effect=AssertionError("wrote during recovery")):
                recovered = json.loads(protocol(root, json.dumps(request)))["continuity"]["adoption_history"]
                self.assertEqual(recovered["adoption_decision_id"], approved["recorded_decision_id"])
                unrelated = json.loads(protocol(root, json.dumps({**request, "session_id": "another-session"}), opencode_observed=True))
                self.assertEqual(unrelated["error"]["code"], "INVALID_REQUEST")
            self.assertEqual(_tree_snapshot(root), original)
            execute(root, "specify", 1, "session", {
                **spec_request(), "constitution_review": {"id": approved["recorded_decision_id"], "status": "COMPATIBLE"},
            })
            advanced = _tree_snapshot(root)
            stale = json.loads(protocol(root, json.dumps(request)))
            self.assertEqual(stale["error"]["code"], "STALE_REVISION")
            self.assertEqual(_tree_snapshot(root), advanced)
