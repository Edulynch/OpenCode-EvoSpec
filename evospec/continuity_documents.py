"""Human-authored Markdown codecs for composed Feature documents."""

from __future__ import annotations

import json
import re
import textwrap
from collections.abc import Callable, Sequence
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from .domain import (
    TOOL_DECISION_SOURCES,
    CONSTITUTION_LIST_FIELDS,
    CONSTITUTION_STACK,
    CONSTITUTION_TEXT_FIELDS,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    PROJECT_STACK_PATH,
    ContinuityConstitution,
    ContinuityError,
    ContinuityCriterionDocument,
    ContinuityDecisionDocument,
    ContinuityFeatureDocument,
    ContinuityIncrementDocument,
    ContinuityPlanDocument,
    ContinuityStateData,
    ContinuityTaskDocument,
    continuity_check_descriptor_valid,
    UNBOUND_CHECK,
    constitution_markdown_terms,
    product_constitution,
    continuity_evidence_cycle_floor,
    constitution_terms,
)
from .lifecycle import (
    ContinuityFeatureView,
    ContinuityStateView,
    ContinuityTaskView,
    _continuity_digest,
    _mandate_scope_matches,
    _mandate_task_scope_matches,
    _definition_prose,
    _review_decision_current,
    _review_is_observed,
    continuity_current_checks,
    continuity_objective_coverage,
    continuity_pending_verifications,
    continuity_stale_artifacts,
)

_ID = re.compile(r"^[FSTCD]-[0-9a-f]{32}$")
_ALIAS = re.compile(r"^[CSTD]-[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_DIRECTORY = re.compile(r"^[0-9]{3,}-[a-z0-9]+(?:-[a-z0-9]+)*$")
_DATA_START = "<!-- evospec-data:start -->"
_DATA_END = "<!-- evospec-data:end -->"
_INDEX_START = "<!-- evospec-index:start -->"
_INDEX_END = "<!-- evospec-index:end -->"
_GENERATED_START = "<!-- evospec-generated:start -->"
_GENERATED_END = "<!-- evospec-generated:end -->"
_NOTES_START = "<!-- evospec-notes:start -->"
_NOTES_END = "<!-- evospec-notes:end -->"
_PROJECT_DECISIONS_HEADER = "# Project decisions\n\n## Decisions\n\n"
_FEATURE = re.compile(r"^<!-- evospec-feature: (F-[0-9a-f]{32}) -->\r?$", re.M)
_SPEC_KIND = re.compile(r"<!-- evospec-kind: (FEATURE|CORRECTION) -->")
_TASK_EVIDENCE_PREVIEW = 3
_DOCUMENT_NAMES = {"spec": "spec", "plan": "plan", "tasks": "tasks", "decisions": "decisions"}
CONSTITUTION_QUESTION = "Project Constitution"
_CONSTITUTION_HISTORY_LINK = "See the [current Constitution](constitution.md)."
_PREVIOUS_HISTORY_LINK = (
    "See the [current Constitution](constitution.md). Earlier versions are retained in Constitution history."
)
_CONSTITUTION_RECORD = (
    rf'^(?P<heading>### <a name="D-[0-9a-f]{{32}}"></a> {CONSTITUTION_QUESTION})\r?\n\r?\n'
    rf"Version [0-9]+\. (?P<link>{re.escape(_PREVIOUS_HISTORY_LINK)}|{re.escape(_CONSTITUTION_HISTORY_LINK)})"
)
_CONSTITUTION_SOURCE = r"(?: {4}[^\n]*\n|\n)+"
_CONSTITUTION_HISTORY = re.compile(
    _CONSTITUTION_RECORD + r"(?:\r?\n\r?\nRationale: [^\r\n]*)?\r?\n\r?\n"
    r"(?P<panel><details>\r?\n<summary>Historical Constitution (?P<kind>Markdown|legacy terms|terms)</summary>\r?\n\r?\n"
    r"(?:(?P<fence>`{3,}|~{3,})\r?\n(?>(?P<literal>(?s:.*?))\n(?P=fence)\r?\n)"
    r"(?:\r?\nAdoption rationale:\r?\n\r?\n(?P=fence)\r?\n(?>(?P<literal_rationale>(?s:.*?))\n(?P=fence)\r?\n))?"
    rf"|(?P<source>{_CONSTITUTION_SOURCE})"
    rf"(?:\r?\nAdoption rationale:\r?\n\r?\n(?P<rationale>{_CONSTITUTION_SOURCE}))?)"
    r"\r?\n</details>)(?=\r?$)", re.M,
)
_CONSTITUTION_HIDDEN = re.compile(
    _CONSTITUTION_RECORD + r"(?:\r?\n\r?\nRationale: [^\r\n]*)?\r?\n\r?\n"
    r"(?P<comment><!-- evospec-constitution: (?P<payload>[^\r\n]+) -->)(?=\r?$)", re.M,
)


def initial_documents(
    feature: dict[str, object], tasks: list[dict[str, object]], plan: str,
) -> dict[str, dict[str, object]]:
    documents = {
        "spec": feature,
        "tasks": {"feature_id": feature["id"], "tasks": tasks},
    }
    if plan.strip():
        documents["plan"] = {"feature_id": feature["id"], "plan": plan}
    return documents


def feature_document_writes(
    root: Path, state: ContinuityStateData, feature_id: str,
    documents: dict[str, dict[str, object]], *, initial: bool = False,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    feature = documents.get("spec")
    if feature is None:
        feature = cast(dict[str, object], cast(object, read_feature(root, state, feature_id)))
    writes: dict[str, tuple[bytes, str | None]] = {}
    for name, value in documents.items():
        relative = f"specs/{state['features'][feature_id]['directory']}/{name}.md"
        before = None if initial else state["documents"].get(relative)
        rendered = render_document(name, value, state, feature_id, feature, artifact_hash=artifact_hash)
        original = _read_optional(root, relative)
        if original is not None:
            rendered = _preserve_notes(original, rendered)
        writes[relative] = (rendered.encode("utf-8"), before)
    return writes


def refresh_feature_documents(
    root: Path, state: ContinuityStateData, feature_id: str,
    *, artifact_hash: Callable[[str], str | None] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    parsed = parse_all(root, state, feature_id)
    if any(
        state["documents"].get(relative) != digest
        for relative, digest in cast(dict[str, str | None], parsed["bytes_digests"]).items()
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature Markdown changed during refresh")
    feature = cast(dict[str, object], parsed["spec"])
    tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
    anchors = cast(set[str], parsed["criterion_anchors"])
    values: dict[str, dict[str, object]] = {
        "spec": feature,
        "plan": cast(dict[str, object], parsed["plan"]),
        "tasks": {"feature_id": feature_id, "tasks": tasks},
        "decisions": {"feature_id": feature_id, "decisions": parsed["decisions"]},
    }
    writes: dict[str, tuple[bytes, str | None]] = {}
    for name, value in values.items():
        relative = _relative(state, feature_id, name)
        digest = state["documents"].get(relative)
        if digest is None:
            continue
        original = _read_optional(root, relative)
        if original is None or sha256(original.encode("utf-8")).hexdigest() != digest:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} changed during refresh")
        if name == "spec":
            body = _without_block(original, _NOTES_START, _NOTES_END, relative)
            body = _without_block(body, _GENERATED_START, _GENERATED_END, relative)
            old_layout = _spec_kind_marker(body.splitlines()) is None
        else:
            old_layout = original.startswith(f"# {name.title()} for `{feature_id}`")
        if old_layout:
            rendered = _preserve_notes(
                original, render_document(name, value, state, feature_id, feature, anchors=anchors),
            )
            if name == "tasks":
                rendered = refresh_task_progress(
                    rendered, state, feature_id, feature, tasks, anchors=anchors,
                    checked=markdown_progress(original), artifact_hash=artifact_hash,
                )
        elif name == "tasks" and _generated_content(original) is not None:
            marked = markdown_progress(original)
            rendered = refresh_task_progress(
                _progress_first(original), state, feature_id, feature, tasks, anchors=anchors, checked=marked, generated_only=True,
                artifact_hash=artifact_hash,
            )
            if markdown_progress(rendered) != marked:
                raise ContinuityError("UPGRADE_UNSAFE", f"{relative} would change its manual progress marks")
        elif name in ("spec", "plan"):
            rendered = original
            if name == "plan" and (navigation := _generated_content(original)) is not None:
                if navigation.startswith(f"{_GENERATED_START}\n{_FEATURE_LINK} · [Tasks and progress](tasks.md)\n"):
                    rendered = _replace_generated(original, _plan_navigation(feature))
            if name == "spec" and _FLOW not in original:
                first = "## Acceptance criteria\n"
                second = f"## {_INCREMENTS_SECTION}\n"
                source, marker, notes = original.partition(_NOTES_START)
                if source.count(first) == source.count(second) == 1 and source.index(first) < source.index(second):
                    before, criteria = source.split(first)
                    criteria, increments = criteria.split(second)
                    if increments.endswith("\n\n") and _GENERATED_START not in increments + criteria:
                        rendered = before + second + increments + first + criteria + marker + notes
        else:
            continue
        if name in ("spec", "plan", "tasks"):
            rendered = _flow_layout(rendered)
        if rendered == original:
            continue
        content = rendered.encode("utf-8")
        # A format-only refresh must not replace clean admitted bytes with an oversized document.
        if len(content) > 512 * 1024:
            continue
        if _parse_markdown_document(rendered, relative, feature_id, name) != value:
            raise ContinuityError("UPGRADE_UNSAFE", f"{relative} would change its admitted definition")
        writes[relative] = (content, digest)
        if name == "spec":
            anchors = spec_criterion_anchors(rendered, relative)
    return writes


def spec_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: dict[str, object], aliases: dict[str, str] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    relative = f"specs/{state['features'][feature_id]['directory']}/spec.md"
    before = state["documents"].get(relative)
    original = _read_optional(root, relative)
    if original is not None:
        if aliases:
            original = _rewrite_records(original, aliases, name="spec")
        preserved = _preserve_spec_text(original, feature, relative, feature_id)
        if preserved is not None:
            return {relative: (preserved.encode("utf-8"), before)}
    rendered = render_document("spec", feature, state, feature_id, feature)
    if original is not None:
        rendered = _preserve_notes(original, rendered)
    return {relative: (rendered.encode("utf-8"), before)}


def plan_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: dict[str, object], plan: str,
) -> dict[str, tuple[bytes, str | None]]:
    relative = f"specs/{state['features'][feature_id]['directory']}/plan.md"
    value: dict[str, object] = {"feature_id": feature_id, "plan": plan}
    rendered = render_document("plan", value, state, feature_id, feature)
    original = _read_optional(root, relative)
    if original is not None:
        rendered = _preserve_notes(original, rendered)
    return {relative: (rendered.encode("utf-8"), state["documents"].get(relative))}


def tasks_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    tasks: list[ContinuityTaskDocument], feature: dict[str, object],
    aliases: dict[str, str] | None = None, *, staged_spec: bytes | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    relative = f"specs/{state['features'][feature_id]['directory']}/tasks.md"
    spec_path = _relative(state, feature_id, "spec")
    if staged_spec is None:
        spec = _read_optional(root, spec_path)
        if spec is None or sha256(spec.encode("utf-8")).hexdigest() != state["documents"].get(spec_path):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{spec_path} changed while it was being read")
    else:
        spec = staged_spec.decode("utf-8")
    anchors = spec_criterion_anchors(spec, spec_path)
    value: dict[str, object] = {"feature_id": feature_id, "tasks": tasks}
    original = _read_optional(root, relative)
    if original is None:
        rendered = render_document("tasks", value, state, feature_id, feature, anchors=anchors)
    else:
        original = replace_aliases(original.encode("utf-8"), aliases or {}, name="tasks").decode("utf-8")
        current = cast(list[ContinuityTaskDocument], _parse_markdown_or_legacy(
            original, relative, feature_id, "tasks",
        )["tasks"])
        if tasks[:len(current)] == current:
            additions = tasks[len(current):]
            rendered = _append_task_definitions(original, additions)
        else:
            rendered = render_document("tasks", value, state, feature_id, feature, anchors=anchors)
            rendered = _preserve_notes(original, rendered)
        rendered = refresh_task_progress(
            rendered, state, feature_id, feature, tasks, anchors=anchors, checked=markdown_progress(original),
        )
    return {relative: (rendered.encode("utf-8"), state["documents"].get(relative))}


def decisions_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    decisions: list[dict[str, object]], feature: dict[str, object],
    aliases: dict[str, str] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    relative = f"specs/{state['features'][feature_id]['directory']}/decisions.md"
    value: dict[str, object] = {"feature_id": feature_id, "decisions": decisions}
    original = _read_optional(root, relative)
    if original is None:
        rendered = render_document("decisions", value, state, feature_id, feature)
    else:
        original = replace_aliases(original.encode("utf-8"), aliases or {}, name="decisions").decode("utf-8")
        current = cast(list[ContinuityDecisionDocument], _parse_markdown_or_legacy(
            original, relative, feature_id, "decisions",
        )["decisions"])
        current_ids = [item["id"] for item in current]
        requested = cast(list[dict[str, object]], cast(object, decisions))
        if [item["id"] for item in requested[:len(current_ids)]] == current_ids:
            rendered = _append_decisions(original, requested[len(current_ids):])
        elif current == cast(list[ContinuityDecisionDocument], cast(object, decisions)):
            rendered = original
        else:
            rendered = _preserve_notes(
                original, render_document("decisions", value, state, feature_id, feature),
            )
    return {relative: (rendered.encode("utf-8"), state["documents"].get(relative))}


def project_decisions_write(
    content: bytes | None, state: ContinuityStateData, decision: ContinuityDecisionDocument,
) -> dict[str, tuple[bytes, str | None]]:
    original = (
        content.decode("utf-8") if content is not None
        else f"{_PROJECT_DECISIONS_HEADER}{_NOTES_START}\n{_NOTES_END}\n"
    )
    rendered = _append_decisions(original, [dict(decision)], project=True)
    encoded = rendered.encode("utf-8")
    if len(encoded) > 512 * 1024:
        raise ContinuityError("LIMIT_EXCEEDED", f"{PROJECT_DECISIONS_PATH} exceeds the document size limit")
    records = _read_project_decisions(encoded, enforce_serialized_limit=True)
    if decision["question"] == CONSTITUTION_QUESTION and records[-1:] != [decision]:
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution history would not preserve the decision")
    return {
        PROJECT_DECISIONS_PATH: (
            encoded, state["documents"].get(PROJECT_DECISIONS_PATH),
        ),
    }


def read_project_decisions(content: bytes) -> list[ContinuityDecisionDocument]:
    return _read_project_decisions(content)


def _read_project_decisions(
    content: bytes, *, enforce_serialized_limit: bool = False,
) -> list[ContinuityDecisionDocument]:
    relative = PROJECT_DECISIONS_PATH
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} is not UTF-8") from error
    _, notes = _project_decision_layout(text)
    if notes is not None:
        text = text[:notes[0]] + text[notes[1]:]
    # Decode framed source before the line-oriented decision reader sees its headings or line endings.
    lines = _CONSTITUTION_HISTORY.sub(_read_constitution_history, text).splitlines()
    if not lines or lines[0] != "# Project decisions":
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has no project decision heading")
    sections = _sections(lines, relative)
    if set(sections) != {"Decisions"}:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported or missing sections")
    decisions = _parse_decisions(sections["Decisions"], relative)
    _validate_decision_list(cast(list[object], cast(object, decisions)), relative)
    if enforce_serialized_limit:
        # Measure recovered records, not the hidden comment or Markdown framing used to store them.
        notes_size = len(content) - len(text.encode("utf-8"))
        records_size = sum(
            len(_decision_markdown(item["id"], item["question"], item["decision"]).encode("utf-8")) + 1
            for item in decisions
        )
        if notes_size + len(_PROJECT_DECISIONS_HEADER.encode("utf-8")) + records_size > 512 * 1024:
            raise ContinuityError("LIMIT_EXCEEDED", f"{relative} exceeds the serialized decision history size limit")
    return cast(list[ContinuityDecisionDocument], cast(object, decisions))


def refresh_project_decisions(content: bytes, state: ContinuityStateData) -> bytes:
    records = admitted_project_decisions(content, state)
    original = content.decode("utf-8")
    layout, notes = _project_decision_layout(original)
    if re.search(r"(?m)^### `D-[^`]+` — ", layout):
        terminal_notes = original[notes[0]:notes[1]] if notes else f"{_NOTES_START}\n{_NOTES_END}"
        empty = f"{_PROJECT_DECISIONS_HEADER}{terminal_notes}\n"
        text = _append_decisions(empty, [dict(record) for record in records.values()], project=True)
    else:
        replacements: list[tuple[int, int, str]] = []
        for match in _CONSTITUTION_HIDDEN.finditer(layout):
            old = _read_comment_value(match["payload"], PROJECT_DECISIONS_PATH)
            replacements.append((*match.span("link"), _CONSTITUTION_HISTORY_LINK))
            start, end = match.span("comment")
            history = read_constitution_decision({
                "id": "", "question": CONSTITUTION_QUESTION, "decision": old,
            })
            replacements.append((start, end, _constitution_history(history)))
        for match in _CONSTITUTION_HISTORY.finditer(original):
            if notes is not None and notes[0] <= match.start() < notes[1]:
                continue
            if match["link"] == _PREVIOUS_HISTORY_LINK:
                replacements.append((*match.span("link"), _CONSTITUTION_HISTORY_LINK))
            if match["fence"] is None:
                start, end = match.span("panel")
                replacements.append((start, end, _constitution_history(_constitution_history_value(match))))
        text = original
        for start, end, panel in sorted(replacements, reverse=True):
            text = text[:start] + panel + text[end:]
    if text == original:
        return content
    rendered = text.encode("utf-8")
    if len(rendered) > 512 * 1024:
        # Keep the admitted history, not a partially rendered projection; other documents can still refresh.
        return content
    if read_project_decisions(rendered) != list(records.values()):
        raise ContinuityError("UPGRADE_UNSAFE", "refresh would not preserve the admitted project decision history")
    return rendered


def _project_decision_layout(text: str) -> tuple[str, tuple[int, int] | None]:
    # Keep offsets for edits, but ignore notes/decision markers quoted inside historical source.
    layout = _CONSTITUTION_HISTORY.sub(lambda match: " " * len(match[0]), text)
    without_notes = _without_block(layout, _NOTES_START, _NOTES_END, PROJECT_DECISIONS_PATH)
    if len(layout) == len(without_notes):
        return layout, None
    start = layout.index(_NOTES_START)
    length = len(layout) - len(without_notes)
    return layout[:start] + " " * length + layout[start + length:], (start, start + length)


def _admitted_source(content: bytes, expected: str | None) -> bytes | None:
    """Recover the admitted representation only for a uniform Git EOL conversion."""
    if sha256(content).hexdigest() == expected:
        return content
    lf = content.replace(b"\r\n", b"\n")
    if b"\r" not in lf:
        crlf = lf.replace(b"\n", b"\r\n")
        alternate = lf if content == crlf else crlf
        if content in (lf, crlf) and sha256(alternate).hexdigest() == expected:
            return alternate
    return None


def project_decision_source(content: bytes, expected: str | None) -> bytes:
    source = _admitted_source(content, expected)
    if source is not None:
        return source
    raise ContinuityError(
        "DOCUMENT_DIVERGED", f"{PROJECT_DECISIONS_PATH} must match admitted bytes; restore it before continuing",
    )


def admitted_project_decisions(
    content: bytes | None, state: ContinuityStateData,
) -> dict[str, ContinuityDecisionDocument]:
    expected = state["documents"].get(PROJECT_DECISIONS_PATH)
    if expected is None and content is None:
        return {}
    if content is None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{PROJECT_DECISIONS_PATH} is missing")
    source = project_decision_source(content, expected)
    records = {item["id"]: item for item in read_project_decisions(source)}
    admissions = {
        item["id"]: item["content_digest"]
        for item in state.get("decision_admissions", []) if item["feature_id"] is None
    }
    if {identity: _continuity_digest(item) for identity, item in records.items()} != admissions:
        raise ContinuityError("DOCUMENT_DIVERGED", "project decisions do not match their admitted identities or content")
    return records


def document_markdown(value: object, label: str, *, invalid_code: str = "INVALID_REQUEST") -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ContinuityError(invalid_code, f"{label} must be nonblank Markdown without NUL")
    try:
        content = value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ContinuityError(invalid_code, f"{label} Markdown must be UTF-8") from error
    if len(content) > 512 * 1024:
        raise ContinuityError("LIMIT_EXCEEDED", f"{label} Markdown exceeds the document size limit")
    return value


def constitution_decision(content: str | ContinuityConstitution, rationale: str | None) -> str:
    value: dict[str, object] = {"constitution_markdown": content} if isinstance(content, str) else {"terms": content}
    if rationale is not None:
        value["rationale"] = rationale
    if isinstance(content, str):
        # Keep arbitrary Markdown out of the decision document's record and notes delimiters.
        return json.dumps(value, sort_keys=True, separators=(",", ":")).replace("<!--", "\\u003c!--")
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)  # historical encoding


