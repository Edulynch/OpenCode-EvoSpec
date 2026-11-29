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
from .domain import ContinuityError
from .persistence import JsonValue, RecoveryError
from .workflow import WorkflowService


def encode_error(code: str, detail: str) -> str:
    return _encode({"error": {"code": code, "detail": detail}})


def _encode(value: dict[str, JsonValue]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def execute(root: Path, payload: str) -> str:
    """Execute one Composed JSON request; retired actions fail before filesystem access."""
    try:
        request = decode_request(payload)
        action = parse_action(request)
        validate_action_request(request, action)
        operation, expected_revision, session_id, data = parse_continuity_request(request)
        result = WorkflowService.open(root).continuity(
            operation, expected_revision, session_id, dict(data),
        )
        return _encode({"continuity": cast(JsonValue, result)})
    except ProtocolError as error:
        return encode_error("INVALID_REQUEST", str(error))
    except ContinuityError as error:
        return encode_error(error.code, str(error))
    except RecoveryError as error:
        return encode_error("WORKFLOW_ERROR", str(error))


def main(argv: Sequence[str] | None = None) -> int:
    """Read one request from standard input and print one structured response."""
    values = tuple(sys.argv[1:] if argv is None else argv)
    if not values:
        root = Path(".")
    elif len(values) == 2 and values[0] == "--root":
        root = Path(values[1])
    else:
        raise ProtocolError("usage: evospec.agent_protocol [--root PATH]")
    try:
        payload = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError as error:
        response = encode_error("INVALID_REQUEST", str(error))
    else:
        response = execute(root, payload)
    sys.stdout.buffer.write((response + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())