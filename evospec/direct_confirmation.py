"""One explicit local review of a fresh Codex Direct Feature clarification.

Only the trusted process that displayed the proposal can present its single-use
object to the Core. Nothing in the CLI JSON is a receipt or a UI observation.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
import re
from threading import local
from time import monotonic
from uuid import uuid4

from .agent_protocol_schema import ProtocolError
from .codex_tools import Project, _session
from .domain import ContinuityError
from .persistence import JsonValue
from .workflow import WorkflowService


@dataclass(frozen=True)
class Review:
    project: Project
    session: str
    revision: int
    feature: str
    title: str
    question: str
    decision: str
    document: str
    binding: str
    expires: float

    def fields(self) -> dict[str, object]:
        return {
            "decision_scope": "FEATURE", "feature_id": self.feature,
            "question": self.question, "decision": self.decision,
        }

    def check(self) -> None:
        self.project.check()
        if self.project.transport != "direct" or self.session != _thread() or monotonic() >= self.expires:
            raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "local review expired or the context changed")


@dataclass(frozen=True)
class _Grant:
    review: Review
    message: str
    process: int
    token: object

    def payload(self) -> dict[str, object]:
        return {
            **self.review.fields(), "decision_phase": "apply",
            "decision_observation": {"binding": self.review.binding, "message_id": self.message},
        }


class _State(local):
    grant: _Grant | None = None


_state = _State()


def _thread() -> str:
    return _session({"threadId": os.environ.get("CODEX_THREAD_ID")})


def consume(
    token: object, root: Path, session: str, operation: str, revision: int | None, data: dict[str, object],
) -> Callable[[], None]:
    """Consume before validation, including on failed publication. Never accept a serialized value."""
    grant, _state.grant = _state.grant, None
    if grant is None or token is not grant.token or grant.process != os.getpid():
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "no matching local confirmation")
    review = grant.review
    if (
        operation != "clarify" or type(revision) is not int or revision != review.revision
        or session != review.session or root != review.project.root or data != grant.payload()
    ):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "the local confirmation does not match this proposal")
    review.check()
    return review.check


def _text(value: object) -> str:
    # No elision, hidden line breaks, control characters, or bidirectional overrides.
    if not isinstance(value, str) or not value or value.strip() != value or not value.isprintable():
        raise ProtocolError("local review requires visible, single-line text without surrounding whitespace")
    return value


def _preview(
    core: WorkflowService, session: str, revision: int, fields: dict[str, object],
) -> dict[str, object]:
    preview = core.continuity("clarify", revision, session, {**fields, "decision_phase": "preview"})
    proposal = preview.get("decision_proposal")
    if not isinstance(proposal, dict):
        raise ProtocolError("missing clarification proposal")
    return dict(proposal)


def _review(review: Review) -> bool:
    if os.name != "nt":
        return False
    try:
        from ._private_desktop import Unavailable, show

        try:
            return show(review)
        except Unavailable as error:
            raise ContinuityError(
                "CONFIRMATION_REQUIRED", f"Private review unavailable ({error}). Nothing was recorded.",
            ) from error
    except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
        return False


def confirm(
    project: Project, operation: str, revision: int | None, data: dict[str, JsonValue],
) -> dict[str, object]:
    """Ask once. Recompute the entire proposal after returning, then let Core fence the write."""
    if operation != "clarify" or type(revision) is not int or revision < 1:
        raise ProtocolError("confirm requires clarify and an exact positive revision")
    if (
        set(data) - {"feature_id", "question", "decision", "decision_scope", "decision_phase"}
        or data.get("decision_scope", "FEATURE") != "FEATURE" or data.get("decision_phase", "apply") != "apply"
    ):
        raise ProtocolError("confirm only supports a new Feature clarification")
    if project.transport != "direct":
        raise ContinuityError("INVALID_PROJECT", "a Direct project is required")
    project.check()
    session = _thread()
    feature = _text(data.get("feature_id"))
    question = _text(data.get("question"))
    decision = _text(data.get("decision"))
    fields: dict[str, object] = {
        "feature_id": feature, "decision_scope": "FEATURE", "question": question, "decision": decision,
    }
    core = WorkflowService.open(project.root)
    proposal = _preview(core, session, revision, fields)
    paths = proposal.get("target_paths")
    binding = _text(proposal.get("binding"))
    if (
        not isinstance(paths, list) or len(paths) != 2 or paths[0] != ".evospec/continuity.json"
        or not re.fullmatch(r"specs/[^/\\]+/decisions\.md", _text(paths[1]))
        or proposal != {**fields, "basis_revision": revision, "supersedes": None, "binding": binding, "target_paths": paths}
    ):
        raise ContinuityError("CONFIRMATION_REQUIRED", "reconcile changes before reviewing a single clarification")
    subject = core.continuity("review", revision, session, {"feature_id": feature}).get("review_feature")
    if not isinstance(subject, dict) or subject.get("id") != feature:
        raise ProtocolError("cannot identify the Feature for local review")
    review = Review(
        project, session, revision, feature, _text(subject.get("title")), question, decision, paths[1],
        binding, monotonic() + 60,
    )
    _text(str(project.root))
    if _state.grant is not None or _review(review) is not True:
        raise ContinuityError(
            "CONFIRMATION_REQUIRED", "Private review cancelled, expired or unavailable. Nothing was recorded.",
        )
    review.check()
    if _preview(core, session, revision, review.fields()) != proposal:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "the reviewed proposal changed")
    grant = _Grant(review, "codex-direct-local:" + uuid4().hex, os.getpid(), object())
    _state.grant = grant
    try:
        return core.continuity(
            "clarify", revision, session, grant.payload(), direct_confirmation=grant.token, compact=True,
        )
    finally:
        _state.grant = None
