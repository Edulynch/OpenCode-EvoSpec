"""Optional OpenCode sibling transport. No Olympus installation or import required."""

from hashlib import sha256
import json
import re
import sqlite3

REVIEW_ROLE = "vera"
PROMPT_PREFIX = "You are a subagent spawned by another session.\nANALYSIS_ONLY\nEVOSPEC_REVIEW\n"
CAPABILITY = {"opencode_sibling": "olympus-v1"}


def executor_for(db: sqlite3.Connection, parent: str, child: str, nonce: str, proposal: str) -> str | None:
    """Match a private Kovan preview to a fresh, isolated sibling under the same Kael."""
    rows = db.execute(
        "SELECT k.id,k.metadata,v.metadata,v.permission,t.data FROM session_v2 v "
        "JOIN session_v2 p ON p.id=v.parent_id JOIN session_v2 k ON k.parent_id=p.id "
        "JOIN session_part t ON t.session_id=k.id "
        "WHERE v.id=? AND p.id=? AND p.agent='kael' AND p.parent_id IS NULL "
        "AND p.fork_session_id IS NULL AND k.fork_session_id IS NULL AND k.agent='kovan' "
        "AND k.directory=p.directory AND k.permission IS p.permission "
        "AND t.type='tool' AND instr(t.data,?)>0 AND t.time_created<=v.time_created",
        (child, parent, proposal),
    )
    matches: set[str] = set()
    for executor, metadata, isolation, permission, raw in rows:
        worker = json.loads(metadata or "{}")
        if (worker.get("olympusScopedKovan") != executor or worker.get("olympusEvoOpened") is not True
                or worker.get("olympusAnalysisOnly") or worker.get("olympusStep")
                or json.loads(isolation or "{}").get("olympusAnalysisOnly") is not True
                or json.loads(permission or "[]") != [{"action": "*", "resource": "*", "effect": "deny"}]):
            continue
        tool = json.loads(raw)
        state = tool["state"]
        if tool["name"] != "shell" or state["status"] != "completed":
            continue
        result = state.get("metadata", {})
        if result.get("exit") != 0 or result.get("truncated"):
            continue
        command = state["input"]["command"].strip()
        request = re.fullmatch(
            r"'([^'\r\n]+)' *\| *evospec --client opencode --session OLYMPUS_SESSION "
            r"delegation --revision (\d+) --data - --json", command,
        )
        if request:
            payload, revision = request.groups()
        else:
            direct = re.fullmatch(
                r"evospec --client opencode --session OLYMPUS_SESSION delegation --revision (\d+) "
                r"--data '([ -&(-~]+)' --json", command,
            )
            if not direct:
                continue
            revision, payload = direct.groups()
        data = json.loads(payload)
        if data.get("phase") != "preview" or data.get("advisor") is not True:
            continue
        preview = json.loads(state["content"][0]["text"])["continuity"]
        expected = sha256(f"olympus-v1:{parent}:{executor}:{nonce}:{proposal}".encode()).hexdigest()
        if (preview.get("olympus_binding") == expected and preview.get("proposal_id") == proposal
                and preview.get("advisor_request", {}).get("opencode_sibling") == "olympus-v1"
                and preview["revision"] == int(revision)
                and preview["statement"]["session_id"] == "cli:opencode:" + nonce
                and preview["statement"]["reviewer"] == "INDEPENDENT_ADVISOR"):
            matches.add(executor)
    if len(matches) != 1:
        return None
    return matches.pop()