def read_constitution_decision(record: ContinuityDecisionDocument) -> tuple[str | ContinuityConstitution, str | None]:
    try:
        value = json.loads(record["decision"])
        if record["question"] != CONSTITUTION_QUESTION or type(value) is not dict:
            raise ValueError("invalid Constitution decision")
        if set(value) in ({"constitution_markdown"}, {"constitution_markdown", "rationale"}):
            markdown = document_markdown(value["constitution_markdown"], "Constitution")
            why = document_markdown(value["rationale"], "Adoption rationale") if "rationale" in value else None
            if constitution_decision(markdown, why) == record["decision"]:
                return markdown, why
            raise ValueError("invalid Markdown decision encoding")
        if set(value) == {"terms", "rationale"}:
            terms, rationale = constitution_terms(value["terms"], value["rationale"])
        elif set(value) == {"terms"}:
            terms, rationale = constitution_markdown_terms(value["terms"]), None
        else:
            raise ValueError("invalid Constitution decision fields")
        if constitution_decision(terms, rationale) == record["decision"]:
            return terms, rationale
    except (ValueError, ContinuityError, RecursionError):
        pass
    raise ContinuityError("DOCUMENT_DIVERGED", "an admitted Constitution has malformed terms or rationale")


def _render_constitution_term(text: str) -> str:
    return escape(re.sub(r"([\\`*_\[\]~#=\-+])", r"\\\1", text), quote=False)


def _read_constitution_term(line: str) -> str:
    return re.sub(r"\\([\\`*_\[\]~#=\-+])", r"\1", unescape(line))


def _history_fence_widths(*sources: str) -> dict[str, int]:
    widths = {"`": 3, "~": 3}
    for source in sources:
        # Renderers recognize CR and CRLF as breaks too; normalize only when choosing the fence.
        for match in re.finditer(r"(?m)^[ \t]*(`{3,}|~{3,})[ \t]*$", source.replace("\r\n", "\n").replace("\r", "\n")):
            run = match[1]
            widths[run[0]] = max(widths[run[0]], len(run) + 1)
    return widths


def _constitution_history(value: tuple[str | ContinuityConstitution, str | None]) -> str:
    content, rationale = value
    kind = "Markdown" if isinstance(content, str) else "legacy terms"
    if not isinstance(content, str):
        sections = ["# Constitution"]
        for field, term in content.items():
            heading = f"## {field.replace('_', ' ').capitalize()}"
            # Indent scalar terms so even a literal heading is not a field delimiter.
            body = f"  {term}" if isinstance(term, str) else "\n".join(
                f"- {item}" for item in cast(list[str], term)
            )
            sections.append(f"{heading}\n\n{body}")
        content = "\n\n".join(sections)

    widths = _history_fence_widths(content, rationale or "")
    marker, width = min(widths.items(), key=lambda item: item[1])
    fence = marker * width
    why = f"\nAdoption rationale:\n\n{fence}\n{rationale}\n{fence}\n" if rationale is not None else ""
    return (
        f"<details>\n<summary>Historical Constitution {kind}</summary>\n\n"
        f"{fence}\n{content}\n{fence}\n{why}\n</details>"
    )


def _constitution_history_value(match: re.Match[str]) -> tuple[str | ContinuityConstitution, str | None]:
    def unindent(text: str) -> str:
        return "\n".join(line[4:] for line in text[:-1].split("\n"))

    fence = match["fence"]
    if fence is None:
        markdown = unindent(match["source"])
        rationale = None if match["rationale"] is None else unindent(match["rationale"])
    else:
        markdown, rationale = match["literal"], match["literal_rationale"]
        if len(fence) < _history_fence_widths(markdown, rationale or "")[fence[0]]:
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution history has a colliding source fence")
    content: str | ContinuityConstitution
    if match["kind"] == "Markdown":
        content = document_markdown(markdown, "Constitution", invalid_code="DOCUMENT_DIVERGED")
    elif match["kind"] == "legacy terms":
        content = _read_constitution_terms(markdown.splitlines(), literal=True)
    else:
        content = read_constitution_markdown(markdown.encode("utf-8"))
    why = None if rationale is None else document_markdown(
        rationale, "Adoption rationale", invalid_code="DOCUMENT_DIVERGED",
    )
    return content, why


def _read_constitution_history(match: re.Match[str]) -> str:
    return f'{match["heading"]}\n\n{constitution_decision(*_constitution_history_value(match))}'


_CONSTITUTION_METADATA = (
    "<!-- EvoSpec-managed projection.", "<!-- Human-owned Constitution.", "Approved Decision: `",
)


def separate_constitution(previous: bytes) -> bytes:
    old_terms = read_constitution_markdown(previous)
    if "technology_stack" not in old_terms:
        return previous
    text = previous.decode("utf-8")
    body = _without_block(text, _NOTES_START, _NOTES_END, PROJECT_CONSTITUTION_PATH)
    notes_start = text.find(_NOTES_START)
    notes_length = len(text) - len(body)
    edits: list[tuple[int, int]] = []
    stack_section = False
    end = 0
    for row in body.splitlines(keepends=True):
        start, end = end, end + len(row)
        if start == 0:
            continue
        if row.startswith(_CONSTITUTION_METADATA):
            continue
        if heading := _SECTION_HEADING.fullmatch(row.splitlines()[0]):
            stack_section = heading[1].lower().replace(" ", "_") == CONSTITUTION_STACK
        if stack_section and row.strip():
            edits.append((start, end))
    for start, end in reversed(edits):
        keep = ""
        if notes_length and end > notes_start:
            if start < notes_start:
                keep = text[notes_start:notes_start + notes_length]
            else:
                start += notes_length
            end += notes_length
        text = text[:start] + keep + text[end:]
    result = text.encode("utf-8")
    if read_constitution_markdown(result) != product_constitution(old_terms):
        raise ContinuityError("DOCUMENT_DIVERGED", "Stack separation would change unrelated terms")
    return result


def legacy_stack_markdown(choices: list[str]) -> bytes:
    return ("# Technology Stack\n\n" + "".join(f"- {_render_constitution_term(choice)}\n" for choice in choices)).encode("utf-8")


