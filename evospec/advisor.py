"""Verify a fresh, tool-free child verdict in local native host records.

These records share the desktop user's trust boundary. They are not signatures.
"""

from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from typing import Iterator, TextIO

from .domain import ContinuityError, relay_client

_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_OC = r"ses_[a-zA-Z0-9]+"
_BLOCK = "Cannot confirm one tool-free independent child verdict. Stop and report the technical block. Do not request manual approval."


def valid(proof: object, session: str, proposal: str, reviewer: object) -> bool:
    if not isinstance(proof, dict):
        return False
    fields = {"parent", "child", "proposal_id", "role"}
    if proof.get("role") == "vera":
        fields.add("executor")
    if set(proof) != fields:
        return False
    parent, child = proof["parent"], proof["child"]
    host = relay_client(session)
    if not isinstance(parent, str) or not isinstance(child, str) or parent == child or proof["proposal_id"] != proposal:
        return False
    if reviewer != f"{host}:{child}":
        return False
    if host == "codex":
        return session == "codex:" + parent and bool(re.fullmatch(_UUID, child)) and proof["role"] in ("codex-vera", "explorer")
    if proof["role"] == "vera":
        executor = proof["executor"]
        return (host == "opencode" and isinstance(executor, str) and executor not in (child, parent)
                and all(re.fullmatch(_OC, value) for value in (executor, parent, child)))
    return (host == "opencode" and bool(re.fullmatch(_OC, parent)) and bool(re.fullmatch(_OC, child))
            and proof["role"] == "explore")


def _codex_answer(stream: TextIO, parent: str, child: str, role: str, proposal: str) -> str | None:
    """Read one child turn. A paginated fork can embed the parent's entire rollout."""
    header = json.loads(next(stream, "{}"))
    meta = header["payload"]
    if (header["type"] != "session_meta" or meta["id"] != child or meta["parent_thread_id"] != parent
            or meta["agent_role"] != role):
        raise ValueError
    boundary = meta.get("subagent_history_start_ordinal")
    if boundary is not None or meta.get("forked_from_id") is not None:
        if type(boundary) is not int or boundary < 2 or meta.get("forked_from_id") != parent:
            raise ValueError
        # The ordinal is zero-based, including the child's session_meta at row zero.
        for index in range(1, boundary + 1):
            row = json.loads(next(stream, "{}"))
            item = row["payload"]
            if index == 1 and (row["type"] != "session_meta" or item["id"] != parent):
                raise ValueError
            if index == boundary:
                if (row["type"] != "event_msg" or item.get("type") != "thread_settings_applied"
                        or item.get("thread_id") != child):
                    raise ValueError
            elif item.get("thread_id") == child:
                raise ValueError

    turn: str | None = None
    answer: str | None = None
    completed = False
    clean = True
    relevant = False
    for line in stream:
        row = json.loads(line)
        item = row["payload"]
        kind = item.get("type")
        if row["type"] == "session_meta" or item.get("thread_id", child) != child:
            clean = False
        if row["type"] == "event_msg":
            if kind == "task_started":
                if turn is not None or not isinstance(item.get("turn_id"), str):
                    clean = False
                turn = item.get("turn_id")
            elif kind == "task_complete":
                text = item.get("last_agent_message") or ""
                relevant |= proposal in text
                if completed or not turn or item.get("turn_id") != turn or answer != text:
                    clean = False
                completed = True
            elif kind == "turn_aborted":
                clean = False
        if row["type"] == "response_item":
            if kind == "message" and item["role"] == "assistant" and item.get("phase") == "final_answer":
                if not turn or answer is not None or completed:
                    clean = False
                answer = "".join(part["text"] for part in item["content"])
                relevant |= proposal in answer
            elif kind not in ("additional_tools", "message", "reasoning", "agent_message"):
                clean = False
    if not relevant:
        return None
    return answer if clean and completed and answer else ""


def _codex(parent: str, proposal: str) -> Iterator[tuple[str, str, str, str, str | None]]:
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
                answer = _codex_answer(stream, parent, child, role, proposal)
                if answer is not None:
                    yield parent, child, role, answer, None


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


