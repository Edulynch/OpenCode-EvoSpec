"""Private Windows desktop for one local review.

Also runs as a small, isolated recovery process. It has no proposal, decision
channel or project access requirement. Its only transition is back to Default.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from .direct_confirmation import Review


_HANDLE = w.HANDLE
_PTR = c.c_void_p
_DWORD = w.DWORD
_BOOL = w.BOOL
_NAME = re.compile(r"EvoSpecReview[0-9a-f]{32}")
_REVIEW_SECONDS = 35
_WATCHDOG_SECONDS = _REVIEW_SECONDS + 4
_SWITCH_READ = 0x0101  # DESKTOP_SWITCHDESKTOP | DESKTOP_READOBJECTS
_DACL = 4


def api(dll: str, name: str, result: object, *args: object) -> Callable[..., int]:
    # Load only system libraries. Native modules are never loaded by ordinary requests.
    library = getattr(c, "WinDLL")(dll, winmode=0x800, use_last_error=True)
    fn = getattr(library, name)
    fn.restype = result
    fn.argtypes = args
    return fn


def require(value: object) -> None:
    if not value:
        raise OSError("private desktop unavailable")


class Unavailable(OSError):
    """A fixed diagnostic stage, never native error text or user data."""


@contextmanager
def _during(step: str) -> Iterator[None]:
    try:
        yield
    except Unavailable:
        raise
    except (AttributeError, OSError, RuntimeError, ValueError) as error:
        raise Unavailable(step) from error


class _Attributes(c.Structure):
    _fields_ = [("size", _DWORD), ("descriptor", _PTR), ("inherit", _BOOL)]


@contextmanager
def _descriptor(permissions: str) -> Iterator[c.c_void_p]:
    raw = _PTR()
    convert = api("advapi32", "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                  _BOOL, w.LPCWSTR, _DWORD, _PTR, _PTR)
    require(convert(permissions, 1, c.byref(raw), None))
    try:
        yield raw
    finally:
        api("kernel32", "LocalFree", _PTR, _PTR)(raw)


class _Desktop:
    def __init__(self) -> None:
        self.info = api("user32", "GetUserObjectInformationW", _BOOL, _HANDLE, c.c_int, _PTR, _DWORD, _PTR)
        self.close = api("user32", "CloseDesktop", _BOOL, _HANDLE)
        self.switch = api("user32", "SwitchDesktop", _BOOL, _HANDLE)
        self.attach = api("user32", "SetThreadDesktop", _BOOL, _HANDLE)
        self.open = api("user32", "OpenDesktopW", _HANDLE, w.LPCWSTR, _DWORD, _BOOL, _DWORD)
        self.console = api("kernel32", "WTSGetActiveConsoleSessionId", _DWORD)
        self.state = api("wtsapi32", "WTSQuerySessionInformationW", _BOOL, _HANDLE, _DWORD, _DWORD, _PTR, _PTR)
        self.free = api("wtsapi32", "WTSFreeMemory", None, _PTR)
        session = _DWORD()
        pid = api("kernel32", "GetCurrentProcessId", _DWORD)()
        require(api("kernel32", "ProcessIdToSessionId", _BOOL, _DWORD, _PTR)(pid, c.byref(session)))
        self.session = session.value
        tid = api("kernel32", "GetCurrentThreadId", _DWORD)()
        self.thread = api("user32", "GetThreadDesktop", _HANDLE, _DWORD)(tid)
        station = api("user32", "GetProcessWindowStation", _HANDLE)()
        require(self.name(station).casefold() == "winsta0" and self.name(self.thread).casefold() == "default")

    def live(self) -> bool:
        if self.session in (0, 0xFFFFFFFF) or self.console() != self.session:
            return False
        data, size = _PTR(), _DWORD()
        if not self.state(None, self.session, 8, c.byref(data), c.byref(size)):  # WTSConnectState
            return False
        try:
            return bool(data.value and size.value == 4 and _DWORD.from_address(data.value).value == 0)
        finally:
            self.free(data)

    def name(self, handle: int) -> str:
        buf = c.create_unicode_buffer(512)
        require(handle and self.info(handle, 2, buf, c.sizeof(buf), None))
        return buf.value

    def active(self, handle: int) -> bool:
        state = _BOOL()
        require(self.info(handle, 6, c.byref(state), c.sizeof(state), None))  # UOI_IO
        return bool(state.value)

    @contextmanager
    def original(self) -> Iterator[int]:
        require(self.live() and self.active(self.thread))
        old = api("user32", "OpenInputDesktop", _HANDLE, _DWORD, _BOOL, _DWORD)(0, False, _SWITCH_READ)
        require(old)
        try:
            require(self.active(old) and self.name(old).casefold() == "default")
            yield old
        finally:
            require(self.close(old))

    def probe(self, name: str, error: int, *, by_input: bool = False) -> None:
        open_input = api("user32", "OpenInputDesktop", _HANDLE, _DWORD, _BOOL, _DWORD)
        for right in (1, 2, 8, 0x80, 0x100):
            handle = open_input(0, False, right) if by_input else self.open(name, 0, False, right)
            if handle:
                self.close(handle)
                raise OSError("private desktop can be reopened")
            require(getattr(c, "get_last_error")() == error)

    @contextmanager
    def create(self, name: str) -> Iterator[int]:
        self.probe(name, 2)  # The random name must not refer to any existing object.
        create = api("user32", "CreateDesktopW", _HANDLE, w.LPCWSTR, _PTR, _PTR, _DWORD, _DWORD, _PTR)
        # Bootstrap only an empty object. Give the owner the DACL and object
        # rights needed to admit the read-only guard and seal it, never the
        # ability to reopen it for switching, creating windows or installing hooks.
        with _descriptor("D:P(A;;GA;;;SY)(A;;0x00060081;;;OW)") as sd:
            attrs = _Attributes(c.sizeof(_Attributes), sd, False)
            private = create(name, None, None, 0, 0x10000000, c.byref(attrs))
        require(private)
        try:
            require(self.name(private) == name and not self.active(private))
            yield private
        finally:
            require(self.close(private))

    def seal(self, private: int, name: str) -> None:
        require(self.name(private) == name and not self.active(private))
        with _descriptor("D:P(A;;GA;;;SY)(A;;RC;;;OW)") as sd:
            change = api("user32", "SetUserObjectSecurity", _BOOL, _HANDLE, _PTR, _PTR)
            require(change(private, c.byref(_DWORD(_DACL)), sd))
        self.probe(name, 5)  # Access denied even by name, before the panel is shown.

    def retired(self, name: str) -> None:
        # The window manager can keep its own references briefly after a visible
        # switch. Wait only on ACCESS_DENIED, never accept a reopened object.
        deadline = monotonic() + 3
        while True:
            handle = self.open(name, 0, False, 1)
            if handle:
                self.close(handle)
                raise OSError("private desktop still accessible")
            error = getattr(c, "get_last_error")()
            if error == 2:  # ERROR_FILE_NOT_FOUND
                self.probe(name, 2)
                return
            require(error == 5 and monotonic() < deadline)
            sleep(0.03)

    def restore(self, old: int, private: int) -> bool:
        # Do not switch away from another app's desktop, lock screen or UAC.
        for _ in range(8):
            if not self.live():
                return False
            if self.active(old):
                return not self.active(private)
            if not self.active(private):
                return False
            self.switch(old)
            sleep(0.04)
        return self.live() and self.active(old) and not self.active(private)


def _available(stream: int) -> int:
    if sys.platform != "win32":
        return -1
    import msvcrt

    count = _DWORD()
    peek = api("kernel32", "PeekNamedPipe", _BOOL, _HANDLE, _PTR, _DWORD, _PTR, _PTR, _PTR)
    if not peek(msvcrt.get_osfhandle(stream), None, 0, None, c.byref(count), None):
        return -1
    return count.value


def _recover(desktop: _Desktop, old: int, private: int, alive: Callable[[], bool]) -> bool:
    deadline = monotonic() + 20  # Bound setup even if the parent stops responding.
    seen = False
    while alive():
        if desktop.active(private):
            if not seen:
                deadline = monotonic() + _WATCHDOG_SECONDS
                desktop.probe(desktop.name(private), 5)
                desktop.probe(desktop.name(private), 5, by_input=True)
                require(desktop.active(private))
                _ready()
                seen = True
        elif seen or not desktop.active(old):
            break
        if monotonic() >= deadline:
            break
        sleep(0.04)
    # Success means the parent restored Default itself after a witnessed switch.
    returned = seen and desktop.active(old)
    return desktop.restore(old, private) and returned


def _ready() -> None:
    sys.stdout.buffer.write(b"R")
    sys.stdout.buffer.flush()


def _guardian() -> int:
    name = sys.stdin.buffer.readline(80).decode("ascii").rstrip("\n")
    require(_NAME.fullmatch(name))
    desktop = _Desktop()
    with desktop.original() as old:
        private = desktop.open(name, 0, False, 1)
        require(private)
        try:
            require(desktop.name(private) == name and not desktop.active(private))
            _ready()
            return 0 if _recover(desktop, old, private, lambda: _available(sys.stdin.fileno()) == 0) else 1
        finally:
            if desktop.active(private):
                desktop.restore(old, private)
            desktop.close(private)


def _acknowledged(guard: subprocess.Popen[bytes], seconds: float) -> None:
    """Only a liveness/permission check. This pipe can never signal a user gesture."""
    assert guard.stdout
    deadline = monotonic() + seconds
    while _available(guard.stdout.fileno()) == 0 and monotonic() < deadline:
        sleep(0.02)
    require(_available(guard.stdout.fileno()) == 1 and guard.stdout.read(1) == b"R")


@contextmanager
def _watchdog(name: str) -> Iterator[subprocess.Popen[bytes]]:
    # Fixed interpreter and script, isolated from the project and site startup.
    with subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve(strict=True))],
        cwd=Path(sys.executable).parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, close_fds=True, creationflags=0x08000000,  # CREATE_NO_WINDOW
    ) as guard:
        assert guard.stdin and guard.stdout
        try:
            guard.stdin.write((name + "\n").encode("ascii"))
            guard.stdin.flush()
            _acknowledged(guard, 5)
            yield guard
        finally:
            guard.stdin.close()
        require(guard.wait() == 0)


@contextmanager
def _exclusive() -> Iterator[None]:
    # A second request must not queue another screen change in the same session.
    create = api("kernel32", "CreateMutexW", _HANDLE, _PTR, _BOOL, w.LPCWSTR)
    getattr(c, "set_last_error")(0)
    handle = create(None, False, "Local\\EvoSpecDirectReview")
    require(handle)
    try:
        require(getattr(c, "get_last_error")() != 183)
        yield
    finally:
        api("kernel32", "CloseHandle", _BOOL, _HANDLE)(handle)


def show(review: Review) -> bool:
    from ._direct_window import Window

    # The recovery process must run trusted Python code outside the writable
    # project. A frozen launcher cannot run the isolated Python helper.
    require(sys.executable and not getattr(sys, "frozen", False))
    for path in (Path(sys.executable), Path(__file__)):
        require(not path.resolve(strict=True).is_relative_to(review.project.root))
    with _during("local console or desktop access"):
        desktop = _Desktop()
    name = "EvoSpecReview" + uuid4().hex
    with _during("original desktop access"), _exclusive(), desktop.original() as old:
        with _during("private desktop or recovery process"), desktop.create(name) as private, _watchdog(name) as guard:
            with _during("desktop isolation"):
                desktop.seal(private, name)
                require(desktop.attach(private))
            try:
                with _during("display or unreadable proposal"), Window(review) as window:
                    review.check()
                    require(guard.poll() is None and desktop.live() and desktop.active(old))
                    try:
                        with _during("activation or isolation check"):
                            require(desktop.switch(private))
                            deadline = monotonic() + _REVIEW_SECONDS

                            def active() -> bool:
                                return guard.poll() is None and desktop.live() and desktop.active(private)

                            _acknowledged(guard, 2)
                            require(active())
                        with _during("foreground review"):
                            accepted = window.review(deadline, active)
                            accepted = accepted and active() and monotonic() < deadline
                    finally:
                        with _during("original desktop return"):
                            require(desktop.restore(old, private))
            finally:
                with _during("thread return"):
                    require(desktop.attach(desktop.thread))
            require(desktop.active(old) and not desktop.active(private))
        with _during("private desktop cleanup"):
            desktop.retired(name)
            require(desktop.live() and desktop.active(old))
    return accepted


if __name__ == "__main__":
    raise SystemExit(_guardian())
