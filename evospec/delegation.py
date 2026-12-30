"""Project-scoped delegation from integration policy, explicit chat or signed authority."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from typing import cast

from . import advisor
from .persistence import ADVISOR
from .delegation_signatures import owner_key, owner_path, public_key, signature_text, signing_text, verify_signature
from .domain import ContinuityError, ContinuityStateData, DelegationEvent, relay_client
from .integrations import approval_mode, integration_policy, project_directory_id

ATTESTATION = (
    "The actor attests to implementing the referenced work. The independent reviewer did not implement it, "
    "examined the current evidence and recommends this action. No unresolved human, participant or product "
    "decision is delegated."
)
CHAT_ATTESTATION = (
    "I independently reviewed this evidence without implementing or reporting the work. "
    "I recommend this action and found no unresolved human, participant or product decision."
)
_CHAT_SCOPE = {"actor": "IMPLEMENTING_SESSIONS", "reviewer": "INDEPENDENT_SESSION", "features": "*", "expires_at": None}
ACTIONS = ("review", "accept", "close")
OWNER_ACTIONS = ("grant", "revoke")
_COMMON = {"schema", "project", "repository_id", "directory_id", "session_id", "basis_revision", "action", "reason"}
_GRANT = {"actor", "reviewer", "permissions", "features", "expires_at"}
_OWNER = {"owner", "previous", "grant_version"}


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ContinuityError("INVALID_REQUEST", detail)


def _reason(reason: object) -> str:
    if not isinstance(reason, str) or not reason.strip() or not reason.isprintable() or len(reason.encode()) > 1024:
        raise ContinuityError("INVALID_REQUEST", "give a visible reason of up to 1024 UTF-8 bytes")
    return reason


def _expiry(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise ContinuityError("INVALID_REQUEST", "expires_at must be a UTC timestamp YYYY-MM-DDTHH:MM:SSZ or null")


def _expired(statement: dict[str, object]) -> bool:
    deadline = _expiry(statement["expires_at"])
    return deadline is not None and datetime.now(timezone.utc) >= deadline


def _distinct(items: object, limit: int) -> list[str]:
    if (type(items) is not list or not 1 <= len(items) <= limit
            or not all(isinstance(item, str) for item in items) or len(set(items)) != len(items)):
        raise ContinuityError("INVALID_REQUEST", f"supply between 1 and {limit} distinct strings")
    return cast(list[str], items)


def _scope(state: ContinuityStateData, statement: dict[str, object]) -> None:
    if statement["schema"] == 2:
        _require(all(statement[k] == v for k, v in _CHAT_SCOPE.items()), "invalid chat delegation scope")
    else:
        _require(len({public_key(statement[k]) for k in ("owner", "actor", "reviewer")}) == 3,
                 "the owner, implementing actor and independent reviewer need distinct keys")
    _require(set(_distinct(statement["permissions"], 3)) <= set(ACTIONS), "grant only review, accept or close")
    features = statement["features"]
    if features != "*":
        _require(all(fid in state["features"] for fid in _distinct(features, 200)), "use exact project Feature IDs or *")
    _ = _expiry(statement["expires_at"])


def _directory(root: Path) -> str:
    return sha256(str(project_directory_id(root)).encode()).hexdigest()


def _head(state: ContinuityStateData) -> DelegationEvent | None:
    return next((event for event in reversed(state.get("delegation_history", []))
                 if event["source"] != "DELEGATED"), None)


def check_chat_owner(repository_id: str) -> None:
    # Never silently downgrade a provisioned project, even if the anchor is malformed.
    try:
        owner_path(repository_id).lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise ContinuityError("OWNER_KEY_REQUIRED", "cannot determine project signing policy") from error
    raise ContinuityError("OWNER_KEY_REQUIRED", "this project requires signed delegation")


def _check_anchor(root: Path, statement: dict[str, object]) -> None:
    if statement["project"] != str(root) or statement["directory_id"] != _directory(root):
        raise ContinuityError("DELEGATION_PROJECT_CHANGED", "the physical project directory changed")
    if statement["schema"] == 2:
        check_chat_owner(str(statement["repository_id"]))
    elif statement["owner"] != owner_key(root, str(statement["repository_id"])):
        raise ContinuityError("OWNER_KEY_CHANGED", "the project owner key changed")


def grant_status(root: Path, state: ContinuityStateData, feature_id: object = None) -> dict[str, object]:
    head = _head(state)
    summary: dict[str, object] = {"project": str(root), "state": "HUMAN_ONLY"}
    mode, origin, policy, source = integration_policy(root)
    if origin != "unregistered":
        summary.update(approval=mode, approval_source=origin, review_policy=policy, review_policy_source=source)
    if head is None:
        if mode == "auto":
            try:
                check_chat_owner(state["repository_id"])
            except ContinuityError as error:
                return {**summary, "state": "BLOCKED", "reason": error.code}
            return {**summary, "state": "AUTO_AVAILABLE", "permissions": list(ACTIONS)}
        return summary
    statement = head["statement"]
    summary.update(grant_version=statement["grant_version"], event_id=head["id"], authorization=head["source"])
    if statement["action"] == "revoke":
        return {**summary, "state": "REVOKED"}
    summary.update({k: statement[k] for k in _GRANT})
    if head["source"] != "OWNER_SIGNED" and mode == "auto":
        summary.update(grant_reviewer=statement["reviewer"], reviewer=policy, decision_transport="inline-json-v1")
    summary["grant_id"] = head["id"]
    # Legacy workflows retain their explicit grants until the user chooses a policy.
    if mode == "manual" and (origin not in ("legacy", "unregistered") or head["source"] == "INTEGRATION_AUTO"):
        return {**summary, "state": "HUMAN_ONLY"}
    if _expired(statement):
        return {**summary, "state": "EXPIRED"}
    try:
        _check_anchor(root, statement)
    except ContinuityError as error:
        return {**summary, "state": "BLOCKED", "reason": error.code}
    if feature_id and statement["features"] != "*" and feature_id not in cast(list[str], statement["features"]):
        return {**summary, "state": "OUT_OF_SCOPE"}
    return {**summary, "state": "ACTIVE"}


def inspect_history(root: Path, state: ContinuityStateData, data: dict[str, object]) -> dict[str, object]:
    _require(set(data) <= {"phase", "offset", "feature_id"}, "inspect accepts an optional Feature ID and offset")
    fid = data.get("feature_id")
    if "feature_id" in data:
        _require(isinstance(fid, str) and fid in state["features"], "inspect an exact Feature ID")
    history = state.get("delegation_history", [])
    offset = data.get("offset", 0)
    if type(offset) is not int or not 0 <= offset <= len(history):
        raise ContinuityError("INVALID_REQUEST", "invalid delegation history offset")
    return {
        "mode": "COMPOSED", "revision": state["revision"], "delegation": grant_status(root, state, fid),
        "owner_key_path": str(owner_path(state["repository_id"])), "total": len(history),
        "event": history[-1-offset] if offset < len(history) else None,
        "next_offset": offset + 1 if offset + 1 < len(history) else None,
    }


def common(root: Path, state: ContinuityStateData, session: str, data: dict[str, object]) -> dict[str, object]:
    if relay_client(session) is None:
        raise ContinuityError("INVALID_SESSION", "use a registered Codex or OpenCode client for delegation")
    return {
        "schema": 1, "project": str(root), "repository_id": state["repository_id"], "directory_id": _directory(root),
        "session_id": session, "basis_revision": state["revision"], "action": data["action"], "reason": _reason(data.get("reason")),
    }


def automatic_grant(root: Path, state: ContinuityStateData, session: str) -> DelegationEvent:
    """Record policy enrollment independently of chat confirmation, once per project."""
    if _head(state) or approval_mode(root)[0] != "auto":
        raise ContinuityError("DELEGATION_REQUIRED", "automatic enrollment requires auto mode and no previous grant")
    check_chat_owner(state["repository_id"])
    fields: dict[str, object] = {"action": "grant", "reason": "Automatic delegation from the integration policy."}
    statement: dict[str, object] = {
        **common(root, state, session, fields), "schema": 2, "owner": "INTEGRATION_AUTO",
        "previous": None, "grant_version": state["revision"] + 1, **_CHAT_SCOPE, "permissions": list(ACTIONS),
    }
    return {"source": "INTEGRATION_AUTO", "id": identifier(statement), "revision": state["revision"] + 1,
            "statement": statement, "signatures": {}}


def chat_statement(
    root: Path, state: ContinuityStateData, session: str, data: dict[str, object],
) -> dict[str, object]:
    """One explicit relay changes the project policy. No owner proof comes from --data."""
    scope = data.get("scope")
    if set(data) != {"phase", "scope"} or not isinstance(scope, str):
        raise ContinuityError("INVALID_REQUEST", "supply a single chat delegation scope")
    head = _head(state)
    if head and head["source"] == "OWNER_SIGNED":
        raise ContinuityError("OWNER_KEY_REQUIRED", "signed project history requires owner signatures")
    check_chat_owner(state["repository_id"])
    revoke = scope == "revoke"
    if revoke and (not head or head["statement"]["action"] != "grant"):
        raise ContinuityError("DELEGATION_REQUIRED", "there is no grant to revoke")
    fields = {"action": "revoke" if revoke else "grant", "reason": "Explicit project delegation decision in chat."}
    statement: dict[str, object] = {
        **common(root, state, session, dict(fields)), "schema": 2, "owner": "AGENT_RELAYED",
        "previous": head["id"] if head else None, "grant_version": state["revision"] + 1,
    }
    if not revoke:
        statement.update(**_CHAT_SCOPE, permissions=scope.split(","))
        _scope(state, statement)
    return statement


def owner_statement(
    root: Path, state: ContinuityStateData, session: str, data: dict[str, object],
) -> dict[str, object]:
    action = data.get("action")
    fields = {"phase", "action", "reason"} | (_GRANT if action == "grant" else set())
    if data.get("phase") == "apply":
        fields.add("signatures")
    _require(action in OWNER_ACTIONS and set(data) == fields, "supply the exact owner request fields")
    head = _head(state)
    if action == "revoke" and (not head or head["statement"]["action"] != "grant"):
        raise ContinuityError("DELEGATION_REQUIRED", "there is no grant to revoke")
    statement = {
        **common(root, state, session, data), "owner": owner_key(root, state["repository_id"]),
        "previous": head["id"] if head else None, "grant_version": state["revision"] + 1,
    }
    if action == "grant":
        statement.update({k: data[k] for k in _GRANT})
        _scope(state, statement)
        if _expired(statement):
            raise ContinuityError("DELEGATION_EXPIRED", "grant expiry must be in the future")
    return statement


def guard_owner(root: Path, statement: dict[str, object]) -> None:
    _check_anchor(root, statement)
    if statement["schema"] == 2 and statement["owner"] == "INTEGRATION_AUTO" and approval_mode(root)[0] != "auto":
        raise ContinuityError("DELEGATION_REQUIRED", "automatic approval was disabled before commit")
    if statement["action"] == "grant" and _expired(statement):
        raise ContinuityError("DELEGATION_EXPIRED", "the grant expired before publication")


def identifier(statement: dict[str, object]) -> str:
    return sha256(signing_text(statement).encode("ascii")).hexdigest()


def _roles(statement: dict[str, object]) -> tuple[str, ...]:
    return ("owner",) if statement["action"] in OWNER_ACTIONS else ("actor", "reviewer")


def preview(statement: dict[str, object]) -> dict[str, object]:
    if statement["schema"] == 2:
        return {
            "mode": "COMPOSED", "revision": statement["basis_revision"], "statement": statement,
            "proposal_id": identifier(statement),
            "trust": "The client relays owner consent and assigns an independent reviewer. "
                     "Core checks distinct sessions but cannot authenticate people.",
        }
    return {
        "mode": "COMPOSED", "revision": statement["basis_revision"], "statement": statement,
        "signing_text": signing_text(statement), "proposal_id": identifier(statement),
        "namespaces": {role: f"evospec-{role}-v1" for role in _roles(statement)},
    }


def chat_event(statement: dict[str, object], proposal_id: object) -> DelegationEvent:
    receipt_id = identifier(statement)
    expected = cast(dict[str, str], statement["advisor"])["proposal_id"] if "advisor" in statement else receipt_id
    if statement["schema"] != 2 or not isinstance(proposal_id, str) or proposal_id != expected:
        raise ContinuityError("STALE_PROPOSAL", "require the exact current chat proposal")
    return {
        "id": receipt_id, "revision": cast(int, statement["basis_revision"]) + 1,
        "source": "AGENT_RELAYED" if statement["action"] in OWNER_ACTIONS else "DELEGATED",
        "statement": statement, "signatures": {},
    }


def signed_event(statement: dict[str, object], signatures: object) -> DelegationEvent:
    roles = _roles(statement)
    if type(signatures) is not dict or set(signatures) != set(roles):
        raise ContinuityError("SIGNATURE_REQUIRED", "require signatures from " + " and ".join(roles))
    proofs = {role: verify_signature(role, public_key(statement[role]), statement, signatures[role]) for role in roles}
    return {
        "id": identifier({"statement": statement, "signatures": proofs}),
        "revision": cast(int, statement["basis_revision"]) + 1,
        "source": "OWNER_SIGNED" if statement["action"] in OWNER_ACTIONS else "DELEGATED",
        "statement": statement, "signatures": proofs,
    }


def validate_history(state: ContinuityStateData) -> None:
    """Validate the append-only history offline. Live requests also check project trust."""
    history = state.get("delegation_history", [])
    _require(type(history) is list and ("delegation_history" not in state or bool(history)), "invalid delegation history")
    head: DelegationEvent | None = None
    links: dict[str, list[dict[str, object]]] = {}
    for group in (state.get("review_decisions", []), state.get("acceptances", []), state["closures"]):
        for row in group:
            record = cast(dict[str, object], cast(object, row))
            message = record.get("verdict_message_id", record.get("observed_message_id"))
            if isinstance(message, str) and message.startswith("delegated:"):
                links.setdefault(message, []).append(record)
    last = 0
    for event in history:
        _require(type(event) is dict and set(event) == set(DelegationEvent.__annotations__), "invalid delegation event")
        s = event["statement"]
        revision = event["revision"]
        _require(type(s) is dict and _COMMON <= s.keys() and type(s["schema"]) is int and s["schema"] in (1, 2)
                 and type(revision) is int and last < revision <= state["revision"]
                 and type(s["basis_revision"]) is int and s["basis_revision"] == revision - 1
                 and relay_client(s["session_id"]) is not None and s["repository_id"] == state["repository_id"]
                 and isinstance(s["project"], str) and sha256(s["project"].encode()).hexdigest()[:16] == state["repository_id"]
                 and isinstance(s["directory_id"], str) and bool(re.fullmatch("[a-f0-9]{64}", s["directory_id"])),
                 "invalid delegation project, client or revision")
        _ = _reason(s["reason"])
        chat = s["schema"] == 2
        if s["action"] in OWNER_ACTIONS:
            fields = _COMMON | _OWNER | (_GRANT if s["action"] == "grant" else set())
            automatic = event["source"] == "INTEGRATION_AUTO"
            if automatic:
                _require(chat and head is None and s["action"] == "grant" and s["permissions"] == list(ACTIONS)
                         and s["features"] == "*" and s["expires_at"] is None, "invalid automatic enrollment")
            expected_source = "INTEGRATION_AUTO" if automatic else "AGENT_RELAYED" if chat else "OWNER_SIGNED"
            _require(event["source"] == expected_source and set(s) == fields
                     and type(s["grant_version"]) is int and s["grant_version"] == revision
                     and s["previous"] == (head["id"] if head else None), "invalid grant succession")
            if chat:
                _require(s["owner"] == event["source"] and (head is None or head["source"] != "OWNER_SIGNED"),
                         "invalid chat owner or signed project downgrade")
            else:
                _ = public_key(s["owner"])
            if s["action"] == "grant":
                _scope(state, s)
            else:
                _require(head is not None and head["statement"]["action"] == "grant", "invalid revocation")
            head = event
        else:
            _validate_decision(state, head, event, links.pop("delegated:" + event["id"], []))
        payload: dict[str, object] = s if chat else {"statement": s, "signatures": event["signatures"]}
        _require(event["id"] == identifier(payload) and type(event["signatures"]) is dict
                 and set(event["signatures"]) == (set() if chat else set(_roles(s))), "invalid delegation proof")
        for signature in event["signatures"].values():
            _require(signature_text(signature) == signature, "invalid signature encoding")
        last = revision
    _require(not links, "orphan delegated decisions")


def active_grant(root: Path, state: ContinuityStateData, action: object, fid: object) -> DelegationEvent:
    head = _head(state)
    status = grant_status(root, state, fid)
    if head is None or status["state"] != "ACTIVE":
        raise ContinuityError("DELEGATION_REQUIRED", "delegation is " + str(status.get("reason", status["state"])))
    grant = head["statement"]
    if action not in cast(list[str], grant["permissions"]):
        raise ContinuityError("DELEGATION_FORBIDDEN", "the grant does not authorize this action")
    if head["source"] == "OWNER_SIGNED":
        _ = verify_signature("owner", public_key(grant["owner"]), grant, head["signatures"]["owner"])
    return head


def guard_grant(root: Path, state: ContinuityStateData, statement: dict[str, object]) -> None:
    head = _head(state)
    if head is None or head["id"] != statement["grant_id"]:
        raise ContinuityError("DELEGATION_REQUIRED", "the grant changed")
    if grant_status(root, state, statement["feature_id"])["state"] != "ACTIVE":
        raise ContinuityError("DELEGATION_REQUIRED", "approval changed before commit")
    guard_owner(root, head["statement"])


def select_reviews(feature: dict[str, object], data: dict[str, object]) -> list[dict[str, object]]:
    pending = cast(list[dict[str, object]], feature["pending_review_decisions"])
    if data["action"] != "review":
        if pending or not feature["reviews_observed"]:
            raise ContinuityError("DELEGATION_BLOCKED", "resolve all criterion reviews first")
        return []
    requested = data["evidence_refs"]
    if requested != "all":
        refs = set(_distinct(requested, 200))
        pending = [row for row in pending if row["evidence_ref"] in refs]
        if len(pending) != len(refs):
            raise ContinuityError("REVIEW_EVIDENCE_STALE", "select only current pending reports")
    if not 1 <= len(pending) <= 200 or any("decision" in row for row in pending):
        raise ContinuityError("DELEGATION_BLOCKED", "select 1 to 200 undecided reports without prior verdicts")
    return pending


_DECISION = {
    "actor", "reviewer", "grant_id", "grant_version", "feature_id", "cycle", "mandate_id",
    "basis_digest", "review_refs", "acceptance_id", "assessment", "attestation", "evidence_refs",
    "implementation_refs", "review_hashes", "evidence_digest",
}


def _digest_text(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def chat_actors(
    state: ContinuityStateData, fid: str, cycle: int, revision: int, reviewer: str,
) -> list[str]:
    """Use actual work records, including replaced attempts and reports before this decision."""
    actors: set[str] = set()
    for attempt in state["attempts"]:
        if (attempt.get("feature_id") == fid and attempt.get("feature_cycle") == cycle
                and attempt.get("started_revision", 0) <= revision):
            actors.add(attempt["session_id"])
            if attempt.get("reported_revision", revision + 1) <= revision:
                actors.add(attempt.get("reported_by_session_id", ""))
    actors.update(check["reported_by_session_id"] for check in state["checks"]
                  if check.get("feature_id") == fid and check.get("feature_cycle") == cycle
                  and check["recorded_revision"] <= revision)
    if not actors or any(relay_client(actor) is None for actor in actors):
        raise ContinuityError("HUMAN_REQUIRED", "cannot attribute the work to registered client sessions")
    if reviewer in actors:
        raise ContinuityError("SELF_REVIEW", "an independent reviewer must use their own session")
    return sorted(actors)


def _validate_decision(
    state: ContinuityStateData, head: DelegationEvent | None, event: DelegationEvent,
    records: list[dict[str, object]],
) -> None:
    s = event["statement"]
    if head is None or head["statement"]["action"] != "grant":
        raise ContinuityError("INVALID_REQUEST", "missing active grant")
    grant = head["statement"]
    assisted = "advisor" in s
    fields = _COMMON | _DECISION | ({"advisor"} if assisted else set())
    _require(event["source"] == "DELEGATED" and set(s) == fields and (not assisted or grant["schema"] == 2)
             and s["action"] in cast(list[str], grant["permissions"]) and s["grant_id"] == head["id"]
             and type(s["grant_version"]) is int and s["grant_version"] == grant["grant_version"]
             and all(s[k] == grant[k] for k in ("schema", "directory_id", "project"))
             and s["assessment"] == "FAVORABLE"
             and _digest_text(s["basis_digest"]) and _digest_text(s["evidence_digest"]), "invalid delegated scope")
    fid = s["feature_id"]
    cycle = s["cycle"]
    _require(isinstance(fid, str) and fid in state["features"] and type(cycle) is int
             and 1 <= cycle <= state["features"][fid]["cycle"]
             and (grant["features"] == "*" or fid in cast(list[str], grant["features"])), "wrong Feature or cycle")
    if grant["schema"] == 2:
        if assisted:
            original = {**s, "reviewer": ADVISOR}
            proof = original.pop("advisor")
            _require(advisor.valid(proof, str(s["session_id"]), identifier(original), s["reviewer"]),
                     "invalid advisor proof")
        else:
            _require(s["reviewer"] == s["session_id"], "invalid session reviewer")
        actors = chat_actors(state, cast(str, fid), cast(int, cycle), event["revision"] - 1, str(s["reviewer"]))
        _require(s["actor"] == actors and s["attestation"] == CHAT_ATTESTATION,
                 "invalid independent session review")
    else:
        _require(s["actor"] == grant["actor"] and s["reviewer"] == grant["reviewer"]
                 and s["attestation"] == ATTESTATION, "invalid signed identities")
    refs = set(_distinct(s["evidence_refs"], 200000))
    implementations = set(_distinct(s["implementation_refs"], 1000))
    checks = {c["evidence_ref"]: c for c in state["checks"] if "evidence_ref" in c and c["evidence_ref"] in refs}
    _require(set(checks) == refs and all(
        c.get("feature_id") == fid and c.get("feature_cycle") == cycle
        and c["recorded_revision"] < event["revision"] and c.get("evidence_status") in ("REPORTED", "VERIFIED")
        for c in checks.values()
    ) and implementations == {
        a["evidence_ref"] for a in state["attempts"] if a.get("evidence_ref") in implementations
        and a.get("feature_id") == fid and a.get("feature_cycle") == cycle
        and a.get("reported_revision", event["revision"]) < event["revision"]
    }, "invalid delegated evidence")
    hashes = s["review_hashes"]
    _require(type(hashes) is dict and all(
        isinstance(ref, str) and ref in checks and checks[ref]["check_kind"] == "review" and _digest_text(digest)
        and checks[ref].get("review_sha256", digest) == digest for ref, digest in hashes.items()
    ), "invalid reviewed artifacts")
    _require(bool(records) and all(
        r["feature_id"] == fid and r.get("feature_cycle", r.get("cycle")) == cycle
        and r["session_id"] == s["session_id"] and r["revision"] == event["revision"]
        and r["mandate_id"] == s["mandate_id"] and r.get("reason", s["reason"]) == s["reason"]
        for r in records
    ), "delegation receipt does not identify its exact decisions")
    if s["action"] == "review":
        selected = _distinct(s["review_refs"], 200)
        _require(s["acceptance_id"] is None and selected == [r["evidence_ref"] for r in records]
                 and all(r["decision"] == "ACCEPTED" for r in records)
                 and set(selected) <= set(cast(dict[str, str], hashes)), "invalid delegated verdicts")
    elif s["action"] == "accept":
        _require(s["review_refs"] == [] and s["acceptance_id"] is None and len(records) == 1
                 and "tasks" in records[0], "invalid delegated acceptance")
    else:
        _require(s["action"] == "close" and s["review_refs"] == [] and len(records) == 1
                 and records[0]["acceptance_id"] == s["acceptance_id"], "invalid delegated closure")


def mutation(state: ContinuityStateData, event: DelegationEvent) -> tuple[str, dict[str, object]]:
    """Derive one lifecycle transition. A grant can never select an arbitrary Core command."""
    s = event["statement"]
    fields = {"feature_id": s["feature_id"], "mandate_id": s["mandate_id"]}
    if s["action"] == "review":
        checks = {item["evidence_ref"]: item for item in state["checks"] if "evidence_ref" in item}
        return "review_decision", {
            **fields, "basis_digest": s["basis_digest"],
            "decisions": [{"criterion_id": checks[ref]["criterion_id"], "evidence_ref": ref,
                           "decision": "ACCEPTED", "reason": s["reason"]} for ref in cast(list[str], s["review_refs"])],
        }
    if s["action"] == "accept":
        return "accept", {**fields, "reason": s["reason"]}
    if s["action"] == "close":
        return "close", {**fields, "acceptance_id": s["acceptance_id"]}
    raise ContinuityError("DELEGATION_FORBIDDEN", "unsupported delegated action")