def _olympus_executor(db: sqlite3.Connection, parent: str, child: str, nonce: str, proposal: str) -> str | None:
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
        if not request:
            continue
        data = json.loads(request[1])
        if data.get("phase") != "preview" or data.get("advisor") is not True:
            continue
        preview = json.loads(state["content"][0]["text"])["continuity"]
        expected = sha256(f"olympus-v1:{parent}:{executor}:{nonce}:{proposal}".encode()).hexdigest()
        if (preview.get("olympus_binding") == expected and preview.get("proposal_id") == proposal
                and preview.get("advisor_request", {}).get("opencode_sibling") == "olympus-v1"
                and preview["revision"] == int(request[2])
                and preview["statement"]["session_id"] == "cli:opencode:" + nonce
                and preview["statement"]["reviewer"] == "INDEPENDENT_ADVISOR"):
            matches.add(executor)
    if len(matches) != 1:
        return None
    return matches.pop()


def _opencode_history() -> tuple[Path, int, int]:
    """Use the active profile only. Never search other databases for a verdict."""
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    path = base / "opencode/opencode.db"
    override = os.environ.get("OPENCODE_DB")
    if (not base.is_absolute() or base.drive.startswith("\\\\") or ".." in base.parts
            or (override is not None and Path(override) != path)):
        raise ValueError("Unsupported OpenCode history location")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unsafe OpenCode history")
    return path, info.st_dev, info.st_ino


def _opencode(root: Path, nonce: str, proposal: str) -> Iterator[tuple[str, str, str, str, str | None]]:
    history = _opencode_history()
    path = history[0]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if _opencode_history() != history:
            raise ValueError("OpenCode history changed while opening")
        _ = db.execute("BEGIN")
        rows = db.execute(
            "SELECT c.parent_id,c.id,c.directory,c.idle_outcome,c.agent FROM session_v2 c "
            "JOIN session_v2 p ON p.id=c.parent_id JOIN session_message m ON m.session_id=c.id "
            "WHERE c.agent IN ('explore','vera') AND c.fork_session_id IS NULL AND p.directory=c.directory "
            "AND m.type='user' AND instr(m.data,?)>0", (proposal,),
        )
        for parent, child, directory, outcome, role in rows:
            if Path(directory) != root:
                continue
            tools = db.execute(
                "SELECT data FROM session_part WHERE session_id=? AND type='tool' AND instr(data,?)>0",
                (parent, "oc1." + nonce + "."),
            )
            executor = None
            if role == "vera":
                executor = _olympus_executor(db, parent, child, nonce, proposal)
                if executor is None:
                    continue
            elif not any(_opened_here(row[0], nonce) for row in tools):
                continue
            messages = list(db.execute(
                "SELECT type,data,id FROM session_message WHERE session_id=? ORDER BY seq", (child,),
            ))
            parts = list(db.execute(
                "SELECT type,data,message_id FROM session_part WHERE session_id=? AND type!='reasoning'", (child,),
            ))
            clean = (outcome == "succeeded" and [m[0] for m in messages] == ["user", "assistant", "idle"]
                     and json.loads(messages[1][1])["finish"] == "stop"
                     and json.loads(messages[1][1])["agent"] == role
                     and (role != "vera" or json.loads(messages[0][1])["text"].startswith(
                         "You are a subagent spawned by another session.\nANALYSIS_ONLY\nEVOSPEC_REVIEW\n"))
                     and len(parts) == 1 and parts[0][0] == "text" and parts[0][2] == messages[1][2])
            yield parent, child, role, json.loads(parts[0][1])["text"] if clean else "", executor


def verify(root: Path, session: str, proposal: str) -> dict[str, str]:
    host = relay_client(session)
    identity = session.split(":")[-1]
    try:
        matches = list(_codex(identity, proposal) if host == "codex" else _opencode(root, identity, proposal))
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK) from exc
    if len(matches) != 1:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    parent, child, role, answer, executor = matches[0]
    proof = {"parent": parent, "child": child, "role": role, "proposal_id": proposal}
    if executor:
        proof["executor"] = executor
    if not valid(proof, session, proposal, f"{host}:{child}"):
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    if answer == "EVOSPEC REJECTED " + proposal:
        raise ContinuityError("ADVISOR_REJECTED", "The independent advisor rejected this proposal. Stop.")
    if answer != "EVOSPEC FAVORABLE " + proposal:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    return proof