def read_constitution_markdown(content: bytes) -> ContinuityConstitution:
    """Read the old structured publication, not the current Markdown contract."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution is not UTF-8") from error
    rows = _without_block(text, _NOTES_START, _NOTES_END, PROJECT_CONSTITUTION_PATH).splitlines()
    return _read_constitution_terms(rows)


def _read_constitution_terms(rows: list[str], *, literal: bool = False) -> ContinuityConstitution:
    if not rows or not rows[0].startswith("# ") or not rows[0][2:].strip():
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution needs a title")
    body = [rows[0], *(
        line for line in rows[1:]
        if not line.startswith(_CONSTITUTION_METADATA)
    )]
    raw: dict[str, object] = {}
    for heading, lines in _sections(body, PROJECT_CONSTITUTION_PATH).items():
        field = heading.lower().replace(" ", "_")
        values = [line.strip() for line in lines if line.strip()]
        if field in raw:
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution has duplicate terms")
        if field in CONSTITUTION_TEXT_FIELDS and len(values) == 1:
            raw[field] = values[0] if literal else _read_constitution_term(values[0])
        elif field in (*CONSTITUTION_LIST_FIELDS, CONSTITUTION_STACK) and all(line.startswith("- ") for line in values):
            raw[field] = [line[2:] if literal else _read_constitution_term(line[2:]) for line in values]
        else:
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution has malformed or unknown terms")
    return constitution_markdown_terms(raw, publication=True)


def constitution_text(content: bytes) -> str:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution Markdown is not UTF-8") from error
    return document_markdown(text, "Constitution", invalid_code="DOCUMENT_DIVERGED")


class ConstitutionVersion(TypedDict):
    id: str
    terms: NotRequired[ContinuityConstitution]
    constitution_markdown: NotRequired[str]
    rationale: NotRequired[str]
    supersedes: str | None
    source: str
    session_id: str | None
    message_id: str | None
    revision: int
    pending: NotRequired[bool]


def _recorded_stack_free_projection(content: bytes, digest: str | None, terms: ContinuityConstitution) -> bool:
    if digest is None:
        return False
    # Separation updates the publication digest without a new admission. An appended edit
    # can still prove the exact recorded projection; a replacement cannot.
    prefix = sha256()
    end = 0
    for row in content.splitlines(keepends=True):
        body = row.rstrip(b"\r\n")
        ending = row[len(body):]
        # An appended newline can complete a line that previously ended at body or CR.
        for part in (body, ending[:1], ending[1:]):
            if not part:
                continue
            prefix.update(part)
            end += len(part)
            if prefix.hexdigest() == digest:
                try:
                    return read_constitution_markdown(content[:end]) == product_constitution(terms)
                except ContinuityError:
                    return False
    return False


def legacy_constitution_stack(
    content: bytes, history: list[ConstitutionVersion], recorded_digest: str | None,
) -> list[str] | None:
    admitted = [version for version in history if not version.get("pending")]
    head = admitted[-1].get("terms") if admitted else None
    if admitted and head is None:
        return None  # A heading in a free-form Constitution is not an active Stack.
    historical_stack = None
    for version in reversed(admitted):
        terms = version.get("terms")
        if terms is None or (historical_stack := terms.get("technology_stack")) is not None:
            break
    if historical_stack is not None and head is not None and _recorded_stack_free_projection(content, recorded_digest, head):
        return None
    # The complete legacy layout also covers embedded choices that were never admitted.
    try:
        return read_constitution_markdown(content).get("technology_stack") or historical_stack
    except ContinuityError:
        return historical_stack


def admitted_constitutions(
    decisions_bytes: bytes | None, publication_bytes: bytes | None, state: ContinuityStateData,
    *, preview: bool = False,
) -> list[ConstitutionVersion]:
    decisions = admitted_project_decisions(decisions_bytes, state)
    history: list[ConstitutionVersion] = []
    for entry in state.get("decision_admissions", []):
        if entry.get("kind") != "CONSTITUTION":
            continue
        content, rationale = read_constitution_decision(decisions[entry["id"]])
        previous = history[-1] if history else None
        field = "constitution_markdown" if isinstance(content, str) else "terms"
        unchanged = previous is not None and content == previous.get(field)
        if entry["source"] == "MARKDOWN":
            if rationale is not None or unchanged:
                raise ContinuityError("DOCUMENT_DIVERGED", "a Markdown version must record changed content without attribution")
        elif entry["source"] in TOOL_DECISION_SOURCES and "adoption_digest" not in entry:
            if unchanged or rationale != (None if previous is None else previous.get("rationale")):
                raise ContinuityError("DOCUMENT_DIVERGED", "a Constitution tool admission must change content without changing rationale")
        elif (rationale is None) != (entry["source"] == "OPENCODE_NATIVE_COMMAND") or (
            isinstance(content, str) and entry["source"] == "OPENCODE_NATIVE_COMMAND"
        ):
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution content does not match its admission route")
        version: ConstitutionVersion = {
            "id": entry["id"],
            "supersedes": entry["supersedes"], "source": entry["source"],
            "session_id": entry["session_id"], "message_id": entry["message_id"],
            "revision": entry["revision"],
        }
        if isinstance(content, str):
            version["constitution_markdown"] = content
        else:
            version["terms"] = content
        if rationale is not None:
            version["rationale"] = rationale
        history.append(version)
    if publication_bytes is None:
        if history:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{PROJECT_CONSTITUTION_PATH} is missing")
        return history
    # Compare the admitted text while publication guards still observe the checkout bytes.
    source = _admitted_source(publication_bytes, state["documents"].get(PROJECT_CONSTITUTION_PATH))
    matches_digest = source is not None
    if source is not None:
        publication_bytes = source
    markdown = constitution_text(publication_bytes)
    head = history[-1] if history else None
    recorded = head is not None and markdown == head.get("constitution_markdown")
    product: ContinuityConstitution | None = None
    if head is None or "terms" in head:
        try:
            legacy = read_constitution_markdown(publication_bytes)
        except ContinuityError:
            pass  # A human can replace legacy product headings with free-form Markdown.
        else:
            recorded = (
                head is not None and (matches_digest or "technology_stack" in legacy)
                and product_constitution(legacy) == product_constitution(head["terms"])
            )
            if "technology_stack" in legacy:
                product = product_constitution(legacy)
    if not recorded:
        if not preview or matches_digest:
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution content does not match the recorded version")
        predecessor = None if head is None else head["id"]
        identity = "D-" + _continuity_digest([predecessor, markdown if product is None else product])[:32]
        if identity in state["ids"]:
            raise ContinuityError("IDENTITY_CONFLICT", "Constitution version identity collides with history")
        pending: ConstitutionVersion = {
            "id": identity, "supersedes": predecessor, "source": "MARKDOWN",
            "session_id": None, "message_id": None, "revision": state["revision"], "pending": True,
        }
        if product is None:
            pending["constitution_markdown"] = markdown
        else:
            pending["terms"] = product
        history.append(pending)
    elif not preview and not matches_digest:
        raise ContinuityError("DOCUMENT_DIVERGED", "Constitution publication bytes do not match the journal")
    return history


def constitution_version(history: list[ConstitutionVersion]) -> int:
    """Count committed content changes, without counting historical duplicate terms."""
    history = [entry for entry in history if not entry.get("pending")]
    return int(bool(history)) + sum(
        (old.get("terms"), old.get("constitution_markdown"), old.get("rationale"))
        != (new.get("terms"), new.get("constitution_markdown"), new.get("rationale"))
        for old, new in zip(history, history[1:])
    )


_CONSTITUTION_LINK = "[Project Constitution](constitution.md)"
_LEGACY_CONSTITUTION_LINK = "[Project Constitution and Technology Stack](constitution.md)"
_STACK_LINK = "[Technology Stack](stack.md)"


def stack_index(content: bytes | None, *, include_constitution: bool) -> bytes:
    """Add only the project links; preserve unrelated index rows and prose."""
    try:
        original = "" if content is None else content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md is not UTF-8") from error
    newline = "\r\n" if "\r\n" in original else "\n"
    links = [*([_CONSTITUTION_LINK] if include_constitution else []), _STACK_LINK]
    start, end = original.count(_INDEX_START), original.count(_INDEX_END)
    if start == end == 0:
        separator = "" if not original or original.endswith(newline * 2) else newline if original.endswith(newline) else newline * 2
        return (original + separator + newline.join((
            _INDEX_START, "## EvoSpec Feature specifications", "", *links, "", _INDEX_END, "",
        ))).encode("utf-8")
    if start != 1 or end != 1 or original.index(_INDEX_START) > original.index(_INDEX_END):
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md has an incomplete or ambiguous EvoSpec index")
    before, _, rest = original.partition(_INDEX_START)
    block, _, after = rest.partition(_INDEX_END)
    rows = _index_lines(block)
    present = {row.rstrip("\r\n") for row in rows}
    rows = [
        _CONSTITUTION_LINK + row[len(_LEGACY_CONSTITUTION_LINK):]
        if row.rstrip("\r\n") == _LEGACY_CONSTITUTION_LINK else row
        for row in rows
    ]
    if _LEGACY_CONSTITUTION_LINK in present:
        present.add(_CONSTITUTION_LINK)
    rows.extend(link + newline for link in links if link not in present)
    return (before + _INDEX_START + "".join(rows) + _INDEX_END + after).encode("utf-8")


def render_document(
    name: str, value: dict[str, object], state: ContinuityStateData,
    feature_id: str, feature: dict[str, object], *, anchors: set[str] | None = None,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> str:
    text = _render_source(name, value, state, feature_id, feature, anchors=anchors, artifact_hash=artifact_hash)
    return _flow_layout(text) if name in ("spec", "plan", "tasks") else text


def _render_source(
    name: str, value: dict[str, object], state: ContinuityStateData,
    feature_id: str, feature: dict[str, object], *, anchors: set[str] | None = None,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> str:
    identity = f"<!-- evospec-feature: {feature_id} -->"
    notes = f"{_NOTES_START}\n{_NOTES_END}\n"
    if name == "spec":
        criteria = "\n".join(
            _criterion_markdown(item)
            for item in cast(list[ContinuityCriterionDocument], value["criteria"])
        )
        increments = "\n".join(
            f"- {_anchor(item['id'])} **{item['title']}**\n"
            + _increment_outcome_field(item["outcome"])
            for item in cast(list[ContinuityIncrementDocument], value["increments"])
        )
        increment_section = f"## {_INCREMENTS_SECTION}\n\n{increments}\n\n" if increments else ""
        return (
            f"# {value['title']}\n\n{identity}\n\n"
            f"<!-- evospec-kind: {value['kind']} -->\n\n"
            f"## Outcome\n\n{value['outcome']}\n\n"
            f"{increment_section}## Acceptance criteria\n\n{criteria}\n\n{notes}"
        )
    if name == "plan":
        text = cast(str, value["plan"])
        navigation = _plan_navigation(feature) + "\n"
        return f"# Plan: {feature['title']}\n\n{identity}\n\n{navigation}## Plan\n\n{text}\n\n{notes}"
    if name == "tasks":
        tasks = cast(list[ContinuityTaskDocument], value["tasks"])
        rows = [
            f"# Tasks: {feature['title']}", "", _GENERATED_START, _GENERATED_END, "",
            identity, "", _FEATURE_LINK, "", "## Tasks", "",
        ]
        rows.extend(_task_definition(task) for task in tasks)
        rows.extend(("", notes))
        if anchors is None:
            anchors = {item["id"] for item in cast(list[ContinuityCriterionDocument], feature["criteria"])}
        return refresh_task_progress(
            "\n".join(rows), state, feature_id, feature, tasks, anchors=anchors, artifact_hash=artifact_hash,
        )
    if name == "decisions":
        rows = [f"# Decisions: {feature['title']}", "", identity, "", _FEATURE_LINK, "", "## Decisions", ""]
        for decision in cast(list[ContinuityDecisionDocument], value["decisions"]):
            rows.extend((_decision_markdown(decision["id"], decision["question"], decision["decision"]), ""))
        rows.append(notes)
        return "\n".join(rows) + "\n"
    raise ContinuityError("INVALID_DOCUMENT", f"unsupported canonical document {name}")


_FEATURE_LINK = "[Feature specification](spec.md)"
_TASKS_LINKS = _FEATURE_LINK + " · [Progress](#evospec-progress)"


def _plan_navigation(feature: dict[str, object]) -> str:
    """Only show agreed journeys. Their order does not imply dependencies."""
    lines = [_GENERATED_START, f"{_FEATURE_LINK} · [Tasks and progress](tasks.md)"]
    journeys = cast(list[ContinuityIncrementDocument], feature["increments"])
    if len(journeys) > 1:
        lines.extend(("", "## Delivery overview", ""))
        for number, item in enumerate(journeys, 1):
            lines.append(_reader_line(f"- US{number:02} {_link_label(item['title'])}", "  "))
        lines.append("")
    return "\n".join([*lines, _GENERATED_END, ""])


def _anchor(identity: str) -> str:
    return f'<a name="{identity}"></a>'


def _comment_value(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


def _read_comment_value(value: str, relative: str) -> str:
    try:
        result: object = json.loads(value)
    except (ValueError, RecursionError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has malformed document metadata") from error
    if not isinstance(result, str):
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has malformed document metadata")
    return result


def _criterion_markdown(item: ContinuityCriterionDocument) -> str:
    first, separator, rest = item["description"].partition("\n")
    marker = f"- {_anchor(item['id'])} {first}"
    if item["check_kind"] != UNBOUND_CHECK:
        marker += f"\n  <!-- evospec-check: {item['check_kind']} {_comment_value(item['check_target'])} -->"
    return marker + separator + rest


def read_document(
    root: Path, state: ContinuityStateData, feature_id: str, name: str,
) -> dict[str, object]:
    relative = _relative(state, feature_id, name)
    safe_document_path(root, relative)
    content = _read_optional(root, relative)
    if content is None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} is missing")
    return _parse_markdown_or_legacy(content, relative, feature_id, name)


def _parse_markdown_or_legacy(
    content: str, relative: str, feature_id: str, name: str,
) -> dict[str, object]:
    if _DATA_START in content or _DATA_END in content:
        return _read_legacy_document(content, relative, feature_id)
    return _parse_markdown_document(content, relative, feature_id, name)


def read_feature(
    root: Path, state: ContinuityStateData, feature_id: str,
) -> ContinuityFeatureDocument:
    value = read_document(root, state, feature_id, "spec")
    if set(value) != {"id", "kind", "title", "outcome", "criteria", "increments"} or value["id"] != feature_id:
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature specification is malformed")
    _validate_feature(value)
    return cast(ContinuityFeatureDocument, cast(object, value))


def read_plan(
    root: Path, state: ContinuityStateData, feature_id: str,
) -> ContinuityPlanDocument:
    relative = _relative(state, feature_id, "plan")
    if _read_optional(root, relative) is None:
        return {"feature_id": feature_id, "plan": ""}
    value = read_document(root, state, feature_id, "plan")
    if set(value) != {"feature_id", "plan"} or type(value["plan"]) is not str:
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature plan is malformed")
    return cast(ContinuityPlanDocument, cast(object, value))


def read_tasks(
    root: Path, state: ContinuityStateData, feature_id: str,
) -> list[ContinuityTaskDocument]:
    value = read_document(root, state, feature_id, "tasks")
    if set(value) != {"feature_id", "tasks"} or type(value["tasks"]) is not list:
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature Task list is malformed")
    tasks = cast(list[object], value["tasks"])
    try:
        _validate_tasks(tasks, read_feature(root, state, feature_id))
    except (KeyError, TypeError, ValueError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature Task definitions or references are malformed") from error
    return cast(list[ContinuityTaskDocument], cast(object, tasks))


def read_decisions(
    root: Path, state: ContinuityStateData, feature_id: str,
) -> list[ContinuityDecisionDocument]:
    relative = _relative(state, feature_id, "decisions")
    if _read_optional(root, relative) is None:
        return []
    value = read_document(root, state, feature_id, "decisions")
    if set(value) != {"feature_id", "decisions"} or type(value["decisions"]) is not list:
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature decisions are malformed")
    decisions = cast(list[object], value["decisions"])
    _validate_decision_list(decisions, _relative(state, feature_id, "decisions"))
    records = cast(list[ContinuityDecisionDocument], cast(object, decisions))
    return records


def _validate_decision_list(decisions: list[object], relative: str) -> None:
    ids = [
        cast(dict[str, object], item).get("id")
        for item in decisions if type(item) is dict
    ]
    if (
        len(ids) != len(decisions)
        or any(not _valid_identity(item, "D") for item in ids)
        or len(ids) != len(set(ids))
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has malformed or duplicate decision IDs")
    if any(
        set(cast(dict[str, object], item)) != {"id", "question", "decision"}
        or not isinstance(cast(dict[str, object], item).get("question"), str)
        or not cast(str, cast(dict[str, object], item).get("question")).strip()
        or not isinstance(cast(dict[str, object], item).get("decision"), str)
        or not cast(str, cast(dict[str, object], item).get("decision")).strip()
        for item in decisions
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} decision content is malformed")


def parse_all(
    root: Path, state: ContinuityStateData, feature_id: str,
    *, writes: dict[str, tuple[bytes, str | None]] | None = None,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> dict[str, object]:
    """Read semantic Markdown, its digest and generated-region discrepancies."""
    relative_paths = {
        name: _relative(state, feature_id, name)
        for name in ("spec", "plan", "tasks", "decisions")
    }
    texts = {
        name: writes[relative][0].decode("utf-8")
        if writes is not None and relative in writes else _read_optional(root, relative)
        for name, relative in relative_paths.items()
    }
    if texts["spec"] is None or texts["tasks"] is None:
        missing = "spec" if texts["spec"] is None else "tasks"
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative_paths[missing]} is missing")
    parsed: dict[str, dict[str, object] | None] = {}
    for name, text in texts.items():
        if text is None:
            parsed[name] = None
        else:
            parsed[name] = _parse_markdown_or_legacy(
                text, relative_paths[name], feature_id, name,
            )
    feature = cast(dict[str, object], parsed["spec"])
    if set(feature) != {"id", "kind", "title", "outcome", "criteria", "increments"}:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative_paths['spec']} has unsupported fields")
    _validate_feature(feature)
    tasks_value = cast(dict[str, object], parsed["tasks"])
    if set(tasks_value) != {"feature_id", "tasks"} or tasks_value["feature_id"] != feature_id:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative_paths['tasks']} has unsupported fields")
    tasks = cast(list[object], tasks_value.get("tasks", []))
    try:
        _validate_tasks(tasks, cast(ContinuityFeatureDocument, cast(object, feature)))
    except (KeyError, TypeError, ValueError) as error:
        raise ContinuityError(
            "DOCUMENT_DIVERGED",
            f"{relative_paths['tasks']} has dangling, wrong-kind, duplicate, or cyclic references",
        ) from error
    task_documents = cast(list[ContinuityTaskDocument], cast(object, tasks))
    plan_value = parsed["plan"] or {"feature_id": feature_id, "plan": ""}
    decisions_value = parsed["decisions"] or {"feature_id": feature_id, "decisions": []}
    if (
        set(plan_value) != {"feature_id", "plan"}
        or plan_value["feature_id"] != feature_id or not isinstance(plan_value["plan"], str)
        or set(decisions_value) != {"feature_id", "decisions"}
        or decisions_value["feature_id"] != feature_id
        or type(decisions_value["decisions"]) is not list
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "plan or decisions document shape is invalid")
    _validate_decision_list(cast(list[object], decisions_value.get("decisions", [])), relative_paths["decisions"])
    values: dict[str, object] = {
        "spec": feature,
        "tasks": cast(list[dict[str, object]], cast(object, task_documents)),
        "plan": plan_value,
        "decisions": cast(list[dict[str, object]], decisions_value["decisions"]),
    }
    semantic_values = {
        "spec": feature,
        "plan": plan_value,
        "tasks": {"feature_id": feature_id, "tasks": values["tasks"]},
        "decisions": {
            "feature_id": feature_id, "decisions": values["decisions"],
        },
    }
    bytes_digests: dict[str, str | None] = {}
    semantic_digests: dict[str, str | None] = {}
    generated: dict[str, bool] = {}
    anchors = spec_criterion_anchors(texts["spec"], relative_paths["spec"])
    for name, relative in relative_paths.items():
        text = texts[name]
        if text is None:
            bytes_digests[relative] = None
            semantic_digests[relative] = None
            continue
        encoded = text.encode("utf-8")
        bytes_digests[relative] = sha256(encoded).hexdigest()
        semantic_digests[relative] = semantic_digest(
            name, cast(dict[str, object], semantic_values[name]),
        )
        if name == "tasks" and _DATA_START not in text and _DATA_END not in text:
            expected = refresh_task_progress(
                text,
                state, feature_id, cast(dict[str, object], values["spec"]),
                task_documents, anchors=anchors, artifact_hash=artifact_hash,
            )
            generated[relative] = _generated_content(text) == _generated_content(expected)
    values["bytes_digests"] = bytes_digests
    values["semantic_digests"] = semantic_digests
    values["generated_current"] = generated
    values["criterion_anchors"] = anchors
    values["legacy_format"] = any(
        text is not None and (_DATA_START in text or _DATA_END in text)
        for text in texts.values()
    )
    values["markdown_progress"] = markdown_progress(texts["tasks"] or "")
    values["notes"] = {
        name: match[1].strip()
        for name, text in texts.items()
        if text is not None and (match := re.search(
            re.escape(_NOTES_START) + r"(.*?)" + re.escape(_NOTES_END), text, re.S,
        )) and match[1].strip()
    }
    return values


def semantic_digest(name: str, value: dict[str, object]) -> str:
    normalized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256((name + "\0" + normalized).encode("utf-8")).hexdigest()


def semantic_digest_for_content(content: bytes, relative: str, name: str, feature_id: str) -> str:
    return semantic_digest(
        name, parse_document_content(content, relative, name, feature_id),
    )


def parse_document_content(content: bytes, relative: str, name: str, feature_id: str) -> dict[str, object]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("INVALID_DOCUMENT", f"{relative} is not UTF-8") from error
    return (
        _read_legacy_document(text, relative, feature_id)
        if _DATA_START in text or _DATA_END in text
        else _parse_markdown_document(text, relative, feature_id, name)
    )


def replace_aliases(content: bytes, aliases: dict[str, str], *, name: str) -> bytes:
    if not aliases or name not in ("spec", "tasks", "decisions"):
        return content
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("INVALID_DOCUMENT", "edited Markdown is not UTF-8") from error
    return _rewrite_records(text, aliases, name=name).encode("utf-8")


def _rewrite_records(
    text: str, aliases: dict[str, str], *, name: str,
    increment_titles: dict[str, str] | None = None,
) -> str:
    source = _flow_layout(text, decode=True)
    if source != text:
        return _flow_layout(_rewrite_records(source, aliases, name=name, increment_titles=increment_titles))
    section = ""
    block_end: str | None = None
    fence: str | None = None
    description = False
    result: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if block_end is None and name == "spec" and section == _INCREMENTS_SECTION:
            literal, fence = _scan_fence(body, fence, increment=True)
            if literal:
                result.append(line)
                continue
        if block_end is not None:
            if block_end == _GENERATED_END and name == "tasks" and re.match(r"^- \[[ xX]\] `[^`]+` \u2014 ", body):
                line = _replace_identity_token(line, aliases)
            if block_end in body:
                block_end = None
            result.append(line)
            continue
        if _NOTES_START in body or _GENERATED_START in body:
            start, end = (_NOTES_START, _NOTES_END) if _NOTES_START in body else (_GENERATED_START, _GENERATED_END)
            if end not in body:
                block_end = end
            if name != "spec" or section != _INCREMENTS_SECTION:
                result.append(line)
                continue
            # A managed block can start immediately after an Increment heading.
            body = body.partition(start)[0]
        stripped = body.strip()
        if (heading := _SECTION_HEADING.fullmatch(body)) is not None:
            section = heading[1]
        elif name == "spec" and section in ("Acceptance criteria", _INCREMENTS_SECTION):
            if (record := _BULLET_IDENTITY.fullmatch(body)) is not None:
                identity = record["identity"]
                if section == _INCREMENTS_SECTION and increment_titles is not None and identity in increment_titles:
                    start, end = record.span("heading")
                    line = line[:start + 2] + increment_titles[identity] + line[end - 2:]
                line = _replace_record_identity(line, record, aliases)
        elif (name, section) in (("tasks", "Tasks"), ("decisions", "Decisions")):
            if (record := _RECORD_IDENTITY.fullmatch(body)) is not None:
                line = _replace_record_identity(line, record, aliases)
                description = False
            elif name == "tasks" and stripped in ("- Description:", "<!-- evospec-task-description -->"):
                description = True
            elif name == "tasks" and not description and (field := _TASK_REFERENCE.fullmatch(stripped)):
                start = body.index(":") + 1
                value = body[start:]
                parts = [value] if field[1] == "Increment" else value.split(",")
                line = body[:start] + ",".join(_replace_reference(part, aliases) for part in parts) + line[len(body):]
        result.append(line)
    return "".join(result)


def _replace_identity_token(line: str, aliases: dict[str, str]) -> str:
    return re.sub(r"`([^`]+)`", lambda token: f"`{aliases.get(token[1], token[1])}`", line, count=1)


def _replace_record_identity(line: str, record: re.Match[str], aliases: dict[str, str]) -> str:
    start, end = record.span("identity")
    identity = record["identity"]
    replacement = aliases.get(identity)
    if replacement is None:
        return line
    if record["anchor"] is None:
        return line[:start - 1] + _anchor(replacement) + " " + line[record.start("heading"):]
    return line[:start] + replacement + line[end:]


def _replace_reference(part: str, aliases: dict[str, str]) -> str:
    identity = _unquote(part)
    if identity not in aliases:
        return part
    start = len(part) - len(part.lstrip())
    token = part.strip()
    replacement = f"`{aliases[identity]}`" if token.startswith("`") else aliases[identity]
    return part[:start] + replacement + part[start + len(token):]


def _index_lines(block: str) -> list[str]:
    """Group just the generated navigation and identity with their own row."""
    rows: list[str] = []
    for line in block.splitlines(keepends=True):
        if rows and rows[-1].startswith("- [") and (
            (rows[-1].rstrip().endswith("/spec.md)") and line.startswith((
                "  — Open · [Tasks](", "  — Closed · [Tasks](", "  — Canceled · [Tasks](", "  — NO-GO · [Tasks](",
            )))
            or (rows[-1].rstrip().endswith("/tasks.md)") and line.startswith("  <!-- `"))
        ):
            rows[-1] += line
        else:
            rows.append(line)
    return rows


def _index_title(line: str, folder: str, feature_id: str) -> str | None:
    line = re.sub(r"\r?\n  ", " ", line.rstrip("\r\n"))
    if line.startswith("- [") and f"`{feature_id}`" in line:
        title, marker, tail = line[3:].partition(f"]({folder}/spec.md) — ")
        if marker and (
            tail.startswith(f"`{feature_id}` — ")
            or tail.split(" · ", 1)[-1] == f"[Tasks]({folder}/tasks.md) <!-- `{feature_id}` -->"
        ):
            return title
    return None


def _index_row(title: str, folder: str, feature_id: str, status: str) -> str:
    progress = {"OPEN": "Open", "CLOSED": "Closed", "CANCELED": "Canceled", "NO_GO": "NO-GO"}[status]
    return f"- [{title}]({folder}/spec.md)\n  — {progress} · [Tasks]({folder}/tasks.md)\n  <!-- `{feature_id}` -->"


def _project_links(root: Path, state: ContinuityStateData, *, include_constitution: bool = False) -> list[str]:
    """The first Feature can stage a human-authored Constitution after building the index."""
    links: list[str] = []
    for relative, link in ((PROJECT_CONSTITUTION_PATH, _CONSTITUTION_LINK), (PROJECT_STACK_PATH, _STACK_LINK)):
        if relative == PROJECT_CONSTITUTION_PATH and (include_constitution or relative in state["documents"]):
            links.append(link)
            continue
        path = root / relative
        if not path.is_symlink() and path.is_file():
            links.append(link)
    return links


def refresh_index(root: Path, content: bytes, state: ContinuityStateData) -> bytes:
    if (issue := pending_index_preservation_issue(content, state)) is not None:
        raise ContinuityError("UPGRADE_UNSAFE", issue)
    original = content.decode("utf-8")
    before, _, rest = original.partition(_INDEX_START)
    block, _, after = rest.partition(_INDEX_END)
    rows = _index_lines(block)
    present = {row.rstrip("\r\n") for row in rows}
    if _LEGACY_CONSTITUTION_LINK in present:
        present.add(_CONSTITUTION_LINK)
    missing = [link for link in _project_links(root, state) if link not in present]
    if missing:
        newline = "\r\n" if "\r\n" in block else "\n"
        position = next((i for i, row in enumerate(rows) if row.startswith("- [")), len(rows))
        rows[position:position] = [link + newline * 2 for link in missing]
    for feature_id, feature in state["features"].items():
        folder = feature["directory"]
        for index, line in enumerate(rows):
            row = line.rstrip("\r\n")
            title = _index_title(row, folder, feature_id)
            if title is not None and "\n" not in row:
                newline = "\r\n" if line.endswith("\r\n") else "\n"
                updated = _index_row(_link_label(title), folder, feature_id, feature["status"])
                rows[index] = updated.replace("\n", newline) + line[len(row):]
    refreshed = (before + _INDEX_START + "".join(rows) + _INDEX_END + after).encode("utf-8")
    # Keep the admitted index if only the new navigation would exceed the document limit.
    return content if len(refreshed) > 512 * 1024 else refreshed


def index_write(
    root: Path, state: ContinuityStateData,
    *, new_feature: tuple[str, str, str] | None = None,
    allow_external: bool = False,
    include_constitution: bool = False,
) -> dict[str, tuple[bytes, str | None]]:
    relative = "specs/README.md"
    safe_document_path(root, relative)
    path = root / Path(relative)
    before = file_hash(path)
    try:
        original = "" if before is None else path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md cannot be read") from error
    if (_INDEX_START in original) != (_INDEX_END in original):
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md has an incomplete EvoSpec index")
    if original.count(_INDEX_START) > 1 or (
        _INDEX_START in original and original.index(_INDEX_START) > original.index(_INDEX_END)
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md has ambiguous EvoSpec index markers")
    existing = (
        _index_lines(original.partition(_INDEX_START)[2].partition(_INDEX_END)[0])
        if _INDEX_START in original else []
    )
    entries: list[str] = []
    for feature_id, item in sorted(state["features"].items(), key=lambda pair: pair[1]["directory"]):
        folder = item["directory"]
        matches = [line for line in existing if f"`{feature_id}`" in line]
        if new_feature is not None and feature_id == new_feature[0]:
            title = _link_label(new_feature[2])
        elif len(matches) == 1 and (indexed := _index_title(matches[0], folder, feature_id)) is not None:
            title = indexed
        elif allow_external and not matches:
            title = _link_label(read_feature(root, state, feature_id)["title"])
        else:
            raise ContinuityError("DOCUMENT_DIVERGED", "an existing Feature has an ambiguous index row")
        entries.extend(_index_row(title, folder, feature_id, item["status"]).splitlines())
    newline = "\r\n" if "\r\n" in original else "\n"
    block = newline.join((
        _INDEX_START, "## EvoSpec Feature specifications", "",
        *(line for link in _project_links(root, state, include_constitution=include_constitution)
          for line in (link, "")),
        *entries, _INDEX_END,
    ))
    if _INDEX_START in original:
        start, end = original.index(_INDEX_START), original.index(_INDEX_END)
        original = original[:start] + block + original[end + len(_INDEX_END):]
    else:
        if original and not original.endswith(("\n", "\r")):
            original += newline
        original += (newline if original else "") + block + newline
    return {relative: (original.encode("utf-8"), before)}


def index_write_selected(
    root: Path, state: ContinuityStateData, feature_id: str, title: str,
) -> dict[str, tuple[bytes, str | None]]:
    """Refresh one selected Feature row without reading or rewriting other rows."""
    relative = "specs/README.md"
    safe_document_path(root, relative)
    path = root / Path(relative)
    before = file_hash(path)
    if before is None:
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md has no delimited Feature index")
    try:
        original = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md cannot be read") from error
    if (
        original.count(_INDEX_START) != 1
        or original.count(_INDEX_END) != 1
        or original.index(_INDEX_START) > original.index(_INDEX_END)
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/README.md has an incomplete or ambiguous EvoSpec index")
    feature = state["features"].get(feature_id)
    if feature is None:
        raise ContinuityError("FEATURE_REQUIRED", "index refresh requires the selected Feature")
    folder = feature["directory"]
    replacement = _index_row(_link_label(title), folder, feature_id, feature["status"])
    start = original.index(_INDEX_START) + len(_INDEX_START)
    end = original.index(_INDEX_END)
    block = original[start:end]
    lines = _index_lines(block)
    matches = [
        index for index, line in enumerate(lines)
        if f"`{feature_id}`" in line.rstrip("\r\n")
    ]
    if len(matches) != 1:
        raise ContinuityError(
            "DOCUMENT_DIVERGED",
            "specs/README.md must contain exactly one delimited row for the selected Feature",
        )
    row_index = matches[0]
    old_row = lines[row_index].rstrip("\r\n")
    if _index_title(old_row, folder, feature_id) is None:
        raise ContinuityError(
            "DOCUMENT_DIVERGED",
            "the selected Feature index row is malformed or points to another document",
        )
    ending = lines[row_index][len(old_row):]
    lines[row_index] = replacement.replace("\n", ending or "\n") + ending
    updated = original[:start] + "".join(lines) + original[end:]
    return {relative: (updated.encode("utf-8"), before)}


def pending_document_preservation_issue(
    relative: str,
    feature_id: str,
    current: bytes,
    intended: bytes,
    *,
    current_feature: dict[str, object] | None = None,
    intended_feature: dict[str, object] | None = None,
) -> str | None:
    """Require a preserved third version to retain queued identities and references."""
    name = relative.rsplit("/", 1)[-1][:-3]
    if name not in _DOCUMENT_NAMES or _DATA_START.encode() in current or _DATA_END.encode() in current:
        return "merge the queued canonical document into ordinary Markdown before preserving this path"
    try:
        actual = parse_document_content(current, relative, name, feature_id)
        queued = parse_document_content(intended, relative, name, feature_id)
        if name == "spec":
            _validate_feature(actual)
            _validate_feature(queued)
            actual_criteria = cast(list[dict[str, object]], actual["criteria"])
            actual_increments = cast(list[dict[str, object]], actual["increments"])
            queued_criteria = cast(list[dict[str, object]], queued["criteria"])
            queued_increments = cast(list[dict[str, object]], queued["increments"])
            actual_ids = {
                cast(str, item["id"])
                for item in (*actual_criteria, *actual_increments)
            }
            queued_ids = {
                cast(str, item["id"])
                for item in (*queued_criteria, *queued_increments)
            }
            if not queued_ids <= actual_ids:
                return "merge every queued criterion and increment ID into spec.md, then refresh status"
        elif name == "tasks":
            if current_feature is None or intended_feature is None:
                return "restore valid Feature documents before preserving tasks.md"
            if actual.get("feature_id") != feature_id or queued.get("feature_id") != feature_id:
                return "repair the Feature reference in tasks.md, then refresh status"
            actual_tasks = cast(list[object], actual["tasks"])
            queued_tasks = cast(list[object], queued["tasks"])
            _validate_tasks(actual_tasks, cast(ContinuityFeatureDocument, cast(object, current_feature)))
            _validate_tasks(queued_tasks, cast(ContinuityFeatureDocument, cast(object, intended_feature)))
            actual_by_id = {
                cast(str, cast(dict[str, object], task)["id"]): cast(dict[str, object], task)
                for task in actual_tasks
            }
            for item in queued_tasks:
                queued_task = cast(dict[str, object], item)
                preserved = actual_by_id.get(cast(str, queued_task["id"]))
                if preserved is None or any(
                    preserved[key] != queued_task[key]
                    for key in ("increment_id", "criteria_ids", "depends_on")
                ):
                    return "merge every queued Task ID and its links into tasks.md, then refresh status"
        elif name == "decisions":
            queued_records = cast(list[object], queued["decisions"])
            actual_records = cast(list[object], actual["decisions"])
            _validate_decision_list(queued_records, relative)
            _validate_decision_list(actual_records, relative)
            actual_by_id = {
                cast(str, cast(dict[str, object], item)["id"]): cast(dict[str, object], item)
                for item in actual_records
            }
            if any(
                actual_by_id.get(cast(str, cast(dict[str, object], item)["id"])) != item
                for item in queued_records
            ):
                return "preserve every queued immutable decision ID and its exact content in decisions.md"
        elif (
            actual.get("feature_id") != feature_id
            or queued.get("feature_id") != feature_id
        ):
            return "repair the Feature reference in this document, then refresh status"
    except (ContinuityError, KeyError, TypeError, ValueError) as error:
        return f"repair the current and queued Markdown definitions before preserving this path: {error}"
    return None


def pending_index_preservation_issue(
    content: bytes, state: ContinuityStateData,
) -> str | None:
    """Require every next-state Feature to remain uniquely linked in the delimited index."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return "repair specs/README.md as UTF-8 and retain every queued Feature row"
    if (
        text.count(_INDEX_START) != 1
        or text.count(_INDEX_END) != 1
        or text.index(_INDEX_START) > text.index(_INDEX_END)
    ):
        return "restore one delimited EvoSpec index in specs/README.md before preserving it"
    block = text[
        text.index(_INDEX_START) + len(_INDEX_START):text.index(_INDEX_END)
    ]
    lines = _index_lines(block)
    for feature_id, feature in state["features"].items():
        matches = [line for line in lines if f"`{feature_id}`" in line]
        if len(matches) != 1 or _index_title(matches[0], feature["directory"], feature_id) is None:
            return (
                f"merge the unique queued row for Feature {feature_id} into the delimited "
                "specs/README.md index, then refresh status"
            )
    return None


