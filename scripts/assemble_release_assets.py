# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Assemble or verify the exact GitHub release wheel, sdist and SHA256SUMS."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import shutil
import stat
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Iterable
from configparser import ConfigParser
from email.parser import Parser
from pathlib import Path
from typing import Final

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from evospec.version import VERSION_FILE, source_version, stable_version

_SUMS: Final = "SHA256SUMS"
_SCRIPTS: Final = {
    "evospec": "evospec.cli:main",
    "evospec-agent": "evospec.agent_protocol:main",
    "evospec-agent-protocol": "evospec.agent_protocol:main",
}


def _payload_names(version: str) -> tuple[str, str]:
    _ = stable_version(version)
    return f"evospec-{version}-py3-none-any.whl", f"evospec-{version}.tar.gz"


def _check_entries(directory: Path, names: tuple[str, ...]) -> None:
    def entry_mode(path: Path) -> tuple[int, int]:
        info = path.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"release path is redirected: {path}")
        return info.st_mode, info.st_nlink

    if not stat.S_ISDIR(entry_mode(directory)[0]) or {p.name for p in directory.iterdir()} != set(names):
        raise ValueError(f"release directory must contain exactly {', '.join(names)}")
    for name in names:
        mode, links = entry_mode(directory / name)
        if not stat.S_ISREG(mode) or links != 1:
            raise ValueError(f"release asset is not a regular unlinked file: {name}")


