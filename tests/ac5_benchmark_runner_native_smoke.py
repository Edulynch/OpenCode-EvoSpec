"""Route-free qualification of a disposable OpenCode V2.4.3 bootstrap."""

from __future__ import annotations

import argparse
from http.client import HTTPException
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.ac5_benchmark_runner import runner as ac5


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host_recipe", type=Path, help="JSON with the guide's host object")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--disposable-native-only", action="store_true",
                      help="reports the effective-route blocker without dispatching inference")
    mode.add_argument("--bootstrap-only", action="store_true",
                      help="verify owned info, root/create and both log modes without a prompt or provider selection")
    args = parser.parse_args()
    report = {"version_pin": ac5.VERSION, "release_tag_commit": ac5.TAG_COMMIT,
              "bootstrap": ac5.NOT_RUN, "telemetry": ac5.NOT_RUN, "cancellation": ac5.NOT_RUN,
              "permission_ui": ac5.NOT_OBSERVED, "permission_reply_sent": False, "prompt_dispatched": False,
              "blocker": None}
    try:
        ac5.require(args.bootstrap_only, "EFFECTIVE_NATIVE_ROUTE_UNATTESTED")
        config = ac5.real(args.host_recipe, "file")
        host = ac5.read_json(config.read_bytes())["host"]
        profile, expected = ac5.host_recipe(host, config.parent, linked_bootstrap_tool=True)
        ac5.require(not host["host_environment"] and not expected, "BOOTSTRAP_REQUIRES_EMPTY_PROFILE_AND_ENV")
        with tempfile.TemporaryDirectory(prefix="ac5-smoke-") as temporary:
            owned = ac5.real(Path(temporary), "directory")
            workspace, isolated, binary = owned / "work", owned / "host", owned / "opencode.exe"
            workspace.mkdir()
            isolated.mkdir()
            source = ac5.real(host["binary"], "file", linked_tool=True)
            with source.open("rb") as src, binary.open("xb") as dest:
                shutil.copyfileobj(src, dest)
            ac5.require(ac5.file_sha(binary) == host["binary_sha256"], "NATIVE_BINARY_PIN_MISMATCH")
            binary.chmod(0o500)
            with ac5.owned_native(workspace, isolated, {**host, "binary": str(binary)}) as native:
                report["host"] = native.provenance
                sid, evidence = native.bootstrap(time.monotonic() + 12)
                report.update(session_id=sid, evidence=evidence)
            ac5.same_tree(workspace, {})
            ac5.same_tree(profile, expected)
            report["bootstrap"] = ac5.PASS
    except (ac5.Blocked, OSError, KeyError, TypeError, ValueError, HTTPException) as error:
        report["blocker"] = str(error) if isinstance(error, ac5.Blocked) else "DISPOSABLE_SMOKE_PREFLIGHT_OR_IO"
        if args.bootstrap_only:
            report["bootstrap"] = ac5.NOT_OBSERVED
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["blocker"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
