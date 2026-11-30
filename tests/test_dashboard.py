from __future__ import annotations

import http.client
import json
import select
import shutil
import socket
import subprocess
import threading
import time
import unittest
from pathlib import Path
from typing import BinaryIO, Callable, NamedTuple, cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from evospec.dashboard import DEFAULT_HOST, create_server
from evospec.domain import ContinuityError
from evospec.persistence import FileOperations
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory

_READ_SESSION = "evospec:read-only-status"
_SETUP_SESSION = "dashboard-test-session"


def _specify(workflow: WorkflowService) -> dict[str, object]:
    return workflow.continuity("specify", 0, _SETUP_SESSION, {
        "title": "Dashboard Feature",
        "outcome": "The Composed status is visible.",
        "criteria": [{
            "description": "The focused dashboard checks pass.",
            "check_kind": "python-unittest",
            "check_target": "tests.test_dashboard",
        }],
        "increments": [{"title": "Read status", "outcome": "Show current Composed status."}],
        "tasks": [{
            "title": "Render the status projection",
            "description": "Keep status separate from acceptance and evidence.",
            "increment_index": 0,
            "criteria": [0],
        }],
        "plan": "Read the canonical Composed status projection.",
    })


def _revision(result: dict[str, object]) -> int:
    revision = result["revision"]
    if type(revision) is not int:
        raise AssertionError("Composed revision must be an integer")
    return revision


def _files(root: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }


class _SseFrame(NamedTuple):
    event: str | None
    data: str
    comments: tuple[str, ...]


class _EventStream:
    def __init__(self, host: str, port: int) -> None:
        self._socket = socket.create_connection((host, port), timeout=1.0)
        self._socket.settimeout(1.0)
        self._reader: BinaryIO = self._socket.makefile("rb")

    def open(self) -> tuple[int, dict[str, str]]:
        self._socket.sendall(b"".join((
            b"GET /api/events HTTP/1.1\r\n",
            f"Host: {DEFAULT_HOST}:{self._socket.getpeername()[1]}\r\n".encode("ascii"),
            b"Accept: text/event-stream\r\nConnection: keep-alive\r\n\r\n",
        )))
        status_line = self._readline().split(" ", 2)
        if len(status_line) < 2:
            raise AssertionError("SSE response did not include an HTTP status")
        headers: dict[str, str] = {}
        while line := self._readline():
            name, separator, value = line.partition(":")
            if not separator:
                raise AssertionError(f"malformed SSE response header: {line!r}")
            headers[name.lower()] = value.strip()
        return int(status_line[1]), headers

    def wait_for(self, predicate: Callable[[_SseFrame], bool], timeout: float = 2.0) -> _SseFrame:
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            readable, _, _ = select.select((self._socket,), (), (), min(remaining, 0.25))
            if not readable:
                continue
            frame = self._read_frame()
            if predicate(frame):
                return frame
        raise AssertionError("timed out waiting for an SSE frame")

    def next_frame(self, timeout: float = 2.0) -> _SseFrame:
        return self.wait_for(lambda _frame: True, timeout)

    def close(self) -> None:
        try:
            self._reader.close()
        finally:
            self._socket.close()

    def _read_frame(self) -> _SseFrame:
        event: str | None = None
        data: list[str] = []
        comments: list[str] = []
        while True:
            line = self._readline()
            if not line:
                if event is not None or data or comments:
                    return _SseFrame(event, "\n".join(data), tuple(comments))
                raise AssertionError("SSE connection closed before a frame arrived")
            if line.startswith(":"):
                comments.append(line[1:].lstrip())
                continue
            field, separator, value = line.partition(":")
            if not separator:
                raise AssertionError(f"malformed SSE frame line: {line!r}")
            if value.startswith(" "):
                value = value[1:]
            if field == "event":
                event = value
            elif field == "data":
                data.append(value)

    def _readline(self) -> str:
        line = self._reader.readline()
        return "" if not line else line.decode("utf-8").rstrip("\r\n")


class _FailSecondReplace(FileOperations):
    def __init__(self) -> None:
        self.count = 0

    def replace(self, source: Path, target: Path) -> None:
        self.count += 1
        if self.count == 2:
            raise OSError("injected dashboard fixture publication failure")
        super().replace(source, target)


