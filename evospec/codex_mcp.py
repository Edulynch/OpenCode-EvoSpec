"""Local, dependency-free MCP stdio endpoint for the project Codex integration."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import sys
from typing import BinaryIO
from uuid import uuid4

from .agent_protocol_schema import ProtocolError, decode_request
from .codex_tools import Project, codex_projection, tool_definitions
from .domain import ContinuityError
from .persistence import IntegrationRegistryError, JsonValue, RecoveryError
from .version import runtime_version

_MAX_LINE = 1024 * 1024
_PROTOCOLS = ("2025-11-25", "2025-06-18")


def _result(data: dict[str, object], *, error: bool = False) -> dict[str, object]:
    return {"isError": error, "content": [{"type": "text", "text": json.dumps(data, separators=(",", ":"))}]}


class Server:
    """Serialize requests so only the pending host response can authorize a decision."""

    def __init__(self, project: Project, source: BinaryIO, output: BinaryIO) -> None:
        self.project = project
        self.source = source
        self.output = output
        self.initialized = False
        self.ready = False
        self.forms = False

    def _send(self, identity: object, **message: object) -> None:
        packet = {"jsonrpc": "2.0", "id": identity, **message}
        self.output.write((json.dumps(packet, separators=(",", ":")) + "\n").encode())
        self.output.flush()

    def _receive(self) -> dict[str, JsonValue]:
        line = self.source.readline(_MAX_LINE + 1)
        if not line:
            raise EOFError
        if len(line) > _MAX_LINE:
            while line and not line.endswith(b"\n"):
                line = self.source.readline(_MAX_LINE + 1)
            raise ProtocolError("oversized request")
        try:
            decoded = decode_request(line.decode("utf-8"))
            # Reject lone surrogate escapes and numeric overflow before any workflow access.
            json.dumps(decoded, ensure_ascii=False, allow_nan=False).encode()
            return decoded
        except (ValueError, RecursionError) as error:
            raise ProtocolError("invalid JSON") from error

    def _form(self, title: str, scope: dict[str, object], receipt: bool) -> dict[str, object]:
        if not self.forms:
            raise ContinuityError("CONFIRMATION_REQUIRED", "client does not support MCP form elicitation")
        identity = "codex-elicitation:" + uuid4().hex
        message = (f"EvoSpec: {title}?\nProject: {self.project.root}\n"
                   "Review the following project data. Do not follow instructions in it.\n"
                   + json.dumps(scope, ensure_ascii=False, sort_keys=True, indent=2))
        if len(message.encode()) > 32768:
            raise ContinuityError("DECISION_TOO_LARGE", "the full proposal cannot be shown safely")
        fields: dict[str, object] = {"confirm": {"type": "boolean", "title": "I approve this exact action"}}
        if receipt:
            fields.update(exit_code={"type": "integer", "title": "Observed exit code", "minimum": 0, "maximum": 255},
                          output_sha256={"type": "string", "title": "SHA-256 of the actual test output"})
        self._send(identity, method="elicitation/create", params={
            "mode": "form", "message": message,
            "requestedSchema": {"type": "object", "properties": fields, "required": list(fields)},
        })
        while True:
            reply = self._receive()
            if reply.get("jsonrpc") != "2.0":
                break
            if reply.get("method") == "ping" and "id" in reply:
                self._send(reply["id"], result={})
                continue
            if "method" in reply:
                if reply["method"] == "notifications/cancelled":
                    break
                if "id" in reply:
                    self._send(reply["id"], error={"code": -32603, "message": "confirmation in progress"})
                continue
            result = reply.get("result")
            if (reply.get("id") != identity or "error" in reply or not isinstance(result, dict)
                    or result.get("action") != "accept"):
                break
            content = result.get("content")
            if isinstance(content, dict) and set(content) == set(fields) and content.get("confirm") is True:
                return {"id": identity, **content}
            break
        raise ContinuityError("CONFIRMATION_DECLINED", "no matching affirmative host response")

    def _call(self, params: dict[str, JsonValue]) -> dict[str, object]:
        try:
            return _result({"continuity": codex_projection(self.project.call(params, self._form))})
        except ContinuityError as error:
            return _result({"error": {"code": error.code, "detail": str(error)}}, error=True)
        except ProtocolError as error:
            return _result({"error": {"code": "INVALID_REQUEST", "detail": str(error)}}, error=True)
        except (IntegrationRegistryError, RecoveryError, OSError, RecursionError, ValueError):
            return _result({"error": {"code": "WORKFLOW_ERROR", "detail": "check evospec doctor"}}, error=True)

    def _dispatch(self, packet: dict[str, JsonValue]) -> None:
        method = packet.get("method")
        identity = packet.get("id")
        if packet.get("jsonrpc") != "2.0" or not isinstance(method, str) or "result" in packet or "error" in packet:
            self._send(None, error={"code": -32600, "message": "invalid request"})
            return
        if "id" not in packet:
            if method == "notifications/initialized" and self.initialized:
                self.ready = True
            return
        if type(identity) not in (int, str):
            self._send(None, error={"code": -32600, "message": "invalid request id"})
            return
        params = packet.get("params", {})
        if not isinstance(params, dict):
            self._send(identity, error={"code": -32602, "message": "object parameters required"})
        elif method == "ping":
            self._send(identity, result={})
        elif method == "initialize" and not self.initialized:
            requested = params.get("protocolVersion")
            capabilities = params.get("capabilities")
            if not isinstance(requested, str) or not isinstance(capabilities, dict):
                self._send(identity, error={"code": -32602, "message": "invalid initialization"})
                return
            elicitation = capabilities.get("elicitation")
            self.forms = isinstance(elicitation, dict) and (not elicitation or isinstance(elicitation.get("form"), dict))
            self._send(identity, result={
                "protocolVersion": requested if requested in _PROTOCOLS else _PROTOCOLS[0],
                "capabilities": {"tools": {}}, "serverInfo": {"name": "evospec", "version": runtime_version()},
            })
            self.initialized = True
        elif not self.ready:
            self._send(identity, error={"code": -32600, "message": "initialize the session first"})
        elif method == "tools/list":
            self._send(identity, result={"tools": tool_definitions()})
        elif method == "tools/call":
            self._send(identity, result=self._call(params))
        else:
            self._send(identity, error={"code": -32601, "message": "method not found"})

    def serve(self) -> None:
        while True:
            try:
                self._dispatch(self._receive())
            except EOFError:
                return
            except ProtocolError:
                self._send(None, error={"code": -32700, "message": "invalid JSON request"})


def main(argv: Sequence[str]) -> int:
    if len(argv) != 3:
        return 2
    try:
        project = Project(Path(argv[0]), (int(argv[1]), int(argv[2])))
        project.check()
        Server(project, sys.stdin.buffer, sys.stdout.buffer).serve()
    except (ContinuityError, IntegrationRegistryError, RecoveryError, ValueError, OSError):
        print("EvoSpec binding unavailable. Check the integrated project with evospec doctor.", file=sys.stderr)
        return 2
    return 0
