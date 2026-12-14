"""Bounded source observation and historical mapping for Composed adoption."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import stat
import subprocess
import unicodedata
from hashlib import sha256
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from .domain import PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_STACK_PATH, ContinuityError

TARGETS = (".evospec/continuity.json", PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH)
_MAX_SOURCE = 64 * 1024
_MAX_ORIGINALS = 192 * 1024
_MAX_SOURCES = 16
_SOURCE_PAGE = 3072
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_PRIVATE_NAME = re.compile(
    r"(?:^|[._ -])(?:env|secrets?|credentials?|passwords?|tokens?|private|id_rsa|id_ed25519)(?:$|[._ -])", re.I,
)
_SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[A-Za-z0-9_-]{20,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}"
    rb"|(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)\s*[:=]\s*['\"]?[A-Za-z0-9_+/.=-]{16,}",
    re.I,
)
_TEXT_SUFFIXES = {
    ".md", ".markdown", ".rst", ".txt", ".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".go", ".rs",
    ".java", ".kt", ".cs", ".rb", ".php", ".c", ".h", ".cpp", ".hpp", ".html", ".css", ".sql",
}
_MARKERS = (".specify/memory/constitution.md", ".specify/templates/spec-template.md", "openspec", ".kiro/specs")
_SPEC_KIT_ROLES = {
    "spec.md": ["FEATURE", "CRITERION"],
    "plan.md": ["PLAN"],
    "tasks.md": ["TASK"],
    "research.md": ["DECISION", "EVIDENCE"],
}
_GAP_TRANSITIONS = {
    "UNDOCUMENTED": {"PARTIAL", "DOCUMENTED", "CONFLICTING", "INDETERMINABLE"},
    "PARTIAL": {"DOCUMENTED", "CONFLICTING", "INDETERMINABLE"},
    "CONFLICTING": {"PARTIAL", "DOCUMENTED", "INDETERMINABLE"},
    "INDETERMINABLE": {"PARTIAL", "DOCUMENTED", "CONFLICTING"},
    "DOCUMENTED": {"CONFLICTING"},
}


def encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(value: object) -> str:
    return sha256(encode(value)).hexdigest()


def fields(value: object, required: set[str], optional: set[str] | None = None) -> dict[str, object]:
    if type(value) is not dict or not required <= value.keys() <= required | (optional or set()):
        raise ContinuityError("INVALID_REQUEST", "adoption fields are not exact")
    return cast(dict[str, object], value)


def _items(value: object, maximum: int) -> list[object]:
    if type(value) is not list or len(value) > maximum:
        raise ContinuityError("INVALID_REQUEST", "adoption requires a bounded list")
    return cast(list[object], value)


def _line(value: object, maximum: int) -> str:
    if (
        not isinstance(value, str) or not value or value.strip() != value
        or any(not part.isprintable() for part in value)
    ):
        raise ContinuityError("INVALID_REQUEST", "adoption metadata requires nonblank printable single lines")
    try:
        raw = value.encode("utf-8")
    except UnicodeError as error:
        raise ContinuityError("INVALID_REQUEST", "adoption metadata is not UTF-8") from error
    if len(raw) > maximum or _SECRET.search(raw):
        raise ContinuityError("INVALID_REQUEST", "adoption metadata exceeds its bound or contains credential-like material")
    return value


def _path(value: object, *, source: bool = False) -> str:
    path = _line(value, 240)
    for part in path.split("/"):
        if (
            not 1 <= len(part) <= 100 or part.startswith(" ") or part.endswith((" ", "."))
            or unicodedata.category(part[0]).startswith("M")
            or any(char not in "_.- " and unicodedata.category(char)[0] not in "LMN" for char in part)
            or path_key(part) in {".git", ".evospec", ".opencode", ".ssh", ".aws", ".gnupg"}
            or _PRIVATE_NAME.search(part)
            or re.fullmatch(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", part.split(".", 1)[0].rstrip(" "), re.I)
        ):
            raise ContinuityError("UNSAFE_PATH", "adoption requires safe repository-relative paths")
    if source and (
        path_key(path) in {path_key(item) for item in TARGETS}
        or Path(path).suffix.lower() not in _TEXT_SUFFIXES
    ):
        raise ContinuityError("UNSAFE_PATH", "adoption only reads selected text evidence outside authority targets")
    return path


def path_key(path: str) -> str:
    """Conservative portable alias key; never replaces the original evidence path."""
    return unicodedata.normalize("NFC", path.casefold())


def _local(root: Path, relative: str) -> tuple[Path, int] | None:
    path = root
    try:
        parts = relative.split("/")
        for index, part in enumerate(parts):
            path /= part
            info = path.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode))
            ):
                raise ContinuityError("UNSAFE_PATH", "adoption refuses links and non-directory ancestors")
            if index == len(parts) - 1:
                return path, info.st_mode
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "could not inspect selected source path") from error
    return None


def _local_bytes(root: Path, relative: str) -> bytes:
    found = _local(root, relative)
    if found is None:
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", f"{relative} was not observed")
    path, mode = found
    if not stat.S_ISREG(mode):
        raise ContinuityError("UNSAFE_PATH", "selected adoption sources must be unaliased regular files")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path:
                raise ContinuityError("UNSAFE_PATH", "selected adoption sources must be unaliased regular files")
            return handle.read(_MAX_SOURCE + 1)
    except OSError as error:
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", f"{relative} cannot be read") from error


def _git(root: Path, *args: str, allow_missing: bool = False) -> bytes | None:
    # Only local object reads. Ignore injected Git configuration, replace refs, and promisor fetching.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0",
    )
    try:
        executable = shutil.which("git.exe" if os.name == "nt" else "git")
        if not executable or Path(executable).resolve().is_relative_to(root):
            raise OSError("host Git executable is unavailable")
        result = subprocess.run(
            (str(Path(executable).resolve()), "--no-replace-objects", "--literal-pathspecs", *args),
            cwd=root, env=env, capture_output=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "local Git observation failed") from error
    if result.returncode != 0:
        if allow_missing:
            return None
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "the requested local Git object is unavailable")
    return result.stdout


def _git_head(root: Path) -> str | None:
    if _local(root, ".git") is None:
        return None
    top = _git(root, "rev-parse", "--show-toplevel")
    if not top or Path(os.fsdecode(top.rstrip(b"\r\n"))).resolve() != root:
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "Git does not identify the executing project root")
    head = _git(root, "rev-parse", "--verify", "HEAD", allow_missing=True)
    if head is None:
        return None
    identity = head.strip().decode("ascii", errors="replace")
    if not _OID.fullmatch(identity):
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "local Git HEAD does not identify a commit")
    return identity


def _git_bytes(root: Path, selector: dict[str, object]) -> bytes:
    rev = cast(str, selector["revision"])
    if _git(root, "cat-file", "-t", rev) != b"commit\n":
        raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "history requires an exact local commit object")
    oid, object_type = rev, "commit"
    if selector["kind"] == "GIT_FILE":
        relative = cast(str, selector["path"])
        tree = _git(root, "ls-tree", "-z", "--full-tree", rev, "--", relative)
        match = re.fullmatch(rb"100(?:644|755) blob ([0-9a-f]+)\t" + re.escape(relative.encode()) + rb"\x00", tree or b"")
        if match is None:
            raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "Git path is not an exact regular blob in that commit")
        oid, object_type = match[1].decode("ascii"), "blob"
    size = _git(root, "cat-file", "-s", oid)
    if size is None or int(size) > _MAX_SOURCE:
        raise ContinuityError("LIMIT_EXCEEDED", "selected Git object exceeds 64 KiB")
    return _git(root, "cat-file", object_type, oid) or b""


def _selector(value: object) -> dict[str, object]:
    if type(value) is not dict or value.get("kind") not in ("LOCAL", "GIT_FILE", "GIT_COMMIT", "PUBLIC_COPY"):
        raise ContinuityError("INVALID_REQUEST", "adoption requires a supported exact source kind")
    kind = value["kind"]
    required = {"kind", "disposition", "role"}
    if kind != "GIT_COMMIT":
        required.add("path")
    if kind in ("GIT_FILE", "GIT_COMMIT"):
        required.add("revision")
    if kind == "PUBLIC_COPY":
        required.add("url")
    item = fields(value, required, {"note"})
    if item["disposition"] not in ("SELECTED", "EXCLUDED", "NOT_OBSERVED") or (
        item["disposition"] != "SELECTED" and "note" not in item
    ):
        raise ContinuityError("INVALID_REQUEST", "omitted sources require an explicit disposition and reason")
    if item["role"] not in ("DOCUMENT", "CODE", "TEST", "HISTORY", "ISSUE", "PR"):
        raise ContinuityError("INVALID_REQUEST", "invalid adoption source role")
    result = dict(item)
    if "path" in item:
        result["path"] = _path(item["path"], source=True)
    if "revision" in item and not _OID.fullmatch(_line(item["revision"], 64)):
        raise ContinuityError("INVALID_REQUEST", "Git sources require a full lowercase commit object ID")
    if "note" in item:
        result["note"] = _line(item["note"], 240)
    if kind == "PUBLIC_COPY":
        url = _line(item["url"], 240)
        parsed = urlsplit(url)
        route = "issues" if item["role"] == "ISSUE" else "pull" if item["role"] == "PR" else ""
        if (
            not route or parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.query
            or not re.fullmatch(rf"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/{route}/[1-9][0-9]*", parsed.path)
            or parsed.fragment and not re.fullmatch(r"issue(?:comment)?-[1-9][0-9]*", parsed.fragment)
        ):
            raise ContinuityError("INVALID_REQUEST", "public copies require a canonical public GitHub issue or PR URL")
    return result


def selectors(value: object) -> list[dict[str, object]]:
    return sorted((_selector(raw) for raw in _items(value, _MAX_SOURCES)), key=encode)


def observe(root: Path, repository_id: str, source_selectors: object) -> tuple[dict[str, object], dict[str, str]]:
    """Probe only fixed structure and exact source selectors. Return exact originals separately."""
    head = _git_head(root)
    found = [path for path in _MARKERS if _local(root, path) is not None]
    framework = "SPEC_KIT" if any(path.startswith(".specify/") for path in found) else "UNKNOWN" if found else "CUSTOM_OR_UNKNOWN"
    originals: dict[str, str] = {}
    sources: list[dict[str, object]] = []
    identities: set[str] = set()
    selection: list[tuple[str, dict[str, object]]] = []
    for item in selectors(source_selectors):
        identity = [repository_id, item["kind"], item.get("revision"), item.get("url"), path_key(str(item.get("path", "")))]
        source_id = "SRC-" + _digest(identity)
        if source_id in identities:
            raise ContinuityError("ADOPTION_IDENTITY_CONFLICT", "a source identity was supplied more than once")
        identities.add(source_id)
        selection.append((source_id, item))
    total = 0
    for source_id, item in selection:
        observed: dict[str, object] = {"id": source_id, "selector": item}
        path = str(item.get("path", ""))
        if framework == "SPEC_KIT":
            if path == ".specify/memory/constitution.md":
                observed["spec_kit_candidates"] = ["CONSTITUTION"]
            elif re.fullmatch(r"specs/[0-9]{3,}-[^/]+/[^/]+", path):
                candidates = _SPEC_KIT_ROLES.get(path.rsplit("/", 1)[-1])
                if candidates:
                    observed["spec_kit_candidates"] = candidates
        if item["disposition"] == "SELECTED":
            kind = item["kind"]
            if kind in ("GIT_FILE", "GIT_COMMIT"):
                if head is None:
                    raise ContinuityError("ADOPTION_SOURCE_UNAVAILABLE", "Git history is unavailable in this exact root")
                raw_bytes = _git_bytes(root, item)
            else:
                raw_bytes = _local_bytes(root, path)
            total += len(raw_bytes)
            if len(raw_bytes) > _MAX_SOURCE or total > _MAX_ORIGINALS:
                raise ContinuityError("LIMIT_EXCEEDED", "selected adoption originals exceed 64 KiB each or 192 KiB total")
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeError as error:
                raise ContinuityError("INVALID_DOCUMENT", "adoption evidence must be exact UTF-8 text") from error
            if "\0" in text or _SECRET.search(raw_bytes):
                raise ContinuityError("ADOPTION_SENSITIVE_SOURCE", "selected source is binary or contains credential-like material")
            observed.update(
                sha256=sha256(raw_bytes).hexdigest(), bytes=len(raw_bytes),
                observation="CALLER_SUPPLIED_PUBLIC_COPY" if kind == "PUBLIC_COPY" else "LOCAL_BYTES",
            )
            originals[source_id] = base64.b64encode(raw_bytes).decode("ascii")
        sources.append(observed)
    material = {"repository_id": repository_id, "git_head": head, "framework": framework, "markers": found, "sources": sources}
    return {**material, "id": "SNAP-" + _digest(material)}, originals


def _refs(value: object, selected: set[str]) -> list[str]:
    refs = [_line(ref, 68) for ref in _items(value, 8)]
    if len(refs) != len(set(refs)) or not set(refs) <= selected:
        raise ContinuityError("ADOPTION_IDENTITY_CONFLICT", "historical references must name distinct selected source IDs")
    return refs


def material(
    snapshot: dict[str, object], originals: dict[str, str], proposal: dict[str, object],
    markdown: str, rationale: str, stack: bytes | None = None,
) -> dict[str, object]:
    """Validate the assessor's non-authoritative mapping and documented gap transitions."""
    selected = set(originals)
    if not selected:
        raise ContinuityError("INVALID_REQUEST", "adoption requires at least one selected original")
    if any(_SECRET.search(text.encode("utf-8")) for text in (markdown, rationale)) or (
        stack is not None and _SECRET.search(stack)
    ):
        raise ContinuityError("ADOPTION_SENSITIVE_SOURCE", "proposed governance contains credential-like material")
    targets: list[str] = list(TARGETS)
    if stack is not None:
        extra = (PROJECT_STACK_PATH, "specs/README.md")
        if any(
            item["disposition"] == "SELECTED" and item["kind"] != "GIT_FILE"
            and path_key(str(item.get("path", ""))) in {path_key(path) for path in extra}
            for item in selectors(proposal["sources"])
        ):
            raise ContinuityError("ADOPTION_SOURCE_CONFLICT", "keep Stack publication targets separate from selected originals")
        targets.extend(extra)
    mappings: list[dict[str, object]] = []
    keys: dict[str, str] = {}
    identities: set[str] = set()
    for raw in _items(proposal["mappings"], 24):
        item = fields(raw, {"key", "source", "anchor", "target", "classification", "summary"}, {"original_id", "supersedes"})
        key, source, anchor, target = (
            _line(item["key"], 48), _line(item["source"], 68), _line(item["anchor"], 160), _line(item["target"], 16),
        )
        if (
            source not in selected or target not in (
                "CONSTITUTION", "FEATURE", "INCREMENT", "PLAN", "TASK", "DECISION", "CRITERION", "EVIDENCE", "HISTORY",
            )
            or item["classification"] not in ("SOURCE_CLAIM", "OBSERVED_FACT")
        ):
            raise ContinuityError("INVALID_REQUEST", "mapping requires a selected source and a historical target kind")
        original = _line(item["original_id"], 120) if "original_id" in item else anchor
        identity = "MAP-" + _digest([source, original, target])
        prior = _line(item["supersedes"], 48) if "supersedes" in item else None
        if key in keys or identity in identities or (prior is not None and keys.get(prior) != target) or any(
            prior is not None and old.get("supersedes") == prior for old in mappings
        ):
            raise ContinuityError("ADOPTION_IDENTITY_CONFLICT", "mapping identities or supersession conflict")
        keys[key] = target
        identities.add(identity)
        mappings.append({**item, "id": identity, "summary": _line(item["summary"], 280)})
    if not mappings:
        raise ContinuityError("INVALID_REQUEST", "proposal requires at least one attributable mapping")
    mapped_sources = {item["source"] for item in mappings}
    gaps: list[dict[str, object]] = []
    for raw in _items(proposal["gaps"], 12):
        gap = fields(raw, {"question", "paths", "assessments"})
        question = _line(gap["question"], 180)
        paths = sorted(relevance_paths(gap["paths"], maximum=8))
        assessments: list[dict[str, object]] = []
        previous: str | None = None
        gap_id = "GAP-" + _digest([question, paths])
        if not paths or any(old["id"] == gap_id for old in gaps):
            raise ContinuityError("ADOPTION_IDENTITY_CONFLICT", "gaps require distinct identities and exact relevance paths")
        for raw_event in _items(gap["assessments"], 5):
            event = fields(raw_event, {"status", "sources", "findings", "missing"})
            status = _line(event["status"], 16)
            refs = _refs(event["sources"], selected)
            missing = "" if event["missing"] == "" else _line(event["missing"], 180)
            if (
                status not in _GAP_TRANSITIONS
                or (previous is not None and status not in _GAP_TRANSITIONS[previous])
                or len(refs) < (2 if status == "CONFLICTING" else 1)
                or (status == "DOCUMENTED") != (not missing)
            ):
                raise ContinuityError("INVALID_REQUEST", "Knowledge Gap state, transition, evidence, or missing knowledge is invalid")
            assessments.append({"status": status, "sources": refs, "findings": _line(event["findings"], 240), "missing": missing})
            previous = status
        if not assessments:
            raise ContinuityError("INVALID_REQUEST", "a Knowledge Gap needs an attributable assessment")
        gaps.append({"id": gap_id, "question": question, "paths": paths, "assessments": assessments})
    limits = [_line(value, 240) for value in _items(proposal["limitations"], 8)]
    if not limits:
        raise ContinuityError("INVALID_REQUEST", "describe source scope and unobserved material explicitly")
    return {
        "version": 1, "snapshot": snapshot, "mappings": mappings, "gaps": gaps, "limitations": limits,
        "selected_unmapped_sources": sorted(selected - mapped_sources),
        "targets": targets, "constitution_markdown": markdown, "rationale": rationale,
    }


