from __future__ import annotations

import os
import subprocess
import tempfile
import time
import weakref
from operator import attrgetter
from pathlib import Path
from types import TracebackType
from typing import Generic, Literal, TypeVar

T = TypeVar("T", bound=str)
IS_WINDOWS = os.name == "nt"
_sleep = time.sleep
_RETRY_DELAYS = (0.05, 0.1, 0.2)

_PRIVATE_PROFILE_ACL = r"""$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().User
$path = Join-Path $env:FIXTURE_ROOT 'private-profile'
$private = [Security.AccessControl.DirectorySecurity]::new()
$sections = [Security.AccessControl.AccessControlSections]::Owner -bor [Security.AccessControl.AccessControlSections]::Access
$private.SetSecurityDescriptorSddlForm("O:$($user.Value)D:P(A;OICI;FA;;;$($user.Value))(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", $sections)
$null = [IO.Directory]::CreateDirectory($path, $private)
if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected fixture path.' }
[IO.Directory]::SetAccessControl($path, $private)
"""


def private_fixture_home(parent: Path) -> Path:
    """Create a disposable profile without inheriting unrelated host write grants."""
    parent = parent.resolve(strict=True)
    home = parent / "private-profile"
    if os.path.lexists(home):
        raise FileExistsError(home)
    if IS_WINDOWS:
        system = Path(os.environ["SYSTEMROOT"])
        powershell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
        environment = {
            "SYSTEMROOT": str(system), "TEMP": str(parent), "TMP": str(parent),
            "FIXTURE_ROOT": str(parent),
        }
        result = subprocess.run(
            (str(powershell), "-NoProfile", "-NonInteractive", "-Command", _PRIVATE_PROFILE_ACL),
            cwd=parent, env=environment, capture_output=True, text=True, errors="replace", timeout=60,
        )
        if result.returncode:
            raise AssertionError(f"Could not create private Windows fixture profile: {result.stderr}")
    else:
        home.mkdir(mode=0o700)
    return home


def _cleanup_temporary(temporary: tempfile.TemporaryDirectory[str]) -> None:
    for delay in (None, *_RETRY_DELAYS):
        if delay is not None:
            _sleep(delay)
        try:
            temporary.cleanup()
        except OSError as error:
            if not (IS_WINDOWS and getattr(error, "winerror", None) == 145):
                raise
            if delay == _RETRY_DELAYS[-1]:
                raise
        else:
            return


class TemporaryDirectory(Generic[T]):
    def __init__(
        self,
        suffix: str | None = None,
        prefix: str | None = None,
        dir: str | os.PathLike[str] | None = None,
        *,
        ignore_cleanup_errors: bool = False,
    ) -> None:
        self._temporary: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory(
            suffix=suffix,
            prefix=prefix,
            dir=dir,
            ignore_cleanup_errors=ignore_cleanup_errors,
        )
        # tempfile exposes no public way to replace its automatic cleanup callback.
        attrgetter("_finalizer")(self._temporary).detach()
        self._finalizer = weakref.finalize(self, _cleanup_temporary, self._temporary)

    def __enter__(self) -> str:
        return self.name

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        try:
            self.cleanup()
        except OSError:
            if exception is None:
                raise
        return False

    @property
    def name(self) -> str:
        return self._temporary.name

    def cleanup(self) -> None:
        self._finalizer.detach()
        _cleanup_temporary(self._temporary)