def new_directory(root: Path, title: str) -> tuple[str, int]:
    specs = root / "specs"
    ordinal = 1
    if specs.exists():
        safe_document_path(root, "specs")
        if not specs.is_dir():
            raise ContinuityError("UNSAFE_PATH", "specs must be a directory")
        for path in specs.iterdir():
            match = re.match(r"^([0-9]{3,})-", path.name)
            if match:
                ordinal = max(ordinal, int(match.group(1)) + 1)
    words = re.findall(r"[a-z0-9]+", title.casefold())
    slug = "-".join(words[:8])[:56].rstrip("-") or "feature"
    return f"{ordinal:03d}-{slug}", ordinal


def safe_document_path(root: Path, relative: str) -> None:
    if (
        not isinstance(relative, str) or not relative
        or Path(relative).is_absolute() or ".." in Path(relative).parts
        or "\\" in relative
    ):
        raise ContinuityError("UNSAFE_PATH", "continuity path is not repository-relative")
    current = root
    try:
        for part in Path(relative).parts:
            current = current / part
            if current.is_symlink():
                raise ContinuityError("UNSAFE_PATH", "continuity refuses symbolic-link targets")
        if not (root / Path(relative)).resolve().is_relative_to(root):
            raise ContinuityError("UNSAFE_PATH", "continuity path escapes the repository")
    except OSError as error:
        raise ContinuityError("UNSAFE_PATH", "continuity path cannot be resolved") from error


