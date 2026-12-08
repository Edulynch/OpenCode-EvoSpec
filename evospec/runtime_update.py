"""Read the stable native installation and dispatch its bundled installer."""

from __future__ import annotations

import base64
import os
import re
import shutil
import stat
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from typing import TextIO

from .persistence import assert_windows_private_acl

_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_WINDOWS_HEADER = b"@echo off\r\nsetlocal DisableDelayedExpansion\r\n"
_WINDOWS_LAUNCHER = _WINDOWS_HEADER + b'"%~dp0..\\current.cmd" %*\r\n'
_WINDOWS_VERSION = _WINDOWS_HEADER + b'"%%~dp0versions\\%s\\evospec\\evospec.exe" %%*\r\n'
_EXECUTABLES = ("evospec", "evospec-agent", "evospec-agent-protocol")


def _unlinked(path: Path, *, directory: bool = False, allow_admin_owner: bool = False) -> os.stat_result:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"unsafe runtime path: {path}")
    if not directory and info.st_nlink != 1:
        raise ValueError(f"linked runtime file: {path}")
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
        raise ValueError(f"runtime path is not privately writable: {path}")
    assert_windows_private_acl(path, allow_admin_owner=allow_admin_owner)
    return info


def _trusted_bytes(path: Path, limit: int) -> bytes:
    before = _unlinked(path, allow_admin_owner=True)
    if not 0 < before.st_size <= limit:
        raise ValueError(f"invalid runtime file length: {path}")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not os.path.samestat(before, opened) or opened.st_nlink != 1:
            raise ValueError(f"runtime file changed before reading: {path}")
        if os.name == "posix" and (opened.st_uid != os.getuid() or opened.st_mode & 0o022):
            raise ValueError(f"runtime file handle is not privately writable: {path}")
        assert_windows_private_acl(path, descriptor=handle.fileno(), allow_admin_owner=True)
        data = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
        if len(data) != before.st_size or after.st_mtime_ns != before.st_mtime_ns or after.st_size != before.st_size:
            raise ValueError(f"runtime file changed during reading: {path}")
    return data


def _native_layout(path: Path, windows: bool) -> None:
    """Check actual executable header and file-backed executable extent, not just its suffix."""
    info = _unlinked(path, allow_admin_owner=True)
    error = ValueError(f"invalid or truncated native entrypoint: {path}")
    if not windows and not os.access(path, os.X_OK):
        raise error
    with path.open("rb") as handle:
        header = handle.read(64)
        if len(header) != 64:
            raise error

        def number(data: bytes, offset: int, size: int) -> int:
            return int.from_bytes(data[offset:offset + size], "little")

        if windows:
            pe_offset = number(header, 60, 4)
            if header[:2] != b"MZ" or not 64 <= pe_offset <= info.st_size - 24:
                raise error
            handle.seek(pe_offset)
            pe = handle.read(24)
            count, optional = number(pe, 6, 2), number(pe, 20, 2)
            if pe[:6] != b"PE\0\0\x64\x86" or not 1 <= count <= 96 or optional < 112:
                raise error
            if handle.read(2) != b"\x0b\x02":  # PE32+.
                raise error
            handle.seek(pe_offset + 24 + optional)
            entry_size = 40
        else:
            if header[:7] != b"\x7fELF\x02\x01\x01" or number(header, 18, 2) != 62:
                raise error
            offset, count, entry_size = number(header, 32, 8), number(header, 56, 2), number(header, 54, 2)
            if not 64 <= offset <= info.st_size or not 1 <= count <= 1024 or entry_size != 56:
                raise error
            handle.seek(offset)
        executable = False
        for _ in range(count):
            entry = handle.read(entry_size)
            if len(entry) != entry_size:
                raise error
            if windows:
                size, offset, flags = number(entry, 16, 4), number(entry, 20, 4), number(entry, 36, 4)
                execute = bool(flags & 0x20000000)
            else:
                if number(entry, 0, 4) != 1:  # PT_LOAD.
                    continue
                size, offset = number(entry, 32, 8), number(entry, 8, 8)
                execute = bool(number(entry, 4, 4) & 1)
            if size and offset + size > info.st_size:
                raise error
            executable |= bool(size and execute)
        if not executable:
            raise error


