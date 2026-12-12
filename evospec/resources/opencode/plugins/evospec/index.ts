// EvoSpec-managed: opencode-v2

import { createHash } from "node:crypto"
import { realpathSync, statSync } from "node:fs"
import { dirname, isAbsolute, resolve } from "node:path"
import { isDeepStrictEqual } from "node:util"

const AGENT_COMMAND = __EVOSPEC_AGENT_COMMAND__
const MAX_PROTOCOL_RESPONSE_CHARACTERS = 262144

const string = { type: "string" }
const nullableString = { type: ["string", "null"] }
const boolean = { type: "boolean" }
const nonnegativeInteger = { type: "integer", minimum: 0 }
const stringArray = { type: "array", items: string }
const sha256 = { type: "string", pattern: "^[0-9a-f]{64}$" }

function object(properties, required = Object.keys(properties)) {
  return { type: "object", properties, required, additionalProperties: false }
}

async function drain(stream, maximumCharacters = 65536) {
  const decoder = new TextDecoder("utf-8", { fatal: true })
  const reader = stream.getReader()
  let output = ""
  let truncated = false
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    const text = decoder.decode(value, { stream: true })
    const remaining = Math.max(0, maximumCharacters - output.length)
    if (text.length > remaining) truncated = true
    if (remaining > 0) output += text.slice(0, remaining)
  }
  const final = decoder.decode()
  if (output.length < maximumCharacters) output += final.slice(0, maximumCharacters - output.length)
  if (final.length > 0 && output.length >= maximumCharacters) truncated = true
  return `${output.trim()}${truncated ? "\n[diagnostics truncated]" : ""}`
}

async function capture(process, maximumCharacters = 65536) {
  const settled = await Promise.allSettled([
    drain(process.stdout, maximumCharacters),
    drain(process.stderr, maximumCharacters),
    process.exited,
  ])
  const failure = settled.find((item) => item.status === "rejected")
  if (failure) throw failure.reason
  const [output, error, exitStatus] = settled.map((item) => item.value)
  return {
    output,
    error,
    exitStatus,
    state: exitStatus === 0 ? "SUCCEEDED" : "FAILED",
  }
}

function outcome(result, retainOutputOnFailure = false) {
  return result.exitStatus === 0 || (retainOutputOnFailure && result.output)
    ? result.output
    : result.error
}

async function sessionRoot(runtime, context) {
  if (typeof context.sessionID !== "string" || !context.sessionID) {
    throw new Error("OpenCode V2 did not provide the executing session ID")
  }
  const session = await runtime.session.get({ sessionID: context.sessionID })
  return session.location.directory
}

function criterionCommand(kind, target) {
  // Only a human-accepted, bounded test module or test file may become argv.
  // No shell or free-form command text ever enters this verifier.
  if (kind === "python-unittest" && /^tests(?:\.[A-Za-z_][A-Za-z0-9_]*)+$/.test(target)) {
    const environment = globalThis.process.env.VIRTUAL_ENV
    if (!environment || !isAbsolute(environment)) {
      throw new Error("Activate the project's Python virtual environment before starting OpenCode")
    }
    try {
      const directory = realpathSync(environment)
      const python = resolve(directory, globalThis.process.platform === "win32" ? "Scripts/python.exe" : "bin/python")
      if (statSync(resolve(directory, "pyvenv.cfg")).isFile() && statSync(python).isFile()) {
        // Keep the venv launcher path, even when the executable is a symlink to base Python.
        return [python, "-E", "-s", "-B", "-m", "unittest", "-q", target]
      }
    } catch (error) {
      if (error.code !== "ENOENT" && error.code !== "ENOTDIR") throw error
    }
    throw new Error("The activated Python virtual environment has no usable interpreter")
  }
  if (kind === "node-test" && /^tests\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\.test\.mjs$/.test(target)) {
    const node = Bun.which("node")
    if (!node || !isAbsolute(node)) throw new Error("No verifiable Node interpreter was found on PATH")
    return [node, "--test", target]
  }
  throw new Error("criterion check is not an approved deterministic test target")
}

async function spawnCommand(command, root, context, input, env, maximumCharacters = 65536) {
  const options = {
    cwd: root,
    signal: context.signal,
    windowsHide: globalThis.process.platform === "win32",
    stdout: "pipe",
    stderr: "pipe",
  }
  if (input !== undefined) options.stdin = new Blob([new TextEncoder().encode(input)])
  if (env !== undefined) options.env = env
  const process = Bun.spawn(command, options)
  return capture(process, maximumCharacters)
}

async function rawExecuteRequest(runtime, request, context, rootOverride, opencodeObserved = false) {
  const root = rootOverride ?? await sessionRoot(runtime, context)
  if (typeof root !== "string" || !isAbsolute(root)) {
    throw new Error("EvoSpec Core requires an absolute session root")
  }
  const executable = AGENT_COMMAND[0]
  try {
    if (!isAbsolute(executable) || realpathSync(executable) !== executable || !statSync(executable).isFile()) {
      throw new Error("bound executable is not a canonical file")
    }
  } catch (error) {
    throw new Error("EvoSpec Core interpreter binding is not verifiable; reinstall or refresh integration", { cause: error })
  }
  const payload = typeof request === "string" ? request : JSON.stringify(request)
  const env = Object.fromEntries(Object.entries(globalThis.process.env).filter(
    ([key]) => !/^(PYTHON|LD_|DYLD_|__PYVENV_LAUNCHER__$)/i.test(key),
  ))
  const result = await spawnCommand(
    [...AGENT_COMMAND, "--root", root, ...(opencodeObserved ? ["--opencode-observed-decision"] : [])],
    dirname(executable), context, payload,
    env, MAX_PROTOCOL_RESPONSE_CHARACTERS,
  )
  const text = outcome(result)
  if (text.endsWith("\n[diagnostics truncated]")) {
    return JSON.stringify({ error: {
      code: "PROTOCOL_RESPONSE_TOO_LARGE",
      detail: "Core response exceeded transport capacity; reread status with decision_view for scoped decisions. Do not replay a write.",
    } })
  }
  return text
}

