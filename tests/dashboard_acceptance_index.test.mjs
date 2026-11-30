import assert from "node:assert/strict"
import test from "node:test"
import { readFile } from "node:fs/promises"
import { runInNewContext } from "node:vm"

const dashboardSource = await readFile(new URL("../evospec/resources/dashboard/dashboard.js", import.meta.url), "utf8")
const dashboardHtml = await readFile(new URL("../evospec/resources/dashboard/index.html", import.meta.url), "utf8")

class Element {
  constructor(tagName, id = "") {
    this.tagName = tagName
    this.id = id
    this.children = []
    this.dataset = {}
    this.attributes = new Map()
    this.listeners = new Map()
    this.className = ""
    this.hidden = false
    this.open = false
    this._textContent = ""
  }

  get textContent() {
    return this._textContent + this.children.map((child) => child.textContent).join("")
  }

  set textContent(value) {
    this._textContent = String(value)
    this.children = []
  }

  append(...nodes) { this.children.push(...nodes) }
  prepend(...nodes) { this.children.unshift(...nodes) }
  replaceChildren(...nodes) { this._textContent = ""; this.children = [...nodes] }
  setAttribute(name, value) { this.attributes.set(name, String(value)) }
  addEventListener(type, callback) {
    const listeners = this.listeners.get(type) ?? []
    listeners.push(callback)
    this.listeners.set(type, listeners)
  }
  click() { for (const callback of this.listeners.get("click") ?? []) callback({ type: "click", target: this }) }
}

function descendants(root) {
  return root.children.flatMap((child) => [child, ...descendants(child)])
}

function feature({ title = "Feature", acceptance = null } = {}) {
  return {
    id: "F-0123456789abcdef0123456789abcdef",
    title,
    status: "OPEN",
    criteria: [{ id: "C-0123456789abcdef0123456789abcdef", description: "A current check is visible", evidence_status: "VERIFIED" }],
    tasks: [{ id: "T-0123456789abcdef0123456789abcdef", title: "Inspect status", status: "COMPLETED" }],
    decisions: [{ id: "D-0123456789abcdef0123456789abcdef", decision: "Keep the read path bounded" }],
    acceptance,
    close_readiness: { status: "READY", blockers: [] },
  }
}

function composed({ revision = 7, status, selected = feature(), features = [selected] } = {}) {
  return {
    mode: "COMPOSED",
    ...(status === undefined ? {} : { status }),
    ...(revision === null ? {} : { revision }),
    default_feature_id: selected?.id ?? null,
    selected_feature_id: selected?.id ?? null,
    selection_scope: "worktree",
    features,
    selected_feature: selected,
    execution: null,
    execution_feature_id: null,
    active_attempt: null,
    document_changes: { semantic: [], format_notes: [], generated: [], identity_ref_conflicts: [] },
    next_task: null,
  }
}

function makeResponse(payload, { ok = true, status = ok ? 200 : 500 } = {}) {
  return { ok, status, json: async () => payload }
}

function makeDashboard(fetcher) {
  const ids = new Map([
    "load-status", "project-summary", "refresh-context", "authority-status",
    "revision-status", "project-status-content", "features-list", "technical-content",
  ].map((id) => [id, new Element(id === "refresh-context" ? "button" : "div", id)]))
  ids.get("load-status").textContent = "Connecting"
  ids.get("authority-status").textContent = "Loading"
  const calls = []
  const sources = []
  const intervals = new Map()
  const windowListeners = new Map()
  const document = {
    getElementById: (id) => ids.get(id) ?? null,
    createElement: (tagName) => new Element(tagName),
  }
  const window = {
    addEventListener(type, callback) {
      const listeners = windowListeners.get(type) ?? []
      listeners.push(callback)
      windowListeners.set(type, listeners)
    },
  }
  class DashboardEventSource {
    constructor(url) {
      this.url = url
      this.readyState = DashboardEventSource.OPEN
      this.listeners = new Map()
      sources.push(this)
    }
    addEventListener(type, callback) {
      const listeners = this.listeners.get(type) ?? []
      listeners.push(callback)
      this.listeners.set(type, listeners)
    }
    emit(type, event = {}) { for (const callback of this.listeners.get(type) ?? []) callback(event) }
    close() { this.readyState = DashboardEventSource.CLOSED }
  }
  DashboardEventSource.OPEN = 1
  DashboardEventSource.CLOSED = 2
  const context = {
    document,
    window,
    EventSource: DashboardEventSource,
    fetch: async (url, options) => {
      calls.push({ url, options })
      return fetcher(url, options, calls.length)
    },
    setInterval: (callback) => { const id = {}; intervals.set(id, callback); return id },
    clearInterval: (id) => intervals.delete(id),
  }
  runInNewContext(dashboardSource, context)
  return { ids, calls, sources, intervals, windowListeners }
}

