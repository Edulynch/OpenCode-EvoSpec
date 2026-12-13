from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from evospec.agent_protocol import execute
from evospec.persistence import JsonValue
from tests._tempdir import TemporaryDirectory


def request(action: str, **values: JsonValue) -> str:
    payload: dict[str, JsonValue] = {"action": action}
    payload.update(values)
    return json.dumps(payload, ensure_ascii=False)


class AgentProtocolTests(unittest.TestCase):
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
            self.assertEqual(set(mutation), {"mode", "revision", "feature", "selection_scope"})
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

    def test_plain_protocol_cannot_apply_native_constitution(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            data: dict[str, JsonValue] = {"terms": {"principles": ["Keep tests simple."]}}
            base: dict[str, JsonValue] = {
                "operation": "constitution", "session_id": "native-session", "expected_revision": 0,
            }
            preview = json.loads(execute(root, request("continuity", **base, data={**data, "decision_phase": "preview"})))
            self.assertEqual(preview["continuity"]["decision_proposal"]["terms"], data["terms"])
            direct = json.loads(execute(root, request("continuity", **base, data={**data, "decision_phase": "apply"})))
            self.assertEqual(direct["error"]["code"], "DECISION_AGREEMENT_REQUIRED")
            self.assertEqual(list(root.iterdir()), [])

    def test_constitution_uses_composed_envelope_and_record_requires_observed_root_and_session(self) -> None:
        with TemporaryDirectory() as temporary, TemporaryDirectory() as other:
            root = Path(temporary)
            terms: dict[str, JsonValue] = {
                "identity": "Project", "purpose": "Keep records.",
                "principles": ["Prefer simple records."], "invariants": ["Preserve history."],
                "boundaries": ["Keep files local."], "success_conditions": ["Users can read the records."],
            }
            base: dict[str, JsonValue] = {"operation": "constitution", "session_id": "s1", "expected_revision": 0}
            consult: dict[str, JsonValue] = {"decision_phase": "consult"}
            result = json.loads(execute(root, request("continuity", **base, data=consult)))
            self.assertEqual(result["continuity"], {"mode": "COMPOSED", "revision": 0, "constitution": None})
            observed_read = json.loads(execute(root, request("continuity", **base, data=consult), opencode_observed=True))
            self.assertEqual(observed_read["error"]["code"], "INVALID_REQUEST")
            proposal: dict[str, JsonValue] = {
                "decision_phase": "propose", "terms": terms, "rationale": "Agree on limits.",
                "decision_issuance": "a" * 64,
            }
            reply = json.loads(execute(root, request("continuity", **base, data=proposal)))
            record: dict[str, JsonValue] = {
                **proposal, "decision_phase": "record", "decision_observation": {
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

    def test_composed_protocol_routes_read_then_revision_bound_markdown_reconcile(self) -> None:
        with TemporaryDirectory(
            prefix="evospec-continuity-reconcile-protocol-",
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
            self.assertEqual(proposed["status"], "DOCUMENT_RECONCILIATION_REQUIRED")
            self.assertEqual(proposed["features"], [])
            self.assertEqual(before_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            adopted = json.loads(execute(root, request(
                "continuity", operation="reconcile",
                expected_revision=proposed["revision"],
                session_id="ses_protocol_markdown_123",
                data={"feature_id": feature["id"]},
            )))
            self.assertNotIn("error", adopted)
            result = adopted["continuity"]
            self.assertEqual(result["revision"], proposed["revision"] + 1)
            self.assertEqual(
                result["selected_feature"]["outcome"],
                "Return matching records after applying the human-edited filter.",
            )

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
            pause_reason = "Pause for a separately tracked dependency."
            detour_title = "Resolve the external dependency"
            paused_response = json.loads(execute(root, request(
                "continuity", operation="pause",
                expected_revision=continuity["revision"],
                session_id="ses_protocol_continuity_123",
                data={
                    "reason": pause_reason,
                    "detour_kind": "EXTERNAL",
                    "detour_title": detour_title,
                    "return_task_id": task_id,
                },
            )))
            self.assertNotIn("error", paused_response)
            paused = paused_response["continuity"]
            self.assertEqual(paused["revision"], continuity["revision"] + 1)
            paused_feature = paused["selected_feature"]
            self.assertTrue(paused_feature["paused"])
            self.assertEqual(paused_feature["pause_reason"], pause_reason)
            detour = paused_feature["detours"][0]
            self.assertEqual(
                (detour["feature_id"], detour["kind"], detour["title"],
                 detour["return_task_id"], detour["result"]),
                (feature_id, "EXTERNAL", detour_title, task_id, None),
            )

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
            self.assertEqual(recovered["selection_scope"], "worktree")
            self.assertEqual(recovered["selected_feature_id"], feature_id)
            self.assertTrue(recovered["selected_feature"]["paused"])
            self.assertEqual(recovered["selected_feature"]["pause_reason"], pause_reason)

            detour_summary = "The external dependency is resolved; resume the original Task."
            resumed_response = json.loads(execute(root, request(
                "continuity", operation="resume",
                expected_revision=paused["revision"],
                session_id=recovery_session,
                data={"feature_id": feature_id, "detour_summary": detour_summary},
            )))
            self.assertNotIn("error", resumed_response)
            resumed = resumed_response["continuity"]
            self.assertEqual(resumed["revision"], paused["revision"] + 1)
            self.assertFalse(resumed["selected_feature"]["paused"])
            self.assertIsNone(resumed["selected_feature"]["pause_reason"])
            resumed_detour = resumed["selected_feature"]["detours"][0]
            self.assertEqual(resumed_detour["result"], detour_summary)
            self.assertEqual(resumed_detour["reported_by_session_id"], recovery_session)
            self.assertEqual(resumed_detour["resolved_revision"], resumed["revision"])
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
            self.assertFalse(after_resume["selected_feature"]["paused"])
            self.assertEqual(
                after_resume["selected_feature"]["detours"][0]["result"],
                detour_summary,
            )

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