function protocolTool(name, description, input, execute, options = undefined) {
  return {
    name,
    description,
    input,
    ...(options === undefined ? {} : { options }),
    execute: async (args, context, runtime) => ({ content: await execute(args, context, runtime) }),
  }
}
function continuityRequest(operation, expectedRevision, sessionID, data = {}) {
  return {
    action: "continuity",
    operation,
    expected_revision: expectedRevision,
    session_id: sessionID,
    data,
  }
}

function continuityValue(text) {
  const response = JSON.parse(text)
  if (response?.error) {
    throw new Error(`${response.error.code}: ${response.error.detail}`)
  }
  if (!response?.continuity || typeof response.continuity !== "object") {
    throw new Error("EvoSpec did not return canonical continuity state")
  }
  return response.continuity
}

async function preflightSpecify(runtime, context, root, expectedRevision) {
  const text = await rawExecuteRequest(
    runtime,
    continuityRequest("status", null, context.sessionID),
    context,
    root,
  )
  const response = JSON.parse(text)
  if (response?.error) {
    const error = response.error
    if (Object.keys(response).length === 1 &&
        error && typeof error === "object" && !Array.isArray(error) &&
        Object.keys(error).sort().join(",") === "code,detail" &&
        error.code === "CONTINUITY_NOT_INITIALIZED" &&
        error.detail === "use explicit specify, approved Constitution creation, or approved adoption to initialize Composed continuity") {
      if (expectedRevision !== 0) {
        throw new Error("CONTINUITY_NOT_INITIALIZED: an explicit fresh specify requires expected_revision=0")
      }
      return
    }
    continuityValue(text)
    throw new Error("EvoSpec status returned an unexpected continuity error")
  }

  const status = continuityValue(text)
  if (status.mode !== "COMPOSED" || !Number.isSafeInteger(status.revision) ||
      status.revision < 0 || Object.hasOwn(status, "status")) {
    throw new Error("EvoSpec status is incomplete or blocked; specify was not authorized")
  }
  if (expectedRevision !== status.revision) {
    throw new Error("STALE_REVISION: reread continuity status before specify")
  }
}

function canonicalContinuityInputSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
      Object.keys(snapshot).sort().join(",") !== "fingerprint,policy_digest,policy_id" ||
      typeof snapshot.policy_id !== "string" || !snapshot.policy_id.trim() ||
      !/^[0-9a-f]{64}$/.test(snapshot.policy_digest || "") ||
      !/^[0-9a-f]{64}$/.test(snapshot.fingerprint || "")) {
    throw new Error("Core did not return a complete canonical continuity input snapshot")
  }
  return snapshot
}

async function continuityInputSnapshot(runtime, expectedRevision, sessionID, context, root) {
  const current = continuityValue(await rawExecuteRequest(
    runtime,
    continuityRequest("input_snapshot", expectedRevision, sessionID),
    context,
    root,
  ))
  if (current.revision !== expectedRevision) {
    throw new Error("STALE_REVISION: Core authority changed while continuity inputs were being fingerprinted")
  }
  return canonicalContinuityInputSnapshot(current.input_snapshot)
}

function taskLinksCriterion(feature, taskID, criterionID) {
  return feature?.tasks?.some((task) =>
    task.id === taskID && Array.isArray(task.criteria_ids) && task.criteria_ids.includes(criterionID)) === true
}

function continuityWrites(operation, data) {
  if (["specify", "clarify", "plan", "change", "pause", "resume", "accept", "close",
    "reopen", "review_decision", "reconcile", "upgrade_markdown"].includes(operation)) return true
  if (operation === "use") return Object.keys(data).length > 0
  if (operation === "tasks") return data.task_title !== undefined || data.task_event !== undefined
  if (operation === "implement") return ["start", "begin", "report"].includes(data.phase)
  return false
}

function scopedDecisionCalls(message) {
  return message?.type === "assistant" && Array.isArray(message.content)
    ? message.content.filter((part) => part?.type === "tool" && part.name === "evospec_continuity" &&
        ["clarify", "constitution", "adopt"].includes(part.state?.input?.operation) &&
        ["propose", "record"].includes(part.state.input.data?.decision_phase))
    : []
}

function unreadableDecisionContext(message) {
  return message?.type === "assistant" && (!Array.isArray(message.content) ||
    message.content.some((part) => part?.type === "tool" && part.name === "evospec_continuity" &&
      typeof part.state?.input?.operation !== "string"))
}

function decisionAgreementRequired(detail) {
  return new Error(`DECISION_AGREEMENT_REQUIRED: ${detail}; show a fresh full proposal and obtain a separate reply in this session`)
}

function decisionIdentity(value) {
  return typeof value === "string" && Buffer.byteLength(value, "utf8") <= 256 &&
    !!value.trim() && !/[\x00-\x1f\x7f]/.test(value)
}

async function decisionTranscript(runtime, requester, args) {
  if (typeof runtime.session.context !== "function") {
    throw new Error("DECISION_OBSERVATION_UNAVAILABLE: OpenCode does not expose session context")
  }
  const messages = await runtime.session.context({ sessionID: requester.sessionID })
  if (!Array.isArray(messages)) throw decisionAgreementRequired("session context is unavailable")
  const current = messages.findIndex((message) => message?.id === requester.messageID)
  const calls = scopedDecisionCalls(messages[current])
  // Keep the original predicate order and fail closed; report only structural facts.
  let reason = current < 0 ? "requester message missing"
    : current !== messages.findLastIndex((message) => message?.id === requester.messageID) ? "duplicate requester message identity"
    : unreadableDecisionContext(messages[current]) ? "requester decision context unreadable"
    : calls.length !== 1 ? `expected one scoped decision call, observed ${calls.length}`
    : calls[0].id !== requester.id ? "tool call identity mismatch"
    : calls[0].state.status !== "running" ? "tool call status not running"
    : !isDeepStrictEqual(calls[0].state.input, args) ? "tool call input mismatch"
    : null
  if (reason === null) {
    for (const message of messages.slice(current + 1)) {
      if (["user", "location-switched", "compaction"].includes(message?.type)) {
        reason = `subsequent ${message.type} event`
      } else if (unreadableDecisionContext(message)) {
        reason = "subsequent decision context unreadable"
      } else if (scopedDecisionCalls(message).length > 0) {
        reason = "subsequent scoped decision call"
      }
      if (reason !== null) break
    }
  }
  if (reason !== null) {
    throw decisionAgreementRequired(`the active decision tool call is missing, changed, or ambiguous (active call: ${reason})`)
  }
  return { messages, current }
}