def _checksum_manifest(directory: Path, names: tuple[str, ...]) -> bytes:
    records: list[str] = []
    for name in names:
        with (directory / name).open("rb") as stream:
            records.append(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {name}\n")
    return "".join(records).encode("ascii")


def assemble_release_assets(version: str, artifacts: Path, output: Path, checkout: Path = ROOT) -> None:
    """Checksum and copy only the two audited files, into a new directory."""
    names = _payload_names(version)
    _check_entries(artifacts, names)
    manifest = _checksum_manifest(artifacts, names)
    _audit_payloads(version, artifacts, checkout)
    output.mkdir(parents=True)
    for name in names:
        _ = shutil.copyfile(artifacts / name, output / name)
    if _checksum_manifest(output, names) != manifest:
        raise ValueError("copied release payloads disagree with the audited inputs")
    _ = (output / _SUMS).write_bytes(manifest)


def validate_release_assets(version: str, artifacts: Path, checkout: Path = ROOT) -> None:
    names = _payload_names(version)
    _check_entries(artifacts, (*names, _SUMS))
    if (artifacts / _SUMS).read_bytes() != _checksum_manifest(artifacts, names):
        raise ValueError("SHA256SUMS does not exactly match the release payloads")
    _audit_payloads(version, artifacts, checkout)


def _audit_payloads(version: str, artifacts: Path, checkout: Path) -> None:
    if source_version(checkout) != version:
        raise ValueError("asset version disagrees with source authority")
    wheel, sdist = _payload_names(version)
    audit_wheel(artifacts / wheel, checkout, version)
    with tarfile.open(artifacts / sdist, mode="r:gz") as archive:
        _ = audit_sdist(archive, checkout, version)


def _validate_member_paths(entries: Iterable[tuple[str, bool]]) -> None:
    names: set[str] = set()
    files: set[str] = set()
    parents: set[str] = set()
    spellings: dict[str, str] = {}
    for name, directory in entries:
        parts = name.split("/")
        if name in names or any(not _safe_component(part) for part in parts):
            raise ValueError(f"archive has unsafe or duplicate path: {name!r}")
        names.add(name)
        if not directory:
            files.add(name.casefold())
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            folded = prefix.casefold()
            if spellings.setdefault(folded, prefix) != prefix:
                raise ValueError(f"archive has ambiguous path spelling: {prefix!r}")
            if index < len(parts):
                parents.add(folded)
    if files & parents:
        raise ValueError("archive file is also a directory")


def _safe_component(part: str) -> bool:
    return (
        bool(part) and not part.endswith((".", " "))
        and all(character.isascii() and (character.isalnum() or character in "._-") for character in part)
        and part.split(".")[0].casefold() not in {
            "con", "prn", "aux", "nul", *(f"{prefix}{index}" for prefix in ("com", "lpt") for index in range(10)),
        }
    )


def _package_files(checkout: Path) -> set[str]:
    return {
        path.relative_to(checkout).as_posix()
        for path in (checkout / "evospec").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _check_source_bytes(data: bytes, checkout: Path, name: str) -> None:
    # Hosted Windows and Linux checkouts can represent the same source text differently.
    if data.replace(b"\r\n", b"\n") != (checkout / name).read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError(f"release content differs from source: {name}")


def _check_metadata(data: bytes, checkout: Path, version: str) -> None:
    project: dict[str, object] = tomllib.loads((checkout / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    metadata = Parser().parsestr(data.decode("utf-8"))
    expected = {
        "Name": "evospec", "Version": version, "License-Expression": "MIT", "License-File": "LICENSE",
        "Requires-Python": project["requires-python"],
    }
    if any(metadata.get_all(key) != [value] for key, value in expected.items()) or metadata.get_all("Requires-Dist"):
        raise ValueError("release metadata disagrees with package identity, license or dependency policy")


def _check_scripts(data: bytes) -> None:
    scripts = ConfigParser(interpolation=None)
    scripts.read_string(data.decode("utf-8"))
    if scripts.defaults() or scripts.sections() != ["console_scripts"] or dict(scripts["console_scripts"]) != _SCRIPTS:
        raise ValueError("release console scripts disagree with the three supported entry points")


def audit_wheel(wheel: Path, checkout: Path, version: str) -> None:
    package = _package_files(checkout)
    info = f"evospec-{version}.dist-info/"
    required = package | {info + name for name in (
        "METADATA", "WHEEL", "RECORD", "entry_points.txt", "top_level.txt", "licenses/LICENSE",
    )}
    with wheel.open("rb") as stream, zipfile.ZipFile(stream) as archive:
        members = archive.infolist()
        _validate_member_paths((member.filename, False) for member in members)
        if {member.filename for member in members} != required:
            raise ValueError("wheel has missing or unexpected content")
        for member in members:
            if (
                member.orig_filename != member.filename or member.extra or member.flag_bits or member.volume
                or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)
                or member.external_attr & 0x10
            ):
                raise ValueError(f"wheel has unsafe member metadata: {member.filename}")
        offset = 0
        for member in sorted(members, key=lambda item: item.header_offset):
            header = member.FileHeader()
            _ = stream.seek(offset)
            if member.header_offset != offset or stream.read(len(header)) != header:
                raise ValueError(f"wheel local member header disagrees: {member.filename}")
            offset += len(header) + member.compress_size
        if offset != archive.start_dir or archive.comment:
            raise ValueError("wheel has unaccounted local entries or archive metadata")
        record = info + "RECORD"
        rows = list(csv.reader(archive.read(record).decode("utf-8").splitlines()))
        if any(len(row) != 3 for row in rows) or len(rows) != len(required) or {row[0] for row in rows} != required:
            raise ValueError("wheel RECORD does not enumerate exactly the payload")
        for name, digest, length in rows:
            data = archive.read(name)  # Also validates the local member name and CRC.
            expected_digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            if (digest, length) != (("", "") if name == record else ("sha256=" + expected_digest, str(len(data)))):
                raise ValueError(f"invalid wheel RECORD digest or size for {name}")
            if name in package:
                _check_source_bytes(data, checkout, name)
        tags = Parser().parsestr(archive.read(info + "WHEEL").decode("utf-8"))
        if tags.get_all("Tag") != ["py3-none-any"] or tags.get_all("Root-Is-Purelib") != ["true"]:
            raise ValueError("wheel must be a pure Python universal wheel")
        _check_metadata(archive.read(info + "METADATA"), checkout, version)
        _check_scripts(archive.read(info + "entry_points.txt"))
        _check_source_bytes(archive.read(info + "licenses/LICENSE"), checkout, "LICENSE")
        if archive.read(info + "top_level.txt").splitlines() != [b"evospec"]:
            raise ValueError("wheel top-level package disagrees with EvoSpec")


def audit_sdist(archive: tarfile.TarFile, checkout: Path, version: str) -> list[tarfile.TarInfo]:
    """Preflight every member and audit the build inputs before any extraction."""
    root = f"evospec-{version}"
    members = archive.getmembers()
    _validate_member_paths((member.name, member.isdir()) for member in members)
    files: dict[str, tarfile.TarInfo] = {}
    directories: set[str] = set()
    for member in members:
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) or member.issparse() or member.linkname:
            raise ValueError(f"sdist has an unsupported member type: {member.name!r}")
        if member.isdir():
            directories.add(member.name)
        elif member.name.startswith(root + "/"):
            files[member.name[len(root) + 1:]] = member
        else:
            raise ValueError(f"sdist member is outside the expected root {root}: {member.name!r}")
    source = _package_files(checkout) | {VERSION_FILE, "LICENSE", "MANIFEST.in", "README.md", "pyproject.toml", "setup.py"}
    tests = {f"tests/{path.name}" for path in (checkout / "tests").glob("test*.py")}
    generated = {"PKG-INFO", "setup.cfg"} | {f"evospec.egg-info/{name}" for name in (
        "PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt", "top_level.txt",
    )}
    expected_dirs = {root} | {f"{root}/{parent.as_posix()}" for name in files for parent in Path(name).parents if parent != Path(".")}
    if (
        not (source | generated) <= files.keys()
        or files.keys() - source - generated - tests
        or root not in directories
        or directories - expected_dirs
    ):
        raise ValueError("sdist has missing or unexpected content")
    for name, member in files.items():
        stream = archive.extractfile(member)
        if stream is None:
            raise ValueError(f"cannot read sdist entry: {name}")
        with stream:
            data = stream.read()
        if name in source or name in tests:
            _check_source_bytes(data, checkout, name)
        elif name.endswith("PKG-INFO"):
            _check_metadata(data, checkout, version)
        elif name.endswith("entry_points.txt"):
            _check_scripts(data)
        elif name == "setup.cfg":
            config = ConfigParser(interpolation=None)
            config.read_string(data.decode("utf-8"))
            if config.defaults() or config.sections() != ["egg_info"] or dict(config["egg_info"]) != {"tag_build": "", "tag_date": "0"}:
                raise ValueError("sdist has unexpected generated build configuration")
        elif name.endswith("/SOURCES.txt"):
            entries = data.decode("utf-8").splitlines()
            if len(entries) != len(set(entries)) or set(entries) - files.keys():
                raise ValueError("sdist build manifest refers to duplicate or unverified files")
        elif name.endswith("/dependency_links.txt") and data.strip():
            raise ValueError("sdist declares unexpected dependency links")
        elif name.endswith("/top_level.txt") and data.splitlines() != [b"evospec"]:
            raise ValueError("sdist top-level package disagrees with EvoSpec")
    return members


def main() -> int:
    """Assemble a candidate from build outputs, or verify a delivered candidate."""
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--artifacts", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    _ = mode.add_argument("--output", type=Path)
    _ = mode.add_argument("--verify", action="store_true")
    arguments = parser.parse_args()
    version = source_version(ROOT)
    if arguments.verify:
        validate_release_assets(version, arguments.artifacts)
    else:
        assemble_release_assets(version, arguments.artifacts, arguments.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
