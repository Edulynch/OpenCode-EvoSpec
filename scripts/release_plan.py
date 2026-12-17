"""Derive a release from the reviewed version and changelog, without writing Git state."""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from pathlib import Path


def version(tag: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError("Expected stable vMAJOR.MINOR.PATCH")
    return tuple(map(int, tag[1:].split(".")))


def notes(tag: str, changelog: str) -> str:
    version(tag)
    sections = re.split(r"(?m)^## ", changelog)[1:]
    matching = [s for s in sections if s.startswith(tag[1:] + " - ")]
    if len(matching) != 1 or matching[0] != sections[0]:
        raise ValueError("Expected one leading changelog section for " + tag)
    title, _, body = matching[0].partition("\n")
    if not title.split(" - ", 1)[1].strip() or not body.strip():
        raise ValueError("Missing release title or notes")
    return matching[0].strip()


def command(*args: str) -> str:
    return subprocess.check_output(args, encoding="utf-8").strip()


def main() -> None:
    tag = Path(".project-version").read_bytes().decode("ascii")
    previous = command("git", "show", "HEAD^1:.project-version")
    if tag == previous:
        print("Version unchanged. No publication.")
        return
    if version(tag) <= version(previous):
        raise ValueError("Version must increase")
    body = notes(tag, Path("CHANGELOG.md").read_text(encoding="utf-8"))
    if not command("git", "diff", "--name-only", "HEAD^1", "HEAD", "--", "CHANGELOG.md"):
        raise ValueError("Review the changelog in the release PR")
    sha = os.environ["GITHUB_SHA"]
    repo = os.environ["GITHUB_REPOSITORY"]
    latest = command("gh", "api", f"repos/{repo}/releases/latest", "--jq", ".tag_name")
    if version(tag) <= version(latest):
        raise ValueError("Version must exceed the latest public release")
    pulls = json.loads(command("gh", "api", f"repos/{repo}/commits/{sha}/pulls"))
    eligible = [pr["number"] for pr in pulls if pr["merge_commit_sha"] == sha
                and pr["base"]["ref"] == "master" and pr["head"]["repo"]["full_name"] == repo]
    if len(eligible) != 1:
        raise ValueError("Expected one canonical master merge")
    pr = json.loads(command("gh", "api", f"repos/{repo}/pulls/{eligible[0]}"))
    if (not pr["merged"] or pr["merge_commit_sha"] != sha or pr["title"] != f"release: {tag}"
            or pr["merged_by"]["login"] != repo.split("/")[0]):
        raise ValueError("Expected owner merge of a release PR for this version")
    if os.environ.get("IMMUTABLE_CONFIRMED") != "true":
        raise ValueError("Immutable releases required")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"tag={tag}", file=output)
        print("notes=" + base64.b64encode(body.encode()).decode(), file=output)


if __name__ == "__main__":
    main()