def read_archive(content: bytes) -> tuple[dict[str, object], dict[str, str]]:
    """Decode an archive already checked against its admitted document digest."""
    try:
        payload = json.loads(content)
        if (
            type(payload) is not dict or payload.get("version") != 1
            or type(payload.get("snapshot")) is not dict or type(payload["snapshot"].get("sources")) is not list
            or type(payload.get("originals")) is not dict
        ):
            raise ValueError("unsupported adoption archive")
        originals = payload.pop("originals")
        return cast(dict[str, object], payload), cast(dict[str, str], originals)
    except (AttributeError, KeyError, ValueError, RecursionError) as error:
        raise ContinuityError("CORRUPT_CONTINUITY", "adoption history has invalid archive structure") from error


def verify_snapshot(root: Path, repository_id: str, archive: bytes) -> None:
    history, original = read_archive(archive)
    snapshot = cast(dict[str, object], history["snapshot"])
    selectors = [item["selector"] for item in cast(list[dict[str, object]], snapshot["sources"])]
    current, originals = observe(root, repository_id, selectors)
    if current != snapshot or originals != original:
        raise ContinuityError("ADOPTION_SOURCE_DRIFT", "selected source or inventory changed; preserve the exact approved snapshot")


def source_page(originals: dict[str, str], source_id: object, offset: object) -> dict[str, object]:
    if not isinstance(source_id, str) or source_id not in originals or type(offset) is not int or offset < 0:
        raise ContinuityError("INVALID_REQUEST", "source page requires a selected source ID and a nonnegative byte offset")
    raw = base64.b64decode(originals[source_id], validate=True)
    if offset > len(raw):
        raise ContinuityError("INVALID_REQUEST", "source page offset is past the end")
    end = min(len(raw), offset + _SOURCE_PAGE)
    return {
        "source_id": source_id, "encoding": "base64", "offset": offset, "bytes": len(raw),
        "content": base64.b64encode(raw[offset:end]).decode("ascii"),
        "next_offset": end if end < len(raw) else None,
    }


def relevance_paths(value: object, *, maximum: int = 32) -> list[str]:
    paths = [_path(path) for path in _items(value, maximum)]
    if not paths:
        raise ContinuityError("INVALID_REQUEST", "adoption impact needs exact relevance paths")
    if len(paths) != len({path_key(path) for path in paths}):
        raise ContinuityError("ADOPTION_IDENTITY_CONFLICT", "relevance paths must not contain aliases")
    return paths


def impact_paths(value: object) -> set[str]:
    return {path_key(path) for path in relevance_paths(value)}
