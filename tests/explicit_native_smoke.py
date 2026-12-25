"""Run python -I -B tests/explicit_native_smoke.py. Discovery only, no model turns."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).parents[1]))

from evospec.action_catalog import ACTIONS, POLICY
from tests._tempdir import TemporaryDirectory
from tests.codex_native_smoke import _environment, _server as codex_server
from tests.opencode_native_smoke import _server as opencode_server

PACKAGE = Path(__file__).resolve().parents[1] / "evospec/resources"


def stage(root: Path, provider: str) -> None:
    source = "opencode/commands" if provider == "opencode" else "codex/skills"
    target = ".opencode/commands" if provider == "opencode" else ".agents/skills"
    # A fixture must never merge into an existing command or skill tree.
    shutil.copytree(PACKAGE / source, root / target)


def controls(root: Path) -> None:
    for name in ("visible-control", "hidden-control"):
        folder = root / ".agents/skills" / name
        (folder / "agents").mkdir(parents=True)
        metadata = 'metadata:\n  opencode/autoinvoke: "false"\n' if name == "hidden-control" else ""
        (folder / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Probe {name}\n{metadata}---\nBody-{name}\n", encoding="utf8")
        if name == "hidden-control":
            (folder / "agents/openai.yaml").write_text(POLICY, encoding="utf8")


def check_opencode(binary: str, root: Path, env: dict[str, str], combined: bool) -> None:
    for method in ("command.list", "skill.list"):
        commands = method == "command.list"
        key, prefix = ("name", "evospec.") if commands else ("id", "evospec-")
        expected = {prefix + a.name: a.help for a in ACTIONS} if commands or combined else {}
        counts: list[int] = []
        stable = 0
        with opencode_server(binary, root, env, method=method) as inventory:
            deadline = time.monotonic() + 20
            while (remaining := deadline - time.monotonic()) > 0:
                reply = inventory(remaining)
                assert root.samefile(reply["location"]["directory"])
                rows = [r for r in reply["data"] if r[key].startswith("evospec")]
                counts.append(len(rows))
                found = {r[key]: r["description"] for r in rows}
                assert len(found) == len(rows), "duplicate OpenCode entries"
                assert found.items() <= expected.items(), found
                if not commands:
                    for row in rows:
                        assert row["autoinvoke"] is False
                        skill = root / ".agents/skills" / row["id"] / "SKILL.md"
                        assert skill.samefile(row["path"])
                        assert row["content"].strip() == skill.read_text("utf8").split("\n---\n")[1].strip()
                ready = bool(reply["data"])
                if not commands:
                    policies = {r["id"]: r.get("autoinvoke", True) for r in reply["data"]}
                    ready = policies.get("visible-control") is True and policies.get("hidden-control") is False
                stable = stable + 1 if ready and found == expected else 0
                if stable >= 2:
                    break
                time.sleep(0.2)
            assert stable >= 2, counts
        print(method, counts)


def check_codex(binary: str, root: Path, env: dict[str, str]) -> None:
    home = Path(env["CODEX_HOME"])
    (home / "config.toml").write_text(
        'check_for_update_on_startup=false\ncli_auth_credentials_store="ephemeral"\n'
        f'[projects.{json.dumps(str(root), ensure_ascii=False)}]\ntrust_level="trusted"\n'
        '[features]\nplugins=false\napps=false\nmemories=false\n', encoding="utf8",
    )
    with codex_server(binary, root, env) as host:
        host.rpc("initialize", clientInfo={"name": "catalog_smoke", "version": "1"},
                 capabilities={"experimentalApi": True})
        host.send(method="initialized", params={})
        for reload in (False, True):
            result, = host.rpc("skills/list", cwds=[str(root)], forceReload=reload)["data"]
            assert not result["errors"]
            entries = [s for s in result["skills"] if s["name"].startswith("evospec")]
            assert len(entries) == len(ACTIONS)
            assert {s["name"]: s["description"] for s in entries} == {"evospec-" + a.name: a.help for a in ACTIONS}
            for skill in entries:
                assert skill["scope"] == "repo" and skill["enabled"]
                assert (root / ".agents/skills" / skill["name"] / "SKILL.md").samefile(skill["path"])
    prompt = subprocess.check_output([binary, "debug", "prompt-input", "Hello"], env=env, cwd=root, timeout=25)
    context = json.dumps(json.loads(prompt))
    assert "visible-control" in context and "hidden-control" not in context
    assert "Body-visible-control" not in context and "# EvoSpec" not in context
    assert not any("evospec-" + a.name in context or "evospec." + a.name in context for a in ACTIONS)
    print("skills/list", len(entries), "cold + reload, prompt controls passed")


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit(__doc__)
    codex = shutil.which("codex.exe" if os.name == "nt" else "codex")
    opencode = shutil.which("opencode.exe" if os.name == "nt" else "opencode")
    if not opencode and os.name == "nt" and (shim := shutil.which("opencode.cmd")):
        opencode = str(Path(shim).parent / "node_modules/@opencode/cli/bin/opencode.exe")
    assert codex and opencode
    for providers in (("opencode",), ("codex",), ("opencode", "codex")):
        with TemporaryDirectory(prefix="catalog-") as folder:
            base = Path(folder).resolve()
            for parent in base.parents:
                if any((parent / name).exists() for name in (".opencode", ".agents/skills", ".claude/skills",
                                                             "opencode.json", "opencode.jsonc", ".codex")):
                    raise SystemExit("Use a temporary directory without inherited host configuration")
            env = _environment(base)
            env.update(OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1", NO_PROXY="127.0.0.1")
            root = base / "project Ω"
            root.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=root, env=env, check=True)
            for provider in providers:
                stage(root, provider)
            controls(root)
            print(providers)
            if "opencode" in providers:
                check_opencode(opencode, root, env, len(providers) == 2)
            if "codex" in providers:
                check_codex(codex, root, env)
            assert not (root / ".evospec").exists()
            assert not (Path(env["CODEX_HOME"]) / "auth.json").exists()


if __name__ == "__main__":
    main()
