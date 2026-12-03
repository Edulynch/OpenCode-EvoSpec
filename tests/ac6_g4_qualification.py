"""One-shot G4 evidence only; use existing installer fixture routes."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from tests.installed_runtime_smoke import (
    _composed_specification_data,
    _continuity_request,
)

REPO = "Edulynch/OpenCode-EvoSpec"
PINS = {
    "0.5.0": (47187386383, 15766206298, "14ce3b192bf8d83916c66ce8d38c7f1480cfc333",
              "0cad30e18f3ffaca0fd287ea33cda176352f99d2d15bdc5f8260c74c4270f034"),
    "0.6.0": (47198863140, 15772016352, "dbeea3df581cd2d69903718070b66815d1c2b5a4",
              "bc5ee0d528984d4deb611e31172ee7e242643ee23fe7df838e79b96179e835f8"),
}
PLATFORMS = ("linux-x86_64", "windows-x86_64")
CANDIDATE_DIGESTS = {
    "SHA256SUMS": "2de69c077f7f9a4e08c3cc547eaaf7439660f087aca22457a9e4f277b1adc8d4",
    "evospec-0.6.0-linux-x86_64.zip": "7fc60f6e96c8ae9b7afe740ea9a4e025fba950a44d37102495034ba279af6925",
    "evospec-0.6.0-windows-x86_64.zip": "07f4d9c6daeaaeb3c05375dc52a25fb27ea45feef2cca9dc29ee3aa6e2c3fedf",
    "install.ps1": "a8467fe9e496c75f8570209e536e02ba925b2cbae95ca864d41b97ea69fef591",
    "install.sh": "37bc7d58e4579f88b2b340d97d36f0474750d9075db5326a80da8be6db6bc3d7",
}

def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): digest(p)
            for p in root.rglob("*") if p.is_file()}


def api(endpoint: str) -> dict:
    return json.loads(subprocess.check_output(
        ("gh", "api", "--method", "GET", f"repos/{REPO}/{endpoint}"),
        timeout=60,
    ))


def verify_assets(root: Path, version: str) -> None:
    _, artifact, _, outer = PINS[version]
    archive = root / f"{artifact}.zip"
    assets = root / version
    require(digest(archive) == outer, f"{version}: outer SHA256 mismatch")
    expected = {"SHA256SUMS", "install.ps1", "install.sh",
                *(f"evospec-{version}-{p}.zip" for p in PLATFORMS)}
    with zipfile.ZipFile(archive) as z:
        require(len(z.namelist()) == 5 and set(z.namelist()) == expected,
                f"{version}: unexpected artifact layout")
        for name in sorted(expected):
            require((assets / name).is_file() and not (assets / name).is_symlink(),
                    f"{version}: missing regular asset {name}")
            require(hashlib.sha256(z.read(name)).hexdigest() == digest(assets / name),
                    f"{version}: extracted asset mismatch: {name}")
    require(set(p.name for p in assets.iterdir()) == expected, "extra extracted assets")
    manifest = "".join(f"{digest(assets / name)}  {name}\n"
                       for name in sorted(expected) if name.endswith(".zip"))
    require((assets / "SHA256SUMS").read_bytes() == manifest.encode("ascii"),
            f"{version}: inner SHA256SUMS mismatch")
    if version == "0.6.0":
        require({name: digest(assets / name) for name in expected} == CANDIDATE_DIGESTS,
                "candidate file digest differs from qualified push")


def download(root: Path) -> None:
    root.mkdir()  # Refuse a stale or reused qualification directory.
    for version, (run, artifact, source, outer) in PINS.items():
        workflow = api(f"actions/runs/{run}")
        require(workflow["head_sha"] == source and workflow["event"] == "push"
                and workflow["status"] == "completed" and workflow["conclusion"] == "success",
                f"{version}: source/run mismatch")
        entries = api(f"actions/runs/{run}/artifacts?per_page=100")["artifacts"]
        matching = [a for a in entries if a["id"] == artifact]
        require(len(matching) == 1 and matching[0]["name"] == "release-candidate"
                and matching[0]["digest"] == "sha256:" + outer
                and not matching[0]["expired"], f"{version}: artifact metadata mismatch")
        archive = root / f"{artifact}.zip"
        with archive.open("xb") as output:
            subprocess.run(("gh", "api", "--method", "GET",
                            f"repos/{REPO}/actions/artifacts/{artifact}/zip"),
                           stdout=output, check=True, timeout=120)
        require(digest(archive) == outer, f"{version}: downloaded outer digest mismatch")
        assets = root / version
        assets.mkdir()
        expected = {"SHA256SUMS", "install.ps1", "install.sh",
                    *(f"evospec-{version}-{p}.zip" for p in PLATFORMS)}
        with zipfile.ZipFile(archive) as z:
            require(len(z.namelist()) == 5 and set(z.namelist()) == expected,
                    "unexpected artifact members")
            for name in sorted(expected):
                with z.open(name) as source_file, (assets / name).open("xb") as target:
                    shutil.copyfileobj(source_file, target)
        verify_assets(root, version)
        print(f"ARTIFACT_BYTES_PASS version={version} source={source} run={run} id={artifact} sha256={outer}", flush=True)


def lifecycle(root: Path, target: str) -> None:
    for version in PINS:
        verify_assets(root, version)
    win = target == "windows-x86_64"
    suffix = ".exe" if win else ""
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN",
                                "PYTHONHOME", "PYTHONPATH", "EVOSPEC_INSTALL_TEST_FAIL_AT"}}
    home = root / "isolated-home"
    home.mkdir()
    env.update({"HOME": str(home), "USERPROFILE": str(home),
                "LOCALAPPDATA": str(home), "APPDATA": str(home),
                "XDG_DATA_HOME": str(home), "XDG_CONFIG_HOME": str(home)})
    install = root / "install"
    current = install / "current"
    marker = install / ".evospec-install"
    profile = root / "path-or-profile.txt"
    unrelated = root / "unrelated"
    unrelated.mkdir()
    profile.write_bytes(str(unrelated).encode("utf-8") if win else b"export OTHER=value\n")
    original_path = profile.read_bytes()
    owned_path = (original_path + (";" + str(current)).encode("utf-8") if win
                  else original_path + f'export PATH="{current}:$PATH" # evospec-installer\n'.encode("utf-8"))
    project = root / "consumer"
    project.mkdir()
    foreign = project / ".opencode" / "commands" / "foreign.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes(b"unrelated command\n")
    (project / "sentinel.txt").write_bytes(b"unrelated consumer data\n")
    shell = shutil.which("pwsh" if win else "sh")
    require(shell is not None, "required installer shell is unavailable")

    def run(args, *, failure=None, input_text=None):
        child_env = dict(env)
        if failure:
            child_env["EVOSPEC_INSTALL_TEST_FAIL_AT"] = failure
        result = subprocess.run(tuple(map(str, args)), cwd=root, env=child_env,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", input=input_text, timeout=120)
        if failure:
            require(result.returncode != 0 and f"injected installer failure: {failure}" in
                    result.stdout + result.stderr, f"wrong failure: {result.stdout} {result.stderr}")
        else:
            require(result.returncode == 0, f"execution failed: {args[0]} {result.stdout} {result.stderr}")
        return result.stdout.strip()

    def installer(version, *, failure=None, remove=False):
        assets = root / version
        if win:
            args = [shell, "-NoProfile", "-NonInteractive", "-File", assets / "install.ps1",
                    "-Tag", version, "-AssetDirectory", assets, "-ManifestPath", assets / "SHA256SUMS",
                    "-InstallRoot", install, "-PathFile", profile]
        else:
            args = [shell, assets / "install.sh", "--tag", version, "--asset-directory", assets,
                    "--manifest-path", assets / "SHA256SUMS", "--install-root", install,
                    "--profile-file", profile]
        if remove:
            args.append("-Uninstall" if win else "--uninstall")
        run(args, failure=failure)

    def verify_version(version):
        target_dir = install / "versions" / version
        require(current.resolve() == target_dir.resolve(), "active target identity mismatch")
        require(run([current / ("evospec" + suffix), "--version"]) == version,
                f"installed version is not {version}")
        archive = root / version / f"evospec-{version}-{target}.zip"
        with zipfile.ZipFile(archive) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            require(len(names) == len(set(names)) and all(n.startswith("evospec/") for n in names),
                    "unexpected native archive layout")
            expected = {n.removeprefix("evospec/"): hashlib.sha256(z.read(n)).hexdigest()
                        for n in names}
        require(snapshot(target_dir) == expected, f"{version}: installed bundle bytes differ")
        require(marker.is_file() and profile.read_bytes() == owned_path, "ownership/path mismatch")
        hashes = {name + suffix: expected[name + suffix]
                  for name in ("evospec", "evospec-agent", "evospec-agent-protocol")}
        print(json.dumps({"installed_version": version, "archive_sha256": digest(archive),
                          "executables": hashes}, sort_keys=True), flush=True)
        return expected

    def cli(*args):
        return run([current / ("evospec" + suffix), "--project", project, *args])

    def protocol(operation, *, revision=None, data=None):
        request = _continuity_request(operation, expected_revision=revision, data=data)
        response = json.loads(run([current / ("evospec-agent-protocol" + suffix),
                                   "--root", project], input_text=json.dumps(request)))
        require("error" not in response and "continuity" in response, "protocol failed")
        return response["continuity"]

    installer("0.5.0")
    old_payload = verify_version("0.5.0")
    cli("integrate", "opencode")
    created = protocol("specify", revision=0,
                       data=_composed_specification_data("G4 preserved Feature"))
    require(created["mode"] == "COMPOSED" and created["revision"] == 1, "unexpected baseline authority")
    feature_id = created["selected_feature"]["id"]
    before = snapshot(project)
    marker_before = marker.read_bytes()
    path_before = profile.read_bytes()
    require(".evospec/continuity.json" in before and any(p.startswith("specs/") for p in before),
            "baseline authority missing")

    # Exercise an existing post-promotion failure against the actual next bundle.
    failure = "after-marker" if win else "final-smoke"
    installer("0.6.0", failure=failure)
    require(verify_version("0.5.0") == old_payload and marker.read_bytes() == marker_before
            and profile.read_bytes() == path_before and snapshot(project) == before,
            "upgrade rollback changed baseline")
    require(not (install / "versions" / "0.6.0").exists(), "failed upgrade retained target")
    print(f"G4_ROLLBACK_PASS platform={target} failure={failure}", flush=True)

    installer("0.6.0")
    new_payload = verify_version("0.6.0")
    require(new_payload != old_payload and snapshot(project) == before,
            "upgrade did not preserve consumer or used identical bundle")
    manifest = project / ".evospec" / "opencode-resources.json"
    owned = set(json.loads(manifest.read_text(encoding="utf-8"))["resources"])
    require(len(owned) == 15 and all(p.startswith(".opencode/") for p in owned),
            "unexpected baseline integration ownership")
    cli("integrate", "--refresh")
    after = snapshot(project)
    mutable = owned | {".evospec/opencode-resources.json", ".evospec/integrations.json"}
    require({k: v for k, v in before.items() if k not in mutable} ==
            {k: v for k, v in after.items() if k not in mutable}, "refresh changed consumer authority or foreign data")
    require(set(json.loads(manifest.read_text(encoding="utf-8"))["resources"]) == owned
            and all(p in after for p in owned), "refresh changed owned inventory")
    plugin = (project / ".opencode/plugins/evospec/index.ts").read_text(encoding="utf-8")
    match = re.search(r"const AGENT_COMMAND = (\[[^\n]+\])", plugin)
    require(match is not None, "generated plugin missing native agent command")
    commands = json.loads(match.group(1))
    require(isinstance(commands, list) and len(commands) == 1
            and isinstance(commands[0], str)
            and os.path.samefile(commands[0], current / ("evospec-agent" + suffix)),
            "refreshed plugin not bound to installed 0.6.0 agent")
    status = protocol("status")
    require(status["mode"] == "COMPOSED" and status["revision"] == 1
            and status["selected_feature"]["id"] == feature_id and snapshot(project) == after,
            "upgraded runtime failed read-only recovery")
    cli("integrate", "--refresh")
    require(snapshot(project) == after, "repeat refresh not byte-idempotent")
    print(f"G4_UPGRADE_PASS platform={target} feature={feature_id} revision=1", flush=True)

    installer("0.6.0")
    require(verify_version("0.6.0") == new_payload and snapshot(project) == after
            and profile.read_bytes() == path_before, "reinstall changed consumer or path")
    installer("0.6.0", remove=True)
    require(not current.exists() and not marker.exists() and not (install / "versions").exists()
            and profile.read_bytes() == original_path and snapshot(project) == after,
            "uninstall changed unrelated state")
    require(unrelated.is_dir(), "unrelated path removed")
    require(not any(p.name.startswith((".stage-", ".transaction-", ".download-", ".uninstall-"))
                    for p in install.iterdir()), "installer retained transaction data")
    print(f"G4_LIFECYCLE_PASS platform={target} controlled_artifacts_only", flush=True)


if __name__ == "__main__":
    require(sys.version_info >= (3, 11), "Python 3.11+ required")
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("RUNNER_ARCH") == "X64", "qualification requires hosted x64 runner")
    mode, target = sys.argv[1:]
    expected_platform = "windows-x86_64" if os.name == "nt" else "linux-x86_64"
    require(target == expected_platform and platform.machine().lower() in ("amd64", "x86_64")
            and platform.system() in ("Windows", "Linux"), "host/platform mismatch")
    run_id = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    require(run_id.isdecimal() and attempt.isdecimal(), "unexpected run identity")
    root = Path(os.environ["RUNNER_TEMP"]).resolve() / f"evospec-g4-{run_id}-{attempt}"
    if mode == "download":
        download(root)
    elif mode == "lifecycle":
        require(root.is_dir(), "verified artifacts missing")
        lifecycle(root, target)
    else:
        raise ValueError("unsupported qualification mode")