class DashboardTests(unittest.TestCase):
    def _start_server(self, root: Path):
        server = create_server(root, 0)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        return server, thread, f"http://{DEFAULT_HOST}:{server.server_port}"

    def _stop_server(self, server, thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join()

    def test_fresh_context_is_explicit_and_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            before = _files(root)
            server, thread, base = self._start_server(root)
            try:
                with urlopen(f"{base}/api/context") as response:
                    payload = json.loads(response.read())
                    self.assertEqual(response.status, 200)
                self.assertEqual(payload, {"mode": "COMPOSED", "status": "UNINITIALIZED"})
                self.assertNotIn("revision", payload)
                self.assertFalse((root / ".evospec").exists())
            finally:
                self._stop_server(server, thread)
            self.assertEqual(_files(root), before)

    def test_get_returns_the_composed_projection_and_remains_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workflow = WorkflowService.open(root)
            _specify(workflow)
            expected = workflow.continuity("status", None, _READ_SESSION)
            before = _files(root)
            server, thread, base = self._start_server(root)
            try:
                with urlopen(f"{base}/api/context") as response:
                    payload = json.loads(response.read())
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_type(), "application/json")
                with urlopen(f"{base}/api/context") as response:
                    self.assertEqual(json.loads(response.read()), expected)
                self.assertEqual(payload, expected)
                self.assertEqual(payload["mode"], "COMPOSED")
                self.assertEqual(payload["revision"], expected["revision"])
                self.assertNotIn("initialization_state", payload)
                self.assertNotIn("accepted_slice", payload)
                with self.assertRaises(HTTPError) as unknown:
                    urlopen(f"{base}/missing")
                self.assertEqual(unknown.exception.code, 404)
                self.assertEqual(json.loads(unknown.exception.read()), {"error": "endpoint not found"})
                for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD"):
                    with self.subTest(method=method), self.assertRaises(HTTPError) as write:
                        urlopen(Request(f"{base}/api/context", method=method))
                    self.assertEqual(write.exception.code, 405)
                    self.assertEqual(write.exception.headers["Allow"], "GET")
                    if method != "HEAD":
                        self.assertEqual(json.loads(write.exception.read()), {"error": "dashboard is read-only"})
            finally:
                self._stop_server(server, thread)
            self.assertEqual(_files(root), before)
            self.assertFalse((root / ".evospec" / "state.json").exists())

    def test_legacy_corrupt_and_mixed_authority_fail_closed_without_writes(self) -> None:
        cases = ("legacy-marker", "corrupt-composed", "mixed")
        for case in cases:
            with self.subTest(case=case), TemporaryDirectory() as temporary:
                root = Path(temporary)
                if case == "legacy-marker":
                    marker = root / ".evospec" / "state.json"
                    marker.parent.mkdir()
                    marker.write_bytes(b"not-json legacy marker")
                elif case == "corrupt-composed":
                    marker = root / ".evospec" / "continuity.json"
                    marker.parent.mkdir()
                    marker.write_bytes(b"not-json continuity")
                else:
                    _specify(WorkflowService.open(root))
                    marker = root / ".evospec" / "state.json"
                    marker.write_bytes(b"historical bytes preserved")
                before = _files(root)
                server, thread, base = self._start_server(root)
                try:
                    with self.assertRaises(HTTPError) as rejected:
                        urlopen(f"{base}/api/context")
                    self.assertEqual(rejected.exception.code, 409 if case != "corrupt-composed" else 500)
                    error = json.loads(rejected.exception.read())["error"]
                    self.assertIn("MIXED_AUTHORITY" if case != "corrupt-composed" else "CORRUPT_CONTINUITY", error)
                finally:
                    self._stop_server(server, thread)
                self.assertEqual(_files(root), before)

    def test_pending_publication_status_is_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ContinuityError) as failed_publish:
                _specify(WorkflowService.open(root, _FailSecondReplace()))
            self.assertEqual(failed_publish.exception.code, "RECOVERY_INCOMPLETE")
            before = _files(root)
            server, thread, base = self._start_server(root)
            try:
                with urlopen(f"{base}/api/context") as response:
                    payload = json.loads(response.read())
                    self.assertEqual(response.status, 200)
                self.assertEqual(payload["mode"], "COMPOSED")
                self.assertEqual(payload["status"], "RECOVERY_REQUIRED")
                self.assertIn("revision", payload)
            finally:
                self._stop_server(server, thread)
            self.assertEqual(_files(root), before)

    def test_revision_events_follow_composed_reads_and_stay_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workflow = WorkflowService.open(root)
            initial = _specify(workflow)
            before = _files(root)
            server, thread, _base = self._start_server(root)
            stream = _EventStream(DEFAULT_HOST, server.server_port)
            try:
                status, headers = stream.open()
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("content-type", "").split(";", 1)[0], "text/event-stream")
                initial_frame = stream.wait_for(lambda frame: frame.event == "revision")
                self.assertEqual(json.loads(initial_frame.data), {"revision": initial["revision"]})
                heartbeat = stream.next_frame()
                self.assertIsNone(heartbeat.event)
                self.assertTrue(heartbeat.comments)
                self.assertEqual(_files(root), before)

                changed = workflow.continuity("plan", _revision(initial), _SETUP_SESSION, {"plan": "Updated Composed plan."})
                changed_frame = stream.wait_for(lambda frame: frame.event == "revision" and json.loads(frame.data) == {"revision": changed["revision"]})
                self.assertEqual(json.loads(changed_frame.data), {"revision": changed["revision"]})
                after_change = _files(root)
                heartbeat = stream.next_frame()
                self.assertIsNone(heartbeat.event)
                self.assertTrue(heartbeat.comments)
                self.assertEqual(_files(root), after_change)
            finally:
                stream.close()
                self._stop_server(server, thread)

    def test_same_revision_document_drift_notifies_and_refreshes_read_only_projection(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workflow = WorkflowService.open(root)
            initial = _specify(workflow)
            feature = initial["selected_feature"]
            if not isinstance(feature, dict):
                raise AssertionError("specify response must select a Feature object")
            feature_data = cast(dict[str, object], feature)
            directory = feature_data.get("directory")
            if not isinstance(directory, str):
                raise AssertionError("selected Feature must include its directory")
            spec_path = root / "specs" / directory / "spec.md"
            original_spec = spec_path.read_text(encoding="utf-8")
            before = _files(root)
            server, thread, base = self._start_server(root)
            stream = _EventStream(DEFAULT_HOST, server.server_port)
            try:
                self.assertEqual(stream.open()[0], 200)
                first = stream.wait_for(lambda frame: frame.event == "revision")
                self.assertEqual(json.loads(first.data), {"revision": initial["revision"]})

                spec_path.write_text(
                    original_spec.replace(
                        "The Composed status is visible.",
                        "The Composed status remains visible after source drift.",
                    ),
                    encoding="utf-8",
                )
                changed_files = _files(root)
                changed_frame = stream.wait_for(
                    lambda frame: frame.event == "revision"
                    and json.loads(frame.data) == {"revision": initial["revision"]},
                )
                self.assertEqual(json.loads(changed_frame.data), {"revision": initial["revision"]})

                with urlopen(f"{base}/api/context") as response:
                    changed = json.loads(response.read())
                self.assertEqual(changed["revision"], initial["revision"])
                self.assertEqual(changed["status"], "DOCUMENT_RECONCILIATION_REQUIRED")
                self.assertNotEqual(changed["document_changes"], initial["document_changes"])
                self.assertEqual(_files(root), changed_files)
            finally:
                stream.close()
                self._stop_server(server, thread)

    def test_reconnected_and_independent_event_clients_start_at_the_current_revision(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workflow = WorkflowService.open(root)
            current = _specify(workflow)
            current = workflow.continuity("plan", _revision(current), _SETUP_SESSION, {"plan": "Revision two."})
            server, thread, _base = self._start_server(root)
            streams = [_EventStream(DEFAULT_HOST, server.server_port) for _ in range(2)]
            try:
                for stream in streams:
                    self.assertEqual(stream.open()[0], 200)
                    frame = stream.wait_for(lambda item: item.event == "revision")
                    self.assertEqual(json.loads(frame.data), {"revision": current["revision"]})
                streams[0].close()
                changed = workflow.continuity("plan", _revision(current), _SETUP_SESSION, {"plan": "Revision three."})
                latest = streams[1].wait_for(lambda frame: frame.event == "revision" and json.loads(frame.data) == {"revision": changed["revision"]})
                self.assertEqual(json.loads(latest.data), {"revision": changed["revision"]})
            finally:
                for stream in streams:
                    stream.close()
                self._stop_server(server, thread)

    def test_event_stream_converges_to_latest_rapid_composed_revision(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workflow = WorkflowService.open(root)
            initial = _specify(workflow)
            server, thread, _base = self._start_server(root)
            stream = _EventStream(DEFAULT_HOST, server.server_port)
            reconnected = _EventStream(DEFAULT_HOST, server.server_port)
            try:
                self.assertEqual(stream.open()[0], 200)
                first = stream.wait_for(lambda frame: frame.event == "revision")
                self.assertEqual(json.loads(first.data), {"revision": initial["revision"]})

                intermediate = workflow.continuity(
                    "plan", _revision(initial), _SETUP_SESSION,
                    {"plan": "Rapid Composed revision two."},
                )
                latest = workflow.continuity(
                    "plan", _revision(intermediate), _SETUP_SESSION,
                    {"plan": "Rapid Composed revision three."},
                )
                self.assertGreater(_revision(latest), _revision(intermediate))
                changed = stream.wait_for(
                    lambda frame: frame.event == "revision"
                    and json.loads(frame.data) == {"revision": latest["revision"]},
                )
                self.assertEqual(json.loads(changed.data), {"revision": latest["revision"]})

                stream.close()
                self.assertEqual(reconnected.open()[0], 200)
                current = reconnected.wait_for(lambda frame: frame.event == "revision")
                self.assertEqual(json.loads(current.data), {"revision": latest["revision"]})
            finally:
                stream.close()
                reconnected.close()
                self._stop_server(server, thread)

    def test_events_route_rejects_mutating_requests(self) -> None:
        with TemporaryDirectory() as temporary:
            server, thread, base = self._start_server(Path(temporary))
            try:
                with self.assertRaises(HTTPError) as write:
                    urlopen(Request(f"{base}/api/events", method="POST"), timeout=1.0)
                self.assertEqual(write.exception.code, 405)
                self.assertEqual(write.exception.headers["Allow"], "GET")
                self.assertEqual(json.loads(write.exception.read()), {"error": "dashboard is read-only"})
            finally:
                self._stop_server(server, thread)

    def test_static_shell_assets_and_event_lifecycle_are_packaged(self) -> None:
        with TemporaryDirectory() as temporary:
            server, thread, base = self._start_server(Path(temporary))
            try:
                for path, content_type in (("/", "text/html"), ("/dashboard.css", "text/css"), ("/dashboard.js", "application/javascript")):
                    with self.subTest(path=path), urlopen(f"{base}{path}") as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.headers.get_content_type(), content_type)
                        self.assertTrue(response.read())
            finally:
                self._stop_server(server, thread)
        from importlib.resources import files
        source = files("evospec").joinpath("resources", "dashboard", "dashboard.js").read_text(encoding="utf-8")
        shell = files("evospec").joinpath("resources", "dashboard", "index.html").read_text(encoding="utf-8")
        self.assertIn('<details id="technical-inspection"', shell)
        self.assertIn('new EventSource("/api/events")', source)
        self.assertIn('addEventListener("revision"', source)
        self.assertIn('addEventListener("pagehide"', source)
        self.assertNotIn("project_context", source)
        self.assertNotIn("accepted_slice", source)

    def test_node_dashboard_projection_regressions(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required for the dependency-free dashboard UI regressions")
        completed = subprocess.run(
            (node, "--test", str(Path(__file__).with_name("dashboard_acceptance_index.test.mjs"))),
            capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_get_rejects_invalid_host_before_serving_context_events_or_assets(self) -> None:
        with TemporaryDirectory() as temporary:
            server, thread, _base = self._start_server(Path(temporary))
            try:
                port = server.server_port
                for path in ("/api/context", "/api/events", "/dashboard.css"):
                    for host in ("127.0.0.2", f"127.0.0.1:{port + 1}", f"user@127.0.0.1:{port}"):
                        with self.subTest(path=path, host=host):
                            status, content_type, body = self._get_with_host(port, path, (host,))
                            self.assertEqual(status, 400)
                            self.assertEqual(content_type, "application/json")
                            self.assertEqual(json.loads(body), {"error": "invalid Host header"})
                status, content_type, body = self._get_with_host(port, "/api/context", (f"localhost:{port}",))
                self.assertEqual(status, 200)
                self.assertEqual(content_type, "application/json")
                self.assertEqual(json.loads(body), {"mode": "COMPOSED", "status": "UNINITIALIZED"})
            finally:
                self._stop_server(server, thread)

    def _get_with_host(self, port: int, path: str, hosts: tuple[str, ...]) -> tuple[int, str, bytes]:
        connection = http.client.HTTPConnection(DEFAULT_HOST, port, timeout=1.0)
        try:
            connection.putrequest("GET", path, skip_host=True)
            for host in hosts:
                connection.putheader("Host", host)
            connection.endheaders()
            response = connection.getresponse()
            return response.status, response.headers.get_content_type(), response.read()
        finally:
            connection.close()
