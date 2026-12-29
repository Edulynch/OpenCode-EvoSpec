"""Composed continuity records and their shared repository path value."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Literal, NewType, NoReturn, NotRequired, TypedDict, TypeGuard, cast


RepositoryPathValue = NewType("RepositoryPathValue", str)


class DomainError(Exception):
    """Raised when a conceptual record violates a domain invariant."""


@dataclass(frozen=True, slots=True)
class RepositoryPath:
    value: RepositoryPathValue

    def __init__(self, value: str) -> None:
        path = PurePosixPath(value)
        if (
            not value
            or value != path.as_posix()
            or (value != "." and (path.is_absolute() or ":" in value or any(part in ("", ".", "..") for part in path.parts)))
            or "\\" in value
            or value.startswith("//")
        ):
            raise DomainError("repository reference must be a canonical nonescaping POSIX-relative path")
        object.__setattr__(self, "value", RepositoryPathValue(value))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class DiscoveryEvidence:
    path: RepositoryPath
    kind: str
    strength: str
    fingerprint: str
    source_relationship: str


class ContinuityError(DomainError):
    """Stable failure for the opt-in document-backed continuity mode."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(detail)

_CONTINUITY_FIELDS = frozenset((
    "schema", "mode", "repository_id", "revision", "features",
    "default_feature_id", "session_features", "task_states", "attempts",
    "execution", "checks", "closures", "reopens", "paused_features",
    "pause_reasons", "detours", "documents", "ids", "pending",
))
_CONTINUITY_SEMANTIC_FIELDS = _CONTINUITY_FIELDS | frozenset(("semantic_digests",))
_CONTINUITY_IDENTITY_FIELDS = _CONTINUITY_SEMANTIC_FIELDS | frozenset(("identity_metadata",))
_CONTINUITY_OPTIONAL_FIELDS = frozenset((
    "mandate", "mandates", "mandate_history", "task_events",
    "review_decisions", "acceptances", "decision_admissions", "working_notes", "approval_policies", "delegation_history",
))
_CONTINUITY_ID = re.compile(r"^[FSTCD]-[0-9a-f]{32}$")
_CONTINUITY_DIR = re.compile(r"^[0-9]{3,}-[a-z0-9]+(?:-[a-z0-9]+)*$")
PROJECT_DECISIONS_PATH = "specs/decisions.md"
PROJECT_CONSTITUTION_PATH = "specs/constitution.md"
PROJECT_ADOPTION_PATH = "specs/adoption-history.json"
PROJECT_STACK_PATH = "specs/stack.md"
_CONTINUITY_DOC = re.compile(
    r"^(?:specs/(?:README|decisions|constitution)\.md|specs/adoption-history\.json|specs/[0-9]{3,}-[a-z0-9]+(?:-[a-z0-9]+)*/"
    r"(?:spec|plan|tasks|decisions)\.md)$"
)


class Discontinuation(TypedDict):
    feature_id: str
    cycle: int
    outcome: str
    reason: str
    revision: int
    basis_digest: str
    session_id: str
    source: str
    message_id: str


class ContinuityFeatureIndex(TypedDict):
    directory: str
    status: Literal["OPEN", "CLOSED", "CANCELED", "NO_GO"]
    discontinuation: NotRequired[Discontinuation]
    cycle: int


class ContinuityCriterionDocument(TypedDict):
    id: str
    description: str
    check_kind: str
    check_target: str


UNBOUND_CHECK = "unbound"


CONTINUITY_CHECK_METHODS = frozenset((
    "python-unittest", "node-test", "artifact-present",
    "build", "integration", "functional", "observed-shell", "review",
))


