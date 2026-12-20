"""A bounded native Windows prompt. Only the button's own mouse events can accept."""

from __future__ import annotations

from collections.abc import Callable
import ctypes as c
from ctypes import wintypes as w
from math import ceil
from time import monotonic, sleep
from types import TracebackType

from ._private_desktop import api, require
from .direct_confirmation import Review


class _Input(c.Structure):
    _fields_ = [("device", w.DWORD), ("origin", w.DWORD)]


class _Press:
    def __init__(self) -> None:
        self.down: float | None = None
        self.complete = False

    def observe(self, message: int, allowed: bool, now: float) -> None:
        if message == 0x201:  # WM_LBUTTONDOWN
            self.down = now if allowed else None
        else:
            if message == 0x202 and allowed and self.down is not None and 0 <= now - self.down <= 4:
                self.complete = True
            self.down = None


class Window:
    """Create and measure everything before switching. Refuse content that cannot fit."""

    def __init__(self, request: Review) -> None:
        self.request = request
        self.top = self.ok = self.cancel = self.timer = 0
        self.fonts: list[int] = []
        self.labels: dict[int, str] = {}
        self.press = _Press()
        self.cancelled = self.armed = False
        self.es = api("kernel32", "GetUserDefaultLangID", w.WORD)() & 0x3ff == 0x0a
        self.scale = api("user32", "GetDpiForSystem", w.UINT)() / 96
        self.module = api("kernel32", "GetModuleHandleW", w.HMODULE, w.LPCWSTR)(None)
        self.create = api("user32", "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                          c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HANDLE, w.HINSTANCE, w.LPVOID)
        self.visible = api("user32", "IsWindowVisible", w.BOOL, w.HWND)
        self.enabled = api("user32", "IsWindowEnabled", w.BOOL, w.HWND)
        self.front = api("user32", "GetForegroundWindow", w.HWND)
        self.origin = api("user32", "GetCurrentInputMessageSource", w.BOOL, w.LPVOID)
        self.sent = api("user32", "InSendMessageEx", w.DWORD, w.LPVOID)
        self.cursor = api("user32", "GetCursorPos", w.BOOL, w.LPVOID)
        self.at = api("user32", "WindowFromPoint", w.HWND, w.POINT)
        self.caption = api("user32", "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
        self.send = api("user32", "SendMessageW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.default = api("comctl32", "DefSubclassProc", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        callback = getattr(c, "WINFUNCTYPE")(
            c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM, c.c_size_t, c.c_size_t,
        )
        self.handler = callback(self._watch)

    def _px(self, n: int) -> int:
        return round(n * self.scale)

    def _font(self, height: int, bold: bool) -> int:
        create = api("gdi32", "CreateFontW", w.HANDLE, *([c.c_int] * 5), *([w.DWORD] * 8), w.LPCWSTR)
        font = create(-self._px(height), 0, 0, 0, 600 if bold else 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        require(font)
        self.fonts.append(font)
        return font

    def _measure(self, text: str, font: int, width: int) -> int:
        dc = api("user32", "GetDC", w.HDC, w.HWND)(None)
        require(dc)
        select = api("gdi32", "SelectObject", w.HANDLE, w.HDC, w.HANDLE)
        previous = select(dc, font)
        try:
            require(previous)
            rect = w.RECT(0, 0, width, 0)
            draw = api("user32", "DrawTextW", c.c_int, w.HDC, w.LPCWSTR, c.c_int, w.LPVOID, w.UINT)
            # CALCRECT | NOPREFIX | WORDBREAK. Refuse an unbreakable overwide line.
            require(draw(dc, text, -1, c.byref(rect), 0xC10))
            require(0 < rect.right <= width)
            return rect.bottom + self._px(4)
        finally:
            select(dc, previous)
            api("user32", "ReleaseDC", c.c_int, w.HWND, w.HDC)(None, dc)

    def _child(
        self, text: str, font: int, x: int, y: int, width: int, height: int, button: int = 0,
    ) -> int:
        style = 0x50000000  # WS_CHILD | WS_VISIBLE
        if not button:
            style |= 0x80  # SS_NOPREFIX, keep ampersands visible.
        elif button == 1:
            style |= 0x08000000  # WS_DISABLED until the prompt has been visible.
        child = self.create(0, "BUTTON" if button else "STATIC", text, style,
                            x, y, width, height, self.top, button, self.module, None)
        require(child)
        self.send(child, 0x30, font, 1)  # WM_SETFONT
        if text:
            self.labels[child] = text
        return child

    def _build(self) -> None:
        px = self._px
        regular, bold, heading = self._font(15, False), self._font(16, True), self._font(21, True)
        metrics = api("user32", "GetSystemMetrics", c.c_int, c.c_int)
        sw, sh = metrics(0), metrics(1)
        width = min(px(720), sw - px(100))
        require(width >= px(540))
        item = self.request
        lines = [
            (item.title, heading),
            (str(item.project.root), regular),
            (f"{item.feature}    /    " + ("Revisión " if self.es else "Revision ") + str(item.revision), regular),
            ("Pregunta" if self.es else "Question", bold),
            (item.question, regular),
            ("Decisión que se guardará" if self.es else "Decision to save", bold),
            (item.decision, regular),
            ("Archivos afectados" if self.es else "Affected files", bold),
            (".evospec/continuity.json", regular),
            (item.document, regular),
            ("Un clic guarda esta aclaración al volver. Esc cancela." if self.es
             else "One click saves this clarification after returning. Esc cancels.", regular),
        ]
        heights = [self._measure(text, font, width) for text, font in lines]
        margin, gap, button = px(24), px(8), px(42)
        height = sum(heights) + gap * len(lines) + 2 * margin + button + px(12)
        style = 0x82C80000  # POPUP | CLIPCHILDREN | CAPTION | SYSMENU
        rect = w.RECT(0, 0, width + 2 * margin, height)
        require(api("user32", "AdjustWindowRect", w.BOOL, w.LPVOID, w.DWORD, w.BOOL)(c.byref(rect), style, False))
        outer_w, outer_h = rect.right - rect.left, rect.bottom - rect.top
        require(outer_w <= sw and outer_h <= sh - px(12))
        caption = "EvoSpec Direct  ·  " + ("Revisión privada experimental" if self.es else "Experimental private review")
        self.top = self.create(0, "#32770", caption, style, (sw - outer_w) // 2, (sh - outer_h) // 2,
                               outer_w, outer_h, None, None, self.module, None)
        require(self.top)
        y = margin
        for (text, font), h in zip(lines, heights, strict=True):
            self._child(text, font, margin, y, width, h)
            y += h + gap
        y += px(12)
        self.timer = self._child("", regular, margin, y + gap, width - px(370), button - gap)
        self.cancel = self._child("Cancelar" if self.es else "Cancel", regular,
                                  margin + width - px(344), y, px(120), button, 2)
        self.ok = self._child("Confirmar decisión" if self.es else "Confirm decision", bold,
                              margin + width - px(212), y, px(212), button, 1)
        subclass = api("comctl32", "SetWindowSubclass", w.BOOL, w.HWND, w.LPVOID, c.c_size_t, c.c_size_t)
        for handle in (self.top, self.ok):
            require(subclass(handle, self.handler, 1, 0))
        api("user32", "ShowWindow", w.BOOL, w.HWND, c.c_int)(self.top, 1)
        api("user32", "UpdateWindow", w.BOOL, w.HWND)(self.top)
        require(self._intact() and not self.enabled(self.ok))

    def _intact(self) -> bool:
        for handle, text in self.labels.items():
            n = len(text.encode("utf-16-le")) // 2
            buf = c.create_unicode_buffer(n + 2)
            if not self.visible(handle) or self.caption(handle, buf, len(buf)) != n or buf.value != text:
                return False
        return True

    def _mouse(self) -> bool:
        source, point = _Input(), w.POINT()
        return bool(
            self.armed and self.origin(c.byref(source)) and source.device == 2 and source.origin == 1
            and not self.sent(None) and self.enabled(self.ok) and self.front() == self.top
            and self.cursor(c.byref(point)) and self.at(point) == self.ok and self._intact()
        )

    def _watch(self, hwnd: int, message: int, wp: int, lp: int, index: int, context: int) -> int:
        try:
            if hwnd == self.top:
                if self.armed and message == 0x06 and wp & 0xFFFF == 0:  # WA_INACTIVE
                    self.cancelled = True
                if message == 0x10 or (message == 0x111 and wp & 0xFFFF == 2):
                    self.cancelled = True
                    return 0
                if message == 0x111:  # No WM_COMMAND can ever agree to the proposal.
                    return 0
            elif message in (0x201, 0x202):
                self.press.observe(message, self._mouse(), monotonic())
            elif message in (0x1F, 0x215, 0x08):  # Cancel, capture lost, focus lost.
                self.press.down = None
        except Exception:
            self.cancelled = True  # Never let an exception cross the Win32 callback.
        return self.default(hwnd, message, wp, lp)

    def review(self, deadline: float, active: Callable[[], bool]) -> bool:
        peek = api("user32", "PeekMessageW", w.BOOL, w.LPVOID, w.HWND, w.UINT, w.UINT, w.UINT)
        translate = api("user32", "TranslateMessage", w.BOOL, w.LPVOID)
        dispatch = api("user32", "DispatchMessageW", c.c_ssize_t, w.LPVOID)
        set_text = api("user32", "SetWindowTextW", w.BOOL, w.HWND, w.LPCWSTR)
        enable = api("user32", "EnableWindow", w.BOOL, w.HWND, w.BOOL)
        api("user32", "SetForegroundWindow", w.BOOL, w.HWND)(self.top)
        api("user32", "SetFocus", w.HWND, w.HWND)(self.cancel)
        start = monotonic()
        last = 0
        msg = w.MSG()
        while not self.cancelled and active() and monotonic() < deadline:
            # Bound each batch so a busy queue cannot suppress cancellation or the deadline.
            for _ in range(32):
                if not peek(c.byref(msg), None, 0, 0, 1):
                    break
                if msg.message == 0x12 or (msg.message == 0x100 and msg.wParam == 27):
                    return False
                translate(c.byref(msg))
                dispatch(c.byref(msg))
                if self.cancelled:
                    return False
            if self.front() != self.top:
                if self.armed or monotonic() - start > 2:
                    return False
            elif not self.armed and monotonic() - start >= 0.8:
                require(self._intact() and active())
                enable(self.ok, True)
                self.armed = True
            if self.press.complete:
                return self.armed and not self.cancelled and self.front() == self.top and self._intact()
            seconds = ceil(deadline - monotonic())
            if seconds != last:
                remaining = "Regreso en" if self.es else "Return in"
                require(set_text(self.timer, f"{remaining} {seconds} s"))
                last = seconds
            sleep(0.02)
        return False

    def _close(self) -> None:
        self.armed = False
        if self.top:
            api("user32", "DestroyWindow", w.BOOL, w.HWND)(self.top)
        for font in self.fonts:
            api("gdi32", "DeleteObject", w.BOOL, w.HANDLE)(font)

    def __enter__(self) -> Window:
        try:
            self._build()
        except BaseException:
            self._close()
            raise
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None,
    ) -> None:
        self._close()
