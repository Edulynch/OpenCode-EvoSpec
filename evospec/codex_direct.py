"""One bounded Codex shell request. Only confirm can open a local review."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import TextIO

from .agent_protocol_schema import ProtocolError, decode_request
from .codex_tools import Project, codex_projection
from .domain import ContinuityError
from .opencode_integration import project_directory_id
from .persistence import IntegrationRegistryError, JsonValue, RecoveryError

_MAX_DATA = 1024 * 1024


def _data(payload: str) -> dict[str, JsonValue]:
    try:
        if payload == "-":
            source = getattr(sys.stdin, "buffer", None)
            if source is None:
                raise ProtocolError("expected binary stdin for --data -")
            raw: bytes = source.read(_MAX_DATA + 1)
        else:
            raw = payload.encode()
        if len(raw) > _MAX_DATA:
            raise ProtocolError("Direct data exceeds 1 MiB")
        data = decode_request(raw.decode())
        # JSON escapes can represent lone surrogates and exponents can overflow.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        return data
    except (ValueError, RecursionError) as error:
        raise ProtocolError("invalid UTF-8 JSON object") from error


def run(name: str, operation: str, revision: int | None, payload: str, output: TextIO) -> int:
    """Keep the interactive command separate from the shared tool dispatch."""
    try:
        root = Path.cwd().resolve(strict=True)
        project = Project(root, project_directory_id(root), "direct")
        data = _data(payload)
        if name == "confirm":
            from .direct_confirmation import confirm

            result = confirm(project, operation, revision, data)
        else:
            result = project.call({
                "name": name,
                "_meta": {"threadId": os.environ.get("CODEX_THREAD_ID")},
                "arguments": {"operation": operation, "expected_revision": revision, "data": data},
            })
        print(json.dumps({"continuity": codex_projection(result, direct=True)}, ensure_ascii=False), file=output)
        return 0
    except ContinuityError as error:
        code, detail = error.code, str(error)
        if code == "WRITE_PERMISSION_DENIED":
            detail = (
                "Cannot write the continuity journal. Open this same project as a writable Codex workspace "
                "or request write access to it. Run evospec direct read status before retrying."
            )
    except ProtocolError as error:
        code, detail = "INVALID_REQUEST", str(error)
    except (IntegrationRegistryError, RecoveryError, OSError, RuntimeError, ValueError):
        code, detail = "WORKFLOW_ERROR", "check evospec doctor"
    print(json.dumps({"error": {"code": code, "detail": detail}}), file=output)
    return 2
