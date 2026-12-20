"""Deterministic private-review tests. Never activate a desktop or generate user input."""

from __future__ import annotations

from contextlib import nullcontext
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch

from evospec import _private_desktop as win
from evospec._direct_window import Window, _Press
from evospec.direct_confirmation import Review, _review
from evospec.domain import ContinuityError


class PrivateDesktopTests(unittest.TestCase):
    def test_only_a_valid_press_release_pair_counts(self) -> None:
        for sequence in (
            [(0x202, True, 0)], [(0x201, True, 0)], [(0x111, True, 0)], [(0xF5, True, 0)],
            [(0x201, True, 0), (0x202, False, 1)], [(0x201, False, 0), (0x202, True, 1)],
            [(0x201, True, 0), (0x202, True, 5)], [(0x201, True, 1), (0x202, True, 0)],
        ):
            with self.subTest(sequence=sequence):
                press = _Press()
                for event, allowed, instant in sequence:
                    press.observe(event, allowed, instant)
                self.assertFalse(press.complete)
        press = _Press()
        press.observe(0x201, True, 2)
        press.observe(0x202, True, 2.1)
        self.assertTrue(press.complete)

    def test_button_does_not_accept_commands_or_interrupted_clicks(self) -> None:
        for interruption in (0x1F, 0x215, 0x08):
            window = Mock()
            window.top, window.ok, window.press = 10, 11, _Press()
            window.cancelled = False
            window._mouse.return_value = True
            for handle, msg in [(10, 0x111), (11, 0xF5), (11, 0x201), (11, interruption), (11, 0x202)]:
                Window._watch(window, handle, msg, 1, 0, 1, 0)
            self.assertFalse(window.press.complete)
            self.assertFalse(window.cancelled)
            Window._watch(window, 10, 0x111, 2, 0, 1, 0)
            self.assertTrue(window.cancelled)

    def test_mouse_requires_foreground_visible_target_and_local_origin(self) -> None:
        window = Mock()
        window.armed = True
        window.ok, window.top = 11, 10
        window.front.return_value, window.at.return_value = 10, 11
        window.sent.return_value = 0
        window.enabled.return_value = window.cursor.return_value = window._intact.return_value = True
        with patch("evospec._direct_window._Input") as source, patch("evospec._direct_window.c.byref"):
            source.return_value.device = 2
            source.return_value.origin = 1
            self.assertTrue(Window._mouse(window))
            for name, result in (("front", 3), ("at", 0), ("sent", 1), ("enabled", False), ("_intact", False)):
                with patch.object(window, name, return_value=result):
                    self.assertFalse(Window._mouse(window))
            for device, origin in ((0, 0), (1, 1), (2, 2), (2, 4)):
                source.return_value.device, source.return_value.origin = device, origin
                self.assertFalse(Window._mouse(window))

    def test_cleanup_waits_only_for_denied_references_then_checks_all_rights(self) -> None:
        desk = Mock()
        desk.open.return_value = None
        with patch.object(win.c, "get_last_error", create=True, side_effect=[5, 5, 2]), \
                patch.object(win, "sleep") as wait:
            win._Desktop.retired(desk, "private")
        self.assertEqual(wait.call_count, 2)
        desk.probe.assert_called_once_with("private", 2)

    def test_cleanup_rejects_timeout_unexpected_errors_and_reopened_handles(self) -> None:
        for handle, error in ((None, 5), (None, 6), (42, 0)):
            desk = Mock()
            desk.open.return_value = handle
            with patch.object(win.c, "get_last_error", create=True, return_value=error), \
                    patch.object(win, "monotonic", side_effect=[0, 4]), self.assertRaises(OSError):
                win._Desktop.retired(desk, "private")
            desk.probe.assert_not_called()
            if handle:
                desk.close.assert_called_once_with(handle)

    def test_restore_does_not_disturb_other_desktops(self) -> None:
        for active, live, expected in ((1, True, True), (3, True, False), (2, False, False)):
            desktop = Mock()
            desktop.active.side_effect = lambda handle: handle == active
            desktop.live.return_value = live
            self.assertIs(win._Desktop.restore(desktop, 1, 2), expected)
            desktop.switch.assert_not_called()

    def test_restore_rechecks_the_target_before_retrying(self) -> None:
        desktop = Mock()
        desktop.live.return_value = True
        desktop.active.side_effect = [False, True, False, True, True, False]
        with patch.object(win, "sleep"):
            self.assertTrue(win._Desktop.restore(desktop, 1, 2))
        self.assertEqual(desktop.switch.call_count, 2)
        self.assertEqual([c.args for c in desktop.switch.call_args_list], [(1,), (1,)])

    def test_guardian_recovery_never_approves_an_interrupted_review(self) -> None:
        for alive in (False, True):
            desktop = Mock()
            desktop.restore.return_value = True
            desktop.active.side_effect = lambda handle: handle == 2
            with patch.object(win, "_ready"), patch.object(win, "sleep"), \
                    patch.object(win, "monotonic", side_effect=[0, 1, 2, 60]):
                self.assertFalse(win._recover(desktop, 1, 2, lambda: alive))
            desktop.restore.assert_called_once_with(1, 2)

    def test_watchdog_must_check_both_routes_on_the_active_desktop(self) -> None:
        desktop = Mock()
        desktop.name.return_value = "temporary"
        desktop.active.side_effect = [True, True, False, True]
        desktop.restore.return_value = True
        with patch.object(win, "_ready") as ready, patch.object(win, "sleep"):
            self.assertTrue(win._recover(desktop, 1, 2, lambda: True))
        self.assertEqual(desktop.probe.call_args_list, [
            call("temporary", 5), call("temporary", 5, by_input=True),
        ])
        ready.assert_called_once()
        desktop.restore.assert_called_once_with(1, 2)

    def test_guardian_does_not_arm_on_an_invalid_handshake(self) -> None:
        for count, signal in ((0, b"R"), (-1, b"R"), (2, b"RR"), (1, b"Y"), (1, b"")):
            guard = Mock()
            guard.stdout.read.return_value = signal
            with patch.object(win, "_available", return_value=count), self.assertRaises(OSError):
                win._acknowledged(guard, 0)

    def test_no_desktop_for_a_project_owned_recovery_script_or_frozen_launcher(self) -> None:
        review = Mock()
        review.project.root = Path(win.__file__).resolve().parent
        with patch.object(win, "_Desktop") as create:
            with self.assertRaises(OSError):
                win.show(review)
            with patch.object(win.sys, "frozen", True, create=True), self.assertRaises(OSError):
                win.show(review)
            create.assert_not_called()

    def test_ready_and_return_are_required_even_after_a_positive_signal(self) -> None:
        for failure in ("seal", "crash", "return", "focus", "guard", "handshake", "cleanup", None):
            with self.subTest(failure=failure):
                desk, guard, panel = Mock(), Mock(), Mock()
                desk.thread = 1
                desk.original.return_value = nullcontext(1)
                desk.create.return_value = nullcontext(2)
                desk.active.side_effect = [True, True, True, True, False, True]
                desk.live.return_value = True
                guard.poll.return_value = None
                if failure == "seal":
                    desk.seal.side_effect = OSError()
                elif failure == "crash":
                    panel.review.side_effect = RuntimeError()
                elif failure == "return":
                    desk.restore.return_value = False
                elif failure == "focus":
                    desk.active.side_effect = [True, True, False, True, False, True]
                elif failure == "guard":
                    guard.poll.return_value = 1
                elif failure == "cleanup":
                    desk.retired.side_effect = OSError("untrusted details")
                panel.review.return_value = True
                review = Mock(spec=Review, project=Mock(root=Path.cwd() / "consumer"))
                with patch.object(win, "_Desktop", return_value=desk), \
                        patch.object(win, "_acknowledged") as ack, patch.object(win, "_exclusive", return_value=nullcontext()), \
                        patch.object(win, "_watchdog", return_value=nullcontext(guard)), \
                        patch("evospec._direct_window.Window", return_value=nullcontext(panel)):
                    if failure == "handshake":
                        ack.side_effect = OSError()
                    if failure in (None, "focus"):
                        self.assertIs(win.show(review), failure is None)
                    else:
                        with self.assertRaises(win.Unavailable) as error:
                            win.show(review)
                        if failure == "cleanup":
                            self.assertEqual(str(error.exception), "private desktop cleanup")
                    if failure == "handshake":
                        panel.review.assert_not_called()
                if failure in ("seal", "guard"):
                    desk.switch.assert_not_called()
                else:
                    desk.restore.assert_called_once_with(1, 2)

    def test_unavailable_stage_reports_no_project_data_or_native_error(self) -> None:
        with patch.object(os, "name", "nt"), \
                patch.object(win, "show", side_effect=win.Unavailable("private desktop cleanup")), \
                self.assertRaises(ContinuityError) as refused:
            _review(Mock(spec=Review))
        self.assertEqual(refused.exception.code, "CONFIRMATION_REQUIRED")
        self.assertIn("private desktop cleanup", str(refused.exception))
        self.assertIn("Nothing was recorded", str(refused.exception))

    def test_non_windows_hosts_leave_the_review_pending(self) -> None:
        with patch.object(os, "name", "posix"), patch.object(win, "show") as show:
            self.assertFalse(_review(Mock(spec=Review)))
            show.assert_not_called()
