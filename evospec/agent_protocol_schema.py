"""Strict JSON envelope parsing for the provider-neutral Composed protocol."""

from __future__ import annotations

import json

from .persistence import JsonValue

ACTION_KEYS = {
    "continuity": frozenset(("action", "operation", "expected_revision", "session_id", "data")),
}


class ProtocolError(Exception):
    """Raised when transport input cannot become a Composed request."""


def decode_request(payload: str) -> dict[str, JsonValue]:
    """Decode one strict JSON request object."""
    def reject_constant(value: str) -> JsonValue:
        raise ProtocolError(f"non-finite JSON number {value}")

    def reject_duplicate_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
        decoded: dict[str, JsonValue] = {}
        for key, item in pairs:
            if key in decoded:
                raise ProtocolError("duplicate request key")
            decoded[key] = item
        return decoded

    try:
        value: JsonValue = json.loads(
            payload, parse_constant=reject_constant, object_pairs_hook=reject_duplicate_keys,
        )
    except (ValueError, RecursionError) as error:
        raise ProtocolError(str(error)) from error
    return _mapping(value, "request")


def parse_action(request: dict[str, JsonValue]) -> str:
    return _string(request, "action")


def validate_action_request(request: dict[str, JsonValue], action: str) -> None:
    """Reject retired actions and keys outside the Composed envelope."""
    allowed = ACTION_KEYS.get(action)
    if allowed is None:
        raise ProtocolError("unsupported action")
    _keys(request, "request", allowed)


def parse_continuity_request(
    request: dict[str, JsonValue],
) -> tuple[str, int | None, str, dict[str, JsonValue]]:
    """Parse the Composed-work envelope; the host adapter supplies session_id."""
    _keys(request, "continuity request", ACTION_KEYS["continuity"])
    operation = _string(request, "operation")
    session_id = _string(request, "session_id")
    if not session_id.strip():
        raise ProtocolError("session_id must be nonblank")
    raw_revision = request.get("expected_revision")
    if raw_revision is not None and (type(raw_revision) is not int or raw_revision < 0):
        raise ProtocolError("expected_revision must be a nonnegative integer or null")
    data = _mapping(request.get("data", {}), "continuity data")
    return operation, raw_revision, session_id, data


def _value(raw: dict[str, JsonValue], name: str) -> JsonValue:
    try:
        return raw[name]
    except KeyError as error:
        raise ProtocolError(f"missing {name}") from error


def _mapping(value: JsonValue, name: str) -> dict[str, JsonValue]:
    if type(value) is not dict or any(type(key) is not str for key in value):
        raise ProtocolError(f"{name} must be an object")
    return value


def _keys(raw: dict[str, JsonValue], name: str, allowed: frozenset[str]) -> None:
    unknown = set(raw) - allowed
    if unknown:
        raise ProtocolError(f"unknown {name} key {sorted(unknown)[0]}")


def _string(raw: dict[str, JsonValue], name: str) -> str:
    value = _value(raw, name)
    if type(value) is not str:
        raise ProtocolError(f"{name} must be a string")
    return value
