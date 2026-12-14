"""Explicit update of a proved EvoSpec uv tool installation."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from importlib import metadata
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import TextIO, cast
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile, ZipInfo

from .version import parse_tag, runtime_version

_REPO = "https://github.com/Edulynch/OpenCode-EvoSpec"
_API = "https://api.github.com/repos/Edulynch/OpenCode-EvoSpec"
_LATEST = _API + "/releases/latest"
_SCRIPTS = ("evospec", "evospec-agent", "evospec-agent-protocol")
_MAX_RELEASE_BYTES = 1_048_576
_MAX_WHEEL_BYTES = 16 * _MAX_RELEASE_BYTES
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_REFRESH = "Project integrations were not changed. Refresh separately with `evospec integrate --refresh`."


class UpdateError(ValueError):
    pass


@dataclass(frozen=True)
class _Install:
    launcher: Path
    wheel_backed: bool
    copy: bool


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise UpdateError("unexpected release or installation metadata")
    return cast(dict[str, object], value)


def _release_version(value: object) -> str:
    release = _object(value)
    tag = release.get("tag_name")
    version = parse_tag(tag)
    published = release.get("published_at")
    if (
        release.get("draft") is not False or release.get("prerelease") is not False
        or not isinstance(published, str) or not published.endswith("Z")
        or release.get("html_url") != f"{_REPO}/releases/tag/{tag}"
    ):
        raise UpdateError("GitHub did not return a published stable EvoSpec release")
    _ = datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ")
    return version


def _fetch(url: str, *, asset: bool = False, limit: int = _MAX_RELEASE_BYTES) -> bytes:
    accept = "application/octet-stream" if asset else "application/vnd.github+json"
    request = Request(url, headers={"Accept": accept, "User-Agent": "EvoSpec"})
    try:
        with urlopen(request, timeout=15) as response:
            final = urlsplit(response.geturl())
            if response.geturl() != url and not (
                asset and final.scheme == "https" and final.netloc in
                ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
            ):
                raise UpdateError("unexpected GitHub release redirect")
            raw = response.read(limit + 1)
    except HTTPError as error:
        raise UpdateError(f"GitHub release lookup failed (HTTP {error.code}); check access or try later") from error
    except (OSError, HTTPException) as error:
        raise UpdateError("GitHub release lookup failed; check your network and try later") from error
    if len(raw) > limit:
        raise UpdateError("GitHub release response exceeded the size limit")
    return raw


def _api(url: str) -> dict[str, object]:
    body: object = json.loads(_fetch(url))
    return _object(body)


def _latest_version() -> str:
    release = _api(_LATEST)
    try:
        return _release_version(release)
    except ValueError as error:
        raise UpdateError("GitHub returned invalid or non-stable EvoSpec release metadata") from error


def _tag_commit(version: str) -> str:
    tag = f"v{version}"
    ref = _api(f"{_API}/git/ref/tags/{tag}")
    if ref.get("ref") != f"refs/tags/{tag}":
        raise UpdateError("GitHub did not return the exact release tag")
    target = _object(ref.get("object"))
    oid = target.get("sha")
    if target.get("type") == "tag" and isinstance(oid, str) and _COMMIT.fullmatch(oid):
        annotated = _api(f"{_API}/git/tags/{oid}")
        if annotated.get("sha") != oid or annotated.get("tag") != tag:
            raise UpdateError("annotated release tag identity does not match")
        target = _object(annotated.get("object"))
        oid = target.get("sha")
    if target.get("type") != "commit" or not isinstance(oid, str) or not _COMMIT.fullmatch(oid):
        raise UpdateError("release tag does not resolve to an exact Git commit")
    return oid


def _wheel_digest(version: str, name: str) -> str:
    release = _api(f"{_API}/releases/tags/v{version}")
    if _release_version(release) != version:
        raise UpdateError("GitHub returned a different wheel release")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("missing official release assets")

    def asset(filename: str) -> dict[str, object]:
        matches = [entry for raw in assets if (entry := _object(raw)).get("name") == filename]
        expected = f"{_REPO}/releases/download/v{version}/{filename}"
        if len(matches) != 1 or matches[0].get("browser_download_url") != expected or matches[0].get("state") != "uploaded":
            raise UpdateError(f"missing or ambiguous official release asset: {filename}")
        return matches[0]

    digest = asset(name).get("digest")
    if digest is not None:
        if not isinstance(digest, str) or not digest.startswith("sha256:") or not _SHA256.fullmatch(digest[7:]):
            raise UpdateError("invalid official wheel digest")
        return digest[7:]
    _ = asset("SHA256SUMS")
    sums = _fetch(f"{_REPO}/releases/download/v{version}/SHA256SUMS", asset=True).decode("ascii")
    entries = [line.partition("  ") for line in sums.splitlines()]
    matches = [value for value, _, filename in entries if filename == name]
    if len(matches) != 1 or any(not sep or not _SHA256.fullmatch(value) for value, sep, _ in entries):
        raise UpdateError("missing, duplicate, or invalid wheel SHA256SUMS record")
    return matches[0]


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _search_paths(cwd: Path, path: str) -> tuple[list[Path], tuple[Path, ...]]:
    home = Path.home().resolve()
    excluded = [] if cwd in (home, cwd.parent) else [cwd]
    for parent in (cwd, *cwd.parents):
        if parent in (home, parent.parent):
            break
        if any((parent / name).exists() for name in (".git", ".evospec", ".opencode", "pyproject.toml")):
            excluded.append(parent)
    paths: list[Path] = []
    for item in path.split(os.pathsep):
        directory = Path(item)
        if directory.is_absolute():
            try:
                canonical = directory.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not any(directory.is_relative_to(root) or canonical.is_relative_to(root) for root in excluded):
                paths.append(canonical)
    return paths, tuple(excluded)


def _find_uv(paths: list[Path], excluded: tuple[Path, ...]) -> Path:
    for directory in paths:
        candidate = directory / ("uv.exe" if os.name == "nt" else "uv")
        try:
            target = candidate.resolve(strict=True)
            if not any(target.is_relative_to(root) for root in excluded) and _plain_file(target) and os.access(target, os.X_OK):
                return target
        except (OSError, RuntimeError):
            continue
    raise UpdateError("uv was not found on an absolute PATH outside the current project")


def _uv_environment() -> dict[str, str]:
    kept = {"UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "UV_CACHE_DIR", "UV_OFFLINE", "UV_SYSTEM_CERTS", "UV_NATIVE_TLS"}
    env = {
        key: value for key, value in os.environ.items()
        if (not key.upper().startswith(("UV_", "PYTHON", "GIT_")) or key.upper() in kept)
        and key.upper() not in {"VIRTUAL_ENV", "__PYVENV_LAUNCHER__", "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
    }
    # Git URL rewrites must not turn the official tagged requirement into a different repository.
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               NODEFAULTCURRENTDIRECTORYINEXEPATH="1")
    for name in ("UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "UV_CACHE_DIR"):
        if env.get(name) and not Path(env[name]).is_absolute():
            raise UpdateError(f"{name} must be absolute for a runtime update")
    return env


def _command(
    command: tuple[str, ...], cwd: Path, env: dict[str, str], timeout: int, label: str,
) -> str:
    try:
        return subprocess.run(
            command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            check=True, timeout=timeout, encoding="utf-8",
        ).stdout
    except subprocess.CalledProcessError as error:
        raise UpdateError(f"{label} failed (exit {error.returncode})") from error
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise UpdateError(f"{label} could not be completed") from error


def _plain_file(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _prove_git(requirement: dict[str, object], source: dict[str, object], version: str, commit: str | None) -> None:
    vcs = _object(source.get("vcs_info"))
    uri = requirement.get("git")
    oid = vcs.get("commit_id")
    rev = vcs.get("requested_revision")
    if (
        set(requirement) != {"name", "git"} or not isinstance(uri, str)
        or set(source) != {"url", "vcs_info"} or source["url"] not in (_REPO, _REPO + ".git")
        or vcs.get("vcs") != "git" or set(vcs) != {"vcs", "requested_revision", "commit_id"}
        or not isinstance(oid, str) or not _COMMIT.fullmatch(oid)
        or rev not in ((commit,) if commit is not None else (f"v{version}", f"refs/tags/v{version}", oid))
    ):
        raise UpdateError("uv provenance does not pin EvoSpec to the official Git source")
    repo, _, query = uri.partition("?")
    query, has_fragment, fragment = query.partition("#")
    requested = {f"rev={rev}"}
    if rev == f"v{version}":
        requested.add(f"tag={rev}")
    if repo not in (_REPO, _REPO + ".git") or (has_fragment and fragment != oid) or query.replace("%2F", "/") not in requested:
        raise UpdateError("uv receipt and installed Git provenance disagree")
    if oid != (commit if commit is not None else _tag_commit(version)):
        raise UpdateError("installed Git commit does not match the official release tag")


def _wheel_name(version: str) -> str:
    return f"evospec-{version}-py3-none-any.whl"


def _wheel_bytes(version: str, digest: str, path: Path | None = None) -> bytes:
    if path is None:
        raw = _fetch(f"{_REPO}/releases/download/v{version}/{_wheel_name(version)}", asset=True, limit=_MAX_WHEEL_BYTES)
    else:
        if not _plain_file(path) or path.resolve(strict=True) != path:
            raise UpdateError("recorded wheel path is not a regular local file")
        with path.open("rb") as stream:
            raw = stream.read(_MAX_WHEEL_BYTES + 1)
    if len(raw) > _MAX_WHEEL_BYTES or sha256(raw).hexdigest() != digest:
        raise UpdateError("wheel SHA-256 does not match the official release")
    return raw


def _wheel_members(wheel: ZipFile, info_name: str) -> dict[PurePosixPath, ZipInfo]:
    members: dict[PurePosixPath, ZipInfo] = {}
    for entry in wheel.infolist():
        if entry.is_dir():
            continue
        rel = PurePosixPath(entry.filename)
        if (
            rel.as_posix() != entry.filename or ".." in rel.parts or "\\" in entry.filename or ":" in entry.filename
            or len(rel.parts) < 2 or rel.parts[0] not in ("evospec", info_name) or rel in members
        ):
            raise UpdateError("unsafe or duplicate wheel payload path")
        members[rel] = entry
    required = {PurePosixPath("evospec/version.py"), PurePosixPath(info_name, "METADATA"), PurePosixPath(info_name, "RECORD")}
    if not required <= members.keys() or sum(entry.file_size for entry in members.values()) > 2 * _MAX_WHEEL_BYTES:
        raise UpdateError("unexpected official wheel payload")
    return members


def _match_wheel_payload(raw: bytes, site: Path, info: Path) -> None:
    # An archive hash attests the original wheel, not the files uv will replace.
    with ZipFile(BytesIO(raw)) as wheel:
        members = _wheel_members(wheel, info.name)
        for rel, member in members.items():
            if rel == PurePosixPath(info.name, "RECORD"):
                continue  # uv rewrites RECORD for the installed environment.
            installed = site.joinpath(*rel.parts)
            if (
                installed.resolve(strict=True) != installed or not _plain_file(installed)
                or installed.stat().st_size != member.file_size or installed.read_bytes() != wheel.read(member)
            ):
                raise UpdateError("installed payload does not match the verified release wheel")
    expected = set(members) | {PurePosixPath(info.name, name) for name in (
        "INSTALLER", "REQUESTED", "direct_url.json", "uv_cache.json", "uv_build.json",
    )} | {PurePosixPath("_virtualenv.py"), PurePosixPath("_virtualenv.pth")}
    for installed in site.rglob("*"):
        rel = PurePosixPath(installed.relative_to(site).as_posix())
        if installed.resolve(strict=True) != installed:
            raise UpdateError("redirected path in the installed EvoSpec wheel environment")
        if installed.is_dir():
            continue
        if rel.parent.name == "__pycache__" and rel.suffix == ".pyc":
            if rel.parent.parent / (rel.name.split(".", 1)[0] + ".py") in expected and _plain_file(installed):
                continue
        if rel not in expected or not _plain_file(installed):
            raise UpdateError("unexpected file in the installed EvoSpec wheel payload")


def _prove_wheel(
    requirement: dict[str, object], source: dict[str, object], version: str, site: Path, info: Path,
    pin: tuple[Path, str] | None,
) -> None:
    raw_path = requirement.get("path")
    if set(requirement) != {"name", "path"} or not isinstance(raw_path, str):
        raise UpdateError("uv receipt does not identify an official local release wheel")
    wheel = Path(raw_path)
    name = _wheel_name(version)
    if (
        not wheel.is_absolute() or wheel.drive.startswith("\\\\") or wheel.name != name
        or set(source) != {"url", "archive_info"}
        or source.get("url") != wheel.as_uri()
    ):
        raise UpdateError("local wheel provenance does not match the installed EvoSpec version")
    archive = _object(source["archive_info"])
    if pin is not None and wheel != pin[0]:
        raise UpdateError("uv did not record the exact verified replacement wheel")
    digest = pin[1] if pin is not None else _wheel_digest(version, name)
    hashes = _object(archive.get("hashes", {}))
    if "hash" in archive or "sha256" in hashes:
        if ("hash" in archive and archive["hash"] != f"sha256={digest}") or (
            "sha256" in hashes and hashes["sha256"] != digest
        ):
            raise UpdateError("installed wheel SHA-256 does not match the official release")
    try:
        _ = wheel.lstat()
    except FileNotFoundError:
        if pin is not None:
            raise UpdateError("verified replacement wheel disappeared before verification") from None
        # A previous update stages the wheel temporarily. Re-fetch its official
        # bytes rather than trusting the vanished path or an archive hash alone.
        wheel = None
    _match_wheel_payload(_wheel_bytes(version, digest, wheel), site, info)


def _owned_install(
    root: Path, bin_dir: Path, site: Path, version: str, *,
    commit: str | None = None, wheel: tuple[Path, str] | None = None,
) -> _Install:
    # A receipt alone is not ownership: bind the environment, distribution/source,
    # all removal targets, and the current exported launcher bytes or symlinks.
    receipt = root / "uv-receipt.toml"
    if (
        root.resolve(strict=True) != root or not site.is_relative_to(root)
        or not _plain_file(root / "pyvenv.cfg") or not _plain_file(receipt)
    ):
        raise UpdateError("not a regular uv-managed EvoSpec tool environment")
    receipt_data = tomllib.loads(receipt.read_text(encoding="utf-8"))
    if set(receipt_data) != {"tool"}:
        raise UpdateError("unexpected uv receipt structure")
    tool = _object(receipt_data["tool"])
    requirements = tool.get("requirements")
    if (
        set(tool) - {"requirements", "entrypoints", "python", "options"}
        or not isinstance(requirements, list) or len(requirements) != 1
        or ("python" in tool and not isinstance(tool["python"], str))
    ):
        raise UpdateError("custom uv receipt; automatic replacement could discard settings or other packages")
    requirement = _object(requirements[0])
    options = _object(tool.get("options", {}))
    wheel_backed = "path" in requirement
    copy = "link-mode" in options
    if (
        requirement.get("name") != "evospec" or set(options) - {"link-mode", "no-index"}
        or (copy and options["link-mode"] != "copy")
        or ("no-index" in options and (not wheel_backed or options["no-index"] is not True))
    ):
        raise UpdateError("uv receipt has an unsupported package or custom install options")

    distributions = list(metadata.distributions(path=[str(site)]))
    if len(distributions) != 1:
        raise UpdateError("expected only the EvoSpec distribution in the uv tool environment")
    info = site / f"evospec-{version}.dist-info"
    if info.resolve(strict=True) != info or not all(
        _plain_file(info / name) for name in ("METADATA", "INSTALLER", "direct_url.json", "RECORD")
    ):
        raise UpdateError("unexpected EvoSpec distribution metadata location")
    dist = metadata.PathDistribution(info)
    if (
        dist.metadata["Name"] != "evospec" or dist.version != version
        or (dist.read_text("INSTALLER") or "").strip() != "uv"
    ):
        raise UpdateError("installed distribution does not match the uv receipt")
    direct: object = json.loads(dist.read_text("direct_url.json") or "null")
    source = _object(direct)

    rows = tool.get("entrypoints")
    if not isinstance(rows, list) or len(rows) != len(_SCRIPTS) or bin_dir.resolve(strict=True) != bin_dir:
        raise UpdateError("unexpected uv launcher inventory or executable directory")
    suffix = ".exe" if os.name == "nt" else ""
    expected = {name: bin_dir / (name + suffix) for name in _SCRIPTS}
    exported = expected["evospec"]
    scripts = root / ("Scripts" if os.name == "nt" else "bin")
    recorded: dict[Path, str | None] = {}
    internal_paths = {scripts / path.name for path in expected.values()}
    for entry in dist.files or ():
        target = Path(os.path.abspath(site / entry))
        if (
            entry.is_absolute() or target in recorded or target.resolve() != target
            or not (target.parent.is_relative_to(site / "evospec") or target.parent.is_relative_to(info)
                    or target in internal_paths)
        ):
            raise UpdateError("installed RECORD contains a foreign or ambiguous removal target")
        checksum = entry.hash
        recorded[target] = None if checksum is None else f"{checksum.mode}={checksum.value}"
    for path in (info / "METADATA", info / "INSTALLER", info / "direct_url.json", site / "evospec" / "version.py"):
        if not _plain_file(path) or recorded.get(path) != _record_digest(path.read_bytes()):
            raise UpdateError(f"installed distribution identity does not match its RECORD: {path.name}")
    for raw in rows:
        row = _object(raw)
        name, raw_path = row.get("name"), row.get("install-path")
        destination = expected.pop(name, None) if isinstance(name, str) else None
        if (
            set(row) != {"name", "install-path", "from"} or row.get("from") != "evospec"
            or destination is None or not isinstance(raw_path, str) or Path(raw_path) != destination
        ):
            raise UpdateError("uv launcher inventory contains a foreign or ambiguous target")
        internal = scripts / destination.name
        if internal.resolve(strict=True) != internal or not _plain_file(internal):
            raise UpdateError("unexpected launcher in the EvoSpec tool environment")
        content = internal.read_bytes()
        if recorded.get(internal) != _record_digest(content):
            raise UpdateError(f"installed launcher does not match its RECORD: {destination.name}")
        if os.name == "nt":
            # uv copies the launcher on Windows; a modified copy is not a safe removal target.
            owned = _plain_file(destination) and destination.read_bytes() == content
        else:
            owned = destination.is_symlink() and destination.resolve(strict=True) == internal
        if not owned:
            raise UpdateError(f"uv launcher no longer matches the installed EvoSpec tool: {destination.name}")
    if wheel_backed and commit is None:
        _prove_wheel(requirement, source, version, site, info, wheel)
    elif wheel is not None:
        raise UpdateError("uv did not retain the verified wheel install route")
    else:
        _prove_git(requirement, source, version, commit)
    return _Install(exported, wheel_backed, copy)


def _record_digest(content: bytes) -> str:
    return "sha256=" + urlsafe_b64encode(sha256(content).digest()).rstrip(b"=").decode("ascii")


def _perform(
    uv: Path, root: Path, bin_dir: Path, site: Path, python: Path,
    current: str, latest: str, env: dict[str, str], output: TextIO,
) -> int:
    before = _owned_install(root, bin_dir, site, current)
    launcher = before.launcher
    env.update(UV_TOOL_DIR=str(root.parent), UV_TOOL_BIN_DIR=str(bin_dir))
    if _command((str(launcher), "--version"), python.parent, env, 30, "current EvoSpec launcher check") != f"{current}\n":
        raise UpdateError(f"current EvoSpec launcher did not report {current}")
    link = ("--link-mode", "copy") if before.copy else ()

    def reinstall(*source: str) -> None:
        print(f"Updating EvoSpec {current} → {latest}…", file=output, flush=True)
        _ = _command(
            (str(uv), "--no-config", "tool", "install", "--no-python-downloads", "--python", str(python),
             "--reinstall-package", "evospec", *link, *source),
            python.parent, env, 300, "uv tool install",
        )

    if before.wheel_backed:
        name = _wheel_name(latest)
        digest = _wheel_digest(latest, name)
        raw = _wheel_bytes(latest, digest)
        with ZipFile(BytesIO(raw)) as archive:
            _ = _wheel_members(archive, f"evospec-{latest}.dist-info")
        with TemporaryDirectory(prefix="evospec-wheel-") as temporary:
            stage = Path(temporary).resolve(strict=True) / name
            if stage.write_bytes(raw) != len(raw):
                raise UpdateError("could not stage the complete verified release wheel")
            reinstall("--offline", "--no-index", str(stage))
            after = _owned_install(root, bin_dir, site, latest, wheel=(stage, digest))
    else:
        target = _tag_commit(latest)
        reinstall(f"evospec @ git+{_REPO}.git@{target}")
        after = _owned_install(root, bin_dir, site, latest, commit=target)
    if after != before:
        raise UpdateError("uv changed the installed launcher, source type or copy mode")
    if _command((str(launcher), "--version"), python.parent, env, 30, "installed EvoSpec version check") != f"{latest}\n":
        raise UpdateError(f"installed EvoSpec executable did not report {latest}")
    print(f"Updated EvoSpec to {latest}; verified {launcher}.", file=output)
    print(_REFRESH, file=output)
    return 0


def _failure(error: Exception, output: TextIO) -> int:
    # Do not echo arbitrary response data, installer output, or URL credentials.
    detail = str(error) if isinstance(error, UpdateError) else "unable to validate the release or uv installation"
    print(f"ERROR {detail}. Update not confirmed.", file=output)
    print(f"Check `evospec --version` and `uv tool list`; do not force executable collisions.\n"
          f"For a manual update, obtain and verify the wheel from {_REPO}/releases "
          "and install it with your original installer (for uv: `uv tool install --no-index <verified-wheel>`).",
          file=output)
    print("Project integrations were not changed. Refresh separately after confirming the runtime.", file=output)
    return 2


def _finish_windows(current: str, latest: str) -> int:
    try:
        if os.name != "nt" or sys.prefix != sys.base_prefix or runtime_version() != current:
            raise UpdateError("the foreground handoff no longer matches the selected EvoSpec install")
        return update_runtime(current, sys.stdout, foreground_release=latest)
    except (OSError, ValueError, RuntimeError) as error:
        return _failure(error, sys.stdout)


def _powershell_arg(value: str) -> str:
    if not value.isprintable() or "‘" in value or "’" in value:
        raise UpdateError("cannot safely display the foreground PowerShell command for this path")
    return "'" + value.replace("'", "''") + "'"


def update_runtime(current: str, output: TextIO, *, foreground_release: str | None = None) -> int:
    try:
        latest = _latest_version()
        if foreground_release is not None and latest != foreground_release:
            raise UpdateError("latest stable release changed; run `evospec update` again")
        if _key(current) >= _key(latest):
            state = "current" if current == latest else "ahead of that release"
            print(f"EvoSpec {current} is {state} (latest stable: {latest}); no changes.", file=output)
            print(_REFRESH, file=output)
            return 0
        env = _uv_environment()
        paths, excluded = _search_paths(Path.cwd().resolve(), env.get("PATH", ""))
        if sys.prefix != sys.base_prefix:
            environment = Path(sys.prefix).resolve()
            excluded = (*excluded, environment)
            paths = [path for path in paths if not path.is_relative_to(environment)]
        uv = _find_uv(paths, excluded)
        env["PATH"] = os.pathsep.join(map(str, paths))
        base: object = getattr(sys, "_base_executable", None)
        if not isinstance(base, str) or not Path(base).is_absolute():
            raise UpdateError("no usable base Python for the selected uv tool")
        python = Path(base).resolve(strict=True)
        if not _plain_file(python) or any(python.is_relative_to(path) for path in excluded):
            raise UpdateError("no trusted base Python outside the current project")
        if foreground_release is not None and (
            os.name != "nt" or Path(sys.executable).resolve(strict=True) != python or sys.base_prefix != sys.prefix
        ):
            raise UpdateError("use the exact base Python shown in the foreground command")
        tools_dir = Path(_command((str(uv), "--no-config", "tool", "dir"), python.parent, env, 15, "uv tool directory").strip())
        bin_dir = Path(_command((str(uv), "--no-config", "tool", "dir", "--bin"), python.parent, env, 15, "uv executable directory").strip())
        root = tools_dir / "evospec"
        site = Path(__file__).resolve(strict=True).parents[1]
        if (
            not tools_dir.is_absolute() or not bin_dir.is_absolute() or not site.is_relative_to(root)
            or (foreground_release is None and Path(sys.prefix).resolve() != root)
            or python.is_relative_to(root) or uv.is_relative_to(root)
        ):
            raise UpdateError("running EvoSpec is not the selected uv tool installation")
        if os.name != "nt" or foreground_release is not None:
            return _perform(uv, root, bin_dir, site, python, current, latest, env, output)
        _ = _owned_install(root, bin_dir, site, current)
        # Exit the copied launcher before the operator runs the update in the
        # foreground. This invocation never starts a background process.
        code = (
            "import sys; sys.path.insert(0, sys.argv.pop(1)); "
            "from evospec.update import _finish_windows; raise SystemExit(_finish_windows(*sys.argv[1:]))"
        )
        args = " ".join(map(_powershell_arg, (str(python), "-I", "-S", "-B", "-X", "utf8", "-c", code, str(site), current, latest)))
        print(f"No update started. After closing other EvoSpec processes, run in the same PowerShell environment:\n& {args}", file=output)
        return 3  # Foreground action required; nothing is running.
    except (OSError, ValueError, RuntimeError, BadZipFile) as error:
        return _failure(error, output)
