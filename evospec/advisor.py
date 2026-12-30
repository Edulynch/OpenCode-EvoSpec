"""Verify a fresh, tool-free child verdict in local native host records.

These records share the desktop user's trust boundary. They are not signatures.
"""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from typing import Iterator

from .domain import ContinuityError, relay_client

_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_OC = r"ses_[a-zA-Z0-9]+"
_BLOCK = "Cannot confirm one tool-free independent child verdict. Use an independent session or human review."


def valid(proof: object, session: str, proposal: str, reviewer: object) -> bool:
    if not isinstance(proof, dict) or set(proof) != {"parent", "child", "proposal_id", "role"}:
        return False
    parent, child = proof["parent"], proof["child"]
    host = relay_client(session)
    if not isinstance(parent, str) or not isinstance(child, str) or parent == child or proof["proposal_id"] != proposal:
        return False
    if reviewer != f"{host}:{child}":
        return False
    if host == "codex":
        return session == "codex:" + parent and bool(re.fullmatch(_UUID, child)) and proof["role"] in ("codex-vera", "explorer")
    return (host == "opencode" and bool(re.fullmatch(_OC, parent)) and bool(re.fullmatch(_OC, child))
            and proof["role"] == "explore")


def _codex(parent: str, proposal: str) -> Iterator[tuple[str, str, str, str]]:
    home = Path.home() / ".codex"
    with closing(sqlite3.connect((home / "state_5.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT id, rollout_path, agent_role FROM threads JOIN thread_spawn_edges ON child_thread_id=id "
            "WHERE parent_thread_id=? AND agent_role IN ('codex-vera','explorer')", (parent,),
        )
        for child, location, role in rows:
            path = Path(location).resolve(strict=True)
            if not path.is_relative_to(home / "sessions") or not path.name.endswith(f"-{child}.jsonl"):
                raise ValueError
            with path.open(encoding="utf-8") as stream:
                meta = json.loads(next(stream, "{}"))["payload"]
                clean = (meta["id"] == child and meta["parent_thread_id"] == parent
                         and meta["agent_role"] == role)
                answers: list[str] = []
                completed: list[str] = []
                for line in stream:
                    row = json.loads(line)
                    item = row["payload"]
                    kind = item.get("type")
                    if row["type"] == "response_item":
                        if kind == "message" and item["role"] == "assistant":
                            if item.get("phase") == "final_answer":
                                answers.append("".join(part["text"] for part in item["content"]))
                        elif kind not in ("additional_tools", "message", "reasoning", "agent_message"):
                            clean = False
                    if row["type"] == "event_msg" and kind == "task_complete":
                        completed.append(item.get("last_agent_message") or "")
                if any(proposal in text for text in answers + completed):
                    answer = answers[0] if clean and len(answers) == 1 and answers == completed else ""
                    yield parent, child, role, answer


def _opened_here(raw: str, nonce: str) -> bool:
    tool = json.loads(raw)
    if tool["name"] != "shell" or tool["state"]["status"] != "completed":
        return False
    state = tool["state"]
    command = state["input"]["command"].strip()
    if not re.fullmatch(
        r'(?:&\s+)?["\']?(?:[^;&|<>\r\n]*[\\/])?evospec(?:\.exe)?["\']?'
        r'\s+--client\s+opencode\s+session\s+open(?:\s+--json)?', command,
    ):
        return False
    return any(part.get("type") == "text" and "oc1." + nonce + "." in part["text"]
               for part in state["content"])


def _opencode(root: Path, nonce: str, proposal: str) -> Iterator[tuple[str, str, str, str]]:
    path = Path.home() / ".local/share/opencode/opencode.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        _ = db.execute("BEGIN")
        rows = db.execute(
            "SELECT c.parent_id,c.id,c.directory,c.idle_outcome FROM session_v2 c "
            "JOIN session_v2 p ON p.id=c.parent_id JOIN session_message m ON m.session_id=c.id "
            "WHERE c.agent='explore' AND c.fork_session_id IS NULL AND p.directory=c.directory "
            "AND m.type='user' AND instr(m.data,?)>0", (proposal,),
        )
        for parent, child, directory, outcome in rows:
            if Path(directory) != root:
                continue
            tools = db.execute(
                "SELECT data FROM session_part WHERE session_id=? AND type='tool' AND instr(data,?)>0",
                (parent, "oc1." + nonce + "."),
            )
            if not any(_opened_here(row[0], nonce) for row in tools):
                continue
            messages = list(db.execute(
                "SELECT type,data,id FROM session_message WHERE session_id=? ORDER BY seq", (child,),
            ))
            parts = list(db.execute(
                "SELECT type,data,message_id FROM session_part WHERE session_id=? AND type!='reasoning'", (child,),
            ))
            clean = (outcome == "succeeded" and [m[0] for m in messages] == ["user", "assistant", "idle"]
                     and json.loads(messages[1][1])["finish"] == "stop"
                     and json.loads(messages[1][1])["agent"] == "explore"
                     and len(parts) == 1 and parts[0][0] == "text" and parts[0][2] == messages[1][2])
            yield parent, child, "explore", json.loads(parts[0][1])["text"] if clean else ""


def verify(root: Path, session: str, proposal: str) -> dict[str, str]:
    host = relay_client(session)
    identity = session.split(":")[-1]
    try:
        matches = list(_codex(identity, proposal) if host == "codex" else _opencode(root, identity, proposal))
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK) from exc
    if len(matches) != 1:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    parent, child, role, answer = matches[0]
    proof = {"parent": parent, "child": child, "role": role, "proposal_id": proposal}
    if answer != "EVOSPEC FAVORABLE " + proposal or not valid(proof, session, proposal, f"{host}:{child}"):
        raise ContinuityError("ADVISOR_REJECTED", "No exact favorable verdict. Stop and resolve the review.")
    return proof