def file_hash(path: Path) -> str | None:
    if not path.exists():
        if path.is_symlink():
            raise ContinuityError("UNSAFE_PATH", f"{path.name} is a symbolic link")
        return None
    try:
        if not path.is_file() or path.is_symlink():
            raise ContinuityError("UNSAFE_PATH", f"{path.name} is not a regular file")
        return sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise ContinuityError("DOCUMENT_UNREADABLE", f"{path.name} cannot be read") from error


def _parse_markdown_document(
    text: str, relative: str, feature_id: str, name: str,
) -> dict[str, object]:
    if len(text.encode("utf-8")) > 512 * 1024:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} exceeds the document size bound")
    text = _flow_layout(text, decode=True)
    marker_ids = _FEATURE.findall(text)
    if marker_ids != [feature_id]:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has a missing, duplicate or wrong Feature ID")
    text = _without_block(text, _GENERATED_START, _GENERATED_END, relative)
    text = _without_block(text, _NOTES_START, _NOTES_END, relative)
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} needs one nonblank H1 title")
    title = lines[0][2:].strip()
    if name == "spec":
        metadata = _spec_kind_marker(lines)
        if metadata is not None:
            del lines[metadata[0]]
        sections = _sections(lines, relative, fenced_section=_INCREMENTS_SECTION)
        required = {"Outcome", "Acceptance criteria"}
        if metadata is None:
            required.update(("Kind", _INCREMENTS_SECTION))
        if not required <= sections.keys() <= required | {_INCREMENTS_SECTION}:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported or missing sections")
        kind = metadata[1] if metadata else _single_value(sections["Kind"], "Kind", relative).strip("`")
        outcome = _multiline(sections["Outcome"])
        criteria = _parse_criteria(sections["Acceptance criteria"], relative)
        increments = _parse_increments(sections.get(_INCREMENTS_SECTION, []), relative)
        return {
            "id": feature_id, "kind": kind, "title": title, "outcome": outcome,
            "criteria": criteria, "increments": increments,
        }
    if name == "plan":
        if not (title == f"Plan for `{feature_id}`" or title.startswith("Plan: ")):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} title does not match its Feature")
        sections = _sections(lines, relative, fenced_section="Plan")
        if set(sections) != {"Plan"}:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported or missing sections")
        return {"feature_id": feature_id, "plan": _multiline(sections["Plan"], allow_empty=True)}
    if name == "tasks":
        if not (title == f"Tasks for `{feature_id}`" or title.startswith("Tasks: ")):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} title does not match its Feature")
        sections = _sections(lines, relative)
        if set(sections) != {"Tasks"}:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported or missing sections")
        return {"feature_id": feature_id, "tasks": _parse_tasks(sections["Tasks"], relative)}
    if name == "decisions":
        if not (title == f"Decisions for `{feature_id}`" or title.startswith("Decisions: ")):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} title does not match its Feature")
        sections = _sections(lines, relative)
        if set(sections) != {"Decisions"}:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported or missing sections")
        return {"feature_id": feature_id, "decisions": _parse_decisions(sections["Decisions"], relative)}
    raise ContinuityError("INVALID_DOCUMENT", f"unsupported canonical document {name}")


_INCREMENTS_SECTION = "Increments (optional Slices)"
_SECTION_HEADING = re.compile(r"## ([^\r\n]+?)\s*")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def _spec_kind_marker(lines: list[str]) -> tuple[int, str] | None:
    for index, line in enumerate(lines[1:], 1):
        if line.startswith("## "):
            break
        if (match := _SPEC_KIND.fullmatch(line)) is not None:
            return index, match[1]
    return None


def _scan_fence(line: str, fence: str | None, *, increment: bool = False) -> tuple[bool, str | None]:
    """Classify literal lines (including delimiters) and track the next fence state."""
    if fence is None and increment:
        # Older specs can start a fence on the same line as the field label.
        line = line.removeprefix("  Outcome: ")
    match = _FENCE.fullmatch(line)
    if fence is not None:
        if match and match[1].startswith(fence) and not match[2].strip():
            return True, None
        return True, fence
    if match and (match[1].startswith("~") or "`" not in match[2]):
        return True, match[1]
    return False, None


