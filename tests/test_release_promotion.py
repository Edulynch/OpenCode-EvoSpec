"""Exercise release planning and the actual metadata-only guard without network access."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import release_plan
from tests._tempdir import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
REPO = "Edulynch/OpenCode-EvoSpec"


class PromotionTests(unittest.TestCase):
    def test_superseded_head_cannot_post_a_status(self) -> None:
        script = self.guard_script()
        with TemporaryDirectory() as temp:
            path = Path(temp) / "event.json"
            path.write_text(json.dumps({
                "number": 7, "pull_request": {"head": {"sha": "a" * 40}},
            }), encoding="utf-8")
            env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_TOKEN": "offline-test-token"}
            current = {"number": 7, "head": {"sha": "b" * 40}}
            with patch.dict(os.environ, env, clear=True), patch("urllib.request.urlopen") as send:
                send.side_effect = [io.BytesIO(json.dumps(current).encode())]
                with self.assertRaises(SystemExit) as stopped:
                    exec(script, {})
                self.assertEqual(stopped.exception.code, 0)
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0].get_method(), "GET")

    def guard_script(self) -> str:
        workflow = (WORKFLOWS / "promotion-guard.yml").read_text(encoding="utf-8")
        return textwrap.dedent(workflow.split("<<'PY'\n")[1].rsplit("\n          PY", 1)[0])

    def test_draft_ready_and_invalid_source(self) -> None:
        script = self.guard_script()
        repo = {"full_name": REPO}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "event.json"
            for draft, source, expected in (
                (True, REPO, "pending"), (False, REPO, "success"), (True, REPO, "pending"),
                (None, REPO, "failure"), (False, "fork/repo", "failure"), (True, "fork/repo", "failure"),
            ):
                pr = {"number": 1, "state": "open", "draft": draft, "base": {"ref": "master", "repo": repo},
                      "head": {"sha": "a" * 40, "ref": "develop", "repo": {"full_name": source}}}
                path.write_text(json.dumps({"number": 1, "repository": repo, "pull_request": pr | {"draft": not draft}}), encoding="utf-8")
                env = {"GITHUB_EVENT_PATH": str(path), "REPOSITORY": REPO, "GITHUB_TOKEN": "mock", "RUN_ID": "1"}
                with patch.dict(os.environ, env, clear=True), patch("urllib.request.urlopen") as send:
                    posted = send.return_value
                    posted.__enter__.return_value.status = 201
                    send.side_effect = [io.BytesIO(json.dumps(pr).encode()), posted]
                    if expected == "failure":
                        with self.assertRaisesRegex(SystemExit, "PROMOTION_SOURCE_INVALID"):
                            exec(script, {})
                    else:
                        exec(script, {})
                    self.assertEqual(json.loads(send.call_args.args[0].data)["state"], expected)

    def test_release_notes(self) -> None:
        tag = (ROOT / ".project-version").read_bytes().decode("ascii")
        release_plan.notes(tag, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        section = "## 1.2.3 - Title\n- Fix\n"
        self.assertEqual(release_plan.notes("v1.2.3", section + "## Older\nold"), section[3:].strip())
        for bad in ("", "## 1.2.3 - Title\n", section * 2, "## Other\n" + section):
            with self.assertRaises(ValueError):
                release_plan.notes("v1.2.3", bad)
        for bad in ("1.0.0", "v01.0.0", "v1.0.0-rc1"):
            with self.assertRaises(ValueError):
                release_plan.version(bad)

    def test_release_authority(self) -> None:
        tag = (ROOT / ".project-version").read_bytes().decode("ascii")
        pr = {"number": 3, "merge_commit_sha": "abc", "merged": True, "title": "release: " + tag,
              "base": {"ref": "master"}, "head": {"repo": {"full_name": REPO}},
              "merged_by": {"login": "Edulynch"}}
        with TemporaryDirectory() as temp:
            output = Path(temp) / "out"
            env = {"GITHUB_OUTPUT": str(output), "GITHUB_SHA": "abc",
                   "GITHUB_REPOSITORY": REPO, "IMMUTABLE_CONFIRMED": "true"}
            with patch.dict(os.environ, env, clear=True):
                with patch.object(release_plan, "command", return_value=tag) as call:
                    release_plan.main()
                    self.assertEqual(call.call_count, 1)
                for change in ({"merged_by": {"login": "other"}}, {"title": "docs"}, {"merge_commit_sha": "old"}):
                    answers = ["v0.0.1", "CHANGELOG.md", "v0.0.1", json.dumps([pr]), json.dumps(pr | change)]
                    with patch.object(release_plan, "command", side_effect=answers), self.assertRaises(ValueError):
                        release_plan.main()
                for answers in (["v999.0.0"], ["v0.0.1", ""], ["v0.0.1", "CHANGELOG.md", tag]):
                    with patch.object(release_plan, "command", side_effect=answers), self.assertRaises(ValueError):
                        release_plan.main()
                self.assertFalse(output.exists())
                answers = ["v0.0.1", "CHANGELOG.md", "v0.0.1", json.dumps([pr]), json.dumps(pr)]
                with patch.object(release_plan, "command", side_effect=answers):
                    release_plan.main()
                self.assertIn("tag=" + tag, output.read_text(encoding="utf-8"))

    def test_verification_credentials_are_metadata_only(self) -> None:
        workflow = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        verify = workflow.split("\n  verify:\n", 1)[1]
        metadata, downloads = verify.split("      - name: Verify anonymous downloads")
        self.assertIn("permissions:\n      contents: read\n    steps:", metadata)
        self.assertIn("GH_TOKEN: ${{ github.token }}", metadata)
        self.assertIn('gh api "repos/$GH_REPO/releases/tags/$TAG"', metadata)
        self.assertNotIn("curl ", metadata)
        self.assertNotRegex(downloads.lower(), r"token|authorization|secrets\.|gh api")
        self.assertIn("curl -q -fsSL --proto '=https' --retry 4 --retry-all-errors", downloads)
        self.assertIn('= "$INVENTORY"', downloads)
        self.assertIn("sha256sum --strict -c SHA256SUMS", downloads)

    def test_verification_scripts_offline(self) -> None:
        bash = shutil.which("bash")
        if os.name == "nt":
            git = shutil.which("git")
            shell = Path(git).resolve().parent.parent / "bin" / "bash.exe" if git else None
            bash = str(shell) if shell and shell.is_file() else None
        if not bash or not shutil.which("jq"):
            self.skipTest("verification scripts require Bash and jq")

        workflow = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        verify = workflow.split("\n  verify:\n", 1)[1]
        metadata, downloads = [
            textwrap.dedent(step.split("        run: |\n", 1)[1])
            for step in verify.split("      - name: ")[1:]
        ]
        env = {"PATH": os.environ["PATH"], "GH_REPO": REPO, "TAG": "v1.2.3", "ID": "42"}
        fixture = """
            sleep() { :; }
            gh() {
              [[ "$GH_TOKEN" == synthetic && "$1" == api ]] || exit 99
              echo request >> calls
              if [[ "$MODE" == denied || ! -f retried ]]; then
                touch retried
                echo 'HTTP 403' >&2
                return 1
              fi
              echo "$RELEASE"
            }
        """
        release = {"id": 42, "tag_name": "v1.2.3", "immutable": True,
                   "draft": False, "prerelease": False, "assets": [{}, {}, {}]}
        for mode, fields, expected in (
            ("retry", {}, True), ("denied", {}, False), ("retry", {"immutable": False}, False),
            ("retry", {"id": 43}, False), ("retry", {"draft": True}, False),
            ("retry", {"tag_name": "v1.2.4"}, False),
        ):
            with self.subTest(mode=mode, fields=fields), TemporaryDirectory() as tmp:
                result = subprocess.run(
                    [bash, "-c", fixture + metadata], cwd=tmp, capture_output=True,
                    env=env | {"MODE": mode, "GH_TOKEN": "synthetic", "RELEASE": json.dumps(release | fields)},
                )
                self.assertEqual(result.returncode == 0, expected, result.stderr)
                self.assertEqual(len((Path(tmp) / "calls").read_text().splitlines()), 5 if mode == "denied" else 2)

        fixture = """
            curl() {
              [[ ! -v GH_TOKEN && "$*" != *Authorization* ]] || exit 99
              if [[ "$MODE" == denied ]]; then echo 'HTTP 403' >&2; return 22; fi
              cp "../$name" "$name"
            }
            printf wheel > evospec-1.2.3-py3-none-any.whl
            printf source > evospec-1.2.3.tar.gz
            sha256sum evospec-* > SHA256SUMS
            INVENTORY="$(sha256sum * | LC_ALL=C sort | base64 -w0)"
            if [[ "$MODE" == tampered ]]; then printf bad > evospec-1.2.3.tar.gz; fi
        """
        for mode in ("ok", "denied", "tampered"):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                result = subprocess.run(
                    [bash, "-c", fixture + downloads], cwd=tmp, capture_output=True, env=env | {"MODE": mode},
                )
                self.assertEqual(result.returncode == 0, mode == "ok", result.stderr)

    def test_writers_are_isolated(self) -> None:
        workflow = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        self.assertIn("github.event.workflow_run.head_sha == github.sha", workflow)
        self.assertIn("uses: ./.github/workflows/ci.yml", workflow)
        self.assertIn("artifact-ids: ${{ needs.qualify.outputs.artifact-id }}", workflow)
        self.assertEqual(workflow.count("contents: write"), 3)
        for job in ("tag", "draft", "publish"):
            block = workflow.split("\n  " + job + ":\n")[1].split("\n\n  ")[0]
            self.assertIn("contents: write", block)
            self.assertIn("git/ref/heads/master", block)
            self.assertNotIn("actions/checkout", block)
            self.assertNotIn("scripts/", block)
        self.assertIn("and .immutable", workflow)
        self.assertNotIn("--clobber", workflow)