def _stable_runtime() -> tuple[Path, Path, str]:
    """Read the actual PATH command and its three sibling native entrypoints."""
    windows = sys.platform == "win32"
    if not windows and sys.platform != "linux":
        raise ValueError("no managed native install on this platform")
    home = Path.home()
    if home == Path(home.anchor) or home.drive.startswith("\\\\") or home.resolve(strict=True) != home:
        raise ValueError("cannot verify the per-user runtime home")
    suffix = ".exe" if windows else ""
    if windows:
        product = home / ".evospec-runtime"
        command = product / "bin" / "evospec.cmd"
        directories = (product, command.parent, product / "versions")
    else:
        local = home / ".local"
        product = local / "share" / "evospec"
        command = local / "bin" / "evospec"
        directories = (local, local / "share", product, command.parent, product / "versions")
    discovered = shutil.which("evospec")
    if discovered is None or Path(discovered) != command:
        raise ValueError("PATH does not resolve the managed EvoSpec command")
    _unlinked(home, directory=True)
    for directory in directories:
        _unlinked(directory, directory=True, allow_admin_owner=True)
    if windows:
        if _trusted_bytes(command, 256) != _WINDOWS_LAUNCHER:
            raise ValueError("unexpected stable command contents")
        reference = _trusted_bytes(product / "current.cmd", 256)
        match = re.search(rb"versions\\(v[0-9.]+)\\evospec\\", reference)
        if match is None or reference != _WINDOWS_VERSION % match[1]:
            raise ValueError("unexpected active runtime reference")
        tag = match[1].decode("ascii")
    else:
        reference = product / "current"
        if command.readlink() != reference / "evospec" or reference.lstat().st_uid != os.getuid():
            raise ValueError("unexpected stable command or active runtime reference")
        target = reference.readlink()
        tag = target.parent.name
        if target != product / "versions" / tag / "evospec":
            raise ValueError("active reference does not point to a managed version")
    if _TAG.fullmatch(tag) is None:
        raise ValueError("invalid active version")
    version_directory = product / "versions" / tag
    bundle = version_directory / "evospec"
    for directory in (version_directory, bundle, bundle / "_internal"):
        _unlinked(directory, directory=True, allow_admin_owner=True)
    marker = bundle / "_internal" / ".project-version"
    if _trusted_bytes(marker, 256) != tag.encode("ascii"):
        raise ValueError("active version marker disagrees with the command")
    for name in _EXECUTABLES:
        path = bundle / f"{name}{suffix}"
        _native_layout(path, windows)
    return command, bundle, tag


def render_runtime_readiness(output: TextIO) -> bool:
    try:
        command, bundle, tag = _stable_runtime()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Installed runtime: UNABLE TO VERIFY ({error})", file=output)
        return False
    print(f"Installed runtime: READY ({tag})", file=output)
    print(f"Stable command: {command}", file=output)
    for name in _EXECUTABLES:
        print(f"Native entrypoint: {bundle / (name + ('.exe' if sys.platform == 'win32' else ''))}", file=output)
    return True


def update_runtime(output: TextIO) -> int:
    """Use the active native bundle's release installer, not remote script bytes."""
    try:
        if not getattr(sys, "frozen", False):
            raise ValueError("update requires the managed native runtime; update source installs separately")
        _, bundle, _ = _stable_runtime()
        windows = sys.platform == "win32"
        if Path(sys.executable).resolve(strict=True) != bundle / ("evospec.exe" if windows else "evospec"):
            raise ValueError("run update through the stable evospec command")
        internal = bundle / "_internal"
        installer = internal / ("install-evospec.ps1" if windows else "install-evospec.sh")
        digest = _trusted_bytes(internal / ".installer-sha256", 64)
        payload = _trusted_bytes(installer, 256 * 1024)
        if sha256(payload).hexdigest().encode("ascii") != digest:
            raise ValueError("bundled installer does not match its verified archive checksum")
        if windows:
            import ctypes as c

            buffer = c.create_unicode_buffer(32768)
            length = c.WinDLL("kernel32").GetSystemDirectoryW(buffer, len(buffer))
            if not 0 < length < len(buffer):
                raise OSError("unavailable Windows system directory")
            powershell = Path(buffer.value) / "WindowsPowerShell/v1.0/powershell.exe"
            bootstrap = (
                "& ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString("
                "[Convert]::FromBase64String([Console]::In.ReadToEnd()))))"
            )
            argv = (str(powershell), "-NoProfile", "-NonInteractive", "-Command", bootstrap)
            payload = base64.b64encode(payload)
        else:
            argv = ("/bin/sh", "-s")
        # Dispatch the checked bytes, never reopen the installer by name in the child.
        result = subprocess.run(argv, cwd=bundle, input=payload, capture_output=True)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"ERROR {error}", file=output)
        return 2
    for message in (result.stdout, result.stderr):
        if message:
            print(message.decode(errors="replace").rstrip("\r\n"), file=output)
    return result.returncode if result.returncode >= 0 else 2