def _spec_definition(feature: ContinuityFeatureDocument) -> dict[str, object]:
    return {
        "kind": feature["kind"],
        "outcome": _definition_prose(feature["outcome"]),
        "increments": {item["id"]: _definition_prose(item["outcome"]) for item in feature["increments"]},
        "criteria": {
            item["id"]: {**item, "description": _definition_prose(item["description"])}
            for item in feature["criteria"]
        },
    }


def _acceptance_definition_digest(
    feature: ContinuityFeatureDocument, tasks: Sequence[ContinuityTaskDocument],
) -> str:
    # Acceptance binds definitions, not display titles, notes, or evidence freshness.
    return semantic_digest("acceptance", {
        "spec": _spec_definition(feature),
        "tasks": {
            task["id"]: {**task, "description": _definition_prose(task["description"])}
            for task in tasks
        },
    })


def _increment_outcome_field(outcome: str) -> str:
    starts_fence, _ = _scan_fence(outcome.partition("\n")[0], None)
    separator = "\n" if starts_fence else " "
    return f"  Outcome:{separator}{outcome}"


def _sections(
    lines: list[str], relative: str, *, fenced_section: str | None = None,
) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    fence: str | None = None
    for line in lines[1:]:
        if current is not None and current == fenced_section:
            literal, fence = _scan_fence(line, fence, increment=current == _INCREMENTS_SECTION)
            if literal or current == "Plan":
                sections[current].append(line)
                continue
        match = _SECTION_HEADING.fullmatch(line)
        if match:
            section = match.group(1)
            if section is None:
                raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has an invalid section")
            current = section
            if section in sections:
                raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has duplicate {current} sections")
            sections[section] = []
        elif current is not None:
            sections[current].append(line)
        elif line.strip() and not line.startswith("<!-- evospec-feature:") and line not in (_FEATURE_LINK, _TASKS_LINKS):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has content outside a supported section")
    if fence is not None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has an unclosed fence in {current}")
    return sections


def _parse_criteria(lines: list[str], relative: str) -> list[dict[str, str]]:
    groups = _bullet_groups(lines, relative, "criterion")
    result: list[dict[str, str]] = []
    for identity, heading, body in groups:
        if not _valid_identity(identity, "C"):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has an invalid criterion ID")
        description: list[str] = [heading]
        kind: str | None = None
        target: str | None = None
        for line in body:
            stripped = line.strip()
            if (marker := re.fullmatch(r"<!-- evospec-check: ([a-z-]+) (.+) -->", stripped)) is not None:
                if kind is not None or target is not None:
                    raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} duplicates a criterion check")
                kind, target = marker[1], _read_comment_value(marker[2], relative)
            elif stripped.startswith("- Check:"):
                if kind is not None:
                    raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} duplicates a criterion check field")
                kind = stripped.removeprefix("- Check:").strip().strip("`")
            elif stripped.startswith("- Target:"):
                if target is not None:
                    raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} duplicates a criterion target")
                target = stripped.removeprefix("- Target:").strip().strip("`")
            elif stripped and not stripped.startswith("- Check:") and not stripped.startswith("- Target:"):
                description.append(stripped)
        if kind is None and target is None:
            kind, target = UNBOUND_CHECK, ""
        elif kind is None or target is None:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} criterion needs both Check and Target fields")
        result.append({
            "id": identity,
            "description": "\n".join(description).strip(),
            "check_kind": kind,
            "check_target": target,
        })
    return result


def _parse_increments(lines: list[str], relative: str) -> list[dict[str, str]]:
    if [
        line.strip() for line in lines if line.strip()
    ] == ["_No increments; Tasks belong directly to this Feature._"]:
        return []
    groups = _bullet_groups(lines, relative, "increment")
    result = []
    for identity, heading, body in groups:
        if not _valid_identity(identity, "S"):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has an invalid increment ID")
        if not heading.startswith("**") or not heading.endswith("**"):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} increment title must be bold")
        outcome = _multiline(body)
        if not outcome.startswith("Outcome:"):
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} increment needs an Outcome field")
        result.append({
            "id": identity, "title": heading[2:-2].strip(),
            "outcome": outcome.removeprefix("Outcome:").strip(),
        })
    return result


_MARKDOWN_IDENTITY = (
    r'(?:(?P<anchor><a name=")|`)(?P<identity>[^"`<>]+)'
    r'(?(anchor)"></a>\s+|`\s+\u2014\s+)(?P<heading>.+?)\s*'
)
_BULLET_IDENTITY = re.compile(r"\s*-\s+" + _MARKDOWN_IDENTITY)
_RECORD_IDENTITY = re.compile(r"### " + _MARKDOWN_IDENTITY)
_TASK_REFERENCE = re.compile(r"- (Increment|Criteria|Depends on):\s*(.*)")


def spec_criterion_anchors(text: str, relative: str) -> set[str]:
    if not text or _DATA_START in text and _DATA_END in text:
        return set()
    body = _without_block(_flow_layout(text, decode=True), _GENERATED_START, _GENERATED_END, relative)
    body = _without_block(body, _NOTES_START, _NOTES_END, relative)
    lines = body.splitlines()
    if (metadata := _spec_kind_marker(lines)) is not None:
        del lines[metadata[0]]
    sections = _sections(lines, relative, fenced_section=_INCREMENTS_SECTION)
    return {
        record["identity"] for line in sections.get("Acceptance criteria", [])
        if (record := _BULLET_IDENTITY.fullmatch(line)) is not None and record["anchor"] is not None
    }


def _bullet_groups(
    lines: list[str], relative: str, kind: str,
) -> list[tuple[str, str, list[str]]]:
    groups: list[tuple[str, str, list[str]]] = []
    fence: str | None = None
    for line in lines:
        literal = False
        if kind == "increment":
            literal, fence = _scan_fence(line, fence, increment=True)
        if not literal and not line.strip():
            if groups:
                groups[-1][2].append("")
            continue
        match = None if literal else _BULLET_IDENTITY.fullmatch(line)
        if match:
            groups.append((match["identity"], match["heading"], []))
        elif groups:
            groups[-1][2].append(line)
        else:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has unsupported {kind} structure")
    if not groups:
        return []
    return groups


def _parse_tasks(lines: list[str], relative: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    section: list[str] = []
    def finish() -> None:
        nonlocal current, section
        if current is None:
            return
        fields: dict[str, str] = {}
        description_lines: list[str] = []
        in_description = False
        for line in section:
            stripped = line.strip()
            if not in_description and stripped in ("<!-- evospec-task-references", "-->"):
                continue
            if stripped in ("- Description:", "<!-- evospec-task-description -->"):
                if in_description:
                    raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} duplicates Task description")
                in_description = True
            elif not in_description and stripped.startswith("- "):
                match = _TASK_REFERENCE.fullmatch(stripped)
                if not match or match.group(1) in fields:
                    raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has an unsupported Task field")
                fields[match.group(1)] = match.group(2)
            elif in_description:
                description_lines.append(line[2:] if line.startswith("  ") else line)
            elif stripped:
                raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has Task prose outside Description")
        if set(fields) != {"Increment", "Criteria", "Depends on"} or not in_description:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} Task needs Increment, Criteria, Depends on and Description")
        increment = _unquote(fields["Increment"])
        criteria = _reference_list(fields["Criteria"])
        dependencies = _reference_list(fields["Depends on"])
        current.update({
            "increment_id": None if increment == "none" else _unquote(increment),
            "criteria_ids": criteria,
            "depends_on": dependencies,
            "description": "\n".join(description_lines).strip(),
        })
        records.append(current)
        current = None
        section = []
    for line in lines:
        match = _RECORD_IDENTITY.fullmatch(line)
        if match:
            finish()
            current = {"id": match["identity"], "title": match["heading"]}
            section = []
        elif current is not None:
            section.append(line)
        elif line.strip():
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has content outside a Task definition")
    finish()
    return records


def _parse_decisions(lines: list[str], relative: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    current_id: str | None = None
    question: str | None = None
    body: list[str] = []
    def finish() -> None:
        nonlocal current_id, question, body
        if current_id is None:
            return
        decision = "\n".join(body).strip()
        if question == CONSTITUTION_QUESTION and relative == PROJECT_DECISIONS_PATH:
            payload = re.fullmatch(r"<!-- evospec-constitution: (.+) -->", decision.split("\n")[-1])
            if payload is not None:
                decision = _read_comment_value(payload[1], relative)
        if not _valid_identity(current_id, "D") or not question or not decision:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} decision is incomplete")
        records.append({"id": current_id, "question": question, "decision": decision})
        current_id, question, body = None, None, []
    for line in lines:
        match = _RECORD_IDENTITY.fullmatch(line)
        if match:
            finish()
            current_id, question = match["identity"], match["heading"]
        elif current_id is not None:
            body.append(line)
        elif line.strip():
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has content outside a decision")
    finish()
    return records


def _validate_feature(value: dict[str, object]) -> None:
    if (
        not isinstance(value["title"], str) or not value["title"].strip()
        or not isinstance(value["outcome"], str) or not value["outcome"].strip()
        or value["kind"] not in ("FEATURE", "CORRECTION")
        or type(value["criteria"]) is not list or not value["criteria"]
        or len(value["criteria"]) > 200
        or type(value["increments"]) is not list or len(value["increments"]) > 100
    ):
        raise ContinuityError("DOCUMENT_DIVERGED", "Feature content is malformed")
    all_ids: set[str] = set()
    for item in value["criteria"]:
        if (
            type(item) is not dict or set(item) != {"id", "description", "check_kind", "check_target"}
            or not _valid_identity(item["id"], "C") or item["id"] in all_ids
            or not isinstance(item["description"], str) or not item["description"].strip()
            or not isinstance(item["check_kind"], str)
            or not isinstance(item["check_target"], str)
            or not (
                (item["check_kind"], item["check_target"]) == (UNBOUND_CHECK, "")
                or continuity_check_descriptor_valid(item["check_kind"], item["check_target"])
            )
        ):
            raise ContinuityError("DOCUMENT_DIVERGED", "Feature criterion is malformed")
        all_ids.add(cast(str, item["id"]))
    for item in value["increments"]:
        if (
            type(item) is not dict or set(item) != {"id", "title", "outcome"}
            or not _valid_identity(item["id"], "S") or item["id"] in all_ids
            or not isinstance(item["title"], str) or not item["title"].strip()
            or not isinstance(item["outcome"], str) or not item["outcome"].strip()
        ):
            raise ContinuityError("DOCUMENT_DIVERGED", "Feature increment is malformed")
        all_ids.add(cast(str, item["id"]))


def _validate_tasks(tasks: list[object], feature: ContinuityFeatureDocument) -> None:
    criteria = {item["id"] for item in feature["criteria"]}
    increments = {item["id"] for item in feature["increments"]}
    ids: set[str] = set()
    for task in tasks:
        if (
            type(task) is not dict
            or set(task) != {"id", "title", "description", "increment_id", "criteria_ids", "depends_on"}
            or not _valid_identity(task["id"], "T") or task["id"] in ids
            or not isinstance(task["title"], str) or not task["title"].strip()
            or not isinstance(task["description"], str)
            or task["increment_id"] is not None and task["increment_id"] not in increments
            or type(task["criteria_ids"]) is not list or not task["criteria_ids"]
            or any(item not in criteria for item in task["criteria_ids"])
            or len(task["criteria_ids"]) != len(set(task["criteria_ids"]))
            or type(task["depends_on"]) is not list
            or any(not isinstance(item, str) or not item.startswith("T-") for item in task["depends_on"])
            or len(task["depends_on"]) != len(set(task["depends_on"]))
        ):
            raise ValueError("invalid Task record")
        ids.add(cast(str, task["id"]))
    by_id = {cast(str, cast(dict[str, object], task)["id"]): cast(dict[str, object], task) for task in tasks}
    dependents: dict[str, list[str]] = {identity: [] for identity in by_id}
    remaining: dict[str, int] = {}
    for identity, task in by_id.items():
        dependencies = cast(list[str], task["depends_on"])
        if any(dependency not in by_id for dependency in dependencies):
            raise ValueError("dangling Task dependency")
        remaining[identity] = len(dependencies)
        for dependency in dependencies:
            dependents[dependency].append(identity)
    ready = [identity for identity, count in remaining.items() if count == 0]
    visited = 0
    while ready:
        identity = ready.pop()
        visited += 1
        for dependent in dependents[identity]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                ready.append(dependent)
    if visited != len(by_id):
        raise ValueError("cyclic Task dependency")
    if len(tasks) > 1000:
        raise ValueError("too many Tasks")


def _parse_legacy_document(content: str, relative: str, feature_id: str) -> dict[str, object]:
    return _read_legacy_document(content, relative, feature_id)


def _read_legacy_document(content: str, relative: str, feature_id: str) -> dict[str, object]:
    start = content.rfind(_DATA_START)
    end = content.rfind(_DATA_END) if start >= 0 else -1
    if start < 0 or end < 0:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has no complete legacy data block")
    block = content[start + len(_DATA_START):end].strip().replace("\r\n", "\n")
    if not block.startswith("```json\n") or not block.endswith("\n```"):
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has a malformed legacy data block")
    try:
        value: object = json.loads(block[len("```json\n"):-len("\n```")])
    except (ValueError, RecursionError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} legacy data cannot be parsed") from error
    if type(value) is not dict or value.get("feature_id", feature_id) != feature_id:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} data belongs to another Feature")
    return cast(dict[str, object], value)