function decisionIssuance(messageID, callID) {
  return createHash("sha256").update(JSON.stringify([messageID, callID])).digest("hex")
}

function completedDecisionOutput(call) {
  const output = call.state.content
  return call.state.status === "completed" && Array.isArray(output) && output.length === 1 &&
    output[0]?.type === "text" && typeof output[0].text === "string" ? output[0].text : null
}

function proposalCompactCommand(output) {
  try {
    return JSON.parse(output)?.continuity?.decision_proposal?.compact_confirmation
  } catch {
    return undefined
  }
}

function presentDecisionProposal(coreText) {
  const response = JSON.parse(coreText)
  const proposal = response.continuity?.decision_proposal
  if (!proposal) return coreText
  response.continuity.decision_presentation = [
    "```text",
    proposal.adoption ? "EvoSpec project adoption (historical evidence, not current work)" :
      proposal.kind === "CONSTITUTION" ? "EvoSpec Project Constitution" : "EvoSpec scoped decision",
    `Scope: ${proposal.decision_scope}`,
    `Feature: ${proposal.feature_id ?? "(none)"}`,
    `Supersedes: ${proposal.supersedes ?? "(none)"}`,
    `Revision: ${proposal.basis_revision}`,
    ...(proposal.kind === "CONSTITUTION" ? [
      `Checkpointed Task (unchanged): ${proposal.active_task_id ?? "(none)"}`,
      `Terms: ${JSON.stringify(proposal.terms, null, 2)}`,
      `Rationale: ${proposal.rationale}`,
    ] : [`Question: ${proposal.question}`, `Decision: ${proposal.decision}`]),
    ...(proposal.adoption_paths ? [`Affected paths: ${JSON.stringify(proposal.adoption_paths)}`] : []),
    ...(proposal.adoption ? [
      "Review the entire snapshot and historical mapping below. Originals are available by source ID.",
      `Adoption: ${JSON.stringify(proposal.adoption).replaceAll("`", "\\u0060")}`,
    ] : []),
    "",
    "To confirm, reply with only:",
    proposal.compact_confirmation,
    "```",
  ].join("\n")
  return JSON.stringify(response)
}

async function observedDecisionAgreement(runtime, requester, args, proposalArgs, allowAdoptionRecovery = false) {
  const { messages, current } = await decisionTranscript(runtime, requester, args)
  const before = messages.slice(0, current)
  const index = before.findLastIndex((message) => message?.type === "user")
  const user = before[index]
  if (!user || !decisionIdentity(user.id) || typeof user.text !== "string" ||
      messages.filter((message) => message?.id === user.id).length !== 1 ||
      [user.files, user.agents, user.skills].some((items) =>
        items !== undefined && (!Array.isArray(items) || items.length !== 0))) {
    throw decisionAgreementRequired("no separate plain user confirmation was observed")
  }
  const priorUser = before.slice(0, index).findLastIndex((message) => message?.type === "user")
  const turn = before.slice(priorUser + 1)
  const priorAttempts = before.slice(index + 1).flatMap(scopedDecisionCalls)
  if (turn.some((message) => ["location-switched", "compaction"].includes(message?.type) ||
      unreadableDecisionContext(message)) ||
      priorAttempts.some((call) => !allowAdoptionRecovery || !isDeepStrictEqual(call.state.input, args))) {
    throw decisionAgreementRequired("the confirmation turn was interrupted or already attempted")
  }
  const proposalIndex = before.findLastIndex((message, i) => i > priorUser && i < index &&
    scopedDecisionCalls(message).some((call) => call.state.input.data.decision_phase === "propose"))
  const proposalMessage = before[proposalIndex]
  const calls = scopedDecisionCalls(proposalMessage)
  if (!decisionIdentity(proposalMessage?.id) || calls.length !== 1 || !decisionIdentity(calls[0].id) ||
      messages.filter((message) => message?.id === proposalMessage.id).length !== 1 ||
      !isDeepStrictEqual(calls[0].state.input, proposalArgs)) {
    throw decisionAgreementRequired("the latest proposal call is missing, changed, or ambiguous")
  }
  const proposalText = completedDecisionOutput(calls[0])
  if (proposalText === null) {
    const output = calls[0].state.content
    const reason = calls[0].state.status !== "completed" ? "status not completed"
      : !Array.isArray(output) ? "content is not an array"
      : output.length !== 1 ? `expected one content part, observed ${output.length}`
      : output[0]?.type !== "text" ? "content part is not text"
      : "text is not a string"
    throw decisionAgreementRequired(`the latest proposal has no complete tool output (tool output: ${reason})`)
  }
  const issuance = decisionIssuance(proposalMessage.id, calls[0].id)
  // Ignore only outer ASCII whitespace; retain the raw observed reply for the permission recheck.
  const command = user.text.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, "")
  let presentation = null
  let presentationIssue = null
  if (/^CONFIRM [0-9a-f]{20}$/.test(command) && proposalCompactCommand(proposalText) === command) {
    // A short code is only valid if no other visible issuance carries it.
    const collision = before.some((message) => message !== proposalMessage &&
      scopedDecisionCalls(message).some((call) => call.state.input.data.decision_phase === "propose" &&
        proposalCompactCommand(completedDecisionOutput(call)) === command))
    if (collision) throw decisionAgreementRequired("the compact code matches more than one proposal")
    const visible = before.slice(proposalIndex + 1, index).flatMap((message) =>
      message?.type === "assistant" && Array.isArray(message.content)
        ? message.content.filter((part) => part?.type === "text").map((part) => ({ id: message.id, text: part.text }))
        : [])
    // Diagnose the effective native view without exposing any transcript text.
    if (visible.length !== 1) {
      presentationIssue = `expected one assistant text part, observed ${visible.length}`
    } else if (!decisionIdentity(visible[0].id)) {
      presentationIssue = "invalid presentation message identity"
    } else if (typeof visible[0].text !== "string") {
      presentationIssue = "presentation text is not a string"
    } else if (messages.filter((message) => message?.id === visible[0].id).length !== 1) {
      presentationIssue = "ambiguous presentation message identity"
    } else {
      presentation = visible[0]
    }
  }
  return {
    issuance, proposalText, presentation, presentationIssue, command, priorAttempts: priorAttempts.length,
    agreement: { confirmation: user.text, message_id: user.id },
  }
}

