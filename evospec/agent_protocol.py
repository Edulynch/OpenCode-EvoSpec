"""Execute provider-neutral Composed requests over ``WorkflowService``."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from .agent_protocol_schema import (
    ProtocolError,
    decode_request,
    parse_action,
    parse_continuity_request,
    validate_action_request,
)
from .continuity_status import completion_continuity_result
from .domain import ContinuityError
from .persistence import JsonValue, RecoveryError
from .version import runtime_version
from .workflow import WorkflowService

# Leave headroom under the host's typical 50 KiB cap for mixed workflow/decision status.
_INLINE_DECISION_RESPONSE_BYTES = 48 * 1024

def encode_error(code: str, detail: str) -> str:
    return _encode({"error": {"code": code, "detail": detail}})


def _encode(value: dict[str, JsonValue]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def execute(
    root: Path, payload: str, *, opencode_observed: bool = False, compact: bool = False,
    completion: bool = False,
) -> str:
    """Execute one Composed JSON request; retired actions fail before filesystem access."""
    try:
        request = decode_request(payload)
        action = parse_action(request)
        validate_action_request(request, action)
        operation, expected_revision, session_id, data = parse_continuity_request(request)
        if completion and (compact or operation not in ("status", "complete")):
            raise ProtocolError("the OpenCode completion projection requires status or complete")
        if operation in ("accept", "close"):
            raise ProtocolError("separate acceptance and closure are not wire operations; use native Complete")
        if operation == "complete" and not (completion and opencode_observed):
            raise ProtocolError("complete requires the dedicated native command route")
        phase = data.get("decision_phase")
        if opencode_observed and not (
            phase == "apply" and operation in ("constitution", "stack", "clarify", "adopt")
            or operation in ("review_decision", "complete", "discontinue", "approval_policy")
            or operation == "verify" and data.get("check_kind") == "observed-shell"
        ):
            raise ProtocolError("the OpenCode route is restricted to permission-gated decisions")
        result = WorkflowService.open(root).continuity(
            operation, expected_revision, session_id, dict(data),
            opencode_observed=opencode_observed, compact=compact,
        )
        if completion:
            result = completion_continuity_result(result)
        response = _encode({"continuity": cast(JsonValue, result)})
        if (
            len(response) >= _INLINE_DECISION_RESPONSE_BYTES
            and "features" in result and result.get("current_decisions")
        ):
            # Keep existing Feature status intact when only the added page would overflow.
            result["current_decisions"] = []
            result["decision_next_offset"] = 0
            response = _encode({"continuity": cast(JsonValue, result)})
        return response
    except ProtocolError as error:
        return encode_error("INVALID_REQUEST", str(error))
    except ContinuityError as error:
        return encode_error(error.code, str(error))
    except RecoveryError as error:
        return encode_error("WORKFLOW_ERROR", str(error))


def main(argv: Sequence[str] | None = None) -> int:
    """Read one request from standard input and print one structured response."""
    try:
        runtime_version()
    except (OSError, ValueError) as error:
        response = encode_error("INVALID_RUNTIME_IDENTITY", str(error))
        sys.stdout.buffer.write((response + "\n").encode("utf-8"))
        return 2
    values = tuple(sys.argv[1:] if argv is None else argv)
    flags = values[2:]
    if len(set(flags)) != len(flags) or set(flags) - {
        "--opencode-observed-decision", "--opencode-compact", "--opencode-completion",
    }:
        raise ProtocolError("unsupported agent protocol host flag")
    if not values:
        root = Path(".")
    elif len(values) >= 2 and values[0] == "--root":
        root = Path(values[1])
    else:
        raise ProtocolError("usage: evospec.agent_protocol [--root PATH]")
    try:
        payload = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError as error:
        response = encode_error("INVALID_REQUEST", str(error))
    else:
        response = execute(
            root, payload,
            opencode_observed="--opencode-observed-decision" in flags,
            compact="--opencode-compact" in flags,
            completion="--opencode-completion" in flags,
        )
    sys.stdout.buffer.write((response + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
