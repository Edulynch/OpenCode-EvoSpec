"""Isolated projects and disposable signing identities. Never use a user's keys."""

from __future__ import annotations

from contextlib import chdir
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from typing import Any
import unittest
from unittest.mock import patch

from evospec import delegation_signatures as signing
from evospec.cli import main
from evospec.domain import ContinuityError, validate_continuity_state
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home

CODEX = "codex:142a0213-52dc-4cc2-82de-54e8c7a09544"
OPENCODE = "cli:opencode:" + "1" * 32


class DelegationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.executable, _ = signing._system_paths()
        if not cls.executable.is_file():
            raise unittest.SkipTest("system OpenSSH is unavailable")
        cls.keys = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.public: dict[str, str] = {}
        for role in ("owner", "actor", "reviewer", "other"):
            subprocess.run([str(cls.executable), "-q", "-t", "ed25519", "-N", "", "-f", role],
                           cwd=cls.keys, check=True, stdin=subprocess.DEVNULL)
            cls.public[role] = " ".join((cls.keys / (role + ".pub")).read_text().split()[:2])

    def setUp(self) -> None:
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = lab / "project"
        self.root.mkdir()
        self.anchors = lab / "owners"
        self.anchors.mkdir()
        self.enterContext(patch.object(signing, "_system_paths", return_value=(self.executable, self.anchors)))
        self.session = CODEX
        self.rev = 0
        self.spec: dict[str, Any] = {
            "title": "CSV export", "outcome": "Export the data", "plan": "Document CSV.",
            "criteria": [{"description": "Explain CSV", "check_kind": "review", "check_target": "README.md"}],
            "tasks": [{"title": "Document export", "criteria": [0]}],
        }
        self.feature = self.run_core("specify", self.spec)["feature"]
        self.fid = self.feature["id"]
        self.inspect = {"phase": "inspect"}
        status = self.run_core("delegation", self.inspect)
        self.assertEqual(status["delegation"]["state"], "HUMAN_ONLY")
        self.anchor = Path(status["owner_key_path"])
        self.assertEqual(self.anchor.parent, self.anchors)
        self.anchor.write_text(self.public["owner"] + "\n")
        self.grant: dict[str, Any] = {
            "action": "grant", "actor": self.public["actor"], "reviewer": self.public["reviewer"],
            "permissions": ["review", "accept", "close"], "features": "*", "expires_at": None,
            "reason": "Allow routine delivery.",
        }
        self.revoke = {"action": "revoke", "reason": "Return to human decisions."}

    def run_core(self, operation: str, data: dict[str, Any], *, rev: int | None = None) -> dict[str, Any]:
        result: dict[str, Any] = WorkflowService.open(self.root).continuity(
            operation, self.rev if rev is None else rev, self.session, data, compact=True,
        )
        self.rev = result["revision"]
        return result

    def sign(self, preview: dict[str, Any], role: str, key: str | None = None) -> str:
        result = subprocess.run(
            [str(self.executable), "-Y", "sign", "-n", preview["namespaces"][role], "-f", key or role],
            cwd=self.keys, input=preview["signing_text"].encode("ascii"), check=True, capture_output=True,
        )
        return result.stdout.decode("ascii")

    def signed(self, data: dict[str, Any]) -> dict[str, Any]:
        preview = self.run_core("delegation", {**data, "phase": "preview"})
        proofs = {role: self.sign(preview, role) for role in preview["namespaces"]}
        return {**data, "phase": "apply", "signatures": proofs}

    def apply(self, data: dict[str, Any]) -> dict[str, Any]:
        return self.run_core("delegation", self.signed(data))

    def reject(self, data: dict[str, Any], code: str, **kwargs: Any) -> None:
        ledger = self.root / ".evospec/continuity.json"
        before = ledger.read_bytes()
        with self.assertRaises(ContinuityError) as error:
            self.run_core("delegation", data, **kwargs)
        self.assertEqual(error.exception.code, code, str(error.exception))
        self.assertEqual(ledger.read_bytes(), before)

    def test_owner_scope_replacement_revocation_and_restart(self) -> None:
        first = self.apply(self.grant)
        self.assertEqual(first["delegation"]["state"], "ACTIVE")
        self.assertEqual(first["receipt"]["source"], "OWNER_SIGNED")
        self.session = OPENCODE
        narrowed = self.apply({**self.grant, "features": [self.fid], "permissions": ["review"],
                               "expires_at": "2099-01-01T00:00:00Z"})
        self.assertEqual(narrowed["delegation"]["permissions"], ["review"])
        self.assertEqual(narrowed["receipt"]["statement"]["previous"], first["receipt"]["id"])
        self.assertEqual(self.apply(self.revoke)["delegation"]["state"], "REVOKED")
        self.session = CODEX
        history = self.run_core("delegation", {**self.inspect, "offset": 2})
        self.assertEqual(history["event"], first["receipt"])
        self.assertEqual(history["total"], 3)
        self.assertIsNone(history["next_offset"])
        self.assertEqual(history["delegation"]["state"], "REVOKED")
        self.reject({**self.revoke, "phase": "preview"}, "DELEGATION_REQUIRED")

    def test_only_owner_can_grant_change_or_revoke(self) -> None:
        for request in (self.grant, {**self.grant, "permissions": ["close"]}, self.revoke):
            preview = self.run_core("delegation", {**request, "phase": "preview"})
            unsigned = {**request, "phase": "apply"}
            self.reject(unsigned, "INVALID_REQUEST")
            self.reject({**unsigned, "signatures": {"owner": self.sign(preview, "owner", "actor")}}, "SIGNATURE_INVALID")
            signed = self.signed(request)
            self.reject({**signed, "reason": "Another purpose."}, "SIGNATURE_INVALID")
            before = self.rev
            self.run_core("delegation", signed)
            self.reject(signed, "STALE_REVISION", rev=before)

    def test_no_implicit_trust_or_ambiguous_grant(self) -> None:
        preview = {**self.grant, "phase": "preview"}
        for fields in ({"actor": self.public["reviewer"]}, {"reviewer": self.public["owner"]},
                       {"actor": "Kovan"}, {"reviewer": "Vera"}, {"features": []}, {"features": ["009"]},
                       {"permissions": []}, {"permissions": ["review", "review"]}, {"expires_at": True},
                       {"expires_at": "tomorrow"}, {"approval": True}, {"owner": self.public["other"]}):
            self.reject({**preview, **fields}, "INVALID_REQUEST")
        for action in ("release", "deploy", "cancel", "discontinue", "delete", "approval_policy", "constitution"):
            self.reject({**preview, "permissions": [action]}, "INVALID_REQUEST")
        self.reject({**preview, "expires_at": "2001-12-01T00:00:00Z"}, "DELEGATION_EXPIRED")
        self.anchor.unlink()
        self.reject(preview, "OWNER_KEY_REQUIRED")

    def test_invalid_history_is_rejected(self) -> None:
        self.apply(self.grant)
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        state["delegation_history"][0]["statement"]["permissions"] = ["release"]
        with self.assertRaises(ContinuityError) as error:
            validate_continuity_state(state)
        self.assertEqual(error.exception.code, "CORRUPT_CONTINUITY")


    def prepare(self) -> None:
        target = {"feature_id": self.fid}
        started = self.run_core("implement", {**target, "phase": "start", "mode": "ALL"})
        self.scope = {**target, "mandate_id": started["feature"]["mandate"]["id"], "task_id": self.feature["tasks"][0]["id"]}
        self.run_core("implement", {**self.scope, "phase": "begin"})
        (self.root / "README.md").write_text("CSV has a header.\n")
        self.run_core("implement", {**self.scope, "phase": "report", "result": "SUCCEEDED", "report": "Wrote README."})
        self.report = {**self.scope, "criterion_id": self.feature["criteria"][0]["id"],
                       "check_kind": "review", "check_target": "README.md", "report": "CSV header is documented."}
        self.run_core("verify", self.report)

    def decision(self, action: str) -> dict[str, Any]:
        return {
            "action": action, "feature_id": self.fid, "assessment": "FAVORABLE", "reason": "Verified the CSV example.",
            **({"evidence_refs": "all"} if action == "review" else {}),
        }

    def test_actor_cannot_sign_for_reviewer_and_review_is_evidence_bound(self) -> None:
        self.apply(self.grant)
        self.prepare()
        request = self.decision("review")
        preview = self.run_core("delegation", {**request, "phase": "preview"})
        self.assertIn("CSV", preview["signing_text"])
        signed = self.signed(request)
        proofs = signed["signatures"]
        self.reject({**signed, "signatures": {"actor": proofs["actor"]}}, "SIGNATURE_REQUIRED")
        for proof in (self.sign(preview, "reviewer", "actor"), proofs["actor"], self.sign(preview, "reviewer", "other")):
            self.reject({**signed, "signatures": {**proofs, "reviewer": proof}}, "SIGNATURE_INVALID")
        self.reject({**signed, "reason": "Different reason."}, "SIGNATURE_INVALID")
        for verdict in ("REJECTED", "UNAVAILABLE", "AMBIGUOUS", None):
            self.reject({**signed, "assessment": verdict}, "DELEGATION_BLOCKED")
        (self.root / "README.md").write_text("Changed after assessment.")
        self.reject(signed, "REVIEW_EVIDENCE_STALE")


    def test_separate_signed_actions_reach_closed_without_human_verdicts(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.reject({**self.decision("accept"), "phase": "preview"}, "DELEGATION_BLOCKED")
        receipts = []
        for action in ("review", "accept", "close"):
            if action == "accept":
                self.reject({**self.decision("close"), "phase": "preview"}, "ACCEPTANCE_REQUIRED")
            signed = self.signed(self.decision(action))
            before = self.rev
            result = self.run_core("delegation", signed)
            self.assertEqual(result["status"], "CLOSED" if action == "close" else "OPEN")
            self.assertEqual(result["receipt"]["source"], "DELEGATED")
            self.assertEqual(result["receipt"]["statement"]["action"], action)
            receipts.append(result["receipt"])
            self.reject(signed, "STALE_REVISION", rev=before)
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        for group, event in zip(("review_decisions", "acceptances", "closures"), receipts):
            record = state[group][0]
            self.assertEqual(record["revision"], event["revision"])
            self.assertEqual(record.get("verdict_message_id", record.get("observed_message_id")), "delegated:" + event["id"])
        self.assertEqual(state["closures"][0]["acceptance_id"], state["acceptances"][0]["id"])
        self.assertEqual(self.run_core("delegation", self.inspect)["event"], receipts[-1])


    def test_grant_replacement_review_only_and_revocation_between_transitions(self) -> None:
        self.apply(self.grant)
        self.prepare()
        original = self.signed(self.decision("review"))
        self.apply({**self.grant, "permissions": ["review"]})
        self.reject(original, "SIGNATURE_INVALID")
        verdict = self.apply(self.decision("review"))["receipt"]
        for action in ("accept", "close"):
            self.reject({**self.decision(action), "phase": "preview"}, "DELEGATION_FORBIDDEN")
        self.apply({**self.grant, "permissions": ["accept"]})
        self.apply(self.decision("accept"))
        self.reject({**self.decision("close"), "phase": "preview"}, "DELEGATION_FORBIDDEN")
        self.apply({**self.grant, "permissions": ["close"]})
        close = self.signed(self.decision("close"))
        self.apply(self.revoke)
        self.reject(close, "DELEGATION_REQUIRED")
        ledger = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertEqual(ledger["features"][self.fid]["status"], "OPEN")
        self.assertEqual(ledger["delegation_history"][2], verdict)
        self.assertEqual(len(ledger["review_decisions"]), 1)
        self.assertEqual(len(ledger["acceptances"]), 1)
        self.assertEqual(ledger["closures"], [])

    def test_changed_file_after_review_blocks_acceptance_and_after_acceptance_blocks_close(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.apply(self.decision("review"))
        target = self.root / "README.md"
        original = target.read_bytes()
        for action in ("accept", "close"):
            signed = self.signed(self.decision(action))
            target.write_bytes(b"Different CSV")
            self.reject(signed, "REVIEW_EVIDENCE_STALE")
            target.write_bytes(original)
            self.run_core("delegation", signed)

    def test_human_exceptions_allow_ordinary_work_but_never_delegated_review(self) -> None:
        self.apply(self.grant)
        for marker in ("[human-only]", "[participant]", "[product-decision]", "Real participant test"):
            with self.subTest(marker=marker):
                self.feature = self.run_core("specify", {
                    **self.spec, "title": "Measure " + marker, "criteria": [
                        {**self.spec["criteria"][0], "description": marker + " Confirm the export."},
                    ],
                })["feature"]
                self.fid = self.feature["id"]
                self.prepare()
                self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")

    def test_reopened_feature_requires_current_cycle(self) -> None:
        self.apply(self.grant)
        self.prepare()
        old = self.signed(self.decision("review"))
        self.run_core("delegation", old)
        self.apply(self.decision("accept"))
        self.apply(self.decision("close"))
        changed = self.run_core("change", {"feature_id": self.fid, "outcome": "Export all selected rows."})
        self.assertEqual(changed["feature"]["cycle"], 2)
        self.reject(old, "DELEGATION_BLOCKED")
        self.assertEqual(self.run_core("delegation", self.inspect)["event"]["statement"]["cycle"], 1)


    def test_registered_clients_share_signed_history_and_preserve_default_flow(self) -> None:
        home = str(private_fixture_home(self.root.parent))
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home))
        os.environ.pop("CODEX_THREAD_ID", None)
        self.enterContext(chdir(self.root))
        self.assertEqual(main(("init", "--agent", "opencode", "--agent", "codex"), StringIO()), 0)
        codex = ("--client", "codex")
        opencode = ("--client", "opencode")

        def cli(client: tuple[str, ...], *args: str, error: str = "") -> dict[str, Any]:
            output = StringIO()
            with patch.dict(os.environ, {"CODEX_THREAD_ID": CODEX[6:]} if client == codex else {}):
                code = main((*client, *args, "--json"), output)
            body = json.loads(output.getvalue())
            self.assertEqual(code, 2 if error else 0, body)
            if error:
                self.assertEqual(body["error"]["code"], error, body)
                return body["error"]
            return body.get("continuity", body.get("session"))

        def submit(client: tuple[str, ...], data: dict[str, Any]) -> dict[str, Any]:
            args = ("delegation", "--revision", str(self.rev), "--data")
            preview = cli(client, *args, json.dumps({**data, "phase": "preview"}))
            signatures = {role: self.sign(preview, role) for role in preview["namespaces"]}
            payload = json.dumps({**data, "phase": "apply", "signatures": signatures})
            result = cli(client, *args, payload)
            self.rev = result["revision"]
            return result["receipt"]

        oc = (*opencode, "--session", cli(opencode, "session", "open")["handle"])
        self.assertNotIn("delegation", cli(codex, "status"))
        self.assertEqual(cli(oc, "delegation")["delegation"]["state"], "HUMAN_ONLY")
        cli((), "delegation", "--revision", str(self.rev), "--data",
            json.dumps({**self.grant, "phase": "preview"}), error="INVALID_REQUEST")
        cli(codex, "delegation", "--data", json.dumps({**self.grant, "phase": "apply"}), error="INVALID_REQUEST")
        grant = submit(oc, self.grant)
        before = cli(codex, "implement", "--revision", str(self.rev), "--data",
                     json.dumps({"phase": "preflight", "feature_id": self.fid}))
        self.assertEqual(before["delegation"]["grant_id"], grant["id"])
        self.assertEqual(before["delegation"]["reviewer"], self.public["reviewer"])
        self.prepare()
        for client, action in ((codex, "review"), (oc, "accept"), (codex, "close")):
            receipt = submit(client, self.decision(action))
            for other in (codex, (*opencode, "--session", cli(opencode, "session", "open")["handle"])):
                self.assertEqual(cli(other, "delegation")["event"], receipt)
                result = cli(other, "review", self.fid)
                self.assertEqual(result["delegation"]["last_decision"]["action"], action)
                self.assertEqual(result["delegation"]["last_decision"]["actor"], self.public["actor"])
                if action != "review":
                    self.assertEqual(result["review_feature"]["human_readiness"]["acceptance_source"], "DELEGATED")
        self.assertEqual(cli(oc, "review", self.fid)["review_feature"]["status"], "CLOSED")
        submit(codex, self.revoke)
        self.assertEqual(cli(oc, "status")["delegation"]["state"], "REVOKED")


    def test_session_project_and_feature_boundaries(self) -> None:
        signed = self.signed(self.grant)
        self.session = OPENCODE
        self.reject(signed, "SIGNATURE_INVALID")
        self.session = CODEX
        original = self.root
        self.root = self.root.parent / "another"
        self.root.mkdir()
        self.rev = 0
        self.run_core("specify", self.spec)
        foreign = self.run_core("delegation", self.inspect)
        Path(foreign["owner_key_path"]).write_text(self.public["owner"])
        self.reject(signed, "SIGNATURE_INVALID")
        self.root = original
        self.apply({**self.grant, "features": [self.fid]})
        other = self.run_core("specify", {**self.spec, "title": "Another export"})["feature"]["id"]
        status = self.run_core("delegation", {**self.inspect, "feature_id": other})
        self.assertEqual(status["delegation"]["state"], "OUT_OF_SCOPE")
        self.reject({**self.decision("accept"), "phase": "preview", "feature_id": other}, "DELEGATION_REQUIRED")

    def test_expiry_and_directory_substitution_fail_closed(self) -> None:
        self.apply({**self.grant, "expires_at": "2099-12-31T00:00:00Z"})
        self.prepare()
        signed = self.signed(self.decision("review"))
        with patch("evospec.delegation._expired", return_value=True):
            self.assertEqual(self.run_core("delegation", self.inspect)["delegation"]["state"], "EXPIRED")
            self.reject(signed, "DELEGATION_REQUIRED")
        with patch("evospec.delegation.project_directory_id", return_value=(11, 22)):
            self.reject(signed, "DELEGATION_REQUIRED")
        self.anchor.write_text(self.public["other"])
        self.reject(signed, "DELEGATION_REQUIRED")
        self.anchor.unlink()
        self.reject(signed, "DELEGATION_REQUIRED")
        self.assertEqual(self.run_core("delegation", self.inspect)["event"]["source"], "OWNER_SIGNED")

    def test_final_guard_rechecks_expiry_and_files(self) -> None:
        from evospec import delegation
        from evospec.persistence import ContinuityPersistence

        self.apply({**self.grant, "expires_at": "2099-12-31T00:00:00Z"})
        self.prepare()
        signed = self.signed(self.decision("review"))
        commit = ContinuityPersistence.commit

        def expire(*args: Any, **kwargs: Any) -> None:
            with patch.object(delegation, "_expired", return_value=True):
                commit(*args, **kwargs)

        def drift(*args: Any, **kwargs: Any) -> None:
            (self.root / "README.md").write_bytes(b"changed before journal")
            commit(*args, **kwargs)

        with patch.object(ContinuityPersistence, "commit", expire):
            self.reject(signed, "DELEGATION_REQUIRED")
        with patch.object(ContinuityPersistence, "commit", drift):
            self.reject(signed, "REVIEW_EVIDENCE_STALE")

    def test_missing_failed_or_stale_mandatory_check(self) -> None:
        self.apply(self.grant)
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Export with a required artifact",
            "criteria": [*self.spec["criteria"], {"description": "Sample CSV", "check_kind": "artifact-present",
                                                  "check_target": "sample.csv"}],
            "tasks": [{"title": "Write sample", "criteria": [0, 1]}],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        data = {**self.decision("review"), "phase": "preview"}
        self.reject(data, "DELEGATION_BLOCKED")
        verify = {**self.scope, "criterion_id": self.feature["criteria"][1]["id"],
                  "check_kind": "artifact-present", "check_target": "sample.csv"}
        self.run_core("verify", verify)
        self.reject(data, "DELEGATION_BLOCKED")
        sample = self.root / "sample.csv"
        sample.write_bytes(b"before")
        self.run_core("verify", verify)
        signed = self.signed(self.decision("review"))
        sample.write_bytes(b"after")
        self.reject(signed, "DELEGATION_BLOCKED")
        self.run_core("verify", verify)
        self.reject(signed, "SIGNATURE_INVALID")
        self.apply(self.decision("review"))
        self.apply(self.decision("accept"))
        sample.unlink()
        self.reject({**self.decision("close"), "phase": "preview"}, "DELEGATION_BLOCKED")

    def test_mixed_reports_allow_selected_review_and_require_person_for_remainder(self) -> None:
        self.apply(self.grant)
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Mixed approval",
            "criteria": [*self.spec["criteria"], {**self.spec["criteria"][0], "description": "[participant] Confirm CSV"}],
            "tasks": [{"title": "Prepare sample", "criteria": [0, 1]}],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        self.run_core("verify", {**self.report, "criterion_id": self.feature["criteria"][1]["id"]})
        self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")
        view = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        ref = view["pending_review_decisions"][0]["evidence_ref"]
        for refs in ([ref, ref], [], ["unknown"]):
            self.reject({**self.decision("review"), "phase": "preview", "evidence_refs": refs},
                        "REVIEW_EVIDENCE_STALE" if refs == ["unknown"] else "INVALID_REQUEST")
        self.apply({**self.decision("review"), "evidence_refs": [ref]})
        self.reject({**self.decision("accept"), "phase": "preview"}, "DELEGATION_BLOCKED")
        self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")
        self.assertEqual(self.run_core("review", {"feature_id": self.fid})["review_feature"]
                         ["human_readiness"]["pending_reviews"], 1)

    def test_rejected_report_cannot_be_overridden_and_default_is_human(self) -> None:
        self.prepare()
        request = {**self.decision("review"), "phase": "preview"}
        self.reject(request, "DELEGATION_REQUIRED")
        feature = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        row = feature["pending_review_decisions"][0]
        fields: dict[str, object] = {
            "feature_id": self.fid, "mandate_id": self.scope["mandate_id"],
            "basis_digest": feature["completion_basis"], "verdict_message_id": "chat:fixture-rejection",
            "decisions": [{"criterion_id": row["criterion_id"], "evidence_ref": row["evidence_ref"],
                           "decision": "REJECTED", "reason": "Missing example"}],
        }
        WorkflowService.open(self.root).continuity("review_decision", self.rev, self.session, fields, opencode_observed=True)
        self.rev += 1
        self.apply(self.grant)
        self.reject(request, "DELEGATION_BLOCKED")

    def test_journal_recovery_preserves_one_exact_signed_verdict(self) -> None:
        from evospec.persistence import ContinuityPersistence

        self.apply(self.grant)
        self.prepare()
        signed = self.signed(self.decision("review"))
        with patch.object(ContinuityPersistence, "recover_pending", side_effect=RuntimeError("interrupted after journal")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.run_core("delegation", signed)
        self.assertEqual(self.run_core("status", {})["status"], "RECOVERY_REQUIRED")
        self.reject(signed, "RECOVERY_REQUIRED")
        self.run_core("resume", {})
        audit = self.run_core("delegation", self.inspect)
        self.assertEqual(audit["total"], 2)
        self.assertEqual(audit["event"]["signatures"], {
            role: proof.replace("\r\n", "\n") for role, proof in signed["signatures"].items()
        })
        self.reject(signed, "DELEGATION_BLOCKED")
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertEqual(len(state["review_decisions"]), 1)
        state["delegation_history"].pop()
        with self.assertRaises(ContinuityError):
            validate_continuity_state(state)


    def test_observed_test_alone_requires_independent_acceptance_and_fresh_inputs(self) -> None:
        from evospec.cli_workflow import record_python_check, verification_context

        self.apply({**self.grant, "permissions": ["accept", "close"]})
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Check the export", "criteria": [
                {"description": "Correct delimiter", "check_kind": "python-unittest", "check_target": "tests.test_csv"},
            ],
        })["feature"]
        self.fid = self.feature["id"]
        start = self.run_core("implement", {"feature_id": self.fid, "phase": "start", "mode": "ALL"})
        scope = {"feature_id": self.fid, "mandate_id": start["feature"]["mandate"]["id"],
                 "task_id": self.feature["tasks"][0]["id"]}
        self.run_core("implement", {**scope, "phase": "begin"})
        tests = self.root / "tests"
        tests.mkdir()
        source = self.root / "export.py"
        source.write_bytes(b"delimiter = ','\n")
        (tests / "test_csv.py").write_bytes(
            b"import unittest, export\nclass Csv(unittest.TestCase):\n"
            b"    def test_format(self):\n        self.assertEqual(export.delimiter, ',')\n"
        )
        self.run_core("implement", {**scope, "phase": "report", "report": "Implemented CSV.", "result": "SUCCEEDED"})
        ids: dict[str, object] = {**scope, "criterion_id": self.feature["criteria"][0]["id"]}
        core = WorkflowService.open(self.root)
        pre, fields = verification_context(core, self.session, self.rev, ids, "test")
        result: dict[str, Any] = record_python_check(core, self.root, self.session, self.rev, ids, pre, fields, lambda: None)
        self.rev = result["revision"]
        self.assertEqual(result["observed_test"]["evidence_status"], "VERIFIED")
        self.reject({**self.decision("accept"), "phase": "apply", "signatures": {}}, "SIGNATURE_REQUIRED")
        self.apply(self.decision("accept"))
        signed = self.signed(self.decision("close"))
        source.write_bytes(b"delimiter = ';'\n")
        self.reject(signed, "DELEGATION_BLOCKED")
        source.write_bytes(b"delimiter = ','\n")
        self.assertEqual(self.run_core("delegation", signed)["status"], "CLOSED")

    def test_new_grant_cannot_turn_an_attested_implementer_into_the_reviewer(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.apply(self.decision("review"))
        self.apply({**self.grant, "actor": self.public["other"], "reviewer": self.public["actor"]})
        self.reject({**self.decision("accept"), "phase": "preview"}, "SELF_REVIEW")

    def test_unavailable_report_target_and_changed_scope_need_new_evidence(self) -> None:
        self.apply(self.grant)
        self.prepare()
        target = self.root / "README.md"
        target.unlink()
        self.run_core("verify", self.report)
        self.reject({**self.decision("review"), "phase": "preview"}, "DELEGATION_BLOCKED")
        target.write_bytes(b"Available now.")
        self.reject({**self.decision("review"), "phase": "preview"}, "REVIEW_EVIDENCE_STALE")
        self.run_core("verify", self.report)
        signed = self.signed(self.decision("review"))
        folder = self.root / "specs" / self.feature["directory"]
        spec = folder / "spec.md"
        spec.write_bytes(spec.read_bytes().replace(b"Export the data", b"Export all data"))
        self.reject(signed, "DOCUMENT_DIVERGED")

    def test_no_wire_write_or_substitute_consent(self) -> None:
        from evospec.agent_protocol import execute

        payload = {"action": "continuity", "operation": "delegation", "expected_revision": self.rev,
                   "session_id": CODEX, "data": self.signed(self.grant)}
        before = (self.root / ".evospec/continuity.json").read_bytes()
        self.assertEqual(json.loads(execute(self.root, json.dumps(payload)))["error"]["code"], "INVALID_REQUEST")
        for key in ("observed_message_id", "source", "agent_relay", "terminal_receipt", "session_id"):
            self.reject({**self.grant, "phase": "apply", key: "trusted"}, "INVALID_REQUEST")
        self.assertEqual((self.root / ".evospec/continuity.json").read_bytes(), before)


    def test_grouped_delegation_then_human_completion_preserves_both_sources(self) -> None:
        from evospec.chat_review import proposal
        from evospec.integrations import project_directory_id

        self.apply({**self.grant, "permissions": ["review"]})
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Shared criterion", "tasks": [
                {"title": "Document header", "criteria": [0]}, {"title": "Document values", "criteria": [0]},
            ],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        second = {**self.scope, "task_id": self.feature["tasks"][1]["id"]}
        self.run_core("implement", {**second, "phase": "begin"})
        self.run_core("implement", {**second, "phase": "report", "result": "SUCCEEDED", "report": "Documented values."})
        self.run_core("verify", {**self.report, **second, "report": "Example values are included."})
        event = self.apply(self.decision("review"))["receipt"]
        self.assertEqual(len(event["statement"]["review_refs"]), 2)
        self.apply(self.revoke)
        feature = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        preview = proposal(self.root, project_directory_id(self.root), self.session, self.rev, feature, "close")
        result = WorkflowService.open(self.root).continuity(
            "complete", self.rev, self.session, {"feature_id": self.fid, "scope": "close"},
            agent_relay=str(preview["proposal_id"]),
        )
        self.assertEqual(result["revision"], self.rev + 1)
        ledger = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertTrue(ledger["closures"][0]["observed_message_id"].startswith("agent-relay:"))
        self.assertEqual({row["verdict_message_id"] for row in ledger["review_decisions"]}, {"delegated:" + event["id"]})
        self.assertEqual(len(ledger["delegation_history"]), 3)