async function executeScopedDecision(runtime, args, context, root) {
  const operation = args.operation
  const data = args.data
  if (!["propose", "record"].includes(data.decision_phase)) {
    throw new Error("Scoped clarify requires decision_phase propose or record")
  }
  const requester = {
    sessionID: context.sessionID, agent: context.agent, messageID: context.messageID, id: context.id,
  }
  if (!Object.values(requester).every(decisionIdentity)) {
    throw decisionAgreementRequired("OpenCode did not provide a complete requester and tool identity")
  }
  const proposalArgs = { ...args, data: { ...data, decision_phase: "propose" } }
  const recompute = async (issuance) => presentDecisionProposal(await rawExecuteRequest(runtime, continuityRequest(
    operation, args.expected_revision ?? null, requester.sessionID,
    { ...proposalArgs.data, decision_issuance: issuance },
  ), context, root))
  const sameRoot = async () => {
    const current = await sessionRoot(runtime, requester)
    return typeof current === "string" && isAbsolute(current) && resolve(current) === resolve(root)
  }
  if (data.decision_phase === "propose") {
    await decisionTranscript(runtime, requester, args)
    if (await sameRoot() && sameRequester(context, requester)) {
      context.signal?.throwIfAborted()
      return recompute(decisionIssuance(requester.messageID, requester.id))
    }
    throw decisionAgreementRequired("the proposal requester or repository changed")
  }
  const observe = () => observedDecisionAgreement(runtime, requester, args, proposalArgs, operation === "adopt")
  const observed = await observe()
  if (operation === "adopt") {
    if (!await sameRoot() || !sameRequester(context, requester)) {
      throw decisionAgreementRequired("the adoption requester or repository changed")
    }
    context.signal?.throwIfAborted()
    const recovery = await rawExecuteRequest(runtime, continuityRequest(
      operation, args.expected_revision ?? null, requester.sessionID, {
        ...data, decision_phase: "recover_admission", decision_issuance: observed.issuance,
        decision_agreement: observed.agreement,
      },
    ), context, root, true)
    if (JSON.parse(recovery)?.error?.code === "ADOPTION_NOT_ADMITTED") {
      if (observed.priorAttempts > 0) {
        throw decisionAgreementRequired("an earlier attempt has no completed admission; inspect Core status before any new proposal")
      }
    } else {
      const { decision_proposal: recovered, decision_presentation: shown, ...receipt } =
        continuityValue(presentDecisionProposal(recovery))
      const issued = continuityValue(observed.proposalText)
      if (receipt.status !== "ALREADY_ADOPTED" || !decisionIdentity(receipt.recorded_decision_id) ||
          !recovered || recovered.basis_revision !== args.expected_revision || !recovered.adoption ||
          !isDeepStrictEqual(recovered, issued.decision_proposal) || shown !== issued.decision_presentation ||
          (observed.command !== recovered.confirmation &&
            (observed.command !== recovered.compact_confirmation || observed.presentation?.text !== shown)) ||
          !isDeepStrictEqual(await observe(), observed) || !await sameRoot() || !sameRequester(context, requester)) {
        throw decisionAgreementRequired("the completed adoption no longer matches the original proposal, reply, or requester")
      }
      context.signal?.throwIfAborted()
      return JSON.stringify({ continuity: receipt })
    }
  }
  const canonical = await recompute(observed.issuance)
  const { decision_proposal: proposal, decision_presentation: presentation } = continuityValue(canonical)
  if (canonical !== observed.proposalText || !proposal || proposal.basis_revision !== args.expected_revision ||
      (proposal.kind === "CONSTITUTION") !== (["constitution", "adopt"].includes(operation)) ||
      Boolean(proposal.adoption) !== (operation === "adopt") ||
      typeof proposal.confirmation !== "string" ||
      !/^CONFIRM [0-9a-f]{20}$/.test(proposal.compact_confirmation || "")) {
    throw decisionAgreementRequired("the latest proposal output no longer matches Core")
  }
  if (observed.command !== proposal.confirmation) {
    if (observed.command !== proposal.compact_confirmation) {
      throw decisionAgreementRequired("the reply must be the latest compact command alone or the exact full line")
    }
    const requirement = "compact confirmation requires the exact proposal-and-command block in one assistant chat message before the reply"
    if (!observed.presentation) {
      throw decisionAgreementRequired(`${requirement} (presentation unavailable: ${observed.presentationIssue ?? "no attributable presentation"})`)
    }
    if (observed.presentation.text !== presentation) {
      // Lengths and hashes aid diagnosis; they never replace exact equality.
      const describe = (value) => `${Buffer.byteLength(value, "utf8")} bytes, SHA-256 ${createHash("sha256").update(value, "utf8").digest("hex")}`
      throw decisionAgreementRequired(`${requirement} (presentation text mismatch: expected ${describe(presentation)}; observed ${describe(observed.presentation.text)})`)
    }
  }
  if (!await sameRoot() || !sameRequester(context, requester)) {
    throw decisionAgreementRequired("the recording requester or repository changed")
  }
  context.signal?.throwIfAborted()
  await authorizeContinuityWrite(
    runtime, context, root, operation, proposal, "evospec_continuity_write", {
      decision_scope: proposal.decision_scope,
      expected_revision: proposal.basis_revision,
      question: proposal.question,
      supersedes: proposal.supersedes,
      ...(proposal.adoption_paths ? { adoption_paths: proposal.adoption_paths } : {}),
      ...(["constitution", "adopt"].includes(operation) ? {
        decision_kind: proposal.kind,
        terms: proposal.terms,
        rationale: proposal.rationale,
        active_task_id: proposal.active_task_id,
      } : {}),
      ...(proposal.adoption ? {
        snapshot_id: proposal.adoption.history.snapshot.id,
        archive_sha256: proposal.adoption.archive_sha256,
        target_paths: proposal.adoption.history.targets,
      } : {}),
    },
  )
  context.signal?.throwIfAborted()
  const current = await recompute(observed.issuance)
  continuityValue(current)
  if (current !== canonical) {
    throw decisionAgreementRequired("the proposal changed while permission was pending")
  }
  const fresh = await observe()
  if (!isDeepStrictEqual(fresh, observed) || !await sameRoot() || !sameRequester(context, requester)) {
    throw decisionAgreementRequired("the decision reply, presentation, issuance, requester, or repository changed while permission was pending")
  }
  context.signal?.throwIfAborted()
  return rawExecuteRequest(runtime, continuityRequest(operation, args.expected_revision, requester.sessionID, {
    ...data, decision_issuance: fresh.issuance, decision_agreement: fresh.agreement,
  }), context, root, true)
}

