from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evospec.version import VERSION_FILE, source_version


@dataclass(frozen=True, slots=True)
class GitResult:
    returncode: int
    stdout: bytes
    stderr: bytes


def validate_release_identity(repository: Path) -> str | None:
    """Return an error when the repository lacks the exact release tag identity."""
    try:
        version = source_version(repository)
    except (OSError, ValueError) as error:
        return str(error)

    tag_name = f"v{version}"
    tag_reference = f"refs/tags/{tag_name}"
    tag_type = _git(repository, "cat-file", "-t", tag_reference)
    if tag_type.returncode != 0:
        return f"missing release tag {tag_name}"
    if tag_type.stdout.strip() != b"tag":
        return f"release tag {tag_name} must be annotated"

    annotation = _git(repository, "cat-file", "tag", tag_reference)
    header, separator, _ = annotation.stdout.partition(b"\n\n")
    embedded_names = [line[4:] for line in header.split(b"\n") if line.startswith(b"tag ")]
    if annotation.returncode != 0 or not separator or embedded_names != [tag_name.encode("ascii")]:
        return f"release tag {tag_name} must embed the same tag name"

    tagged_commit = _git(repository, "rev-parse", f"{tag_reference}^{{commit}}")
    head_commit = _git(repository, "rev-parse", "HEAD")
    if tagged_commit.returncode != 0 or head_commit.returncode != 0:
        return "release identity requires a Git HEAD and readable tag target"
    commit = tagged_commit.stdout.strip()
    if commit != head_commit.stdout.strip():
        return f"release tag {tag_name} must point at HEAD"
    commit_id = commit.decode("ascii")
    entry = _git(repository, "ls-tree", commit_id, "--", VERSION_FILE)
    if entry.returncode != 0 or not entry.stdout.startswith((b"100644 blob ", b"100755 blob ")):
        return f"release tag {tag_name} requires a committed regular {VERSION_FILE}"
    committed = _git(repository, "cat-file", "blob", f"{commit_id}:{VERSION_FILE}")
    if committed.returncode != 0:
        return f"release tag {tag_name} requires a readable committed {VERSION_FILE}"
    if committed.stdout != tag_name.encode("ascii"):
        return f"committed {VERSION_FILE} at release tag {tag_name} disagrees with the working authority"
    return None


def _git(repository: Path, *arguments: str) -> GitResult:
    try:
        completed = subprocess.run(
            ("git", *arguments),
            capture_output=True,
            check=False,
            cwd=repository,
        )
    except FileNotFoundError:
        return GitResult(127, b"", b"git executable not found")
    return GitResult(completed.returncode, completed.stdout, completed.stderr)


def main() -> int:
    """Validate the release tag for the current repository without mutating Git state."""
    repository = Path(__file__).resolve().parents[1]
    if sys.argv[1:] == ["--version"]:
        try:
            print(source_version(repository))
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if sys.argv[1:]:
        print("usage: validate_release_identity.py [--version]", file=sys.stderr)
        return 2
    error = validate_release_identity(repository)
    if error is None:
        return 0
    print(error, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