def refresh_task_progress(
    text: str, state: ContinuityStateData, feature_id: str, feature: dict[str, object],
    tasks: Sequence[ContinuityTaskDocument], *, anchors: set[str],
    checked: set[str] | None = None, generated_only: bool = False,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> str:
    marked = markdown_progress(text) if checked is None else checked
    body = _without_block(_flow_layout(text, decode=True), _GENERATED_START, _GENERATED_END, "tasks.md")
    body = _without_block(body, _NOTES_START, _NOTES_END, "tasks.md")
    task_anchors = {
        record["identity"] for line in _sections(body.splitlines(), "tasks.md").get("Tasks", [])
        if (record := _RECORD_IDENTITY.fullmatch(line)) is not None and record["anchor"] is not None
    }
    projected = _replace_generated(text, _generated_checklist(
        state, feature_id, feature, tasks, marked, anchors=anchors, task_anchors=task_anchors,
        legacy=not generated_only and _legacy_checklist(text), artifact_hash=artifact_hash,
    ))
    if len(projected.encode("utf-8")) <= 512 * 1024:
        return projected
    compact = _replace_generated(text, _generated_checklist(
        state, feature_id, feature, tasks, marked, anchors=anchors, task_anchors=task_anchors, compact=True,
        artifact_hash=artifact_hash,
    ))
    if len(compact.encode("utf-8")) <= 512 * 1024:
        return compact
    if generated_only:
        return text
    # Author text and manual marks take precedence when there is no room for derived progress.
    if marked:
        checked_rows = "\n".join(f"- [x] `{identity}`" for identity in sorted(marked))
        marks = min(checked_rows, _manual_progress_marker(marked), key=len)
        minimal = _replace_generated(text, f"{_GENERATED_START}\n{marks}\n{_GENERATED_END}\n")
    else:
        minimal = _without_block(text, _GENERATED_START, _GENERATED_END, "tasks.md")
    lines = minimal.splitlines(keepends=True)
    in_notes = False
    for index, line in enumerate(lines):
        if _NOTES_START in line or in_notes:
            in_notes = _NOTES_END not in line
        elif line.rstrip("\r\n") == _TASKS_LINKS:
            lines[index] = _FEATURE_LINK + line[len(_TASKS_LINKS):]
            break
        elif line.startswith("## Tasks"):
            break
    return "".join(lines)


def _reader_line(line: str, indent: str = "") -> str:
    """Wrap generated prose, keeping links, inline code and long tokens intact."""
    if len(line) <= 80 or "\n" in line:
        return line
    parts = re.split(r"(\x60[^\x60]+\x60|\[[^\]]+\]\([^)]+\))", line)
    if any("\x60" in part for part in parts[::2]):
        return line
    # Keep Markdown spans together without changing their contents.
    sentinel = "\x00"
    if sentinel in line:
        return line
    for index in range(1, len(parts), 2):
        parts[index] = parts[index].replace(" ", sentinel)
    return textwrap.fill(
        "".join(parts), width=80, break_long_words=False, break_on_hyphens=False,
        subsequent_indent=indent, replace_whitespace=False, expand_tabs=False,
    ).replace(sentinel, " ")


_FLOW = "<!-- evospec-flow -->"


def _flow_layout(text: str, *, decode: bool = False) -> str:
    """Fold plain managed paragraphs. Three spaces mark a continuation.

    Never interpret indentation in old files, author notes, progress or code.
    Only opt in when the inverse preserves the entire source.
    """
    if decode and "\r\n" in text and "\r" not in text.replace("\r\n", ""):
        return _flow_layout(text.replace("\r\n", "\n"), decode=True).replace("\n", "\r\n")
    header, sep, body = text.partition("\n")
    prefix = "\n" + _FLOW + "\n"
    if not sep or body.startswith(prefix) != decode:
        return text
    if decode:
        body = body.removeprefix(prefix)
    elif "\r" in body or _FLOW in body:
        return text
    result: list[str] = []
    end = fence = None
    for line in body.splitlines(keepends=True):
        raw = line.removesuffix("\n")
        if end is None:
            if _GENERATED_START in raw:
                end = _GENERATED_END
            elif _NOTES_START in raw:
                end = _NOTES_END
        if end is not None:
            result.append(line)
            if end in raw:
                end = None
            continue
        literal, fence = _scan_fence(raw, fence, increment=True)
        if literal:
            result.append(line)
            continue
        if decode:
            if result and result[-1].strip() and raw.startswith("   ") and not raw.startswith("    "):
                result[-1] = result[-1].removesuffix("\n") + " " + line[3:]
            elif result and raw.startswith("### ") and re.fullmatch(r'<a name="T-[\w-]+"></a>\n', result[-1]):
                result[-1] = "### " + result[-1].rstrip() + " " + line[4:]
            else:
                result.append(line)
            continue
        if len(raw) <= 80 or raw.startswith(("    ", "|", ">", "## ")) or "\t" in raw:
            result.append(line)
            continue
        if raw.startswith("### "):
            line = re.sub(r'^### (<a name="T-[\w-]+"></a>) ', r'\1\n### ', line)
        elif not raw.startswith("#"):
            bullet = re.match(r'^(- <a name="[CS]-[\w-]+"></a>) (.+)$', raw)
            if bullet:
                wrapped = bullet[1] + "\n" + _reader_line("   " + bullet[2], "   ")
            else:
                wrapped = _reader_line(raw, "   ")
            if not re.search(r"\n   (?:[#>|~]|[-+*] |\d+[.)] |<|={2,})", wrapped):
                line = wrapped + line[len(raw):]
        result.append(line)
    updated = "".join(result)
    if decode or updated == body:
        return header + sep + updated
    candidate = header + sep + prefix + updated
    if len(candidate.encode("utf-8")) > 512 * 1024 or _flow_layout(candidate, decode=True) != text:
        return text
    return candidate


def _scenario_label(description: str) -> str:
    first = description.partition("\n")[0]
    title, separator, _ = first.partition(": ")
    if separator and 4 <= len(title) <= 48:
        return _link_label(title)
    if len(first) <= 48:
        return _link_label(first)
    # Never manufacture a partial requirement from the first N characters.
    return ""


def _generated_checklist(
    state: ContinuityStateData, feature_id: str, feature: dict[str, object],
    tasks: Sequence[ContinuityTaskDocument],
    checked: set[str] | None = None,
    *, anchors: set[str], task_anchors: set[str], legacy: bool = False, compact: bool = False,
    artifact_hash: Callable[[str], str | None] | None = None,
) -> str:
    legacy_mandate = state.get("mandate")
    view_state = cast(ContinuityStateView, cast(object, {
        "checks": tuple(state["checks"]),
        "attempts": tuple(state["attempts"]),
        "execution": None if state["execution"] is None else {"task_id": state["execution"]["task_id"]},
        "paused_features": tuple(state["paused_features"]),
        "task_events": tuple(state.get("task_events", ())),
        "review_decisions": tuple(state.get("review_decisions", ())),
        "mandates": tuple(state.get("mandates", {}).values())
        if state.get("mandates") is not None
        else (() if legacy_mandate is None else (legacy_mandate,)),
        "mandate_history": tuple(state.get("mandate_history", ())),
    }))
    criteria = cast(list[ContinuityCriterionDocument], feature["criteria"])
    increments = cast(list[ContinuityIncrementDocument], feature["increments"])
    mandate = state.get("mandates", {}).get(feature_id, state.get("mandate"))
    if mandate is not None and mandate.get("feature_id") != feature_id:
        mandate = None
    view_feature = cast(ContinuityFeatureView, cast(object, {
        "criteria": tuple(criteria),
        "increments": tuple(increments),
        "id": feature_id,
        "outcome": feature["outcome"],
        "outcome_digest": _continuity_digest(feature["outcome"]),
        "cycle": state["features"][feature_id]["cycle"],
        "evidence_cycle_floor": continuity_evidence_cycle_floor(state["reopens"], feature_id),
        "mandate_id": None if mandate is None else mandate["id"],
        "mandate_scope_current": mandate is None or (
            _mandate_scope_matches(mandate, cast(ContinuityFeatureDocument, cast(object, feature)))
            and _mandate_task_scope_matches(mandate, tasks)
        ),
    }))
    view_tasks: tuple[ContinuityTaskView, ...] = tuple(
        {
            "id": item["id"], "title": item["title"],
            "description": item["description"],
            "increment_id": item["increment_id"],
            "criteria_ids": tuple(item["criteria_ids"]),
            "depends_on": tuple(item["depends_on"]),
        }
        for item in tasks
    )
    if artifact_hash is not None and state["features"][feature_id]["status"] == "OPEN":
        view_state["stale_artifact_refs"] = frozenset(
            continuity_stale_artifacts(view_state, view_feature, view_tasks, artifact_hash),
        )
    coverage = continuity_objective_coverage(view_state, view_feature, view_tasks)
    statuses = coverage["task_statuses"]
    lines = [_GENERATED_START]
    if legacy:
        lines.extend(("## Checklist (checkboxes record human progress, not verification or acceptance)", ""))
        for task in view_tasks:
            identity = task["id"]
            lines.append(f"- [{'x' if checked and identity in checked else ' '}] `{identity}` — {statuses[identity]}")
        return "\n".join((*lines, _GENERATED_END, ""))

    acceptance = (
        "Feature acceptance and closure recorded."
        if state["features"][feature_id]["status"] == "CLOSED"
        else "Feature remains open; an acceptance was recorded. See Core status for its validity."
        if any(item["feature_id"] == feature_id and item["cycle"] == state["features"][feature_id]["cycle"]
               for item in state.get("acceptances", ()))
        else "Feature remains open; task reports and checks do not close it."
    )
    completed = sum(status == "COMPLETED" for status in statuses.values())
    reported = sum(status == "REPORTED" for status in statuses.values())
    labels = {item["id"]: f"AC{index:02}" for index, item in enumerate(criteria, 1)}
    links = {identity: f"spec.md#{identity}" if identity in anchors else "spec.md" for identity in labels}
    reopened = {
        item["task_id"]: item["recorded_revision"]
        for item in state.get("task_events", ()) if item["event"] == "REOPENED"
    }
    feature_checks = continuity_current_checks(view_state, view_feature, tasks=view_tasks)
    criterion_rows: list[str] = []
    evidence_rows: list[str] = []
    task_labels = {task["id"]: f"T{number:03}" for number, task in enumerate(tasks, 1)}
    owners: dict[str, list[str]] = {}
    for task in tasks:
        for key in task["criteria_ids"]:
            owners.setdefault(key, []).append(task["id"])
    # A shared criterion can have an earlier approval on a different Task.
    # Only inspect those links when the history contains unattributed approvals.
    unlinked_tasks = {
        row["task_id"] for row in state.get("review_decisions", ())
        if row["feature_id"] == feature_id and row["decision"] == "ACCEPTED" and not _review_is_observed(row)
    } if state["features"][feature_id]["status"] == "OPEN" else set()
    confirmations: set[tuple[str, str]] = set()
    for owner in unlinked_tasks & task_labels.keys():
        for key, evidence in continuity_current_checks(
            view_state, view_feature, tasks=view_tasks, task_id=owner,
        ).items():
            prior = _review_decision_current(view_state, view_feature, key, evidence)
            if prior and prior["decision"] == "ACCEPTED" and not _review_is_observed(prior):
                confirmations.add((owner, key))
    pending_confirmation = {key for _, key in confirmations}
    satisfied = awaiting_review = 0
    for criterion in criteria:
        identity = criterion["id"]
        check = feature_checks.get(identity, {})
        task_id = check.get("task_id")
        revision = check.get("recorded_revision")
        if isinstance(task_id, str) and type(revision) is int and revision <= reopened.get(task_id, 0):
            check = {}
        review = _review_decision_current(view_state, view_feature, identity, check)
        verdict = None if review is None else review["decision"]
        if identity in pending_confirmation and verdict == "ACCEPTED":
            verdict = None
        done = check.get("passed") is True or verdict == "ACCEPTED"
        satisfied += done
        detail = "Confirm earlier approval" if identity in pending_confirmation else _criterion_progress(check, verdict)
        awaiting_review += check.get("status") == "REPORTED" and verdict is None
        if not compact:
            label = _scenario_label(criterion["description"])
            if label:
                summary = f"{label} — {detail}"
            else:
                related = ", ".join(
                    f"[{task_labels[key]}]" if key in task_anchors else task_labels[key]
                    for key in owners.get(identity, ())
                )
                summary = f"{detail} · {related}" if related else detail
            criterion_rows.append(_reader_line(
                f"- [{'x' if done else ' '}] [{labels[identity]}] {summary}", "  ",
            ))
            if check and check.get("method") != "review":
                evidence_rows.append(_reader_line(
                    f"- {labels[identity]} — {detail}{_check_summary(check)}.", "  ",
                ))
    lines.extend((
        '<a name="evospec-progress"></a>', "", "## Progress", "",
        f"- {completed} of {len(tasks)} tasks complete; {reported} reported but not complete.",
        f"- {satisfied} of {len(criteria)} criteria verified or review accepted.",
        f"- {awaiting_review} awaiting review · {len(criteria) - satisfied - awaiting_review} need evidence or follow-up.",
        "", acceptance, "", "Snapshot from the last Task publication. Checkmarks are display only.", "",
    ))
    if awaiting_review:
        lines.extend(("Next: use /evospec.review to inspect each pending report.", ""))
    if compact:
        lines.append("See Core status for pending evidence and task details.")
        if checked:
            lines.append(_manual_progress_marker(checked))
    else:
        if not tasks:
            lines.append("No tasks yet.")
        references = [f"[{label}]: #{key}" for key, label in task_labels.items() if key in task_anchors]
        references.extend(f"[{label}]: {links[key]}" for key, label in labels.items())
        attempts = {item["task_id"]: item for item in state["attempts"]}
        latest_events = {item["task_id"]: item for item in state.get("task_events", ())}
        groups: dict[str | None, list[ContinuityTaskView]] = {}
        for task in view_tasks:
            groups.setdefault(task["increment_id"], []).append(task)
        for group_id, group_title in [
            *((item["id"], f"US{number:02} {item['title']}") for number, item in enumerate(increments, 1)),
            (None, "Feature work"),
        ]:
            group = groups.get(group_id, ())
            if not group:
                continue
            if increments:
                lines.extend((f"### {group_title}", ""))
            for task in group:
                identity = task["id"]
                status = statuses[identity]
                label = {
                    "COMPLETED": "Complete",
                    "REPORTED": "Reported",
                    "OUTCOME_UNKNOWN": "Execution outcome not yet recorded",
                    "BLOCKED": "Blocked",
                    "CANCELED": "Canceled",
                    "READY": "Ready",
                }[status]
                if status == "READY" and not coverage["task_eligibility"][identity]:
                    waiting = [dep for dep in task["depends_on"] if not coverage["task_implemented"][dep]]
                    label = "Waiting for " + ", ".join(
                        task_labels[dep] for dep in waiting
                    ) if waiting else "Not eligible to start"
                code = task_labels[identity]
                ref = f"[{code}]" if identity in task_anchors else code
                lines.append(_reader_line(
                    f"- [{'x' if status == 'COMPLETED' else ' '}] {ref} {_link_label(task['title'])} — {label}.", "  ",
                ))
                links_to = ", ".join(f"[{labels[key]}]" for key in task["criteria_ids"])
                requires = ", ".join(task_labels[key] for key in task["depends_on"])
                if requires:
                    links_to += f" | Requires {requires}"
                if links_to:
                    lines.append(_reader_line(f"  - Covers {links_to}", "    "))
                if status == "BLOCKED":
                    event = latest_events.get(identity)
                    attempt = attempts.get(identity)
                    if event is not None and event["event"] == "BLOCKED" and event["reason"]:
                        lines.append("  - Blocker recorded. Read Core status before resuming.")
                    elif attempt is not None and attempt.get("result_status") == "BLOCKED":
                        lines.append(f"  - Attempt {attempt['attempt']} reported a blocker. Read Core status before resuming.")
                    else:
                        lines.append("  - No blocker details available here. Read Core status before resuming.")
                if status in ("REPORTED", "COMPLETED"):
                    checks = coverage["reported_task_checks"].get(identity)
                    if checks is None:
                        checks = continuity_current_checks(view_state, view_feature, tasks=view_tasks, task_id=identity)
                    pending = set(continuity_pending_verifications(
                        view_state, view_feature, view_tasks, task, _current_checks=checks,
                    ))
                    outstanding = 0
                    for criterion_id in task["criteria_ids"]:
                        check = checks.get(criterion_id)
                        review = (
                            None if check is None or criterion_id in pending
                            else _review_decision_current(view_state, view_feature, criterion_id, check)
                        )
                        verdict = None if review is None else review["decision"]
                        if check and criterion_id not in pending and check.get("method") == "review":
                            # Reports may include credentials or terminal output. Publish only
                            # the outcome and the Task it belongs to, never the private payload.
                            outcome = {
                                "ACCEPTED": "Review accepted",
                                "REJECTED": "Review rejected. Check the requested changes.",
                            }.get(verdict or "", "Review pending. Inspect the reported result.")
                            if (identity, criterion_id) in confirmations:
                                outcome = "Confirm earlier approval in /evospec.review."
                            evidence_rows.append(f"- [{labels[criterion_id]}] · {ref} — {outcome}")
                        if status == "COMPLETED" or (
                            criterion_id not in pending and (check and check.get("passed") or verdict == "ACCEPTED")
                        ):
                            continue
                        outstanding += 1
                        if outstanding <= _TASK_EVIDENCE_PREVIEW:
                            detail = _criterion_progress(
                                {} if check is None or criterion_id in pending and check.get("status") != "STALE" else check,
                                verdict,
                            )
                            lines.append(f"  - {detail}: [{labels[criterion_id]}]")
                    if outstanding > _TASK_EVIDENCE_PREVIEW:
                        lines.append(f"  - {outstanding - _TASK_EVIDENCE_PREVIEW} more need verification or review.")
            lines.append("")
        if criterion_rows:
            lines.extend(("### Acceptance", "", *criterion_rows, ""))
        if evidence_rows:
            lines.extend(("### Verification evidence", "", *evidence_rows, ""))
        lines.extend(("Use /evospec.review for full reports and remaining decisions.", "", *references))
        if checked:
            lines.extend(("", "Previously marked by hand (not evidence):"))
            lines.extend(
                f"- {task_labels[identity]} <!-- evospec-manual-progress: {identity} -->"
                for identity in task_labels if identity in checked
            )
            if retired_marks := checked.difference(task_labels):
                lines.append(_manual_progress_marker(retired_marks))
    lines.extend((_GENERATED_END, ""))
    return "\n".join(lines)


def _criterion_progress(check: dict[str, object], verdict: str | None) -> str:
    if verdict == "ACCEPTED":
        return "Review accepted"
    if verdict == "REJECTED":
        return "Review rejected"
    if check.get("stale_reason") == "artifact_missing_or_changed":
        return "Artifact missing or changed; verify again"
    return {"VERIFIED": "Verified", "FAILED": "Check failed", "REPORTED": "Review pending"}.get(
        str(check.get("status")), "Evidence pending",
    )


def _check_summary(check: dict[str, object]) -> str:
    method = check.get("method")
    target = check.get("descriptor")
    if method == "artifact-present":
        present = check.get("artifact_present")
        outcome = (
            "prior artifact receipt" if check.get("status") == "STALE"
            else "artifact found" if present is True else "artifact missing" if present is False else "artifact check"
        )
    elif method in ("python-unittest", "node-test", "observed-shell"):
        name = (
            "host-observed shell" if check.get("source") == "OPENCODE_SHELL_OBSERVED"
            else f"{method} (caller-reported)"
        )
        code = check.get("exit_code")
        outcome = f"{name}, exit {code}" if type(code) is int else name
    else:
        return ""
    # Descriptive targets, reports, and shell output have no public-safe projection.
    if (
        method not in ("observed-shell", "review") and isinstance(target, str)
        and continuity_check_descriptor_valid(method, target)
        and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*", target)
        and len(target) <= 80
        and re.search(r"(?i)(?:secret|token|credential|password|private|\.env\b|\.pem\b|\.key\b)", target) is None
    ):
        outcome += f" (`{target}`)"
    return f" — {outcome}"


def _task_definition(task: ContinuityTaskDocument) -> str:
    increment = task["increment_id"] or "none"
    criteria = ", ".join(f"`{item}`" for item in task["criteria_ids"])
    dependencies = ", ".join(f"`{item}`" for item in task["depends_on"]) or "none"
    description = task["description"]
    indented = "\n".join("  " + line if line else "" for line in description.splitlines())
    return (
        f"### {_anchor(task['id'])} {task['title']}\n"
        "<!-- evospec-task-references\n"
        f"- Increment: `{increment}`\n"
        f"- Criteria: {criteria}\n"
        f"- Depends on: {dependencies}\n"
        "-->\n"
        f"<!-- evospec-task-description -->\n{indented}\n"
    )


def _append_task_definitions(original: str, tasks: list[ContinuityTaskDocument]) -> str:
    if not tasks:
        return original
    rendered = "\n".join(_task_definition(task) for task in tasks)
    marker = _GENERATED_START
    if marker in original and original.index(marker) > original.find("## Tasks"):
        before, after = original.split(marker, 1)
        before = before.rstrip("\r\n") + "\n\n" + rendered.rstrip() + "\n\n"
        return before + marker + after
    notes = original.find(_NOTES_START)
    position = notes if notes >= 0 else len(original)
    return original[:position].rstrip("\r\n") + "\n\n" + rendered + "\n" + original[position:]


def _decision_markdown(identity: str, question: str, decision: str, *, version: int | None = None) -> str:
    body = decision
    if version is not None:
        history = read_constitution_decision({"id": identity, "question": question, "decision": decision})
        body = f"Version {version}. {_CONSTITUTION_HISTORY_LINK}\n\n{_constitution_history(history)}"
    return f"### {_anchor(identity)} {question}\n\n{body}\n"


def _append_decisions(
    original: str, decisions: list[dict[str, object]], *, project: bool = False,
) -> str:
    if not decisions:
        return original
    version = sum(
        item["question"] == CONSTITUTION_QUESTION
        for item in read_project_decisions(original.encode("utf-8"))
    ) if project else 0
    records: list[str] = []
    for item in decisions:
        constitution = project and item["question"] == CONSTITUTION_QUESTION
        if constitution:
            version += 1
        records.append(_decision_markdown(
            cast(str, item["id"]), cast(str, item["question"]), cast(str, item["decision"]),
            version=version if constitution else None,
        ))
    rendered = "\n".join(records)
    if project:
        _, project_notes = _project_decision_layout(original)
        notes = -1 if project_notes is None else project_notes[0]
    else:
        notes = original.find(_NOTES_START)
    position = notes if notes >= 0 else len(original)
    return original[:position].rstrip("\r\n") + "\n\n" + rendered + "\n" + original[position:]


def _progress_first(text: str) -> str:
    """Move only the managed block on explicit refresh, keeping authored bytes in order."""
    start = text.index(_GENERATED_START)
    end = text.index(_GENERATED_END) + len(_GENERATED_END)
    if start < text.find("## Tasks"):
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    position = text.index("\n") + 1
    return text[:position] + newline + text[start:end] + newline + text[position:start] + text[end:]


def _replace_generated(text: str, generated: str) -> str:
    start_count, end_count = text.count(_GENERATED_START), text.count(_GENERATED_END)
    if start_count != end_count or start_count > 1:
        raise ContinuityError("DOCUMENT_DIVERGED", "tasks.md has invalid generated checklist markers")
    if start_count:
        start = text.index(_GENERATED_START)
        end = text.index(_GENERATED_END) + len(_GENERATED_END)
        newline = "\r\n" if "\r\n" in text else "\n"
        rendered = generated.rstrip("\n").replace("\n", newline)
        return text[:start] + rendered + text[end:]
    notes = text.find(_NOTES_START)
    position = notes if notes >= 0 else len(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    rendered = generated.replace("\n", newline)
    return (
        text[:position].rstrip("\r\n") + newline + newline
        + rendered + newline + text[position:]
    )


def _generated_content(text: str) -> str | None:
    if text.count(_GENERATED_START) != 1 or text.count(_GENERATED_END) != 1:
        return None
    start = text.index(_GENERATED_START)
    end = text.index(_GENERATED_END) + len(_GENERATED_END)
    return text[start:end].replace("\r\n", "\n").rstrip("\n") + "\n"


def markdown_progress(text: str) -> set[str]:
    checklist = _generated_content(text) or ""
    legacy = "checkboxes do not record progress" in checklist
    return {
        identity
        for group in re.findall(r"<!-- evospec-manual-progress: ([^\r\n]+) -->", checklist)
        for identity in group.split()
    } | {
        identity for identity, status in re.findall(r"(?m)^- \[[xX]\] `([^`]+)`(?: — ([A-Z_]+))?$", checklist)
        if not legacy or status != "COMPLETED"
    }


def _manual_progress_marker(marked: set[str]) -> str:
    return f"<!-- evospec-manual-progress: {' '.join(sorted(marked))} -->"


def _legacy_checklist(text: str) -> bool:
    return "## Checklist" in (_generated_content(text) or "")


def _link_label(value: str) -> str:
    return re.sub(r"([\\\[\]<>])", r"\\\1", value)


def _preserve_notes(original: str, rendered: str) -> str:
    if original.count(_NOTES_START) != 1 or original.count(_NOTES_END) != 1:
        return rendered
    start = original.index(_NOTES_START)
    end = original.index(_NOTES_END) + len(_NOTES_END)
    notes = original[start:end]
    if rendered.count(_NOTES_START) == 1 and rendered.count(_NOTES_END) == 1:
        new_start = rendered.index(_NOTES_START)
        new_end = rendered.index(_NOTES_END) + len(_NOTES_END)
        return rendered[:new_start] + notes + rendered[new_end:]
    return rendered


def _preserve_spec_text(
    original: str, feature: dict[str, object], relative: str, feature_id: str,
) -> str | None:
    old = _parse_markdown_document(original, relative, feature_id, "spec")
    if old == feature:
        return original
    previous = cast(list[ContinuityIncrementDocument], old["increments"])
    updated = cast(list[ContinuityIncrementDocument], feature["increments"])
    titles = {item["id"]: item["title"].strip() for item in updated}
    new = {**feature, "increments": [{**item, "title": titles[item["id"]]} for item in updated]}
    if {**old, "increments": [
        {**item, "title": titles.get(item["id"], item["title"])} for item in previous
    ]} != new:
        return None
    renamed = {item["id"]: titles[item["id"]] for item in previous if item["title"] != titles[item["id"]]}
    rewritten = _rewrite_records(original, {}, name="spec", increment_titles=renamed)
    if _parse_markdown_document(rewritten, relative, feature_id, "spec") != new:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} could not preserve the requested Increment title edit")
    return rewritten


def _relative(state: ContinuityStateData, feature_id: str, name: str) -> str:
    if name not in _DOCUMENT_NAMES or feature_id not in state["features"]:
        raise ContinuityError("INVALID_DOCUMENT", "unknown Feature document")
    return f"specs/{state['features'][feature_id]['directory']}/{name}.md"


def _read_optional(root: Path, relative: str) -> str | None:
    safe_document_path(root, relative)
    path = root / Path(relative)
    if not path.exists():
        return None
    try:
        data = path.read_bytes()
        if len(data) > 512 * 1024:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} exceeds the document size bound")
        return data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} cannot be read as UTF-8") from error