function sameRequester(context, requester) {
  return ["sessionID", "agent", "messageID", "id"].every((key) => context?.[key] === requester[key])
}

async function authorizeContinuityWrite(
  runtime, context, root, operation, data, action, permissionScope = null,
) {
  if (typeof runtime?.permission?.assert !== "function") {
    throw new Error("OpenCode V2 permission API is unavailable")
  }
  const requester = {
    sessionID: context?.sessionID,
    agent: context?.agent,
    messageID: context?.messageID,
    id: context?.id,
  }
  if (Object.values(requester).some((value) => typeof value !== "string" || !value.trim())) {
    throw new Error("OpenCode V2 did not provide complete continuity permission context")
  }
  await runtime.permission.assert({
    sessionID: requester.sessionID,
    agent: requester.agent,
    source: { type: "tool", messageID: requester.messageID, id: requester.id },
    action,
    resources: [JSON.stringify({
      repository_root: resolve(root),
      operation,
      feature_id: data.feature_id ?? null,
      task_id: data.task_id ?? null,
      criterion_id: data.criterion_id ?? null,
      mandate_id: data.mandate_id ?? data.replace_mandate_id ?? null,
      task_event: data.task_event ?? null,
      ...(permissionScope ?? {}),
      ...(data.acceptance_id !== undefined ? { acceptance_id: data.acceptance_id } : {}),
      ...(data.evidence_ref !== undefined ? { evidence_ref: data.evidence_ref } : {}),
      ...(data.decision !== undefined ? { decision: data.decision } : {}),
      ...(data.check_kind !== undefined ? { check_kind: data.check_kind } : {}),
      ...(data.check_target !== undefined ? { check_target: data.check_target } : {}),
    })],
  })
  if (!sameRequester(context, requester) || resolve(await sessionRoot(runtime, context)) !== resolve(root)) {
    throw new Error("OpenCode continuity requester or repository changed while permission was pending")
  }
  return requester
}

function implementationStartBinding(snapshot, data, expectedRevision) {
  if (snapshot.revision !== expectedRevision) {
    throw new Error("STALE_REVISION: reread continuity status before starting implementation")
  }
  const feature = snapshot.features?.find((item) => item.id === data.feature_id)
  if (!feature) {
    throw new Error("IMPLEMENTATION_FEATURE_UNAVAILABLE: select an exact current Feature from continuity status")
  }
  const mandate = feature.mandate ?? (
    snapshot.mandate?.feature_id === feature.id ? snapshot.mandate : null
  )
  const hasTaskBounds = Object.hasOwn(data, "task_ids")
  const hasIncrementBounds = Object.hasOwn(data, "increment_ids")
  const inheritPartial = mandate?.mode === "PARTIAL"
    && !hasTaskBounds && !hasIncrementBounds
  const mode = Object.hasOwn(data, "mode")
    ? data.mode
    : inheritPartial ? "PARTIAL" : "ALL"
  const taskIDs = hasTaskBounds
    ? data.task_ids
    : inheritPartial ? mandate.task_ids : []
  const incrementIDs = hasIncrementBounds
    ? data.increment_ids
    : inheritPartial ? mandate.increment_ids : []
  const mandateIdentity = mandate === null ? null : {
    id: mandate.id,
    mode: mandate.mode,
    task_ids: mandate.task_ids ?? [],
    increment_ids: mandate.increment_ids ?? [],
    close_feature: mandate.close_feature,
    status: mandate.status,
    outcome_digest: mandate.outcome_digest,
  }
  const featureIdentity = {
    id: feature.id,
    status: feature.status,
    outcome: feature.outcome,
    criteria: feature.criteria?.map((item) => [
      item.id, item.digest, item.description, item.check_kind, item.check_target,
    ]),
    increments: feature.increments?.map((item) => [item.id, item.title, item.outcome]),
    tasks: feature.tasks?.map((item) => [
      item.id, item.increment_id, item.criteria_ids, item.depends_on,
    ]),
  }
  return {
    identity: {
      revision: snapshot.revision, status: snapshot.status ?? null,
      feature: featureIdentity, mandate: mandateIdentity,
    },
    permission: {
      expected_revision: expectedRevision,
      mode,
      task_ids: taskIDs,
      increment_ids: incrementIDs,
      close_feature: Object.hasOwn(data, "close_feature") ? data.close_feature : false,
      current_mandate_id: mandate?.id ?? null,
      replace_mandate_id: data.replace_mandate_id ?? null,
    },
  }
}

