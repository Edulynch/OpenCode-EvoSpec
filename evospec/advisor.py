"""Decision rules shared by all host transports. No model calls or retries."""

from pathlib import Path
import re
import sqlite3

from .advisor_hosts import HistoryPathError, capabilities as capabilities, records, valid as valid
from .domain import ContinuityError, relay_client

_BLOCK = "Cannot confirm one tool-free independent child verdict. Stop and report the technical block. Do not request manual approval."


def _verdict(answer: str, proposal: str) -> None:
    if not answer:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    # Remove presentation only. Never infer approval from a prefix or free prose.
    line = answer.strip(" \t\r\n")
    wrapper = re.fullmatch(r"```(?:text)?\r?\n([^\r\n]+)\r?\n```", line)
    if wrapper:
        line = wrapper[1]
    if line == "EVOSPEC FAVORABLE " + proposal:
        return
    rejected = "EVOSPEC REJECTED " + proposal
    if line == rejected or line.startswith(rejected + " ") or line.startswith(rejected + "\n"):
        reason = line[len(rejected):].strip()
        detail = " Untrusted feedback: " + reason if reason and reason.isprintable() and len(reason) <= 300 else ""
        raise ContinuityError("ADVISOR_REJECTED", "Independent rejection. Preserve it and stop." + detail)
    raise ContinuityError("ADVISOR_FORMAT", "Invalid verdict format. No decision applied. Preserve the response. "
                          "Do not retry, change scope or request manual approval.")


def verify(root: Path, session: str, proposal: str) -> dict[str, str]:
    host = relay_client(session)
    try:
        matches = list(records(root, session, proposal))
    except HistoryPathError as exc:
        raise ContinuityError("ADVISOR_UNAVAILABLE", "Cannot verify the Codex session path. " + _BLOCK) from exc
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK) from exc
    if len(matches) != 1:
        detail = "Multiple matching advisor records. " if matches else "No matching advisor record. "
        raise ContinuityError("ADVISOR_UNAVAILABLE", detail + _BLOCK)
    parent, child, role, answer, executor = matches[0]
    proof = {"parent": parent, "child": child, "role": role, "proposal_id": proposal}
    if executor:
        proof["executor"] = executor
    if not valid(proof, session, proposal, f"{host}:{child}"):
        raise ContinuityError("ADVISOR_UNAVAILABLE", _BLOCK)
    _verdict(answer, proposal)
    return proof