def continuity_check_descriptor_valid(method: object, descriptor: object) -> bool:
    """Validate a fixed test descriptor, exact artifact path, or descriptive method."""
    if type(method) is not str or type(descriptor) is not str or not descriptor:
        return False
    try:
        descriptor_size = len(descriptor.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    if method == "python-unittest":
        return re.fullmatch(r"tests(?:\.[A-Za-z_][A-Za-z0-9_]*)+", descriptor) is not None
    if method == "node-test":
        return re.fullmatch(
            r"tests/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.test\.mjs",
            descriptor,
        ) is not None
    if method == "artifact-present":
        parts = descriptor.split("/")
        return (
            descriptor_size <= 512
            and "\\" not in descriptor
            and ":" not in descriptor
            and not descriptor.startswith("/")
            and unicodedata.normalize("NFC", descriptor) == descriptor
            and all(part not in ("", ".", "..") for part in parts)
            and parts[0].casefold() not in (".git", ".evospec")
            and not any(ord(char) < 32 for char in descriptor)
        )
    return (
        method in ("build", "integration", "functional", "observed-shell", "review")
        and bool(descriptor.strip())
        and descriptor_size <= 512
        and not any(ord(char) < 32 for char in descriptor)
    )


class ContinuityIncrementDocument(TypedDict):
    id: str
    title: str
    outcome: str


class ContinuityFeatureDocument(TypedDict):
    id: str
    kind: str
    title: str
    outcome: str
    criteria: list[ContinuityCriterionDocument]
    increments: list[ContinuityIncrementDocument]


class ContinuityPlanDocument(TypedDict):
    feature_id: str
    plan: str


class ContinuityTaskDocument(TypedDict):
    id: str
    title: str
    description: str
    increment_id: str | None
    criteria_ids: list[str]
    depends_on: list[str]


class ContinuityDecisionDocument(TypedDict):
    id: str
    question: str
    decision: str


ToolDecisionSource = Literal["OPENCODE_TOOL_PERMISSION", "CODEX_MCP_ELICITATION", "AGENT_RELAYED", "INTEGRATION_AUTO"]
TOOL_DECISION_SOURCES = ("OPENCODE_TOOL_PERMISSION", "CODEX_MCP_ELICITATION", "AGENT_RELAYED", "INTEGRATION_AUTO")


# Read compatibility only. Direct history must never become a tool authorization source.
DirectHistorySource = Literal["CODEX_DIRECT_WINDOWS_HELLO", "CODEX_DIRECT_LOCAL_CONFIRMATION"]
_DIRECT_REQUEST_PREFIXES = {
    "CODEX_DIRECT_WINDOWS_HELLO": "codex-direct-hello:",
    "CODEX_DIRECT_LOCAL_CONFIRMATION": "codex-direct-local:",
}
_CODEX_SESSION = re.compile(r"codex:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def terminal_identity(session: object, message: object, action: str) -> bool:
    """A local terminal confirmation is neither a chat message nor a Codex form."""
    return (
        isinstance(session, str) and isinstance(message, str)
        and re.fullmatch(r"terminal:[0-9a-f]{32}", session) is not None
        and re.fullmatch(re.escape(session + ":" + action + ":") + r"[0-9a-f]{32}", message) is not None
    )


def relay_client(session: object) -> str | None:
    """Client attribution for a relayed decision, not authentication of a person."""
    if isinstance(session, str):
        if _CODEX_SESSION.fullmatch(session):
            return "codex"
        if re.fullmatch(r"cli:opencode:[0-9a-f]{32}", session):
            return "opencode"
    return None


def _chat_identity(source: object, session: object, message: object, action: str) -> bool:
    client = relay_client(session)
    return (client is not None and source in ("AGENT_RELAYED", "INTEGRATION_AUTO")
            and isinstance(message, str)
            and re.fullmatch(f"chat:{source}:{client}:{action}:[0-9a-f]{{64}}", message) is not None)


def _valid_relay(session: object, message: object, action: str) -> bool:
    client = relay_client(session)
    return (client is not None and isinstance(message, str)
            and re.fullmatch(f"agent-relay:{client}:{action}:[0-9a-f]{{64}}", message) is not None)


def _grouped_verdict(session: object, message: object) -> str | None:
    """Only recognized, correctly bound receipts may cover multiple decisions."""
    if not isinstance(message, str):
        return None
    if message.startswith("delegated:"):
        if relay_client(session) is None or not re.fullmatch("delegated:[a-f0-9]{64}", message):
            raise ContinuityError("CORRUPT_CONTINUITY", "Invalid delegated verdict")
    elif message.startswith("agent-relay:"):
        if not _valid_relay(session, message, "review_decision"):
            raise ContinuityError("CORRUPT_CONTINUITY", "Invalid agent-relayed review receipt")
    elif message.startswith("terminal:"):
        if not terminal_identity(session, message, "review_decision"):
            raise ContinuityError("CORRUPT_CONTINUITY", "Invalid terminal review receipt")
    elif message.startswith("codex-elicitation:"):
        if not codex_elicitation_identity(session, message):
            raise ContinuityError("CORRUPT_CONTINUITY", "Codex review requires its native thread and form request")
    elif not message.startswith("chat:"):
        return None
    return message


def _valid_completion_origin(session: object, message: object) -> bool:
    if str(message).startswith("agent-relay:"):
        return _valid_relay(session, message, "complete")
    if str(message).startswith("terminal:"):
        return terminal_identity(session, message, "complete")
    if str(message).startswith("codex-elicitation:"):
        return codex_elicitation_identity(session, message)
    return True


def codex_elicitation_identity(session: object, message: object) -> bool:
    """Bind a native form response to a Codex thread, never to a chat message."""
    return (
        isinstance(session, str) and isinstance(message, str)
        and _CODEX_SESSION.fullmatch(session) is not None
        and re.fullmatch(r"codex-elicitation:[0-9a-f]{32}", message) is not None
    )


class ContinuityDecisionAdmission(TypedDict):
    id: str
    feature_id: str | None
    supersedes: str | None
    content_digest: str
    source: (
        Literal["OPENCODE_SESSION_CONTEXT", "OPENCODE_NATIVE_COMMAND", "CALLER_SUPPLIED", "MARKDOWN"]
        | ToolDecisionSource | DirectHistorySource
    )
    message_id: str | None
    session_id: str | None
    revision: int
    kind: NotRequired[Literal["CONSTITUTION"]]
    adoption_digest: NotRequired[str]
    adoption_issuance: NotRequired[str]


class ContinuityConstitution(TypedDict):
    identity: NotRequired[str]
    vision: NotRequired[str]
    purpose: NotRequired[str]
    goals: NotRequired[list[str]]
    principles: list[str]
    invariants: NotRequired[list[str]]
    boundaries: NotRequired[list[str]]
    success_conditions: NotRequired[list[str]]
    technology_stack: NotRequired[list[str]]


CONSTITUTION_TEXT_FIELDS = ("identity", "vision", "purpose")
CONSTITUTION_LIST_FIELDS = ("goals", "principles", "invariants", "boundaries", "success_conditions")
_ADOPTION_CONSTITUTION_FIELDS = {"identity", "purpose", "principles", "invariants", "boundaries", "success_conditions"}
CONSTITUTION_STACK = "technology_stack"


def _constitution_line(text: object, limit: int) -> bool:
    if (
        not isinstance(text, str) or not text or text != text.strip()
        or text.splitlines() != [text] or "<!-- evospec-" in text
        or any(ord(char) < 32 or ord(char) == 127 for char in text)
    ):
        return False
    try:
        return len(text.encode("utf-8")) <= limit
    except UnicodeEncodeError:
        return False


def _constitution_list(value: object) -> bool:
    return (
        type(value) is list and 1 <= len(value) <= 5
        and all(_constitution_line(item, 240) for item in value)
        and len(set(value)) == len(value)
    )


def product_constitution(terms: ContinuityConstitution) -> ContinuityConstitution:
    """Keep legacy Stack terms readable in history, never in current product terms."""
    product = terms.copy()
    _ = product.pop("technology_stack", None)
    return product


def constitution_markdown_terms(value: object, *, publication: bool = False) -> ContinuityConstitution:
    if (
        type(value) is not dict or "principles" not in value
        or not set(value) <= set(CONSTITUTION_TEXT_FIELDS + CONSTITUTION_LIST_FIELDS + (CONSTITUTION_STACK,))
        or not all(_constitution_line(value[key], 240) for key in CONSTITUTION_TEXT_FIELDS if key in value)
        or not all(_constitution_list(value[key]) for key in (*CONSTITUTION_LIST_FIELDS, CONSTITUTION_STACK) if key in value)
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution needs valid concise terms including Principles")
    terms = cast(ContinuityConstitution, cast(object, value))
    # Current Markdown may carry an untouched legacy section alongside new product terms.
    bounded: tuple[object, ...] = (
        (product_constitution(terms), {CONSTITUTION_STACK: terms.get("technology_stack")})
        if publication else (terms,)
    )
    if any(len(json.dumps(section, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 2048 for section in bounded):
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution terms exceed 2 KiB")
    return terms


def constitution_terms(value: object, rationale: object) -> tuple[ContinuityConstitution, str]:
    """Validate historical terms and rationale without changing their representation."""
    if (
        type(value) is not dict or not _ADOPTION_CONSTITUTION_FIELDS <= set(value)
        or set(value) - {*CONSTITUTION_TEXT_FIELDS, *CONSTITUTION_LIST_FIELDS, CONSTITUTION_STACK}
        or not all(_constitution_line(value[key], 240) for key in CONSTITUTION_TEXT_FIELDS if key in value)
        or not all(_constitution_list(value[key]) for key in CONSTITUTION_LIST_FIELDS if key in value)
        or CONSTITUTION_STACK in value and not _constitution_list(value[CONSTITUTION_STACK])
        or not _constitution_line(rationale, 512)
        or len(json.dumps([value, rationale], ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 2048
    ):
        raise ContinuityError("INVALID_REQUEST", "Constitution needs exact, concise single-line terms and rationale (2 KiB total)")
    return cast(ContinuityConstitution, cast(object, value)), cast(str, rationale)


class ContinuityTaskState(TypedDict):
    attempts: int


class ContinuityMandateReference(TypedDict):
    id: str
    digest: str


class ContinuityMandateTaskReference(TypedDict):
    id: str
    digest: str


class ContinuityMandate(TypedDict):
    id: str
    feature_id: str
    mode: str
    criteria: list[ContinuityMandateReference]
    increments: list[ContinuityMandateReference]
    source_revision: int
    recorded_revision: int
    session_id: str
    close_feature: bool
    outcome_digest: NotRequired[str]
    task_ids: NotRequired[list[str]]
    increment_ids: NotRequired[list[str]]
    task_scope: NotRequired[list[ContinuityMandateTaskReference]]


def _continuity_mandate_evidence_in_window(
    started_revision: int, reported_revision: int, source_recorded_revision: int, successor_source_revision: int,
) -> bool:
    # The successor reads the last revision of the old mandate and replaces it at the next one.
    return source_recorded_revision < started_revision <= reported_revision <= successor_source_revision


class ContinuityTaskEvent(TypedDict):
    task_id: str
    event: str
    reason: str
    evidence_ref: str
    session_id: str
    recorded_revision: int
    attempt_count: int


class ContinuityAttempt(TypedDict):
    task_id: str
    attempt: int
    status: str
    session_id: str
    checkpoint: str
    result: str | None
    result_status: str | None
    evidence_ref: str | None
    mandate_id: NotRequired[str]
    feature_id: NotRequired[str]
    feature_cycle: NotRequired[int]
    task_digest: NotRequired[str]
    started_revision: NotRequired[int]
    reported_revision: NotRequired[int]
    reported_by_session_id: NotRequired[str]
    reported_input_scope: NotRequired[ContinuityInputScope]
    observation_start_ms: NotRequired[int]
    observation_end_ms: NotRequired[int]
    observation_criteria: NotRequired[dict[str, str]]


class ContinuityExecution(TypedDict):
    task_id: str
    attempt: int
    session_id: str
    status: str


# Wire identity retained only for validation of immutable historical records.
CONTINUITY_INPUT_POLICY_ID = "continuity-root-input-v1"
CONTINUITY_INPUT_POLICY_DIGEST = "980f0a3c597c41231732410cf6224a4e5d6f0deddf7390e28db06e648bea7e89"


class ContinuityInputScope(TypedDict):
    policy_id: str
    policy_digest: str
    fingerprint: str


def continuity_attempt_success_attributed(attempt: Mapping[str, object]) -> bool:
    session = attempt.get("session_id")
    reporter = attempt.get("reported_by_session_id")
    reference = attempt.get("evidence_ref")
    if not all(isinstance(value, str) and value.strip() for value in (session, reporter, reference)):
        return False
    if attempt.get("status") == "RECONCILED_COMPLETE":
        return attempt.get("result_status") == "COMPLETE"
    return (
        attempt.get("status") == "REPORTED" and attempt.get("result_status") == "SUCCEEDED"
        and reporter == session
        and reference == f"session:{session}:task:{attempt.get('task_id')}:attempt:{attempt.get('attempt')}"
    )


class ContinuityShellObservation(TypedDict):
    session_id: str
    message_id: str
    call_id: str
    started_ms: int
    completed_ms: int
    attempt: int
    prepared_revision: NotRequired[int]


def continuity_shell_observation_valid(value: object) -> TypeGuard[ContinuityShellObservation]:
    return (
        type(value) is dict
        and set(value) - {"prepared_revision"} == {"session_id", "message_id", "call_id", "started_ms", "completed_ms", "attempt"}
        and all(isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", item) is not None
                for item in (value["session_id"], value["message_id"], value["call_id"]))
        and type(value["started_ms"]) is int and type(value["completed_ms"]) is int
        and 0 < value["started_ms"] <= value["completed_ms"] < 2**53
        and type(value["attempt"]) is int and value["attempt"] > 0
        and ("prepared_revision" not in value or type(value["prepared_revision"]) is int and value["prepared_revision"] > 0)
    )


# Keep the existing attempt field on disk so Direct receipts retain their exact shape.
PYTHON_OBSERVERS = ("CODEX_DIRECT_OBSERVED", "CLI_PYTHON_OBSERVED")
PYTHON_INPUTS = ":python-unittest:v1"


class ContinuityCheck(TypedDict):
    direct_attempt: NotRequired[int]
    python_inputs_sha256: NotRequired[str]
    criterion_id: str
    criterion_digest: str
    check_kind: str
    check_target: str
    reported_by_session_id: str
    task_id: str | None
    recorded_revision: int
    exit_code: NotRequired[int]
    output_sha256: NotRequired[str]
    observed_input_scope: NotRequired[ContinuityInputScope]
    task_digest: NotRequired[str]
    mandate_id: NotRequired[str]
    feature_id: NotRequired[str]
    feature_cycle: NotRequired[int]
    purpose: NotRequired[str]
    evidence_status: NotRequired[str]
    source: NotRequired[str]
    evidence_ref: NotRequired[str]
    input_snapshot_before: NotRequired[ContinuityInputScope]
    input_snapshot_after: NotRequired[ContinuityInputScope]
    outcome_digest: NotRequired[str]
    increment_digest: NotRequired[str]
    artifact_present: NotRequired[bool]
    artifact_sha256: NotRequired[str]
    review_sha256: NotRequired[str | None]
    report: NotRequired[str]
    shell_observation: NotRequired[ContinuityShellObservation]


class ContinuityCriterionDigest(TypedDict):
    id: str
    digest: str


class ContinuityClosure(TypedDict):
    id: str
    feature_id: str
    cycle: int
    revision: int
    criteria: list[ContinuityCriterionDigest]
    session_id: str
    observed_message_id: NotRequired[str]
    acceptance_id: NotRequired[str]
    basis_revision: NotRequired[int]
    mandate_id: NotRequired[str | None]


class ContinuityReopen(TypedDict):
    feature_id: str
    cycle: int
    previous_closure_id: str
    session_id: str
    reason: NotRequired[str]
    revision: NotRequired[int]
    evolution: NotRequired[Literal[True]]


def continuity_evidence_cycle_floor(history: list[ContinuityReopen], feature_id: str) -> int:
    """Automatic evolution allows compatible evidence; older explicit reopens do not."""
    return max((item["cycle"] for item in history
                if item["feature_id"] == feature_id and not item.get("evolution")), default=1)


class ContinuityReviewDecision(TypedDict):
    id: str
    feature_id: str
    feature_cycle: int
    criterion_id: str
    criterion_digest: str
    evidence_ref: str
    task_id: str
    task_digest: str
    mandate_id: str | None
    decision: str
    reason: str
    revision: int
    session_id: str
    observed_message_id: NotRequired[str]
    tool_message_id: NotRequired[str]
    verdict_message_id: NotRequired[str]


class ContinuityAcceptanceCriterion(TypedDict):
    criterion_id: str
    criterion_digest: str
    evidence_status: str
    check_ref: str
    check_revision: int
    task_id: str
    task_digest: str
    reported_by_session_id: str
    review_decision_id: str | None


class ContinuityAcceptanceTask(TypedDict):
    task_id: str
    task_digest: str
    attempt: int
    attempt_status: str
    evidence_ref: str
    reported_revision: int
    reported_by_session_id: str
    attempt_mandate_id: str | None
    check_refs: list[str]


class ContinuityAcceptanceIncrementTask(TypedDict):
    task_id: str
    task_digest: str


class ContinuityAcceptanceIncrement(TypedDict):
    increment_id: str
    increment_digest: str
    tasks: list[ContinuityAcceptanceIncrementTask]


class ContinuityAcceptance(TypedDict):
    id: str
    feature_id: str
    cycle: int
    basis_revision: int
    revision: int
    session_id: str
    observed_message_id: NotRequired[str]
    reason: str
    mandate_id: str | None
    input_snapshot: NotRequired[ContinuityInputScope]
    outcome_digest: NotRequired[str]
    criteria: list[ContinuityAcceptanceCriterion]
    tasks: list[ContinuityAcceptanceTask]
    increment_coverage: NotRequired[list[ContinuityAcceptanceIncrement]]


class ContinuityDetour(TypedDict):
    id: str
    feature_id: str
    kind: str
    title: str
    return_task_id: str
    result: str | None
    reported_by_session_id: str | None
    created_revision: int
    resolved_revision: int | None


class ContinuityPendingWrite(TypedDict):
    path: str
    before: str | None
    content: str
    sha256: str


class ContinuityPending(TypedDict):
    next_state: dict[str, object]
    writes: list[ContinuityPendingWrite]
    read_set: NotRequired[dict[str, str | None]]


class ContinuityIdentityMetadata(TypedDict):
    feature_id: str
    kind: str
    active: bool
    digest: str


POLICY_MODES = ("STANDARD", "GROUPED", "EXPLICIT")


class ApprovalPolicy(TypedDict):
    version: int
    mode: str
    revision: int
    feature_id: str
    source: str
    session_id: str
    message_id: str


class WorkingNote(TypedDict):
    id: str
    feature_id: str
    question: str
    answer: str
    source: Literal["AGENT_REPORTED"]
    verified: Literal[False]
    revision: int
    supersedes: str | None


def working_note_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


class DelegationEvent(TypedDict):
    id: str
    source: Literal["OWNER_SIGNED", "AGENT_RELAYED", "INTEGRATION_AUTO", "DELEGATED"]
    revision: int
    statement: dict[str, object]
    signatures: dict[str, str]


class ContinuityStateData(TypedDict):
    schema: int
    mode: str
    repository_id: str
    revision: int
    features: dict[str, ContinuityFeatureIndex]
    default_feature_id: str | None
    session_features: dict[str, str]
    task_states: dict[str, ContinuityTaskState]
    attempts: list[ContinuityAttempt]
    execution: ContinuityExecution | None
    checks: list[ContinuityCheck]
    closures: list[ContinuityClosure]
    reopens: list[ContinuityReopen]
    paused_features: list[str]
    pause_reasons: dict[str, str]
    detours: list[ContinuityDetour]
    documents: dict[str, str]
    ids: list[str]
    pending: ContinuityPending | None
    semantic_digests: NotRequired[dict[str, str]]
    identity_metadata: NotRequired[dict[str, ContinuityIdentityMetadata]]
    mandate: NotRequired[ContinuityMandate]
    mandates: NotRequired[dict[str, ContinuityMandate]]
    mandate_history: NotRequired[list[ContinuityMandate]]
    task_events: NotRequired[list[ContinuityTaskEvent]]
    review_decisions: NotRequired[list[ContinuityReviewDecision]]
    acceptances: NotRequired[list[ContinuityAcceptance]]
    decision_admissions: NotRequired[list[ContinuityDecisionAdmission]]
    working_notes: NotRequired[list[WorkingNote]]
    approval_policies: NotRequired[list[ApprovalPolicy]]
    delegation_history: NotRequired[list[DelegationEvent]]


def _validate_working_notes(
    state: dict[str, object], valid_text: Callable[[object, int], bool], invalid: Callable[[str], NoReturn],
) -> None:
    policies = state.get("approval_policies", [])
    if type(policies) is not list or ("approval_policies" in state and not policies):
        invalid("invalid project approval policy history")
    history = cast(list[ApprovalPolicy], policies)
    mode = "STANDARD"
    revision = 0
    messages: set[str] = set()
    for policy in history:
        if (
            type(policy) is not dict or set(policy) != set(ApprovalPolicy.__annotations__)
            or type(policy["version"]) is not int or policy["version"] != 1
            or type(policy["revision"]) is not int
            or not revision < policy["revision"] <= cast(int, state["revision"])
            or policy["mode"] not in POLICY_MODES or policy["mode"] == mode
            or not valid_text(policy["feature_id"], 64)
            or policy["feature_id"] not in cast(dict[str, object], state["features"])
            or not valid_text(policy["session_id"], 256) or not valid_text(policy["message_id"], 256)
            or policy["message_id"] in messages or not (
                _chat_identity(policy["source"], policy["session_id"], policy["message_id"], "policy")
                or policy["source"] == "OPENCODE_NATIVE_COMMAND"
                and policy["message_id"] == f"policy:{policy['feature_id']}:{policy['revision'] - 1}"
                or policy["source"] == "CODEX_MCP_ELICITATION"
                and codex_elicitation_identity(policy["session_id"], policy["message_id"])
            )
        ):
            invalid("invalid project approval policy")
        revision, mode = policy["revision"], policy["mode"]
        messages.add(policy["message_id"])
    notes = state.get("working_notes", [])
    if type(notes) is not list or len(notes) > 1000:
        invalid("invalid working note history")
    heads: dict[tuple[str, str], WorkingNote] = {}
    seen: set[str] = set()
    last = 0
    batch: set[str] = set()
    batch_feature = ""
    for raw in cast(list[object], notes):
        if type(raw) is not dict or set(raw) != set(WorkingNote.__annotations__):
            invalid("invalid working note fields")
        note = cast(WorkingNote, cast(object, raw))
        if (
            not isinstance(note["id"], str) or not re.fullmatch(r"N-[0-9a-f]{32}", note["id"])
            or note["id"] in seen or type(note["revision"]) is not int
            or not 0 < note["revision"] or not last <= note["revision"] <= cast(int, state["revision"])
            or not isinstance(note["feature_id"], str)
            or note["feature_id"] not in cast(dict[str, object], state["features"])
            or note["source"] != "AGENT_REPORTED" or note["verified"] is not False
            or not valid_text(note["question"], 512) or not valid_text(note["answer"], 2048)
        ):
            invalid("invalid working note")
        key = note["feature_id"], working_note_key(note["question"])
        if last != note["revision"]:
            batch.clear()
            batch_feature = note["feature_id"]
            active = next((p for p in reversed(history) if p["revision"] <= note["revision"]), None)
            mode = active["mode"] if active else "STANDARD"
            if mode == "EXPLICIT" or (active and active["revision"] == note["revision"]):
                invalid("working note forbidden at this revision")
        if batch_feature != key[0] or key[1] in batch or len(batch) >= (8 if mode == "GROUPED" else 1):
            invalid("invalid working note batch")
        batch.add(key[1])
        prior = heads.get(key)
        if note["supersedes"] != (prior["id"] if prior else None) or (
            prior and prior["answer"] == note["answer"]
        ):
            invalid("working note must extend the current version")
        last = note["revision"]
        seen.add(note["id"])
        heads[key] = note


def _validate_decision_admissions(
    state: dict[str, object], valid_text: Callable[[object, int], bool],
    invalid: Callable[[str], NoReturn],
) -> None:
    ids = set(cast(list[str], state["ids"]))
    features = cast(dict[str, object], state["features"])
    documents = cast(dict[str, object], state["documents"])
    metadata = cast(dict[str, dict[str, object]], state.get("identity_metadata", {}))
    revision = cast(int, state["revision"])
    known_decisions: dict[str, object] = {}
    constitution_ids: set[str] = set()
    constitution_head: str | None = None
    adoption_digest: str | None = None
    replaced_decisions: set[str] = set()
    agreement_ids: set[tuple[str, str, str]] = set()
    direct_requests: set[str] = set()
    last_decision_revision = 0
    last_decision_source = ""
    for entry in cast(list[object], state.get("decision_admissions", [])):
        if type(entry) is not dict or set(entry) - {"kind", "adoption_digest", "adoption_issuance"} != {
            "id", "feature_id", "supersedes", "content_digest",
            "source", "message_id", "session_id", "revision",
        }:
            invalid("decision admission shape is invalid")
        identity, owner, target = entry["id"], entry["feature_id"], entry["supersedes"]
        if (
            not isinstance(identity, str) or not identity.startswith("D-")
            or identity not in ids or identity in known_decisions
            or (owner is not None and (not isinstance(owner, str) or owner not in features))
            or not isinstance(entry["content_digest"], str)
            or re.fullmatch(r"[0-9a-f]{64}", entry["content_digest"]) is None
            or entry["source"] not in (
                "OPENCODE_SESSION_CONTEXT", "OPENCODE_NATIVE_COMMAND", *TOOL_DECISION_SOURCES,
                *_DIRECT_REQUEST_PREFIXES, "CALLER_SUPPLIED", "MARKDOWN",
            )
            or (
                entry["source"] == "MARKDOWN"
                and (entry.get("kind") != "CONSTITUTION" or entry["message_id"] is not None or entry["session_id"] is not None)
            )
            or (
                entry["source"] != "MARKDOWN"
                and (
                    not valid_text(entry["session_id"], 256)
                    or not valid_text(entry["message_id"], 256)
                    and not (entry["source"] == "CALLER_SUPPLIED" and entry["message_id"] is None)
                )
            )
            or type(entry["revision"]) is not int
            or not 1 <= entry["revision"] <= revision
            or entry["revision"] < last_decision_revision
            or entry["revision"] == last_decision_revision
            and (
                (entry["source"] == "MARKDOWN") == (last_decision_source == "MARKDOWN")
                or entry["source"] in _DIRECT_REQUEST_PREFIXES or last_decision_source in _DIRECT_REQUEST_PREFIXES
            )
        ):
            invalid("decision admission identity or provenance is invalid")
        message, session = entry["message_id"], entry["session_id"]
        if entry["source"] in ("AGENT_RELAYED", "INTEGRATION_AUTO"):
            action = "adopt" if "adoption_digest" in entry else "constitution" if "kind" in entry else "clarify"
            if not _chat_identity(entry["source"], session, message, action):
                invalid("invalid chat decision identity")
        if prefix := _DIRECT_REQUEST_PREFIXES.get(entry["source"]):
            if (
                owner is None or target is not None or entry["revision"] < 2
                or {"kind", "adoption_digest", "adoption_issuance"} & entry.keys()
                or not isinstance(session, str) or _CODEX_SESSION.fullmatch(session) is None
                or not isinstance(message, str) or not message.startswith(prefix)
                or re.fullmatch(r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", message[len(prefix):]) is None
            ):
                invalid("Direct history requires a fresh Feature clarification, Codex thread and matching request")
            request = message[len(prefix):]
            if request in direct_requests:
                invalid("Direct clarification request was consumed more than once")
            direct_requests.add(request)
        if entry["source"] == "CODEX_MCP_ELICITATION" and not codex_elicitation_identity(session, message):
            invalid("Codex decision requires its native thread and form request")
        if entry["source"] != "MARKDOWN" and message is not None:
            if not isinstance(message, str) or not isinstance(session, str):
                invalid("decision admission identity or provenance is invalid")
            agreement_id = (entry["source"], session, message)
            if agreement_id in agreement_ids:
                invalid("decision agreement was consumed more than once")
            agreement_ids.add(agreement_id)
        if target is not None:
            if (
                not isinstance(target, str) or target not in known_decisions
                or known_decisions[target] != owner or target in replaced_decisions
            ):
                invalid("decision supersession must reference a prior active decision in the same scope")
            replaced_decisions.add(target)
        if entry["source"] == "OPENCODE_NATIVE_COMMAND" and (
            entry.get("kind") != "CONSTITUTION"
            or not isinstance(message, str)
            or re.fullmatch(r"native-constitution:[0-9a-f]{64}", message) is None
        ):
            invalid("native Constitution admission has invalid provenance")
        if "kind" in entry:
            if (
                entry["kind"] != "CONSTITUTION" or owner is not None
                or entry["source"] == "CALLER_SUPPLIED" or target != constitution_head
            ):
                invalid("Constitution admissions must form one observed project decision chain")
            constitution_ids.add(identity)
            constitution_head = identity
        elif target in constitution_ids:
            invalid("a generic decision cannot supersede a Constitution")
        if {"adoption_digest", "adoption_issuance"} & entry.keys():
            archive, issuance = entry.get("adoption_digest"), entry.get("adoption_issuance")
            if (
                adoption_digest is not None or entry.get("kind") != "CONSTITUTION"
                or entry["source"] not in ("OPENCODE_SESSION_CONTEXT", *TOOL_DECISION_SOURCES)
                or entry["revision"] != 1 or target is not None
                or not isinstance(archive, str) or re.fullmatch(r"[0-9a-f]{64}", archive) is None
                or (
                    entry["source"] == "OPENCODE_SESSION_CONTEXT"
                    and (not isinstance(issuance, str) or re.fullmatch(r"[0-9a-f]{64}", issuance) is None)
                )
                or (entry["source"] in TOOL_DECISION_SOURCES and "adoption_issuance" in entry)
            ):
                invalid("adoption history requires the first observed Constitution admission")
            adoption_digest = archive
        if owner is None:
            if PROJECT_DECISIONS_PATH not in documents or identity in metadata:
                invalid("project decision has no exclusively project-owned document")
        else:
            record = metadata.get(identity, {})
            if (
                record.get("feature_id") != owner or record.get("active") is not True
                or record.get("digest") != entry["content_digest"]
            ):
                invalid("Feature decision does not match its historical document identity")
        known_decisions[identity] = owner
        last_decision_revision = entry["revision"]
        last_decision_source = entry["source"]
    if (PROJECT_DECISIONS_PATH in documents) != any(
        owner is None for owner in known_decisions.values()
    ):
        invalid("project decision document has no admission history")
    if (PROJECT_CONSTITUTION_PATH in documents) != (constitution_head is not None):
        invalid("Constitution publication does not have an admitted head")
    if documents.get(PROJECT_ADOPTION_PATH) != adoption_digest:
        invalid("adoption history does not match its Constitution admission")


def _validate_continuity_envelope(
    value: object, repository_id: str | None, pending_state: bool, invalid: Callable[[str], NoReturn],
) -> dict[str, object]:
    if type(value) is not dict or (
        frozenset(value) - _CONTINUITY_OPTIONAL_FIELDS
    ) not in (
        _CONTINUITY_FIELDS, _CONTINUITY_SEMANTIC_FIELDS,
        _CONTINUITY_IDENTITY_FIELDS,
    ):
        invalid("continuity state fields are not exact")
    state = cast(dict[str, object], cast(object, value))
    if (
        type(state["schema"]) is not int or state["schema"] != 1
        or state["mode"] != "COMPOSED"
        or not isinstance(state["repository_id"], str)
        or (repository_id is not None and state["repository_id"] != repository_id)
        or type(state["revision"]) is not int or state["revision"] < 0
        or any(type(state[key]) is not dict for key in (
            "features", "session_features", "task_states", "pause_reasons", "documents",
        ))
        or any(type(state[key]) is not list for key in (
            "attempts", "checks", "closures", "reopens", "paused_features", "detours", "ids",
        ))
        or ("task_events" in state and type(state["task_events"]) is not list)
        or ("mandate" in state and type(state["mandate"]) is not dict)
        or ("mandates" in state and type(state["mandates"]) is not dict)
        or ("mandate_history" in state and type(state["mandate_history"]) is not list)
        or ("review_decisions" in state and type(state["review_decisions"]) is not list)
        or ("acceptances" in state and type(state["acceptances"]) is not list)
        or ("decision_admissions" in state and type(state["decision_admissions"]) is not list)
        or (
            "mandate" in state
            and ("mandates" in state or "mandate_history" in state)
        )
        or (state["execution"] is not None and type(state["execution"]) is not dict)
        or (state["pending"] is not None and type(state["pending"]) is not dict)
    ):
        invalid("continuity state values are invalid or belong to another root")
    if pending_state and state["pending"] is not None:
        invalid("journal next state cannot contain another pending transaction")
    return state


def _validate_feature_outcomes(
    features: dict[str, ContinuityFeatureIndex], closure_cycles: dict[tuple[str, int], str],
    reopen_cycles: set[tuple[str, int]], paused_features: list[object], revision: int,
    valid_text: Callable[[object, int], bool], invalid: Callable[[str], NoReturn],
) -> None:
    stop_revisions: set[int] = set()
    for feature_id, entry in features.items():
        cycle = entry["cycle"]
        if "discontinuation" in entry:
            stop = entry["discontinuation"]
            if (
                type(stop) is not dict or set(stop) != set(Discontinuation.__annotations__)
                or stop["feature_id"] != feature_id or stop["outcome"] != entry["status"]
                or type(stop["cycle"]) is not int or stop["cycle"] != cycle
                or type(stop["revision"]) is not int or not 1 < stop["revision"] <= revision
                or stop["revision"] in stop_revisions or (feature_id, cycle) in closure_cycles
                or feature_id in paused_features
                or not valid_text(stop["reason"], 1024) or not valid_text(stop["session_id"], 256)
                or not valid_text(stop["message_id"], 256)
                or not isinstance(stop["basis_digest"], str) or not re.fullmatch(r"[0-9a-f]{64}", stop["basis_digest"])
                or not (
                    stop["outcome"] == "CANCELED"
                    and _chat_identity(stop["source"], stop["session_id"], stop["message_id"], "discontinue")
                    or stop["source"] == "AGENT_RELAYED" and stop["outcome"] == "CANCELED"
                    and _valid_relay(stop["session_id"], stop["message_id"], "discontinue")
                    or stop["source"] == "OPENCODE_NATIVE_COMMAND"
                    and stop["message_id"] == f"discontinue:{feature_id}:{stop['revision'] - 1}"
                    or stop["source"] == "CODEX_MCP_ELICITATION"
                    and codex_elicitation_identity(stop["session_id"], stop["message_id"])
                )
            ):
                invalid("invalid Feature discontinuation")
            stop_revisions.add(stop["revision"])
        if (
            any((feature_id, index) not in closure_cycles for index in range(1, cycle))
            or (
                entry["status"] == "CLOSED"
                and (feature_id, cycle) not in closure_cycles
            )
            or any((feature_id, index) not in reopen_cycles for index in range(2, cycle + 1))
        ):
            invalid("Feature closure and reopen history does not match its current cycle")


def validate_continuity_state(
    value: object, *, repository_id: str | None = None, pending_state: bool = False,
) -> None:
    """Validate the bounded operational index; Feature definitions remain in Markdown."""
    def invalid(detail: str) -> NoReturn:
        raise ContinuityError("CORRUPT_CONTINUITY", detail)

    def valid_text(value: object, maximum: int) -> bool:
        if (
            type(value) is not str or not value.strip()
            or any(ord(char) < 32 and char != "\t" for char in value)
        ):
            return False
        try:
            return len(value.encode("utf-8")) <= maximum
        except UnicodeEncodeError:
            return False

    state = _validate_continuity_envelope(value, repository_id, pending_state, invalid)
    raw_features = cast(dict[object, object], state["features"])
    session_features = cast(dict[str, object], state["session_features"])
    task_states = cast(dict[str, object], state["task_states"])
    attempts = cast(list[object], state["attempts"])
    execution = cast(dict[str, object] | None, state["execution"])
    checks = cast(list[object], state["checks"])
    closures = cast(list[object], state["closures"])
    reopens = cast(list[object], state["reopens"])
    paused_features = cast(list[object], state["paused_features"])
    pause_reasons = cast(dict[str, object], state["pause_reasons"])
    detours = cast(list[object], state["detours"])
    document_map = cast(dict[str, object], state["documents"])
    semantic_map = cast(
        dict[str, object], state.get("semantic_digests", {}),
    )
    identity_metadata = cast(
        dict[str, object], state.get("identity_metadata", {}),
    )
    task_events = cast(list[object], state.get("task_events", []))
    review_decisions = cast(list[object], state.get("review_decisions", []))
    acceptances = cast(list[object], state.get("acceptances", []))
    ids = cast(list[object], state["ids"])
    revision = cast(int, state["revision"])
    pending = cast(dict[str, object] | None, state["pending"])
    if len(raw_features) > 1000:
        invalid("Feature index exceeds its supported bound")
    directories: set[str] = set()
    for feature_id, entry in raw_features.items():
        if (
            not isinstance(feature_id, str) or _CONTINUITY_ID.fullmatch(feature_id) is None
            or feature_id[0] != "F" or type(entry) is not dict
            or set(entry) != {"directory", "status", "cycle"} | (
                {"discontinuation"} if entry.get("status") in ("CANCELED", "NO_GO") else set()
            )
            or not isinstance(entry["directory"], str)
            or _CONTINUITY_DIR.fullmatch(entry["directory"]) is None
            or entry["directory"] in directories
            or entry["status"] not in ("OPEN", "CLOSED", "CANCELED", "NO_GO")
            or type(entry["cycle"]) is not int or entry["cycle"] < 1
        ):
            invalid("Feature index is invalid")
        directories.add(entry["directory"])
    # Every key and record has now passed the Feature index checks above.
    features = cast(dict[str, ContinuityFeatureIndex], state["features"])
    if state["default_feature_id"] is not None and (
        not isinstance(state["default_feature_id"], str)
        or state["default_feature_id"] not in features
    ):
        invalid("worktree default references an unknown Feature")
    if any(
        not isinstance(session, str) or not session or len(session) > 256
        or not isinstance(feature_id, str) or feature_id not in features
        for session, feature_id in session_features.items()
    ):
        invalid("session selection is invalid")
    if any(not isinstance(item, str) for item in paused_features):
        invalid("paused Feature reference is invalid")
    if len(paused_features) > 1 or len(set(paused_features)) != len(paused_features):
        invalid("at most one composed Feature can be paused at a time")
    if any(feature_id not in features for feature_id in paused_features):
        invalid("paused Feature reference is invalid")
    if set(pause_reasons) != set(paused_features) or any(
        not isinstance(feature_id, str) or feature_id not in features
        or not valid_text(reason, 2048)
        for feature_id, reason in pause_reasons.items()
    ):
        invalid("paused Feature reasons do not match operational pause state")

    counters: dict[str, int] = {}
    for task_id, entry in task_states.items():
        if (
            not isinstance(task_id, str) or _CONTINUITY_ID.fullmatch(task_id) is None
            or task_id[0] != "T" or type(entry) is not dict
            or set(entry) != {"attempts"}
            or type(entry["attempts"]) is not int or entry["attempts"] < 0
        ):
            invalid("Task attempt counters are invalid")
        counters[task_id] = 0
    attempt_mandate_ids: set[str] = set()
    for attempt in attempts:
        required_attempt_fields = {
            "task_id", "attempt", "status", "session_id", "checkpoint",
            "result", "result_status", "evidence_ref",
        }
        optional_attempt_fields = {
            "mandate_id", "feature_id", "feature_cycle", "task_digest", "started_revision",
            "reported_revision", "reported_by_session_id", "reported_input_scope",
            "observation_start_ms", "observation_end_ms", "observation_criteria",
        }
        if (
            type(attempt) is not dict
            or not required_attempt_fields <= set(attempt)
            or not set(attempt) <= required_attempt_fields | optional_attempt_fields
            or not isinstance(attempt["task_id"], str)
            or attempt["task_id"] not in counters
            or type(attempt["attempt"]) is not int or attempt["attempt"] < 1
            or attempt["status"] not in (
                "STARTED", "OUTCOME_UNKNOWN", "REPORTED",
                "RECONCILED_COMPLETE", "RECONCILED_INCOMPLETE",
            )
            or not isinstance(attempt["session_id"], str) or not attempt["session_id"]
            or not isinstance(attempt["checkpoint"], str)
            or (attempt["result"] is not None and not isinstance(attempt["result"], str))
            or attempt["result_status"] not in (
                None, "SUCCEEDED", "BLOCKED", "UNKNOWN", "COMPLETE", "INCOMPLETE",
            )
            or (attempt["evidence_ref"] is not None and not isinstance(attempt["evidence_ref"], str))
            or (
                "mandate_id" in attempt
                and (
                    not isinstance(attempt["mandate_id"], str)
                    or re.fullmatch(r"D-[0-9a-f]{32}", attempt["mandate_id"]) is None
                )
            )
            or (
                "feature_id" in attempt
                and (
                    not isinstance(attempt["feature_id"], str)
                    or attempt["feature_id"] not in features
                    or type(attempt.get("feature_cycle")) is not int
                    or not 1 <= cast(int, attempt["feature_cycle"])
                    <= features[attempt["feature_id"]]["cycle"]
                    or not isinstance(attempt.get("task_digest"), str)
                    or re.fullmatch(r"[0-9a-f]{64}", cast(str, attempt.get("task_digest"))) is None
                )
            )
            or (
                any(key in attempt for key in ("feature_cycle", "task_digest"))
                and "feature_id" not in attempt
            )
            or (
                "started_revision" in attempt
                and (
                    type(attempt["started_revision"]) is not int
                    or not 1 <= attempt["started_revision"] <= revision
                )
            )
            or (
                any(key in attempt for key in ("reported_revision", "reported_by_session_id"))
                and (
                    type(attempt.get("reported_revision")) is not int
                    or not 1 <= cast(int, attempt["reported_revision"]) <= revision
                    or not valid_text(attempt.get("reported_by_session_id"), 256)
                    or attempt["status"] not in (
                        "REPORTED", "RECONCILED_COMPLETE", "RECONCILED_INCOMPLETE",
                    )
                )
            )
            or (
                "observation_start_ms" in attempt or "observation_criteria" in attempt
            ) and (
                type(attempt.get("observation_start_ms")) is not int
                or not 0 < cast(int, attempt["observation_start_ms"]) < 2**53
                or not isinstance(criteria := attempt.get("observation_criteria"), dict) or not criteria
                or any(not isinstance(key, str) or not valid_text(digest, 64)
                       or re.fullmatch(r"[0-9a-f]{64}", cast(str, digest)) is None
                       for key, digest in criteria.items())
            )
            or (
                "observation_end_ms" in attempt and (
                    type(attempt["observation_end_ms"]) is not int
                    or "observation_start_ms" not in attempt
                    or type(attempt["observation_start_ms"]) is not int
                    or not attempt["observation_start_ms"] <= attempt["observation_end_ms"] < 2**53
                    or attempt["status"] not in ("REPORTED", "RECONCILED_COMPLETE", "RECONCILED_INCOMPLETE")
                )
            )
            or (
                "reported_input_scope" in attempt
                and (
                    "reported_revision" not in attempt
                    or type(attempt["reported_input_scope"]) is not dict
                    or set(cast(dict[str, object], cast(object, attempt["reported_input_scope"])))
                    != {"policy_id", "policy_digest", "fingerprint"}
                    or cast(dict[str, object], cast(object, attempt["reported_input_scope"])).get("policy_id")
                    != CONTINUITY_INPUT_POLICY_ID
                    or cast(dict[str, object], cast(object, attempt["reported_input_scope"])).get("policy_digest")
                    != CONTINUITY_INPUT_POLICY_DIGEST
                    or not isinstance(
                        cast(dict[str, object], cast(object, attempt["reported_input_scope"])).get("fingerprint"),
                        str,
                    )
                    or re.fullmatch(
                        r"[0-9a-f]{64}",
                        cast(str, cast(dict[str, object], cast(object, attempt["reported_input_scope"])).get("fingerprint")),
                    ) is None
                )
            )
        ):
            invalid("Task attempt history is invalid")
        if "mandate_id" in attempt:
            attempt_mandate_ids.add(cast(str, attempt["mandate_id"]))
        counters[attempt["task_id"]] += 1
        if attempt["attempt"] != counters[attempt["task_id"]]:
            invalid("Task attempt numbering is not contiguous")
    if any(
        cast(ContinuityTaskState, task_states[task_id])["attempts"] != count
        for task_id, count in counters.items()
    ):
        invalid("Task attempt counters disagree with history")

    legacy_check_fields = {
        "criterion_id", "criterion_digest", "check_kind", "check_target",
        "reported_by_session_id", "task_id", "recorded_revision",
    }
    optional_check_fields = {
        "exit_code", "output_sha256", "observed_input_scope", "task_digest",
        "mandate_id", "feature_id", "feature_cycle", "purpose",
        "evidence_status", "source", "evidence_ref", "input_snapshot_before",
        "input_snapshot_after", "artifact_present", "artifact_sha256", "review_sha256", "report", "outcome_digest",
        "increment_digest", "shell_observation", "direct_attempt", "python_inputs_sha256",
    }
    check_mandate_ids: set[str] = set()
    # Each verification mutation advances one state revision and admits one receipt.
    check_recorded_revisions: set[int] = set()
    for check in checks:
        check_fields = set(check) if type(check) is dict else set()
        kind = check.get("check_kind") if type(check) is dict else None
        new_fields = {
            "feature_id", "feature_cycle", "purpose", "evidence_status", "source",
            "evidence_ref",
        }
        new_record = "evidence_status" in check_fields
        expected_new_fields = new_fields | {"task_digest"} | (
            {"mandate_id"} if "mandate_id" in check_fields else set()
        )
        if (
            type(check) is not dict
            or not legacy_check_fields <= check_fields
            or not check_fields <= legacy_check_fields | optional_check_fields
            or "review_sha256" in check_fields and not (
                new_record and kind == "review" and (
                    check["review_sha256"] is None or isinstance(check["review_sha256"], str)
                    and re.fullmatch(r"[0-9a-f]{64}", check["review_sha256"])
                )
            )
            or "increment_digest" in check_fields and not (
                new_record and "outcome_digest" in check_fields
                and isinstance(check.get("increment_digest"), str)
                and re.fullmatch(r"[0-9a-f]{64}", cast(str, check["increment_digest"]))
            )
            or not isinstance(check["criterion_id"], str)
            or _CONTINUITY_ID.fullmatch(check["criterion_id"]) is None
            or check["criterion_id"][0] != "C"
            or not isinstance(check["criterion_digest"], str)
            or re.fullmatch(r"[0-9a-f]{64}", check["criterion_digest"]) is None
            or not isinstance(kind, str)
            or kind not in CONTINUITY_CHECK_METHODS
            or not isinstance(check["check_target"], str)
            or not continuity_check_descriptor_valid(kind, check["check_target"])
            or (
                kind in ("python-unittest", "node-test", "observed-shell")
                and (
                    type(check.get("exit_code")) is not int
                    or not 0 <= cast(int, check["exit_code"]) <= 255
                    or not isinstance(check.get("output_sha256"), str)
                    or re.fullmatch(r"[0-9a-f]{64}", cast(str, check["output_sha256"])) is None
                    or any(key in check for key in ("artifact_present", "artifact_sha256", "report"))
                )
            )
            or (
                kind == "artifact-present"
                and (
                    type(check.get("artifact_present")) is not bool
                    or (
                        check.get("artifact_present") is True
                        and "artifact_sha256" not in check
                    )
                    or (
                        check.get("artifact_present") is False
                        and "artifact_sha256" in check
                    )
                    or (
                        "artifact_sha256" in check
                        and (
                            check.get("artifact_present") is not True
                            or not isinstance(check.get("artifact_sha256"), str)
                            or re.fullmatch(r"[0-9a-f]{64}", cast(str, check["artifact_sha256"])) is None
                        )
                    )
                    or any(key in check for key in ("exit_code", "output_sha256", "report"))
                )
            )
            or (
                kind == "review"
                and (
                    not valid_text(check.get("report"), 4096)
                    or "exit_code" in check
                    or "output_sha256" in check
                    or "artifact_present" in check
                    or "artifact_sha256" in check
                )
            )
            or (
                kind in ("build", "integration", "functional")
                or kind == "review" and not new_record
                or kind in ("artifact-present", "observed-shell") and not new_record
            )
            or ("shell_observation" in check) != (kind == "observed-shell")
            or ("direct_attempt" in check) != (check.get("source") in PYTHON_OBSERVERS)
            or ("python_inputs_sha256" in check) != ("direct_attempt" in check)
            or "direct_attempt" in check and (
                not new_record or kind != "python-unittest" or "mandate_id" not in check
                or type(check["direct_attempt"]) is not int or check.get("exit_code") not in (0, 1)
                or not isinstance(check["python_inputs_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", check["python_inputs_sha256"])
                or not any(
                    a["task_id"] == check["task_id"] and a["attempt"] == check["direct_attempt"]
                    and a.get("feature_id") == check.get("feature_id")
                    and a.get("feature_cycle") == check.get("feature_cycle")
                    and a.get("task_digest") == check.get("task_digest")
                    and type(check["recorded_revision"]) is int
                    and a.get("reported_revision", revision) < check["recorded_revision"]
                    and continuity_attempt_success_attributed(a)
                    for a in cast(list[ContinuityAttempt], cast(object, attempts))
                )
            )
            or kind == "observed-shell" and (
                not continuity_shell_observation_valid(check.get("shell_observation"))
                or check.get("source") != "OPENCODE_SHELL_OBSERVED"
                or check.get("evidence_status") != ("VERIFIED" if check.get("exit_code") == 0 else "FAILED")
            )
            or not isinstance(check["reported_by_session_id"], str)
            or not check["reported_by_session_id"]
            or (
                check["task_id"] is not None
                and (
                    not isinstance(check["task_id"], str)
                    or check["task_id"] not in counters
                )
            )
            or (
                "observed_input_scope" in check
                and check["task_id"] is None
            )
            or type(check["recorded_revision"]) is not int
            or not 1 <= check["recorded_revision"] <= revision
            or (
                "task_digest" in check
                and (
                    not isinstance(check["task_digest"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", check["task_digest"]) is None
                    or check["task_id"] is None
                )
            )
            or (
                "mandate_id" in check
                and (
                    not isinstance(check["mandate_id"], str)
                    or re.fullmatch(r"D-[0-9a-f]{32}", check["mandate_id"]) is None
                    or check["mandate_id"] not in ids
                )
            )
            or (
                new_record
                and (
                    not expected_new_fields <= check_fields
                    or not isinstance(check.get("feature_id"), str)
                    or check.get("feature_id") not in features
                    or type(check.get("feature_cycle")) is not int
                    or not 1 <= cast(int, check["feature_cycle"])
                    <= features[cast(str, check["feature_id"])]["cycle"]
                    or not valid_text(check.get("purpose"), 2048)
                    or check.get("task_id") is None
                    or "outcome_digest" in check_fields and not (
                        isinstance(check.get("outcome_digest"), str)
                        and re.fullmatch(r"[0-9a-f]{64}", cast(str, check["outcome_digest"]))
                    )
                    or (
                        {"observed_input_scope", "input_snapshot_before", "input_snapshot_after"} & check_fields
                        and (
                            type(check.get("input_snapshot_before")) is not dict
                            or type(check.get("input_snapshot_after")) is not dict
                            or "observed_input_scope" in check and (
                                check.get("input_snapshot_before") != check.get("observed_input_scope")
                                or check.get("input_snapshot_after") != check.get("observed_input_scope")
                            )
                        )
                    )
                    or check.get("evidence_ref") != (
                        f"continuity:{check.get('feature_id')}:{check.get('feature_cycle')}:"
                        f"{check.get('criterion_id')}:{check.get('recorded_revision')}"
                    )
                    or (
                        kind in ("python-unittest", "node-test")
                        and (
                            check.get("source") not in ("CALLER_FORWARDED_UNATTESTED", *PYTHON_OBSERVERS)
                            or check.get("evidence_status") != (
                                "VERIFIED" if check.get("exit_code") == 0 else "FAILED"
                            )
                        )
                    )
                    or (
                        kind == "artifact-present"
                        and (
                            check.get("source") != "CORE_OBSERVED"
                            or check.get("evidence_status") != (
                                "VERIFIED" if check.get("artifact_present") is True else "FAILED"
                            )
                        )
                    )
                    or (
                        kind == "review"
                        and (
                            check.get("source") != "CALLER_REPORTED"
                            or check.get("evidence_status") != "REPORTED"
                        )
                        )
                )
            )
            or (
                not new_record
                and any(key in check_fields for key in new_fields)
            )
        ):
            invalid("criterion check history is invalid")
        recorded_revision = check["recorded_revision"]
        if recorded_revision in check_recorded_revisions:
            invalid("criterion check revisions are not unique")
        check_recorded_revisions.add(recorded_revision)
        if "mandate_id" in check:
            check_mandate_ids.add(cast(str, check["mandate_id"]))
        if "observed_input_scope" in check:
            scope = check.get("observed_input_scope")
            if (
                scope is None
                or type(scope) is not dict
                or set(scope) != {"policy_id", "policy_digest", "fingerprint"}
                or not isinstance(scope["policy_id"], str)
                or not scope["policy_id"].strip()
                or len(scope["policy_id"]) > 128
                or not isinstance(scope["policy_digest"], str)
                or re.fullmatch(r"[0-9a-f]{64}", scope["policy_digest"]) is None
                or not isinstance(scope["fingerprint"], str)
                or re.fullmatch(r"[0-9a-f]{64}", scope["fingerprint"]) is None
            ):
                invalid("criterion check input scope is invalid")
        if new_record and "input_snapshot_before" in check_fields:
            for scope in (
                check.get("input_snapshot_before"),
                check.get("input_snapshot_after"),
            ):
                if (
                    scope is None
                    or type(scope) is not dict
                    or set(scope) != {"policy_id", "policy_digest", "fingerprint"}
                    or scope.get("policy_id") != CONTINUITY_INPUT_POLICY_ID
                    or scope.get("policy_digest") != CONTINUITY_INPUT_POLICY_DIGEST
                    or not isinstance(scope.get("fingerprint"), str)
                    or re.fullmatch(r"[0-9a-f]{64}", cast(str, scope.get("fingerprint"))) is None
                ):
                    invalid("criterion evidence input snapshot is invalid")

    if any(
        not isinstance(path, str) or _CONTINUITY_DOC.fullmatch(path) is None
        or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        for path, digest in document_map.items()
    ):
        invalid("document digest index is invalid")
    if type(semantic_map) is not dict or PROJECT_ADOPTION_PATH in semantic_map or any(
        not isinstance(path, str) or _CONTINUITY_DOC.fullmatch(path) is None
        or path not in document_map
        or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        for path, digest in semantic_map.items()
    ):
        invalid("semantic document digest index is invalid")
    if any(not isinstance(item, str) or _CONTINUITY_ID.fullmatch(item) is None for item in ids):
        invalid("stable identity registry is invalid")
    if (
        len(ids) != len(set(ids))
        or any(item not in ids for item in (*features.keys(), *task_states.keys()))
    ):
        invalid("stable identity registry is invalid")
    if type(identity_metadata) is not dict or any(
        not isinstance(identity, str) or _CONTINUITY_ID.fullmatch(identity) is None
        or identity not in ids or type(record) is not dict
        or set(record) != {"feature_id", "kind", "active", "digest"}
        or not isinstance(record.get("feature_id"), str)
        or record.get("feature_id") not in features
        or not isinstance(record.get("kind"), str)
        or record.get("kind") != identity[0]
        or type(record.get("active")) is not bool
        or not isinstance(record.get("digest"), str)
        or re.fullmatch(r"[0-9a-f]{64}", cast(str, record.get("digest"))) is None
        for identity, record in identity_metadata.items()
    ):
        invalid("typed identity metadata is invalid")
    _validate_decision_admissions(state, valid_text, invalid)
    _validate_working_notes(state, valid_text, invalid)
    mandate_ids: set[str] = set()
    metadata_records = cast(
        dict[str, dict[str, object]],
        cast(object, identity_metadata),
    )

    def validate_mandate(record: object) -> dict[str, object]:
        required = {
            "id", "feature_id", "mode", "criteria", "increments",
            "source_revision", "recorded_revision", "session_id", "close_feature",
        }
        partial_fields = {"task_ids", "increment_ids", "task_scope"}
        if (
            type(record) is not dict
            or not required <= set(record)
            or not set(record) <= required | {"outcome_digest"} | partial_fields
            or bool(partial_fields & set(record))
            and not partial_fields <= set(record)
        ):
            invalid("implementation mandate is invalid")
        mandate_record = cast(dict[str, object], record)
        if (
            not isinstance(mandate_record["id"], str)
            or re.fullmatch(r"D-[0-9a-f]{32}", mandate_record["id"]) is None
            or mandate_record["id"] not in ids
            or not isinstance(mandate_record["feature_id"], str)
            or mandate_record["feature_id"] not in features
            or mandate_record["mode"] not in ("ALL", "PARTIAL")
            or type(mandate_record["criteria"]) is not list
            or not mandate_record["criteria"]
            or type(mandate_record["increments"]) is not list
            or type(mandate_record["source_revision"]) is not int
            or type(mandate_record["recorded_revision"]) is not int
            or not 0 <= mandate_record["source_revision"] < mandate_record["recorded_revision"] <= revision
            or mandate_record["recorded_revision"] != mandate_record["source_revision"] + 1
            or not valid_text(mandate_record["session_id"], 256)
            or type(mandate_record["close_feature"]) is not bool
            or (
                "outcome_digest" in mandate_record
                and (
                    not isinstance(mandate_record["outcome_digest"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", mandate_record["outcome_digest"]) is None
                )
            )
        ):
            invalid("implementation mandate is invalid")
        for name, prefix in (("criteria", "C"), ("increments", "S")):
            references = cast(list[object], mandate_record[name])
            reference_ids: set[str] = set()
            for reference in references:
                reference_identity = (
                    reference.get("id") if type(reference) is dict else None
                )
                metadata = (
                    metadata_records.get(reference_identity)
                    if isinstance(reference_identity, str) else None
                )
                if (
                    type(reference) is not dict
                    or set(reference) != {"id", "digest"}
                    or not isinstance(reference["id"], str)
                    or _CONTINUITY_ID.fullmatch(reference["id"]) is None
                    or reference["id"][0] != prefix
                    or reference["id"] in reference_ids
                    or not isinstance(reference["digest"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", reference["digest"]) is None
                    or metadata is None
                    or metadata["feature_id"] != mandate_record["feature_id"]
                    or metadata["kind"] != prefix
                ):
                    invalid("implementation mandate scope references are invalid")
                reference_ids.add(reference["id"])
        if mandate_record["mode"] == "PARTIAL":
            task_ids_value = mandate_record.get("task_ids")
            increment_ids_value = mandate_record.get("increment_ids")
            task_scope_value = mandate_record.get("task_scope")
            task_scope_ids: set[str] = set()
            if (
                "outcome_digest" not in mandate_record
                or mandate_record["close_feature"] is not False
                or type(task_ids_value) is not list
                or type(increment_ids_value) is not list
                or type(task_scope_value) is not list
            ):
                invalid("partial implementation mandate bounds are invalid")
            task_ids = cast(list[object], task_ids_value)
            increment_ids = cast(list[object], increment_ids_value)
            increment_scope_ids = {
                cast(str, reference["id"])
                for reference in cast(list[object], mandate_record["increments"])
                if type(reference) is dict and isinstance(reference.get("id"), str)
            }
            if (
                any(
                    not isinstance(identity, str)
                    or _CONTINUITY_ID.fullmatch(identity) is None
                    or not identity.startswith("T-")
                    or identity not in ids
                    for identity in task_ids
                )
                or len(task_ids) != len(set(task_ids))
                or any(
                    not isinstance(identity, str)
                    or _CONTINUITY_ID.fullmatch(identity) is None
                    or not identity.startswith("S-")
                    or identity not in increment_scope_ids
                    for identity in increment_ids
                )
                or len(increment_ids) != len(set(increment_ids))
                or not task_ids and not increment_ids
            ):
                invalid("partial implementation mandate bounds are invalid")
            for reference in cast(list[object], task_scope_value):
                identity = reference.get("id") if type(reference) is dict else None
                metadata = (
                    metadata_records.get(identity)
                    if isinstance(identity, str) else None
                )
                if (
                    type(reference) is not dict
                    or set(reference) != {"id", "digest"}
                    or not isinstance(identity, str)
                    or _CONTINUITY_ID.fullmatch(identity) is None
                    or not identity.startswith("T-")
                    or identity not in ids
                    or identity in task_scope_ids
                    or not isinstance(reference.get("digest"), str)
                    or re.fullmatch(r"[0-9a-f]{64}", reference["digest"]) is None
                    or metadata is None
                    or metadata["feature_id"] != mandate_record["feature_id"]
                    or metadata["kind"] != "T"
                ):
                    invalid("partial mandate Task definition references are invalid")
                task_scope_ids.add(identity)
            if not set(cast(list[str], task_ids)) <= task_scope_ids:
                invalid("partial mandate Task bounds lack exact definition snapshots")
        elif partial_fields & set(record):
            invalid("full implementation mandate cannot carry partial bounds")
        identity = mandate_record["id"]
        if identity in mandate_ids:
            invalid("implementation mandate history has duplicate IDs")
        mandate_ids.add(identity)
        return mandate_record

    legacy_mandate = state.get("mandate")
    if legacy_mandate is not None:
        validate_mandate(legacy_mandate)
    current_mandates_value = state.get("mandates", {})
    current_mandates = cast(dict[str, object], current_mandates_value)
    mandate_revisions_by_feature: dict[str, int] = {}
    for feature_id, record in current_mandates.items():
        checked_mandate = validate_mandate(record)
        if feature_id not in features or checked_mandate["feature_id"] != feature_id:
            invalid("current implementation mandate is not indexed by its Feature")
    mandate_history = cast(list[object], state.get("mandate_history", []))
    # Replacement order spans Features; creation revisions only order each Feature's chain.
    for record in mandate_history:
        checked_mandate = validate_mandate(record)
        feature_id = cast(str, checked_mandate["feature_id"])
        recorded_revision = cast(int, checked_mandate["recorded_revision"])
        if recorded_revision <= mandate_revisions_by_feature.get(feature_id, 0):
            invalid("implementation mandate history is not Feature revision ordered")
        mandate_revisions_by_feature[feature_id] = recorded_revision
    for feature_id, record in current_mandates.items():
        checked_mandate = cast(dict[str, object], record)
        if (
            cast(int, checked_mandate["recorded_revision"])
            <= mandate_revisions_by_feature.get(feature_id, 0)
        ):
            invalid("current implementation mandate does not follow its Feature history")
    if not attempt_mandate_ids <= mandate_ids or not check_mandate_ids <= mandate_ids:
        invalid("attempt or check references an unknown implementation mandate")
    check_by_ref = {
        cast(str, check["evidence_ref"]): check
        for check in checks
        if type(check) is dict and isinstance(check.get("evidence_ref"), str)
    }

    def mandate_chain(
        feature_id: str, source_id: str, acceptance_mandate_id: str, acceptance_revision: int,
    ) -> list[dict[str, object]] | None:
        # A receipt is bound to the mandate active when it was recorded.
        chain_at_acceptance = [
            cast(dict[str, object], record)
            for record in (*mandate_history, current_mandates.get(feature_id))
            if type(record) is dict and record.get("feature_id") == feature_id
            and cast(int, record["recorded_revision"]) < acceptance_revision
        ]
        if not chain_at_acceptance or chain_at_acceptance[-1].get("id") != acceptance_mandate_id:
            return None
        source_indexes = [
            index for index, record in enumerate(chain_at_acceptance[:-1])
            if record.get("id") == source_id
        ]
        if len(source_indexes) != 1:
            return None
        chain = chain_at_acceptance[source_indexes[0]:]
        outcome_digest = chain[0].get("outcome_digest")
        previous_revision = -1
        for item in chain:
            source_revision = item.get("source_revision")
            recorded_revision = item.get("recorded_revision")
            if (
                not isinstance(outcome_digest, str)
                or item.get("outcome_digest") != outcome_digest
                or type(source_revision) is not int
                or type(recorded_revision) is not int
                or recorded_revision != source_revision + 1
                or recorded_revision <= previous_revision
                or source_revision < previous_revision
            ):
                return None
            previous_revision = recorded_revision
        return chain

    def mandate_reference(
        mandate_record: dict[str, object], key: str, identity: str,
    ) -> dict[str, object] | None:
        references = mandate_record.get(key)
        if type(references) is not list:
            return None
        return next(
            (
                cast(dict[str, object], item)
                for item in references
                if type(item) is dict and item.get("id") == identity
            ),
            None,
        )

    def source_mandate_contains_task(
        source: dict[str, object], task_id: str, task_digest: str,
    ) -> bool:
        if source.get("mode") != "PARTIAL":
            return source.get("mode") == "ALL"
        references = source.get("task_scope")
        return (
            type(references) is list
            and any(
                type(item) is dict
                and item.get("id") == task_id
                and item.get("digest") == task_digest
                for item in references
            )
        )

    def chain_keeps_criterion(
        chain: list[dict[str, object]],
        criterion_id: str,
        criterion_digest: str,
    ) -> bool:
        source = mandate_reference(chain[0], "criteria", criterion_id)
        current = mandate_reference(chain[-1], "criteria", criterion_id)
        return (
            source is not None
            and source.get("digest") == criterion_digest
            # A final partial implementation may omit earlier Feature criteria.
            # The receipt digest must still match the source and every scope that names it.
            and (current is not None or chain[-1].get("mode") == "PARTIAL")
            and not any(
                reference is not None
                and reference.get("digest") != criterion_digest
                for reference in (
                    mandate_reference(item, "criteria", criterion_id)
                    for item in chain
                )
            )
        )

    def evidence_cycle_matches(feature_id: object, cycle: object, observed: object) -> bool:
        return (
            type(cycle) is int and type(observed) is int and 1 <= observed <= cycle
            and not any(
                type(item) is dict and item.get("feature_id") == feature_id
                and type(boundary := item.get("cycle")) is int and observed < boundary <= cycle
                and item.get("evolution") is not True
                for item in reopens
            )
        )

    def reusable_check_proven(
        check: dict[str, object],
        feature_id: str,
        cycle: int,
        acceptance_mandate_id: str | None,
        task_id: str,
        task_digest: str,
        criterion_id: str,
        criterion_digest: str,
        input_snapshot: object,
        acceptance_revision: int,
    ) -> bool:
        recorded_revision = check.get("recorded_revision")
        source_id = check.get("mandate_id")
        if (
            not isinstance(acceptance_mandate_id, str)
            or not isinstance(source_id, str)
            or source_id == acceptance_mandate_id
            or check.get("feature_id") != feature_id
            or not evidence_cycle_matches(feature_id, cycle, check.get("feature_cycle"))
            or check.get("task_id") != task_id
            or check.get("task_digest") != task_digest
            or check.get("criterion_id") != criterion_id
            or check.get("criterion_digest") != criterion_digest
            or check.get("evidence_status") not in ("VERIFIED", "REPORTED")
            or input_snapshot is not None and check.get("observed_input_scope") != input_snapshot
            or type(recorded_revision) is not int
        ):
            return False
        chain = mandate_chain(feature_id, source_id, acceptance_mandate_id, acceptance_revision)
        if chain is None:
            return False
        source = chain[0]
        if (
            not _continuity_mandate_evidence_in_window(
                recorded_revision, recorded_revision,
                cast(int, source["recorded_revision"]), cast(int, chain[1]["source_revision"]),
            )
            or not source_mandate_contains_task(source, task_id, task_digest)
            or not chain_keeps_criterion(chain, criterion_id, criterion_digest)
        ):
            return False
        return not any(
            type(candidate) is dict
            and candidate.get("feature_id", feature_id) == feature_id
            and candidate.get("task_id") == task_id
            and candidate.get("criterion_id") == criterion_id
            and type(candidate.get("recorded_revision")) is int
            and recorded_revision < cast(int, candidate["recorded_revision"]) < acceptance_revision
            for candidate in checks
        )

    def reusable_attempt_proven(
        attempt: dict[str, object],
        acceptance: dict[str, object],
        task_item: dict[str, object],
        check_refs: list[str],
    ) -> bool:
        feature_id = cast(str, acceptance["feature_id"])
        mandate_id = acceptance.get("mandate_id")
        source_id = attempt.get("mandate_id")
        task_id = cast(str, task_item["task_id"])
        task_digest = cast(str, task_item["task_digest"])
        attempt_number = attempt.get("attempt", 0)
        started_revision = attempt.get("started_revision")
        reported_revision = attempt.get("reported_revision")
        if (
            not isinstance(mandate_id, str)
            or not isinstance(source_id, str)
            or source_id == mandate_id
            or type(started_revision) is not int
            or type(reported_revision) is not int
            or not continuity_attempt_success_attributed(attempt)
            or "input_snapshot" in acceptance
            and attempt.get("reported_input_scope") != acceptance["input_snapshot"]
            or started_revision >= reported_revision
            or any(
                type(candidate) is dict
                and candidate.get("task_id") == task_id
                and type(candidate.get("attempt")) is int
                and cast(int, candidate["attempt"]) > cast(int, attempt_number)
                and type(candidate.get("started_revision")) is int
                and cast(int, candidate["started_revision"]) < cast(int, acceptance["revision"])
                for candidate in attempts
            )
        ):
            return False
        chain = mandate_chain(feature_id, source_id, mandate_id, cast(int, acceptance["revision"]))
        if chain is None:
            return False
        source = chain[0]
        if (
            not _continuity_mandate_evidence_in_window(
                started_revision, reported_revision,
                cast(int, source["recorded_revision"]), cast(int, chain[1]["source_revision"]),
            )
            or not source_mandate_contains_task(source, task_id, task_digest)
        ):
            return False
        latest_event = next(
            (
                cast(dict[str, object], event)
                for event in reversed(task_events)
                if type(event) is dict and event.get("task_id") == task_id
                and cast(int, event["recorded_revision"]) < cast(int, acceptance["revision"])
            ),
            None,
        )
        if latest_event is not None and (
            latest_event.get("event") in ("BLOCKED", "CANCELED")
            or latest_event.get("event") == "REOPENED"
            and (
                started_revision <= cast(int, latest_event["recorded_revision"])
                or cast(int, attempt_number)
                <= cast(int, latest_event["attempt_count"])
            )
        ):
            return False
        for check_ref in check_refs:
            check = check_by_ref.get(check_ref)
            if check is None:
                return False
            criterion_id = cast(str, check["criterion_id"])
            criterion_digest = cast(str, check["criterion_digest"])
            current_reference = mandate_reference(chain[-1], "criteria", criterion_id)
            if (
                mandate_reference(source, "criteria", criterion_id) is None
                or (current_reference is None and chain[-1].get("mode") != "PARTIAL")
                or (current_reference is not None and current_reference.get("digest") != criterion_digest)
            ):
                return False
        return True

    review_decision_by_id: dict[str, dict[str, object]] = {}
    review_group: tuple[object, object, object] | None = None
    review_refs: set[str] = set()
    chat_revisions: dict[tuple[str, str], int] = {}
    previous_review_revision = 0
    for record in review_decisions:
        if (
            type(record) is not dict
            or set(record) - {"observed_message_id", "tool_message_id", "verdict_message_id"} != {
                "id", "feature_id", "feature_cycle", "criterion_id",
                "criterion_digest", "evidence_ref", "task_id", "task_digest",
                "mandate_id", "decision", "reason", "revision", "session_id",
            }
            or len(provenance := set(record) & {"observed_message_id", "tool_message_id", "verdict_message_id"}) > 1
            or any(not valid_text(record[key], 256) for key in provenance)
            or not isinstance(record.get("id"), str)
            or _CONTINUITY_ID.fullmatch(cast(str, record.get("id"))) is None
            or cast(str, record.get("id"))[0] != "D"
            or cast(str, record.get("id")) not in ids
            or cast(str, record.get("id")) in review_decision_by_id
            or not isinstance(record.get("feature_id"), str)
            or record.get("feature_id") not in features
            or type(record.get("feature_cycle")) is not int
            or not 1 <= cast(int, record.get("feature_cycle"))
            <= features[cast(str, record.get("feature_id"))]["cycle"]
            or not isinstance(record.get("criterion_id"), str)
            or cast(str, record.get("criterion_id")) not in ids
            or cast(str, record.get("criterion_id"))[0] != "C"
            or not isinstance(record.get("criterion_digest"), str)
            or re.fullmatch(r"[0-9a-f]{64}", cast(str, record.get("criterion_digest"))) is None
            or not isinstance(record.get("evidence_ref"), str)
            or not isinstance(record.get("task_id"), str)
            or record.get("task_id") not in counters
            or not isinstance(record.get("task_digest"), str)
            or re.fullmatch(r"[0-9a-f]{64}", cast(str, record.get("task_digest"))) is None
            or (
                record.get("mandate_id") is not None
                and (
                    not isinstance(record.get("mandate_id"), str)
                    or record.get("mandate_id") not in mandate_ids
                )
            )
            or record.get("decision") not in ("ACCEPTED", "REJECTED")
            or (record.get("reason") != "" and not valid_text(record.get("reason"), 2048))
            or type(record.get("revision")) is not int
            or not 1 <= cast(int, record.get("revision")) <= revision
            or cast(int, record.get("revision")) < previous_review_revision
            or not valid_text(record.get("session_id"), 256)
        ):
            invalid("Feature review decision history is invalid")
        decision = cast(dict[str, object], record)
        ref = cast(str, decision["evidence_ref"])
        verdict_id = decision.get("verdict_message_id")
        identity = (decision["feature_id"], decision["session_id"], verdict_id)
        grouped = _grouped_verdict(decision["session_id"], verdict_id)
        if grouped is not None:
            key = (cast(str, decision["session_id"]), grouped)
            if not grouped[5:].strip() or chat_revisions.setdefault(key, cast(int, decision["revision"])) != decision["revision"]:
                invalid("Grouped review reply was reused across revisions")
        if decision["revision"] == previous_review_revision:
            if identity != review_group or not grouped or ref in review_refs:
                invalid("Grouped review decisions do not identify one distinct set from the same reply")
        else:
            review_group = identity
            review_refs.clear()
        review_refs.add(ref)
        check = check_by_ref.get(ref)
        if (
            check is None
            or check.get("check_kind") != "review"
            or check.get("evidence_status") != "REPORTED"
            or check.get("feature_id") != decision["feature_id"]
            or check.get("feature_cycle") != decision["feature_cycle"]
            or check.get("criterion_id") != decision["criterion_id"]
            or check.get("criterion_digest") != decision["criterion_digest"]
            or check.get("task_id") != decision["task_id"]
            or check.get("task_digest") != decision["task_digest"]
            or check.get("mandate_id") != decision["mandate_id"]
        ):
            invalid("Feature review decision does not identify its exact review report")
        review_decision_by_id[cast(str, decision["id"])] = decision
        previous_review_revision = cast(int, decision["revision"])

    attempt_by_task_number = {
        (cast(str, attempt["task_id"]), cast(int, attempt["attempt"])): attempt
        for attempt in attempts
        if type(attempt) is dict
    }
    acceptance_by_id: dict[str, dict[str, object]] = {}
    previous_acceptance_revision = 0
    for record in acceptances:
        legacy_acceptance_fields = {
            "id", "feature_id", "cycle", "basis_revision", "revision",
            "session_id", "reason", "mandate_id",
            "criteria", "tasks",
        }
        acceptance_fields = set(record) - {"observed_message_id", "input_snapshot", "outcome_digest"} if type(record) is dict else set()
        if (
            type(record) is not dict
            or acceptance_fields not in (
                legacy_acceptance_fields,
                legacy_acceptance_fields | {"increment_coverage"},
            )
            or ("observed_message_id" in record and not valid_text(record["observed_message_id"], 256))
            or not _valid_completion_origin(record.get("session_id"), record.get("observed_message_id"))
            or not isinstance(record.get("id"), str)
            or _CONTINUITY_ID.fullmatch(cast(str, record.get("id"))) is None
            or cast(str, record.get("id"))[0] != "D"
            or cast(str, record.get("id")) not in ids
            or cast(str, record.get("id")) in acceptance_by_id
            or not isinstance(record.get("feature_id"), str)
            or record.get("feature_id") not in features
            or type(record.get("cycle")) is not int
            or not 1 <= cast(int, record.get("cycle"))
            <= features[cast(str, record.get("feature_id"))]["cycle"]
            or type(record.get("basis_revision")) is not int
            or type(record.get("revision")) is not int
            or not 0 <= cast(int, record.get("basis_revision"))
            < cast(int, record.get("revision")) <= revision
            or cast(int, record.get("revision"))
            != cast(int, record.get("basis_revision")) + 1
            or cast(int, record.get("revision")) <= previous_acceptance_revision
            or not valid_text(record.get("session_id"), 256)
            or not valid_text(record.get("reason"), 2048)
            or (
                record.get("mandate_id") is not None
                and (
                    not isinstance(record.get("mandate_id"), str)
                    or record.get("mandate_id") not in mandate_ids
                )
            )
            or ("input_snapshot" in record and type(record["input_snapshot"]) is not dict)
            or "outcome_digest" in record and not (
                isinstance(record.get("outcome_digest"), str)
                and re.fullmatch(r"[0-9a-f]{64}", cast(str, record["outcome_digest"]))
            )
            or type(record.get("criteria")) is not list
            or type(record.get("tasks")) is not list
            or not record.get("criteria")
            or not record.get("tasks")
        ):
            invalid("Feature acceptance history is invalid")
        acceptance = cast(dict[str, object], record)
        scope = cast(dict[str, object] | None, acceptance.get("input_snapshot"))
        if (
            scope is not None and (
                set(scope) != {"policy_id", "policy_digest", "fingerprint"}
                or scope.get("policy_id") != CONTINUITY_INPUT_POLICY_ID
                or scope.get("policy_digest") != CONTINUITY_INPUT_POLICY_DIGEST
                or not isinstance(scope.get("fingerprint"), str)
                or re.fullmatch(r"[0-9a-f]{64}", cast(str, scope.get("fingerprint"))) is None
            )
        ):
            invalid("Feature acceptance input snapshot is invalid")
        criterion_ids: set[str] = set()
        for item in cast(list[object], acceptance["criteria"]):
            if (
                type(item) is not dict
                or set(item) != {
                    "criterion_id", "criterion_digest", "evidence_status",
                    "check_ref", "check_revision", "task_id", "task_digest",
                    "reported_by_session_id", "review_decision_id",
                }
                or not isinstance(item.get("criterion_id"), str)
                or cast(str, item.get("criterion_id")) not in ids
                or cast(str, item.get("criterion_id"))[0] != "C"
                or cast(str, item.get("criterion_id")) in criterion_ids
                or not isinstance(item.get("criterion_digest"), str)
                or re.fullmatch(r"[0-9a-f]{64}", cast(str, item.get("criterion_digest"))) is None
                or item.get("evidence_status") not in ("VERIFIED", "REPORTED")
                or not isinstance(item.get("check_ref"), str)
                or type(item.get("check_revision")) is not int
                or not 1 <= cast(int, item.get("check_revision")) < cast(int, acceptance["revision"])
                or not isinstance(item.get("task_id"), str)
                or item.get("task_id") not in counters
                or not isinstance(item.get("task_digest"), str)
                or re.fullmatch(r"[0-9a-f]{64}", cast(str, item.get("task_digest"))) is None
                or not valid_text(item.get("reported_by_session_id"), 256)
                or (
                    item.get("review_decision_id") is not None
                    and (
                        not isinstance(item.get("review_decision_id"), str)
                        or item.get("review_decision_id") not in review_decision_by_id
                    )
                )
            ):
                invalid("Feature acceptance criterion evidence is invalid")
            criterion_item = cast(dict[str, object], item)
            check = check_by_ref.get(cast(str, criterion_item["check_ref"]))
            if (
                check is None
                or check.get("recorded_revision") != criterion_item["check_revision"]
                or check.get("criterion_id") != criterion_item["criterion_id"]
                or check.get("criterion_digest") != criterion_item["criterion_digest"]
                or check.get("feature_id") != acceptance["feature_id"]
                or not evidence_cycle_matches(acceptance["feature_id"], acceptance["cycle"], check.get("feature_cycle"))
                or check.get("task_id") != criterion_item["task_id"]
                or check.get("task_digest") != criterion_item["task_digest"]
                or check.get("reported_by_session_id") != criterion_item["reported_by_session_id"]
                or check.get("evidence_status", "VERIFIED" if check.get("exit_code") == 0 else "FAILED")
                != criterion_item["evidence_status"]
                or (
                    check.get("mandate_id") != acceptance["mandate_id"]
                    and not reusable_check_proven(
                        check,
                        cast(str, acceptance["feature_id"]),
                        cast(int, acceptance["cycle"]),
                        cast(str | None, acceptance["mandate_id"]),
                        cast(str, criterion_item["task_id"]),
                        cast(str, criterion_item["task_digest"]),
                        cast(str, criterion_item["criterion_id"]),
                         cast(str, criterion_item["criterion_digest"]),
                         scope,
                         cast(int, acceptance["revision"]),
                    )
                )
            ):
                invalid("Feature acceptance criterion does not identify its exact evidence")
            review_id = criterion_item["review_decision_id"]
            if review_id is not None:
                review = review_decision_by_id[cast(str, review_id)]
                if (
                    criterion_item["evidence_status"] != "REPORTED"
                    or review.get("decision") != "ACCEPTED"
                    or review.get("evidence_ref") != criterion_item["check_ref"]
                    or review.get("feature_id") != acceptance["feature_id"]
                    or review.get("feature_cycle") != check.get("feature_cycle")
                    or cast(int, review["revision"]) >= cast(int, acceptance["revision"])
                    or review.get("criterion_id") != criterion_item["criterion_id"]
                ):
                    invalid("Feature acceptance review decision is not attributable to its report")
            elif criterion_item["evidence_status"] != "VERIFIED":
                invalid("reported acceptance evidence has no explicit review decision")
            criterion_ids.add(cast(str, criterion_item["criterion_id"]))
        task_ids: set[str] = set()
        task_records_by_id: dict[str, dict[str, object]] = {}
        has_current_basis = "increment_coverage" in acceptance
        for item in cast(list[object], acceptance["tasks"]):
            legacy_task_fields = {
                "task_id", "task_digest", "attempt", "attempt_status",
                "evidence_ref", "reported_revision", "reported_by_session_id",
            }
            current_task_fields = legacy_task_fields | {
                "attempt_mandate_id", "check_refs",
            }
            if (
                type(item) is not dict
                or set(item) not in (
                    legacy_task_fields if not has_current_basis else set(),
                    current_task_fields if has_current_basis else set(),
                )
                or not isinstance(item.get("task_id"), str)
                or item.get("task_id") not in counters
                or cast(str, item.get("task_id")) in task_ids
                or not isinstance(item.get("task_digest"), str)
                or re.fullmatch(r"[0-9a-f]{64}", cast(str, item.get("task_digest"))) is None
                or type(item.get("attempt")) is not int
                or cast(int, item.get("attempt")) < 1
                or item.get("attempt_status") not in ("REPORTED", "RECONCILED_COMPLETE")
                or not valid_text(item.get("evidence_ref"), 2048)
                or type(item.get("reported_revision")) is not int
                or not 1 <= cast(int, item.get("reported_revision")) < cast(int, acceptance["revision"])
                or not valid_text(item.get("reported_by_session_id"), 256)
                or (
                    has_current_basis
                    and (
                        item.get("attempt_mandate_id") is not None
                        and (
                            not isinstance(item.get("attempt_mandate_id"), str)
                            or item.get("attempt_mandate_id") not in mandate_ids
                        )
                        or type(item.get("check_refs")) is not list
                        or not item.get("check_refs")
                        or any(
                            not valid_text(reference, 2048)
                            for reference in cast(
                                list[object], item.get("check_refs", []),
                            )
                        )
                        or len(cast(list[object], item.get("check_refs", [])))
                        != len(set(cast(list[object], item.get("check_refs", []))))
                    )
                )
            ):
                invalid("Feature acceptance Task evidence is invalid")
            task_item = cast(dict[str, object], item)
            attempt = attempt_by_task_number.get((
                cast(str, task_item["task_id"]), cast(int, task_item["attempt"]),
            ))
            if (
                attempt is None
                or attempt.get("feature_id") != acceptance["feature_id"]
                or not evidence_cycle_matches(acceptance["feature_id"], acceptance["cycle"], attempt.get("feature_cycle"))
                or attempt.get("task_digest") != task_item["task_digest"]
                or attempt.get("status") != task_item["attempt_status"]
                or attempt.get("evidence_ref") != task_item["evidence_ref"]
                or attempt.get("reported_revision") != task_item["reported_revision"]
                or attempt.get("reported_by_session_id") != task_item["reported_by_session_id"]
                or (
                    not has_current_basis
                    and attempt.get("mandate_id") != acceptance["mandate_id"]
                )
                or (
                    has_current_basis
                    and attempt.get("mandate_id")
                    != task_item.get("attempt_mandate_id")
                )
            ):
                invalid("Feature acceptance Task does not identify its exact reported attempt")
            check_refs: list[str] = []
            if has_current_basis:
                check_refs = cast(list[str], task_item["check_refs"])
                for check_ref in check_refs:
                    check = check_by_ref.get(check_ref)
                    if (
                        check is None
                        or check.get("feature_id") != acceptance["feature_id"]
                        or not evidence_cycle_matches(acceptance["feature_id"], acceptance["cycle"], check.get("feature_cycle"))
                        or check.get("task_id") != task_item["task_id"]
                        or check.get("task_digest") != task_item["task_digest"]
                        or (
                            check.get("mandate_id") != acceptance["mandate_id"]
                            and not reusable_check_proven(
                                check,
                                cast(str, acceptance["feature_id"]),
                                cast(int, acceptance["cycle"]),
                                cast(str | None, acceptance["mandate_id"]),
                                cast(str, task_item["task_id"]),
                                cast(str, task_item["task_digest"]),
                                cast(str, check["criterion_id"]),
                                 cast(str, check["criterion_digest"]),
                                 scope,
                                 cast(int, acceptance["revision"]),
                            )
                        )
                    ):
                        invalid("Feature acceptance Task check link is not attributable")
                    check_status = check.get(
                        "evidence_status",
                        "VERIFIED" if check.get("exit_code") == 0 else "FAILED",
                    )
                    if check_status == "REPORTED":
                        if not any(
                            decision.get("evidence_ref") == check_ref
                            and decision.get("feature_id") == acceptance["feature_id"]
                            and decision.get("feature_cycle") == check.get("feature_cycle")
                            and decision.get("criterion_id") == check.get("criterion_id")
                            and decision.get("criterion_digest")
                            == check.get("criterion_digest")
                            and decision.get("task_id") == task_item["task_id"]
                            and decision.get("task_digest") == task_item["task_digest"]
                            and decision.get("mandate_id") == check.get("mandate_id")
                            and cast(int, decision["revision"]) < cast(int, acceptance["revision"])
                            and decision.get("decision") == "ACCEPTED"
                            for decision in review_decision_by_id.values()
                        ):
                            invalid("Feature acceptance Task check has no accepted review decision")
                    elif check_status != "VERIFIED":
                        invalid("Feature acceptance Task check is not passing")
            if attempt.get("mandate_id") != acceptance["mandate_id"]:
                if (
                    not has_current_basis
                    or not continuity_attempt_success_attributed(attempt)
                    or type(attempt.get("started_revision")) is not int
                    or type(attempt.get("reported_revision")) is not int
                    or attempt.get("started_revision", revision)
                    >= attempt.get("reported_revision", 0)
                    or scope is not None and attempt.get("reported_input_scope") != scope
                    or not any(
                        isinstance(mandate_record, dict)
                        and mandate_record.get("id") == attempt.get("mandate_id")
                        and mandate_record.get("feature_id") == acceptance["feature_id"]
                        and type(attempt.get("started_revision")) is int
                        and type(mandate_record.get("recorded_revision")) is int
                        and mandate_record["recorded_revision"]
                        < attempt["started_revision"]
                        for mandate_record in mandate_history
                    )
                    or not reusable_attempt_proven(
                        attempt, acceptance, task_item, check_refs,
                    )
                ):
                    invalid("Feature acceptance reuses an attempt without current authoritative attribution")
            task_ids.add(cast(str, task_item["task_id"]))
            task_records_by_id[cast(str, task_item["task_id"])] = task_item
        if has_current_basis:
            increment_coverage_value = acceptance.get("increment_coverage")
            if type(increment_coverage_value) is not list:
                invalid("Feature acceptance Increment coverage is invalid")
            covered_increment_ids: set[str] = set()
            covered_task_ids: set[str] = set()
            for increment_item in cast(list[object], increment_coverage_value):
                if (
                    type(increment_item) is not dict
                    or set(increment_item)
                    != {"increment_id", "increment_digest", "tasks"}
                    or not isinstance(increment_item.get("increment_id"), str)
                    or cast(str, increment_item.get("increment_id")) not in ids
                    or cast(str, increment_item.get("increment_id"))[0] != "S"
                    or cast(str, increment_item.get("increment_id")) in covered_increment_ids
                    or not isinstance(increment_item.get("increment_digest"), str)
                    or re.fullmatch(
                        r"[0-9a-f]{64}",
                        cast(str, increment_item.get("increment_digest")),
                    ) is None
                    or type(increment_item.get("tasks")) is not list
                    or not increment_item.get("tasks")
                ):
                    invalid("Feature acceptance Increment coverage is invalid")
                increment_record = cast(dict[str, object], increment_item)
                increment_task_ids: set[str] = set()
                for task_item in cast(list[object], increment_record["tasks"]):
                    if (
                        type(task_item) is not dict
                        or set(task_item) != {"task_id", "task_digest"}
                        or not isinstance(task_item.get("task_id"), str)
                        or cast(str, task_item.get("task_id")) not in task_records_by_id
                        or cast(str, task_item.get("task_id")) in increment_task_ids
                        or cast(str, task_item.get("task_id")) in covered_task_ids
                        or task_item.get("task_digest")
                        != task_records_by_id.get(
                            cast(str, task_item.get("task_id")), {},
                        ).get("task_digest")
                    ):
                        invalid("Feature acceptance Increment Task coverage is invalid")
                    task_identity = cast(str, task_item["task_id"])
                    increment_task_ids.add(task_identity)
                    covered_task_ids.add(task_identity)
                covered_increment_ids.add(
                    cast(str, increment_record["increment_id"]),
                )
        identity = cast(str, acceptance["id"])
        if acceptance["mandate_id"] is not None and not any(
            isinstance(record, dict)
            and record.get("id") == acceptance["mandate_id"]
            and record.get("feature_id") == acceptance["feature_id"]
            for record in (
                [legacy_mandate] if legacy_mandate is not None else []
            ) + list(current_mandates.values()) + mandate_history
        ):
            invalid("Feature acceptance mandate belongs to another Feature")
        acceptance_by_id[identity] = acceptance
        previous_acceptance_revision = cast(int, acceptance["revision"])

    if task_events:
        event_revisions: set[int] = set()
        last_events: dict[str, tuple[str, int]] = {}
        previous_revision = 0
        for event in task_events:
            if (
                type(event) is not dict
                or set(event) != {
                    "task_id", "event", "reason", "evidence_ref", "session_id",
                    "recorded_revision", "attempt_count",
                }
                or not isinstance(event["task_id"], str)
                or event["task_id"] not in counters
                or event["event"] not in ("BLOCKED", "CANCELED", "REOPENED")
                or not valid_text(event["reason"], 2048)
                or not valid_text(event["evidence_ref"], 2048)
                or not valid_text(event["session_id"], 256)
                or type(event["recorded_revision"]) is not int
                or not 1 <= event["recorded_revision"] <= revision
                or event["recorded_revision"] in event_revisions
                or event["recorded_revision"] <= previous_revision
                or type(event["attempt_count"]) is not int
                or not 0 <= event["attempt_count"] <= counters[event["task_id"]]
            ):
                invalid("Task lifecycle event is invalid")
            previous = last_events.get(event["task_id"])
            current_kind = cast(str, event["event"])
            if previous is not None and event["attempt_count"] < previous[1]:
                invalid("Task lifecycle attempt counts cannot move backward")
            if current_kind == "REOPENED":
                if previous is None:
                    if event["attempt_count"] < 1:
                        invalid("Task reopening requires prior Task work")
                elif previous[0] not in ("BLOCKED", "CANCELED", "REOPENED"):
                    invalid("Task reopening has no blocked, canceled, or completed predecessor")
                elif previous[0] == "REOPENED" and event["attempt_count"] <= previous[1]:
                    invalid("a reopened Task requires a new attempt before reopening again")
            elif previous is not None and (
                previous[0] in ("BLOCKED", "CANCELED")
                or previous[0] == "REOPENED"
                and event["attempt_count"] <= previous[1]
            ):
                invalid("Task lifecycle event transition is invalid")
            event_revisions.add(event["recorded_revision"])
            previous_revision = event["recorded_revision"]
            last_events[event["task_id"]] = (current_kind, event["attempt_count"])
    detour_ids: set[str] = set()
    pending_detours = 0
    for detour in detours:
        if (
            type(detour) is not dict
            or set(detour) != {
                "id", "feature_id", "kind", "title", "return_task_id",
                "result", "reported_by_session_id", "created_revision",
                "resolved_revision",
            }
            or not isinstance(detour["id"], str)
            or _CONTINUITY_ID.fullmatch(detour["id"]) is None
            or detour["id"][0] != "D" or detour["id"] not in ids
            or detour["id"] in detour_ids
            or not isinstance(detour["feature_id"], str)
            or detour["feature_id"] not in features
            or detour["kind"] not in ("RELATED", "EXTERNAL")
            or not valid_text(detour["title"], 2048)
            or not isinstance(detour["return_task_id"], str)
            or _CONTINUITY_ID.fullmatch(detour["return_task_id"]) is None
            or detour["return_task_id"][0] != "T"
            or detour["return_task_id"] not in counters
            or type(detour["created_revision"]) is not int
            or not 1 <= detour["created_revision"] <= revision
            or (
                detour["result"] is None
                and (
                    detour["reported_by_session_id"] is not None
                    or detour["resolved_revision"] is not None
                    or detour["feature_id"] not in paused_features
                )
            )
            or (
                detour["result"] is not None
                and (
                    not valid_text(detour["result"], 4096)
                    or not valid_text(detour["reported_by_session_id"], 256)
                    or type(detour["resolved_revision"]) is not int
                    or not detour["created_revision"] < detour["resolved_revision"] <= revision
                )
            )
        ):
            invalid("detour operational history is invalid")
        detour_ids.add(detour["id"])
        if detour["result"] is None:
            pending_detours += 1
    if pending_detours > 1:
        invalid("at most one detour can be unresolved")

    for item in closures:
        if (
            type(item) is not dict
            or set(item) - {"observed_message_id"} not in (
                {"id", "feature_id", "cycle", "revision", "criteria", "session_id"},
                {
                    "id", "feature_id", "cycle", "revision", "criteria",
                    "session_id", "acceptance_id", "basis_revision", "mandate_id",
                },
            )
            or ("observed_message_id" in item and not valid_text(item["observed_message_id"], 256))
            or not _valid_completion_origin(item.get("session_id"), item.get("observed_message_id"))
            or not isinstance(item["id"], str) or _CONTINUITY_ID.fullmatch(item["id"]) is None
            or item["id"][0] != "D" or item["id"] not in ids
            or not isinstance(item["feature_id"], str)
            or item["feature_id"] not in features
            or type(item["cycle"]) is not int or item["cycle"] < 1
            or item["cycle"] > features[item["feature_id"]]["cycle"]
            or type(item["revision"]) is not int or not 1 <= item["revision"] <= revision
            or type(item["criteria"]) is not list
            or any(
                type(criterion) is not dict
                or set(criterion) != {"id", "digest"}
                or not isinstance(criterion["id"], str)
                or _CONTINUITY_ID.fullmatch(criterion["id"]) is None
                or criterion["id"][0] != "C"
                or not isinstance(criterion["digest"], str)
                or re.fullmatch(r"[0-9a-f]{64}", criterion["digest"]) is None
                for criterion in cast(list[object], item["criteria"])
            )
            or len({
                cast(dict[str, object], criterion)["id"]
                for criterion in cast(list[object], item["criteria"])
            }) != len(cast(list[object], item["criteria"]))
            or not isinstance(item["session_id"], str) or not item["session_id"]
            or (
                "acceptance_id" in item
                and (
                    not isinstance(item.get("acceptance_id"), str)
                    or re.fullmatch(r"D-[0-9a-f]{32}", cast(str, item.get("acceptance_id"))) is None
                    or cast(str, item.get("acceptance_id")) not in acceptance_by_id
                    or type(item.get("basis_revision")) is not int
                    or item.get("mandate_id") is not None
                    and not isinstance(item.get("mandate_id"), str)
                    or isinstance(item.get("mandate_id"), str)
                    and item.get("mandate_id") not in mandate_ids
                )
            )
        ):
            invalid("Feature closure history is invalid")
    closure_cycles: dict[tuple[str, int], str] = {}
    closure_id_set: set[str] = set()
    validated_closures = cast(list[ContinuityClosure], cast(object, closures))
    for item in validated_closures:
        key = (item["feature_id"], item["cycle"])
        if key in closure_cycles or item["id"] in closure_id_set:
            invalid("Feature cycle has duplicate closure receipts")
        if "acceptance_id" in item:
            acceptance = acceptance_by_id.get(item["acceptance_id"])
            if acceptance is None:
                invalid("Feature closure does not consume its exact acceptance decision")
            acceptance_revision = acceptance.get("revision")
            acceptance_criteria = acceptance.get("criteria")
            if type(acceptance_revision) is not int or not isinstance(acceptance_criteria, list):
                invalid("Feature closure acceptance data is invalid")
            closure_criteria: list[dict[str, str]] = []
            for criterion in acceptance_criteria:
                if not isinstance(criterion, dict):
                    invalid("Feature closure acceptance criteria are invalid")
                criterion_id = criterion.get("criterion_id")
                criterion_digest = criterion.get("criterion_digest")
                if not isinstance(criterion_id, str) or not isinstance(criterion_digest, str):
                    invalid("Feature closure acceptance criteria are invalid")
                closure_criteria.append({
                    "id": criterion_id,
                    "digest": criterion_digest,
                })
            if (
                item.get("basis_revision") != acceptance.get("basis_revision")
                or item.get("mandate_id") != acceptance["mandate_id"]
                or item["feature_id"] != acceptance["feature_id"]
                or item["cycle"] != acceptance["cycle"]
                or item["revision"] < acceptance_revision
                or item["revision"] == acceptance_revision and item["session_id"] != acceptance["session_id"]
                or item["revision"] == acceptance_revision and (
                    str(item.get("observed_message_id")).startswith("agent-relay:")
                    or str(acceptance.get("observed_message_id")).startswith("agent-relay:")
                ) and item.get("observed_message_id") != acceptance.get("observed_message_id")
                or any(
                    other["feature_id"] == item["feature_id"]
                    and other["cycle"] == item["cycle"]
                    and acceptance_revision < cast(int, other["revision"]) < item["revision"]
                    for other in acceptance_by_id.values()
                )
                or item["criteria"] != closure_criteria
            ):
                invalid("Feature closure does not consume its exact acceptance decision")
        closure_cycles[key] = item["id"]
        closure_id_set.add(item["id"])
    for item in reopens:
        if (
            type(item) is not dict
            or set(item) - {"evolution"} not in (
                {"feature_id", "cycle", "previous_closure_id", "session_id"},
                {
                    "feature_id", "cycle", "previous_closure_id", "session_id",
                    "reason", "revision",
                },
            )
            or (
                "evolution" in item
                and (item["evolution"] is not True or "reason" not in item or "revision" not in item)
            )
            or not isinstance(item["feature_id"], str)
            or item["feature_id"] not in features
            or type(item["cycle"]) is not int or item["cycle"] < 2
            or item["cycle"] > features[item["feature_id"]]["cycle"]
            or item["previous_closure_id"] != closure_cycles.get(
                (item["feature_id"], item["cycle"] - 1),
            )
            or not isinstance(item["session_id"], str) or not item["session_id"]
            or (
                "reason" in item
                and (
                    not valid_text(item.get("reason"), 2048)
                    or type(item.get("revision")) is not int
                    or not 1 <= cast(int, item["revision"]) <= revision
                    or cast(int, item["revision"])
                    <= next(
                        closure["revision"] for closure in validated_closures
                        if closure["id"] == item["previous_closure_id"]
                    )
                )
            )
        ):
            invalid("Feature reopen history is invalid")
    reopen_cycles: set[tuple[str, int]] = set()
    validated_reopens = cast(list[ContinuityReopen], cast(object, reopens))
    for item in validated_reopens:
        key = (item["feature_id"], item["cycle"])
        if key in reopen_cycles:
            invalid("Feature cycle has duplicate reopen records")
        reopen_cycles.add(key)
    _validate_feature_outcomes(features, closure_cycles, reopen_cycles, paused_features, revision, valid_text, invalid)

    if execution is not None:
        if (
            set(execution) != {"task_id", "attempt", "session_id", "status"}
            or not isinstance(execution["task_id"], str)
            or execution["task_id"] not in counters
            or type(execution["attempt"]) is not int or execution["attempt"] < 1
            or not isinstance(execution["session_id"], str) or not execution["session_id"]
            or execution["status"] != "OUTCOME_UNKNOWN"
        ):
            invalid("in-flight Task checkpoint is invalid")
        checked_execution = cast(ContinuityExecution, cast(object, execution))
        checked_attempts = cast(list[ContinuityAttempt], cast(object, attempts))
        active = next((
            item for item in reversed(checked_attempts)
            if item["task_id"] == checked_execution["task_id"]
            and item["attempt"] == checked_execution["attempt"]
        ), None)
        if active is None or active["status"] not in ("STARTED", "OUTCOME_UNKNOWN"):
            invalid("in-flight Task attempt does not match its history")
        owner = identity_metadata.get(execution["task_id"])
        owner_feature = (
            owner.get("feature_id") if isinstance(owner, dict) else None
        )
        current_mandate: dict[str, object] | None = None
        if isinstance(owner_feature, str):
            candidate_mandate = current_mandates.get(owner_feature)
            if isinstance(candidate_mandate, dict):
                current_mandate = candidate_mandate
        if (
            current_mandate is None
            and isinstance(legacy_mandate, dict)
            and legacy_mandate.get("feature_id") == owner_feature
        ):
            current_mandate = cast(dict[str, object], cast(object, legacy_mandate))
        if (
            current_mandate is not None
            and active.get("mandate_id") != current_mandate.get("id")
        ):
            invalid("in-flight Task checkpoint is not bound to its Feature mandate")

    if ("delegation_history" in state or any(
        str(item.get("verdict_message_id", item.get("observed_message_id", ""))).startswith("delegated:")
        for group in (review_decisions, acceptances, closures) for item in cast(list[dict[str, object]], group)
    )):
        from .delegation import validate_history

        try:
            validate_history(cast(ContinuityStateData, cast(object, state)))
        except (ContinuityError, ValueError, TypeError, KeyError, RecursionError) as error:
            raise ContinuityError("CORRUPT_CONTINUITY", "invalid delegation history") from error

    if pending is not None:
        _validate_continuity_journal(state, pending, repository_id, invalid)


def _validate_continuity_journal(
    state: dict[str, object], pending: dict[str, object], repository_id: str | None,
    invalid: Callable[[str], NoReturn],
) -> None:
    if type(pending) is not dict or set(pending) not in (
        {"next_state", "writes"}, {"next_state", "writes", "read_set"},
    ):
        invalid("recovery journal is invalid")
    revision = cast(int, state["revision"])
    document_map = cast(dict[str, object], state["documents"])
    ids = cast(list[object], state["ids"])
    pending_record = cast(dict[str, object], cast(object, pending))
    next_state_value = pending_record["next_state"]
    writes_value = pending_record["writes"]
    if (
        type(next_state_value) is not dict or type(writes_value) is not list
        or cast(dict[str, object], cast(object, next_state_value)).get("revision") != revision + 1
        or cast(dict[str, object], cast(object, next_state_value)).get("pending") is not None
    ):
        invalid("recovery journal next state is inconsistent")
    next_state = cast(dict[str, object], cast(object, next_state_value))
    writes = cast(list[object], writes_value)
    read_set_value = pending_record.get("read_set", {})
    if type(read_set_value) is not dict or any(
        not isinstance(path, str) or path != PROJECT_STACK_PATH and _CONTINUITY_DOC.fullmatch(path) is None
        or (
            digest is not None
            and (
                not isinstance(digest, str)
                or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            )
        )
        for path, digest in cast(dict[str, object], read_set_value).items()
    ):
        invalid("recovery journal read set is invalid")
    validate_continuity_state(
        next_state, repository_id=repository_id, pending_state=True,
    )
    before_events = cast(list[DelegationEvent], state.get("delegation_history", []))
    after_events = cast(list[DelegationEvent], next_state.get("delegation_history", []))
    if before_events != after_events and (
        len(after_events) != len(before_events) + 1 or after_events[:-1] != before_events
        or after_events[-1]["revision"] != revision + 1
        or after_events[-1]["source"] != "DELEGATED" and (
            writes or next_state != {**state, "pending": None, "revision": revision + 1, "delegation_history": after_events}
        )
    ):
        invalid("delegations require an append and owner changes must be isolated")
    previous = cast(list[ApprovalPolicy], state.get("approval_policies", []))
    updated = cast(list[ApprovalPolicy], next_state.get("approval_policies", []))
    if previous != updated and (
        len(updated) != len(previous) + 1 or updated[:-1] != previous
        or updated[-1]["revision"] != revision + 1 or writes
        or next_state != {**state, "pending": None, "revision": revision + 1, "approval_policies": updated}
    ):
        invalid("approval policies require an isolated append")
    before_notes = cast(list[WorkingNote], state.get("working_notes", []))
    after_notes = cast(list[WorkingNote], next_state.get("working_notes", []))
    if before_notes != after_notes and (
        len(after_notes) <= len(before_notes) or after_notes[:len(before_notes)] != before_notes
        or any(n["revision"] != revision + 1 for n in after_notes[len(before_notes):])
        or after_notes[-1]["revision"] != revision + 1 or writes
        or next_state != {**state, "pending": None, "revision": revision + 1, "working_notes": after_notes}
    ):
        invalid("working notes require an isolated append")
    write_digests: dict[str, str] = {}
    write_bases: dict[str, str | None] = {}
    next_documents = cast(dict[str, object], next_state["documents"])
    for item in writes:
        if (
            type(item) is not dict or set(item) != {"path", "before", "content", "sha256"}
            or not isinstance(item["path"], str)
            or item["path"] != PROJECT_STACK_PATH and _CONTINUITY_DOC.fullmatch(item["path"]) is None
            or item["path"] in write_digests
            or (item["before"] is not None and (
                not isinstance(item["before"], str)
                or re.fullmatch(r"[0-9a-f]{64}", item["before"]) is None
            ))
            or not isinstance(item["content"], str)
            or not isinstance(item["sha256"], str)
            or re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is None
        ):
            invalid("recovery journal write is invalid")
        try:
            content_bytes = item["content"].encode("utf-8")
        except UnicodeEncodeError:
            invalid("recovery journal text is not valid UTF-8")
        if len(content_bytes) > 512 * 1024 or sha256(content_bytes).hexdigest() != item["sha256"]:
            invalid("recovery journal document digest or size is invalid")
        write_digests[item["path"]] = item["sha256"]
        write_bases[item["path"]] = item["before"]
    transient_paths = {PROJECT_STACK_PATH}
    before_features = cast(dict[str, ContinuityFeatureIndex], state["features"])
    after_features = cast(dict[str, ContinuityFeatureIndex], next_state["features"])
    for fid, old in before_features.items():
        if "discontinuation" in old and after_features.get(fid) != old:
            invalid("discontinued Features are immutable")
    for fid, new_entry in after_features.items():
        if "discontinuation" not in new_entry or new_entry == before_features.get(fid):
            continue
        old_entry = before_features.get(fid)
        path = "specs/README.md"
        if (
            not old_entry or old_entry["status"] != "OPEN" or state["execution"] is not None
            or new_entry["discontinuation"]["revision"] != revision + 1
            or new_entry != {**old_entry, "status": new_entry["status"], "discontinuation": new_entry["discontinuation"]}
            or set(write_digests) != {path}
            or next_state != {**state, "pending": None, "revision": revision + 1,
                              "features": {**before_features, fid: new_entry},
                              "documents": {**document_map, path: write_digests[path]}}
        ):
            invalid("discontinuation requires an isolated Feature and index transition")
    if PROJECT_STACK_PATH in write_digests and PROJECT_CONSTITUTION_PATH not in document_map and PROJECT_ADOPTION_PATH not in write_digests:
        transient_paths.add(PROJECT_CONSTITUTION_PATH)
    if any(next_documents.get(path) != digest for path, digest in write_digests.items() if path not in transient_paths):
        invalid("recovery journal write is absent from the next document map")
    governance_paths = {PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH}
    existing_archive = document_map.get(PROJECT_ADOPTION_PATH)
    if existing_archive is not None and (
        next_documents.get(PROJECT_ADOPTION_PATH) != existing_archive
        or (
            "read_set" in pending_record
            and read_set_value.get(PROJECT_ADOPTION_PATH) != existing_archive
        )
    ):
        invalid("an adopted journal must retain the exact admitted archive dependency")
    _validate_governed_mandate_journal(
        cast(ContinuityStateData, cast(object, state)), cast(ContinuityStateData, cast(object, next_state)),
        write_digests, write_bases, cast(dict[str, str | None], read_set_value), invalid,
    )
    prior_admissions = cast(list[dict[str, object]], state.get("decision_admissions", []))
    next_admissions = cast(list[dict[str, object]], next_state.get("decision_admissions", []))
    _validate_direct_history_journal(
        cast(ContinuityStateData, cast(object, state)), cast(ContinuityStateData, cast(object, next_state)),
        write_digests, write_bases, cast(dict[str, str | None], read_set_value), invalid,
    )
    prior_constitutions = [item for item in prior_admissions if item.get("kind") == "CONSTITUTION"]
    next_constitutions = [item for item in next_admissions if item.get("kind") == "CONSTITUTION"]
    if PROJECT_STACK_PATH in write_digests and prior_constitutions == next_constitutions:
        index = "specs/README.md"
        if (
            not write_digests.keys() <= {PROJECT_STACK_PATH, PROJECT_CONSTITUTION_PATH, index}
            or any(path not in read_set_value or read_set_value[path] != before for path, before in write_bases.items())
            or PROJECT_CONSTITUTION_PATH in write_bases and write_bases[PROJECT_CONSTITUTION_PATH] is None
            or next_state != {
                **state, "revision": revision + 1, "pending": None,
                "documents": {
                    **document_map,
                    **{path: digest for path, digest in write_digests.items()
                       if path == index or path == PROJECT_CONSTITUTION_PATH and path in document_map},
                },
            }
        ):
            invalid("a Stack journal must preserve unrelated Composed state")
        return
    if prior_constitutions != next_constitutions:
        appended = next_admissions[len(prior_admissions):]
        manual = [item for item in appended if item.get("source") == "MARKDOWN"]
        manual_then_tool = bool(manual) and len(appended) == 2
        if next_constitutions and "adoption_digest" in next_constitutions[-1]:
            governance_paths.add(PROJECT_ADOPTION_PATH)
            if PROJECT_STACK_PATH in write_digests:
                governance_paths.update((PROJECT_STACK_PATH, "specs/README.md"))
                if write_bases[PROJECT_STACK_PATH] is not None:
                    invalid("adoption cannot overwrite an independent Stack")
        if not prior_constitutions and "specs/README.md" in document_map and (
            manual_then_tool or "specs/README.md" in write_digests
        ):
            governance_paths.add("specs/README.md")
        if manual and (
            len(manual) != 1 or not 1 <= len(appended) <= 2
            or next_admissions[:len(prior_admissions)] != prior_admissions
            or next_constitutions[:len(prior_constitutions)] != prior_constitutions
            or any(item.get("revision") != revision + 1 for item in appended)
            or manual_then_tool and (
                appended != next_constitutions[len(prior_constitutions):]
                or appended[0] != manual[0]
                or appended[1].get("source") not in TOOL_DECISION_SOURCES
                or "adoption_digest" in appended[1]
            )
            or not governance_paths <= write_digests.keys()
            or write_bases.get(PROJECT_CONSTITUTION_PATH) is None
            or read_set_value.get(PROJECT_CONSTITUTION_PATH) != write_bases[PROJECT_CONSTITUTION_PATH]
            or (
                next_constitutions[-1].get("source") == "MARKDOWN"
                and write_digests[PROJECT_CONSTITUTION_PATH] != write_bases[PROJECT_CONSTITUTION_PATH]
            )
        ):
            invalid("a Markdown Constitution admission must journal the exact observed document and history")
        if (not manual or manual_then_tool) and (
            not next_constitutions or next_constitutions != [*prior_constitutions, *appended]
            or next_admissions != [*prior_admissions, *appended]
            or not manual and len(appended) != 1
            or next_constitutions[-1].get("revision") != revision + 1
            or write_digests.keys() != governance_paths
            or any(
                read_set_value.get(path) != document_map.get(path)
                for path in governance_paths - {PROJECT_CONSTITUTION_PATH}
                if path != "specs/README.md" or PROJECT_STACK_PATH not in write_digests
            )
            # Notes may change outside Core; still require the exact observed write basis.
            or not manual and (read_set_value.get(PROJECT_CONSTITUTION_PATH) is None)
            != (PROJECT_CONSTITUTION_PATH not in document_map)
            or any(
                cast(dict[str, object], item)["before"] != read_set_value.get(cast(dict[str, str], item)["path"])
                for item in writes
            )
        ):
            invalid("a Constitution journal must append only the authorized admissions and publish the exact project targets")
        expected = {
            **state, "revision": revision + 1, "pending": None,
            "decision_admissions": [*prior_admissions, *appended],
            "ids": [*ids, *(item["id"] for item in appended)],
            "documents": {**document_map, **{path: digest for path, digest in write_digests.items() if path != PROJECT_STACK_PATH}},
        }
        if (not manual or manual_then_tool) and next_state != expected:
            invalid("a Constitution journal must not change unrelated Composed state")
    elif PROJECT_CONSTITUTION_PATH in write_digests or (
        next_documents.get(PROJECT_CONSTITUTION_PATH)
        != document_map.get(PROJECT_CONSTITUTION_PATH)
    ):
        invalid("only a Constitution admission may replace its publication")
    if PROJECT_ADOPTION_PATH not in governance_paths and (
        PROJECT_ADOPTION_PATH in write_digests
        or next_documents.get(PROJECT_ADOPTION_PATH) != document_map.get(PROJECT_ADOPTION_PATH)
    ):
        invalid("only the initial adoption approval may publish adoption history")


def _validate_direct_history_journal(
    state: ContinuityStateData, next_state: ContinuityStateData, writes: dict[str, str],
    bases: dict[str, str | None], reads: dict[str, str | None], invalid: Callable[[str], NoReturn],
) -> None:
    prior = state.get("decision_admissions", [])
    after = next_state.get("decision_admissions", [])
    if not any(item["source"] in _DIRECT_REQUEST_PREFIXES for item in (*prior, *after)):
        return
    if after[:len(prior)] != prior:
        invalid("a recovery journal cannot rewrite Direct history")
    additions = after[len(prior):]
    if not any(item["source"] in _DIRECT_REQUEST_PREFIXES for item in additions):
        return

    entry = additions[0]
    owner, identity = entry["feature_id"], entry["id"]
    if (
        len(additions) != 1 or owner is None or owner not in state["features"]
        or entry["revision"] != state["revision"] + 1 or identity in state["ids"]
    ):
        invalid("a Direct clarification must append one new decision to an existing Feature")
    path = f"specs/{state['features'][owner]['directory']}/decisions.md"
    semantic = next_state.get("semantic_digests", {})
    if (
        writes.keys() != {path} or path not in reads or reads[path] != bases[path]
        or bases[path] != state["documents"].get(path)
        or path not in semantic
    ):
        invalid("a Direct clarification must journal the exact Feature decision document")
    expected = {
        **state, "pending": None, "revision": entry["revision"], "decision_admissions": after,
        "ids": [*state["ids"], identity], "documents": {**state["documents"], **writes},
        "semantic_digests": {**state.get("semantic_digests", {}), path: semantic[path]},
        "identity_metadata": {**state.get("identity_metadata", {}), identity: {
            "kind": "D", "active": True, "digest": entry["content_digest"], "feature_id": owner,
        }},
    }
    if next_state != expected:
        invalid("a Direct clarification cannot change unrelated workflow state")


def _validate_governed_mandate_journal(
    state: ContinuityStateData, next_state: ContinuityStateData, writes: dict[str, str],
    bases: dict[str, str | None], reads: dict[str, str | None], invalid: Callable[[str], NoReturn],
) -> None:
    documents = state["documents"]
    if PROJECT_CONSTITUTION_PATH not in documents:
        return
    next_mandates = next_state.get("mandates", {})
    new = [item for item in next_mandates.values() if item["recorded_revision"] == next_state["revision"]]
    if not new:
        return
    dependencies = {PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH}
    if PROJECT_ADOPTION_PATH in documents:
        dependencies.add(PROJECT_ADOPTION_PATH)
    manual_constitution = any(
        item["revision"] == next_state["revision"] and item["source"] == "MARKDOWN"
        for item in next_state.get("decision_admissions", [])
    )
    if manual_constitution:
        writes = {path: digest for path, digest in writes.items() if path not in dependencies}
        bases = {path: digest for path, digest in bases.items() if path not in dependencies}
    if any(
        path not in reads or path != PROJECT_CONSTITUTION_PATH and reads[path] != documents[path]
        or not manual_constitution and next_state["documents"].get(path) != documents[path]
        for path in dependencies
    ):
        invalid("a new governed mandate must retain exact governance read dependencies")
    mandate = new[0]
    owner = mandate["feature_id"]
    feature = state["features"].get(owner)
    if (
        len(new) != 1 or feature is None or feature["status"] != "OPEN"
        or state["execution"] is not None or owner in state["paused_features"]
    ):
        invalid("governed preparation requires one existing open Feature")
    prefix = f"specs/{feature['directory']}"
    spec, tasks = f"{prefix}/spec.md", f"{prefix}/tasks.md"
    feature_paths = {f"{prefix}/{name}.md" for name in ("spec", "tasks", "plan", "decisions")}
    edited_paths = {path for path in feature_paths if path in reads and reads[path] != documents.get(path)}
    allowed_changes = feature_paths | (dependencies if manual_constitution else set())
    if any(
        path not in allowed_changes and next_state["documents"].get(path) != documents.get(path)
        for path in next_state["documents"].keys() | documents.keys()
    ):
        invalid("a governed mandate cannot change unrelated documents")
    if not writes and not edited_paths:
        return
    allowed = {spec}
    prior_mandates = dict(state.get("mandates", {}))
    legacy_mandate = state.get("mandate")
    if legacy_mandate is not None:
        prior_mandates[legacy_mandate["feature_id"]] = legacy_mandate
    metadata = state.get("identity_metadata", {})
    if mandate["mode"] == "ALL" and not mandate["increments"] and owner not in prior_mandates and not any(
        item["feature_id"] == owner and item["kind"] == "T" and item["active"] for item in metadata.values()
    ):
        allowed.add(tasks)
    if not writes.keys() <= allowed | edited_paths or any(reads.get(path) != before for path, before in bases.items()):
        invalid("a governed mandate may journal only its exact Feature preparation writes")
    mutable = {
        "revision", "pending", "mandate", "mandates", "mandate_history", "documents",
        "semantic_digests", "identity_metadata", "ids", "task_states",
    }
    if manual_constitution:
        mutable.add("decision_admissions")
    if {key: value for key, value in state.items() if key not in mutable} != {
        key: value for key, value in next_state.items() if key not in mutable
    }:
        invalid("a governed preparation journal must not change unrelated Composed state")
    replaced = [prior_mandates[owner]] if owner in prior_mandates else []
    new_tasks = next_state["task_states"].keys() - state["task_states"].keys()
    if edited_paths:
        if (
            next_mandates != {**prior_mandates, owner: mandate}
            or next_state.get("mandate_history") != [*state.get("mandate_history", []), *replaced]
            or next_state["task_states"] != {**state["task_states"], **dict.fromkeys(new_tasks, {"attempts": 0})}
            or any(next_state.get("identity_metadata", {}).get(task_id, {}).get("feature_id") != owner for task_id in new_tasks)
            or any(
                item["feature_id"] != owner
                and next_state.get("identity_metadata", {}).get(identity) != item
                for identity, item in metadata.items()
            )
        ):
            invalid("Markdown admission cannot change unrelated mandates or Task history")
        return
    new_governance_ids = [
        item["id"] for item in next_state.get("decision_admissions", [])
        if item["revision"] == next_state["revision"] and item["source"] == "MARKDOWN"
    ]
    if (
        next_mandates != {**prior_mandates, owner: mandate}
        or next_state.get("mandate_history") != [*state.get("mandate_history", []), *replaced]
        or len(new_tasks) != int(tasks in writes)
        or next_state["task_states"] != {**state["task_states"], **dict.fromkeys(new_tasks, {"attempts": 0})}
        or next_state["ids"] != [*state["ids"], *new_tasks, mandate["id"], *new_governance_ids]
    ):
        invalid("governed preparation cannot change unrelated mandates or Task history")
    mutable_ids = set(new_tasks)
    if spec in writes:
        mutable_ids.update((owner, *(item["id"] for item in mandate["criteria"])))
    for previous, updated, allowed_keys in (
        (metadata, next_state.get("identity_metadata", {}), mutable_ids),
        (state.get("semantic_digests", {}), next_state.get("semantic_digests", {}), set(writes)),
    ):
        if any(
            previous.get(item) != updated.get(item) for item in previous.keys() | updated.keys()
            if item not in allowed_keys
        ):
            invalid("governed preparation cannot change unrelated document metadata")