def _without_block(text: str, start_marker: str, end_marker: str, relative: str) -> str:
    starts, ends = text.count(start_marker), text.count(end_marker)
    if starts != ends or starts > 1:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has invalid {start_marker} markers")
    if not starts:
        return text
    start = text.index(start_marker)
    close = text.find(end_marker, start + len(start_marker))
    if close < 0:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} has reversed markers")
    end = close + len(end_marker)
    return text[:start] + text[end:]


def _single_value(lines: list[str], name: str, relative: str) -> str:
    nonempty = [line.strip() for line in lines if line.strip()]
    if len(nonempty) != 1 or not nonempty[0].startswith("- " + name + ":"):
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} needs one {name} field")
    return nonempty[0].split(":", 1)[1].strip()


def _multiline(lines: list[str], *, allow_empty: bool = False) -> str:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    value = "\n".join(lines[start:end])
    return value if allow_empty else value.strip()


def _reference_list(value: str) -> list[str]:
    if _unquote(value) == "none":
        return []
    parts = [part.strip() for part in value.split(",")]
    result = [_unquote(part) for part in parts]
    if not result or any(not item for item in result):
        raise ValueError("invalid identity reference list")
    return result


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value.startswith("`") and value.endswith("`") else value


def _valid_identity(value: object, prefix: str) -> bool:
    return isinstance(value, str) and value.startswith(prefix + "-") and (
        _ID.fullmatch(value) is not None or _ALIAS.fullmatch(value) is not None
    )


def _plain(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ContinuityError("DOCUMENT_DIVERGED", "document shape is invalid")
    return dict(value)


def _plain_records(values: list[object]) -> list[dict[str, object]]:
    return [_plain(value) for value in values]