async function executeContinuity(runtime, args, context) {
  const root = await sessionRoot(runtime, context)
  if (typeof root !== "string" || !isAbsolute(root)) {
    throw new Error("OpenCode V2 did not provide an absolute continuity repository root")
  }
  const operation = args.operation
  const data = args.data ?? {}
  if (Object.hasOwn(data, "decision_agreement") || Object.hasOwn(data, "decision_issuance")) {
    throw new Error("OpenCode decision provenance is observed by the adapter, not supplied by the caller")
  }
  if (data.constitution_review?.status === "CONFLICT") {
    throw new Error("CONSTITUTION_CONFLICT: hold the effect; amend explicitly or replan and revalidate")
  }
  if (
    (operation === "clarify" && (Object.hasOwn(data, "decision_scope") || Object.hasOwn(data, "decision_phase"))) ||
    (["constitution", "adopt"].includes(operation) && ["propose", "record"].includes(data.decision_phase))
  ) {
    return executeScopedDecision(runtime, structuredClone(args), context, root)
  }
  if (operation === "reopen" &&
      (typeof data.feature_id !== "string" || !data.feature_id.trim())) {
    throw new Error("Explicit Feature reopening requires a nonblank feature_id")
  }
  if (operation !== "verify") {
    const write = continuityWrites(operation, data)
    if (write) {
      const action = operation === "close" ? "evospec_continuity_close" : "evospec_continuity_write"
      let startBinding = null
      if (operation === "implement" && data.phase === "start") {
        const before = continuityValue(await rawExecuteRequest(
          runtime,
          continuityRequest("status", null, context.sessionID),
          context,
          root,
        ))
        startBinding = implementationStartBinding(
          before, data, args.expected_revision,
        )
        const requester = await authorizeContinuityWrite(
          runtime, context, root, operation, data, action, startBinding.permission,
        )
        const fresh = continuityValue(await rawExecuteRequest(
          runtime,
          continuityRequest("status", null, context.sessionID),
          context,
          root,
        ))
        const freshBinding = implementationStartBinding(
          fresh, data, args.expected_revision,
        )
        if (JSON.stringify(freshBinding.identity) !== JSON.stringify(startBinding.identity)
            || JSON.stringify(freshBinding.permission) !== JSON.stringify(startBinding.permission)
            || !sameRequester(context, requester)
            || resolve(await sessionRoot(runtime, context)) !== resolve(root)) {
          throw new Error("STALE_REVISION: implementation Feature or mandate changed while permission was pending")
        }
      } else {
        if (operation === "specify") {
          await preflightSpecify(runtime, context, root, args.expected_revision)
        }
        await authorizeContinuityWrite(runtime, context, root, operation, data, action)
      }
    }
    return rawExecuteRequest(
      runtime,
      continuityRequest(operation, args.expected_revision ?? null, context.sessionID, data),
      context,
      root,
    )
  }

  const requested = continuityValue(await rawExecuteRequest(
    runtime,
    continuityRequest("status", null, context.sessionID),
    context,
    root,
  ))
  const featureID = data.feature_id ?? requested.selected_feature_id
  const feature = requested.features?.find((item) => item.id === featureID)
  const mandate = feature?.mandate ?? (
    requested.mandate?.feature_id === featureID ? requested.mandate : undefined
  )
  if (mandate && (
      data.mandate_id !== mandate.id ||
      featureID !== mandate.feature_id ||
      !mandate.criterion_ids?.includes(data.criterion_id))) {
    throw new Error("Continuity verification requires the exact active mandate, Feature, and criterion")
  }
  if (!mandate && data.mandate_id !== undefined) {
    throw new Error("Continuity verification supplied a mandate that Core does not have")
  }
  const selectedFeature = feature ?? requested.features?.find((item) =>
    item.id === (mandate?.feature_id ?? requested.selected_feature_id))
  const criterion = selectedFeature?.criteria?.find((item) => item.id === data.criterion_id)
  const taskID = data.task_id
  if (!selectedFeature || !criterion || selectedFeature.status !== "OPEN" || requested.execution !== null) {
    throw new Error("Continuity verification is stale, ambiguous, closed, or blocked by an unresolved Task attempt")
  }
  if (typeof taskID !== "string" || !taskID.trim() ||
      !taskLinksCriterion(selectedFeature, taskID, criterion.id)) {
    throw new Error("Continuity verification requires a current Task linked to the selected criterion")
  }
  if (args.expected_revision !== undefined && args.expected_revision !== null &&
      args.expected_revision !== requested.revision) {
    throw new Error("STALE_REVISION: reread continuity status before verification")
  }
  const executable = ["python-unittest", "node-test"].includes(criterion.check_kind)
  const command = executable
    ? criterionCommand(criterion.check_kind, criterion.check_target)
    : null
  const resolvedExecutable = command === null ? null : realpathSync(command[0])
  if (command === null && !["artifact-present", "review"].includes(criterion.check_kind)) {
    throw new Error("Continuity criterion has no supported adapter evidence route")
  }
  if (criterion.check_kind === "review") {
    if (typeof data.report !== "string" || !data.report.trim()) {
      throw new Error("A review criterion requires a nonblank caller report")
    }
    if (data.exit_code !== undefined || data.output_sha256 !== undefined) {
      throw new Error("A caller report cannot supply executable test outcomes")
    }
  } else if (command === null &&
      (data.report !== undefined || data.exit_code !== undefined || data.output_sha256 !== undefined)) {
    throw new Error("Core-observed artifact evidence does not accept caller-supplied outcomes")
  }
  const requester = await authorizeContinuityWrite(
    runtime, context, root, operation,
    { ...data, feature_id: selectedFeature.id, criterion_id: criterion.id,
      check_kind: criterion.check_kind, check_target: criterion.check_target },
    "evospec_continuity_verify",
    command === null ? null : { command, resolved_executable: resolvedExecutable },
  )
  const fresh = continuityValue(await rawExecuteRequest(
    runtime,
    continuityRequest("status", null, requester.sessionID),
    context,
    root,
  ))
  const freshFeature = fresh.features?.find((item) => item.id === selectedFeature.id)
  const freshCriterion = freshFeature?.criteria?.find((item) => item.id === criterion.id)
  if (fresh.revision !== requested.revision || fresh.execution !== null ||
      (mandate && freshFeature?.mandate?.id !== mandate.id) ||
      freshCriterion?.digest !== criterion.digest ||
      freshCriterion?.check_kind !== criterion.check_kind ||
      freshCriterion?.check_target !== criterion.check_target ||
      !taskLinksCriterion(freshFeature, taskID, criterion.id)) {
    throw new Error("STALE_REVISION: Core authority changed while continuity permission was pending")
  }
  if (!sameRequester(context, requester) || resolve(await sessionRoot(runtime, context)) !== resolve(root)) {
    throw new Error("OpenCode continuity requester or repository changed before evidence recording")
  }
  if (command === null) {
    return rawExecuteRequest(
      runtime,
      continuityRequest("verify", fresh.revision, requester.sessionID, {
        feature_id: selectedFeature.id,
        criterion_id: criterion.id,
        check_kind: criterion.check_kind,
        check_target: criterion.check_target,
        task_id: taskID,
        ...(data.mandate_id !== undefined ? { mandate_id: data.mandate_id } : {}),
        ...(criterion.check_kind === "review" ? { report: data.report } : {}),
      }),
      context,
      root,
    )
  }
  const inputSnapshotBefore = await continuityInputSnapshot(
    runtime, fresh.revision, requester.sessionID, context, root,
  )
  if (!isDeepStrictEqual(command, criterionCommand(criterion.check_kind, criterion.check_target)) ||
      realpathSync(command[0]) !== resolvedExecutable) {
    throw new Error("The criterion interpreter changed after permission was granted")
  }
  const result = await spawnCommand(command, root, context)
  if (!Number.isInteger(result.exitStatus) || result.exitStatus < 0 || result.exitStatus > 255) {
    throw new Error("Continuity check did not return a supported process exit code")
  }
  if (!sameRequester(context, requester) || resolve(await sessionRoot(runtime, context)) !== resolve(root)) {
    throw new Error("OpenCode continuity requester or repository changed while the check was running")
  }
  const checked = continuityValue(await rawExecuteRequest(
    runtime,
    continuityRequest("status", null, requester.sessionID),
    context,
    root,
  ))
  const checkedFeature = checked.features?.find((item) => item.id === selectedFeature.id)
  const checkedCriterion = checkedFeature?.criteria?.find((item) => item.id === criterion.id)
  if (checked.revision !== fresh.revision || checked.execution !== null ||
      checkedCriterion?.digest !== criterion.digest ||
      checkedCriterion?.check_kind !== criterion.check_kind ||
      checkedCriterion?.check_target !== criterion.check_target) {
    throw new Error("STALE_REVISION: Core authority changed while the continuity check was running")
  }
  if (!taskLinksCriterion(checkedFeature, taskID, criterion.id)) {
    throw new Error("STALE_REVISION: the verification Task is no longer linked to the criterion")
  }
  const inputSnapshotAfter = await continuityInputSnapshot(
    runtime, checked.revision, requester.sessionID, context, root,
  )
  if (inputSnapshotBefore.policy_id !== inputSnapshotAfter.policy_id ||
      inputSnapshotBefore.policy_digest !== inputSnapshotAfter.policy_digest ||
      inputSnapshotBefore.fingerprint !== inputSnapshotAfter.fingerprint) {
    throw new Error("STALE_INPUT: repository inputs changed while the continuity check was running")
  }
  const outputDigest = createHash("sha256").update(`${result.output}\n${result.error}`).digest("hex")
  const recorded = await rawExecuteRequest(
    runtime,
    continuityRequest("verify", checked.revision, requester.sessionID, {
      feature_id: selectedFeature.id,
      criterion_id: criterion.id,
      check_kind: criterion.check_kind,
      check_target: criterion.check_target,
      exit_code: result.exitStatus,
      output_sha256: outputDigest,
      task_id: taskID,
      ...(data.mandate_id !== undefined ? { mandate_id: data.mandate_id } : {}),
      input_snapshot_before: inputSnapshotBefore,
      input_snapshot_after: inputSnapshotAfter,
    }),
    context,
    root,
  )
  return JSON.stringify({
    check: {
      command,
      exit_code: result.exitStatus,
      output_sha256: outputDigest,
      stdout: result.output,
      stderr: result.error,
      result: result.exitStatus === 0 ? "CHECK_RECORDED_PASS" : "CHECK_RECORDED_FAIL",
    },
    core: JSON.parse(recorded),
  })
}

