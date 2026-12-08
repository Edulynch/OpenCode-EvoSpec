# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Create deterministic, checksummed native release archives.

Run with: uv run scripts/assemble_release_assets.py --output dist/release --archive-dir dist/native-input
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import stat
import sys
import zipfile
from collections.abc import Iterable
from os import stat_result
from pathlib import Path
from typing import Final

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from evospec.version import VERSION_FILE, read_version, source_version, stable_version

RELEASE_PLATFORMS: Final = ("windows-x86_64", "linux-x86_64")
INSTALLERS: Final = ("install-evospec.ps1", "install-evospec.sh")
LICENSE_MEMBER: Final = "evospec/_internal/LICENSE"
VERSION_MEMBER: Final = f"evospec/_internal/{VERSION_FILE}"
ZIP_TIMESTAMP: Final = (1980, 1, 1, 0, 0, 0)
EXECUTABLE_STEMS: Final = frozenset(
    {"evospec", "evospec-agent", "evospec-agent-protocol"}
)


def assemble_release_assets(
    version: str, archive_dir: Path, output: Path
) -> tuple[Path, ...]:
    """Carry forward the exact validated ZIP and installer bytes and checksum them."""
    stable_version(version)
    platforms = sorted(RELEASE_PLATFORMS)
    sources = [_artifact_path(version, platform, archive_dir) for platform in platforms]
    if {entry.name for entry in archive_dir.iterdir()} != {source.name for source in sources}:
        raise ValueError("release input must contain exactly the two versioned platform archives")
    for source in sources:
        _require_regular_archive(source)
    output.mkdir(parents=True)
    artifacts: list[Path] = []
    records: list[str] = []
    for platform, source in zip(platforms, sources, strict=True):
        artifact = output / source.name
        _ = shutil.copyfile(source, artifact)
        _validate_archive(version, platform, artifact)
        artifacts.append(artifact)
    for name in INSTALLERS:
        artifact = output / name
        _ = shutil.copyfile(ROOT / "scripts" / name, artifact)
        artifacts.append(artifact)
    for artifact in artifacts:
        with artifact.open("rb") as stream:
            records.append(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {artifact.name}\n")
    (output / "SHA256SUMS").write_text("".join(records), encoding="utf-8", newline="\n")
    return tuple(artifacts)


def assemble_platform_asset(version: str, platform: str, bundle: Path, output: Path) -> Path:
    """Create and validate exactly one platform-specific native release archive."""
    stable_version(version)
    _validate_platform(platform)
    _validate_payload(version, platform, bundle)
    _ = output.mkdir(parents=True, exist_ok=True)
    artifact = _artifact_path(version, platform, output)
    if artifact.exists() or artifact.is_symlink():
        raise FileExistsError(f"refusing to overwrite release archive: {artifact}")
    _write_archive(bundle, artifact)
    validate_platform_asset(version, platform, output)
    return artifact


def validate_platform_asset(version: str, platform: str, output: Path) -> None:
    """Require one safe platform archive with its exact license and executable layout."""
    stable_version(version)
    _validate_platform(platform)
    artifact = _artifact_path(version, platform, output)
    archives = sorted(path.name for path in output.glob("*.zip"))
    if archives != [artifact.name]:
        raise ValueError(
            f"expected exactly one native archive named {artifact.name}, found {archives}"
        )
    _validate_archive(version, platform, artifact)


def _validate_archive(version: str, platform: str, artifact: Path) -> None:
    _require_regular_archive(artifact)
    launchers = {f"evospec/{name}" for name in _expected_public_executables(platform)}
    with artifact.open("rb") as stream, zipfile.ZipFile(stream) as archive:
        members = archive.infolist()
        _validate_zip_members(members, launchers)
        # Compare local headers with the library's encoding of the accepted metadata.
        offset = 0
        for member in sorted(members, key=lambda item: item.header_offset):
            header = member.FileHeader()
            stream.seek(offset)
            if member.header_offset != offset or stream.read(len(header)) != header:
                raise ValueError(f"native archive member header disagrees: {member.filename}")
            offset += len(header) + member.compress_size
        if offset != archive.start_dir:
            raise ValueError("native archive has unaccounted local entries")
        names = {member.filename: member for member in members}
        if LICENSE_MEMBER not in names:
            raise ValueError(f"native archive must contain exactly one {LICENSE_MEMBER}")
        notice = names[LICENSE_MEMBER]
        expected_notice = _license_bytes()
        if notice.file_size != len(expected_notice) or archive.read(notice) != expected_notice:
            raise ValueError(f"native archive {LICENSE_MEMBER} must be a regular file matching the repository LICENSE")
        marker = names.get(VERSION_MEMBER)
        if marker is None or marker.file_size != len(version) + 1 or archive.read(marker) != f"v{version}".encode("ascii"):
            raise ValueError("native archive version disagrees with release identity")
        bad_member = archive.testzip()
        if bad_member is not None:
            raise ValueError(f"native archive member failed integrity check: {bad_member}")


def _validate_zip_members(members: list[zipfile.ZipInfo], launchers: set[str]) -> None:
    _validate_member_paths((member.filename, False) for member in members)
    for member in members:
        name = member.filename
        if (
            member.orig_filename != name or member.extra or member.flag_bits or member.volume
            or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or member.external_attr not in (0o100644 << 16, 0o100755 << 16)
            or (name not in launchers and not name.startswith("evospec/_internal/"))
        ):
            raise ValueError(f"native archive has unsafe member metadata: {name}")
    public = {m.filename for m in members if m.filename in launchers and _is_public_executable(m)}
    if public != launchers:
        raise ValueError(f"unexpected native archive public layout: {sorted(public)}")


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


def _validate_payload(version: str, platform: str, bundle: Path) -> None:
    _validate_bundle(bundle)
    _validate_public_layout(bundle, platform)
    if read_version(bundle / "_internal") != version:
        raise ValueError("native bundle version disagrees with release identity")


def _validate_bundle(bundle: Path) -> None:
    """Reject bundle layouts that cannot become a safe archive."""
    if not bundle.is_dir() or _linked(bundle.lstat()):
        raise ValueError(f"bundle is not a regular directory: {bundle}")
    for path in bundle.rglob("*"):
        relative = path.relative_to(bundle)
        info = path.lstat()
        if _linked(info) or not relative.parts or any(not _safe_component(part) for part in relative.parts):
            raise ValueError(f"bundle contains unsafe path: {path}")
        if not stat.S_ISDIR(info.st_mode) and not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
            raise ValueError(f"bundle contains unsupported entry: {path}")


def _linked(info: stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _require_regular_archive(path: Path) -> None:
    info = path.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"native archive is not a regular unlinked file: {path}")


def _validate_public_layout(bundle: Path, platform: str) -> None:
    """Require the bundle's root executables to match the target's public names."""
    public = frozenset(
        path.name
        for path in bundle.iterdir()
        if path.is_file()
        and (
            path.suffix == ".exe"
            if platform == "windows-x86_64"
            else bool(path.stat().st_mode & 0o111)
        )
    )
    if public != _expected_public_executables(platform):
        raise ValueError(f"unexpected public executable layout: {sorted(public)}")


def _is_public_executable(member: zipfile.ZipInfo) -> bool:
    """Return whether a root ZIP member is a target public executable."""
    return member.filename.endswith(".exe") or bool(member.external_attr >> 16 & 0o111)


def _expected_public_executables(platform: str) -> frozenset[str]:
    """Return the exact public executable names for one supported platform."""
    _validate_platform(platform)
    suffix = ".exe" if platform == "windows-x86_64" else ""
    return frozenset(f"{stem}{suffix}" for stem in EXECUTABLE_STEMS)


def _write_archive(bundle: Path, artifact: Path) -> None:
    """Write a byte-stable ZIP containing one top-level evospec directory."""
    notice = _license_bytes()
    sources: dict[str, Path | None] = {LICENSE_MEMBER: None}
    for source in bundle.rglob("*"):
        member = f"evospec/{source.relative_to(bundle).as_posix()}"
        if member.casefold() == LICENSE_MEMBER.casefold():
            if member != LICENSE_MEMBER or not source.is_file() or source.read_bytes() != notice:
                raise ValueError(f"bundle {member} must be a regular {LICENSE_MEMBER} matching the repository LICENSE")
        elif source.is_file():
            sources[member] = source
    temporary = artifact.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9, allowZip64=False) as archive:
        for member, source in sorted(sources.items()):
            info = zipfile.ZipInfo(member, date_time=ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if source is not None and source.stat().st_mode & 0o111 else 0o100644) << 16
            archive.writestr(
                info, notice if source is None else source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    _ = shutil.move(temporary, artifact)


def _license_bytes() -> bytes:
    """Read the complete repository notice in its canonical LF form."""
    return (Path(__file__).parents[1] / "LICENSE").read_bytes().replace(b"\r\n", b"\n")


def _artifact_path(version: str, platform: str, output: Path) -> Path:
    """Return the public archive path for one platform and version."""
    return output / f"evospec-{version}-{platform}.zip"


def _validate_platform(platform: str) -> None:
    """Reject unsupported public platform names."""
    if platform not in RELEASE_PLATFORMS:
        raise ValueError(f"unsupported release platform: {platform}")


def main() -> int:
    """Build or validate a platform ZIP, or collect both for release."""
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--output", required=True, type=Path)
    inputs = parser.add_mutually_exclusive_group()
    _ = inputs.add_argument("--bundle", type=Path)
    _ = inputs.add_argument("--archive-dir", type=Path)
    _ = inputs.add_argument("--validate-platform-asset", action="store_true")
    _ = parser.add_argument("--platform", choices=RELEASE_PLATFORMS)
    arguments = parser.parse_args()
    version = source_version(ROOT)
    if arguments.validate_platform_asset:
        if arguments.platform is None:
            parser.error("--validate-platform-asset requires --platform")
        validate_platform_asset(version, arguments.platform, arguments.output)
        return 0
    if arguments.bundle is not None and arguments.platform is not None:
        _ = assemble_platform_asset(version, arguments.platform, arguments.bundle, arguments.output)
    elif arguments.archive_dir is not None and arguments.platform is None:
        _ = assemble_release_assets(version, arguments.archive_dir, arguments.output)
    else:
        parser.error("use --platform with --bundle, or supply --archive-dir alone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
