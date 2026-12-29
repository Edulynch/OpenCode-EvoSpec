"""Agent-independent facade for Composed continuity operations."""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from .continuity import execute as execute_continuity
from .persistence import FileOperations


class _HostOptions(TypedDict, total=False):
    terminal_receipt: str
    agent_relay: str
    compact: bool


class WorkflowService:
    """Route adapter calls through the single continuity authority."""

    __slots__ = ("__root", "__operations")
    __root: Path
    __operations: FileOperations | None

    def __init__(
        self, root: Path, operations: FileOperations | None = None,
    ) -> None:
        self.__root = root.resolve()
        self.__operations = operations

    @classmethod
    def open(
        cls, root: Path, operations: FileOperations | None = None,
    ) -> WorkflowService:
        return cls(root, operations)

    def chat_decision(
        self, action: str, revision: int, session: str, data: dict[str, object],
        approval: str | None, proposal_id: str | None,
    ) -> dict[str, object]:
        from .continuity import chat_decision

        return chat_decision(self.__root, self.__operations, action, revision, session, data, approval, proposal_id)

    def continuity(
        self, operation: str, expected_revision: int | None,
        session_id: str, data: dict[str, object] | None = None,
        *, opencode_observed: bool = False,
        terminal_receipt: str | None = None, agent_relay: str | None = None, compact: bool = False,
    ) -> dict[str, object]:
        """Run one Composed operation through continuity and its persistence layer."""
        options: _HostOptions = {}
        if terminal_receipt is not None:
            options["terminal_receipt"] = terminal_receipt
        if agent_relay is not None:
            options["agent_relay"] = agent_relay
        if compact:
            options["compact"] = True
        return execute_continuity(
            self.__root, operation, expected_revision, session_id,
            {} if data is None else data, self.__operations,
            opencode_observed=opencode_observed, **options,
        )