const continuityCriterion = object({
  id: nullableString,
  description: string,
  check_kind: { type: "string", enum: ["python-unittest", "node-test", "artifact-present", "review"] },
  check_target: string,
}, ["description", "check_kind", "check_target"])
const constitutionLine = { type: "string", minLength: 1, maxLength: 240 }
const constitutionList = { type: "array", items: constitutionLine, minItems: 1, maxItems: 5 }
const adoptionSource = object({
  kind: { type: "string", enum: ["LOCAL", "GIT_FILE", "GIT_COMMIT", "PUBLIC_COPY"] },
  disposition: { type: "string", enum: ["SELECTED", "EXCLUDED", "NOT_OBSERVED"] },
  role: { type: "string", enum: ["DOCUMENT", "CODE", "TEST", "HISTORY", "ISSUE", "PR"] },
  path: constitutionLine, revision: string, url: constitutionLine, note: constitutionLine,
}, ["kind", "disposition", "role"])
const adoptionData = object({
  sources: { type: "array", items: adoptionSource, maxItems: 16 },
  snapshot_id: string, source_id: string, offset: nonnegativeInteger,
  view: { type: "string", enum: ["summary", "sources", "mappings", "gaps", "source"] },
  paths: { type: "array", items: constitutionLine, maxItems: 32 },
  mappings: { type: "array", maxItems: 24, items: object({
    key: string, source: string, anchor: string, target: string, classification: string,
    summary: string, original_id: string, supersedes: string,
  }, ["key", "source", "anchor", "target", "classification", "summary"]) },
  gaps: { type: "array", maxItems: 12, items: object({
    question: string,
    paths: { type: "array", items: constitutionLine, maxItems: 8 },
    assessments: { type: "array", maxItems: 5, items: object({
      status: string, sources: { type: "array", items: string, maxItems: 8 },
      findings: string, missing: string,
    }) },
  }) },
  limitations: { type: "array", items: constitutionLine, maxItems: 8 },
}, [])
const continuityData = object({
  title: string,
  outcome: string,
  criteria: { type: "array", items: continuityCriterion, maxItems: 200 },
  increments: { type: "array", items: object({ title: string, outcome: string }), maxItems: 100 },
  tasks: { type: "array", items: object({
    title: string,
    description: string,
    increment_index: { type: ["integer", "null"], minimum: 0 },
    criteria: { type: "array", items: { type: "integer", minimum: 0 } },
    depends_on: { type: "array", items: { type: "integer", minimum: 0 } },
  }, ["title"]), maxItems: 1000 },
  plan: string,
  feature_id: string,
  scope: { type: "string", enum: ["session", "worktree"] },
  retire_ids: stringArray,
  reopen_feature_id: string,
  question: string,
  decision: string,
  decision_scope: { type: "string", enum: ["PROJECT", "FEATURE"] },
  decision_phase: { type: "string", enum: ["propose", "record", "consult", "history", "discover", "source", "impact"] },
  adoption: adoptionData,
  adoption_paths: { type: "array", items: constitutionLine, maxItems: 32 },
  terms: object({
    identity: constitutionLine,
    purpose: constitutionLine,
    principles: constitutionList,
    invariants: constitutionList,
    boundaries: constitutionList,
    success_conditions: constitutionList,
  }),
  rationale: { type: "string", minLength: 1, maxLength: 512 },
  constitution_review: object({
    id: string,
    status: { type: "string", enum: ["COMPATIBLE", "CONFLICT"] },
  }),
  decision_view: { type: "string", enum: ["current", "history"] },
  decision_offset: nonnegativeInteger,
  supersedes: string,
  task_title: string,
  task_description: string,
  increment_id: string,
  criteria_ids: stringArray,
  depends_on: stringArray,
  task_id: string,
  phase: { type: "string", enum: ["start", "queue", "begin", "report"] },
  mode: { type: "string", enum: ["ALL", "PARTIAL"] },
  task_ids: stringArray,
  increment_ids: stringArray,
  close_feature: boolean,
  replace_mandate_id: string,
  mandate_id: string,
  task_event: { type: "string", enum: ["BLOCKED", "CANCELED", "REOPENED"] },
  report: string,
  result: { type: "string", enum: ["SUCCEEDED", "BLOCKED", "UNKNOWN"] },
  criterion_id: string,
  check_kind: { type: "string", enum: ["python-unittest", "node-test", "artifact-present", "review"] },
  check_target: string,
  exit_code: { type: "integer", minimum: 0, maximum: 255 },
  output_sha256: sha256,
  reason: string,
  acceptance_id: string,
  detour_kind: { type: "string", enum: ["RELATED", "EXTERNAL"] },
  detour_title: string,
  return_task_id: string,
  reconcile: { type: "string", enum: ["COMPLETE", "INCOMPLETE"] },
  evidence_ref: string,
  detour_summary: string,
  publication_resolution: { type: "string", pattern: "^pubres-v1-[0-9a-f]{64}$" },
  preserve_current_paths: { type: "array", items: string, minItems: 1, maxItems: 4001 },
}, [])
const tools = [
  protocolTool(
    "evospec_continuity",
    "Read or mutate document-backed Composed continuity for this OpenCode worktree. The host supplies session identity; mutations and checks require host permission. A permission result is not Feature acceptance.",
    object({
      operation: { type: "string", enum: ["adopt", "constitution", "specify", "clarify", "plan", "tasks", "implement", "use", "change", "status", "verify", "review_decision", "accept", "pause", "resume", "close", "reopen", "reconcile", "upgrade_markdown"] },
      expected_revision: { type: ["integer", "null"], minimum: 0 },
      data: continuityData,
    }, ["operation"]),
    (args, context, runtime) => executeContinuity(runtime, args, context),
    // Scoped decisions require a directly attributable native tool call.
    { codemode: false },
  ),
]