async function waitFor(predicate, message = "dashboard did not settle") {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (predicate()) return
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
  assert.fail(message)
}

async function loadedDashboard(payload) {
  const app = makeDashboard(async () => makeResponse(payload))
  await waitFor(() => app.calls.length === 1 && app.ids.get("authority-status").textContent !== "Loading")
  return app
}

test("shell presents Composed status, a read-only refresh, and technical disclosure", () => {
  assert.match(dashboardHtml, /id="project-status-section"/)
  assert.match(dashboardHtml, /id="technical-inspection"/)
  assert.match(dashboardHtml, /Refresh status/)
  assert.doesNotMatch(dashboardHtml, /active-slice-section|acceptance index|provisional-slice-panel/i)
  assert.match(dashboardSource, /new EventSource\("\/api\/events"\)/)
  assert.match(dashboardSource, /fetch\("\/api\/context", \{ headers: \{ Accept: "application\/json" \} \}\)/)
})

test("renders only supplied Composed feature, acceptance, evidence, decisions, and Task status", async () => {
  const unsafeTitle = "<img src=x onerror=alert(1)>"
  const current = feature({ title: unsafeTitle, acceptance: { id: "A-1", status: "CURRENT" } })
  const app = await loadedDashboard(composed({ revision: 12, selected: current }))
  assert.equal(app.ids.get("authority-status").textContent, "COMPOSED")
  assert.equal(app.ids.get("revision-status").textContent, "Revision 12")
  const primary = app.ids.get("project-status-content")
  assert.ok(primary.textContent.includes(unsafeTitle))
  assert.ok(primary.textContent.includes("Feature status: OPEN"))
  assert.ok(primary.textContent.includes("Feature acceptance: CURRENT"))
  assert.ok(primary.textContent.includes("Close readiness: READY"))
  assert.ok(primary.textContent.includes("A current check is visible"))
  assert.ok(primary.textContent.includes("VERIFIED"))
  assert.ok(primary.textContent.includes("Keep the read path bounded"))
  assert.ok(primary.textContent.includes("COMPLETED"))
  assert.equal(primary.textContent.includes("Feature completion"), false)
  assert.equal(descendants(primary).some((item) => item.tagName === "img"), false, "untrusted Feature titles must be text")
  assert.ok(app.ids.get("technical-content").textContent.includes("Raw Composed JSON"))
  assert.equal(app.calls[0].url, "/api/context")
  assert.equal(app.calls[0].options.method, undefined)
})

test("fresh authority and missing values remain explicit without fabricated revisions or acceptance", async () => {
  const app = await loadedDashboard({ mode: "COMPOSED", status: "UNINITIALIZED" })
  assert.equal(app.ids.get("authority-status").textContent, "UNINITIALIZED")
  assert.equal(app.ids.get("revision-status").textContent, "Revision unavailable — no Composed revision was supplied.")
  assert.ok(app.ids.get("project-status-content").textContent.includes("No Composed workflow authority exists yet."))
  assert.ok(app.ids.get("features-list").textContent.includes("No Feature records are available"))
  assert.equal(app.ids.get("project-status-content").textContent.includes("Slice accepted"), false)

  const noAcceptance = await loadedDashboard(composed({ selected: feature() }))
  assert.ok(noAcceptance.ids.get("project-status-content").textContent.includes("Feature acceptance: NOT_RECORDED"))
})

test("pending recovery and document conflict are rendered as Composed states, not repaired", async () => {
  const pending = await loadedDashboard({ mode: "COMPOSED", status: "RECOVERY_REQUIRED", revision: 21, execution: null })
  assert.equal(pending.ids.get("authority-status").textContent, "RECOVERY_REQUIRED")
  assert.ok(pending.ids.get("project-status-content").textContent.includes("This read did not run recovery."))
  assert.equal(pending.ids.get("revision-status").textContent, "Revision 21")

  const conflict = await loadedDashboard({ mode: "COMPOSED", status: "DOCUMENT_CONFLICT", revision: 22, document_changes: { identity_ref_conflicts: [{ path: "specs/feature/spec.md" }] }, features: [], selected_feature: null })
  assert.equal(conflict.ids.get("authority-status").textContent, "DOCUMENT_CONFLICT")
  assert.ok(conflict.ids.get("project-status-content").textContent.includes("require reconciliation"))
})

