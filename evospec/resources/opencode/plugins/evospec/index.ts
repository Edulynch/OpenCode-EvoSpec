// EvoSpec-managed: opencode-v2

import { createHash } from "node:crypto"
import { isAbsolute, resolve } from "node:path"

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
    return [AGENT_COMMAND[0], "-m", "unittest", "-q", target]
  }
  if (kind === "node-test" && /^tests\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\.test\.mjs$/.test(target)) {
    return ["node", "--test", target]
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

async function rawExecuteRequest(runtime, request, context, rootOverride) {
  const root = rootOverride ?? await sessionRoot(runtime, context)
  const payload = typeof request === "string" ? request : JSON.stringify(request)
  const result = await spawnCommand(
    [...AGENT_COMMAND, "--root", root], root, context, payload,
    undefined, MAX_PROTOCOL_RESPONSE_CHARACTERS,
  )
  return outcome(result)
}

function protocolTool(name, description, input, execute, options = undefined) {
  return {
    name,
    description,
    input,
    ...(options === undefined ? {} : { options }),
    execute: async (args, context) => ({ content: await execute(args, context) }),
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
        error.detail === "only specify may opt a fresh repository into composed continuity") {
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

function sameRequester(context, requester) {
  return ["sessionID", "agent", "messageID", "id"].every((key) => context?.[key] === requester[key])
}

async function authorizeContinuityWrite(
  runtime, context, root, operation, data, action, implementationStartScope = null,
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
      ...(implementationStartScope === null ? {} : implementationStartScope),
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
      check_kind: criterion.check_kind, check_target: criterion.check_target, command },
    "evospec_continuity_verify",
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
      operation: { type: "string", enum: ["specify", "clarify", "plan", "tasks", "implement", "use", "change", "status", "verify", "review_decision", "accept", "pause", "resume", "close", "reopen", "reconcile", "upgrade_markdown"] },
      expected_revision: { type: ["integer", "null"], minimum: 0 },
      data: continuityData,
    }, ["operation"]),
    (args, context) => executeContinuity(context.runtime, args, context),
  ),
]

export default {
  id: "evospec",
  async setup(runtime) {
    const runtimeTools = tools.map((definition) => ({
      ...definition,
      execute: (args, context) => definition.execute(args, { ...context, runtime }),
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
        text: "For EvoSpec repository work, read `evospec_continuity` status first. This integration exposes only the Composed continuity protocol; use its current Core projection, revision and legal operation. Only an exact Core `CONTINUITY_NOT_INITIALIZED` result for this executing root establishes fresh continuity; then only a separate explicit user request to create a Feature may use `specify` with `expected_revision=0` and ordinary host write permission. Status is diagnostic and read-only. Missing tool/results, malformed or incomplete projections, other errors, and corrupt, mixed, divergent or ambiguous authority are stops; never initialize generically or route legacy. Load the packaged `IMPLEMENTATION.md` guidance only when needed. Only explicit Composed operations are available; there is no State dispatcher or legacy fallback.",
      })
    })
  },
}