export default {
  id: "evospec",
  async setup(runtime) {
    const runtimeTools = tools.map((definition) => ({
      ...definition,
      execute: (args, context) => definition.execute(args, context, runtime),
    }))
    await runtime.tool.transform((editor) => {
      for (const definition of runtimeTools) editor.add(definition)
    })
    const registered = await runtime.tool.list()
    const names = new Set(registered.map((tool) => tool.id))
    const missing = runtimeTools.map((tool) => tool.name).filter((name) => !names.has(name))
    if (missing.length) throw new Error(`EvoSpec Composed tool was not registered: ${missing.join(", ")}`)
    await runtime.session.hook("context", (event) => {
      event.system.push({
        type: "text",
        text: "For EvoSpec repository work, read `evospec_continuity` status first. Use its current Core projection, revision and legal operation. Route explicit natural-language project adoption (same as `/evospec.adopt`) to `adopt` discovery, never to initialization or Markdown reconciliation; follow the EvoSpec skill for bounded evidence and separate observed approval. Route natural-language Project Constitution requests to `constitution`; consult current terms before relevant research or effects, and request history only explicitly. Surface material conflicts before effects and hold until resolved. Neither a decision nor a Constitution grants implementation authority. Recover other applicable decisions from `current_decisions`, not history. Only an exact Core `CONTINUITY_NOT_INITIALIZED` result for this executing root establishes fresh continuity. An explicit Feature request may `specify` with `expected_revision=0` and ordinary host write permission; an explicit Constitution request uses proposal and separate observed approval, not generic initialization. Status and consultation are read-only. Missing, malformed, corrupt, mixed, divergent or ambiguous authority is a stop. Load packaged `IMPLEMENTATION.md` for governance, technical English and approval procedures. There is no State dispatcher or legacy fallback.",
      })
    })
  },
}
