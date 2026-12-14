from __future__ import annotations

import io
import json
import unittest
from email.message import Message
from urllib.error import HTTPError
from unittest.mock import patch

from evospec import update


def _release() -> dict[str, object]:
    return {
        "tag_name": "v0.10.0",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-01T12:00:00Z",
        "html_url": "https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.10.0",
    }


class UpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.opened = self.enterContext(patch("evospec.update.urlopen"))
        self.response = self.opened.return_value.__enter__.return_value
        self.response.geturl.return_value = update._LATEST
        self.response.read.return_value = json.dumps(_release()).encode()
        spawn = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("update spawned a process")))
        self.addCleanup(spawn.assert_not_called)

    def test_newer_release_prints_exact_manual_commands_in_order(self) -> None:
        output = io.StringIO()
        self.assertEqual(update.check_update("0.9.99", output), 0)
        self.assertEqual(output.getvalue().splitlines(), [
            "EvoSpec 0.9.99 is installed. Stable release 0.10.0 is available.",
            "To update a Git-tag install, close running EvoSpec processes and run:",
            "uv tool install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.10.0",
            "After installation succeeds, refresh all registered integrations in the per-user index from any directory:",
            "evospec integrate update",
        ])
        self.opened.assert_called_once()
        invocation = self.opened.call_args
        assert invocation is not None
        request = invocation.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/Edulynch/OpenCode-EvoSpec/releases/latest")
        self.assertEqual(request.get_method(), "GET")

    def test_current_or_ahead_reports_status_without_commands(self) -> None:
        for current, state in (("0.10.0", "up to date"), ("0.11.0", "ahead of the latest stable release")):
            with self.subTest(current=current):
                output = io.StringIO()
                self.assertEqual(update.check_update(current, output), 0)
                self.assertEqual(output.getvalue(), f"EvoSpec {current} is {state} (latest stable: 0.10.0).\n")

    def test_unavailable_release_or_network_failure_prints_no_commands(self) -> None:
        for error, message in (
            (HTTPError(update._LATEST, 404, "", Message(), None), "HTTP 404"),
            (HTTPError(update._LATEST, 429, "", Message(), None), "HTTP 429"),
            (TimeoutError(), "Could not reach GitHub"),
        ):
            with self.subTest(message=message):
                self.opened.side_effect = error
                output = io.StringIO()
                self.assertEqual(update.check_update("0.9.2", output), 2)
                self.assertIn(message, output.getvalue())
                self.assertNotIn("uv tool install", output.getvalue())
                self.assertNotIn("evospec integrate update", output.getvalue())

    def test_invalid_release_metadata_never_becomes_a_command(self) -> None:
        invalid: tuple[dict[str, object], ...] = (
            {"draft": True}, {"prerelease": True}, {"draft": 0}, {"tag_name": "v0.10.0-rc.1"},
            {"tag_name": "v0.10.0\nuntrusted"}, {"tag_name": "v00.10.0"}, {"tag_name": None},
            {"html_url": "https://example.org/release"}, {"published_at": None},
        )
        payloads = [json.dumps({**_release(), **fields}).encode() for fields in invalid]
        for index, payload in enumerate((*payloads, b"malformed JSON", b"[]", b" " * (update._MAX_RELEASE_BYTES + 1))):
            with self.subTest(case=index):
                self.response.read.return_value = payload
                output = io.StringIO()
                self.assertEqual(update.check_update("0.9.2", output), 2)
                self.assertEqual(output.getvalue(), "ERROR GitHub returned invalid or non-stable EvoSpec release data.\n")

    def test_response_at_an_unexpected_final_url_is_not_read(self) -> None:
        self.response.geturl.return_value = "https://example.org/release"
        output = io.StringIO()
        self.assertEqual(update.check_update("0.9.2", output), 2)
        self.response.read.assert_not_called()
        self.assertNotIn("uv tool install", output.getvalue())
