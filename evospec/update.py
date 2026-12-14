"""Read-only lookup of the latest stable EvoSpec release."""

from __future__ import annotations

import json
from datetime import datetime
from http.client import HTTPException
from typing import TextIO, cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .version import parse_tag

_REPO = "https://github.com/Edulynch/OpenCode-EvoSpec"
_LATEST = "https://api.github.com/repos/Edulynch/OpenCode-EvoSpec/releases/latest"
_MAX_RELEASE_BYTES = 1_048_576


def _latest_version() -> str:
    request = Request(_LATEST, headers={"Accept": "application/vnd.github+json", "User-Agent": "EvoSpec"})
    with urlopen(request, timeout=15) as response:
        if response.geturl() != _LATEST:
            raise ValueError("unexpected release redirect")
        raw = response.read(_MAX_RELEASE_BYTES + 1)
    if len(raw) > _MAX_RELEASE_BYTES:
        raise ValueError("release response exceeded the size limit")
    value: object = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("expected a release object")
    release = cast(dict[str, object], value)
    tag = release.get("tag_name")
    version = parse_tag(tag)
    published = release.get("published_at")
    if (
        release.get("draft") is not False or release.get("prerelease") is not False
        or not isinstance(published, str) or not published.endswith("Z")
        or release.get("html_url") != f"{_REPO}/releases/tag/{tag}"
    ):
        raise ValueError("expected a published stable EvoSpec release")
    _ = datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ")
    return version


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def check_update(current: str, output: TextIO) -> int:
    try:
        latest = _latest_version()
        newer = _key(latest) > _key(current)
    except HTTPError as error:
        print(f"ERROR Could not check the latest stable EvoSpec release (HTTP {error.code}).", file=output)
        return 2
    except (OSError, HTTPException):
        print("ERROR Could not reach GitHub to check the latest stable EvoSpec release.", file=output)
        return 2
    except (ValueError, RecursionError):
        print("ERROR GitHub returned invalid or non-stable EvoSpec release data.", file=output)
        return 2

    if newer:
        print(f"EvoSpec {current} is installed. Stable release {latest} is available.", file=output)
        print("To update a Git-tag install, close running EvoSpec processes and run:", file=output)
        print(f"uv tool install git+{_REPO}.git@v{latest}", file=output)
        print("After installation succeeds, refresh all registered integrations in the per-user index from any directory:", file=output)
        print("evospec integrate update", file=output)
    else:
        state = "up to date" if current == latest else "ahead of the latest stable release"
        print(f"EvoSpec {current} is {state} (latest stable: {latest}).", file=output)
    return 0
