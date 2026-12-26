"""Detached OpenSSH proofs. Only a system-provisioned public key can authorize grants."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .domain import ContinuityError


def _system_paths() -> tuple[Path, Path]:
    # Never resolve an executable or a trust anchor through the caller's PATH, HOME or project.
    if os.name == "nt":
        import ctypes

        system = ctypes.create_unicode_buffer(32768)
        shared = ctypes.create_unicode_buffer(260)
        common_program_files = 0x002B  # CSIDL_PROGRAM_FILES_COMMON
        if (not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system)) < len(system)
                or ctypes.windll.shell32.SHGetFolderPathW(None, common_program_files, None, 0, shared) != 0):
            raise ContinuityError("DELEGATION_UNAVAILABLE", "cannot locate system OpenSSH and owner trust directory")
        return Path(system.value) / "OpenSSH" / "ssh-keygen.exe", Path(shared.value) / "EvoSpec" / "owners"
    return Path("/usr/bin/ssh-keygen"), Path("/etc/evospec/owners")


def owner_path(repository_id: str) -> Path:
    if not re.fullmatch("[0-9a-f]{16}", repository_id):
        raise ContinuityError("INVALID_PROJECT", "invalid project identity")
    return _system_paths()[1] / (repository_id + ".pub")


def public_key(value: object) -> str:
    """Accept one canonical public key, without signer options, certificates or aliases."""
    if isinstance(value, str) and re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/]{68}", value):
        blob = base64.b64decode(value[12:], validate=True)
        if blob.startswith(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"):
            return value
    raise ContinuityError("INVALID_REQUEST", "expected a single ssh-ed25519 public key without a comment")


def owner_key(root: Path, repository_id: str) -> str:
    path = owner_path(repository_id)
    try:
        if (path.resolve(strict=True) != path or path.is_relative_to(root) or not path.is_file()
                or path.stat().st_nlink != 1):
            raise ValueError
        with path.open("rb") as stream:
            content = stream.read(1025)
        if len(content) > 1024 or len(content.splitlines()) != 1:
            raise ValueError
        return public_key(" ".join(content.decode("utf-8").split()[:2]))
    except (OSError, UnicodeError, ValueError, ContinuityError, RuntimeError) as error:
        raise ContinuityError("OWNER_KEY_REQUIRED", "provision a trusted project owner public key at " + str(path)) from error


def signing_text(statement: dict[str, object]) -> str:
    return json.dumps(statement, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"


def signature_text(value: object) -> str:
    if not isinstance(value, str) or len(value) > 1024 or not re.fullmatch(
        r"-----BEGIN SSH SIGNATURE-----\r?\n(?:[A-Za-z0-9+/=]+\r?\n)+-----END SSH SIGNATURE-----(?:\r?\n)?", value,
    ):
        raise ContinuityError("SIGNATURE_REQUIRED", "supply a detached OpenSSH signature from the requested signer")
    return value.replace("\r\n", "\n").rstrip("\n") + "\n"


def verify_signature(role: str, key: str, statement: dict[str, object], proof: object) -> str:
    """Use a fixed identity and a role-specific namespace. Never open a private key."""
    signature = signature_text(proof)
    executable, _ = _system_paths()
    try:
        with tempfile.TemporaryDirectory(prefix="evospec-proof-") as folder:
            directory = Path(folder)
            (directory / "signers").write_bytes(("evospec " + public_key(key) + "\n").encode("ascii"))
            (directory / "proof").write_bytes(signature.encode("ascii"))
            result = subprocess.run(
                [str(executable), "-Y", "verify", "-f", "signers", "-I", "evospec",
                 "-n", f"evospec-{role}-v1", "-s", "proof"],
                cwd=directory, input=signing_text(statement).encode("ascii"),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False,
            )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContinuityError("DELEGATION_UNAVAILABLE", "system OpenSSH signature verification unavailable") from error
    if result.returncode:
        raise ContinuityError("SIGNATURE_INVALID", f"{role} did not sign this exact request")
    return signature
