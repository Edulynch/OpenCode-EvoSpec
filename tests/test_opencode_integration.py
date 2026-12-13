from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import Literal
from unittest.mock import patch

from evospec import opencode_integration as writer
from evospec.opencode_integration import (
    COMMANDS,
    IMPLEMENTATION_GUIDE,
    MANIFEST,
    PLUGIN,
    SKILL,
    IntegrationRegistry,
    IntegrationResult,
    OpenCodeIntegrationProvider,
    _resource_bytes,
    _resources,
    check_indexed_project,
    integrate,
    project_directory_id,
    record_integration_project,
)
from evospec.persistence import (
    ContinuityPersistence,
    FileOperations,
    IntegrationRegistryError,
    integration_registry_path,
    load_integration_index,
)
from tests._tempdir import TemporaryDirectory, private_fixture_home


def _consumer_venv(environment: Path, *, copy_executable: bool = False) -> None:
    _ = subprocess.run(
        (sys.executable, "-I", "-B", "-m", "venv", "--without-pip",
         *(("--copies",) if copy_executable else ()), str(environment)),
        cwd=environment.parent, check=True, timeout=45,
    )
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = Path(subprocess.check_output(
        (str(python), "-I", "-B", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"),
        cwd=environment.parent, text=True, timeout=30,
    ).strip())
    if not site.resolve(strict=True).is_relative_to(environment.resolve(strict=True)):
        raise AssertionError("expected a confined consumer site-packages")
    _ = (site / "consumer_fixture_dependency.py").write_text('PROFILE_NAME = "Ari"\n', encoding="utf-8")


class OpenCodeIntegrationTests(unittest.TestCase):
    @property
    def provider(self) -> OpenCodeIntegrationProvider:
        return OpenCodeIntegrationProvider()

    @property
    def registry(self) -> IntegrationRegistry:
        return IntegrationRegistry((self.provider,))

    def test_packaged_resources_are_composed_only_plugin_commands_and_skill(self) -> None:
        resources = _resources()
        expected_commands = (
            "evospec.constitution.md", "evospec.adopt.md",
            "evospec.specify.md", "evospec.clarify.md", "evospec.plan.md", "evospec.review.md",
            "evospec.implement.md", "evospec.converge.md",
            "evospec.list.md", "evospec.status.md", "evospec.use.md", "evospec.change.md", "evospec.resume.md",
        )
        self.assertEqual(COMMANDS, expected_commands)
        self.assertEqual(set(resources), {
            PLUGIN, SKILL, IMPLEMENTATION_GUIDE,
            *(f".opencode/commands/{name}" for name in COMMANDS),
        })
        plugin = resources[PLUGIN]
        native_commands = ("complete",)
        self.assertEqual(len(COMMANDS) + len(native_commands), 14)
        for name in native_commands:
            self.assertNotIn(f".opencode/commands/evospec.{name}.md", resources)
            self.assertIn(f'name: "evospec.{name}"', plugin)
        self.assertNotIn('name: "evospec.constitution"', plugin)
        self.assertIn("Context: $ARGUMENTS", resources[".opencode/commands/evospec.constitution.md"])
        self.assertIn('windowsHide: globalThis.process.platform === "win32"', plugin)
        self.assertIn('action: "continuity"', plugin)
        self.assertIn('"evospec_continuity"', plugin)
        self.assertIn('"clarify"', plugin)
        self.assertIn('"constitution"', plugin)
        self.assertIn('"status"', plugin)
        self.assertIn('"resume", "reopen", "upgrade_markdown"', plugin)
        self.assertNotIn("retire_ids: stringArray", plugin)
        self.assertNotIn("reopen_feature_id: string", plugin)
        self.assertIn("additionalProperties: false", plugin)
        self.assertNotIn("__EVOSPEC_", plugin)
        for retired in (
            "evospec_context", "evospec_start", "evospec_request_scoped_objective",
            "evospec_continuation", "evospec_accepted_task_progress",
            "evospec_criterion_test", "PERSONAL_TASKS_WEB", "request_scoped_objective",
            "LEGACY.md", "continuation.mjs", "CLI_COMMAND",
        ):
            self.assertNotIn(retired, plugin)
        self.assertTrue(all("opencode-v2" in resources[f".opencode/commands/{name}"] for name in COMMANDS))
        self.assertIn("opencode-v2", resources[SKILL])
        self.assertNotIn("LEGACY.md", resources[SKILL])
        self.assertNotIn("evospec_context", resources[SKILL])
        implementation = " ".join(resources[IMPLEMENTATION_GUIDE].split())
        self.assertIn('Ordinary compact status omits decision records.', implementation)
        self.assertIn('with read-only `status` and `data: { decision_view: "current" }`', implementation)
        self.assertIn('Follow `decision_next_offset` with the same session and `expected_revision`', implementation)
        self.assertIn("[Projection reuse and stops](SKILL.md#projection-reuse-and-stops)", implementation)
        self.assertIn("Keep a bounded correction covered by the current Task in that Task's existing", implementation)
        self.assertIn("<summary>Optional example:", implementation)
        implementation_folded = implementation.casefold()
        self.assertIn("`/evospec.implement --all` is retained only as a compatibility spelling", implementation_folded)
        self.assertIn("a natural-language task or increment target narrows", implementation_folded)
        self.assertIn("do not introduce or suggest other selector flags", implementation_folded)
        self.assertIn("every explicitly selected increment must already have an admitted task", implementation_folded)
        self.assertIn("use the existing `tasks` operation to plan and add a task under that exact increment", implementation_folded)
        self.assertIn("the compatibility `--all` spelling never widens or replaces a current partial mandate", implementation_folded)
        self.assertIn("Empty `status`, `tasks`, and `use` calls are read-only", implementation)
        self.assertIn("Never choose the newest", implementation)
        self.assertIn("same current authority and bounds", implementation)
        self.assertIn("clear request to handle an exact priority first", implementation_folded)
        self.assertIn("setting `replace_mandate_id`", implementation_folded)
        self.assertIn("target-only request stays narrowed", implementation_folded)
        self.assertIn("same Feature cycle and linked definitions", implementation)
        self.assertNotIn("LEGACY.md", implementation)
        self.assertIn("STE-inspired", implementation)
        constitution = " ".join(resources[".opencode/commands/evospec.constitution.md"].split())
        status = " ".join(resources[".opencode/commands/evospec.status.md"].split())
        skill = " ".join(resources[SKILL].split())
        self.assertIn("With no context, consult only", constitution)
        self.assertIn("a clear purpose alone is enough to create v1 through the existing permission gate", constitution)
        self.assertIn('`principles: ["aplicación de ventas"]`', implementation)
        self.assertIn("without questions, a separate user-facing proposal, or a second request", implementation)
        self.assertIn("whether Casio or Cassio is the intended brand", implementation)
        self.assertIn("Choose routine implementation details within the agreed outcome and constraints", implementation)
        self.assertIn("Call `status` read-only", status)
        self.assertIn("user's language and one icon-first heading", skill)
        self.assertIn("actual named Increments or Slices only if present", skill)
        self.assertIn("omit unsupported counts", skill)
        self.assertIn(
            "| Provenance | Recorded source and context of a claim, Decision, or Evidence. "
            "Provenance alone does not authenticate identity or establish approval. |",
            implementation,
        )

    def test_context_hook_registers_only_composed_protocol_and_routes_continuity(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            installed_result = integrate(root, dry_run=False, remove=False)
            self.assertFalse(installed_result.conflicts)
            resources = _resources()
            self.assertTrue(set(resources).issubset(installed_result.changed))
            installed = {path: (root / path).read_text(encoding="utf-8") for path in resources}
            self.assertEqual(installed, resources)

            runner = root / "composed-hook.ts"
            runner.write_text(
                '''import plugin from "./.opencode/plugins/evospec/index.ts"

const hooks = new Map(), definitions = [], requests = [], pending = []
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const runtime = {
  tool: {
    transform: async (fn) => fn({ add: (tool) => definitions.push(tool) }),
    list: async () => definitions.map((tool) => ({ id: tool.name })),
  },
  session: {
    get: async ({ sessionID }) => ({ location: { directory: process.cwd() }, sessionID }),
    hook: async (name, handler) => hooks.set(name, handler),
  },
  permission: { assert: async () => { throw new Error("read-only status does not request permission") } },
}
await plugin.setup(runtime)
assert(definitions.length === 1 && definitions[0].name === "evospec_continuity",
  "the Composed protocol is the only registered tool")
assert(definitions[0].options?.codemode === false,
  "continuity requires direct native tool attribution rather than Code Mode wrapping")
const operations = definitions[0].input.properties.operation.enum
assert(operations.includes("status") && operations.includes("clarify"),
  "Composed status and clarify remain available")
assert(!operations.some((item) => ["init", "start", "continue", "context"].includes(item)),
  "no State operation is admitted")
const event = { system: ["host text"] }
await hooks.get("context")(event)
assert(event.system[0] === "host text" && event.system.length === 2,
  "the generic context hook preserves host text and appends one block")
assert(event.system[1].text.includes("evospec_continuity` projection")
  && event.system[1].text.includes("exact `CONTINUITY_NOT_INITIALIZED` result")
  && event.system[1].text.includes("revision zero")
   && event.system[1].text.includes("ordinary host write permission")
  && !event.system[1].text.includes("evospec_context"),
  "context guidance routes only through Composed continuity")
Object.defineProperty(Bun, "spawn", { value(command, options) {
  assert(options.cwd !== process.cwd()
    && command.slice(1, 5).join(" ") === "-I -S -B -c"
    && command[command.indexOf("--root") + 1] === process.cwd(),
  "the isolated protocol targets the session root without using it as cwd")
  pending.push(options.stdin.text().then((text) => requests.push(JSON.parse(text))))
  return { stdout: new Blob([JSON.stringify({ continuity: { mode: "COMPOSED", revision: 4 } })]).stream(),
    stderr: new Blob([""]).stream(), exited: Promise.resolve(0) }
} })
const result = JSON.parse((await definitions[0].execute({ operation: "status" }, {
  sessionID: "ses-composed", signal: new AbortController().signal,
})).content)
await Promise.all(pending)
assert(result.continuity.revision === 4, "the tool returns the canonical Composed response")
assert(JSON.stringify(requests) === JSON.stringify([{
  action: "continuity", operation: "status", expected_revision: null,
  session_id: "ses-composed", data: {},
}]), "standalone evospec-agent receives the stable continuity envelope")
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_scoped_clarify_binds_a_fresh_host_message_through_the_real_core(self) -> None:
        with TemporaryDirectory(prefix="evospec-ac5-adapter-") as temporary:
            root = Path(temporary)
            (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "scoped-clarify.ts"
            runner.write_text(
                '''import assert from "node:assert/strict"
import { createHash } from "node:crypto"
import plugin from "./plugin.ts"

const definitions = [], permissions = []
const root = process.cwd()
let directory = root, transcript = [], duringPermission = null
const runtime = {
  tool: {
    transform: async (fn) => fn({ add: (tool) => definitions.push(tool) }),
    list: async () => definitions.map((tool) => ({ id: tool.name })),
  },
  session: {
    get: async () => ({ location: { directory } }),
    hook: async () => {},
    context: async ({ sessionID }) => sessionID === "ses_first" ? transcript : [],
  },
  permission: { assert: async (request) => {
    permissions.push(request)
    await duringPermission?.()
  } },
}
await plugin.setup(runtime)
const tool = definitions[0]
const request = (operation, revision, data) => ({ operation, expected_revision: revision, data })
const invocationContext = (sessionID = "ses_first") => ({
  sessionID, agent: "build", messageID: "msg_invocation", id: "call_write", signal: new AbortController().signal,
})
const invoke = async (operation, revision, data, sessionID) =>
  (await tool.execute(request(operation, revision, data), invocationContext(sessionID))).content
const assistant = (id, call, input, text) => ({
  type: "assistant", id, content: [{
    type: "tool", name: tool.name, id: call, state: text === undefined
      ? { status: "running", input }
      : { status: "completed", input, content: [{ type: "text", text }] },
  }],
})
const chat = (id, text) => ({ type: "assistant", id, content: [{ type: "text", text }] })
const issue = async (label, revision, data) => {
  const args = request("clarify", revision, data)
  const messageID = "msg_" + label, id = "call_" + label
  transcript = [assistant(messageID, id, args)]
  const text = (await tool.execute(args, { ...invocationContext(), messageID, id })).content
  const { decision_proposal, decision_presentation } = JSON.parse(text).continuity
  return [assistant(messageID, id, args, text), decision_proposal, chat("show_" + label, decision_presentation)]
}
const initial = JSON.parse(await invoke("specify", 0, {
  title: "Scoped decisions fixture", outcome: "界".repeat(2100),
  criteria: [{ description: "界".repeat(675), check_kind: "artifact-present", check_target: "receipt.txt" }],
  tasks: [{ title: "Produce receipt" }],
})).continuity
const proposal = {
  decision_phase: "propose", decision_scope: "PROJECT",
  question: "Which policy applies?", decision: "Use café policy across this project",
}
const record = { ...proposal, decision_phase: "record" }
const state = Bun.file(".evospec/continuity.json")
const before = await state.text()
const [proposalMessage, { binding }, presentation] = await issue(
  "proposal", initial.revision, proposal,
)
assert.match(binding, /^[0-9a-f]{64}$/)
assert.ok(!presentation.content[0].text.includes(binding))
assert.equal(permissions.length, 1, "proposal does not request write permission")
assert.equal(await state.text(), before, "proposal does not change Core state")

const proposalText = proposalMessage.content[0].state.content[0].text
const approval = "I agree"
const user = { type: "user", id: "msg_agreement", text: approval }
const recordCall = (revision, data) => assistant("msg_invocation", "call_write", request("clarify", revision, data))
const invocation = recordCall(initial.revision, record)
const valid = [proposalMessage, presentation, user, invocation]
const block = presentation.content[0].text
for (const [caseIndex, history] of [
  [proposalMessage, invocation],
  [user, proposalMessage, invocation],
  [proposalMessage, { ...user, type: "synthetic" }, invocation],
  [proposalMessage, { ...user, text: "yes" }, invocation],
  [proposalMessage, presentation, { ...user, text: binding }, invocation],
  [proposalMessage, presentation, { ...user, text: "Yes, but change the terms." }, invocation],
  [proposalMessage, { ...user, files: [{}] }, invocation],
  [proposalMessage, presentation, { ...user, skills: [{}] }, invocation],
  [{ ...proposalMessage, content: [{ type: "text", text: proposalText }] }, user, invocation],
  [proposalMessage, user, { ...invocation, id: "msg_earlier_attempt" }, invocation],
  [proposalMessage, presentation, user, { ...user }, invocation],
  [proposalMessage, presentation, user, { ...invocation }, invocation],
  [proposalMessage, presentation, user, { ...invocation, content: [...invocation.content, ...invocation.content] }],
  [proposalMessage, presentation, user, { type: "location-switched" }, invocation],
  [...valid, { type: "compaction" }],
  [proposalMessage, presentation, user, { ...user, id: "msg_new", text: "reject" }, invocation],
  [proposalMessage, { type: "assistant", id: "msg_incomplete", content: [{
    type: "tool", name: tool.name, id: "call_incomplete", state: { status: "pending" },
  }] }, presentation, user, invocation],
  [{ ...proposalMessage, content: [...proposalMessage.content, ...proposalMessage.content] }, presentation, user, invocation],
  [{ ...proposalMessage }, ...valid],
  [assistant("msg_proposal", "call_proposal", request("clarify", initial.revision, proposal),
    proposalText + " "), presentation, user, invocation],
].entries()) {
  transcript = history
  await assert.rejects(invoke("clarify", initial.revision, record), /DECISION_AGREEMENT_REQUIRED/,
    `transcript case ${caseIndex}`)
}
for (const history of [
  [proposalMessage, user, invocation],
  [presentation, proposalMessage, user, invocation],
  [proposalMessage, user, presentation, invocation],
  [proposalMessage, chat("split_terms", block.slice(0, 10)),
    chat("split_decision", block.slice(10)), user, invocation],
  [proposalMessage, presentation, chat("conflicting", "Use a different policy."), user, invocation],
  [proposalMessage, { ...presentation, content: [{ type: "reasoning", text: block }] }, user, invocation],
  [...valid, { ...presentation, content: [] }],
]) {
  transcript = history
  await assert.rejects(invoke("clarify", initial.revision, record), /exact proposal was not attributable/)
}
for (const history of [
  [proposalMessage, presentation, user, chat(user.id, "Later duplicate"), invocation],
  [...valid, chat(user.id, "Later duplicate after call")],
]) {
  transcript = history
  await assert.rejects(invoke("clarify", initial.revision, record), /no attributable user/)
}
for (const text of [
  ...["\\v", "\\f", "\\u00a0"].map((suffix) => approval + suffix),
  approval + "\\n" + approval, "I might agree", "CONFIRM " + "0".repeat(20),
]) {
  transcript = [proposalMessage, presentation, { ...user, text }, invocation]
  await assert.rejects(invoke("clarify", initial.revision, record), /did not supply these exact terms/)
}
let attempt = invocationContext("ses_other")
transcript = valid
await assert.rejects(tool.execute(request("clarify", initial.revision, record), attempt), /active decision tool call/)
await assert.rejects(tool.execute(request("clarify", initial.revision, record), {
  ...invocationContext(), agent: "",
}), /complete requester/)
await assert.rejects(tool.execute(request("clarify", initial.revision, record), {
  ...invocationContext(), id: "different_tool",
}), /active decision tool call/)
const contextApi = runtime.session.context
runtime.session.context = undefined
await assert.rejects(invoke("clarify", initial.revision, record), /DECISION_OBSERVATION_UNAVAILABLE/)
runtime.session.context = contextApi
for (const suffix of ["a\\nb", "a\\r\\nb", "a\\n", "a\\r\\n"]) {
  const bad = { ...proposal, decision: suffix }
  const args = request("clarify", initial.revision, bad)
  transcript = [assistant("msg_bad", "call_bad", args)]
  const output = await tool.execute(args, { ...invocationContext(), messageID: "msg_bad", id: "call_bad" })
  assert.equal(JSON.parse(output.content).error.code, "INVALID_REQUEST")
}
const [, featureProposal, featurePresentation] = await issue("feature", initial.revision, {
  ...proposal, decision_scope: "FEATURE", feature_id: initial.feature.id,
})
assert.equal(featureProposal.feature_id, initial.feature.id)
assert.ok(featurePresentation.content[0].text.includes("Applies to: " + initial.feature.id))

const [reissue, identical, newPresentation] = await issue("identical", initial.revision, proposal)
assert.notEqual(identical.binding, binding)
const revisedProposal = { ...proposal, decision: "Use a different policy" }
const revisedRecord = { ...revisedProposal, decision_phase: "record" }
const [changed] = await issue("changed", initial.revision, revisedProposal)
transcript = [
  proposalMessage, changed,
  chat("crossed", block),
  user, recordCall(initial.revision, revisedRecord),
]
await assert.rejects(invoke("clarify", initial.revision, revisedRecord), /did not supply these exact terms/)
for (const [last, input, reply] of [
  [reissue, record, binding],
  [changed, revisedRecord, identical.binding],
]) {
  transcript = [proposalMessage, last, presentation, { ...user, text: reply }, recordCall(initial.revision, input)]
  await assert.rejects(invoke("clarify", initial.revision, input), /did not supply these exact terms/)
}
transcript = [proposalMessage, changed, user, invocation]
await assert.rejects(invoke("clarify", initial.revision, record), /latest proposal call/)

transcript = valid
await assert.rejects(invoke("clarify", initial.revision, { ...record, decision: "Changed" }),
  /DECISION_AGREEMENT_REQUIRED/)
await assert.rejects(invoke("clarify", initial.revision, { ...record,
  decision_observation: { binding, message_id: user.id },
}), /observed by the adapter/)
await assert.rejects(invoke("clarify", initial.revision, { ...record, decision_issuance: "0".repeat(64) }),
  /observed by the adapter/)
assert.equal(permissions.length, 1)
assert.equal(await state.text(), before)
assert.equal(await Bun.file("specs/decisions.md").exists(), false)

for (const [effect, error] of [
  [() => { transcript = [proposalMessage, presentation, { ...user, text: approval + " " }, invocation] },
    /reply, presentation, issuance, requester, or repository changed/],
  [() => { transcript = [proposalMessage, presentation, { ...user, id: "msg_replacement" }, invocation] },
    /reply, presentation, issuance, requester, or repository changed/],
  [() => { transcript = [reissue, newPresentation, user, invocation] },
    /reply, presentation, issuance, requester, or repository changed/],
  [() => { transcript = [proposalMessage, chat(presentation.id, block.replace(proposal.decision, "New text")),
    user, invocation] }, /presentation, issuance, requester, or repository changed/],
  [() => { transcript = [proposalMessage, chat("show_replaced", block), user, invocation] },
    /presentation, issuance, requester, or repository changed/],
  [() => { transcript = [...valid, chat(user.id, "Duplicate after permission")] },
    /no attributable user/],
  [() => { transcript = [
    assistant("msg_proposal", "call_proposal", request("clarify", initial.revision, proposal), proposalText + " "),
    presentation, user, invocation,
  ] }, /reply, presentation, issuance, requester, or repository changed/],
  [() => { transcript = [proposalMessage, presentation, user, recordCall(initial.revision, revisedRecord)] },
    /active decision tool call/],
  [() => { attempt.agent = "plan" }, /requester or repository changed/],
  [() => { directory += "-other" }, /repository changed/],
  [() => { throw new Error("fixture denied ordinary write permission") }, /fixture denied/],
  [(controller) => controller.abort(), /abort/i],
]) {
  transcript = valid
  const controller = new AbortController()
  attempt = { ...invocationContext(), signal: controller.signal }
  duringPermission = () => effect(controller)
  const beforeAsk = permissions.length
  await assert.rejects(tool.execute(request("clarify", initial.revision, record), attempt), error)
  assert.equal(permissions.length, beforeAsk + 1, "drift or cancellation happened during the permission call")
  assert.equal(await state.text(), before)
  assert.equal(await Bun.file("specs/decisions.md").exists(), false)
  directory = root
}
transcript = valid
const newBasis = JSON.stringify({ ...JSON.parse(before), revision: initial.revision + 1 })
duringPermission = () => Bun.write(".evospec/continuity.json", newBasis)
await assert.rejects(invoke("clarify", initial.revision, record), /STALE_REVISION/)
assert.equal(await state.text(), newBasis)
assert.equal(await Bun.file("specs/decisions.md").exists(), false)
await Bun.write(".evospec/continuity.json", before)
duringPermission = null
transcript = [proposalMessage, reissue, newPresentation, { ...user, text: " \\t\\r\\n" + approval + "\\r\\n\\t " }, invocation]

const saved = JSON.parse(await invoke("clarify", initial.revision, record)).continuity
const permission = permissions.at(-1)
assert.equal(permission.source.id, "call_write")
assert.equal(JSON.parse(permission.resources[0]).decision_scope, "PROJECT")
assert.equal(saved.revision, initial.revision + 1)
const recovered = JSON.parse(await invoke("status", null, { decision_view: "current" }, "ses_later")).continuity
const [decision] = recovered.current_decisions
assert.equal(decision.id, saved.recorded_decision_id)
assert.equal(decision.source, "OPENCODE_SESSION_CONTEXT")
assert.equal(decision.message_id, "msg_agreement")
assert.equal(decision.session_id, "ses_first")
assert.equal(decision.decision, proposal.decision)
assert.equal(decision.revision, saved.revision)
assert.ok(!(await state.text()).includes(approval), "agreement text is not copied into the ledger")
const callsBeforeStale = permissions.length
await assert.rejects(invoke("clarify", initial.revision, record), /STALE_REVISION/)
assert.equal(permissions.length, callsBeforeStale, "stale requests never reach permission")

// Seed a large but valid Core fixture without launching dozens of writer processes.
const sha = (text) => createHash("sha256").update(text).digest("hex")
const projectPath = "specs/decisions.md"
const notes = "<!-- evospec-notes:start -->"
const ledger = await state.json()
const ids = []
const del = String.fromCharCode(0x7f)
const maxEscapedText = del.repeat(2048)
const maxEscapedSession = "😀".repeat(256)
const seedCount = 12
let rows = ""
for (let i = 0; i < seedCount; i += 1) {
  const id = "D-" + (i + 400).toString(16).padStart(32, "0")
  const question = maxEscapedText
  const answer = maxEscapedText
  const content = { decision: answer, id, question }
  ledger.ids.push(id)
  ids.push(id)
  ledger.decision_admissions.push({
    id, feature_id: null, supersedes: null, content_digest: sha(JSON.stringify(content)),
    source: "CALLER_SUPPLIED", message_id: String(i).padStart(2, "0") + del.repeat(254),
    session_id: maxEscapedSession, revision: ++ledger.revision,
  })
  rows += "### `" + id + "` — " + question + "\\n\\n" + answer + "\\n\\n"
}
assert.ok(seedCount * 2 * maxEscapedText.length * 6 > 262144, "unpaged escaped JSON would overflow adapter capture")
const projectText = (await Bun.file(projectPath).text()).replace(notes, rows + notes)
ledger.documents[projectPath] = sha(projectText)
await Bun.write(projectPath, projectText)
await Bun.write(".evospec/continuity.json", JSON.stringify(ledger))

const newProposal = {
  ...proposal, question: "Q:" + "é".repeat(1021) + "\x60\x60\x60?", decision: "A:" + "界".repeat(682), supersedes: decision.id,
}
assert.equal(Buffer.byteLength(newProposal.question, "utf8"), 2048)
assert.equal(Buffer.byteLength(newProposal.decision, "utf8"), 2048)
const newRecord = { ...newProposal, decision_phase: "record" }
const [draft] = await issue("draft", ledger.revision, { ...newProposal, decision: "Draft replacement" })
const [largeProposalMessage, large, largePresentation] = await issue("large", ledger.revision, newProposal)
assert.equal(large.supersedes, decision.id)
const displayed = largePresentation.content[0].text.split("\\n")
assert.deepEqual(displayed, [
  "💬 Decision", "Applies to: the project", "Question: " + newProposal.question,
  "Decision: " + newProposal.decision, "Replaces decision " + decision.id + ".",
])
const rawReply = " \\t\\r\\nGo ahead.\\r\\n\\t "
transcript = [
  draft, largeProposalMessage, largePresentation, { ...user, id: "msg_new_agreement", text: rawReply },
  recordCall(ledger.revision, newRecord),
]
const spawn = Bun.spawn.bind(Bun), submitted = []
Object.defineProperty(Bun, "spawn", { value(command, options) {
  if (command.includes("--opencode-observed-decision")) {
    submitted.push(options.stdin.text().then((payload) => JSON.parse(payload).data.decision_observation))
  }
  return spawn(command, options)
} })
const sameBasis = await Promise.all([0, 1].map(async () => {
  try { return JSON.parse(await invoke("clarify", ledger.revision, newRecord)) }
  catch (error) { return { error: { code: error.message.split(":")[0] } } }
}))
const [winner] = sameBasis.filter((result) => result.continuity)
assert.equal(sameBasis.filter((result) => result.continuity).length, 1)
assert.deepEqual(sameBasis.filter((result) => result.error).map((result) => result.error.code), ["STALE_REVISION"])
assert.ok(submitted.length >= 1)
for (const agreement of await Promise.all(submitted)) {
  assert.deepEqual(agreement, { binding: large.binding, message_id: "msg_new_agreement" })
}
const last = winner.continuity
ids.push(last.recorded_decision_id)
assert.equal(last.revision, ledger.revision + 1)
const afterCompact = await state.text()
assert.equal((await state.json()).decision_admissions.length, seedCount + 2)
assert.ok(!afterCompact.includes(large.binding), "binding is not persisted")
assert.ok(!(await Bun.file(projectPath).text()).includes(large.binding))
const old = JSON.parse(await invoke("status", last.revision, { decision_view: "history" }, "ses_later"))
assert.equal(old.continuity.decision_history[0].id, decision.id)
assert.equal(old.continuity.decision_history[0].active, false)

const [next, , nextPresentation] = await issue("next", last.revision, proposal)
transcript = [next, { ...user, text: large.binding }, recordCall(last.revision, record)]
await assert.rejects(invoke("clarify", last.revision, record), /exact proposal was not attributable/)
transcript = [next, nextPresentation, user, recordCall(last.revision, record)]
assert.equal(JSON.parse(await invoke("clarify", last.revision, record)).error.code, "DECISION_AGREEMENT_REPLAY")
assert.equal(await state.text(), afterCompact)

const mixedRaw = await invoke("status", null, {}, "ses_later")
const mixed = JSON.parse(mixedRaw).continuity
assert.ok(Buffer.byteLength(mixedRaw, "utf8") < 51200, `mixed status: ${Buffer.byteLength(mixedRaw)} bytes`)
assert.equal(mixed.current_decisions, undefined, "compact status leaves decision records to the explicit view")
assert.equal(mixed.decision_next_offset, undefined)
const firstPage = JSON.parse(await invoke("status", null, { decision_view: "current" }, "ses_later")).continuity
assert.equal(firstPage.decision_total, ids.length)
assert.equal(firstPage.revision, last.revision)
assert.ok(!Object.hasOwn(firstPage, "decision_history"))
assert.equal(firstPage.current_decisions[0].question, maxEscapedText)
const seen = firstPage.current_decisions.map((item) => item.id)
let offset = firstPage.decision_next_offset
assert.equal(offset, 1)
while (offset !== null) {
  const raw = await invoke("status", last.revision, { decision_view: "current", decision_offset: offset }, "ses_later")
  const bytes = Buffer.byteLength(raw, "utf8")
  assert.ok(bytes <= 32768, `one-record wire JSON: ${bytes} bytes`)
  const page = JSON.parse(raw).continuity
  assert.equal(page.decision_total, ids.length)
  assert.equal(page.revision, last.revision)
  assert.equal(page.current_decisions.length, 1)
  const [entry] = page.current_decisions
  if (offset < seedCount) {
    assert.ok(bytes > 25600, "two max-escaped entries would exceed 51200 wire bytes")
    assert.equal(entry.question, maxEscapedText)
    assert.equal(entry.decision, maxEscapedText)
    assert.equal(entry.session_id, maxEscapedSession)
    assert.equal(entry.message_id, String(offset).padStart(2, "0") + del.repeat(254))
  } else {
    assert.equal(entry.question, newProposal.question)
    assert.equal(entry.decision, newProposal.decision)
    assert.equal(entry.supersedes, decision.id)
    assert.equal(entry.source, "OPENCODE_SESSION_CONTEXT")
    assert.equal(entry.message_id, "msg_new_agreement")
  }
  seen.push(entry.id)
  offset = page.decision_next_offset
}
assert.deepEqual(seen, ids, "every active rule, including the last commit, is recoverable")
assert.equal(JSON.parse(await invoke("status", null, {
  decision_view: "current", decision_offset: 1,
}, "ses_later")).error.code, "INVALID_REQUEST")
assert.equal(JSON.parse(await invoke("status", ledger.revision, {
  decision_view: "current", decision_offset: 1,
}, "ses_later")).error.code, "STALE_REVISION")

Object.defineProperty(Bun, "spawn", { value: () => ({
  stdout: new Blob([JSON.stringify({ continuity: { oversize: "x".repeat(262145) } })]).stream(),
  stderr: new Blob([""]).stream(), exited: Promise.resolve(0),
}) })
assert.equal(JSON.parse(await invoke("status", null, {})).error.code, "PROTOCOL_RESPONSE_TOO_LARGE")
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_constitution_command_and_plain_language_share_one_permission_bound_tool(self) -> None:
        with TemporaryDirectory(prefix="evospec-governance-tool-") as temporary:
            root = Path(temporary)
            _ = (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "constitution.ts"
            _ = runner.write_text(
                r'''import assert from "node:assert/strict"
import plugin from "./plugin.ts"

const commands = new Map(), notices = [], permissions = []
const root = process.cwd(), sessionID = "governance-session"
let tool, deny = false, drift = false, agent = "build", seq = 0
const denial = new Error("fixture denied")
await plugin.setup({
  command: { transform: async (fn) => fn({ add: (item) => commands.set(item.name, item) }) },
  tool: {
    transform: async (fn) => fn({ add: (item) => { tool = item } }),
    list: async () => [{ id: tool.name }],
  },
  session: {
    get: async () => ({ location: { directory: root }, agent }),
    context: async () => { throw new Error("Constitution must never read the transcript") },
    synthetic: async (notice) => notices.push(notice),
    hook: async () => {},
  },
  permission: { assert: async (request) => {
    permissions.push(request)
    if (deny) throw denial
    if (drift) agent = "different-agent"
  } },
})
assert.deepEqual([...commands.keys()], ["evospec.complete"])
const invoke = async (operation, data = {}, revision = null, overrides = {}) =>
  JSON.parse((await tool.execute({ operation, expected_revision: revision, data }, {
    sessionID, agent: "build", messageID: `tool-message-${++seq}`, id: `call-${seq}`, ...overrides,
  })).content).continuity
const consult = () => invoke("constitution", { decision_phase: "consult" })
const apply = (principles, revision, head, overrides) => invoke("constitution", {
  decision_phase: "apply", terms: { principles }, ...(head ? { supersedes: head } : {}),
}, revision, overrides)
// Deterministic stand-ins for the model's interpretation, not native prompt execution.
const supplied = [
  "aplicación de ventas",
  "agrega a la constitucion que será enfocado en ventas de calculadoras",
  "agrega a la constitucion que solo venderemos calculadores cassio",
]
const principles = [supplied[0], "Será enfocado en ventas de calculadoras.", "Solo venderemos calculadores cassio."]
const ledger = Bun.file(".evospec/continuity.json")
const uninitialized = await consult()
assert.equal(uninitialized.constitution, null)
assert.equal(await ledger.exists(), false)
await assert.rejects(() => apply([principles[0]], 0, null, { messageID: undefined }), /permission context/)
await assert.rejects(() => invoke("constitution", {
  decision_phase: "apply", terms: { principles: [principles[0]] }, decision_observation: {},
}, 0), /not supplied by the caller/)
await assert.rejects(() => invoke("constitution", {
  decision_phase: "record", terms: { principles: [principles[0]] },
}, 0), /consult current governance/)
assert.equal(permissions.length, 0)
deny = true
await assert.rejects(() => apply(principles.slice(0, 1), 0), (error) => error === denial)
assert.equal(await ledger.exists(), false)
deny = false
drift = true
await assert.rejects(() => apply(principles.slice(0, 1), 0), /no write was attempted/)
assert.equal(await ledger.exists(), false)
drift = false
agent = "build"
const beforeCreate = permissions.length
const created = await apply(principles.slice(0, 1), uninitialized.revision)
const initial = created.constitution
assert.equal(created.constitution_version, 1)
assert.equal(permissions.length, beforeCreate + 1)
assert.equal(notices.length, 0)
const scope = JSON.parse(permissions.at(-1).resources[0])
assert.equal(permissions.at(-1).sessionID, sessionID)
assert.deepEqual(permissions.at(-1).source, { type: "tool", messageID: initial.message_id, id: `call-${seq}` })
assert.equal(scope.repository_root, root)
assert.equal(scope.expected_revision, 0)
assert.deepEqual(scope.terms, { principles: principles.slice(0, 1) })
assert.deepEqual(scope.target_paths, [".evospec/continuity.json", "specs/constitution.md", "specs/decisions.md"])
assert.deepEqual(initial.terms, scope.terms)
assert.equal(initial.source, "OPENCODE_TOOL_PERMISSION")
assert.equal(Object.hasOwn(initial, "rationale"), false)
const before = await ledger.text()
const count = permissions.length
await assert.rejects(() => apply(principles.slice(0, 2), 0, initial.id), /STALE_REVISION/)
await assert.rejects(() => apply(principles.slice(0, 2), 1, "D-stale"), /INVALID_DECISION_REFERENCE/)
await assert.rejects(() => apply([principles[0], principles[0]], 1, initial.id), /INVALID_REQUEST/)
assert.equal((await apply(principles.slice(0, 1), 1, initial.id)).constitution_changed, false)
assert.equal(permissions.length, count)
assert.equal(await ledger.text(), before)
const amended = await apply(principles.slice(0, 2), 1, initial.id)
assert.equal(amended.constitution_version, 2)
assert.equal(amended.constitution.supersedes, initial.id)
const ordinary = await apply(principles, 2, amended.constitution.id)
assert.equal(ordinary.constitution_version, 3)
const current = await consult()
assert.equal(current.constitution_version, 3)
assert.deepEqual(current.constitution.terms, { principles })
assert.deepEqual((await invoke("constitution", { decision_phase: "history" }, 3)).constitution_history, [initial])
assert.equal(notices.length, 0, "the model turn gets the result directly; no second notice")
assert.ok((await Bun.file("specs/decisions.md").text()).includes(principles[0]))
await invoke("specify", {
  title: "Ventas", outcome: "Mostrar ventas.", criteria: [{ description: "Las ventas son visibles." }],
  constitution_review: { id: current.constitution.id, status: "COMPATIBLE" },
}, 3)
const later = await consult()
assert.equal(later.revision, 4)
assert.equal(later.constitution_version, 3)
assert.deepEqual(later.constitution.terms, { principles })
for (const principle of principles) {
  assert.ok((await Bun.file("specs/constitution.md").text()).includes(principle))
}
await invoke("specify", {
  title: "001", outcome: "Mostrar exportaciones.", criteria: [{ description: "La exportación es visible." }],
  constitution_review: { id: current.constitution.id, status: "COMPATIBLE" },
}, 4)
const unchanged = await ledger.text(), beforeAmbiguity = permissions.length
await assert.rejects(() => invoke("use", { feature_selector: "001" }, 5), /FEATURE_AMBIGUOUS/)
assert.equal(permissions.length, beforeAmbiguity)
assert.equal(await ledger.text(), unchanged)
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_large_valid_work_returns_bounded_post_write_receipt_and_detail(self) -> None:
        with TemporaryDirectory(prefix="evospec-bounded-work-reply-") as temporary:
            root = Path(temporary)
            _ = (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "work.ts"
            _ = runner.write_text(
                '''import assert from "node:assert/strict"
import plugin from "./plugin.ts"

let tool, seq = 0, writes = 0
const root = process.cwd()
await plugin.setup({
  tool: { transform: async (fn) => fn({ add: (item) => { tool = item } }),
    list: async () => [{ id: tool.name }] },
  session: { get: async () => ({ agent: "build", location: { directory: root } }), hook: async () => {} },
  permission: { assert: async () => { ++writes } },
})
const call = async (operation, expected_revision, data = {}, sessionID = "author") => {
  const reply = (await tool.execute({ operation, expected_revision, data },
    { sessionID, agent: "build", id: `call-${++seq}`, messageID: `message-${seq}` })).content
  assert.ok(Buffer.byteLength(reply, "utf8") < 51200, `${operation} reply was ${reply.length} characters`)
  return JSON.parse(reply)
}
const title = "Sales " + "é".repeat(1021)
assert.equal(Buffer.byteLength(title, "utf8"), 2048)
const tasks = Array.from({ length: 70 }, (_, index) => ({
  title: `Task ${index}`, description: `Description ${index}.`.padEnd(4000, "x"), criteria: [0],
}))
const criteria = Array.from({ length: 40 }, (_, index) => ({
  description: `Criterion ${index}.`.padEnd(2000, "y"),
}))
assert.ok(Buffer.byteLength(JSON.stringify(tasks), "utf8") > 262144)
const created = (await call("specify", 0, {
  title, outcome: "Report sales.", criteria, tasks,
})).continuity
const feature_id = created.feature.id
assert.equal(created.revision, 1)
assert.equal(created.feature.progress.tasks_total, 70)
assert.ok(created.feature.work_omitted.tasks.next_offset < 70)
assert.ok(created.feature.work_omitted.criteria.next_offset < 40)
assert.equal(created.feature_context, undefined, "partial criteria cannot establish a full definition binding")
assert.equal(created.feature.title, title)
const receipt = (await call("plan", 1, { feature_id, plan: "Group the reporting work." })).continuity
assert.equal(receipt.revision, 2)
assert.equal(receipt.feature.id, feature_id)
assert.equal(receipt.next_action, "Continue with Task 0.")
assert.equal(receipt.feature.close_readiness.status, "BLOCKED")
const marker = Bun.file(".evospec/continuity.json")
assert.equal((await marker.json()).revision, 2)
const before = await marker.text(), writesBefore = writes
const compact = (await call("status", null)).continuity
assert.equal(compact.feature.progress.tasks_total, 70)
const start = compact.feature.work_omitted.tasks.next_offset
const page = (await call("review", 2, { feature_id, work_view: "tasks", work_offset: start })).continuity
assert.equal(page.work_total, 70)
assert.equal(page.work_items[0].description, tasks[start].description)
assert.equal(page.work_items[0].title, tasks[start].title)
assert.equal(page.work_next_offset, start + page.work_items.length)
const criterionStart = compact.feature.work_omitted.criteria.next_offset
const criterionPage = (await call("review", 2,
  { feature_id, work_view: "criteria", work_offset: criterionStart })).continuity
assert.equal(criterionPage.work_items[0].description, criteria[criterionStart].description)
assert.equal((await call("review", 1, { feature_id, work_view: "tasks", work_offset: start }))
  .error.code, "STALE_REVISION")
assert.equal(await marker.text(), before)
assert.equal(writes, writesBefore)
const chosen = (await call("use", 2, { feature_selector: title }, "reader")).continuity
assert.equal(chosen.feature.id, feature_id)
assert.equal(chosen.feature.title, title)
assert.equal(chosen.revision, 3)
assert.equal(writes, writesBefore + 1)
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_adoption_uses_observed_transcript_and_rechecks_snapshot_after_permission(self) -> None:
        self._exercise_governance_observation("adopt")

    def test_adoption_uses_exact_direct_intent_and_recovers_the_original_admission(self) -> None:
        self._exercise_governance_observation("adopt", confirmation_mode="direct")

    def _exercise_governance_observation(
        self, operation: Literal["adopt"], *,
        confirmation_mode: Literal["natural", "direct"] = "natural",
    ) -> None:
        with TemporaryDirectory(prefix="evospec-ac7-adapter-") as temporary:
            root = Path(temporary)
            resources = _resources()
            (root / "plugin.ts").write_text(resources[PLUGIN], encoding="utf-8")
            (root / "direct-command.md").write_text(
                resources[f".opencode/commands/evospec.{operation}.md"], encoding="utf-8",
            )
            runner = root / "constitution.ts"
            runner.write_text(
                '''import assert from "node:assert/strict"
import plugin from "./plugin.ts"

const definitions = [], permissions = []
const operation = Bun.argv[2], adopting = operation === "adopt"
const confirmationMode = Bun.argv[3]
assert.ok(["natural", "direct"].includes(confirmationMode))
let transcript = [], deny = false, drift = false
const runtime = {
  tool: {
    transform: async (fn) => fn({ add: (tool) => definitions.push(tool) }),
    list: async () => definitions.map((tool) => ({ id: tool.name })),
  },
  session: {
    get: async () => ({ location: { directory: process.cwd() } }),
    hook: async () => {},
    context: async () => transcript,
  },
  permission: { assert: async (request) => {
    permissions.push(JSON.parse(request.resources[0]))
    if (deny) throw new Error("fixture denied permission")
    if (drift) await Bun.write("README.md", "Changed after permission.")
  } },
}
await plugin.setup(runtime)
const [tool] = definitions
const ctx = (label) => ({
  sessionID: "ses_constitution", agent: "build", messageID: "msg_" + label, id: "call_" + label,
  signal: new AbortController().signal,
})
const invoke = async (args, label) => (await tool.execute(args, ctx(label))).content
const call = (label, input, output) => ({
  type: "assistant", id: ctx(label).messageID, content: [{
    type: "tool", name: tool.name, id: ctx(label).id,
    state: output === undefined
      ? { status: "running", input }
      : { status: "completed", input, content: [{ type: "text", text: output }] },
  }],
})
const request = (phase, data = {}) => ({
  operation, expected_revision: 0, data: { decision_phase: phase, ...data },
})
const consult = { ...request("consult"), operation: "constitution" }
const state = Bun.file(".evospec/continuity.json")
assert.equal(JSON.parse(await invoke(consult, "read")).continuity.constitution, null)
const terms = {
  identity: "Example", purpose: "Preserve records.", principles: ["Keep records simple."],
  invariants: ["Keep original receipts."], boundaries: ["Keep records local."],
  success_conditions: ["Users can review records."],
}
const data = { terms, rationale: "Agree on a limit before planning." }
if (adopting) {
  await Bun.write("README.md", "Historical source.\\r\\n")
  const sources = [{ kind: "LOCAL", path: "README.md", disposition: "SELECTED", role: "DOCUMENT" }]
  const inventory = JSON.parse(await invoke(request("discover", { adoption: { sources } }), "discover")).continuity.adoption_inventory
  const [source] = inventory.sources
  data.adoption = {
    sources, snapshot_id: inventory.id, limitations: ["Only this original was observed."],
    gaps: [{
      question: "What did the old policy require?", paths: ["README.md", "docs/policy.md"],
      assessments: [{
        status: "UNDOCUMENTED", sources: [source.id],
        findings: "The source does not explain the policy.", missing: "Historical rationale.",
      }],
    }],
    mappings: [{
      key: "history", source: source.id, anchor: "line 1", target: "HISTORY", classification: "SOURCE_CLAIM",
      summary: "The source reports historical material.",
    }],
  }
  assert.equal(await state.exists(), false)
  assert.deepEqual(permissions, [])
}
const propose = request("propose", data)
const active = call("propose", propose)
const activePart = active.content[0]
const activeWithPart = (part) => ({ ...active, content: [{ ...activePart, ...part }] })
const activeSecretMarker = "fixture-private-active-call-marker"
const invalidActiveCases = [
  [null, "session context is unavailable"],
  [[], "active call: requester message missing"],
  [[active, active], "active call: duplicate requester message identity"],
  [[{ ...active, content: null }], "active call: requester decision context unreadable"],
  [[activeWithPart({ state: { ...activePart.state, input: {} } })], "active call: requester decision context unreadable"],
  [[{ ...active, content: [] }], "active call: expected one scoped decision call, observed 0"],
  [[{ ...active, content: [activePart, activePart] }], "active call: expected one scoped decision call, observed 2"],
  [[activeWithPart({ id: activeSecretMarker })], "active call: tool call identity mismatch"],
  [[activeWithPart({ state: { ...activePart.state, status: "completed" } })], "active call: tool call status not running"],
  [[activeWithPart({ state: { ...activePart.state, input: request("propose", { ...data, rationale: activeSecretMarker }) } })],
    "active call: tool call input mismatch"],
  [[active, { type: "user", id: "msg_later", text: activeSecretMarker }], "active call: subsequent user event"],
  [[active, { type: "location-switched" }], "active call: subsequent location-switched event"],
  [[active, { type: "compaction" }], "active call: subsequent compaction event"],
  [[active, { type: "assistant", content: null }], "active call: subsequent decision context unreadable"],
  [[active, call("later", propose)], "active call: subsequent scoped decision call"],
]
// Every malformed active invocation must stop before any Core process or permission.
const activeSpawn = Bun.spawn
let activeDispatches = 0
Object.defineProperty(Bun, "spawn", { value() {
  activeDispatches++
  throw new Error("unexpected Core dispatch for invalid active invocation")
} })
try {
  for (const [messages, detail] of invalidActiveCases) {
    transcript = messages
    await assert.rejects(invoke(propose, "propose"), (error) => {
      const message = String(error)
      assert.ok(message.includes("DECISION_AGREEMENT_REQUIRED") && message.includes(detail), message)
      assert.ok(!message.includes(activeSecretMarker), "diagnostics must not disclose active call contents")
      return true
    })
    assert.equal(activeDispatches, 0)
    assert.deepEqual(permissions, [])
    assert.equal(await state.exists(), false)
    assert.equal(await Bun.file("specs/constitution.md").exists(), false)
    assert.equal(await Bun.file("specs/adoption-history.json").exists(), false)
  }
} finally {
  Object.defineProperty(Bun, "spawn", { value: activeSpawn })
}
// The original exact invocation is still accepted by Core.
transcript = [active]
const output = await invoke(propose, "propose")
assert.equal(await state.exists(), false)
const { decision_proposal, decision_presentation } = JSON.parse(output).continuity
assert.ok(decision_presentation.includes(data.rationale))
assert.ok(decision_presentation.includes(terms.invariants[0]))
const proposalCall = call("propose", propose, output)
const presentation = { type: "assistant", id: "msg_shown", content: [{ type: "text", text: decision_presentation }] }
const user = { type: "user", id: "msg_confirm", text: "I approve." }
const record = request("record", data)
const invocation = call("record", record)
const valid = [proposalCall, presentation, user, invocation]
const full = user.text
const fullUser = { ...user, text: " \\t\\r\\n" + full + "\\r\\n\\t " }
const fullTurn = [proposalCall, presentation, fullUser, invocation]
const directText = (adopting ? "Adopt this project history:\\n" : "Create the project constitution:\\n") +
  decision_presentation.split("\\n").slice(1).join("\\n")
const commandTemplate = await Bun.file("direct-command.md").text()
const expanded = commandTemplate.split("---").slice(2).join("---").trimStart()
const directTurn = [
  { ...user, text: expanded.replace("$ARGUMENTS", directText) },
  invocation,
]
assert.match(decision_proposal.binding, /^[0-9a-f]{64}$/)
const withOutput = (state) => ({
  ...proposalCall,
  content: [{ ...proposalCall.content[0], state: { ...proposalCall.content[0].state, ...state } }],
})
const withText = (text) => ({ ...presentation, content: [{ type: "text", text }] })
const secretMarker = "fixture-private-transcript-marker"
const cases = [
  [[withOutput({ status: "running" }), presentation, user, invocation], "tool output: status not completed"],
  [[withOutput({ content: null }), presentation, user, invocation], "tool output: content is not an array"],
  [[withOutput({ content: [] }), presentation, user, invocation], "tool output: expected one content part, observed 0"],
  [[withOutput({ content: [{ type: "text", text: output }, { type: "text", text: secretMarker }] }), presentation, user, invocation],
    "tool output: expected one content part, observed 2"],
  [[withOutput({ content: [{ type: "reasoning", text: secretMarker }] }), presentation, user, invocation], "tool output: content part is not text"],
  [[withOutput({ content: [{ type: "text", text: null }] }), presentation, user, invocation], "tool output: text is not a string"],
  [[proposalCall, user, invocation], "exact proposal was not attributable"],
  [[proposalCall, { ...presentation, content: [...presentation.content, { type: "text", text: secretMarker }] }, user, invocation],
    "exact proposal was not attributable"],
  [[proposalCall, { ...presentation, id: "" }, user, invocation], "exact proposal was not attributable"],
  [[proposalCall, withText(null), user, invocation], "exact proposal was not attributable"],
  [[proposalCall, presentation, { ...presentation, content: [{ type: "reasoning", text: secretMarker }] }, user, invocation],
    "exact proposal was not attributable"],
  [[proposalCall, withText(decision_presentation + secretMarker), user, invocation], "did not supply these exact terms"],
]
for (const [messages, detail] of cases) {
  transcript = messages
  await assert.rejects(invoke(record, "record"), (error) => {
    const message = String(error)
    assert.ok(message.includes("DECISION_AGREEMENT_REQUIRED") && message.includes(detail), message)
    assert.ok(!message.includes(secretMarker), "diagnostics must not disclose transcript text")
    return true
  })
  assert.deepEqual(permissions, [])
  assert.equal(await state.exists(), false)
  assert.equal(await Bun.file("specs/constitution.md").exists(), false)
  assert.equal(await Bun.file("specs/adoption-history.json").exists(), false)
}
for (const messages of [
  [proposalCall, presentation, invocation],
  [proposalCall, presentation, user, { ...user }, invocation],
  [proposalCall, presentation, { ...user, text: "CONFIRM 00000000000000000000" }, invocation],
  [proposalCall, presentation, user, { ...invocation }, invocation],
]) {
  transcript = messages
  await assert.rejects(invoke(record, "record"), /DECISION_AGREEMENT_REQUIRED/)
}
for (const text of ["Not yet", "I approve but change the rationale.", full + "\\u00a0"]) {
  transcript = [proposalCall, presentation, { ...user, text: " " + text + " " }, invocation]
  await assert.rejects(invoke(record, "record"), /DECISION_AGREEMENT_REQUIRED/)
  assert.deepEqual(permissions, [])
  assert.equal(await state.exists(), false)
}
assert.deepEqual(permissions, [])
assert.equal(await state.exists(), false)
if (adopting) {
  transcript = [proposalCall, presentation, user, call("earlier_unconfirmed_result", record), invocation]
  await assert.rejects(invoke(record, "record"), /earlier attempt has no completed admission/)
  assert.deepEqual(permissions, [])
  assert.equal(await state.exists(), false)
}
transcript = valid
deny = true
await assert.rejects(invoke(record, "record"), /fixture denied permission/)
assert.equal(permissions.length, 1, "an exact presentation reaches the existing permission gate")
assert.equal(await state.exists(), false)
assert.equal(await Bun.file("specs/constitution.md").exists(), false)
transcript = fullTurn
await assert.rejects(invoke(record, "record"), /fixture denied permission/)
assert.equal(permissions.length, 2, "padded natural approval reaches the same permission gate")
assert.equal(await state.exists(), false)
assert.equal(await Bun.file("specs/constitution.md").exists(), false)
assert.equal(await Bun.file("specs/adoption-history.json").exists(), false)
deny = false
const admissionTurn = confirmationMode === "direct" ? directTurn : valid
transcript = admissionTurn
if (adopting) {
  drift = true
  await assert.rejects(invoke(record, "record"), /ADOPTION_SOURCE_DRIFT/)
  assert.equal(await state.exists(), false)
  await Bun.write("README.md", "Historical source.\\r\\n")
  drift = false
}
const saved = JSON.parse(await invoke(record, "record")).continuity
assert.equal(saved.revision, 1)
assert.deepEqual(permissions.at(-1).terms, terms)
assert.equal(permissions.at(-1).operation, operation)
if (adopting) {
  assert.ok(decision_presentation.includes("README.md"))
  assert.ok(decision_presentation.includes(data.adoption.mappings[0].summary))
  assert.equal(permissions.at(-1).snapshot_id, data.adoption.snapshot_id)
  assert.ok(permissions.at(-1).target_paths.includes("specs/adoption-history.json"))
  const archive = Bun.file("specs/adoption-history.json")
  const before = Buffer.from(await state.arrayBuffer()), history = Buffer.from(await archive.arrayBuffer())
  const permissionsBeforeRecovery = permissions.length
  await Bun.write("README.md", "A later source version, not the approved original.")
  const phases = [], spawn = Bun.spawn.bind(Bun)
  Object.defineProperty(Bun, "spawn", { value(command, options) {
    phases.push(options.stdin.text().then((text) => JSON.parse(text).data.decision_phase))
    return spawn(command, options)
  } })
  transcript = [...admissionTurn, call("recover", record)]
  const recovered = JSON.parse(await invoke(record, "recover")).continuity
  assert.deepEqual(recovered, { ...saved, status: "ALREADY_ADOPTED" })
  assert.deepEqual(await Promise.all(phases), ["recover_admission"])
  assert.equal(permissions.length, permissionsBeforeRecovery, "recovery requires no additional write permission")
  assert.deepEqual(Buffer.from(await state.arrayBuffer()), before)
  assert.deepEqual(Buffer.from(await archive.arrayBuffer()), history)
  Object.defineProperty(Bun, "spawn", { value: spawn })
  const changed = request("record", { ...data, rationale: "Different terms were not approved." })
  transcript = [proposalCall, presentation, user, invocation, call("changed", changed)]
  await assert.rejects(invoke(changed, "changed"), /DECISION_AGREEMENT_REQUIRED/)
  transcript = [proposalCall, { ...presentation, content: [{ type: "text", text: "Incomplete presentation." }] },
    user, invocation, call("unshown", record)]
  await assert.rejects(invoke(record, "unshown"), confirmationMode === "direct" ?
    /DECISION_AGREEMENT_REPLAY/ : /DECISION_AGREEMENT_REQUIRED/)
} else {
  await assert.rejects(invoke(record, "record"), /STALE_REVISION/)
}
assert.equal(permissions.length, adopting ? 4 : 3)
const current = await invoke({ operation: "constitution", data: { decision_phase: "consult" } }, "read")
assert.ok(Buffer.byteLength(current) < 1024)
assert.equal(JSON.parse(current).continuity.constitution.id, saved.recorded_decision_id)
const status = JSON.parse(await invoke({ operation: "status" }, "status")).continuity
assert.equal(status.feature, undefined)
assert.equal(status.constitution_id, saved.recorded_decision_id)
if (adopting) {
  const affected = ["README.md", "docs/policy.md"]
  const impact = JSON.parse(await invoke({
    ...request("impact", { adoption: { paths: ["README.md"] } }), expected_revision: 1,
  }, "impact")).continuity.adoption_impact[0]
  assert.deepEqual(impact.paths, affected)
  const gap = {
    operation: "clarify", expected_revision: 1, data: {
      decision_phase: "propose", decision_scope: "PROJECT", question: impact.decision_question,
      decision: "Keep future policy explicit.", adoption_paths: affected,
      constitution_review: { id: saved.recorded_decision_id, status: "COMPATIBLE" },
    },
  }
  transcript = [call("gap_propose", gap)]
  const draft = await invoke(gap, "gap_propose")
  const proposal = JSON.parse(draft).continuity
  assert.deepEqual(proposal.decision_proposal.adoption_paths, affected)
  assert.ok(proposal.decision_presentation.includes(`Affected paths: ${affected.join(", ")}`))
  const recordGap = { ...gap, data: { ...gap.data, decision_phase: "record" } }
  transcript = [
    call("gap_propose", gap, draft),
    { ...presentation, content: [{ type: "text", text: proposal.decision_presentation }] },
    { ...user, id: "msg_approve_gap" },
    call("gap_record", recordGap),
  ]
  assert.equal(JSON.parse(await invoke(recordGap, "gap_record")).continuity.revision, 2)
  assert.deepEqual(permissions.at(-1).adoption_paths, affected)
}
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner), operation, confirmation_mode),
                cwd=root, capture_output=True, text=True, check=False,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_agile_calculator_from_constitution_to_completion_with_real_unittest(self) -> None:
        with TemporaryDirectory(prefix="evospec-agile-calculator-") as temporary:
            parent = Path(temporary)
            root = parent / "project"
            root.mkdir()
            (root / "tests").mkdir()
            _ = (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            _ = (root / "unittest.py").write_text("raise AssertionError('shadow unittest')\n", encoding="utf-8")
            _ = (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "journey.ts"
            _ = runner.write_text(
                r'''import assert from "node:assert/strict"
import plugin from "./plugin.ts"

const commands = new Map(), permissions = [], notices = []
const sessionID = "calculator-session", root = process.cwd()
assert.equal(process.env.VIRTUAL_ENV, undefined)
let tool, deny = false, seq = 0
let coreCommand, coreOptions, checkLaunches = 0
const nativeSpawn = Bun.spawn.bind(Bun)
Object.defineProperty(Bun, "spawn", { value(command, options) {
  if (options.stdin) {
    coreCommand = command
    coreOptions = options
  } else {
    checkLaunches++
  }
  return nativeSpawn(command, options)
} })
await plugin.setup({
  command: { transform: async (fn) => fn({ add: (item) => commands.set(item.name, item) }) },
  tool: {
    transform: async (fn) => fn({ add: (item) => { tool = item } }),
    list: async () => [{ id: tool.name }],
  },
  session: {
    get: async () => ({ agent: "build", location: { directory: root } }),
    context: async () => [],
    synthetic: async (notice) => notices.push(notice),
    hook: async () => {},
  },
  permission: { assert: async (request) => {
    permissions.push(request)
    if (deny) throw new Error("fixture refused write")
  } },
})
const call = async (operation, revision, data = {}, owner = sessionID) => {
  const context = { sessionID: owner, agent: "build", messageID: `message-${++seq}`, id: `call-${seq}` }
  const result = JSON.parse((await tool.execute({ operation, expected_revision: revision, data }, context)).content)
  if (result.error) throw new Error(`${result.error.code}: ${result.error.detail}`)
  return result
}
const issue = (owner = sessionID, text = "") => commands.get("evospec.complete").execute({
  sessionID: owner, prompt: { text }, delivery: "steer",
})
const principles = "Maintain simple code, use the Python standard library, and verify behavior with unittest."
await call("constitution", 0, {
  decision_phase: "apply", terms: { principles: [principles] },
})
const governance = (await call("constitution", null, { decision_phase: "consult" })).continuity
assert.deepEqual(governance.constitution.terms, { principles: [principles] })
const constitution_review = { id: governance.constitution.id, status: "COMPATIBLE" }
const behavior = "Return the lower or upper bound outside the interval; otherwise return the original value."
const specified = (await call("specify", governance.revision, {
  title: "calculator.clamp", outcome: "Clamp a number to a closed interval.",
  criteria: [{ description: behavior }],
  constitution_review,
})).continuity
const feature = specified.feature
assert.equal(specified.features, undefined)
assert.equal(specified.selected_feature, undefined)
assert.equal(feature.plan, undefined)
const feature_id = feature.id
const criterion_id = feature.criteria[0].id
assert.equal(feature.criteria[0].description, behavior)
assert.equal(feature.criteria[0].check_kind, "unbound")
assert.deepEqual(feature.tasks, [])
const beforeRejected = permissions.length
await assert.rejects(() => issue(), /COMPLETION_BLOCKED/)
await assert.rejects(() => issue("other-session"), /select the Feature/)
assert.equal(permissions.length, beforeRejected)

const starting = {
  phase: "start", feature_id, constitution_review,
  criterion_bindings: [{ criterion_id, check_kind: "python-unittest", check_target: "tests.test_calculator" }],
}
deny = true
await assert.rejects(() => call("implement", specified.revision, starting), /fixture refused write/)
deny = false
assert.equal((await call("status", null)).continuity.revision, specified.revision)
assert.deepEqual(JSON.parse(permissions.at(-1).resources[0]).criterion_bindings, starting.criterion_bindings)
const started = (await call("implement", specified.revision, starting)).continuity
const [task] = started.feature.tasks
const scope = { feature_id, task_id: task.id, mandate_id: started.feature.mandate.id }
assert.deepEqual(task.criteria_ids, [criterion_id])
const begun = (await call("implement", started.revision, { ...scope, phase: "begin", constitution_review })).continuity
await Bun.write("calculator.py", "def clamp(value, low, high):\n    return min(high, max(low, value))\n")
await Bun.write("tests/test_calculator.py", `import unittest
from calculator import clamp

class ClampTest(unittest.TestCase):
    def test_lower_bound(self):
        self.assertEqual(clamp(-1, 0, 10), 0)

    def test_upper_bound(self):
        self.assertEqual(clamp(11, 0, 10), 10)

    def test_within_range(self):
        self.assertEqual(clamp(5, 0, 10), 5)
`)
const reported = (await call("implement", begun.revision, {
  ...scope, phase: "report", result: "SUCCEEDED", report: "Added clamp and three unittest cases.",
})).continuity
assert.equal(reported.feature.criteria[0].evidence_status, "REPORTED")
const other = "unrelated-session", linked = Array.from({ length: 12 }, (_, index) => index)
let unrelated = (await call("specify", reported.revision, {
  title: "Unrelated Feature", outcome: "Keep separate work.",
  criteria: linked.map((index) => ({
    description: `Separate requirement ${index}.`, check_kind: "python-unittest",
    check_target: "tests.test_calculator",
  })),
  tasks: ["In scope", "Outside the partial scope"].map((title) => ({ title, criteria: linked })),
  constitution_review,
}, other)).continuity
const otherID = unrelated.feature.id
const [inside, outside] = unrelated.feature.tasks
const sharedCriterion = unrelated.feature.criteria[0].id
unrelated = (await call("implement", unrelated.revision, {
  phase: "start", feature_id: otherID, mode: "PARTIAL", task_ids: [inside.id], constitution_review,
}, other)).continuity
const otherScope = { feature_id: otherID, mandate_id: unrelated.feature.mandate.id }
unrelated = (await call("implement", unrelated.revision, {
  ...otherScope, phase: "begin", task_id: inside.id, constitution_review,
}, other)).continuity
unrelated = (await call("implement", unrelated.revision, {
  ...otherScope, phase: "report", task_id: inside.id, result: "SUCCEEDED",
  report: String.fromCharCode(127).repeat(4096),
}, other)).continuity
const selectCount = permissions.length
const selected = (await call("use", unrelated.revision, { feature_selector: "001" }, "later-session")).continuity
assert.equal(selected.feature.id, feature_id)
assert.equal(permissions.length, selectCount + 1)
assert.equal(JSON.parse(permissions.at(-1).resources[0]).feature_id, feature_id)
const probe = nativeSpawn(coreCommand.filter((arg) => arg !== "--opencode-compact"), {
  ...coreOptions, stdin: new Blob([JSON.stringify({ action: "continuity", operation: "status",
    expected_revision: null, session_id: "later-session", data: {},
  })]),
})
const fullStatus = await new Response(probe.stdout).text()
assert.equal(await probe.exited, 0)
assert.ok(fullStatus.length > 262144, "unrelated Task report history exceeds the full adapter transport cap")
const beforePreflight = permissions.length
const ledger = Bun.file(".evospec/continuity.json")
const beforeDeniedBytes = await ledger.text()
await assert.rejects(() => call("verify", selected.revision, {
  ...otherScope, task_id: outside.id, criterion_id: sharedCriterion,
}, other), /MANDATE_SCOPE/)
await assert.rejects(() => call("verify", selected.revision, {
  ...scope, feature_id: "F-" + "0".repeat(32), criterion_id,
}, "later-session"), /FEATURE_REQUIRED/)
assert.equal(permissions.length, beforePreflight)
assert.equal(checkLaunches, 0)
assert.equal(await ledger.text(), beforeDeniedBytes)
const resumed = (await call("status", null, {}, "later-session")).continuity
assert.equal(resumed.revision, selected.revision)
assert.deepEqual(resumed.next_verification, { task_id: task.id, criterion_id })
assert.deepEqual(resumed.next_verification, reported.next_verification)
assert.equal(resumed.next_task, undefined)
assert.equal(resumed.feature.mandate.id, scope.mandate_id)
const verify = { feature_id, mandate_id: resumed.feature.mandate.id, ...resumed.next_verification }
deny = true
await assert.rejects(() => call("verify", resumed.revision, verify, "later-session"), /fixture refused write/)
deny = false
const check = await call("verify", resumed.revision, verify, "later-session")
assert.equal(check.check.exit_code, 0)
assert.match(check.check.stderr, /Ran 3 tests/)
assert.equal(check.check.result, "CHECK_RECORDED_PASS")
const verified = check.core.continuity
assert.equal(verified.feature.status, "OPEN")
assert.equal(verified.feature.acceptance, undefined)
assert.equal(verified.next_verification, undefined)
assert.match(JSON.parse(permissions.at(-1).resources[0]).executable_sha256, /^[0-9a-f]{64}$/)
const listed = (await call("list", null, {}, "other-session")).continuity
assert.deepEqual(new Set(listed.features.map(({ id }) => id)), new Set([feature_id, otherID]))
await call("review", null, { feature_id }, "other-session")
await assert.rejects(() => issue("other-session"), /select the Feature/)
await assert.rejects(() => issue(sessionID, feature_id), /without arguments/)
await issue("later-session")
assert.equal(notices.at(-1).description, "EvoSpec completion result")
assert.equal(JSON.parse(notices.at(-1).text.split("\n")[1]),
  "✅ 001 · calculator.clamp — CLOSED · Tasks: 1 · Criteria: 1")
assert.equal(notices.at(-1).resume, true)
assert.equal(notices.at(-1).sessionID, "later-session")
const later = (await call("status", null, {}, "later-session")).continuity
assert.equal(later.feature.status, "CLOSED")
assert.equal(later.feature.id, feature_id)
assert.equal(later.feature.acceptance.status, "CONSUMED")
assert.equal(later.execution, undefined)
const closedLedger = await Bun.file(".evospec/continuity.json").text()
const permissionsBeforeResume = permissions.length
const closedResume = (await call("resume", later.revision, {}, "later-session")).continuity
assert.equal(closedResume.feature.status, "CLOSED")
assert.equal(closedResume.next_action, "No remaining work.")
assert.equal(await Bun.file(".evospec/continuity.json").text(), closedLedger)
assert.equal(permissions.length, permissionsBeforeResume)
const reviewed = (await call("review", later.revision, { feature_id }, "later-session")).continuity.review_feature
assert.equal(reviewed.criteria[0].id, criterion_id)
assert.equal(reviewed.criteria[0].description, behavior)
assert.equal(reviewed.criteria[0].evidence_status, "VERIFIED")
assert.equal(reviewed.tasks[0].attempt_history.length, 1)
assert.equal((await call("constitution", null, { decision_phase: "consult" }, "later-session"))
  .continuity.constitution.id, constitution_review.id)
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False, timeout=90,
                env={key: value for key, value in os.environ.items() if key.upper() != "VIRTUAL_ENV"},
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_completion_uses_session_selection_without_reconstructing_history(self) -> None:
        with TemporaryDirectory(prefix="evospec-completion-origin-") as temporary:
            root = Path(temporary)
            _ = (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "origin.ts"
            _ = runner.write_text(
                r'''import assert from "node:assert/strict"
import plugin from "./plugin.ts"

let tool, command, transcript = [], seq = 0, writes = 0, onPermission, refuseNotice = false
const notices = []
const root = process.cwd(), userSession = "request-session", writer = "other-session"
await plugin.setup({
  command: { transform: async (register) => register({ add: (definition) => {
    if (definition.name === "evospec.complete") command = definition
  } }) },
  tool: {
    transform: async (callback) => callback({ add: (registered) => { tool = registered } }),
    list: async () => [{ id: tool.name }],
  },
  session: {
    get: async () => ({ agent: "test", location: { directory: root } }),
    context: async () => transcript,
    synthetic: async (notice) => {
      if (refuseNotice) throw new Error("fixture notice admission failure")
      notices.push(notice)
    },
    hook: async () => {},
  },
  permission: { assert: async (request) => { writes++; await onPermission?.(request) } },
})
assert.equal(command.name, "evospec.complete")
async function call(operation, revision, data = {}, sessionID = writer, history = []) {
  const args = { operation, expected_revision: revision, data }
  const id = `tool-${++seq}`, messageID = `message-${seq}`
  const frame = { type: "assistant", id: messageID, content: [{
    id, type: "tool", name: tool.name, state: { status: "running", input: args },
  }] }
  transcript = [...history, frame]
  const { content } = await tool.execute(args, { id, messageID, sessionID, agent: "test" })
  const result = JSON.parse(content)
  if (result.error) throw new Error(`${result.error.code}: ${result.error.detail}`)
  frame.content[0].state = { status: "completed", input: args, content: [{ type: "text", text: content }] }
  return { view: result.continuity, frame }
}
await Bun.write("receipt.txt", "A pre-existing artifact.")
const specify = async (title, revision) => (await call("specify", revision, {
  title, outcome: title, plan: "Confirm the receipt exists.",
  criteria: [{ description: "Receipt exists", check_kind: "artifact-present",
    check_target: "receipt.txt" }],
})).view
async function ready(title, revision) {
  const specified = await specify(title, revision)
   const feature_id = specified.feature.id
  const started = (await call("implement", specified.revision, { phase: "start", feature_id })).view
   const { id: mandate_id } = started.feature.mandate
   const [task] = started.feature.tasks, [criterion] = started.feature.criteria
  const selection = { feature_id, task_id: task.id, mandate_id }
  const begun = (await call("implement", started.revision, { ...selection, phase: "begin" })).view
  const reported = (await call("implement", begun.revision, {
    ...selection, phase: "report", result: "SUCCEEDED", report: "Receipt exists.",
  })).view
  const checked = (await call("verify", reported.revision, { ...selection, criterion_id: criterion.id })).view
  return { feature_id, mandate_id, revision: checked.revision }
}
const a = await ready("Feature A", 0)
const b = await ready("This Feature", a.revision)
const record = Bun.file(".evospec/continuity.json")
const complete = (text = "", history = [], sessionID = userSession) => {
  transcript = [...history]
  return command.execute({ sessionID, prompt: { text }, delivery: "steer" })
}
async function rejectsBeforeWrite(invoke) {
  const state = await record.text(), permissions = writes
  await assert.rejects(invoke(), /DECISION_AGREEMENT_REQUIRED/)
  assert.equal(writes, permissions)
  assert.equal(await record.text(), state)
}
await rejectsBeforeWrite(() => call("accept", b.revision, {
  feature_id: a.feature_id, mandate_id: a.mandate_id, reason: "Reported request.",
}, userSession, [{ type: "user", id: "reported", text: "Complete This Feature" }]))
await rejectsBeforeWrite(() => complete())
await rejectsBeforeWrite(() => complete("This Feature"))
await rejectsBeforeWrite(() => command.execute({ sessionID: userSession, prompt: { text: "" }, delivery: "queue" }))

const selected = await call("use", b.revision, { feature_id: a.feature_id }, userSession)
assert.equal(selected.view.selection_scope, "session")
const moved = (await call("use", selected.view.revision, { feature_id: b.feature_id, scope: "worktree" })).view
await rejectsBeforeWrite(() => complete("This Feature", [selected.frame]))
await rejectsBeforeWrite(() => complete(b.feature_id, [selected.frame]))

// Read-only operations, even review of another Feature, do not change selection.
// Planning the same Feature must not make a later explicit completion ambiguous.
const listed = await call("list", null, {}, userSession, [selected.frame])
assert.equal(listed.view.revision, moved.revision)
const reviewed = await call("review", listed.view.revision, { feature_id: b.feature_id }, userSession,
  [selected.frame, listed.frame])
assert.equal(reviewed.view.review_feature.id, b.feature_id)
const status = await call("status", null, {}, userSession, [selected.frame, listed.frame, reviewed.frame])
assert.equal(status.view.feature.id, a.feature_id)
const planned = await call("plan", status.view.revision, {
  feature_id: a.feature_id, plan: "Confirm the receipt exists.",
}, userSession, [selected.frame, listed.frame, reviewed.frame, status.frame])
assert.equal(planned.view.feature.id, a.feature_id)
const history = [selected.frame, listed.frame, reviewed.frame, status.frame, planned.frame]

const permissionBefore = writes
const stateBefore = await record.text()
onPermission = () => { transcript.push({ type: "user", id: "interrupted", text: "Stop" }) }
await assert.rejects(complete("", history), /STALE_REVISION/)
assert.equal(writes, permissionBefore + 1)
assert.equal(await record.text(), stateBefore)
assert.equal(notices.length, 0)
onPermission = async () => {
  onPermission = undefined
  const before = transcript
  await call("use", planned.view.revision, { feature_id: b.feature_id }, userSession)
  transcript = before
}
await assert.rejects(complete("", history), /STALE_REVISION/)
assert.equal(JSON.parse(await record.text()).acceptances?.length ?? 0, 0)
assert.equal(notices.length, 0)
let current = (await call("status", null, {}, userSession)).view
assert.equal(current.feature.id, b.feature_id)
const restored = await call("use", current.revision, { feature_id: a.feature_id }, userSession)

onPermission = (request) => {
  assert.equal(request.sessionID, userSession)
  assert.equal(request.source, undefined)
  assert.equal(JSON.parse(request.resources[0]).feature_id, a.feature_id)
  if (request.action === "evospec_continuity_close") throw new Error("close denied")
}
await assert.rejects(complete("", [restored.frame, ...history]), /close denied/)
current = (await call("status", null, {}, userSession)).view
const accepted = current.feature.acceptance
assert.equal(accepted.status, "CURRENT")
assert.equal(accepted.observed_message_id, undefined)
assert.equal(notices.length, 0)
onPermission = (request) => assert.equal(request.action, "evospec_continuity_close")
refuseNotice = true
await assert.rejects(complete(), /completion result.+did not confirm notice admission.+do not replay completion/)
refuseNotice = false
const closedWithoutNotice = await record.text()
const beforeNoticeRetry = writes
await complete()
assert.equal(await record.text(), closedWithoutNotice)
assert.equal(writes, beforeNoticeRetry)
onPermission = undefined
current = (await call("status", null, {}, userSession)).view
const closedA = (await call("review", current.revision, { feature_id: a.feature_id }, userSession)).view.review_feature
assert.equal(closedA.status, "CLOSED")
assert.equal(closedA.closure_history.at(-1).acceptance_id, accepted.id)
assert.equal(closedA.closure_history.at(-1).observed_message_id, undefined)
assert.equal((await call("review", current.revision, { feature_id: b.feature_id }, userSession)).view.review_feature.acceptance, null)
assert.equal(notices.at(-1).resume, true)

const receiptBefore = await Bun.file("receipt.txt").text()
await Bun.write("receipt.txt", "Changed after closure.")
const beforeStatus = writes
const closedStatus = (await call("status", null, {}, userSession)).view
const closedSummary = closedStatus.feature
assert.equal(closedSummary.status, "CLOSED")
assert.equal(closedSummary.acceptance.status, "CONSUMED")
assert.equal(closedSummary.previous_check_inputs_changed, undefined)
assert.equal(closedSummary.progress.tasks_accepted_at_close, 1)
assert.equal(closedSummary.progress.criteria_accepted_at_close, 1)
assert.equal(closedSummary.progress.criteria_checks_passed_at_close, 1)
assert.equal(closedSummary.progress.criteria_verified, 1)
assert.equal(closedSummary.tasks[0].status, "COMPLETED")
assert.equal(closedSummary.tasks[0].accepted_at_close, true)
assert.equal(closedSummary.criteria[0].evidence_status, "VERIFIED")
assert.equal(closedSummary.criteria[0].accepted_at_close, "CHECK_PASSED")
assert.equal(closedStatus.next_verification, undefined)
assert.equal((await call("resume", null, {}, userSession)).view.feature.status, "CLOSED")
assert.equal(writes, beforeStatus)
assert.equal(await record.text(), closedWithoutNotice)
await Bun.write("receipt.txt", receiptBefore)

const closedDirectory = JSON.parse(closedWithoutNotice).features[a.feature_id].directory
const closedTasksPath = `specs/${closedDirectory}/tasks.md`
const originalTasks = await Bun.file(closedTasksPath).text()
await Bun.write(closedTasksPath, originalTasks.replace("<!-- evospec-generated:start -->",
  `### \`T-follow-up\` — Follow-up work\n\n- Increment: none\n- Criteria: ${closedSummary.criteria[0].id}\n` +
  "- Depends on: none\n- Description:\n  Not part of the accepted scope.\n\n<!-- evospec-generated:start -->"))
await complete()
assert.match(notices.at(-1).text, /CLOSED · Tasks: 1 · Criteria: 1/)
assert.match(notices.at(-1).text, /Changed scope is not accepted; reopen explicitly/)
assert.equal(writes, beforeStatus)
assert.equal(await record.text(), closedWithoutNotice)
await Bun.write(closedTasksPath, originalTasks)

const closedSpecPath = `specs/${closedDirectory}/spec.md`
const originalSpec = await Bun.file(closedSpecPath).text()
const olderAcceptance = JSON.parse(closedWithoutNotice)
const oldAcceptance = olderAcceptance.acceptances.find((item) => item.feature_id === a.feature_id)
delete oldAcceptance.outcome_digest
const acceptedMandate = olderAcceptance.mandates[a.feature_id]
assert.equal(acceptedMandate.id, oldAcceptance.mandate_id)
olderAcceptance.mandate_history = [...(olderAcceptance.mandate_history ?? []), acceptedMandate]
delete olderAcceptance.mandates[a.feature_id]
await Bun.write(record, JSON.stringify(olderAcceptance))
const unchangedOutcome = (await call("status", null, {}, userSession)).view
assert.equal(unchangedOutcome.feature.historical_outcome_unknown, undefined)
assert.equal(unchangedOutcome.next_action, "No remaining work.")
await Bun.write(closedSpecPath, originalSpec.replace("## Outcome\n\nFeature A", "## Outcome\n\nRevised result"))
const revisedOutcome = (await call("status", null, {}, userSession)).view
assert.equal(revisedOutcome.feature.outcome, "Revised result")
assert.equal(revisedOutcome.feature.unaccepted_scope, true)
await complete()
assert.match(notices.at(-1).text, /Changed scope is not accepted/)

delete acceptedMandate.outcome_digest
const unknownOutcomeBytes = JSON.stringify(olderAcceptance)
await Bun.write(record, unknownOutcomeBytes)
const unknownOutcome = (await call("status", null, {}, userSession)).view
assert.equal(unknownOutcome.feature.historical_outcome_unknown, true)
assert.match(unknownOutcome.next_action, /current Outcome is not confirmed as accepted/)
await complete()
assert.match(notices.at(-1).text, /CLOSED · Tasks: 1 · Criteria: 1/)
assert.match(notices.at(-1).text, /current Outcome is not confirmed as accepted/)
assert.equal(notices.at(-1).text.includes("Changed scope"), false)
assert.equal(writes, beforeStatus)
assert.equal(await record.text(), unknownOutcomeBytes)
await Bun.write(closedSpecPath, originalSpec)

// A legacy closure stores exact criterion digests, but no accepted Task scope.
const legacy = JSON.parse(closedWithoutNotice)
const closure = legacy.closures.find((item) => item.feature_id === a.feature_id)
delete closure.acceptance_id
delete closure.basis_revision
delete closure.mandate_id
legacy.acceptances = legacy.acceptances.filter((item) => item.feature_id !== a.feature_id)
const legacyBytes = JSON.stringify(legacy)
await Bun.write(record, legacyBytes)
const legacyStatus = (await call("status", null, {}, userSession)).view
assert.equal(legacyStatus.feature.criteria[0].in_scope_at_close, true)
assert.equal(legacyStatus.feature.criteria[0].accepted_at_close, undefined)
assert.equal(legacyStatus.feature.criteria[0].evidence_status, "VERIFIED")
assert.equal(legacyStatus.feature.progress.criteria_checks_passed_at_close, undefined)
assert.deepEqual(legacyStatus.feature.historical_closure, { criterion_count: 1, task_count: null })
assert.match(legacyStatus.next_action, /Historical Task scope is unknown/)
await complete()
assert.match(notices.at(-1).text, /CLOSED · Tasks: unknown · Criteria: 1/)
assert.equal(notices.at(-1).text.includes("Changed scope"), false)
await Bun.write(closedSpecPath, originalSpec.replace("— Receipt exists",
  "— Receipt contains the initial values").replace("## Acceptance criteria\n\n",
  "## Acceptance criteria\n\n- `C-follow-up` — A separate requirement\n"))
const changedLegacy = (await call("status", null, {}, userSession)).view
assert.equal(changedLegacy.feature.unaccepted_scope, true)
assert.equal(changedLegacy.feature.progress.criteria_total, 2)
assert.equal(changedLegacy.feature.progress.criteria_verified, 0)
assert.equal(changedLegacy.feature.progress.criteria_accepted_at_close, undefined)
assert.deepEqual(changedLegacy.feature.historical_closure, { criterion_count: 1, task_count: null })
assert.deepEqual(changedLegacy.feature.criteria.map((item) => item.in_scope_at_close), [false, false])
assert.ok(changedLegacy.feature.criteria.every((item) => item.accepted_at_close === undefined))
const changed = changedLegacy.feature.criteria.find((item) => item.id === closedSummary.criteria[0].id)
assert.equal(changed.historical_evidence.historical_passed, true)
await complete()
assert.match(notices.at(-1).text, /CLOSED · Tasks: unknown · Criteria: 1/)
assert.match(notices.at(-1).text, /Changed scope is not accepted; reopen explicitly/)
assert.equal(writes, beforeStatus)
assert.equal(await record.text(), legacyBytes)
await Bun.write(closedSpecPath, originalSpec)
await Bun.write(record, closedWithoutNotice)

// A literal title or ID never overrides the selected Feature; explicit use does.
await rejectsBeforeWrite(() => complete("This Feature"))
await call("use", current.revision, { feature_id: b.feature_id }, userSession)
const spawn = Bun.spawn.bind(Bun), beforeUnknownNotice = notices.length
Object.defineProperty(Bun, "spawn", { value(command, options) {
  const child = spawn(command, options)
  if (!options.stdin) return child
  return { stderr: child.stderr, exited: child.exited, stdout: new ReadableStream({
    async start(controller) {
      const [payload, output] = await Promise.all([
        options.stdin.text(), new Response(child.stdout).text(),
      ])
      controller.enqueue(new TextEncoder().encode(JSON.parse(payload).operation === "close"
        ? '{"continuity":{"mode":"COMPOSED","revision":0}}' : output))
      controller.close()
    },
  }) }
} })
await assert.rejects(complete(), /Acceptance was confirmed; closure was not.+COMPLETION_OUTCOME_UNKNOWN/)
Object.defineProperty(Bun, "spawn", { value: spawn })
assert.equal(notices.length, beforeUnknownNotice, "an unconfirmed closure must not emit a success notice")
current = (await call("status", null, {}, userSession)).view
assert.equal(current.feature.status, "CLOSED")
const reopened = (await call("reopen", current.revision, {
  feature_id: b.feature_id, reason: "Start a separate cycle.",
})).view
assert.equal(reopened.feature.cycle, 2)
await rejectsBeforeWrite(() => complete("This Feature"))
await rejectsBeforeWrite(() => complete(b.feature_id))
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")

    def test_fresh_specify_requires_exact_read_error_revision_zero_and_normal_permission(self) -> None:
        with TemporaryDirectory(prefix="evospec-fresh-specify-") as temporary:
            root = Path(temporary)
            (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "fresh-specify-runner.ts"
            runner.write_text(
                '''import plugin from "./plugin.ts"

const definitions = [], permissions = [], requests = [], pending = []
let responses = []
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const runtime = {
  tool: {
    transform: async (callback) => callback({ add: (definition) => definitions.push(definition) }),
    list: async () => definitions.map((definition) => ({ id: definition.name })),
  },
  session: {
    get: async ({ sessionID }) => ({ location: { directory: process.cwd() }, sessionID }),
    hook: async () => {},
  },
  permission: { assert: async (request) => permissions.push(request) },
}
Object.defineProperty(Bun, "spawn", { value(command, options) {
  assert(options.cwd !== process.cwd()
    && command.includes("--root")
    && command[command.indexOf("--root") + 1] === process.cwd(),
  "each preflight and write executes against this session's exact root")
  const response = responses.shift()
  if (response === undefined) throw new Error("unexpected Core request")
  pending.push(options.stdin.text().then((text) => requests.push(JSON.parse(text))))
  return {
    stdout: new Blob([typeof response === "string" ? response : JSON.stringify(response)]).stream(),
    stderr: new Blob([""]).stream(),
    exited: Promise.resolve(0),
  }
} })
await plugin.setup(runtime)
const tool = definitions.find((definition) => definition.name === "evospec_continuity")
const context = {
  sessionID: "ses-fresh-specify", agent: "assistant",
  messageID: "msg-fresh-specify", id: "tool-fresh-specify",
  signal: new AbortController().signal,
}
const requestData = {
  title: "Fresh Feature", outcome: "Create a new Feature only on explicit request.",
  criteria: [], increments: [], tasks: [], plan: "",
}
const run = async (results, expectedRevision) => {
  responses = [...results]
  requests.length = 0
  permissions.length = 0
  pending.length = 0
  let error = null
  let value = null
  try {
    const args = { operation: "specify", data: requestData }
    if (expectedRevision !== undefined) args.expected_revision = expectedRevision
    value = await tool.execute(args, context)
  } catch (caught) { error = String(caught) }
  await Promise.all(pending)
  assert(responses.length === 0, "the adapter issues only the scripted Core requests")
  return { error, value, requests: [...requests], permissions: [...permissions] }
}
const notInitialized = {
  error: {
    code: "CONTINUITY_NOT_INITIALIZED",
    detail: "use explicit specify, approved Constitution creation, or approved adoption to initialize Composed continuity",
  },
}
const accepted = await run([notInitialized, { continuity: { mode: "COMPOSED", revision: 1 } }], 0)
assert(accepted.error === null && JSON.parse(accepted.value.content).continuity.revision === 1,
  "the exact fresh status result permits an explicitly requested revision-zero specify")
assert(accepted.requests.map((item) => item.operation).join(",") === "status,specify"
  && accepted.requests[0].expected_revision === null
  && accepted.requests[1].expected_revision === 0,
"the tool performs a diagnostic status read before the revision-zero write")
assert(accepted.permissions.length === 1
  && accepted.permissions[0].action === "evospec_continuity_write"
  && JSON.parse(accepted.permissions[0].resources[0]).operation === "specify",
"fresh specify uses the ordinary host write permission exactly once")
const existing = await run([
  { continuity: { mode: "COMPOSED", revision: 7 } },
  { continuity: { mode: "COMPOSED", revision: 8 } },
], 7)
assert(existing.error === null && existing.requests.map((item) => item.operation).join(",") === "status,specify"
  && existing.requests[1].expected_revision === 7
  && existing.permissions.length === 1,
"an already-composed worktree still specifies against its exact current revision")

for (const [label, result, revision] of [
  ["missing expected revision", notInitialized, undefined],
  ["wrong expected revision", notInitialized, 1],
  ["mixed authority", { error: { code: "MIXED_AUTHORITY", detail: "mixed" } }, 0],
  ["wrong initialization detail", {
    error: { code: "CONTINUITY_NOT_INITIALIZED", detail: "not a Core fresh-state result" },
  }, 0],
  ["missing result", {}, 0],
  ["incomplete projection", { continuity: { mode: "COMPOSED" } }, 0],
  ["conflicting projection", { continuity: { mode: "COMPOSED", revision: 4, status: "DOCUMENT_CONFLICT" } }, 4],
]) {
  const attempt = await run([result], revision)
  assert(attempt.error !== null && attempt.permissions.length === 0
    && attempt.requests.map((item) => item.operation).join(",") === "status",
  `${label} fails closed before permission or specify`)
}
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(completed.returncode, 0, f"{completed.stderr}\n{completed.stdout}")











    def test_composed_plugin_binds_verification_to_the_targeted_core_basis(self) -> None:
        with TemporaryDirectory(
            prefix="evospec-continuity-host-gate-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            workspace = Path(temporary)
            root = workspace / "project"
            root.mkdir()
            verification_environment = workspace / "consumer-venv"
            alternate_environment = workspace / "alternate-consumer-venv"
            _consumer_venv(verification_environment)
            _consumer_venv(alternate_environment, copy_executable=True)
            (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "continuity-runner.ts"
            runner.write_text(
                '''import { appendFileSync, realpathSync } from "node:fs"
import { resolve } from "node:path"
import plugin from "./plugin.ts"

const definitions = []
const permissionRequests = []
const protocolRequests = []
const testCommands = []
const pendingReads = []
let coreRevision = 10
let changeCriterionDuringTest = false
let driftRevisionDuringTest = false
let testExitStatus = 0
let scenarioOperations = []
let scenarioCursor = 0
let protocolCallCount = 0
let onPermission, onPreflight, preflightError
let location = process.cwd()
const preflight = "verify_preflight"
const featureID = "F-00000000000000000000000000000001"
const criterionID = "C-00000000000000000000000000000002"
const taskID = "T-00000000000000000000000000000003"
const criterion = {
  id: criterionID,
  digest: "a".repeat(64),
  check_kind: "python-unittest",
  check_target: "tests.test_continuity",
}
const state = (revision) => ({
  mode: "COMPOSED",
  revision,
  selected_feature_id: featureID,
  execution: null,
  features: [{
    id: featureID,
    status: "OPEN",
    criteria: [criterion],
    tasks: [{ id: taskID, criteria_ids: [criterionID] }],
  }],
})
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const beginScenario = (operations, { changeCriterion = false, driftRevision = false, error = null, preflightHook = null } = {}) => {
  scenarioOperations = operations
  scenarioCursor = 0
  changeCriterionDuringTest = changeCriterion
  driftRevisionDuringTest = driftRevision
  preflightError = error
  onPreflight = preflightHook
}
const runtime = {
  tool: {
    transform: async (callback) => callback({ add: (definition) => definitions.push(definition) }),
    list: async () => definitions.map((definition) => ({ id: definition.name })),
  },
  session: {
    get: async ({ sessionID }) => {
      assert(sessionID === "ses-continuity", "continuity uses the executing session")
      return { location: { directory: location } }
    },
    hook: async () => {},
  },
  permission: {
    assert: async (request) => {
      permissionRequests.push(request)
      onPermission?.()
    },
  },
}
await plugin.setup(runtime)
const tool = definitions.find((definition) => definition.name === "evospec_continuity")
assert(tool, "the composed typed tool is registered")
assert(tool.input.additionalProperties === false, "the composed tool rejects undeclared arguments")
assert(tool.input.properties.operation.enum.includes("verify"), "the composed operation surface is explicit")
assert(JSON.stringify(tool.input.properties.data.properties.mode.enum) === '["ALL","PARTIAL"]'
  && tool.input.properties.data.properties.task_ids.type === "array"
  && tool.input.properties.data.properties.increment_ids.type === "array",
"the packaged implementation schema exposes exact full and Task/Increment-bounded modes")
assert(!tool.input.properties.operation.enum.includes("reconcile")
  && tool.input.properties.operation.enum.includes("upgrade_markdown"),
"the typed adapter retains legacy upgrade without a separate Markdown admission operation")
assert(tool.input.properties.data.properties.retire_ids === undefined
  && tool.input.properties.data.properties.reopen_feature_id === undefined,
"Markdown does not require caller-supplied retirement and reopen metadata")
assert(tool.input.properties.data.properties.publication_resolution.pattern
  === "^pubres-v1-[0-9a-f]{64}$"
  && tool.input.properties.data.properties.preserve_current_paths.type === "array"
  && tool.input.properties.data.properties.preserve_current_paths.items.type === "string"
  && tool.input.properties.data.properties.preserve_current_paths.minItems === 1
  && tool.input.properties.data.properties.preserve_current_paths.maxItems === 4001,
"pending-publication recovery exposes the exact Core token and bounded path-list shape")
assert(tool.input.properties.data.properties.input_snapshot_before === undefined
  && tool.input.properties.data.properties.input_snapshot_after === undefined,
"input snapshots are not caller-supplied tool arguments")
Object.defineProperty(Bun, "spawn", { value(command, options) {
  if (options.stdin !== undefined) {
    assert(options.cwd !== process.cwd() && command[command.indexOf("--root") + 1] === process.cwd(),
      "Core takes the session root explicitly without starting there")
    const slot = protocolCallCount++
    const operation = scenarioOperations[scenarioCursor++]
    assert(operation, "the plugin made only expected Core requests")
    const read = options.stdin.text().then((text) => {
      const request = JSON.parse(text)
      protocolRequests[slot] = request
      assert(request.operation === operation, "the exact expected Core operation was used")
    })
    pendingReads.push(read)
    const revision = operation === "verify" ? coreRevision + 1 : coreRevision
    const continuity = operation === preflight ? {
      mode: "COMPOSED", revision, feature_id: featureID, feature_cycle: 1, task_id: taskID,
       task_digest: "c".repeat(64), criterion_id: criterionID, criterion_digest: criterion.digest,
       outcome_digest: "d".repeat(64),
       mandate_id: null, check_kind: criterion.check_kind, check_target: criterion.check_target,
     } : state(revision)
     if (operation === "verify") coreRevision = revision
    const reply = operation === preflight && preflightError !== null
      ? { error: { code: "INVALID_REQUEST", detail: preflightError } } : { continuity }
    return {
      stdout: new ReadableStream({ async start(controller) {
        await read
         if (operation === preflight) onPreflight?.()
        controller.enqueue(new TextEncoder().encode(JSON.stringify(reply)))
        controller.close()
      } }),
      stderr: new Blob([""]).stream(),
      exited: Promise.resolve(0),
    }
  }
  assert(options.cwd === process.cwd(), "the approved consumer check runs in the session root")
  testCommands.push(command)
  if (changeCriterionDuringTest) criterion.digest = "e".repeat(64)
  if (driftRevisionDuringTest) coreRevision += 1
  return {
    stdout: new Blob(["focused check output"]).stream(),
    stderr: new Blob([""]).stream(),
    exited: Promise.resolve(testExitStatus),
  }
} })
const context = {
  sessionID: "ses-continuity",
  agent: "agent",
  messageID: "msg-continuity",
  id: "tool-continuity",
  signal: new AbortController().signal,
}
beginScenario(["status"])
await tool.execute({ operation: "status" }, context)
assert(permissionRequests.length === 0, "read-only status does not request write permission")
for (const data of [{}, { feature_id: "  " }]) {
  beginScenario(["reopen"])
  const permissionCount = permissionRequests.length
  const protocolCount = protocolRequests.length
  let rejected = false
  try {
    await tool.execute({ operation: "reopen", expected_revision: 10, data }, context)
  } catch (error) {
    rejected = String(error).includes("nonblank feature_id")
  }
  await Promise.all(pendingReads)
  assert(rejected && permissionRequests.length === permissionCount
    && protocolRequests.length === protocolCount,
  "reopen without an explicit Feature is rejected before permission or Core state")
}
beginScenario([preflight], { error: "Task must be linked" })
let unlinkedTaskRejected = false
try {
  await tool.execute({
    operation: "verify",
    expected_revision: 10,
    data: {
      feature_id: featureID,
      criterion_id: criterionID,
      task_id: "T-00000000000000000000000000000004",
    },
  }, context)
} catch (error) {
  unlinkedTaskRejected = String(error).includes("linked")
}
await Promise.all(pendingReads)
assert(unlinkedTaskRejected && permissionRequests.length === 0 && testCommands.length === 0,
"an unlinked Task cannot request permission or execute a check")
const activation = process.env.VIRTUAL_ENV
process.env.VIRTUAL_ENV = process.cwd()
beginScenario([preflight])
let inProjectInterpreterRejected = false
try {
  await tool.execute({
    operation: "verify", expected_revision: 10,
    data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
  }, context)
} catch (error) {
  inProjectInterpreterRejected = String(error).includes("outside the session repository")
} finally {
  process.env.VIRTUAL_ENV = activation
}
assert(inProjectInterpreterRejected && permissionRequests.length === 0 && testCommands.length === 0,
  "an activated path inside the project may not supply an interpreter")
beginScenario([preflight, preflight, preflight, "verify"])
const passed = JSON.parse((await tool.execute({
  operation: "verify",
  expected_revision: 10,
  data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
}, context)).content)
await Promise.all(pendingReads)
assert(passed.check.result === "CHECK_RECORDED_PASS", "an unchanged target permits a recorded check")
assert(passed.check.stdout === "focused check output" && passed.check.stderr === "",
  "the deterministic check output is captured before its evidence digest is recorded")
const passReceipt = protocolRequests.find((request) => request.operation === "verify")
assert(passReceipt.expected_revision === 10
  && passReceipt.data.task_id === taskID
  && passReceipt.data.verification_basis.task_digest === "c".repeat(64)
  && passReceipt.data.verification_basis.criterion_digest === criterion.digest
  && passReceipt.data.verification_basis.outcome_digest === "d".repeat(64),
"Core receipt carries the linked Task and exact targeted basis")
assert(permissionRequests.length === 1
  && permissionRequests[0].action === "evospec_continuity_verify",
"criterion execution passes through the host permission API")
const permissionResource = JSON.parse(permissionRequests[0].resources[0])
assert(permissionResource.repository_root === process.cwd()
  && permissionResource.task_id === taskID
  && JSON.stringify(permissionResource.command) === JSON.stringify(testCommands[0])
  && permissionResource.resolved_executable === realpathSync(testCommands[0][0])
  && /^[0-9a-f]{64}$/.test(permissionResource.executable_sha256),
"the permission resource binds the executing repository, linked Task, resolved interpreter and ordered argv")
assert(testCommands.length === 1, "only the allow-listed criterion command executes")

beginScenario([preflight, preflight, preflight], { changeCriterion: true })
let scopeChangeRejected = false
try {
  await tool.execute({
    operation: "verify",
    expected_revision: 11,
    data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
  }, context)
} catch (error) {
  scopeChangeRejected = String(error).includes("STALE_CRITERION")
}
await Promise.all(pendingReads)
assert(scopeChangeRejected, "same-revision criterion changes refuse the check receipt")
assert(protocolRequests.filter((request) => request.operation === "verify").length === 1,
"changed inputs are never sent to Core as a receipt")

beginScenario([preflight, preflight, preflight, "verify"], { driftRevision: true })
const unchanged = JSON.parse((await tool.execute({
  operation: "verify",
  expected_revision: 11,
  data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
}, context)).content)
await Promise.all(pendingReads)
assert(unchanged.check.result === "CHECK_RECORDED_PASS"
  && protocolRequests.at(-1).expected_revision === 12 && coreRevision === 13,
"unrelated revision advances do not invalidate an unchanged target; the write still uses current CAS")
beginScenario(["upgrade_markdown"])
await tool.execute({
  operation: "upgrade_markdown",
  expected_revision: coreRevision,
  data: {},
}, context)
await Promise.all(pendingReads)
const publicationResolution = "pubres-v1-" + "e".repeat(64)
const preserveCurrentPaths = ["specs/001-feature/decisions.md"]
beginScenario(["resume"])
await tool.execute({
  operation: "resume",
  expected_revision: coreRevision,
  data: {
    publication_resolution: publicationResolution,
    preserve_current_paths: preserveCurrentPaths,
  },
}, context)
await Promise.all(pendingReads)
assert(permissionRequests.length === 5
  && permissionRequests[4].action === "evospec_continuity_write",
"explicit publication resolution retains the existing host permission boundary")
const recoveryPermission = JSON.parse(permissionRequests[4].resources[0])
assert(recoveryPermission.repository_root === process.cwd()
  && recoveryPermission.operation === "resume",
"publication resolution permission is bound to the executing repository and operation")
const recoveryRequest = protocolRequests[protocolRequests.length - 1]
assert(recoveryRequest.action === "continuity"
  && recoveryRequest.operation === "resume"
  && recoveryRequest.expected_revision === coreRevision
  && recoveryRequest.session_id === context.sessionID
  && recoveryRequest.data.publication_resolution === publicationResolution
  && JSON.stringify(recoveryRequest.data.preserve_current_paths)
    === JSON.stringify(preserveCurrentPaths),
"the adapter delegates the exact opaque resolution token and path list to Core")
assert(permissionRequests.slice(3).every((request) => request.action === "evospec_continuity_write"),
"legacy upgrade and resume both pass through host write permission")
assert(protocolRequests.slice(-2).map((request) => request.operation).join(",")
  === "upgrade_markdown,resume",
"the typed plugin forwards document recovery operations through the provider-neutral protocol")
assert(testCommands.length === 3, "each authorized scenario runs only its allow-listed command")
assert(permissionRequests.slice(0, 3).every((request) =>
  request.action === "evospec_continuity_verify"),
"each verification attempt passes through host permission")
await Promise.all(pendingReads)
assert(!protocolRequests.some((request) => request.operation === "input_snapshot"),
"verification makes no repository snapshot requests")
beginScenario(["reopen"])
await tool.execute({
  operation: "reopen",
  expected_revision: coreRevision,
  data: { feature_id: featureID, reason: "A follow-up cycle was requested." },
}, context)
await Promise.all(pendingReads)
const explicitReopenPermission = permissionRequests[permissionRequests.length - 1]
const explicitReopenResource = JSON.parse(explicitReopenPermission.resources[0])
const explicitReopenRequest = protocolRequests[protocolRequests.length - 1]
assert(explicitReopenPermission.action === "evospec_continuity_write"
  && explicitReopenResource.feature_id === featureID
  && explicitReopenRequest.operation === "reopen"
  && explicitReopenRequest.data.feature_id === featureID,
"an explicitly targeted reopen retains the existing permission and Core route")
testExitStatus = 1
beginScenario([preflight, preflight, preflight, "verify"])
const failed = JSON.parse((await tool.execute({
  operation: "verify",
  expected_revision: coreRevision,
  data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
}, context)).content)
await Promise.all(pendingReads)
assert(failed.check.result === "CHECK_RECORDED_FAIL" && failed.check.exit_code === 1,
  "the adapter reports a real nonzero process result as a failed check")
const failedReceipt = protocolRequests.filter((request) => request.operation === "verify").at(-1)
assert(failedReceipt.data.exit_code === 1
  && permissionRequests.at(-1).action === "evospec_continuity_verify",
"the nonzero result is forwarded only after the adapter's mocked host permission call")

const blockedCheck = async (operations, callback, expected) => {
  await Promise.all(pendingReads)
  const before = { commands: testCommands.length, requests: protocolRequests.length,
    permissions: permissionRequests.length, revision: coreRevision }
  beginScenario(operations)
  onPermission = callback
  let rejected = false
  try {
    await tool.execute({
      operation: "verify", expected_revision: coreRevision,
      data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
    }, context)
  } catch (error) {
    rejected = String(error).includes(expected)
  } finally {
    onPermission = undefined
  }
  await Promise.all(pendingReads)
  assert(rejected && permissionRequests.length === before.permissions + 1
    && testCommands.length === before.commands && coreRevision === before.revision
    && JSON.stringify(protocolRequests.slice(before.requests).map((request) => request.operation))
      === JSON.stringify(operations),
  "denial or a changed interpreter stops the command and the Core write")
  return JSON.parse(permissionRequests.at(-1).resources[0])
}
const deny = () => { throw new Error("SIMULATED_HOST_DENIED") }
const blockedTarget = "tests.test_alternate"
const originalTarget = criterion.check_target
criterion.check_target = blockedTarget
const alternateArgv = await blockedCheck([preflight], deny, "SIMULATED_HOST_DENIED")
criterion.check_target = originalTarget
assert(alternateArgv.resolved_executable === permissionResource.resolved_executable
  && JSON.stringify(alternateArgv.command.slice(0, -1)) === JSON.stringify(permissionResource.command.slice(0, -1))
  && alternateArgv.command.at(-1) === blockedTarget,
"the host resource preserves a different approved module as a distinct ordered argument")
const alternateVenv = process.env.EVOSPEC_FIXTURE_ALT_VENV
const alternatePython = resolve(realpathSync(alternateVenv),
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python")
process.env.VIRTUAL_ENV = alternateVenv
const alternateInterpreter = await blockedCheck([preflight], deny, "SIMULATED_HOST_DENIED")
process.env.VIRTUAL_ENV = activation
assert(alternateInterpreter.command[0] === alternatePython
  && alternateInterpreter.resolved_executable === realpathSync(alternatePython)
  && alternateInterpreter.resolved_executable !== permissionResource.resolved_executable
  && JSON.stringify(alternateInterpreter.command.slice(1)) === JSON.stringify(permissionResource.command.slice(1)),
"two interpreter selections produce distinct resources for the same criterion and test arguments")
const changedAfterApproval = await blockedCheck([preflight], () => {
  process.env.VIRTUAL_ENV = alternateVenv
}, "interpreter changed after permission")
process.env.VIRTUAL_ENV = activation
assert(JSON.stringify(changedAfterApproval) === JSON.stringify({ ...permissionResource, expected_revision: coreRevision }),
  "the original resource is approved, not the interpreter substituted after permission")
process.env.VIRTUAL_ENV = alternateVenv
await blockedCheck([preflight], () => {
  appendFileSync(alternatePython, "fixture substitution")
}, "interpreter changed after permission")
process.env.VIRTUAL_ENV = activation

for (const movedOn of [1, 2]) {
  const operations = movedOn === 1 ? [preflight, preflight] : [preflight, preflight, preflight]
  const before = { launches: testCommands.length, receipts: protocolRequests.filter(({ operation }) => operation === "verify").length }
  let preflights = 0, rejected = false
  beginScenario(operations, { preflightHook: () => {
    if (++preflights === movedOn + 1) location = resolve(process.cwd(), "..")
  } })
  try {
    await tool.execute({
      operation: "verify", expected_revision: coreRevision,
      data: { feature_id: featureID, criterion_id: criterionID, task_id: taskID },
    }, context)
  } catch (error) {
    rejected = String(error).includes("repository changed during verification")
  } finally {
    location = process.cwd()
  }
  await Promise.all(pendingReads)
  assert(rejected && scenarioCursor === operations.length
    && testCommands.length === before.launches + movedOn - 1
    && protocolRequests.filter(({ operation }) => operation === "verify").length === before.receipts,
    "a move during the pre-check snapshot prevents launch; a move during the post-check snapshot prevents a receipt")
}
''',
                encoding="utf-8",
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)), cwd=root, capture_output=True, text=True, check=False,
                env=os.environ | {
                    "VIRTUAL_ENV": str(verification_environment),
                    "EVOSPEC_FIXTURE_ALT_VENV": str(alternate_environment),
                },
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_composed_all_plugin_executes_one_mandate_through_protocol_and_core(self) -> None:
        self._run_composed_plugin_fixture()

    def test_composed_python_criterion_records_cold_cache_result(self) -> None:
        self._run_composed_plugin_fixture(python_criterion="cold")

    def test_composed_python_criterion_records_despite_unrelated_edit_during_check(self) -> None:
        self._run_composed_plugin_fixture(python_criterion="drift")

    def test_composed_python_criterion_records_stable_failure(self) -> None:
        self._run_composed_plugin_fixture(python_criterion="fail")

    def _run_composed_plugin_fixture(
        self, *, python_criterion: Literal["cold", "drift", "fail"] | None = None,
    ) -> None:
        source_root = Path(__file__).resolve().parents[1]
        efficiency_metrics = (
            not python_criterion and os.environ.get("EVOSPEC_EXECUTION_EFFICIENCY_METRICS") == "1"
        )
        fixture_started = time.perf_counter()
        with TemporaryDirectory(
            prefix="evospec-ac1-composed-all-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            workspace = Path(temporary)
            root = workspace
            if python_criterion:
                root = workspace / "project"
                root.mkdir()
                _consumer_venv(workspace / "consumer-venv")
            tests = root / "tests"
            tests.mkdir()
            if python_criterion:
                (tests / "__init__.py").write_text("", encoding="utf-8")
                (root / "profile_component.py").write_text(
                    'def render_profile(name):\n    return f"<label>{name}</label>"\n',
                    encoding="utf-8",
                )
                expected = "<label>Wrong</label>" if python_criterion == "fail" else "<label>Ari</label>"
                test_source = f'''import unittest
from pathlib import Path

from consumer_fixture_dependency import PROFILE_NAME
from profile_component import render_profile


class ProfileComponentTests(unittest.TestCase):
    def test_name_label(self):
        self.assertEqual(render_profile(PROFILE_NAME), "{expected}")
'''
                if python_criterion == "drift":
                    test_source += '''        with Path("profile_component.py").open("a", encoding="utf-8") as source:
            source.write("\\n# fixture input edited during criterion\\n")
'''
                (tests / "test_profile_component.py").write_text(test_source, encoding="utf-8")
            (root / "index.html").write_text(
                '<!doctype html><button class="add-button">Add task</button>\n',
                encoding="utf-8",
            )
            (root / "external-correction.txt").write_text(
                "before isolated external correction\n", encoding="utf-8",
            )
            (tests / "app-test-helper.mjs").write_text(
                '''import { readFileSync } from "node:fs"
import vm from "node:vm"

export function loadApp(storage = new Map()) {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8")
  const match = /<script>([\\s\\S]*?)<\\/script>/.exec(html)
  if (!match) throw new Error("the temporary app has no executable task store")
  const context = vm.createContext({
    localStorage: {
      getItem: (key) => storage.has(key) ? storage.get(key) : null,
      setItem: (key, value) => storage.set(key, String(value)),
    },
  })
  vm.runInContext(match[1], context)
  return context.taskApp
}
''',
                encoding="utf-8",
            )
            test_sources = {
                "create-list.test.mjs": '''import assert from "node:assert/strict"
import test from "node:test"
import { loadApp } from "./app-test-helper.mjs"

test("tasks can be created and listed", () => {
  const app = loadApp()
  const id = app.add("Write the release note")
  assert.equal(app.list().length, 1)
  assert.equal(app.list()[0].id, id)
  assert.equal(app.list()[0].title, "Write the release note")
})
''',
                "persistence.test.mjs": '''import assert from "node:assert/strict"
import test from "node:test"
import { loadApp } from "./app-test-helper.mjs"

test("tasks survive reload and malformed stored bytes fail closed", () => {
  const storage = new Map()
  const first = loadApp(storage)
  first.add("Keep this task")
  const reloaded = loadApp(storage)
  assert.equal(reloaded.list()[0].title, "Keep this task")
  storage.set("evospec-task-fixture", "{malformed")
  assert.equal(loadApp(storage).list().length, 0)
})
''',
                "complete.test.mjs": '''import assert from "node:assert/strict"
import test from "node:test"
import { loadApp } from "./app-test-helper.mjs"

test("completion is retained after reload", () => {
  const storage = new Map()
  const app = loadApp(storage)
  const id = app.add("Complete one task")
  app.complete(id)
  assert.equal(loadApp(storage).list()[0].completed, true)
})
''',
                "filter.test.mjs": '''import assert from "node:assert/strict"
import test from "node:test"
import { loadApp } from "./app-test-helper.mjs"

test("active and completed tasks can be filtered", () => {
  const app = loadApp()
  const active = app.add("Still active")
  const completed = app.add("Already complete")
  app.complete(completed)
  assert.deepEqual(JSON.parse(JSON.stringify(app.list("active"))).map((item) => item.id), [active])
  assert.deepEqual(JSON.parse(JSON.stringify(app.list("completed"))).map((item) => item.id), [completed])
})
''',
                "delete-completed.test.mjs": '''import assert from "node:assert/strict"
import test from "node:test"
import { loadApp } from "./app-test-helper.mjs"

test("completed tasks can be deleted without deleting active tasks", () => {
  const app = loadApp()
  const active = app.add("Still active")
  const completed = app.add("Ready to delete")
  app.complete(completed)
  app.deleteCompleted()
  assert.deepEqual(JSON.parse(JSON.stringify(app.list())).map((item) => item.id), [active])
  assert.deepEqual(JSON.parse(JSON.stringify(app.list("completed"))), [])
})
''',
                "blue-button.test.mjs": '''import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

test("the Add button remains blue in the page source", () => {
  const html = readFileSync("index.html", "utf8")
  assert.match(html, /class="add-button"/)
  assert.match(html, /\\.add-button\\s*\\{[^}]*background:\\s*#1565c0/i)
})
''',
            }
            for name, content in test_sources.items():
                (tests / name).write_text(content, encoding="utf-8")
            (root / "plugin.ts").write_text(_resources()[PLUGIN], encoding="utf-8")
            runner = root / "ac1-runner.ts"
            runner.write_text(
                '''import { existsSync, realpathSync } from "node:fs"
import { resolve } from "node:path"
import plugin from "./plugin.ts"

const definitions = []
const permissions = []
const protocolRequests = []
const pendingReads = []
const pendingCoreOutputCounts = []
const checks = []
const nativeSpawn = Bun.spawn.bind(Bun)
const pythonCriterion = Bun.argv[2]
const pythonChecks = []
let corePython
const efficiencyMetrics = process.env.EVOSPEC_EXECUTION_EFFICIENCY_METRICS === "1"
const measurementStartedAt = performance.now()
let scriptedToolInvocations = 0
let coreProcessCount = 0
let coreInputBytes = 0
let coreOutputBytes = 0
let nodeVerificationProcesses = 0
const assert = (condition, message) => { if (!condition) throw new Error(message) }
let activeSession = "ses-ac1-primary"
let toolNumber = 0
let denyNextPermission = false
let transcript = []
let completeCommand
let reviewTurn = []
const tool = {
  get context() {
    const sessionID = activeSession
    const number = ++toolNumber
    return {
      sessionID,
      agent: "assistant",
      messageID: `msg-${sessionID}`,
      id: `tool-${number}`,
      signal: new AbortController().signal,
    }
  },
}
const runtime = {
  command: { transform: async (register) => register({ add: (command) => {
    if (command.name === "evospec.complete") completeCommand = command
  } }) },
  tool: {
    transform: async (callback) => callback({
      add: (definition) => definitions.push(definition),
    }),
    list: async () => definitions.map((definition) => ({ id: definition.name })),
  },
  session: {
    get: async ({ sessionID }) => {
      assert(sessionID === activeSession, "adapter uses the executing simulated session")
      return { agent: "assistant", location: { directory: process.cwd() } }
    },
    context: async () => transcript,
    synthetic: async () => {},
    hook: async () => {},
  },
  permission: {
    assert: async (request) => {
      permissions.push(request)
      const operation = JSON.parse(request.resources[0]).operation
      assert(request.sessionID === activeSession && request.agent === "assistant" &&
        (["accept", "close"].includes(operation) ? request.source === undefined :
        request.source?.type === "tool"
        && request.source.messageID === `msg-${activeSession}`
        && typeof request.source.id === "string"),
      "permission uses the exact session, with tool provenance only for tool calls")
      if (denyNextPermission) throw new Error("SIMULATED_HOST_DENIED")
    },
  },
}
Object.defineProperty(Bun, "spawn", {
  value(command, options) {
    const isCoreProtocol = options?.stdin !== undefined
    if (pythonCriterion && isCoreProtocol) {
      corePython = command[0]
    }
    if (pythonCriterion && command.at(-1) === "tests.test_profile_component") {
      // Start with ordinary Python cache settings, even when the outer suite suppresses caches.
      const env = { ...process.env }
      for (const key of Object.keys(env)) {
        if (["PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"].includes(key.toUpperCase())) delete env[key]
      }
      const child = nativeSpawn(command, { ...options, env: { ...env, ...options.env } })
      pythonChecks.push({ command, exited: child.exited })
      return child
    }
    if (options?.stdin !== undefined) {
      const slot = protocolRequests.length
      protocolRequests.push(null)
      pendingReads.push(options.stdin.text().then((text) => {
        protocolRequests[slot] = JSON.parse(text)
        if (efficiencyMetrics && isCoreProtocol) {
          coreInputBytes += new TextEncoder().encode(text).byteLength
        }
      }))
    }
    if (Array.isArray(command) && command[1] === "--test") {
      checks.push(command.at(-1))
      if (efficiencyMetrics) nodeVerificationProcesses += 1
    }
    // This lifecycle fixture asserts detailed Core histories. The calculator fixture covers the default compact wire.
    if (!efficiencyMetrics || !isCoreProtocol) {
      return nativeSpawn(command.filter((arg) => arg !== "--opencode-compact"), options)
    }
    coreProcessCount += 1
    const measuredCommand = [
      command[0], "-m", "tests.measure_execution_efficiency",
      "--core-worker", ...command.slice(command.indexOf("--root")),
    ]
    const child = nativeSpawn(measuredCommand, { ...options, cwd: process.cwd(),
      env: { ...options.env, PYTHONPATH: process.env.PYTHONPATH, PYTHONDONTWRITEBYTECODE: "1" } })
    const [consumer, observer] = child.stdout.tee()
    pendingCoreOutputCounts.push(
      new Response(observer).arrayBuffer().then((bytes) => {
        coreOutputBytes += bytes.byteLength
      }),
    )
    return new Proxy(child, {
      get(target, property) {
        if (property === "stdout") return consumer
        return Reflect.get(target, property, target)
      },
    })
  },
})
await plugin.setup(runtime)
const continuityTool = definitions.find((definition) => definition.name === "evospec_continuity")
assert(continuityTool, "the real packaged composed adapter is registered")
assert(continuityTool.input.properties.data.properties.phase.enum.includes("start"),
  "the adapter schema exposes the one-time mandate start")
assert(["review_decision", "reopen"].every((operation) =>
  continuityTool.input.properties.operation.enum.includes(operation)),
"Core's review and reopening remain typed adapter actions")
assert(!["accept", "close"].some((operation) => continuityTool.input.properties.operation.enum.includes(operation))
  && ["artifact-present", "review"].every((kind) =>
    continuityTool.input.properties.data.properties.check_kind.enum.includes(kind)),
"accept and close are command-only; artifact and review criteria remain supported")
const taskEventSchema = continuityTool.input.properties.data.properties
// Inspect registration separately; direct execute below does not exercise native schema validation.
assert(taskEventSchema.task_event.enum.includes("REOPENED") && taskEventSchema.evidence_ref.type === "string",
  "the registered schema exposes Task reopening and its evidence reference")
const context = () => tool.context
const complete = async (id) => {
  let target = await call("status", undefined)
  assert(target.selected_feature_id === id, "the session displays the intended completion target")
  if (target.selection_scope !== "session") {
    target = await call("use", target.revision, { feature_id: id })
  }
  assert(target.selection_scope === "session" && target.selected_feature_id === id,
    "completion uses the explicit session selection")
  await completeCommand.execute({ sessionID: activeSession, prompt: { text: "" }, delivery: "steer" })
  return call("status", undefined)
}
const call = async (operation, expectedRevision, data = {}) => {
  if (efficiencyMetrics) scriptedToolInvocations += 1
  const args = {
    operation,
    ...(expectedRevision === undefined ? {} : { expected_revision: expectedRevision }),
    data,
  }
  const caller = context()
  const active = { type: "assistant", id: caller.messageID, content: [{
    type: "tool", name: continuityTool.name, id: caller.id, state: { status: "running", input: args },
  }] }
  if (operation === "review_decision") {
    transcript = [...reviewTurn, active]
  }
  const result = await continuityTool.execute(args, caller)
  const response = JSON.parse(result.content)
  if (response.error) throw new Error(`${response.error.code}: ${response.error.detail}`)
  const continuity = response.core?.continuity ?? response.continuity
  assert(continuity && typeof continuity.revision === "number",
    `the real provider-neutral protocol returned Core continuity for ${operation}`)
  if (operation === "status" && continuity.feature_context) transcript = [
    { ...active, content: [{ ...active.content[0], state: {
      status: "completed", input: args, content: [{ type: "text", text: result.content }],
    } }] },
    { type: "assistant", id: `display-${caller.id}`, content: [{ type: "text", text: continuity.feature_context.text }] },
  ]
  return continuity
}
if (pythonCriterion) {
  const target = "tests.test_profile_component"
  const created = await call("specify", 0, {
    title: "Profile label",
    outcome: "Label the displayed profile name.",
    criteria: [{
      description: "The profile displays the labelled name.",
      check_kind: "python-unittest", check_target: target,
    }],
    increments: [{ title: "Profile", outcome: "Label the profile name." }],
    tasks: [{
      title: "Label the profile name", description: "Render the labelled profile name.",
      increment_index: 0, criteria: [0], depends_on: [],
    }],
  })
  const feature = created.selected_feature
  const data = { feature_id: feature.id, task_id: feature.tasks[0].id }
  const started = await call("implement", created.revision, { ...data, phase: "begin" })
  const reported = await call("implement", started.revision, {
    ...data, phase: "report", result: "SUCCEEDED", report: "Profile label implemented.",
  })
  const verifyArgs = {
    operation: "verify", expected_revision: reported.revision,
    data: { ...data, criterion_id: feature.criteria[0].id },
  }
  const ledger = Bun.file(".evospec/continuity.json")
  const hasCache = () => existsSync("__pycache__") || existsSync("tests/__pycache__")
  assert(!hasCache(), "the Python criterion starts in a cold consumer")
  const first = JSON.parse((await continuityTool.execute(verifyArgs, context())).content)
  const exitCode = pythonCriterion === "fail" ? 1 : 0
  const consumer = resolve(realpathSync(process.env.VIRTUAL_ENV),
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python")
  assert(pythonChecks.length === 1
    && corePython !== consumer
    && JSON.stringify(pythonChecks[0].command.slice(0, 4)) === JSON.stringify([consumer, "-I", "-B", "-c"])
    && JSON.stringify(pythonChecks[0].command.slice(-2)) === JSON.stringify(["-q", target])
    && await pythonChecks[0].exited === exitCode,
  "the real Python criterion runs once with the expected interpreter, argv and exit code")
  assert(!hasCache(), "the criterion does not leave bytecode caches in the consumer inputs")
  await Promise.all(pendingReads)
  const after = await ledger.text()
  const durable = JSON.parse(after)
  const verifies = protocolRequests.filter((request) => request.operation === "verify")
  if (pythonCriterion === "drift") {
    assert((await Bun.file("profile_component.py").text()).includes("# fixture input edited during criterion"),
      "the running Python test actually changes an implementation file")
  }
  {
    const result = exitCode === 0 ? "CHECK_RECORDED_PASS" : "CHECK_RECORDED_FAIL"
    assert(first?.check?.result === result && first.check.exit_code === exitCode && !first.core.error,
      "the first Python criterion execution records its actual result")
    const receipt = durable.checks.at(-1)
    assert(verifies.length === 1 && durable.revision === reported.revision + 1 && durable.checks.length === 1
      && receipt.feature_id === data.feature_id && receipt.feature_cycle === feature.cycle
      && receipt.task_id === data.task_id && receipt.criterion_id === verifyArgs.data.criterion_id
      && receipt.exit_code === exitCode && receipt.output_sha256 === first.check.output_sha256
      && receipt.evidence_status === (exitCode === 0 ? "VERIFIED" : "FAILED"),
    "the first execution records one durable receipt matching its outcome and linked Feature cycle, Task and criterion")
  }
  process.exit(0)
}
const runFixtureTest = async (target) => {
  const child = Bun.spawn(["node", "--test", target], {
    stdout: "pipe", stderr: "pipe",
  })
  const [exitCode, stdout, stderr] = await Promise.all([
    child.exited, new Response(child.stdout).text(), new Response(child.stderr).text(),
  ])
  assert(exitCode === 0, `${target} failed: ${stdout}\n${stderr}`)
  return stdout
}
const page = (storage, listBody, methods, buttonColor) => `<!doctype html>
<html><head><style>.add-button { color: white; background: ${buttonColor}; }</style></head>
<body><input data-evo-action="task-input"><button class="add-button" data-evo-action="add-task">Add task</button>
<ul data-evo-task-list></ul><script>
const KEY = "evospec-task-fixture";
${storage}
globalThis.taskApp = {
  add(title) {
    const tasks = readTasks();
    const item = { id: String(tasks.length + 1), title, completed: false };
    tasks.push(item);
    saveTasks(tasks);
    return item.id;
  },
  list(filter = "all") {
    const tasks = readTasks();
    ${listBody}
  },
  ${methods}
};
</script></body></html>
`
const memoryStore = `let memoryTasks = [];
function readTasks() { return memoryTasks; }
function saveTasks(tasks) { memoryTasks = tasks; }`
const durableStore = `function readTasks() {
  try {
    const parsed = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter((task) =>
      task && typeof task.id === "string" && typeof task.title === "string") : [];
  } catch { return []; }
}
function saveTasks(tasks) { localStorage.setItem(KEY, JSON.stringify(tasks)); }`
const noFilter = "return tasks"
const filtered = `return filter === "active" ? tasks.filter((task) => !task.completed)
      : filter === "completed" ? tasks.filter((task) => task.completed) : tasks`
const noCompletion = ""
const completion = `complete(id) {
    saveTasks(readTasks().map((task) =>
      task.id === id ? { ...task, completed: true } : task));
  },`
const deleteCompleted = `deleteCompleted() {
    saveTasks(readTasks().filter((task) => !task.completed));
  },`
const appV1 = page(memoryStore, noFilter, noCompletion, "#888888")
const appV2 = page(durableStore, noFilter, noCompletion, "#1565c0")
const appV3 = page(durableStore, noFilter, completion, "#1565c0")
const appV4 = page(durableStore, filtered, completion, "#1565c0")
const appV5 = page(durableStore, filtered, completion + deleteCompleted, "#1565c0")

// Scripted decomposition of multiline natural-language input; this fixture
// exercises the real Core/app route but does not run an LLM.
const initialUserRequest = [
  "Build a small personal task app.",
  "",
  "- Add and list tasks.",
  "- Keep tasks after reload and handle malformed saved data.",
  "- Mark tasks complete and filter active from completed.",
  "- Delete completed tasks without deleting active tasks.",
].join("\\r\\n")
const featureRequest = {
  title: "Personal task list",
  outcome: "Users can create and manage personal tasks through the Add control.",
  criteria: [
    { description: "Tasks can be created and listed.", check_kind: "node-test", check_target: "tests/create-list.test.mjs" },
    { description: "Tasks survive reload and malformed stored data is handled.", check_kind: "node-test", check_target: "tests/persistence.test.mjs" },
    { description: "Completed state is retained after reload.", check_kind: "node-test", check_target: "tests/complete.test.mjs" },
    { description: "Active and completed tasks can be filtered.", check_kind: "node-test", check_target: "tests/filter.test.mjs" },
    { description: "Completed tasks can be deleted without deleting active tasks.", check_kind: "node-test", check_target: "tests/delete-completed.test.mjs" },
    { description: "The application artifact exists as a regular file.", check_kind: "artifact-present", check_target: "index.html" },
    { description: "The implemented application has a reviewed scope report.", check_kind: "review", check_target: "Scope review" },
  ],
  increments: [
    { title: "Create and list", outcome: "Create task records and list them." },
    { title: "Complete tasks", outcome: "Retain completion state." },
    { title: "Filter tasks", outcome: "Separate active and completed tasks." },
    { title: "Delete completed tasks", outcome: "Delete completed tasks while retaining active tasks." },
  ],
  tasks: [
    { title: "Create and list tasks", description: "Implement the first app interaction.", increment_index: 0, criteria: [0], depends_on: [] },
    { title: "Retain completed state", description: "Add completion after durable storage exists.", increment_index: 1, criteria: [2], depends_on: [0] },
    { title: "Filter by completion", description: "Separate active and completed tasks.", increment_index: 2, criteria: [3], depends_on: [1] },
  ],
}
assert(initialUserRequest.includes("\\r\\n\\r\\n")
  && initialUserRequest.includes("Keep tasks after reload")
  && !initialUserRequest.includes("blue"),
"the fixture begins from multiline input without silently adding the later blue request")
let current = await call("specify", 0, featureRequest)
const featureID = current.selected_feature.id
const tasks = current.selected_feature.tasks
const task1 = tasks[0]
const task3 = tasks[1]
const task4 = tasks[2]
const criteria = current.selected_feature.criteria
const increments = current.selected_feature.increments
assert(increments.length === 4 && current.selected_feature.status === "OPEN",
  "Core creates four agreed Increments without closing the Feature")
assert(current.selected_feature.tasks.length === 3,
  "the fourth agreed Increment initially has no Task")
const permissionCountBeforeDeniedStart = permissions.length
const protocolCountBeforeDeniedStart = protocolRequests.length
denyNextPermission = true
let deniedStart = false
try {
  await call("implement", current.revision, {
    feature_id: featureID, phase: "start", mode: "ALL",
  })
} catch (error) {
  deniedStart = String(error).includes("SIMULATED_HOST_DENIED")
}
denyNextPermission = false
await Promise.all(pendingReads)
const deniedStartRequests = protocolRequests.slice(protocolCountBeforeDeniedStart)
assert(deniedStart && permissions.length === permissionCountBeforeDeniedStart + 1
  && deniedStartRequests.every((request) => request.operation === "status")
  && !deniedStartRequests.some((request) => request.operation === "implement"),
"simulated host denial permits read-only preflight only, with no Core mutation or fallback")
const permissionCountBeforeStart = permissions.length
const defaultStartRevision = current.revision
current = await call("implement", current.revision, {
  feature_id: featureID, phase: "start",
})
const mandate = current.mandate
assert(mandate && mandate.mode === "ALL" && mandate.close_feature === false,
  "an omitted mode defaults to the full agreed, default-open ALL mandate")
const defaultStartPermission = JSON.parse(permissions.at(-1).resources[0])
assert(permissions.at(-1).action === "evospec_continuity_write"
  && defaultStartPermission.operation === "implement"
  && defaultStartPermission.feature_id === featureID
  && defaultStartPermission.current_mandate_id === null
  && defaultStartPermission.replace_mandate_id === null
  && defaultStartPermission.expected_revision === defaultStartRevision
  && defaultStartPermission.mode === "ALL"
  && JSON.stringify(defaultStartPermission.task_ids) === "[]"
  && JSON.stringify(defaultStartPermission.increment_ids) === "[]"
  && defaultStartPermission.close_feature === false,
"the simulated host request binds normalized mode, exact bounds, Feature, revision, and close intent")
assert(mandate.criterion_ids.length === 7 && mandate.increment_ids.length === 4,
  "the mandate binds every accepted criterion and all four accepted Increments")
assert(mandate.missing_increment_task_ids.length === 1
  && mandate.missing_increment_task_ids[0] === increments[3].id,
  "status identifies the agreed fourth Increment that still needs a Task")
const mandateID = mandate.id
const omittedModePendingScope = JSON.stringify({
  id: mandate.id,
  mode: mandate.mode,
  status: mandate.status,
  close_feature: mandate.close_feature,
  criterion_ids: mandate.criterion_ids,
  increment_ids: mandate.increment_ids,
  tasks: mandate.tasks,
  next_task: mandate.next_task,
})
const beginsBeforeLegacyAll = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "begin").length
const legacyAllStartRevision = current.revision
current = await call("implement", current.revision, {
  feature_id: featureID, phase: "start", mode: "ALL",
})
await Promise.all(pendingReads)
const legacyAllPermission = JSON.parse(permissions.at(-1).resources[0])
const legacyAllPendingScope = JSON.stringify({
  id: current.mandate.id,
  mode: current.mandate.mode,
  status: current.mandate.status,
  close_feature: current.mandate.close_feature,
  criterion_ids: current.mandate.criterion_ids,
  increment_ids: current.mandate.increment_ids,
  tasks: current.mandate.tasks,
  next_task: current.mandate.next_task,
})
assert(current.revision === legacyAllStartRevision
  && legacyAllPendingScope === omittedModePendingScope
  && legacyAllPermission.current_mandate_id === mandateID
  && legacyAllPermission.expected_revision === legacyAllStartRevision
  && legacyAllPermission.mode === "ALL"
  && protocolRequests.filter((request) =>
    request.operation === "implement" && request.data.phase === "begin").length
      === beginsBeforeLegacyAll,
"explicit legacy ALL repeats the same pending full mandate without another begin")
const permissionCountAfterStart = permissions.length
const revisionBeforeMissingCoverageAcceptance = current.revision
let missingCoverageAcceptanceError = ""
try {
  await complete(featureID)
} catch (error) {
  missingCoverageAcceptanceError = String(error)
}
assert(missingCoverageAcceptanceError.includes("COMPLETION_BLOCKED")
  && current.mandate.missing_increment_task_ids.includes(increments[3].id)
  && current.revision === revisionBeforeMissingCoverageAcceptance
  && permissions.length === permissionCountAfterStart,
"missing subjective consent fails before permission; the projection still identifies the uncovered Increment")
const queued = await call("implement", current.revision, {
  feature_id: featureID, mandate_id: mandateID, phase: "queue",
})
assert(queued.mandate.next_task === task1.id
  && queued.mandate.missing_increment_task_ids[0] === increments[3].id
  && queued.selected_feature.acceptance === null,
  "read-only queue returns the exact first eligible Task")
assert(permissions.length === permissionCountAfterStart
  && permissionCountAfterStart === permissionCountBeforeStart + 2,
  "the two start calls use permission; missing consent and read-only queue do not")
const technicalPlan = `Increment ${increments[0].id} — technical refinement 2:
Use a bounded JSON parse around local storage reads; keep valid records and return an empty list for malformed storage.`
current = await call("plan", current.revision, {
  feature_id: featureID, plan: technicalPlan,
})
assert(current.selected_feature.plan.includes(increments[0].id)
  && current.selected_feature.plan.includes("bounded JSON parse")
  && current.mandate.id === mandateID
  && current.mandate.status === mandate.status
  && current.mandate.status !== "STALE_SCOPE",
  "an exact-reference technical plan refinement is non-normative and keeps the same mandate")

const begin = async (taskID) => call("implement", current.revision, {
  feature_id: featureID, task_id: taskID, mandate_id: mandateID, phase: "begin",
})
const report = async (taskID, revision, statement) => call("implement", revision, {
  feature_id: featureID, task_id: taskID, mandate_id: mandateID,
  phase: "report", result: "SUCCEEDED", report: statement,
})
const verify = async (taskID, criterion, revision) => {
  const result = await call("verify", revision, {
    feature_id: featureID, task_id: taskID, criterion_id: criterion.id,
    mandate_id: mandateID,
  })
  assert(result.selected_feature.tasks.find((task) => task.id === taskID).status === "COMPLETED",
    `fresh linked check completes ${taskID}`)
  return result
}
let started = await begin(task1.id)
assert(started.active_attempt.mandate_id === mandateID,
  "the checkpoint is durable and linked to the exact mandate before effects")
await Bun.write("index.html", appV1)
current = await report(task1.id, started.revision, "Create/list behavior written to the temporary application.")
current = await verify(task1.id, criteria[0], current.revision)
assert(current.selected_feature.status === "OPEN",
  "passing the first Task does not close the Feature")

current = await call("tasks", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  task_title: "Harden local task persistence",
  task_description: "A discovered technical Task: durable storage must tolerate malformed bytes.",
  increment_id: increments[0].id, criteria_ids: [criteria[1].id],
  depends_on: [task1.id],
})
const task2 = current.selected_feature.tasks.at(-1)
assert(current.mandate.id === mandateID && task2.increment_id === increments[0].id,
  "a discovered technical Task is added under the original mandate")
assert(current.mandate.missing_increment_task_ids.length === 1
  && current.mandate.missing_increment_task_ids[0] === increments[3].id,
  "adding the discovered Task does not manufacture coverage for increment four")

current = await call("pause", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  reason: "Apply one isolated external correction, then return to persistence.",
  detour_kind: "EXTERNAL", detour_title: "External text correction",
  return_task_id: task2.id,
})
await Bun.write("external-correction.txt", "isolated correction retained\\n")
assert(await Bun.file("external-correction.txt").text() === "isolated correction retained\\n",
  "the independent external correction has a real observed file effect")
current = await call("resume", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  detour_summary: "Corrected only external-correction.txt; return to the persistence Task.",
})
assert(current.selected_feature.detours.at(-1).return_task_id === task2.id
  && current.selected_feature.detours.at(-1).result.startsWith("Corrected only"),
  "the external detour returns to its exact Task and retains its observed result")
assert(current.features.length === 1,
  "the external correction creates no fake Feature or Slice")
assert(current.selected_feature.tasks.find((task) => task.id === task1.id).status === "COMPLETED"
  && current.selected_feature.criteria.find((criterion) => criterion.id === criteria[0].id).check.passed,
  "the external file change leaves the earlier linked check eligible")
assert(current.mandate.next_task === task2.id,
  "the exact technical Task remains next without redundant verification")

const relatedRequest = "Antes cambia el botón de agregar a azul y luego sigue"
current = await call("pause", current.revision, {
  feature_id: featureID, mandate_id: mandateID, reason: relatedRequest,
  detour_kind: "RELATED", detour_title: relatedRequest,
  return_task_id: task2.id,
})
const relatedDetour = current.selected_feature.detours.at(-1)
assert(current.mandate.id === mandateID && current.mandate.status === "PAUSED"
  && current.mandate.next_task === task2.id,
  "the related request pauses the original mandate at its exact persistence Task")
assert(current.active_attempt === null
  && current.selected_feature.tasks.find((task) => task.id === task2.id).attempts === 0,
  "the related pause is a pre-effect checkpoint, not a begun main Task")
const relatedLedger = JSON.parse(await Bun.file(".evospec/continuity.json").text())
const durableRelated = relatedLedger.detours.find((detour) => detour.id === relatedDetour.id)
assert(relatedLedger.paused_features.includes(featureID)
  && durableRelated.return_task_id === task2.id && durableRelated.result === null,
  "Core durably records the pending related detour and exact return before effects")
const pauseQueryPermissionCount = permissions.length
const pauseQueryRequestCount = protocolRequests.length
const pausedStatus = await call("status", undefined)
const pausedTasks = await call("tasks", current.revision, { feature_id: featureID })
const pausedSelection = await call("use", current.revision, {})
await Promise.all(pendingReads)
assert(pausedStatus.mandate.id === mandateID
  && pausedTasks.mandate.id === mandateID
  && pausedSelection.mandate.id === mandateID
  && pausedStatus.mandate.status === "PAUSED"
  && permissions.length === pauseQueryPermissionCount
  && protocolRequests.slice(pauseQueryRequestCount)
    .map((request) => request.operation).join(",") === "status,tasks,use",
"status, Tasks, and empty use remain read-only while paused and do not request host permission or resume work")
assert(current.features.length === 1
  && current.selected_feature.increments.every((increment) =>
    !/\\bblue\\b/i.test(`${increment.title} ${increment.outcome}`))
  && current.selected_feature.criteria.every((criterion) =>
    !/\\bblue\\b/i.test(criterion.description)),
  "the new color request is not silently added to accepted Feature scope")
const beforeRelatedEffect = await Bun.file("index.html").text()
assert(beforeRelatedEffect.includes("background: #888888;"),
  "the Add control is still gray at the durable pre-effect pause")
const beforeBlockedBegin = await Bun.file(".evospec/continuity.json").text()
let blockedWhilePaused = false
try {
  await begin(task2.id)
} catch (error) {
  blockedWhilePaused = String(error).includes("FEATURE_PAUSED")
}
assert(blockedWhilePaused
  && await Bun.file(".evospec/continuity.json").text() === beforeBlockedBegin,
  "the main Task cannot begin or advance while its Feature is paused")
const changedButton = beforeRelatedEffect.replace(
  ".add-button { color: white; background: #888888; }",
  ".add-button { color: white; background: #1565c0; }",
)
assert(changedButton !== beforeRelatedEffect, "the requested CSS property was actually changed")
await Bun.write("index.html", changedButton)
const relatedBlueTest = await runFixtureTest("tests/blue-button.test.mjs")
current = await call("resume", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  detour_summary: `${relatedRequest}; tests/blue-button.test.mjs passed with the exact #1565c0 background; return to ${task2.id}.`,
})
assert(current.selected_feature.detours.at(-1).return_task_id === task2.id
  && current.selected_feature.detours.at(-1).result.includes("tests/blue-button.test.mjs passed")
  && current.mandate.id === mandateID,
  "the observed related result resumes the same mandate with its exact return Task")
assert(current.features.length === 1
  && current.selected_feature.tasks.find((task) => task.id === task2.id).attempts === 0,
  "the related detour adds no Feature or Task and leaves persistence unstarted")
const acceptedSpec = await Bun.file(`specs/${current.selected_feature.directory}/spec.md`).text()
assert(!/\\bblue\\b/i.test(acceptedSpec),
  "the requested color remains a related result, not a silent accepted-spec change")
assert(relatedBlueTest.includes("#1565c0") || relatedBlueTest.includes("Add button remains blue"),
  "the related result records the passing exact-property fixture output")
current = await verify(task1.id, criteria[0], current.revision)
assert(current.mandate.next_task === task2.id,
  "after rechecking the CSS-affected criterion, the exact return Task remains next")
const task2Plan = current.selected_feature.plan
assert(task2Plan.includes(`Increment ${increments[0].id}`)
  && task2Plan.includes("bounded JSON parse")
  && appV2.includes("catch { return []; }"),
  "the task consumes the exact Increment refinement and implements its malformed-storage fallback")

started = await begin(task2.id)
await Bun.write("index.html", appV2)
current = await report(task2.id, started.revision, "Durable parsing and storage added.")
current = await verify(task1.id, criteria[0], current.revision)
current = await verify(task2.id, criteria[1], current.revision)

assert(current.mandate.next_task === task3.id,
  "Core advances through the second Increment only after current coverage")
started = await begin(task3.id)
await Bun.write("index.html", appV3)
current = await report(task3.id, started.revision, "Completion state is now saved with each task.")
current = await verify(task1.id, criteria[0], current.revision)
current = await verify(task2.id, criteria[1], current.revision)
current = await verify(task3.id, criteria[2], current.revision)

assert(current.mandate.next_task === task4.id,
  "Core advances through the third Increment after the completion check")
started = await begin(task4.id)
await Bun.write("index.html", appV4)
current = await report(task4.id, started.revision, "Active/completed filtering is implemented.")
current = await verify(task1.id, criteria[0], current.revision)
current = await verify(task2.id, criteria[1], current.revision)
current = await verify(task3.id, criteria[2], current.revision)
current = await verify(task4.id, criteria[3], current.revision)
assert(current.mandate.missing_increment_task_ids[0] === increments[3].id,
  "the fourth Increment stays pending until an explicit scoped Task is added")

current = await call("tasks", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  task_title: "Delete completed tasks",
  task_description: "Delete completed tasks while retaining active tasks.",
  increment_id: increments[3].id, criteria_ids: [criteria[4].id],
  depends_on: [task4.id],
})
const task5 = current.selected_feature.tasks.at(-1)
assert(task5.increment_id === increments[3].id
  && current.mandate.missing_increment_task_ids.length === 0,
  "the fourth-Increment Task is added later under the same mandate")
current = await call("tasks", current.revision, {
  feature_id: featureID, mandate_id: mandateID,
  task_title: "Observe the artifact and record scope review",
  task_description: "Inspect the existing application artifact and report a review without changing implementation.",
  increment_id: increments[3].id,
  criteria_ids: [criteria[5].id, criteria[6].id],
  depends_on: [task5.id],
})
const task6 = current.selected_feature.tasks.at(-1)
assert(task6.criteria_ids.join(",") === `${criteria[5].id},${criteria[6].id}`
  && task6.depends_on[0] === task5.id,
"the additional artifact and review evidence are linked to an explicit dependent Task")
const beforeCheckpoint = await call("implement", current.revision, {
  feature_id: featureID, mandate_id: mandateID, phase: "queue",
})
assert(beforeCheckpoint.mandate.next_task === task5.id,
  "the new fourth-Increment Task becomes the next eligible Task")
started = await begin(task5.id)
await Bun.write("index.html", appV5)
const deletionTest = await runFixtureTest("tests/delete-completed.test.mjs")
assert(deletionTest.includes("completed tasks can be deleted"),
  "the fourth Increment has executable delete behavior before reconciliation")
current = started

activeSession = "ses-ac1-recovery"
const recoveredStatus = await call("status", undefined)
assert(recoveredStatus.mandate.id === mandateID
  && recoveredStatus.mandate.status === "UNKNOWN_EFFECT"
  && recoveredStatus.active_attempt.task_id === task5.id
  && recoveredStatus.active_attempt.session_id === "ses-ac1-primary",
  "a fresh session sees the exact original mode, scope, Task, checkpoint, and session")
assert(recoveredStatus.selected_feature.tasks.find((task) => task.id === task5.id)
  .attempt_history[0].mandate_id === mandateID,
  "the original checkpoint attempt retains its mandate identity")
let blockedRepeat = false
try {
  await begin(task5.id)
} catch (error) {
  blockedRepeat = String(error).includes("EXECUTION_BUSY")
}
assert(blockedRepeat, "a new session cannot replay an unresolved checkpoint")
let blockedRetarget = false
try {
  await call("implement", recoveredStatus.revision, {
    feature_id: featureID, task_id: task5.id, mandate_id: mandateID,
    phase: "report", result: "SUCCEEDED", report: "Do not retarget the original session.",
  })
} catch (error) {
  blockedRetarget = String(error).includes("OUTCOME_UNKNOWN")
}
assert(blockedRetarget, "a new session cannot report the original session's attempt")
current = await call("resume", recoveredStatus.revision, {
  feature_id: featureID, task_id: task5.id, mandate_id: mandateID,
  reconcile: "COMPLETE", evidence_ref: "fixture:tests/delete-completed.test.mjs-passed",
})
assert(current.active_attempt === null
  && current.selected_feature.tasks.find((task) => task.id === task5.id).status === "REPORTED",
  "exact evidence reconciliation records the effect without claiming verification")
current = await verify(task1.id, criteria[0], current.revision)
current = await verify(task2.id, criteria[1], current.revision)
current = await verify(task3.id, criteria[2], current.revision)
current = await verify(task4.id, criteria[3], current.revision)
current = await verify(task5.id, criteria[4], current.revision)
started = await begin(task6.id)
current = await report(task6.id, started.revision,
  "Inspected the existing application only; no implementation edit was made.")
const checksBeforeObservedEvidence = checks.length
const artifactResult = await call("verify", current.revision, {
  feature_id: featureID, task_id: task6.id,
  criterion_id: criteria[5].id, mandate_id: mandateID,
})
const artifactEvidence = artifactResult.selected_feature.criteria
  .find((criterion) => criterion.id === criteria[5].id).check
assert(artifactEvidence.status === "VERIFIED"
  && artifactEvidence.source === "CORE_OBSERVED"
  && artifactEvidence.artifact_present === true
  && /^[0-9a-f]{64}$/.test(artifactEvidence.artifact_sha256),
"Core observes and hashes the actual index.html artifact without a caller outcome")
assert(await Bun.file("index.html").exists() && checks.length === checksBeforeObservedEvidence,
"the artifact is a real isolated app file and the adapter launched no test/runtime for it")
const reviewReport = "Reviewed the existing task controls against the accepted Feature scope."
const reviewResult = await call("verify", artifactResult.revision, {
  feature_id: featureID, task_id: task6.id,
  criterion_id: criteria[6].id, mandate_id: mandateID, report: reviewReport,
})
const reportedReview = reviewResult.selected_feature.criteria
  .find((criterion) => criterion.id === criteria[6].id).check
assert(reportedReview.status === "REPORTED"
  && reportedReview.source === "CALLER_REPORTED"
  && reportedReview.report === reviewReport
  && reportedReview.passed === false
  && reportedReview.exit_code === undefined,
"a review remains an unexecuted caller report, never a functional PASS")
assert(checks.length === checksBeforeObservedEvidence,
"artifact observation and review reporting spawn no Python or Node check")
const reviewDecisionReason = "Accepted the exact current report after inspecting the isolated app."
const reviewInputs = {
  feature_id: featureID, criterion_id: criteria[6].id,
  evidence_ref: reportedReview.evidence_ref, decision: "ACCEPTED",
  reason: "An assistant assertion is not user provenance.", mandate_id: mandateID,
}
const reviewArgs = { operation: "review", expected_revision: reviewResult.revision, data: { feature_id: featureID } }
const shown = await call(reviewArgs.operation, reviewArgs.expected_revision, reviewArgs.data)
const card = shown.review_presentations.find((item) => item.criterion_id === criteria[6].id)
assert(card.evidence_ref === reportedReview.evidence_ref && card.text.includes(reviewReport),
  "the review presentation binds the exact current report")
const reportTurn = [
  { type: "user", id: "request-review", text: "Show me the outstanding review." },
  { type: "assistant", id: "review-read", content: [{ type: "tool", name: continuityTool.name, id: "read-card",
    state: { input: reviewArgs, status: "completed", content: [{
      type: "text", text: JSON.stringify({ continuity: shown }),
    }] } }] },
  { type: "assistant", id: "review-display", content: [{ type: "text", text: card.text }] },
]
const beforeReviewPermission = permissions.length
for (const [text, revision, evidence, displayed] of [
  ["Complete this Feature", reviewResult.revision, reportedReview.evidence_ref, reportTurn],
  ["I reject: not yet", reviewResult.revision, reportedReview.evidence_ref, reportTurn],
  ["I might accept", reviewResult.revision, reportedReview.evidence_ref, reportTurn],
  ["I accept.", reviewResult.revision - 1, reportedReview.evidence_ref, reportTurn],
  ["I accept.", reviewResult.revision, "different-report", reportTurn],
  ["I accept.", reviewResult.revision, reportedReview.evidence_ref, reportTurn.slice(0, -1)],
]) {
  reviewTurn = [...displayed, { type: "user", id: "subjective-reply", text }]
  let denied = false
  try { await call("review_decision", revision, { ...reviewInputs, evidence_ref: evidence }) }
  catch (error) { denied = /DECISION_AGREEMENT_REQUIRED|STALE_REVISION/.test(String(error)) }
  assert(denied && permissions.length === beforeReviewPermission, "permission cannot substitute for a current review decision")
}
reviewTurn = [...reportTurn, { type: "user", id: "subjective-reply", text: `I accept: ${reviewDecisionReason}` }]
current = await call("review_decision", reviewResult.revision, reviewInputs)
const acceptedReview = current.selected_feature.criteria
  .find((criterion) => criterion.id === criteria[6].id).review_decision
assert(acceptedReview?.decision === "ACCEPTED"
  && acceptedReview.evidence_ref === reportedReview.evidence_ref
  && acceptedReview.observed_message_id === "subjective-reply"
  && acceptedReview.reason === reviewDecisionReason
  && current.selected_feature.tasks.find((task) => task.id === task6.id).status === "COMPLETED",
"the separate exact review decision, not the report itself, completes the review Task")
await Promise.all(pendingReads)
const artifactRequest = protocolRequests.findLast((request) =>
  request.operation === "verify" && request.data.criterion_id === criteria[5].id)
const reviewRequest = protocolRequests.findLast((request) =>
  request.operation === "verify" && request.data.criterion_id === criteria[6].id)
const reviewDecisionRequest = protocolRequests.findLast((request) =>
  request.operation === "review_decision")
assert(artifactRequest.action === "continuity"
  && JSON.stringify(Object.keys(artifactRequest.data).sort()) === JSON.stringify([
    "check_kind", "check_target", "criterion_id", "feature_id", "mandate_id", "task_id", "verification_basis",
  ].sort())
  && artifactRequest.data.check_kind === "artifact-present"
  && artifactRequest.data.check_target === "index.html"
  && /^[0-9a-f]{64}$/.test(artifactRequest.data.verification_basis.outcome_digest),
"the adapter forwards the Core-owned artifact descriptor and targeted verification basis")
assert(reviewRequest.action === "continuity"
  && JSON.stringify(Object.keys(reviewRequest.data).sort()) === JSON.stringify([
    "check_kind", "check_target", "criterion_id", "feature_id", "mandate_id", "report", "task_id", "verification_basis",
  ].sort())
  && reviewRequest.data.report === reviewReport
  && reviewRequest.data.check_kind === "review",
"the adapter forwards the review report without executable outcome fields")
assert(JSON.stringify(Object.keys(reviewDecisionRequest.data).sort()) === JSON.stringify([
  "decision", "evidence_ref", "feature_id", "mandate_id", "observed_message_id", "reason", "criterion_id",
].sort())
  && reviewDecisionRequest.data.evidence_ref === reportedReview.evidence_ref,
"the exact review_decision wire keys bind the decision and reason to current evidence")
const artifactPermission = JSON.parse(permissions.at(-3).resources[0])
const reviewPermission = JSON.parse(permissions.at(-2).resources[0])
const reviewDecisionPermission = JSON.parse(permissions.at(-1).resources[0])
assert(permissions.at(-3).action === "evospec_continuity_verify"
  && artifactPermission.operation === "verify"
  && artifactPermission.feature_id === featureID
  && artifactPermission.task_id === task6.id
  && artifactPermission.criterion_id === criteria[5].id
  && artifactPermission.check_kind === "artifact-present"
  && artifactPermission.check_target === "index.html",
"Core-observed artifact recording still requires exact host permission")
assert(permissions.at(-2).action === "evospec_continuity_verify"
  && reviewPermission.criterion_id === criteria[6].id
  && reviewPermission.check_kind === "review"
  && permissions.at(-1).action === "evospec_continuity_write"
  && reviewDecisionPermission.operation === "review_decision"
  && reviewDecisionPermission.evidence_ref === reportedReview.evidence_ref
  && reviewDecisionPermission.decision === "ACCEPTED",
"review report and its separate acceptance each cross the exact simulated host permission boundary")
const finalBlueTest = await runFixtureTest("tests/blue-button.test.mjs")
assert(finalBlueTest.includes("Add button remains blue"),
  "the final app version still passes the exact related CSS check")
const finalStatus = await call("status", undefined)
assert(finalStatus.mandate.id === mandateID
  && finalStatus.mandate.coverage.increments_finished === 4
  && finalStatus.mandate.coverage.tasks_completed === 6,
  "all four Increments and six scoped Tasks finish under the original mandate")
assert(finalStatus.selected_feature.status === "OPEN"
  && finalStatus.mandate.close_feature === false,
  "the continuous mandate never closes its Feature implicitly")
assert(finalStatus.selected_feature.tasks.map((task) => task.attempts)
  .join(",") === "1,1,1,1,1,1",
  "fresh-session reconciliation did not replay or duplicate any Task attempt")
assert(finalStatus.selected_feature.close_readiness.status === "ACCEPTANCE_REQUIRED",
  "all evidence is current, but Core explicitly requires Feature acceptance before close")
assert(finalStatus.selected_feature.detours[0].kind === "EXTERNAL"
  && finalStatus.selected_feature.detours[0].return_task_id === task2.id
  && finalStatus.selected_feature.detours[1].kind === "RELATED"
  && finalStatus.selected_feature.detours[1].return_task_id === task2.id,
  "the final status retains independent external and related detours to the exact Task")
assert(finalStatus.selected_feature.criteria[4].description.includes("deleted")
  && !finalStatus.selected_feature.increments.some((increment) =>
    /\\bblue\\b/i.test(`${increment.title} ${increment.outcome}`)),
  "the functional deletion Increment is accepted separately from the blue request")
const attemptsBeforeAcceptance = finalStatus.selected_feature.tasks
  .map((task) => task.attempts).join(",")
const closeA = await complete(featureID)
const acceptanceA = closeA.selected_feature.acceptance
const closureA = closeA.selected_feature.closure_history.at(-1)
assert(closeA.selected_feature.status === "CLOSED"
  && acceptanceA.status === "CONSUMED"
  && acceptanceA.observed_message_id === undefined
  && closureA.observed_message_id === undefined
  && closureA.acceptance_id === acceptanceA.id
  && closureA.mandate_id === mandateID
  && closeA.mandate.close_feature === false
  && closeA.selected_feature.tasks.map((task) => task.attempts).join(",") === attemptsBeforeAcceptance,
"one exact close consumes the accepted receipt without replacing or rerunning the original mandate")
await Promise.all(pendingReads)
const acceptanceRequestA = protocolRequests.findLast((request) =>
  request.operation === "accept" && request.data.feature_id === featureID)
const closeRequestA = protocolRequests.findLast((request) =>
  request.operation === "close" && request.data.feature_id === featureID)
const acceptIndexA = protocolRequests.findLastIndex((request) =>
  request.operation === "accept" && request.data.feature_id === featureID)
const closeIndexA = protocolRequests.findLastIndex((request) =>
  request.operation === "close" && request.data.feature_id === featureID)
const acceptancePermissionA = JSON.parse(permissions.at(-2).resources[0])
const closePermissionA = JSON.parse(permissions.at(-1).resources[0])
assert(protocolRequests.slice(acceptIndexA + 1, closeIndexA).map((item) => item.operation).join(",") === "status,status",
  "close rechecks Core before and after permission without rerunning any criterion or approval")
assert(acceptanceRequestA.action === "continuity"
  && JSON.stringify(Object.keys(acceptanceRequestA.data).sort()) === JSON.stringify([
    "feature_id", "mandate_id", "reason",
  ].sort())
  && acceptanceRequestA.data.reason.includes("/evospec.complete"),
"the adapter attributes acceptance to the native command without inventing a chat message")
assert(closeRequestA.action === "continuity"
  && JSON.stringify(Object.keys(closeRequestA.data).sort()) === JSON.stringify([
    "acceptance_id", "feature_id", "mandate_id",
  ].sort())
  && closeRequestA.data.acceptance_id === acceptanceA.id
  && permissions.at(-2).action === "evospec_continuity_write"
  && acceptancePermissionA.operation === "accept"
  && permissions.at(-1).action === "evospec_continuity_close"
  && closePermissionA.operation === "close"
  && closePermissionA.acceptance_id === acceptanceA.id,
"accept and close each require exact simulated host permission; close names the accepted receipt without redundant acceptance")
const reopenReasonA = "A new requested evolution follows the accepted and closed first cycle."
const reopenedA = await call("reopen", closeA.revision, {
  feature_id: featureID, reason: reopenReasonA,
})
const historicalA = reopenedA.selected_feature.criteria[0].check
assert(reopenedA.selected_feature.status === "OPEN"
  && reopenedA.selected_feature.cycle === 2
  && reopenedA.selected_feature.reopen_history.at(-1).reason === reopenReasonA
  && reopenedA.selected_feature.reopen_history.at(-1).previous_closure_id === closureA.id
  && reopenedA.selected_feature.closure_history[0].id === closureA.id
  && historicalA.status === "STALE"
  && historicalA.stale_reason === "feature_cycle_changed"
  && historicalA.historical_passed === true,
"reasoned reopen preserves the old closure and historical evidence instead of reusing it as current")
const independentCorrectionBeforeReopen = await Bun.file("external-correction.txt").text()
const evolvedA = await call("plan", reopenedA.revision, {
  feature_id: featureID,
  plan: `${reopenedA.selected_feature.plan}\nAfter reopening, preserve the independent external correction.`,
})
assert(evolvedA.selected_feature.plan.includes("After reopening")
  && evolvedA.selected_feature.closure_history[0].id === closureA.id
  && evolvedA.selected_feature.reopen_history.at(-1).reason === reopenReasonA
  && await Bun.file("external-correction.txt").text() === independentCorrectionBeforeReopen,
"the reopened Feature evolves its plan while preserving closure history and the unrelated correction")

activeSession = "ses-ac1-independent"
let featureBState = await call("specify", evolvedA.revision, {
  title: "Independent Feature B",
  outcome: "Users can review a separate set of work.",
  criteria: [
    { description: "The first item can be reviewed.", check_kind: "node-test", check_target: "tests/create-list.test.mjs" },
    { description: "The second item can be reviewed.", check_kind: "node-test", check_target: "tests/persistence.test.mjs" },
  ],
  increments: [
    { title: "Review first item", outcome: "Review the first item." },
    { title: "Review second item", outcome: "Review the second item." },
  ],
  tasks: [
    { title: "Review the first item", description: "Record the first review.", increment_index: 0, criteria: [0], depends_on: [] },
    { title: "Review the second item", description: "Record the second review.", increment_index: 1, criteria: [1], depends_on: [0] },
  ],
  plan: "Review the two items in order.",
})
const featureB = featureBState.selected_feature
const taskB1 = featureB.tasks[0]
const taskB2 = featureB.tasks[1]
const featureBStartRevision = featureBState.revision
featureBState = await call("implement", featureBState.revision, {
  feature_id: featureB.id, phase: "start", mode: "ALL", close_feature: true,
})
const mandateBID = featureBState.mandate.id
const explicitAllPermission = JSON.parse(permissions.at(-1).resources[0])
assert(featureBState.mandate.close_feature === true
  && featureBState.selected_feature.status === "OPEN",
"Feature B records close intent without implicitly closing at mandate start")
assert(explicitAllPermission.feature_id === featureB.id
  && explicitAllPermission.current_mandate_id === null
  && explicitAllPermission.replace_mandate_id === null
  && explicitAllPermission.mode === "ALL"
  && JSON.stringify(explicitAllPermission.task_ids) === "[]"
  && JSON.stringify(explicitAllPermission.increment_ids) === "[]"
  && explicitAllPermission.close_feature === true
  && explicitAllPermission.expected_revision === featureBStartRevision,
"the explicit historical ALL route binds its Feature, revision, unbounded selection, and close intent")
const beginB = await call("implement", featureBState.revision, {
  feature_id: featureB.id, task_id: taskB1.id,
  mandate_id: mandateBID, phase: "begin",
})
const reportB = await call("implement", beginB.revision, {
  feature_id: featureB.id, task_id: taskB1.id,
  mandate_id: mandateBID, phase: "report",
  result: "SUCCEEDED", report: "Feature B first review is implemented.",
})
const checksBeforeBVerify = checks.length
const verifiedB = await call("verify", reportB.revision, {
  feature_id: featureB.id, task_id: taskB1.id,
  criterion_id: featureB.criteria[0].id, mandate_id: mandateBID,
})
assert(verifiedB.selected_feature.id === featureB.id
  && verifiedB.selected_feature.tasks.find((task) => task.id === taskB1.id).status === "COMPLETED",
  "the packaged verify route records B's check against B's linked Task")
assert(permissions.at(-1).action === "evospec_continuity_verify"
  && checks.length === checksBeforeBVerify + 1
  && checks.at(-1) === featureB.criteria[0].check_target,
  "Feature B verification uses the existing host permission route")

const taskEventB = {
  feature_id: featureB.id, task_id: taskB1.id, mandate_id: mandateBID,
  task_event: "REOPENED", reason: "Reopen the same Task after reviewing the reported blocker.",
  evidence_ref: "fixture:reviewed-feature-b-task-one-blocker",
}
const blockedB = await call("tasks", verifiedB.revision, {
  ...taskEventB, task_event: "BLOCKED", reason: "The first review needs follow-up.",
})
assert(blockedB.selected_feature.tasks[0].status === "BLOCKED", "the exact Task is blocked before reopening")
const taskAuthorityB = [Bun.file(".evospec/continuity.json"), Bun.file(`specs/${featureB.directory}/tasks.md`)]
const snapshotTaskAuthorityB = async () =>
  JSON.stringify(await Promise.all(taskAuthorityB.map((file) => file.text())))
const beforeRejectedTaskEventsB = await snapshotTaskAuthorityB()
for (const [revision, data, expectedCode] of [
  [blockedB.revision, { ...taskEventB, evidence_ref: " " }, "INVALID_REQUEST"],
  [verifiedB.revision, taskEventB, "STALE_REVISION"],
]) {
  let rejection = ""
  try {
    await call("tasks", revision, data)
  } catch (error) {
    rejection = String(error)
  }
  assert(rejection.startsWith(`Error: ${expectedCode}:`)
    && await snapshotTaskAuthorityB() === beforeRejectedTaskEventsB,
  `Core rejects the ${expectedCode} Task reopening without changing the ledger or Tasks document`)
}
const reopenedTaskStateB = await call("tasks", blockedB.revision, taskEventB)
await Promise.all(pendingReads)
const taskEventRequestB = protocolRequests.at(-1)
const taskEventPermissionB = JSON.parse(permissions.at(-1).resources[0])
assert(taskEventRequestB.action === "continuity"
  && taskEventRequestB.operation === "tasks"
  && taskEventRequestB.session_id === activeSession
  && taskEventRequestB.expected_revision === blockedB.revision
  && Object.keys(taskEventRequestB.data).length === Object.keys(taskEventB).length
  && Object.entries(taskEventB).every(([key, value]) => taskEventRequestB.data[key] === value)
  && permissions.at(-1).action === "evospec_continuity_write"
  && taskEventPermissionB.operation === "tasks"
  && ["feature_id", "task_id", "mandate_id", "task_event", "evidence_ref"].every(
    (key) => taskEventPermissionB[key] === taskEventB[key]),
  "the adapter forwards the exact revision-bound Task event and simulated permission scope")
const reopenedTaskB = reopenedTaskStateB.selected_feature.tasks[0]
assert(reopenedTaskStateB.revision === blockedB.revision + 1
  && reopenedTaskStateB.mandate.id === mandateBID
  && reopenedTaskB.id === taskB1.id && reopenedTaskB.status === "READY"
  && reopenedTaskB.attempts === 1
  && reopenedTaskB.latest_event.event === "REOPENED"
  && reopenedTaskB.latest_event.evidence_ref === taskEventB.evidence_ref,
  "Core reopens the same Task with attributable evidence but without starting another attempt")

const featureBSpecPath = `specs/${featureB.directory}/spec.md`
const featureBSpec = await Bun.file(featureBSpecPath).text()
const revisedOutcomeB = "Users can review a materially revised separate set of work."
assert(featureBSpec.includes(featureB.outcome), "the fixture contains B's original normative Outcome")
await Bun.write(featureBSpecPath, featureBSpec.replace(featureB.outcome, revisedOutcomeB))
const driftedB = await call("status", undefined)
assert(driftedB.selected_feature.outcome === revisedOutcomeB
  && driftedB.mandate.status === "STALE_SCOPE",
  "Status shows the current Outcome and the scoped mandate change without writing")
const reconciledB = await call("use", driftedB.revision, {
  feature_id: featureB.id,
})
assert(reconciledB.selected_feature.id === featureB.id
  && reconciledB.mandate.id === mandateBID
  && reconciledB.mandate.status === "STALE_SCOPE",
  "authorized selection admits the Markdown without replacing B's mandate")
let oldBAuthorityRejected = false
try {
  await call("implement", reconciledB.revision, {
    feature_id: featureB.id, task_id: taskB2.id,
    mandate_id: mandateBID, phase: "begin",
  })
} catch (error) {
  oldBAuthorityRejected = String(error).includes("MANDATE_STALE_SCOPE")
}
assert(oldBAuthorityRejected,
  "material Outcome drift rejects new effects under B's old pending mandate")
const replacedB = await call("implement", reconciledB.revision, {
  feature_id: featureB.id, phase: "start", mode: "ALL",
  close_feature: true, replace_mandate_id: mandateBID,
})
const replacementBID = replacedB.mandate.id
const replacementPermission = JSON.parse(permissions.at(-1).resources[0])
assert(replacementBID !== mandateBID && replacedB.mandate.status === "PENDING"
  && replacedB.mandate.close_feature === true,
  "only the explicit exact-ID replacement grants work under B's revised Outcome")
assert(replacementPermission.feature_id === featureB.id
  && replacementPermission.current_mandate_id === mandateBID
  && replacementPermission.replace_mandate_id === mandateBID
  && replacementPermission.expected_revision === reconciledB.revision
  && replacementPermission.mode === "ALL"
  && JSON.stringify(replacementPermission.task_ids) === "[]"
  && JSON.stringify(replacementPermission.increment_ids) === "[]"
  && replacementPermission.close_feature === true,
"replacement permission binds the stale mandate ID, exact replacement, full scope, revision, and close intent")
let completedB = await call("implement", replacedB.revision, {
  feature_id: featureB.id, task_id: taskB1.id,
  mandate_id: replacementBID, phase: "begin",
})
completedB = await call("implement", completedB.revision, {
  feature_id: featureB.id, task_id: taskB1.id, mandate_id: replacementBID,
  phase: "report", result: "SUCCEEDED", report: "Reconciled Feature B task one under the replacement mandate.",
})
completedB = await call("verify", completedB.revision, {
  feature_id: featureB.id, task_id: taskB1.id,
  criterion_id: featureB.criteria[0].id, mandate_id: replacementBID,
})
assert(completedB.selected_feature.tasks.find((task) => task.id === taskB1.id).status === "COMPLETED",
"Feature B's first replacement-mandate Task has fresh linked evidence")
completedB = await call("implement", completedB.revision, {
  feature_id: featureB.id, task_id: taskB2.id,
  mandate_id: replacementBID, phase: "begin",
})
completedB = await call("implement", completedB.revision, {
  feature_id: featureB.id, task_id: taskB2.id, mandate_id: replacementBID,
  phase: "report", result: "SUCCEEDED", report: "Reconciled Feature B task two under the replacement mandate.",
})
completedB = await call("verify", completedB.revision, {
  feature_id: featureB.id, task_id: taskB2.id,
  criterion_id: featureB.criteria[1].id, mandate_id: replacementBID,
})
assert(completedB.mandate.status === "FINISHED"
  && completedB.mandate.close_feature === true
  && completedB.selected_feature.status === "OPEN",
"close intent remains non-implicit after every replacement-mandate Task and check completes")
const closeB = await complete(featureB.id)
assert(closeB.selected_feature.status === "CLOSED"
  && closeB.selected_feature.closure_history.at(-1).acceptance_id
    === closeB.selected_feature.acceptance.id,
"Feature B closes once against its exact accepted receipt without a redundant acceptance call")

activeSession = "ses-ac1-primary"
const returnedA = await call("status", undefined)
const returnedBView = returnedA.features.find((feature) => feature.id === featureB.id)
assert(returnedA.selected_feature.id === featureID
  && returnedA.mandate.id === mandateID
  && returnedA.selected_feature.cycle === 2
  && returnedA.selected_feature.closure_history.length === 1
  && returnedBView.mandate.id === replacementBID,
  "returning to reopened A preserves its original mandate and closure while B retains its own replacement")
await Promise.all(pendingReads)
const bVerifyRequest = protocolRequests.findLast((request) =>
  request.operation === "verify" && request.data.feature_id === featureB.id
    && request.data.mandate_id === mandateBID)
const bReplacementRequest = protocolRequests.findLast((request) =>
  request.operation === "implement" && request.data.replace_mandate_id === mandateBID)
assert(bVerifyRequest.data.task_id === taskB1.id
  && bVerifyRequest.data.mandate_id === mandateBID
  && /^[0-9a-f]{64}$/.test(bVerifyRequest.data.verification_basis.increment_digest)
  && bReplacementRequest.data.feature_id === featureB.id,
  "the real adapter forwards B's exact Feature, Task, check, mandate, and replacement identities")
const multiFeatureLedger = JSON.parse(await Bun.file(".evospec/continuity.json").text())
assert(multiFeatureLedger.mandates[featureID].id === mandateID
  && multiFeatureLedger.mandates[featureB.id].id === replacementBID
  && multiFeatureLedger.mandate_history.length === 1
  && multiFeatureLedger.mandate_history[0].id === mandateBID
  && multiFeatureLedger.mandate_history[0].feature_id === featureB.id
  && multiFeatureLedger.attempts.find((attempt) => attempt.task_id === taskB1.id).mandate_id === mandateBID
  && multiFeatureLedger.checks.find((check) => check.task_id === taskB1.id).mandate_id === mandateBID,
  "B's replacement preserves its own attempt/check history and does not replace or absorb A's mandate")
const starts = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "start")
assert(starts.length === 4
  && starts[0].data.feature_id === featureID
  && starts[0].data.mode === undefined
  && starts[1].data.feature_id === featureID
  && starts[1].data.mode === "ALL"
  && starts[1].data.replace_mandate_id === undefined
  && starts[2].data.feature_id === featureB.id
  && starts[2].data.mode === "ALL"
  && starts[3].data.feature_id === featureB.id
  && starts[3].data.replace_mandate_id === mandateBID,
"the composed run repeats A's full compatibility alias, starts B independently, then explicitly replaces only B")
const begins = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "begin")
assert(begins.length === 12
  && new Set(begins.map((request) => request.data.task_id)).size === 8
  && begins.filter((request) => request.data.task_id === task2.id).length === 2
  && begins.filter((request) => request.data.task_id === task5.id).length === 2
  && begins.filter((request) => request.data.task_id === task6.id).length === 1
  && begins.filter((request) => request.data.task_id === taskB1.id).length === 2
  && begins.filter((request) => request.data.task_id === taskB2.id).length === 2,
  "the original Tasks and Feature B retain distinct durable attempt routes")
const verifyRequests = protocolRequests.filter((request) => request.operation === "verify")
assert(verifyRequests.length === 21,
  "the fixture records its targeted checks without repeating one for the unrelated correction")
assert(verifyRequests.every((request) =>
  (request.data.feature_id === featureID && request.data.mandate_id === mandateID)
  || (request.data.feature_id === featureB.id
    && [mandateBID, replacementBID].includes(request.data.mandate_id))),
  "every check preserves its own exact Feature and mandate binding")
assert(checks.filter((target) => target === "tests/blue-button.test.mjs").length === 2
  && checks.filter((target) => target === "tests/delete-completed.test.mjs").length === 2
  && checks.every((target) => target.startsWith("tests/")),
  "all acceptance checks run only bounded temporary Node tests")

const featureCState = await call("specify", returnedA.revision, {
  title: "Criterion freshness fixture",
  outcome: "A criterion can be precisely revalidated after a definition change.",
  criteria: [{
    description: "The task list creates and returns a task.",
    check_kind: "node-test", check_target: "tests/create-list.test.mjs",
  }],
  increments: [{ title: "Revalidate a changed criterion", outcome: "Retain only current criterion evidence." }],
  tasks: [{
    title: "Create and check the task list", description: "Run the exact accepted criterion.",
    increment_index: 0, criteria: [0], depends_on: [],
  }],
  plan: "Run the current accepted check and retain its receipt history.",
})
const featureC = featureCState.selected_feature
const criterionC = featureC.criteria[0]
const taskC = featureC.tasks[0]
let currentC = await call("implement", featureCState.revision, {
  feature_id: featureC.id, phase: "start", mode: "ALL", close_feature: false,
})
const mandateCID = currentC.mandate.id
currentC = await call("implement", currentC.revision, {
  feature_id: featureC.id, task_id: taskC.id, mandate_id: mandateCID, phase: "begin",
})
currentC = await call("implement", currentC.revision, {
  feature_id: featureC.id, task_id: taskC.id, mandate_id: mandateCID,
  phase: "report", result: "SUCCEEDED", report: "The existing isolated app implements this criterion.",
})
const initialChecksC = checks.length
currentC = await call("verify", currentC.revision, {
  feature_id: featureC.id, task_id: taskC.id,
  criterion_id: criterionC.id, mandate_id: mandateCID,
})
const originalEvidenceC = currentC.selected_feature.criteria[0].check
const originalAttemptC = JSON.parse(await Bun.file(".evospec/continuity.json").text())
  .attempts.find((attempt) => attempt.task_id === taskC.id)
assert(originalEvidenceC.status === "VERIFIED"
  && checks.length === initialChecksC + 1
  && currentC.selected_feature.tasks[0].attempts === 1
  && originalAttemptC?.mandate_id === mandateCID,
"Feature C records the original actual test result against one implementation attempt")
const featureCSpecPath = `specs/${featureC.directory}/spec.md`
const featureCSpec = await Bun.file(featureCSpecPath).text()
const revisedCriterionDescription = "The task list creates and returns a uniquely identified task."
assert(featureCSpec.includes(criterionC.description), "the fixture contains the exact original criterion")
await Bun.write(featureCSpecPath,
  featureCSpec.replace(criterionC.description, revisedCriterionDescription))
const driftedC = await call("status", undefined)
assert(driftedC.selected_feature.criteria[0].description === revisedCriterionDescription
  && driftedC.mandate.status === "STALE_SCOPE",
 "Status shows the revised criterion without accepting it")
const reconciledC = await call("use", driftedC.revision, {
  feature_id: featureC.id,
})
const staleEvidenceC = reconciledC.selected_feature.criteria[0]
assert(reconciledC.mandate.status === "STALE_SCOPE"
  && staleEvidenceC.evidence_status === "STALE"
  && staleEvidenceC.check.stale_reason === "criterion_changed"
  && staleEvidenceC.check.historical_passed === true
  && staleEvidenceC.check.evidence_ref === originalEvidenceC.evidence_ref,
"Core preserves the exact prior passing receipt as stale history after criterion mutation")
currentC = await call("implement", reconciledC.revision, {
  feature_id: featureC.id, phase: "start", mode: "ALL",
  close_feature: false, replace_mandate_id: mandateCID,
})
const replacementCID = currentC.mandate.id
const attemptsBeforeRevalidationC = currentC.selected_feature.tasks[0].attempts
const appBeforeRevalidationC = await Bun.file("index.html").text()
const checksBeforeRevalidationC = checks.length
currentC = await call("verify", currentC.revision, {
  feature_id: featureC.id, task_id: taskC.id,
  criterion_id: criterionC.id, mandate_id: replacementCID,
})
const revalidatedCriterionC = currentC.selected_feature.criteria[0]
const completedTaskC = currentC.selected_feature.tasks[0]
const completionEvidenceC = completedTaskC.completion_evidence
const currentCheckRefC = revalidatedCriterionC.check.evidence_ref
assert(revalidatedCriterionC.check.status === "VERIFIED"
  && revalidatedCriterionC.check.purpose === revisedCriterionDescription
  && checks.length === checksBeforeRevalidationC + 1
  && completedTaskC.status === "COMPLETED"
  && currentC.mandate.id === replacementCID
  && currentC.mandate.status === "FINISHED"
  && completedTaskC.attempts === attemptsBeforeRevalidationC
  && completionEvidenceC.implementation_attempt.attempt === originalAttemptC.attempt
  && completionEvidenceC.implementation_attempt.evidence_ref === originalAttemptC.evidence_ref
  && completionEvidenceC.implementation_attempt.mandate_id === mandateCID
  && completionEvidenceC.implementation_attempt.reused_from_prior_mandate === true
  && completionEvidenceC.check_refs.length === 1
  && completionEvidenceC.check_refs[0] === currentCheckRefC
  && await Bun.file("index.html").text() === appBeforeRevalidationC,
"the exact changed criterion gets a fresh check and completed projection while retaining its original attempt and app bytes")
assert(currentC.selected_feature.close_readiness.status === "ACCEPTANCE_REQUIRED",
  "current criterion, task and increment coverage still require an explicit acceptance")
const closedC = await complete(featureC.id)
const acceptanceC = closedC.selected_feature.acceptance
assert(acceptanceC.status === "CONSUMED"
  && acceptanceC.tasks[0].evidence_ref === originalAttemptC.evidence_ref
  && acceptanceC.tasks[0].attempt_mandate_id === mandateCID
  && acceptanceC.tasks[0].check_refs.length === 1
  && acceptanceC.tasks[0].check_refs[0] === currentCheckRefC
  && acceptanceC.increment_coverage.length === 1
  && acceptanceC.increment_coverage[0].increment_id === featureC.increments[0].id,
"acceptance binds the original attributable attempt, fresh current check, and complete Increment coverage")
assert(closedC.selected_feature.status === "CLOSED"
  && closedC.selected_feature.closure_history.at(-1).acceptance_id === acceptanceC.id
  && closedC.selected_feature.closure_history.at(-1).mandate_id === replacementCID
  && closedC.selected_feature.tasks[0].attempts === 1
  && closedC.selected_feature.tasks[0].completion_evidence.check_refs[0] === currentCheckRefC,
"the exact accepted Feature closes without replacing or replaying its original implementation attempt")
await Promise.all([...pendingReads, ...pendingCoreOutputCounts])
const featureCLedger = JSON.parse(await Bun.file(".evospec/continuity.json").text())
const featureCAttempts = featureCLedger.attempts.filter((attempt) =>
  attempt.task_id === taskC.id)
const criterionCHistory = featureCLedger.checks.filter((check) =>
  check.feature_id === featureC.id && check.criterion_id === criterionC.id)
assert(featureCAttempts.length === 1
  && JSON.stringify(featureCAttempts[0]) === JSON.stringify(originalAttemptC)
  && criterionCHistory.length === 2
  && criterionCHistory[0].evidence_ref === originalEvidenceC.evidence_ref
  && criterionCHistory[0].criterion_digest !== currentC.selected_feature.criteria[0].digest
  && criterionCHistory[1].evidence_ref === currentC.selected_feature.criteria[0].check.evidence_ref
  && criterionCHistory[1].mandate_id === replacementCID,
"Core retains one unchanged implementation attempt plus both the stale historical and fresh current check receipts")
const featureCBegins = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "begin"
    && request.data.feature_id === featureC.id)
const featureCReports = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "report"
    && request.data.feature_id === featureC.id)
assert(featureCBegins.length === 1 && featureCReports.length === 1,
"criterion-only replacement reaches terminal close with no extra begin or report")
const writeRequests = permissions.map((request) => ({
  action: request.action,
  resource: JSON.parse(request.resources[0]),
}))
assert(writeRequests.every(({ resource }) => resource.repository_root === process.cwd()),
  "simulated permission requests are bound to the exact temporary project root")
console.log(`AC1 composed ALL adapter/Core fixture and AC2/E5 lifecycle extension passed; simulated permission.assert calls=${permissions.length}; methodological confirmations=NOT_INSTRUMENTED; material clarifications=NOT_INSTRUMENTED`)
if (efficiencyMetrics) {
  const operationCounts = {}
  for (const request of protocolRequests) {
    const operation = request.operation ?? request.action ?? "unknown"
    operationCounts[operation] = (operationCounts[operation] ?? 0) + 1
  }
  const profilePath = process.env.EVOSPEC_EXECUTION_EFFICIENCY_PROFILE
  assert(typeof profilePath === "string", "measurement profile path is supplied")
  const profileRows = (await Bun.file(profilePath).exists())
    ? (await Bun.file(profilePath).text()).trim().split("\\n").filter(Boolean).map(JSON.parse)
    : []
  const derivedCalls = {}
  for (const row of profileRows) {
    for (const [name, count] of Object.entries(row.derived_calls ?? {})) {
      derivedCalls[name] = (derivedCalls[name] ?? 0) + count
    }
  }
  const profileInputBytes = profileRows.reduce((sum, row) => sum + row.stdin_bytes, 0)
  const profileOutputBytes = profileRows.reduce((sum, row) => sum + row.stdout_bytes, 0)
  assert(profileRows.length === coreProcessCount
    && profileInputBytes === coreInputBytes
    && profileOutputBytes === coreOutputBytes
    && nodeVerificationProcesses === checks.length,
  "measurement profile agrees with the observed Core and Node process boundaries")
  console.log("COMPOSED_FIXTURE " + JSON.stringify({
    scripted_tool_invocations: scriptedToolInvocations,
    real_core_operations: protocolRequests.length,
    operation_counts: operationCounts,
    node_verification_processes: nodeVerificationProcesses,
    simulated_permission_assertions: permissions.length,
    input_snapshot_operations: protocolRequests.filter((request) =>
      request.operation === "input_snapshot" || request.action === "input_snapshot").length,
    repository_input_snapshot_calls: derivedCalls.repository_input_snapshot ?? 0,
    repository_scan_calls: derivedCalls._scan_once ?? 0,
    repository_scans_per_snapshot: derivedCalls.repository_input_snapshot
      ? Number(((derivedCalls._scan_once ?? 0)
        / derivedCalls.repository_input_snapshot).toFixed(2))
      : null,
    derived_call_counts: derivedCalls,
    raw_protocol_stdin_bytes: coreInputBytes,
    raw_protocol_stdout_bytes: coreOutputBytes,
    profile_rows: profileRows.length,
    fixture_wall_seconds: Number(((performance.now() - measurementStartedAt) / 1000).toFixed(3)),
    measurement_boundary: "raw Core protocol stdin/stdout bytes; JSONL per Core subprocess; mock host permissions",
    profile_path: profilePath,
  }))
}
                ''',
                encoding="utf-8",
            )
            environment = os.environ.copy()
            existing_pythonpath = environment.get("PYTHONPATH")
            environment["PYTHONPATH"] = (
                str(source_root)
                if not existing_pythonpath
                else str(source_root) + os.pathsep + existing_pythonpath
            )
            profile_path = root.parent / f"{root.name}-profile.jsonl"
            if efficiency_metrics:
                self.addCleanup(profile_path.unlink, missing_ok=True)
                environment["EVOSPEC_EXECUTION_EFFICIENCY_PROFILE"] = str(profile_path)
            if python_criterion:
                environment["EVOSPEC_EXECUTION_EFFICIENCY_METRICS"] = "0"
                environment["VIRTUAL_ENV"] = str(workspace / "consumer-venv")
            completed = subprocess.run(
                ("bun", "run", str(runner), *((python_criterion,) if python_criterion else ())),
                cwd=root, capture_output=True, text=True, check=False,
                env=environment,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
            if python_criterion:
                return
            self.assertIn(
                "AC1 composed ALL adapter/Core fixture and AC2/E5 lifecycle extension passed",
                completed.stdout,
            )
            summary = next(
                (
                    line for line in completed.stdout.splitlines()
                    if line.startswith("AC1 composed ALL adapter/Core fixture")
                ),
                "",
            )
            self.assertRegex(
                summary,
                r"simulated permission\.assert calls=\d+; methodological confirmations=NOT_INSTRUMENTED; material clarifications=NOT_INSTRUMENTED",
            )
            print(summary)
            if efficiency_metrics:
                metric = next(
                    (
                        line.removeprefix("COMPOSED_FIXTURE ")
                        for line in completed.stdout.splitlines()
                        if line.startswith("COMPOSED_FIXTURE ")
                    ),
                    "",
                )
                self.assertTrue(metric, completed.stdout)
                profile = [
                    json.loads(line)
                    for line in profile_path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                metric_data = json.loads(metric)
                derived_calls: dict[str, int] = {}
                for row in profile:
                    for name, count in row.get("derived_calls", {}).items():
                        derived_calls[name] = derived_calls.get(name, 0) + count
                self.assertEqual(metric_data["profile_rows"], len(profile))
                self.assertEqual(
                    metric_data["derived_call_counts"],
                    derived_calls,
                )
                metric_data["python_test_wall_seconds"] = round(
                    time.perf_counter() - fixture_started, 3,
                )
                print("COMPOSED_FIXTURE " + json.dumps(metric_data, sort_keys=True))

    def test_composed_partial_plugin_binds_exact_task_increment_and_recovery_scope(self) -> None:
        source_root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(
            prefix="evospec-ac3-composed-partial-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        ) as temporary:
            root = Path(temporary)
            installed = integrate(root, dry_run=False, remove=False)
            self.assertFalse(installed.conflicts)
            self.assertIn(IMPLEMENTATION_GUIDE, installed.changed)
            manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
            self.assertIn(IMPLEMENTATION_GUIDE, manifest["resources"])
            self.assertEqual(
                sha256((root / IMPLEMENTATION_GUIDE).read_bytes()).hexdigest(),
                manifest["resources"][IMPLEMENTATION_GUIDE],
            )
            runner = root / "partial-runner.ts"
            runner.write_text(
                '''import plugin from "./.opencode/plugins/evospec/index.ts"
import { createHash } from "node:crypto"
import { mkdir } from "node:fs/promises"

const definitions = [], permissions = [], protocolRequests = [], pendingReads = [], checkRuns = []
const nativeSpawn = Bun.spawn.bind(Bun)
const assert = (condition, message) => { if (!condition) throw new Error(message) }
let activeSession = "ses-ac3-primary"
let callNumber = 0
let checkOrigin = "core-verify"
const runtime = {
  command: { transform: async (register) => register({ add: (command) => {
    if (command.name === "evospec.complete") completeCommand = command
  } }) },
  tool: {
    transform: async (register) => register({ add: (tool) => definitions.push(tool) }),
    list: async () => definitions.map((tool) => ({ id: tool.name })),
  },
  session: {
    get: async ({ sessionID }) => {
      assert(sessionID === activeSession, "Core root belongs to the exact executing session")
      return { agent: "assistant", location: { directory: process.cwd() } }
    },
    context: async () => transcript,
    synthetic: async () => {},
    hook: async () => {},
  },
  permission: {
    assert: async (request) => {
      permissions.push(request)
      const operation = JSON.parse(request.resources[0]).operation
      assert(request.sessionID === activeSession
        && request.agent === "assistant" &&
        (["accept", "close"].includes(operation) ? request.source === undefined :
        request.source?.type === "tool"
        && request.source.messageID === `msg-${activeSession}`
        && request.source.id === `call-${callNumber}`),
      "each simulated permission assertion binds the current session and invoking tool")
    },
  },
}
let completeCommand
await plugin.setup(runtime)
Object.defineProperty(Bun, "spawn", {
  value(command, options) {
    if (Array.isArray(command) && command[1] === "--test") {
      checkRuns.push({ target: command.at(-1), origin: checkOrigin })
    }
    if (options.stdin !== undefined) {
      pendingReads.push(options.stdin.text().then((text) => protocolRequests.push(JSON.parse(text))))
    }
    // Retain full authority for the detailed lifecycle assertions in this fixture.
    return nativeSpawn(command.filter((arg) => arg !== "--opencode-compact"), options)
  },
})
const continuityTool = definitions.find((tool) => tool.name === "evospec_continuity")
assert(continuityTool, "the packaged continuity tool remains the sole composed writer")
const context = () => ({
  sessionID: activeSession, agent: "assistant",
  messageID: `msg-${activeSession}`, id: `call-${callNumber}`,
  signal: new AbortController().signal,
})
let transcript = []
const call = async (operation, expectedRevision, data = {}) => {
  callNumber++
  const args = {
    operation,
    ...(expectedRevision === undefined ? {} : { expected_revision: expectedRevision }),
    data,
  }
  const caller = context()
  const result = await continuityTool.execute(args, caller)
  const response = JSON.parse(result.content)
  if (response.error) throw new Error(`${response.error.code}: ${response.error.detail}`)
  const continuity = response.core?.continuity ?? response.continuity
  assert(continuity && typeof continuity.revision === "number",
    `real Core continuity is returned for ${operation}`)
  if (operation === "status" && continuity.feature_context) transcript = [
    { type: "assistant", id: caller.messageID, content: [{
      type: "tool", name: continuityTool.name, id: caller.id,
      state: { status: "completed", input: args, content: [{ type: "text", text: result.content }] },
    }] },
    { type: "assistant", id: `display-${caller.id}`, content: [{ type: "text", text: continuity.feature_context.text }] },
  ]
  return continuity
}
const guideReads = []
const routeGuide = async (operation) => {
  const status = await call("status", undefined)
  const before = guideReads.length
  if (operation === "implement" && ["PARTIAL", "ALL"].includes(status.mandate?.mode)) {
    const path = ".opencode/skills/evospec/IMPLEMENTATION.md"
    const manifest = await Bun.file(".evospec/opencode-resources.json").json()
    const expectedHash = manifest.resources?.[path]
    assert(typeof expectedHash === "string", "the installed ownership manifest names the composed guide")
    const bytes = await Bun.file(path).bytes()
    const digest = createHash("sha256").update(bytes).digest("hex")
    assert(digest === expectedHash, "the selected guide bytes match the installed manifest hash")
    const text = new TextDecoder().decode(bytes)
    assert(text.includes("clear request to handle an exact priority first")
      && text.includes("replace_mandate_id")
      && text.includes("target-only request stays"),
    "the actually read installed guide documents explicit priority return without scope widening")
    guideReads.push({
      operation, mode: status.mandate.mode, path,
      bytes: bytes.byteLength, sha256: digest,
    })
    return { status, guide: text }
  }
  assert(guideReads.length === before, `${operation} reads no companion guide`)
  return { status, guide: null }
}
const runFixtureTest = async (target) => {
  const previousOrigin = checkOrigin
  checkOrigin = "task-effect"
  try {
    const child = Bun.spawn(["node", "--test", target], {
      stdout: "pipe", stderr: "pipe",
    })
    const [exitCode, stdout, stderr] = await Promise.all([
      child.exited, new Response(child.stdout).text(), new Response(child.stderr).text(),
    ])
    assert(exitCode === 0, `${target} failed: ${stdout}\\n${stderr}`)
    return stdout
  } finally {
    checkOrigin = previousOrigin
  }
}
const verify = async (taskID, criterion) => {
  const previousOrigin = checkOrigin
  checkOrigin = "core-verify"
  try {
    current = await call("verify", current.revision, {
      feature_id: feature.id, task_id: taskID,
      criterion_id: criterion.id, mandate_id: current.mandate.id,
    })
    const task = current.selected_feature.tasks.find((item) => item.id === taskID)
    const check = current.selected_feature.criteria
      .find((item) => item.id === criterion.id).check
    assert(task.status === "COMPLETED" && check.status === "VERIFIED"
      && check.exit_code === 0,
    `${criterion.check_target} passes as a fresh Core-linked check for ${taskID}`)
    return current
  } finally {
    checkOrigin = previousOrigin
  }
}

await mkdir("src", { recursive: true })
await mkdir("tests", { recursive: true })
await Bun.write("tests/persistence.test.mjs", `import assert from "node:assert/strict"
import test from "node:test"
import { loadTasks, saveTasks } from "../src/persistence.mjs"

const storage = () => {
  const values = new Map()
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
  }
}

test("task records survive reload and malformed data fails closed", () => {
  const local = storage()
  const tasks = [{ id: "1", title: "Write tests", completed: false }]
  saveTasks(local, tasks)
  assert.deepEqual(loadTasks(local), tasks)
  local.setItem("evospec-tasks", "{malformed")
  assert.deepEqual(loadTasks(local), [])
})
`)
await Bun.write("tests/completion.test.mjs", `import assert from "node:assert/strict"
import test from "node:test"
import { completeTask, filterTasks } from "../src/complete-filter.mjs"

test("completion is retained and active/completed tasks are filtered", () => {
  const tasks = [
    { id: "1", title: "Finish feature", completed: false },
    { id: "2", title: "Keep working", completed: false },
  ]
  const completed = completeTask(tasks, "1")
  assert.deepEqual(filterTasks(completed, "completed"), [completed[0]])
  assert.deepEqual(filterTasks(completed, "active"), [completed[1]])
  assert.equal(tasks[0].completed, false)
})
`)
await Bun.write("tests/integrated.test.mjs", `import assert from "node:assert/strict"
import test from "node:test"
import { loadTasks, saveTasks } from "../src/persistence.mjs"
import { completeTask, filterTasks } from "../src/complete-filter.mjs"

test("a persisted task can be completed and filtered after reload", () => {
  const values = new Map()
  const local = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
  }
  saveTasks(local, [
    { id: "1", title: "Finish feature", completed: false },
    { id: "2", title: "Keep working", completed: false },
  ])
  const afterReload = loadTasks(local)
  const afterCompletion = completeTask(afterReload, "1")
  saveTasks(local, afterCompletion)
  const finalTasks = loadTasks(local)
  assert.deepEqual(filterTasks(finalTasks, "completed"), [finalTasks[0]])
  assert.deepEqual(filterTasks(finalTasks, "active"), [finalTasks[1]])
})
`)
const featureRequest = {
  title: "Partial scope fixture",
  outcome: "Task records persist, completion works, and the combined flow passes an isolated functional check.",
  criteria: [
    { description: "The persisted task flow completes and filters records after reload.", check_kind: "node-test", check_target: "tests/integrated.test.mjs" },
    { description: "Task records survive reload and malformed data is ignored.", check_kind: "node-test", check_target: "tests/persistence.test.mjs" },
    { description: "Tasks can be completed and filtered.", check_kind: "node-test", check_target: "tests/completion.test.mjs" },
  ],
  increments: [
    { title: "Final task flow", outcome: "Exercise the combined persistence and completion behavior." },
    { title: "Task implementation", outcome: "Persist task records and implement completion/filtering operations." },
    { title: "Completion behavior check", outcome: "Functionally verify completion and active/completed filtering." },
  ],
  tasks: [
    { title: "Run the integrated task-flow check", description: "Exercise persisted task completion and filtering after the prioritized implementation; do not change source unless the test exposes a defect.", increment_index: 0, criteria: [0], depends_on: [] },
    { title: "Implement persistence and task operations", description: "Save and reload task records, handle malformed data, and provide completion/filtering behavior.", increment_index: 1, criteria: [1], depends_on: [] },
    { title: "Run the completion/filtering behavior check", description: "Exercise completion and active/completed filtering against the implemented task operations without changing source inputs.", increment_index: 2, criteria: [2], depends_on: [] },
  ],
}
let current = await call("specify", 0, featureRequest)
const feature = current.selected_feature
const [task1, task2, task3] = feature.tasks
const [criterion1, criterion2, criterion3] = feature.criteria
const [increment1, increment2, increment3] = feature.increments
const beforeStale = permissions.length
let rejected = false
try {
  await call("implement", current.revision - 1, {
    feature_id: feature.id, phase: "start",
  })
} catch (error) { rejected = String(error).includes("STALE_REVISION") }
await Promise.all(pendingReads)
assert(rejected && permissions.length === beforeStale
  && !protocolRequests.some((request) =>
    request.operation === "implement" && request.data.phase === "start"),
"stale default starts fail before permission or Core mutation")

const startRevision = current.revision
current = await call("implement", current.revision, {
  feature_id: feature.id, phase: "start", mode: "PARTIAL",
  task_ids: [task2.id], increment_ids: [increment3.id], close_feature: false,
})
const mandate = current.mandate
const startPermission = JSON.parse(permissions.at(-1).resources[0])
assert(mandate.mode === "PARTIAL" && mandate.close_feature === false
  && JSON.stringify(mandate.task_ids) === JSON.stringify([task2.id])
  && JSON.stringify(mandate.increment_ids) === JSON.stringify([increment3.id])
  && mandate.tasks.map((task) => task.id).join(",") === `${task2.id},${task3.id}`
  && mandate.tasks.every((task) => task.id !== task1.id)
  && mandate.criteria_scope.map((item) => item.id).join(",") === `${criterion2.id},${criterion3.id}`,
"Core projects exactly the selected Task plus the selected Increment without expanding to the first Task")
assert(startPermission.operation === "implement"
  && startPermission.feature_id === feature.id
  && startPermission.current_mandate_id === null
  && startPermission.replace_mandate_id === null
  && startPermission.expected_revision === startRevision
  && startPermission.mode === "PARTIAL"
  && JSON.stringify(startPermission.task_ids) === JSON.stringify([task2.id])
  && JSON.stringify(startPermission.increment_ids) === JSON.stringify([increment3.id])
  && startPermission.close_feature === false,
"the simulated host permission resource binds the exact partial IDs, Feature, revision, and non-close intent")
const mandateID = mandate.id
const statusRoute = await routeGuide("status")
assert(statusRoute.status.mandate.mode === "PARTIAL" && statusRoute.guide === null
  && guideReads.length === 0,
"a scripted read-only status route selects no companion guide")
const partialGuideRoute = await routeGuide("implement")
assert(partialGuideRoute.status.mandate.mode === "PARTIAL"
  && partialGuideRoute.guide.includes("replace_mandate_id"),
"canonical PARTIAL implementation status selects the installed composed guide")

const beforeInvalidStart = current.revision
rejected = false
try {
  await call("implement", current.revision, {
    feature_id: feature.id, phase: "start", mode: "PARTIAL",
    task_ids: [task2.id], increment_ids: [increment3.id], close_feature: true,
  })
} catch (error) { rejected = String(error).includes("partial mandate cannot request whole-Feature closure") }
const partialClosePermission = JSON.parse(permissions.at(-1).resources[0])
assert(rejected && current.revision === beforeInvalidStart
  && partialClosePermission.mode === "PARTIAL"
  && partialClosePermission.close_feature === true,
"Core refuses partial closure while the host request records the exact rejected intent")

rejected = false
try {
  await call("implement", current.revision, {
    feature_id: feature.id, phase: "start", mode: "ALL",
  })
} catch (error) { rejected = String(error).includes("MANDATE_ACTIVE") }
const wideningPermission = JSON.parse(permissions.at(-1).resources[0])
assert(rejected && current.revision === beforeInvalidStart
  && wideningPermission.current_mandate_id === mandateID
  && wideningPermission.mode === "ALL"
  && JSON.stringify(wideningPermission.task_ids) === JSON.stringify([task2.id])
  && JSON.stringify(wideningPermission.increment_ids) === JSON.stringify([increment3.id])
  && current.mandate.id === mandateID
  && current.mandate.mode === "PARTIAL"
  && current.mandate.status === "PENDING"
  && JSON.stringify(current.mandate.task_ids) === JSON.stringify([task2.id])
  && JSON.stringify(current.mandate.increment_ids) === JSON.stringify([increment3.id]),
"the legacy full-mode spelling cannot replace or widen an active partial mandate")

rejected = false
try {
  await call("tasks", current.revision, {
    feature_id: feature.id, mandate_id: mandateID,
    task_title: "Out-of-scope task", task_description: "Must remain outside the mandate.",
    increment_id: increment1.id, criteria_ids: [criterion1.id], depends_on: [],
  })
} catch (error) { rejected = String(error).includes("MANDATE_SCOPE") }
assert(rejected && current.revision === beforeInvalidStart
  && current.selected_feature.tasks.length === 3,
"partial authority rejects a newly requested Task outside its exact Task/Increment bounds")

const queued = await call("implement", current.revision, {
  feature_id: feature.id, mandate_id: mandateID, phase: "queue",
})
assert(queued.mandate.next_task === task2.id
  && queued.mandate.tasks.map((task) => task.id).join(",") === `${task2.id},${task3.id}`,
"read-only queue exposes only the next Task inside the partial mandate")
let begun = await call("implement", queued.revision, {
  feature_id: feature.id, task_id: task2.id, mandate_id: mandateID, phase: "begin",
})
await Bun.write("src/persistence.mjs", `const KEY = "evospec-tasks"

export function saveTasks(storage, tasks) {
  storage.setItem(KEY, JSON.stringify(tasks))
}

export function loadTasks(storage) {
  try {
    const value = JSON.parse(storage.getItem(KEY) || "[]")
    return Array.isArray(value) ? value.filter((task) =>
      task && typeof task.id === "string" && typeof task.title === "string"
      && typeof task.completed === "boolean") : []
  } catch {
    return []
  }
}
`)
await Bun.write("src/complete-filter.mjs", `export function completeTask(tasks, id) {
  return tasks.map((task) =>
    task.id === id ? { ...task, completed: true } : task)
}

export function filterTasks(tasks, filter = "all") {
  return tasks.filter((task) =>
    filter === "active" ? !task.completed
      : filter === "completed" ? task.completed : true)
}
`)
const persistenceOutput = await runFixtureTest("tests/persistence.test.mjs")
assert(persistenceOutput.includes("task records survive reload")
  && checkRuns.at(-1).origin === "task-effect",
 "Task 2 has a real persistence and malformed-data behavior effect before reporting")
const completionImplementationOutput = await runFixtureTest("tests/completion.test.mjs")
assert(completionImplementationOutput.includes("completion is retained"),
"Task 2 also implements completion/filtering behavior exercised by its exact test target")
current = await call("implement", begun.revision, {
  feature_id: feature.id, task_id: task2.id, mandate_id: mandateID,
  phase: "report", result: "SUCCEEDED",
  report: "Implemented persistence and completion/filtering operations; both focused node tests passed.",
})
await verify(task2.id, criterion2)
assert(current.mandate.next_task === task3.id
  && current.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 0,
"Core advances to the selected Increment Task while preserving unselected Task history")
begun = await call("implement", current.revision, {
  feature_id: feature.id, task_id: task3.id, mandate_id: mandateID, phase: "begin",
})
const completionOutput = await runFixtureTest("tests/completion.test.mjs")
assert(completionOutput.includes("completion is retained")
  && checkRuns.at(-1).origin === "task-effect",
"Task 3 has a real completion/filter behavior effect without changing source inputs")
current = await call("implement", begun.revision, {
  feature_id: feature.id, task_id: task3.id, mandate_id: mandateID,
  phase: "report", result: "SUCCEEDED",
  report: "The linked completion/filtering behavior test passed with no source input changes.",
})
await verify(task3.id, criterion3)
assert(current.mandate.status === "FINISHED"
  && current.mandate.tasks.map((task) => task.id).join(",") === `${task2.id},${task3.id}`
  && current.mandate.close_feature === false
  && current.selected_feature.status === "OPEN"
  && current.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 0,
"partial completion finishes only selected work and leaves the Feature open")

const revisionBeforeImplicitContinuation = current.revision
current = await call("implement", current.revision, {
  feature_id: feature.id, phase: "start",
})
const continuedPermission = JSON.parse(permissions.at(-1).resources[0])
const continuedWire = protocolRequests.findLast((request) =>
  request.operation === "implement" && request.data.phase === "start")
assert(current.revision === revisionBeforeImplicitContinuation
  && current.mandate.id === mandateID
  && continuedPermission.mode === "PARTIAL"
  && continuedPermission.current_mandate_id === mandateID
  && JSON.stringify(continuedPermission.task_ids) === JSON.stringify([task2.id])
  && JSON.stringify(continuedPermission.increment_ids) === JSON.stringify([increment3.id])
  && continuedWire.data.mode === undefined
  && continuedWire.data.task_ids === undefined
  && continuedWire.data.increment_ids === undefined
  && current.mandate.tasks.map((task) => task.id).join(",") === `${task2.id},${task3.id}`,
"an omitted mode on continued recovery is permission-normalized to exact existing PARTIAL bounds without changing Core wire or mandate")

const partialStatus = await call("status", undefined)
const priorTask2 = partialStatus.selected_feature.tasks.find((task) => task.id === task2.id)
const priorTask3 = partialStatus.selected_feature.tasks.find((task) => task.id === task3.id)
const priorEvidence = new Map([
  [task2.id, {
    attempt: priorTask2.completion_evidence.implementation_attempt.evidence_ref,
    attemptRow: priorTask2.attempt_history[0],
    checkRefs: priorTask2.completion_evidence.check_refs,
    check: partialStatus.selected_feature.criteria
      .find((criterion) => criterion.id === criterion2.id).check,
  }],
  [task3.id, {
    attempt: priorTask3.completion_evidence.implementation_attempt.evidence_ref,
    attemptRow: priorTask3.attempt_history[0],
    checkRefs: priorTask3.completion_evidence.check_refs,
    check: partialStatus.selected_feature.criteria
      .find((criterion) => criterion.id === criterion3.id).check,
  }],
])
assert(partialStatus.mandate.id === mandateID
  && partialStatus.mandate.mode === "PARTIAL"
  && partialStatus.mandate.status === "FINISHED"
  && priorTask2.status === "COMPLETED" && priorTask3.status === "COMPLETED"
  && priorTask2.attempt_history.length === 1 && priorTask3.attempt_history.length === 1
  && partialStatus.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 0
  && priorEvidence.get(task2.id).checkRefs.length === 1
  && priorEvidence.get(task3.id).checkRefs.length === 1,
"the exact partial scope finishes with one attributable attempt and a current linked check per selected Task")

const priorTask2Check = priorEvidence.get(task2.id).check
const priorTask3Check = priorEvidence.get(task3.id).check
assert(priorTask2Check.status === "VERIFIED" && priorTask3Check.status === "VERIFIED"
  && [priorEvidence.get(task2.id), priorEvidence.get(task3.id)].every((prior) =>
    prior.attemptRow.feature_id === feature.id
    && prior.attemptRow.feature_cycle === partialStatus.selected_feature.cycle
    && prior.attemptRow.task_digest === prior.check.task_digest
    && prior.check.feature_id === feature.id
    && prior.check.feature_cycle === partialStatus.selected_feature.cycle
    && prior.check.task_digest === prior.attemptRow.task_digest
    && prior.check.mandate_id === mandateID
    && prior.check.evidence_status === "VERIFIED"),
"both original attempts and checks match the exact Task definition and Feature cycle")

const partialLedger = JSON.parse(await Bun.file(".evospec/continuity.json").text())
const priorAttemptRows = new Map(partialLedger.attempts
  .filter((attempt) => [task2.id, task3.id].includes(attempt.task_id))
  .map((attempt) => [attempt.task_id, attempt]))
assert(priorAttemptRows.size === 2
  && priorAttemptRows.get(task2.id).mandate_id === mandateID
  && priorAttemptRows.get(task3.id).mandate_id === mandateID,
"the original partial Task reports are durable under the original mandate before replacement")

current = await call("implement", partialStatus.revision, {
  feature_id: feature.id, phase: "start", mode: "ALL",
  close_feature: false, replace_mandate_id: mandateID,
})
const allMandateID = current.mandate.id
const replacementPermission = JSON.parse(permissions.at(-1).resources[0])
assert(allMandateID !== mandateID && current.mandate.mode === "ALL"
  && current.mandate.close_feature === false
  && replacementPermission.operation === "implement"
  && replacementPermission.feature_id === feature.id
  && replacementPermission.current_mandate_id === mandateID
  && replacementPermission.replace_mandate_id === mandateID
  && replacementPermission.expected_revision === partialStatus.revision
  && replacementPermission.mode === "ALL"
  && replacementPermission.close_feature === false,
"the same Feature explicitly replaces only its finished partial mandate with ALL at the current revision")
const allGuideRoute = await routeGuide("implement")
current = allGuideRoute.status
assert(current.mandate.id === allMandateID && current.mandate.mode === "ALL"
  && allGuideRoute.guide.includes("replace_mandate_id")
  && guideReads.map((entry) => entry.mode).join(",") === "PARTIAL,ALL",
"canonical ALL implementation status selects the same installed guide at the scope transition")

for (const [taskID, prior] of priorEvidence) {
  const carried = current.selected_feature.tasks.find((task) => task.id === taskID)
  assert(carried.status === "COMPLETED"
    && carried.completion_evidence.implementation_attempt.evidence_ref === prior.attempt
    && carried.completion_evidence.implementation_attempt.mandate_id === mandateID
    && carried.completion_evidence.implementation_attempt.reused_from_prior_mandate === true
    && carried.attempt_history[0].task_digest === prior.attemptRow.task_digest
    && JSON.stringify(carried.completion_evidence.check_refs) === JSON.stringify(prior.checkRefs),
  `ALL immediately carries ${taskID}'s unchanged partial attempt and current check refs without replay: ${JSON.stringify({ carried, prior })}`)
}
assert(current.mandate.tasks.map((task) => task.id).join(",") ===
  `${task1.id},${task2.id},${task3.id}`
  && current.mandate.next_task === task1.id
  && current.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 0,
"the exact remaining integrated-test Task becomes next under ALL; existing effects are not started again")
const currentGuidePath = ".opencode/skills/evospec/IMPLEMENTATION.md"
assert(guideReads.every((entry) => entry.path === currentGuidePath)
  && !guideReads.some((entry) => entry.path.includes("LEGACY.md")),
"the composed fixture reads only its selected installed guide, never the legacy companion")

const integratedStart = await call("implement", current.revision, {
  feature_id: feature.id, task_id: task1.id,
  mandate_id: allMandateID, phase: "begin",
})
const integratedOutput = await runFixtureTest("tests/integrated.test.mjs")
assert(integratedOutput.includes("persisted task can be completed and filtered")
  && checkRuns.at(-1).origin === "task-effect",
"the remaining ALL Task runs a real cross-module functional test without changing application inputs")
activeSession = "ses-ac3-recovery"
const recovered = await call("status", undefined)
assert(recovered.mandate.id === allMandateID && recovered.mandate.mode === "ALL"
  && recovered.mandate.status === "UNKNOWN_EFFECT"
  && recovered.active_attempt.task_id === task1.id
  && recovered.active_attempt.session_id === "ses-ac3-primary"
  && recovered.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 1,
"a fresh session sees the exact remaining ALL Task's unknown outcome and original attempt")
rejected = false
try {
  await call("implement", recovered.revision, {
    feature_id: feature.id, task_id: task1.id, mandate_id: allMandateID, phase: "begin",
  })
} catch (error) { rejected = String(error).includes("EXECUTION_BUSY") }
assert(rejected, "the fresh session cannot replay the unresolved integrated Task")
rejected = false
try {
  await call("implement", recovered.revision, {
    feature_id: feature.id, task_id: task1.id, mandate_id: allMandateID,
    phase: "report", result: "SUCCEEDED", report: "Do not retarget the original Task attempt.",
  })
} catch (error) { rejected = String(error).includes("OUTCOME_UNKNOWN") }
assert(rejected, "the fresh session cannot report the original session's unresolved attempt")
current = await call("resume", recovered.revision, {
  feature_id: feature.id, task_id: task1.id, mandate_id: allMandateID,
  reconcile: "COMPLETE",
  evidence_ref: `fixture:ac3-integrated-test:${createHash("sha256").update(integratedOutput).digest("hex")}`,
})
assert(current.active_attempt === null
  && current.mandate.id === allMandateID
  && current.mandate.mode === "ALL"
  && current.selected_feature.tasks.find((task) => task.id === task1.id).attempts === 1
  && current.selected_feature.tasks.find((task) => task.id === task1.id)
    .attempt_history[0].mandate_id === allMandateID
  && integratedStart.active_attempt.mandate_id === allMandateID,
"fresh-session reconciliation records the actual integrated check without another begin")
await verify(task1.id, criterion1)
const readyToAccept = await call("status", undefined)
assert(readyToAccept.mandate.id === allMandateID
  && readyToAccept.mandate.mode === "ALL"
  && readyToAccept.mandate.status === "FINISHED"
  && readyToAccept.mandate.coverage.tasks_completed === 3
  && readyToAccept.mandate.coverage.increments_finished === 3
  && readyToAccept.selected_feature.close_readiness.status === "ACCEPTANCE_REQUIRED"
  && readyToAccept.selected_feature.tasks.map((task) => task.attempts).join(",") === "1,1,1",
"ALL finishes every accepted Task/Increment with one attempt each and still requires explicit Feature acceptance")
for (const [taskID, prior] of priorEvidence) {
  const finalTask = readyToAccept.selected_feature.tasks.find((task) => task.id === taskID)
  const check = readyToAccept.selected_feature.criteria
    .find((criterion) => criterion.id === (taskID === task2.id ? criterion2.id : criterion3.id)).check
  assert(finalTask.completion_evidence.implementation_attempt.evidence_ref === prior.attempt
    && finalTask.completion_evidence.implementation_attempt.reused_from_prior_mandate === true
    && finalTask.attempt_history[0].feature_id === feature.id
    && finalTask.attempt_history[0].feature_cycle === readyToAccept.selected_feature.cycle
    && finalTask.attempt_history[0].task_digest === prior.attemptRow.task_digest
    && JSON.stringify(finalTask.completion_evidence.check_refs) === JSON.stringify(prior.checkRefs)
    && check.status === "VERIFIED"
    && check.evidence_ref === prior.checkRefs[0]
    && check.reused_from_prior_mandate === true
    && check.task_digest === prior.attemptRow.task_digest,
  `final acceptance still uses the attributable, current pre-switch evidence for ${taskID}`)
}
await Promise.all(pendingReads)
const finalLedgerBeforeAcceptance = JSON.parse(await Bun.file(".evospec/continuity.json").text())
assert(finalLedgerBeforeAcceptance.mandate_history.some((item) => item.id === mandateID)
  && finalLedgerBeforeAcceptance.mandates[feature.id].id === allMandateID
  && finalLedgerBeforeAcceptance.attempts.filter((attempt) =>
    [task1.id, task2.id, task3.id].includes(attempt.task_id)).length === 3
  && priorEvidence.get(task2.id).checkRefs.every((reference) =>
    finalLedgerBeforeAcceptance.checks.some((check) => check.evidence_ref === reference))
  && priorEvidence.get(task3.id).checkRefs.every((reference) =>
    finalLedgerBeforeAcceptance.checks.some((check) => check.evidence_ref === reference)),
"the ledger retains the prior mandate, exact original attempts, and both pre-switch check receipts")

const completionTarget = await call("status", undefined)
assert(completionTarget.selected_feature_id === feature.id,
  "the session displays the intended completion target")
if (completionTarget.selection_scope !== "session") {
  await call("use", completionTarget.revision, { feature_id: feature.id })
}
await completeCommand.execute({ sessionID: activeSession, prompt: { text: "" }, delivery: "steer" })
current = await call("status", undefined)
const acceptance = current.selected_feature.acceptance
assert(acceptance.status === "CONSUMED"
  && acceptance.tasks.find((task) => task.task_id === task2.id).attempt_mandate_id === mandateID
  && acceptance.tasks.find((task) => task.task_id === task2.id).task_digest
    === priorEvidence.get(task2.id).attemptRow.task_digest
  && JSON.stringify(acceptance.tasks.find((task) => task.task_id === task2.id).check_refs)
    === JSON.stringify(priorEvidence.get(task2.id).checkRefs)
  && acceptance.tasks.find((task) => task.task_id === task3.id).attempt_mandate_id === mandateID
  && acceptance.tasks.find((task) => task.task_id === task3.id).task_digest
    === priorEvidence.get(task3.id).attemptRow.task_digest
  && JSON.stringify(acceptance.tasks.find((task) => task.task_id === task3.id).check_refs)
    === JSON.stringify(priorEvidence.get(task3.id).checkRefs),
"explicit acceptance binds the old partial attempts and their current linked checks")
assert(current.selected_feature.status === "CLOSED"
  && current.selected_feature.closure_history.at(-1).acceptance_id === acceptance.id
  && current.selected_feature.closure_history.at(-1).mandate_id === allMandateID
  && current.selected_feature.tasks.map((task) => task.attempts).join(",") === "1,1,1",
"one explicit close records the ALL mandate and preserves every original Task attempt")
const finalStatus = await call("status", undefined)
assert(finalStatus.selected_feature.status === "CLOSED"
  && finalStatus.mandate.id === allMandateID
  && finalStatus.mandate_history.some((item) => item.id === mandateID),
"closed status retains the exact ALL and historical PARTIAL mandate identities")
await Promise.all(pendingReads)
const partialStarts = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "start")
assert(partialStarts.length === 5
  && partialStarts[0].data.mode === "PARTIAL"
  && partialStarts[0].data.task_ids.join(",") === task2.id
  && partialStarts[0].data.increment_ids.join(",") === increment3.id
  && partialStarts[3].data.mode === undefined
  && partialStarts[4].data.mode === "ALL"
  && partialStarts[4].data.replace_mandate_id === mandateID,
"the real packaged adapter forwards partial continuation unchanged and the one explicit exact-ID ALL replacement")
const finalStarts = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "start")
const taskBegins = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "begin")
const taskReports = protocolRequests.filter((request) =>
  request.operation === "implement" && request.data.phase === "report")
assert(finalStarts.filter((request) => request.data.replace_mandate_id === mandateID).length === 1
  && taskBegins.filter((request) => request.data.task_id === task2.id).length === 1
  && taskBegins.filter((request) => request.data.task_id === task3.id).length === 1
  && taskBegins.filter((request) => request.data.task_id === task1.id).length === 2
  && taskReports.filter((request) => request.data.task_id === task2.id).length === 1
  && taskReports.filter((request) => request.data.task_id === task3.id).length === 1
  && taskReports.filter((request) => request.data.task_id === task1.id).length === 1
  && checkRuns.filter((run) => run.origin === "core-verify").length === 3
  && checkRuns.some((run) => run.origin === "core-verify" && run.target === criterion1.check_target)
  && checkRuns.some((run) => run.origin === "core-verify" && run.target === criterion2.check_target)
  && checkRuns.some((run) => run.origin === "core-verify" && run.target === criterion3.check_target),
"the initial two partial attempts are not replayed; Core runs the exact linked checks through the adapter: "
  + JSON.stringify({ begins: taskBegins.length, reports: taskReports.length, checkRuns }))
console.log("AC3 partial-to-ALL adapter/Core fixture passed " + JSON.stringify({
  simulated_permission_assert_calls: permissions.length,
  guide_reads: guideReads,
  core_check_runs: checkRuns.filter((run) => run.origin === "core-verify"),
  task_effect_runs: checkRuns.filter((run) => run.origin === "task-effect"),
  prior_attempt_refs: [...priorEvidence].map(([task_id, evidence]) => ({
    task_id, attempt: evidence.attempt, check_refs: evidence.checkRefs,
  })),
  final_state: finalStatus.selected_feature.status,
  methodological_confirmations: "NOT_INSTRUMENTED",
  material_clarifications: "NOT_INSTRUMENTED",
}))
''',
                encoding="utf-8",
            )
            environment = os.environ.copy()
            existing_pythonpath = environment.get("PYTHONPATH")
            environment["PYTHONPATH"] = (
                str(source_root)
                if not existing_pythonpath
                else str(source_root) + os.pathsep + existing_pythonpath
            )
            completed = subprocess.run(
                ("bun", "run", str(runner)),
                cwd=root, capture_output=True, text=True, check=False,
                env=environment,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
            summary = next(
                (
                    line for line in completed.stdout.splitlines()
                    if line.startswith("AC3 partial-to-ALL adapter/Core fixture passed ")
                ),
                "",
            )
            self.assertIn('"final_state":"CLOSED"', summary)
            self.assertIn('"mode":"PARTIAL"', summary)
            self.assertIn('"mode":"ALL"', summary)
            self.assertIn('"methodological_confirmations":"NOT_INSTRUMENTED"', summary)
            self.assertIn('"material_clarifications":"NOT_INSTRUMENTED"', summary)
            print(summary)





    def test_clean_install_writes_hashed_manifest_and_preserves_foreign_files_and_config(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "opencode.json"
            config_content = '{\n  "$schema": "https://opencode.ai/config.json",\n  "instructions": ["custom.md"],\n  "other": true\n}\n'
            config.write_text(config_content, encoding="utf-8")
            foreign = root / ".opencode" / "commands" / "speckit.plan.md"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("foreign Spec-Kit command\n", encoding="utf-8")
            specify = root / ".specify" / "presets" / "lean" / "README.md"
            specify.parent.mkdir(parents=True)
            specify.write_text("foreign Spec-Kit material\n", encoding="utf-8")
            before = {config: config.read_bytes(), foreign: foreign.read_bytes(), specify: specify.read_bytes()}

            result = self.registry.integrate(root, "opencode", dry_run=False, remove=False)

            self.assertEqual(result.conflicts, ())
            self.assertIn(PLUGIN, result.changed)
            self.assertIn(MANIFEST, result.changed)
            manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
            packaged = _resource_bytes()
            self.assertEqual(manifest["schema"], 1)
            self.assertEqual(manifest["integration"], "opencode")
            self.assertEqual(
                manifest["resources"],
                {path: sha256(content).hexdigest() for path, content in sorted(packaged.items())},
            )
            self.assertTrue((root / PLUGIN).is_file())
            self.assertTrue((root / SKILL).is_file())
            self.assertEqual(
                len(tuple((root / ".opencode" / "commands").glob("evospec.*.md"))),
                len(COMMANDS),
            )
            self.assertFalse((root / ".opencode" / "tools" / "evospec.ts").exists())
            self.assertFalse((root / ".opencode" / "instructions" / "evospec.md").exists())
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            self.assertEqual(
                json.loads((integration_registry_path(root)).read_text(encoding="utf-8")),
                {"providers": ["opencode"], "schema": 1},
            )

    def test_install_is_idempotent_and_inspection_is_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            second = self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            inspection = self.provider.inspect(root)

            self.assertTrue(first.changed)
            self.assertEqual(second.changed, ())
            self.assertEqual(inspection.state, "CURRENT")
            self.assertEqual(inspection.manifest, "CURRENT")
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_inspection_canonicalizes_equivalent_alias_root_read_only(self) -> None:
        with TemporaryDirectory() as temporary:
            fixture = Path(temporary)
            root = fixture / "root"
            root.mkdir()
            alternate = fixture / "alternate"
            alternate.mkdir()
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
            alias_root = alternate / ".." / root.name
            self.assertEqual(alias_root.resolve(), root.resolve())

            inspection = self.provider.inspect(alias_root)

            self.assertEqual(inspection.state, "CURRENT")
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_dry_run_previews_manifest_and_registry_without_writes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)

            result = self.registry.integrate(root, "opencode", dry_run=True, remove=False)

            self.assertIn(MANIFEST, result.changed)
            self.assertIn(".evospec/integrations.json", result.changed)
            self.assertEqual(tuple(root.iterdir()), ())

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            integrate(root)
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            result = self.registry.refresh(root, dry_run=True)

            self.assertEqual(result.changed, (".evospec/integrations.json",))
            self.assertEqual({path: path.read_bytes() for path in before}, before)

        with TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            relative_root = Path(os.path.relpath(root, Path.cwd()))

            result = self.registry.integrate(relative_root, "opencode", dry_run=True, remove=False)

            self.assertIn(".evospec/integrations.json", result.changed)
            self.assertEqual(tuple(root.iterdir()), ())

    def test_install_claims_exact_v2_resources_without_rewriting_them(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            packaged = _resource_bytes()
            tracked_resources = (
                SKILL, IMPLEMENTATION_GUIDE,
                *(f".opencode/commands/{name}" for name in COMMANDS),
            )
            before: dict[Path, bytes] = {}
            for target in tracked_resources:
                path = root / target
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(packaged[target])
                before[path] = path.read_bytes()

            result = self.registry.integrate(root, "opencode", dry_run=False, remove=False)

            self.assertEqual(result.conflicts, ())
            self.assertIn(PLUGIN, result.changed)
            self.assertIn(MANIFEST, result.changed)
            self.assertNotIn(SKILL, result.changed)
            self.assertTrue(set(tracked_resources).isdisjoint(result.changed))
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            self.assertEqual(self.provider.inspect(root).state, "CURRENT")

    def test_refresh_restores_missing_manifest_owned_resource_and_preserves_foreign_files(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            target = root / PLUGIN
            target.unlink()
            foreign = root / ".opencode" / "tools" / "foreign.ts"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("export default {}\n", encoding="utf-8")

            result = self.registry.refresh(root, dry_run=False)

            self.assertEqual(result.conflicts, ())
            self.assertEqual(result.changed, (PLUGIN,))
            self.assertTrue(target.is_file())
            self.assertEqual(foreign.read_text(encoding="utf-8"), "export default {}\n")
            self.assertEqual(self.provider.inspect(root).state, "CURRENT")

    def test_refresh_and_remove_preserve_unregistered_dangling_manifest_symlink(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            manifest_path = root / MANIFEST
            stale_resource = root / PLUGIN
            stale_resource.write_bytes(stale_resource.read_bytes() + b"\nuser edit\n")
            retired = ".opencode/plugins/evospec/continuation.mjs"
            retired_path = root / retired
            retired_path.parent.mkdir(parents=True, exist_ok=True)
            retired_bytes = b"previously managed continuation resource\n"
            retired_path.write_bytes(retired_bytes)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(retired_bytes).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            unknown_resource = root / ".opencode/commands/user-owned.md"
            unknown_resource.write_bytes(b"user-owned command\n")
            integration_registry_path(root).unlink()

            missing_target = manifest_path.with_name("missing-manifest-target.json")
            try:
                manifest_path.unlink()
                manifest_path.symlink_to(missing_target.name)
            except OSError as error:
                self.skipTest(f"dangling symlink fixture is unavailable: {error}")
            self.assertFalse(missing_target.exists())
            link_target = os.readlink(manifest_path)
            preserved = {
                stale_resource: stale_resource.read_bytes(),
                retired_path: retired_path.read_bytes(),
                unknown_resource: unknown_resource.read_bytes(),
            }

            refreshed = self.registry.refresh(root, dry_run=False)
            removed = self.registry.integrate(root, "opencode", dry_run=False, remove=True)

            self.assertEqual(refreshed.conflicts, (MANIFEST,))
            self.assertEqual(removed.conflicts, (MANIFEST,))
            self.assertEqual(refreshed.changed, ())
            self.assertEqual(removed.changed, ())
            self.assertTrue(manifest_path.is_symlink())
            self.assertEqual(os.readlink(manifest_path), link_target)
            self.assertFalse(missing_target.exists())
            self.assertEqual({path: path.read_bytes() for path in preserved}, preserved)
            self.assertFalse(integration_registry_path(root).exists())

    def test_refresh_updates_only_manifest_verified_previous_bytes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            previous = _resource_bytes()
            updated = dict(previous)
            updated[PLUGIN] = previous[PLUGIN] + b"\n// V2 resource update\n"

            with patch("evospec.opencode_integration._resource_bytes", return_value=updated):
                result = self.registry.refresh(root, dry_run=False)
                inspection = self.provider.inspect(root)

            self.assertEqual(result.conflicts, ())
            self.assertIn(PLUGIN, result.changed)
            self.assertIn(b"V2 resource update", (root / PLUGIN).read_bytes())
            self.assertEqual(inspection.state, "CURRENT")

    def test_refresh_reports_apply_time_conflict_to_cli(self) -> None:
        from evospec.cli import main

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
            plugin = root / PLUGIN
            plan_provider = OpenCodeIntegrationProvider._plan
            updated = {**_resource_bytes(), SKILL: b"updated skill\n"}

            def delete_after_planning(provider: OpenCodeIntegrationProvider, *args, **kwargs):
                plan = plan_provider(provider, *args, **kwargs)
                assert isinstance(plan, writer._Plan)
                image = plan.observed[plugin]
                assert image is not None
                self.assertEqual(image.content, before[plugin])
                plugin.unlink()
                return plan

            output = StringIO()
            with (
                patch.object(OpenCodeIntegrationProvider, "_plan", new=delete_after_planning),
                patch.object(writer, "_resource_bytes", return_value=updated),
                patch.object(writer, "_publish", wraps=writer._publish) as publish,
            ):
                status = main(("--project", temporary, "integrate", "--refresh"), output)
            publish.assert_not_called()
            self.assertEqual(status, 2)
            self.assertEqual(output.getvalue(), f"ERROR conflicts: {PLUGIN}\n")
            self.assertFalse(plugin.exists())
            del before[plugin]
            self.assertEqual({path: path.read_bytes() for path in root.rglob("*") if path.is_file()}, before)

    def test_batch_rejects_redirected_root_and_replaced_provider_registry(self) -> None:
        with TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            root, home = parent / "project", private_fixture_home(parent)
            root.mkdir()
            with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
                self.assertEqual(self.registry.integrate(root, "opencode", dry_run=False, remove=False).conflicts, ())
                record_integration_project(root, project_directory_id(root), remove=False)
                identity = load_integration_index()[root]
                registry = integration_registry_path(root)
                original = registry.rename(root / "original-provider-registry")
                registry.write_bytes(original.read_bytes())
                with self.assertRaisesRegex(IntegrationRegistryError, "registry was replaced"):
                    check_indexed_project(root, identity)
                registry.unlink()
                original.rename(registry)
                record_integration_project(root, project_directory_id(root), remove=False)
                identity = load_integration_index()[root]
                moved = root.rename(parent / "moved")
                try:
                    root.symlink_to(moved, target_is_directory=True)
                except OSError as error:
                    self.skipTest(f"directory symlinks not available: {error}")
                plugin_before = (moved / PLUGIN).read_bytes()
                with self.assertRaisesRegex(IntegrationRegistryError, "redirected"):
                    integrate(root, indexed=identity)
                self.assertEqual((moved / PLUGIN).read_bytes(), plugin_before)

    def test_refresh_removes_digest_owned_retired_resources_and_preserves_unknown_files(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            retired = ".opencode/plugins/evospec/continuation.mjs"
            retired_path = root / retired
            retired_path.parent.mkdir(parents=True, exist_ok=True)
            retired_bytes = b"previously managed continuation resource\n"
            retired_path.write_bytes(retired_bytes)
            foreign = root / ".opencode/commands/user-owned.md"
            foreign.write_bytes(b"untracked user command\n")
            foreign_before = foreign.read_bytes()
            manifest_path = root / MANIFEST
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(retired_bytes).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            inspection = self.provider.inspect(root)
            self.assertEqual(inspection.state, "STALE")
            self.assertIn((retired, "RETIRED_OWNED"), inspection.resources)

            result = self.registry.refresh(root, dry_run=False)

            self.assertEqual(result.conflicts, ())
            self.assertIn(retired, result.changed)
            self.assertFalse(retired_path.exists())
            self.assertEqual(foreign.read_bytes(), foreign_before)
            refreshed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(
                refreshed_manifest["resources"],
                {path: sha256(content).hexdigest() for path, content in sorted(_resource_bytes().items())},
            )

    def test_080_refresh_replaces_only_the_owned_command_surface(self) -> None:
        prefix = ".opencode/commands/evospec."
        added = {f"{prefix}{name}.md" for name in ("review", "converge", "list")}
        constitution = f"{prefix}constitution.md"
        retired = {f"{prefix}{name}.md" for name in ("tasks", "verify", "pause", "close", "complete")}
        candidate = _resource_bytes()
        previous = {path: content for path, content in candidate.items() if path not in added}
        previous.update({path: f"old {path}\n".encode() for path in retired})
        previous[PLUGIN] = b'// Previous plugin owned by the manifest.\nconst name = "evospec.constitution"\n'
        previous[constitution] = b"Previously owned command template\n"
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("evospec.opencode_integration._resource_bytes", return_value=previous), patch(
                "evospec.opencode_integration._RETIRED_RESOURCES", frozenset(),
            ):
                self.assertFalse(self.registry.integrate(root, "opencode", dry_run=False, remove=False).conflicts)
            modified = constitution
            (root / modified).write_bytes(b"user changes")
            foreign = sorted(added)[0]
            (root / foreign).write_bytes(b"user command")
            before = {path: (root / path).read_bytes() for path in (*previous, foreign, MANIFEST)}
            result = self.registry.refresh(root, dry_run=False)
            self.assertEqual(set(result.conflicts), {modified, foreign})
            self.assertEqual({path: (root / path).read_bytes() for path in before}, before)
            (root / modified).write_bytes(previous[modified])
            (root / foreign).unlink()
            refreshed = self.registry.refresh(root, dry_run=False)
            self.assertFalse(refreshed.conflicts)
            self.assertEqual(set(refreshed.changed), retired | added | {MANIFEST, PLUGIN, constitution})
            self.assertEqual((root / constitution).read_bytes(), candidate[constitution])
            self.assertEqual((root / PLUGIN).read_bytes(), candidate[PLUGIN])
            self.assertEqual(self.provider.inspect(root).state, "CURRENT")

    def test_unmanifested_retired_residue_blocks_inspection_and_refresh(self) -> None:
        cases = (
            (".opencode/plugins/evospec/continuation.mjs", False),
            (".opencode/plugins/evospec/continuation.mjs", True),
            (".opencode/commands/evospec.complete.md", True),
            (".opencode/commands/evospec.close.md", True),
        )
        for retired, already_integrated in cases:
            with self.subTest(retired=retired, already_integrated=already_integrated), TemporaryDirectory() as temporary:
                root = Path(temporary)
                if already_integrated:
                    self.registry.integrate(root, "opencode", dry_run=False, remove=False)
                residue = root / retired
                residue.parent.mkdir(parents=True, exist_ok=True)
                residue.write_bytes(b"unowned retired resource\n")
                before = {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                }

                inspection = self.provider.inspect(root)
                result = self.registry.refresh(root, dry_run=False)

                self.assertEqual(inspection.state, "CONFLICT")
                self.assertIn((retired, "RETIRED_CONFLICT"), inspection.resources)
                self.assertEqual(result.changed, ())
                self.assertIn(retired, result.conflicts)
                self.assertEqual(
                    {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                    before,
                )

    def test_dangling_unowned_retired_symlink_is_reported_without_following(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            retired = ".opencode/commands/evospec.init.md"
            link = root / retired
            link.parent.mkdir(parents=True)
            missing_target = link.with_name("missing-retired-target.md")
            try:
                link.symlink_to(missing_target.name)
            except OSError as error:
                self.skipTest(f"dangling symlink fixture is unavailable: {error}")
            link_target = os.readlink(link)

            inspection = self.provider.inspect(root)
            result = self.registry.refresh(root, dry_run=False)

            self.assertEqual(inspection.state, "CONFLICT")
            self.assertIn((retired, "RETIRED_CONFLICT"), inspection.resources)
            self.assertIn(retired, result.conflicts)
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link), link_target)
            self.assertFalse(missing_target.exists())

    def test_unreadable_owned_retired_resource_is_reported_and_preserved(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            retired = ".opencode/commands/evospec.init.md"
            retired_path = root.resolve() / retired
            retired_path.write_bytes(b"owned retired resource\n")
            manifest_path = root / MANIFEST
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(retired_path.read_bytes()).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            original_read_bytes = Path.read_bytes

            def deny_retired_read(path: Path) -> bytes:
                if path == retired_path:
                    raise PermissionError("injected unreadable retired resource")
                return original_read_bytes(path)

            with patch.object(Path, "read_bytes", deny_retired_read):
                inspection = self.provider.inspect(root)
                result = self.registry.refresh(root, dry_run=False)

            self.assertEqual(inspection.state, "UNREADABLE")
            self.assertIn((retired, "RETIRED_UNREADABLE"), inspection.resources)
            self.assertIn(retired, result.conflicts)
            self.assertEqual(
                {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                before,
            )

    def test_remove_deletes_digest_owned_retired_resources_only(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            retired = ".opencode/commands/evospec.start.md"
            retired_path = root / retired
            retired_path.write_bytes(b"previously managed start command\n")
            foreign = root / ".opencode/commands/user-owned.md"
            foreign.write_bytes(b"untracked user command\n")
            manifest_path = root / MANIFEST
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(retired_path.read_bytes()).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            foreign_before = foreign.read_bytes()

            result = self.registry.integrate(root, "opencode", dry_run=False, remove=True)

            self.assertEqual(result.conflicts, ())
            self.assertIn(retired, result.changed)
            self.assertFalse(retired_path.exists())
            self.assertFalse((root / MANIFEST).exists())
            self.assertEqual(foreign.read_bytes(), foreign_before)

    def test_modified_retired_resource_blocks_refresh_and_remove_without_changes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            retired = ".opencode/commands/evospec.doctor.md"
            retired_path = root / retired
            retired_path.write_bytes(b"user-modified retired command\n")
            manifest_path = root / MANIFEST
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resources"][retired] = sha256(b"old managed command\n").hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            refreshed = self.registry.refresh(root, dry_run=False)
            removed = self.registry.integrate(root, "opencode", dry_run=False, remove=True)
            inspection = self.provider.inspect(root)

            self.assertEqual(refreshed.conflicts, (retired,))
            self.assertEqual(removed.conflicts, (retired,))
            self.assertEqual(inspection.state, "CONFLICT")
            self.assertIn((retired, "RETIRED_CONFLICT"), inspection.resources)
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_retired_manifest_path_through_symlinked_parent_is_preserved(self) -> None:
        with TemporaryDirectory() as temporary, TemporaryDirectory() as outside_temporary:
            root = Path(temporary)
            outside = Path(outside_temporary)
            target = ".opencode/commands/evospec.init.md"
            content = b"old managed command\n"
            (outside / "evospec.init.md").write_bytes(content)
            commands = root / ".opencode/commands"
            commands.parent.mkdir(parents=True)
            try:
                commands.symlink_to(outside, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"symlink fixture is unavailable: {error}")
            manifest_path = root / MANIFEST
            manifest_path.parent.mkdir(parents=True)
            manifest = {
                "integration": "opencode",
                "resources": {target: sha256(content).hexdigest()},
                "schema": 1,
            }
            manifest_path.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            manifest_before = manifest_path.read_bytes()

            result = integrate(root, remove=True)

            self.assertEqual(
                set(result.conflicts),
                {target, *(f".opencode/commands/{name}" for name in COMMANDS)},
            )
            self.assertEqual((outside / "evospec.init.md").read_bytes(), content)
            self.assertEqual(manifest_path.read_bytes(), manifest_before)

    def test_user_modified_managed_resource_blocks_refresh_and_remove(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            integrate(root)
            target = root / PLUGIN
            target.write_bytes(target.read_bytes() + b"\nuser edit\n")
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            refreshed = integrate(root)
            removed = integrate(root, remove=True)
            inspection = self.provider.inspect(root)

            self.assertEqual(refreshed.conflicts, (PLUGIN,))
            self.assertEqual(removed.conflicts, (PLUGIN,))
            self.assertEqual(inspection.state, "CONFLICT")
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_unmanifested_v1_install_is_never_adopted_migrated_or_deleted(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy_tool = root / ".opencode" / "tools" / "evospec.ts"
            legacy_tool.parent.mkdir(parents=True)
            legacy_tool.write_text("// EvoSpec-managed: opencode-v1\nexport default {}\n", encoding="utf-8")
            legacy_command = root / ".opencode" / "commands" / "evospec.start.md"
            legacy_command.parent.mkdir(parents=True, exist_ok=True)
            legacy_command.write_text("<!-- EvoSpec-managed: opencode-v1 -->\nlegacy command\n", encoding="utf-8")
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            refreshed = self.registry.refresh(root, dry_run=False)
            installed = self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            removed = self.registry.integrate(root, "opencode", dry_run=False, remove=True)

            self.assertIn(".opencode/tools/evospec.ts", refreshed.conflicts)
            self.assertEqual(installed.conflicts, refreshed.conflicts)
            self.assertEqual(removed.conflicts, refreshed.conflicts)
            self.assertFalse((root / PLUGIN).exists())
            self.assertFalse((root / MANIFEST).exists())
            self.assertFalse(integration_registry_path(root).exists())
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_unmanifested_v2_target_collision_and_unsafe_hardlink_are_preserved(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / ".opencode" / "commands" / COMMANDS[0]
            target.parent.mkdir(parents=True)
            target.write_text("user command\n", encoding="utf-8")
            original = target.read_bytes()

            result = integrate(root)

            self.assertEqual(result.conflicts, (target.relative_to(root).as_posix(),))
            self.assertEqual(target.read_bytes(), original)
            self.assertFalse((root / MANIFEST).exists())

        with TemporaryDirectory() as temporary, TemporaryDirectory() as external_temporary:
            root = Path(temporary)
            external = Path(external_temporary) / "external.ts"
            external.write_text("user-owned\n", encoding="utf-8")
            target = root / PLUGIN
            target.parent.mkdir(parents=True)
            os.link(external, target)

            result = integrate(root)

            self.assertEqual(result.conflicts, (PLUGIN,))
            self.assertEqual(external.read_text(encoding="utf-8"), "user-owned\n")
            self.assertFalse((root / MANIFEST).exists())

    def test_existing_opencode_json_is_never_read_or_mutated(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "opencode.json"
            original = "{ malformed but user-owned\n"
            config.write_text(original, encoding="utf-8")

            result = integrate(root)

            self.assertEqual(result.conflicts, ())
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            self.assertFalse((root / ".opencode" / "instructions" / "evospec.md").exists())

    def test_remove_deletes_only_manifest_owned_resources_and_preserves_foreign_material(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            foreign_paths = {
                root / ".opencode" / "commands" / "speckit.plan.md": "foreign Spec-Kit command\n",
                root / ".opencode" / "skills" / "foreign" / "SKILL.md": "foreign skill\n",
                root / ".opencode" / "tools" / "foreign.ts": "foreign tool\n",
                root / ".specify" / "presets" / "lean" / "README.md": "foreign Spec-Kit material\n",
            }
            for path, content in foreign_paths.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            config = root / "opencode.json"
            config.write_text('{"instructions":["user.md"],"other":true}\n', encoding="utf-8")
            before = {path: path.read_bytes() for path in (*foreign_paths, config)}

            result = self.registry.integrate(root, "opencode", dry_run=False, remove=True)

            self.assertEqual(result.conflicts, ())
            self.assertIn(MANIFEST, result.changed)
            self.assertFalse((root / PLUGIN).exists())
            self.assertFalse((root / MANIFEST).exists())
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            self.assertEqual(
                json.loads(integration_registry_path(root).read_text(encoding="utf-8")),
                {"providers": [], "schema": 1},
            )

    def test_corrupt_or_unsafe_manifest_blocks_all_writes(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            integrate(root)
            manifest = root / MANIFEST
            manifest.write_text('{"schema":1,"integration":"opencode","resources":{".opencode/commands/user-owned.md":"' + "0" * 64 + '"}}', encoding="utf-8")
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

            result = integrate(root)

            self.assertEqual(result.conflicts, (MANIFEST,))
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_manifest_write_failure_rolls_back_resources_and_created_directories(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            original_publish = writer._publish

            def fail_manifest(path: Path, *args, **kwargs) -> None:
                if path == root / MANIFEST:
                    raise OSError("injected manifest write failure")
                original_publish(path, *args, **kwargs)

            with (
                patch.object(writer, "_publish", new=fail_manifest),
                self.assertRaisesRegex(OSError, "injected manifest write failure"),
            ):
                integrate(root)

            self.assertEqual(tuple(root.iterdir()), ())

    def test_mkdir_followup_failure_reports_unverified_directory_left_in_place(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            directory = (root / PLUGIN).parent
            directory.parent.mkdir(parents=True)
            original_identity = writer.project_directory_id
            failed = False

            def fail_once(path: Path) -> tuple[int, int]:
                nonlocal failed
                if path == directory and not failed:
                    self.assertTrue(directory.is_dir())
                    failed = True
                    raise IntegrationRegistryError("injected mkdir identity lookup failure")
                return original_identity(path)

            with (
                patch.object(writer, "project_directory_id", new=fail_once),
                self.assertRaisesRegex(
                    OSError, r"rollback incomplete: \.opencode/plugins/evospec "
                    r"\(created directory identity unverified; left in place\)",
                ),
            ):
                integrate(root)
            self.assertTrue(failed)
            self.assertEqual(tuple(directory.iterdir()), ())
            self.assertFalse((root / MANIFEST).exists())

    def test_registry_write_failure_rolls_back_resources_manifest_and_directories(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry_path = integration_registry_path(root)
            original_publish = writer._publish

            def fail_registry(path: Path, *args, **kwargs) -> None:
                if path == registry_path:
                    raise OSError("injected registry write failure")
                original_publish(path, *args, **kwargs)

            with (
                patch.object(writer, "_publish", new=fail_registry),
                self.assertRaisesRegex(OSError, "injected registry write failure"),
            ):
                self.registry.integrate(root, "opencode", dry_run=False, remove=False)

            self.assertEqual(tuple(root.iterdir()), ())

    def test_remove_failure_rolls_back_every_deleted_file(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            integrate(root)
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
            fail_path = root / f".opencode/commands/{COMMANDS[0]}"
            original_unlink = Path.unlink

            def fail_first_delete(path: Path, missing_ok: bool = False) -> None:
                if path == fail_path:
                    raise OSError("injected resource delete failure")
                original_unlink(path, missing_ok=missing_ok)

            with (
                patch.object(Path, "unlink", new=fail_first_delete),
                self.assertRaisesRegex(OSError, "injected resource delete failure"),
            ):
                integrate(root, remove=True)

            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_rollback_reports_stale_enrollment_and_explicit_refresh_reenrolls(self) -> None:
        self._exercise_enrollment_rollback(hold_inode=False)

    @unittest.skipUnless(os.name == "posix", "requires POSIX replacement of an open registry")
    def test_posix_removal_rollback_changes_inode_while_old_registry_is_open(self) -> None:
        self._exercise_enrollment_rollback(hold_inode=True)

    def _exercise_enrollment_rollback(self, *, hold_inode: bool) -> None:
        from evospec.cli import main

        with TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            root, home = parent / "project", private_fixture_home(parent)
            root.mkdir()
            with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
                project = ("--project", str(root), "integrate")
                self.assertEqual(main((*project, "opencode"), StringIO()), 0)
                registry = integration_registry_path(root)
                enrolled = load_integration_index()[root]
                before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
                empty_registry = writer.integration_registry_content(set()).encode("utf-8")
                original_sync = FileOperations.fsync_directory
                original_registration = writer._registration_id
                failed_sync = False

                def sync(io: FileOperations, directory: Path) -> None:
                    nonlocal failed_sync
                    if directory == registry.parent and not failed_sync and registry.read_bytes() == empty_registry:
                        failed_sync = True
                        raise OSError("injected sync failure after unregistering")
                    original_sync(io, directory)

                def changed_identity(path: Path) -> tuple[int, int, int] | None:
                    actual = original_registration(path)
                    return (*actual[:2], enrolled[-1] + 1) if failed_sync and actual is not None else actual

                @contextmanager
                def fixture_identity():
                    if hold_inode:
                        with registry.open("rb") as old:
                            yield
                            self.assertEqual(old.read(), before[registry])
                            self.assertNotEqual(registry.lstat().st_ino, enrolled[3])
                    else:
                        with patch.object(writer, "_registration_id", new=changed_identity):
                            yield

                with fixture_identity():
                    output = StringIO()
                    with patch.object(FileOperations, "fsync_directory", new=sync):
                        self.assertEqual(main((*project, "opencode", "--remove"), output), 2)
                    self.assertTrue(failed_sync)
                    self.assertIn(
                        "rollback incomplete: .evospec/integrations.json (bytes restored but registration identity changed",
                        output.getvalue(),
                    )
                    self.assertIn("run `evospec integrate --refresh` from the project root", output.getvalue())
                    self.assertEqual({path: path.read_bytes() for path in root.rglob("*") if path.is_file()}, before)
                    self.assertEqual(load_integration_index()[root], enrolled)
                    batch_output = StringIO()
                    self.assertEqual(main(("integrate", "update"), batch_output), 2)
                    self.assertIn("SKIPPED (OpenCode provider registry was replaced or changed)", batch_output.getvalue())
                    self.assertEqual(main((*project, "--refresh"), StringIO()), 0)
                    self.assertNotEqual(load_integration_index()[root], enrolled)
                    check_indexed_project(root, load_integration_index()[root])

    def test_plan_drift_before_first_effect_is_a_conflict(self) -> None:
        from evospec.cli import main

        for target in (PLUGIN, MANIFEST, ".evospec/integrations.json"):
            with self.subTest(target=target), TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                self.registry.integrate(root, "opencode", dry_run=False, remove=False)
                previous = _resource_bytes()
                updated = {**previous, PLUGIN: previous[PLUGIN] + b"\n// refresh\n"}
                original_apply = writer._apply
                before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
                before[root / target] += b"\n"

                def edit_then_apply(*args, **kwargs) -> IntegrationResult:
                    (root / target).write_bytes(before[root / target])
                    return original_apply(*args, **kwargs)

                output = StringIO()
                with (
                    patch.object(writer, "_resource_bytes", return_value=updated),
                    patch.object(writer, "_apply", new=edit_then_apply),
                ):
                    status = main(("--project", str(root), "integrate", "--refresh"), output)
                self.assertEqual(status, 2)
                self.assertEqual(output.getvalue(), f"ERROR conflicts: {target}\n")
                self.assertEqual({path: path.read_bytes() for path in root.rglob("*") if path.is_file()}, before)

    def test_create_is_exclusive_even_if_destination_appears_after_recheck(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            target = root / PLUGIN
            target.parent.mkdir(parents=True)
            effect = "rename" if os.name == "nt" else "link"
            publish = getattr(os, effect)

            def publish_after_external_create(source: Path, destination: Path) -> None:
                if destination == target:
                    target.write_bytes(b"other writer\n")
                publish(source, destination)

            with patch.object(os, effect, new=publish_after_external_create):
                result = integrate(root)
            self.assertEqual(result, IntegrationResult((), (PLUGIN,)))
            self.assertEqual(target.read_bytes(), b"other writer\n")
            self.assertEqual(tuple(target.parent.iterdir()), (target,))
            self.assertFalse((root / MANIFEST).exists())

    def test_rollback_preserves_later_edit_and_restores_effect_that_failed_sync(self) -> None:
        from evospec.cli import main

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            self.registry.integrate(root, "opencode", dry_run=False, remove=False)
            previous = _resource_bytes()
            updated = {**previous, PLUGIN: previous[PLUGIN] + b"\n// refresh\n", SKILL: b"new skill\n"}
            before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
            after_user_edit = b"later user edit\n"
            original_sync = FileOperations.fsync_directory
            failed_sync = False

            def sync(io: FileOperations, directory: Path) -> None:
                nonlocal failed_sync
                if directory == (root / SKILL).parent and not failed_sync:
                    failed_sync = True
                    self.assertEqual((root / SKILL).read_bytes(), updated[SKILL])
                    self.assertEqual((root / PLUGIN).read_bytes(), updated[PLUGIN])
                    (root / PLUGIN).write_bytes(after_user_edit)
                    raise OSError("injected directory sync failure")
                original_sync(io, directory)

            output = StringIO()
            with (
                patch.object(writer, "_resource_bytes", return_value=updated),
                patch.object(FileOperations, "fsync_directory", new=sync),
            ):
                status = main(("--project", str(root), "integrate", "--refresh"), output)
            self.assertTrue(failed_sync)
            self.assertEqual(status, 2)
            self.assertIn(f"{SKILL}: publication durability is uncertain", output.getvalue())
            self.assertIn(f"rollback incomplete: {PLUGIN} (changed, unsafe, or unreadable target)", output.getvalue())
            before[root / PLUGIN] = after_user_edit
            self.assertEqual({path: path.read_bytes() for path in root.rglob("*") if path.is_file()}, before)

    def test_writers_hold_the_shared_lock_once_per_root_including_indexed_refresh(self) -> None:
        from evospec.cli import main

        with TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            roots = (parent / "one", parent / "two")
            for root in roots:
                root.mkdir()
            transaction = ContinuityPersistence.transaction
            original_apply = writer._apply
            load = writer.load_integration_providers
            active: list[Path] = []
            visits: list[Path] = []

            @contextmanager
            def observe_lock(persistence: ContinuityPersistence):
                self.assertEqual(active, [], "no nested or cross-root writer lock")
                with transaction(persistence):
                    active.append(persistence.root)
                    visits.append(persistence.root)
                    try:
                        yield
                    finally:
                        active.pop()

            def apply(root: Path, *args, **kwargs) -> IntegrationResult:
                self.assertEqual(active, [root])
                return original_apply(root, *args, **kwargs)

            def read_membership(root: Path) -> tuple[str, ...]:
                self.assertEqual(active, [root])
                return load(root)

            with (
                patch.object(ContinuityPersistence, "transaction", new=observe_lock),
                patch.object(writer, "_apply", new=apply),
                patch.object(writer, "load_integration_providers", new=read_membership),
            ):
                self.assertEqual(integrate(roots[0]).conflicts, ())
                self.assertEqual(self.registry.refresh(roots[0], dry_run=False).conflicts, ())
                self.assertEqual(self.registry.integrate(roots[1], "opencode", dry_run=False, remove=False).conflicts, ())
                self.assertEqual(self.registry.refresh(roots[1], dry_run=False).conflicts, ())
                identities = {}
                for root in roots:
                    info = integration_registry_path(root).lstat()
                    identities[root] = (*project_directory_id(root), info.st_dev, info.st_ino, info.st_ctime_ns)
                previous = _resource_bytes()
                updated = {**previous, PLUGIN: previous[PLUGIN] + b"\n// indexed refresh\n"}
                (roots[0] / PLUGIN).write_bytes(b"foreign edit\n")
                output = StringIO()
                with (
                    patch("evospec.cli.load_integration_index", return_value=identities),
                    patch.object(writer, "_resource_bytes", return_value=updated),
                ):
                    self.assertEqual(main(("integrate", "update"), output), 2)
                self.assertIn(f"{roots[0]}: SKIPPED", output.getvalue())
                self.assertIn(f"{roots[1]}: REFRESHED", output.getvalue())
                self.assertEqual((roots[0] / PLUGIN).read_bytes(), b"foreign edit\n")
                self.assertEqual((roots[1] / PLUGIN).read_bytes(), updated[PLUGIN])
            self.assertEqual(visits, [roots[0], roots[0], roots[1], roots[1], *roots])

    def test_remove_is_noop_for_empty_or_unrelated_roots(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(integrate(root, remove=True).changed, ())
            self.assertEqual(tuple(root.iterdir()), ())
            config = root / "opencode.json"
            original = '{\n  "other": true\n}\n'
            config.write_text(original, encoding="utf-8")
            self.assertEqual(integrate(root, remove=True).changed, ())
            self.assertEqual(config.read_text(encoding="utf-8"), original)
