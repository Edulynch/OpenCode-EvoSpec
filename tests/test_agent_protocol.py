from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from evospec.agent_protocol import execute
from evospec.persistence import JsonValue
from tests._tempdir import TemporaryDirectory


def request(action: str, **values: JsonValue) -> str:
    payload: dict[str, JsonValue] = {"action": action}
    payload.update(values)
    return json.dumps(payload, ensure_ascii=False)


class AgentProtocolTests(unittest.TestCase):
    def test_envelope_error_precedence_and_standalone_codex_parser(self) -> None:
        from evospec.agent_protocol_schema import ProtocolError, decode_request, parse_continuity_request

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = request("continuity", operation="status", session_id="s", unexpected=True)
            self.assertEqual(json.loads(execute(root, raw))["error"]["detail"], "unknown request key unexpected")
            with self.assertRaisesRegex(ProtocolError, "unknown continuity request key unexpected"):
                parse_continuity_request(decode_request(raw))
            retired = request("retired", unexpected=True)
            self.assertEqual(json.loads(execute(root, retired))["error"]["detail"], "unsupported action")
            valid = request("continuity", operation="status", session_id="s")
            self.assertEqual(parse_continuity_request(decode_request(valid)), ("status", None, "s", {}))
            self.assertEqual(list(root.iterdir()), [])

    def test_host_compact_mode_does_not_change_request_envelope_or_full_reads(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            create = request(
                "continuity", operation="specify", expected_revision=0, session_id="s1",
                data={"title": "Report", "outcome": "Show the report.",
                      "criteria": [{"description": "The report is visible."}]},
            )
            mutation = json.loads(execute(root, create, compact=True))["continuity"]
            status = request("continuity", operation="status", session_id="s1")
            self.assertEqual(json.loads(execute(root, status, compact=True))["continuity"], mutation)
            self.assertEqual(set(mutation), {"mode", "revision", "feature", "selection_scope", "next_action"})
            self.assertEqual(mutation["feature"]["criteria"][0]["description"], "The report is visible.")
            full = json.loads(execute(root, status))["continuity"]
            self.assertEqual(full["selected_feature"]["id"], mutation["feature"]["id"])
            self.assertEqual(full["features"], [full["selected_feature"]])
            completion = json.loads(execute(root, status, completion=True))["continuity"]
            self.assertEqual(set(completion), {"mode", "revision", "feature", "selection_scope"})
            self.assertEqual(completion["feature"]["id"], mutation["feature"]["id"])
            self.assertRegex(completion["feature"]["basis_digest"], r"^[0-9a-f]{64}$")
            for field in ("criteria", "tasks", "closure_history", "acceptance_history"):
                self.assertNotIn(field, completion["feature"])
            self.assertEqual(json.loads(execute(
                root, status, compact=True, completion=True,
            ))["error"]["code"], "INVALID_REQUEST")
            for bad in (
                request("continuity", operation="status", session_id="s1", compact=True),
                request("continuity", operation="status", session_id="s1", data={"compact": True}),
            ):
                self.assertEqual(json.loads(execute(root, bad, compact=True))["error"]["code"], "INVALID_REQUEST")

    def test_plain_protocol_cannot_apply_permission_gated_constitution(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            data: dict[str, JsonValue] = {"constitution_markdown": "Keep tests simple."}
            base: dict[str, JsonValue] = {
                "operation": "constitution", "session_id": "tool-session", "expected_revision": 0,
            }
            preview = json.loads(execute(root, request("continuity", **base, data={**data, "decision_phase": "preview"})))
            self.assertRegex(preview["continuity"]["decision_proposal"]["constitution_sha256"], "^[0-9a-f]{64}$")
            direct = json.loads(execute(root, request("continuity", **base, data={**data, "decision_phase": "apply"})))
            self.assertEqual(direct["error"]["code"], "DECISION_AGREEMENT_REQUIRED")
            self.assertEqual(list(root.iterdir()), [])

    def test_constitution_apply_requires_exact_root_session_and_tool_message(self) -> None:
        with TemporaryDirectory() as temporary, TemporaryDirectory() as other:
            root = Path(temporary)
            markdown = "Prefer simple records.\n"
            base: dict[str, JsonValue] = {"operation": "constitution", "session_id": "s1", "expected_revision": 0}
            consult: dict[str, JsonValue] = {"decision_phase": "consult"}
            result = json.loads(execute(root, request("continuity", **base, data=consult)))
            self.assertEqual(result["continuity"], {"mode": "COMPOSED", "revision": 0, "constitution": None})
            observed_read = json.loads(execute(root, request("continuity", **base, data=consult), opencode_observed=True))
            self.assertEqual(observed_read["error"]["code"], "INVALID_REQUEST")
            for retired in ("propose", "record"):
                payload = request("continuity", **base, data={"decision_phase": retired, "constitution_markdown": markdown})
                for observed in (False, True):
                    self.assertEqual(json.loads(execute(root, payload, opencode_observed=observed))["error"]["code"],
                                     "INVALID_REQUEST")
            proposal: dict[str, JsonValue] = {"decision_phase": "preview", "constitution_markdown": markdown}
            reply = json.loads(execute(root, request("continuity", **base, data=proposal)))
            record: dict[str, JsonValue] = {
                **proposal, "decision_phase": "apply", "decision_observation": {
                    "binding": reply["continuity"]["decision_proposal"]["binding"],
                    "message_id": "m1",
                },
            }
            for target, session, observed in (
                (root, "s1", False), (root, "s2", True), (Path(other), "s1", True),
            ):
                payload = request("continuity", **{**base, "session_id": session}, data=record)
                denied = json.loads(execute(target, payload, opencode_observed=observed))
                self.assertEqual(denied["error"]["code"], "DECISION_AGREEMENT_REQUIRED")
                self.assertEqual(list(target.iterdir()), [])
            approved = json.loads(execute(root, request("continuity", **base, data=record), opencode_observed=True))
            self.assertEqual(approved["continuity"]["revision"], 1)
            self.assertEqual(approved["continuity"]["constitution_version"], 1)
            self.assertEqual(approved["continuity"]["constitution_id"], approved["continuity"]["recorded_decision_id"])
            current = json.loads(execute(root, request("continuity", **{**base, "expected_revision": 1}, data=consult)))
            self.assertEqual(current["continuity"]["constitution"]["message_id"], "m1")
            self.assertEqual(current["continuity"]["constitution"]["constitution_markdown"], markdown)

    def test_constitution_wire_limits_measure_serialized_history_without_echoing_writes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            base: dict[str, JsonValue] = {"operation": "constitution", "session_id": "s1", "expected_revision": 0}
            markdown = "# Exact Markdown\n\n<!-- evospec-notes:start -->\n" + "\x01" * (50 * 1024) + "\u2028"
            preview: dict[str, JsonValue] = {"decision_phase": "preview", "constitution_markdown": markdown}
            proposed = json.loads(execute(root, request("continuity", **base, data=preview)))["continuity"]["decision_proposal"]
            receipt = execute(root, request("continuity", **base, data={
                **preview, "decision_phase": "apply",
                "decision_observation": {"binding": proposed["binding"], "message_id": "m1"},
            }), opencode_observed=True)
            self.assertLess(len(receipt), 1024)
            head = json.loads(receipt)["continuity"]["constitution_id"]
            current = {**base, "expected_revision": 1}
            for phase, field in (("consult", "constitution"), ("history", "constitution_history")):
                text = execute(root, request("continuity", **current, data={"decision_phase": phase}))
                self.assertGreater(len(text), 262144)
                version = json.loads(text)["continuity"][field]
                if phase == "history":
                    version = version[0]
                self.assertEqual(version["constitution_markdown"], markdown)
            oversized = execute(root, request("continuity", **current, data={
                **preview, "constitution_markdown": markdown + "amend", "supersedes": head,
            }))
            self.assertEqual(json.loads(oversized)["error"]["code"], "LIMIT_EXCEEDED")
            self.assertIn("specs/decisions.md", oversized)
            self.assertEqual((root / "specs" / "constitution.md").read_bytes().decode(), markdown)

    def test_feature_codes_resolve_managed_prefixes_not_positions_and_reads_preserve_state(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)

            def call(operation: str, revision: int | None = None, **data: JsonValue) -> dict[str, Any]:
                return json.loads(execute(root, request(
                    "continuity", operation=operation, expected_revision=revision, session_id="s1", data=data,
                ), compact=True))

            self.assertIsNone(call("use")["continuity"]["feature"])
            self.assertEqual(list(root.iterdir()), [])
            work: dict[str, JsonValue] = {
                "outcome": "Show the sales report.", "criteria": [{"description": "Sales totals are visible."}],
                "increments": [{"title": "Sales totals", "outcome": "Show totals."}],
                "tasks": [{"title": "Calculate totals", "increment_index": 0, "criteria": [0]}],
            }
            first = call("specify", 0, title="Report", **work)["continuity"]["feature"]
            with patch("evospec.continuity._new_directory", return_value=("007-export", 7)):
                second = call("specify", 1, title="Export", **work)["continuity"]["feature"]
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
            listed = call("list")["continuity"]["features"]
            self.assertEqual({item["code"]: (item["title"], item["selected"]) for item in listed},
                             {"001": ("Report", False), "007": ("Export", True)})
            self.assertEqual(call("use")["continuity"]["feature"]["id"], second["id"])
            status = call("status")["continuity"]
            self.assertEqual(status["feature"]["tasks"][0]["title"], "Calculate totals")
            self.assertEqual(status["feature"]["increments"][0]["title"], "Sales totals")
            self.assertEqual(status["feature"]["criteria"][0]["evidence_status"], "PENDING")
            self.assertEqual(status["feature"]["progress"], {
                "tasks_completed": 0, "tasks_total": 1, "criteria_verified": 0, "criteria_total": 1,
            })
            self.assertEqual(status["next_action"], "Continue with Calculate totals.")
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            selected = call("use", 2, feature_selector="001")["continuity"]["feature"]
            self.assertEqual(selected["id"], first["id"])
            self.assertEqual(call("list", feature_selector="Report")["continuity"]["selection"]["id"], first["id"])
            self.assertEqual(call("list", feature_selector=second["id"])["continuity"]["selection"]["code"], "007")

            with patch("evospec.continuity._new_directory", return_value=("001-import", 1)):
                self.assertIn("continuity", call("specify", 3, title="Import", **work))
            marker = root / ".evospec/continuity.json"
            previous = marker.read_bytes()
            for operation, revision in (("use", 4), ("list", None)):
                self.assertEqual(call(operation, revision, feature_selector="001")["error"]["code"], "FEATURE_AMBIGUOUS")
            self.assertEqual(marker.read_bytes(), previous)
            self.assertEqual(call("list", feature_selector="Report")["continuity"]["selection"]["id"], first["id"])
            self.assertIsNone(call("list", feature_selector="Report")["continuity"]["selection"]["code"])

    def test_use_accepts_exact_feature_titles_up_to_2048_utf8_bytes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            titles = ["A" * 257, "Sales " + "é" * 1021]
            work: dict[str, JsonValue] = {
                "outcome": "Show the report.", "criteria": [{"description": "The report is visible."}],
            }
            self.assertEqual([len(title.encode()) for title in titles], [257, 2048])
            ids: list[str] = []
            for revision, title in enumerate(titles):
                created = json.loads(execute(root, request(
                    "continuity", operation="specify", expected_revision=revision, session_id="author",
                    data={**work, "title": title},
                ), compact=True))["continuity"]["feature"]
                ids.append(created["id"])
                self.assertEqual(created["title"], title)
            for revision, (title, feature_id) in enumerate(zip(titles, ids), 2):
                selected = json.loads(execute(root, request(
                    "continuity", operation="use", expected_revision=revision, session_id="reader",
                    data={"feature_selector": title},
                ), compact=True))["continuity"]["feature"]
                self.assertEqual((selected["id"], selected["title"]), (feature_id, title))

    def test_implement_after_compaction_uses_current_task_and_mandate(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)

            def call(op: str, rev: int, **data: JsonValue) -> Any:
                payload = request("continuity", operation=op, expected_revision=rev, session_id="s1", data=data)
                return json.loads(execute(root, payload, compact=True))["continuity"]

            created = call("specify", 0, title="Dashboard", outcome="Inspect the dashboard.",
                           criteria=[{"description": "Layout", "check_kind": "review", "check_target": "Inspect UI"}],
                           tasks=[{"title": f"Task {i}", "criteria": [0]} for i in range(1, 13)])
            feature = call("implement", 1, phase="start", feature_id=created["feature"]["id"], mode="ALL")["feature"]
            mandate = feature["mandate"]["id"]
            reports = []
            for index, task in enumerate(feature["tasks"][:10]):
                scope = {"task_id": task["id"], "mandate_id": mandate}
                call("implement", 2 + 2 * index, phase="begin", **scope)
                reports.append(call("implement", 3 + 2 * index, phase="report",
                                    result="SUCCEEDED", report="UI built.", **scope))

            # A summary retained only the sixth report. Recover using a fresh read.
            current = call("status", 22)
            self.assertNotEqual(current["next_task"], reports[5]["next_task"])
            self.assertEqual(current["next_task"], feature["tasks"][10]["id"])
            readiness = current["feature"]["technical_readiness"]
            self.assertEqual((readiness["next_action"], readiness["task_id"]), ("IMPLEMENT", current["next_task"]))
            self.assertEqual((readiness["blocker_count"], len(readiness["blockers"])), (12, 5))
            self.assertEqual(current["next_action"], reports[-1]["next_action"])
            self.assertIn("phase=begin", current["next_action"])
            self.assertIn("Task 11", current["next_action"])
            self.assertIn("Status alone grants no authority", current["next_action"])
            call("implement", current["revision"], phase="begin", task_id=current["next_task"],
                 mandate_id=current["feature"]["mandate"]["id"])
            recovery = call("status", 23)
            self.assertNotIn("next_task", recovery)
            self.assertIn("Reconcile", recovery["next_action"])

    def test_write_receipts_keep_checkpoint_recovery_and_full_work_available(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)

            def call(op: str, rev: int, *, session: str = "s1", compact: bool = True, **data: JsonValue) -> Any:
                payload = request("continuity", operation=op, expected_revision=rev, session_id=session, data=data)
                return json.loads(execute(root, payload, compact=compact))["continuity"]

            created = call("specify", 0, title="Exports", outcome="Export the selected report.",
                           criteria=[{"description": "Layout", "check_kind": "review", "check_target": "Inspect layout"},
                                     {"description": "File", "check_kind": "artifact-present", "check_target": "out.txt"}],
                           tasks=[{"title": "First", "criteria": [0]}, {"title": "Second", "criteria": [1]}])
            started = call("implement", 1, phase="start", feature_id=created["feature"]["id"], mode="ALL")
            feature = started["feature"]
            first, second = feature["tasks"]
            layout, file = feature["criteria"]
            self.assertNotIn("receipt", started)
            scope = {"task_id": first["id"], "mandate_id": feature["mandate"]["id"]}
            begun = call("implement", 2, phase="begin", **scope)
            self.assertEqual(begun["receipt"]["phase"], "begin")
            self.assertIn("Checkpoint recorded", begun["next_action"])
            self.assertEqual(begun["execution"]["status"], "OUTCOME_UNKNOWN")
            self.assertEqual([r["id"] for r in begun["feature"]["tasks"]], [first["id"]])
            for session in ("s1", "s2"):
                status = call("status", 3, session=session)
                self.assertNotIn("receipt", status)
                self.assertIn("Reconcile", status["next_action"])
                self.assertEqual(status["execution"], begun["execution"])
                self.assertEqual(len(status["feature"]["tasks"]), 2)
            reported = call("implement", 3, phase="report", result="SUCCEEDED", report="Layout built.", **scope)
            self.assertEqual(reported["receipt"]["phase"], "report")
            self.assertEqual(reported["next_task"], second["id"])
            self.assertEqual(reported["feature"]["progress"]["tasks_total"], 2)
            self.assertEqual(reported["feature"]["criteria"][0]["evidence_status"], "REPORTED")
            verified = call("verify", 4, criterion_id=layout["id"], check_kind="review",
                            check_target="Inspect layout", report="Spacing reviewed.", **scope)
            receipt = verified["receipt"]
            self.assertEqual(receipt["phase"], "verify")
            self.assertEqual(receipt["criterion_id"], layout["id"])
            self.assertEqual(receipt["evidence_status"], "REPORTED")
            self.assertEqual(receipt["evidence_ref"], verified["feature"]["criteria"][0]["evidence"]["evidence_ref"])
            self.assertEqual(len(verified["feature"]["criteria"]), 1)
            self.assertEqual(verified["feature"]["progress"]["criteria_verified"], 0)
            full = call("status", 5, compact=False)["selected_feature"]
            self.assertEqual(len(full["tasks"]), 2)
            self.assertEqual(full["criteria"][0]["evidence"]["evidence_ref"], receipt["evidence_ref"])
            scope["task_id"] = second["id"]
            call("implement", 5, phase="begin", **scope)
            result = call("implement", 6, phase="report", result="SUCCEEDED", report="Ready.", **scope)
            self.assertEqual(result["next_verification"]["criterion_id"], file["id"])
            def verify_file(revision: int) -> Any:
                return call("verify", revision, criterion_id=file["id"], check_kind="artifact-present",
                            check_target="out.txt", **scope)

            failed = verify_file(7)
            self.assertNotIn("receipt", failed)
            self.assertEqual(failed["feature"]["criteria"][1]["evidence_status"], "FAILED")
            (root / "out.txt").write_text("export", encoding="utf-8")
            passed = verify_file(8)
            self.assertEqual(passed["receipt"]["evidence_status"], "VERIFIED")
            self.assertEqual(passed["receipt"]["task_id"], second["id"])
            self.assertEqual(passed["feature"]["progress"]["criteria_verified"], 1)

    def test_compact_blocked_or_unknown_report_keeps_recovery_detail(self) -> None:
        for outcome in ("BLOCKED", "UNKNOWN"):
            with self.subTest(outcome=outcome), TemporaryDirectory() as temporary:
                root = Path(temporary)

                def call(op: str, rev: int, **data: JsonValue) -> Any:
                    payload = request("continuity", operation=op, expected_revision=rev, session_id="s", data=data)
                    return json.loads(execute(root, payload, compact=True))["continuity"]

                created = call("specify", 0, title="Reports", outcome="Export",
                               criteria=[{"description": "Exists", "check_kind": "artifact-present",
                                          "check_target": "out.txt"}],
                               tasks=[{"title": "Write", "criteria": [0]}, {"title": "Read", "criteria": [0]}])
                feature = call("implement", 1, phase="start", feature_id=created["feature"]["id"])["feature"]
                scope = {"task_id": feature["tasks"][0]["id"], "mandate_id": feature["mandate"]["id"]}
                call("implement", 2, phase="begin", **scope)
                result = call("implement", 3, phase="report", result=outcome, report="Unavailable.", **scope)
                self.assertNotIn("receipt", result)
                self.assertEqual(result, call("status", 4))
                self.assertIn("Unavailable.", json.dumps(result))

    def test_compact_large_feature_receipt_is_bounded_but_work_can_be_paged(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            description = "\x7f" * 4000

            def call(operation: str, revision: int | None = None, *, compact: bool = True, **data: JsonValue) -> str:
                return execute(root, request(
                    "continuity", operation=operation, expected_revision=revision, session_id="author", data=data,
                ), compact=compact)

            created = call(
                "specify", 0, title="Large report", outcome="Report the totals.",
                criteria=[{"description": "Totals are visible."}],
                tasks=[{"title": f"Task {index}", "description": description, "criteria": [0]} for index in range(70)],
            )
            view = json.loads(created)["continuity"]
            feature = view["feature"]
            feature_id = feature["id"]
            self.assertEqual(view["revision"], 1)
            self.assertLess(len(created), 48 * 1024)
            self.assertGreater(len(call("status", compact=False)), 262144)
            self.assertEqual(feature["progress"]["tasks_total"], 70)
            self.assertEqual(feature["work_omitted"]["tasks"], {"total": 70, "next_offset": len(feature["tasks"])})
            self.assertEqual(view["next_task"], feature["tasks"][0]["id"])
            self.assertEqual(view["next_action"], "Continue with Task 0.")
            self.assertEqual(feature["criteria"][0]["description"], "Totals are visible.")
            self.assertEqual(feature["close_readiness"]["status"], "BLOCKED")

            written = call("plan", 1, feature_id=feature_id, plan="Group the report work.")
            self.assertLess(len(written), 48 * 1024)
            receipt = json.loads(written)["continuity"]
            self.assertEqual(receipt["revision"], 2)
            self.assertEqual(receipt["next_task"], view["next_task"])
            start: int = receipt["feature"]["work_omitted"]["tasks"]["next_offset"]
            marker = root / ".evospec/continuity.json"
            before = marker.read_bytes()
            page_text = call("review", 2, feature_id=feature_id, work_view="tasks", work_offset=start)
            self.assertLess(len(page_text), 32 * 1024)
            page = json.loads(page_text)["continuity"]
            self.assertEqual(page["work_items"][0]["description"], description)
            self.assertEqual(page["work_items"][0]["title"], f"Task {start}")
            self.assertEqual((page["work_total"], page["work_next_offset"]), (70, start + 1))
            stale = call("review", 1, feature_id=feature_id, work_view="tasks", work_offset=start)
            self.assertEqual(json.loads(stale)["error"]["code"], "STALE_REVISION")
            self.assertEqual(marker.read_bytes(), before)

    def test_fresh_status_returns_exact_read_only_initialization_result(self) -> None:
        with TemporaryDirectory(
            prefix="evospec-fresh-status-protocol-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            root = Path(temporary)
            before = tuple(root.rglob("*"))

            response = json.loads(execute(root, request(
                "continuity", operation="status",
                session_id="ses_fresh_status_protocol",
            )))

            self.assertEqual(
                response,
                {"error": {
                    "code": "CONTINUITY_NOT_INITIALIZED",
                    "detail": "use explicit specify, approved Constitution creation, or approved adoption to initialize Composed continuity",
                }},
            )
            self.assertEqual(tuple(root.rglob("*")), before)

    def test_composed_protocol_previews_then_admits_markdown_on_continuation(self) -> None:
        with TemporaryDirectory(
            prefix="evospec-continuity-markdown-protocol-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            root = Path(temporary)
            request_data: dict[str, JsonValue] = {
                "title": "Protocol Markdown Feature",
                "outcome": "Return only matching records.",
                "criteria": [{
                    "description": "Only matching records remain visible.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_agent_protocol",
                }],
                "increments": [],
                "tasks": [{
                    "title": "Implement filtering",
                    "description": "Filter records before display.",
                    "criteria": [0],
                }],
                "plan": "",
            }
            created = json.loads(execute(root, request(
                "continuity", operation="specify", expected_revision=0,
                session_id="ses_protocol_markdown_123", data=request_data,
            )))
            self.assertNotIn("error", created)
            continuity = created["continuity"]
            feature = continuity["selected_feature"]
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(
                    "Return only matching records.",
                    "Return matching records after applying the human-edited filter.",
                ),
                encoding="utf-8",
            )
            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            proposed = json.loads(execute(root, request(
                "continuity", operation="status",
                session_id="ses_protocol_markdown_123",
            )))["continuity"]
            self.assertEqual(proposed["revision"], continuity["revision"])
            updated_outcome = "Return matching records after applying the human-edited filter."
            self.assertEqual(proposed["selected_feature"]["outcome"], updated_outcome)
            self.assertEqual(before_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            adopted = json.loads(execute(root, request(
                "continuity", operation="plan",
                expected_revision=proposed["revision"],
                session_id="ses_protocol_markdown_123",
                data={"feature_id": feature["id"], "plan": "Confirm the updated behavior."},
            )))
            self.assertNotIn("error", adopted)
            result = adopted["continuity"]
            self.assertEqual(result["revision"], proposed["revision"] + 1)
            self.assertEqual(
                result["selected_feature"]["outcome"],
                updated_outcome,
            )
            self.assertEqual(spec_path.read_bytes(), before_status[spec_path.relative_to(root)])

    def test_composed_continuity_uses_the_provider_neutral_protocol_without_legacy_init(self) -> None:
        with TemporaryDirectory(
            prefix="evospec-continuity-protocol-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            root = Path(temporary)
            request_data: dict[str, JsonValue] = {
                "title": "Protocol Feature",
                "outcome": "Persist a composed outcome.",
                "criteria": [{
                    "description": "The protocol test passes.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_agent_protocol",
                }],
                "increments": [],
                "tasks": [{
                    "title": "Implement the protocol path",
                    "description": "Use the shared Core operation.",
                    "criteria": [0],
                }],
                "plan": "One short unsliced correction path.",
            }
            response = json.loads(execute(root, request(
                "continuity", operation="specify", expected_revision=0,
                session_id="ses_protocol_continuity_123", data=request_data,
            )))
            self.assertNotIn("error", response)
            continuity = response["continuity"]
            self.assertEqual(continuity["mode"], "COMPOSED")
            self.assertEqual(continuity["revision"], 1)
            self.assertEqual(continuity["selected_feature"]["increments"], [])
            self.assertEqual(
                json.loads(execute(root, request(
                    "continuity", operation="status", session_id="ses_protocol_continuity_123",
                )))["continuity"]["selected_feature"]["id"],
                continuity["selected_feature"]["id"],
            )
            feature = continuity["selected_feature"]
            feature_id = feature["id"]
            task_id = feature["tasks"][0]["id"]
            begun = json.loads(execute(root, request(
                "continuity", operation="implement",
                expected_revision=continuity["revision"],
                session_id="ses_protocol_continuity_123",
                data={"phase": "begin", "task_id": task_id},
            )))["continuity"]
            self.assertEqual(begun["revision"], continuity["revision"] + 1)
            self.assertEqual(begun["execution"]["task_id"], task_id)

            recovery_session = "ses_protocol_continuity_recovery_456"
            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            recovered = json.loads(execute(root, request(
                "continuity", operation="status", session_id=recovery_session,
            )))["continuity"]
            after_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(before_status, after_status)
            self.assertEqual(recovered["selection_scope"], "automatic")
            self.assertEqual(recovered["selected_feature_id"], feature_id)
            self.assertEqual(recovered["execution"], begun["execution"])
            duplicate = json.loads(execute(root, request(
                "continuity", operation="implement", expected_revision=begun["revision"],
                session_id=recovery_session, data={"phase": "begin", "task_id": task_id},
            )))
            self.assertEqual(duplicate["error"]["code"], "EXECUTION_BUSY")
            for retired in ("pause", "reopen"):
                reply = json.loads(execute(root, request(
                    "continuity", operation=retired, expected_revision=begun["revision"],
                    session_id=recovery_session, data={"feature_id": feature_id},
                )))
                self.assertEqual(reply["error"]["code"], "INVALID_OPERATION")
            resumed_response = json.loads(execute(root, request(
                "continuity", operation="resume",
                expected_revision=begun["revision"],
                session_id=recovery_session,
                data={
                    "feature_id": feature_id, "task_id": task_id,
                    "reconcile": "INCOMPLETE", "evidence_ref": "Repository inspection: no effects were present.",
                },
            )))
            self.assertNotIn("error", resumed_response)
            resumed = resumed_response["continuity"]
            self.assertEqual(resumed["revision"], begun["revision"] + 1)
            self.assertIsNone(resumed["execution"])
            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            after_resume = json.loads(execute(root, request(
                "continuity", operation="status",
                session_id="ses_protocol_continuity_after_resume_789",
            )))["continuity"]
            after_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(before_status, after_status)
            self.assertEqual(after_resume["selected_feature_id"], feature_id)
            self.assertIsNone(after_resume["execution"])
            self.assertEqual(after_resume["selected_feature"]["tasks"][0]["attempts"], 1)

            invalid = json.loads(execute(root, request(
                "continuity", operation="status", session_id="model-controlled",
                unexpected="field",
            )))
            self.assertEqual(invalid["error"]["code"], "INVALID_REQUEST")

    def test_retired_protocol_actions_reject_before_filesystem_access(self) -> None:
        with TemporaryDirectory(prefix="evospec-retired-protocol-") as temporary:
            root = Path(temporary)
            before = tuple(root.rglob("*"))

            for action in (
                "context", "init", "new", "change", "clarify", "continue",
                "review", "converge", "autonomy_evaluate",
                "request_scoped_objective",
            ):
                with self.subTest(action=action):
                    response = json.loads(execute(root, request(action)))
                    self.assertEqual(
                        response,
                        {"error": {"code": "INVALID_REQUEST", "detail": "unsupported action"}},
                    )
                    self.assertEqual(tuple(root.rglob("*")), before)