test("initial HTTP rejection displays safe failure text", async () => {
  const app = makeDashboard(async () => makeResponse(
    { error: "MIXED_AUTHORITY: legacy state and Composed continuity cannot coexist" },
    { ok: false, status: 409 },
  ))
  await waitFor(() => app.calls.length === 1 && app.ids.get("authority-status").textContent === "REJECTED")
  assert.ok(app.ids.get("project-status-content").textContent.includes("MIXED_AUTHORITY"))
  assert.ok(app.ids.get("features-list").textContent.includes("hidden because Composed authority was rejected"))
  assert.equal(app.ids.get("revision-status").textContent, "Revision unavailable.")
})

test("a rejected refresh clears the previously rendered Feature projection", async () => {
  let requests = 0
  const app = makeDashboard(async () => {
    requests += 1
    return requests === 1
      ? makeResponse(composed({ selected: feature({ title: "Previously visible Feature" }) }))
      : makeResponse(
          { error: "MIXED_AUTHORITY: legacy state and Composed continuity cannot coexist" },
          { ok: false, status: 409 },
        )
  })
  await waitFor(() => app.ids.get("project-status-content").textContent.includes("Previously visible Feature"))

  app.ids.get("refresh-context").click()

  await waitFor(() => app.ids.get("authority-status").textContent === "REJECTED")
  assert.equal(app.ids.get("project-status-content").textContent.includes("Previously visible Feature"), false)
  assert.ok(app.ids.get("features-list").textContent.includes("hidden because Composed authority was rejected"))
})

test("refresh remains GET-only and revision events refetch until the signaled revision is current", async () => {
  const snapshots = [composed({ revision: 10 }), composed({ revision: 10 }), composed({ revision: 11 })]
  const app = makeDashboard(async (_url, _options, count) => makeResponse(snapshots[Math.min(count - 1, snapshots.length - 1)]))
  await waitFor(() => app.calls.length === 1 && app.ids.get("revision-status").textContent === "Revision 10")
  app.sources[0].emit("revision", { data: JSON.stringify({ revision: 11 }) })
  await waitFor(() => app.calls.length === 3 && app.ids.get("revision-status").textContent === "Revision 11")
  app.ids.get("refresh-context").click()
  await waitFor(() => app.calls.length === 4)
  assert.ok(app.calls.every((call) => call.url === "/api/context" && call.options.method === undefined))
})

test("same-revision projection events trigger a read-only context refresh", async () => {
  const app = await loadedDashboard(composed({ revision: 10 }))
  app.sources[0].emit("revision", { data: JSON.stringify({ revision: 10 }) })
  await waitFor(() => app.calls.length === 2)
  assert.equal(app.ids.get("revision-status").textContent, "Revision 10")
  assert.ok(app.calls.every((call) => call.url === "/api/context" && call.options.method === undefined))
})

test("a revision event during an in-flight GET hides stale status until a coherent refetch", async () => {
  let releaseStale;
  let requests = 0;
  const app = makeDashboard(async () => {
    requests += 1;
    if (requests === 2) {
      return new Promise((resolve) => { releaseStale = () => resolve(makeResponse(composed({ revision: 10 }))) })
    }
    return makeResponse(composed({ revision: requests === 1 ? 10 : 11 }))
  })
  await waitFor(() => app.ids.get("revision-status").textContent === "Revision 10")
  app.ids.get("refresh-context").click()
  await waitFor(() => typeof releaseStale === "function")

  app.sources[0].emit("revision", { data: JSON.stringify({ revision: 11 }) })
  releaseStale()

  await waitFor(() => requests === 3 && app.ids.get("revision-status").textContent === "Revision 11")
  assert.equal(app.ids.get("revision-status").textContent, "Revision 11")
})

test("an out-of-order older GET is discarded before a newer projection is rendered", async () => {
  const snapshots = [composed({ revision: 12 }), composed({ revision: 11 }), composed({ revision: 13 })]
  const app = makeDashboard(async (_url, _options, count) => makeResponse(snapshots[Math.min(count - 1, snapshots.length - 1)]))
  await waitFor(() => app.ids.get("revision-status").textContent === "Revision 12")
  app.ids.get("refresh-context").click()
  await waitFor(() => app.calls.length === 3 && app.ids.get("revision-status").textContent === "Revision 13")
  assert.equal(app.ids.get("revision-status").textContent, "Revision 13")
})

test("unrecognized projections fail closed without falling back to State-specific fields", async () => {
  const app = await loadedDashboard({ initialization_state: "INITIALIZED", revision: 3, accepted_slice: { slice_title: "old" } })
  assert.equal(app.ids.get("authority-status").textContent, "REJECTED")
  assert.ok(app.ids.get("project-status-content").textContent.includes("did not return a Composed status projection"))
  assert.equal(app.ids.get("project-status-content").textContent.includes("old"), false)
})
