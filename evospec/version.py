"""Strict source and Python distribution identity."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
import re
import tomllib
from typing import cast

VERSION_FILE = ".project-version"
_STABLE = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def stable_version(value: object) -> str:
    if not isinstance(value, str) or not _STABLE.fullmatch(value):
        raise ValueError("expected a stable MAJOR.MINOR.PATCH version")
    return value


def parse_tag(value: object) -> str:
    if not isinstance(value, str) or not value.startswith("v"):
        raise ValueError("expected a stable vMAJOR.MINOR.PATCH tag")
    return stable_version(value[1:])


def read_version(root: Path) -> str:
    path = root / VERSION_FILE
    try:
        if path.is_symlink():
            raise ValueError("version authority must not be a symlink")
        return parse_tag(path.read_bytes().decode("ascii"))
    except (OSError, ValueError) as error:
        raise ValueError(f"missing or invalid version authority: {path}") from error


def source_version(root: Path) -> str:
    """Check that build configuration cannot declare a second version."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

    def table(parent: dict[str, object], name: str) -> dict[str, object]:
        value: object = parent.get(name, {})
        if not isinstance(value, dict):
            raise ValueError(f"pyproject.toml requires a table for {name}")
        # TOML tables always have string keys; their values are still untrusted.
        return cast(dict[str, object], value)

    fields = table(config, "project")
    dynamic = table(table(table(config, "tool"), "setuptools"), "dynamic")
    if (
        fields.get("name") != "evospec"
        or "version" in fields
        or fields.get("dynamic") != ["version"]
        or "version" in dynamic
    ):
        raise ValueError("pyproject.toml must derive EvoSpec's version from .project-version")
    return read_version(root)


def runtime_version() -> str:
    module = Path(__file__).resolve()
    root = module.parents[1]
    installed = None
    owner = None
    for distribution in metadata.distributions(name="evospec"):
        for entry in distribution.files or ():
            if entry.as_posix() != "evospec/version.py":
                continue
            candidate = distribution.locate_file(entry)
            if not isinstance(candidate, Path):
                raise ValueError("EvoSpec distribution file location is not a filesystem path")
            if candidate.resolve() == module:
                break
        else:
            continue
        # The filesystem finder stores the metadata directory separately from the install root.
        path = getattr(distribution, "_path", None)
        location = str(path.resolve(strict=True)) if isinstance(path, Path) else None
        if installed is not None and (location is None or location != owner):
            raise ValueError("ambiguous EvoSpec distribution metadata")
        fields = distribution.metadata
        versions = fields.get_all("Version") or ()
        observed = stable_version(versions[0] if len(versions) == 1 else "")
        if installed is not None and observed != installed:
            raise ValueError("EvoSpec distribution metadata changed during discovery")
        installed, owner = observed, location
    if installed is None:
        return source_version(root)
    if (root / "pyproject.toml").exists() or (root / VERSION_FILE).exists():
        if source_version(root) != installed:
            raise ValueError("EvoSpec distribution metadata disagrees with source authority")
    return installed
