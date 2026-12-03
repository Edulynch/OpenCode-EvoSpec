# AC5 local benchmark runner

This development utility is separate from EvoSpec Core, installed OpenCode
resources, and existing sessions. The [owner GO][go] authorizes adaptation
and synthetic/disposable qualification only. It does **not** authorize a
measured campaign, an A/B/C pilot, or acceptance of B0 results. See the
[retrospective][retro] for the original telemetry and integrity gaps.

## Campaign interface (native qualification pending)

The runner supplies the approved agent and `model:{providerID,id,variant?}`
when it creates an OpenCode V2.4.3 session. It verifies the native selection
and checks the route reported on each projected assistant step.
Mismatch or missing identity invalidates the arm and triggers an interrupt if
execution is active. Reported usage still counts, even for a rejected route.
This is **host-reported identity**, not provider-side attestation: a call
can already have consumed tokens when a mismatch becomes visible. There
is no fallback or credential/policy change. Only run a campaign under a
separate mandate; the examples below are not a mandate or a replay of B0.

Requires Python 3.11+ on Windows with Job Object ownership available for
OpenCode and the Python and browser workers. There is no unsupervised
fallback. The browser uses existing Node.js,
`playwright-core`, and Chromium, without a Python Playwright dependency or
installer.

```powershell
python -B scripts/ac5_benchmark_runner/runner.py run <recipe.json> <new-evidence-directory>
```

Argument paths are local. Input paths in the recipe are relative to its
directory; the native executable is absolute. The output directory must not
exist and its parent must be a canonical, alias-free lab directory. The runner
uses a fresh disposable sibling under that same parent, not the system default
`TEMP`. Private mode is the default and also requires the ambient config
constraints below. Use a
staged, clean filesystem snapshot of the
same product revision for all arms, without `.git`, links, junctions, or
external paths. Record that revision in the local objective if useful; the
tree digest, not a claimed Git revision, binds the actual bytes. No active
installation or ordinary user profile is an input. `fingerprint <path>`
hashes a file or staged tree (names, file hashes and executable bits).
Trees are limited to 4,096 entries and 128 MiB of file content. The recipe
and all pinned executable inputs are trusted operator inputs, never
model-authored files. Use a new recipe with schema `2`; frozen B0 artifacts
and historical budget rules must not be edited or reinterpreted.

Example schema (replace the approver-supplied values and `<sha256>` strings
before use; this is not an approved campaign):

```json
{
  "schema": 2,
  "objective": "Deliver the stock edit and reload behavior and preserve the original regressions.",
  "baseline": {"path": "baseline", "sha256": "<sha256>"},
  "host": {
    "version": "2.4.3",
    "tag_commit": "4e517ca4987fd57daffef1b47dd16c31c165b114",
    "binary": "C:/qualification/opencode.exe",
    "binary_sha256": "<sha256>",
    "profile": {"path": "profile-blueprint", "sha256": "<sha256>"},
    "host_environment": []
  },
  "settings": {
    "agent": "build",
    "model": {"providerID": "approved-provider", "id": "approved-model", "variant": "approved-variant"},
    "config_sha256": "<sha256>",
    "permission_sha256": "<sha256>",
    "plugin_sha256": "<sha256>"
  },
  "budgets": {
    "metric": "without_cache_read",
    "arm_seconds": 1200,
    "arm_tokens": 50000,
    "total_seconds": 2400,
    "total_tokens": 100000,
    "business_seconds": 2650
  },
  "product_paths": ["web/index.html", "web/app.js"],
  "evaluators": {
    "node": {"path": "C:/qualification/node.exe", "sha256": "<sha256>"},
    "oracle": {"runtime": "node-oracle", "path": "ac5b0-oracle.mjs", "sha256": "<sha256>"},
    "original": {"runtime": "node-test", "path": "original.test.mjs", "sha256": "<sha256>",
                 "mirror_path": "tests/original.ac5.test.mjs", "tests": ["regression"]},
    "changed": {"path": "tests/stock.test.mjs"},
    "browser": {
      "root": "web",
      "entry": "index.html",
      "playwright_version": "1.65.1",
      "chromium_version": "159.0.8154.6",
      "steps": [
        {"op": "text", "selector": "#stock", "expected": "10", "id": "fresh"},
        {"op": "fill", "selector": "#new-stock", "value": "2"},
        {"op": "click", "selector": "#save"},
        {"op": "text", "selector": "#stock", "expected": "2", "id": "edited"},
        {"op": "reload"},
        {"op": "text", "selector": "#stock", "expected": "2", "id": "persisted"}
      ]
    }
  },
  "arms": [
    {"id": "A", "method": "control",
      "actions": [{"kind": "prompt", "input": {"path": "prompt.txt", "sha256": "<sha256>"}}]},
    {"id": "B", "method": "speckit", "overlay": {"path": "speckit", "sha256": "<sha256>"},
      "config_sha256": "<sha256>",
      "artifact_paths": [".specify/feature.json", "specs/001-stock/spec.md", "specs/001-stock/plan.md",
                         "specs/001-stock/tasks.md"],
      "actions": [
        {"kind": "command", "name": "speckit.specify", "input": {"path": "prompt.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "speckit.plan", "input": {"path": "empty.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "speckit.tasks", "input": {"path": "empty.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "speckit.implement", "input": {"path": "empty.txt", "sha256": "<sha256>"}}
      ]},
    {"id": "C", "method": "evospec", "overlay": {"path": "evospec", "sha256": "<sha256>"},
      "config_sha256": "<sha256>", "plugin_sha256": "<sha256>",
      "agent_binary": {"path": "tools/evospec-agent.exe", "sha256": "<sha256>"},
      "artifact_paths": [".evospec/continuity.json", "specs/README.md", "specs/001-stock/spec.md",
                         "specs/001-stock/plan.md", "specs/001-stock/tasks.md"],
      "actions": [
        {"kind": "command", "name": "evospec.specify", "input": {"path": "prompt.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "evospec.plan", "input": {"path": "empty.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "evospec.tasks", "input": {"path": "empty.txt", "sha256": "<sha256>"}},
        {"kind": "command", "name": "evospec.implement", "input": {"path": "empty.txt", "sha256": "<sha256>"}}
      ]}
  ]
}
```

Each arm declares 1–16 ordered actions; text files are UTF-8 and pinned,
including a zero-byte file for empty command arguments. Use comparable task
inputs without sharing generated context between arms. Name the exact
approved output paths: for example, fix the intended feature directory in
the arm input rather than allowing arbitrary generated paths. Exact required
artifacts may include `specs/…/*.md`, Spec Kit's
`.specify/memory/constitution.md` and `.specify/feature.json`, or EvoSpec's
`.evospec/continuity.json`. The runner does not add lifecycle steps or change
permissions to get through them. The example is schematic, not a qualified
native Spec Kit or EvoSpec execution.

Use an empty or explicitly staged **non-secret** profile blueprint, with no
files outside `config/opencode/opencode.json[c]`. The runner does not inherit
a selected TUI tab or copy accounts or credentials. Optional
`host_environment` names only already-provisioned, operator-authorized
`<PROVIDER>_API_KEY` / `<PROVIDER>_TOKEN` variables for the configured
provider. Values are inherited by the isolated host, not serialized by the
runner. Do not include secrets in configuration, inputs, or fixtures. If the
approved route requires access to or a copy of the ordinary credential store,
stop.

### Attach to an authorized lab host

In a separately authorized campaign, add `--attached-host` to `run`. In this
mode the recipe's `host` object contains **only** `version` and `tag_commit`
from the example. The remaining campaign inputs, settings pins, per-arm
overlays and evaluators still apply. The runner verifies every staged arm's
effective config sources, common ordered permissions, native commands and
pinned per-arm integrations model-free before the first dispatch. Full plugin
pins may differ for the approved local EvoSpec plugin, but the ordered
built-in inventory must match independently. It rechecks the selected arm
before use. External config sources, saved grants, unexpected
MCP servers, and unpinned integrations block rather than being adopted. Use
the **empty isolated** lab config declaration below, plus the same URL and
authentication context. The ordinary-global lifecycle flag is not accepted
by `run`; it cannot supply campaign settings or parity evidence. Attached
config pins use `lab`
and any observed `system` directory as additional regions, each with
relative path `.`. Authorized, static managed documents use their exact
basename and original bytes' digest; the native leading policy and trailing
settings documents use `system-policy` and `system`, respectively. There
is no private-process fallback.

The lab server is already running and owned by the operator. The client
rechecks the authenticated, reported version and PID against preflight
immediately before creating a session, submitting a prompt or command, or
requesting an interrupt. Missing or changed identity blocks the mutation,
even if the original session record is still readable. The client verifies
the newly created root and checks its identity again before dispatch and
interruption. These are separate requests: they narrow, but do not close,
the race between a check and a mutation. PID and version are not proof of
continuous process identity, the live binary digest, or the release commit.
An unrelated active session is not part of
the arm; a same-root collision or a descendant blocks continuation. Only the
verified root can be interrupted in this mode, never a descendant or an
unrelated session. The runner leaves the server and its session records
running/in place and retains scratch when control or cleanup cannot be
confirmed. This is **not DB or OS isolation**: the host controls configuration
discovery and all native execution. Use a designated lab host, never an
ordinary user service or an untrusted listener.

## What is actually checked

- **Private mode isolation and parity:** separate exclusive file copies and isolated
  HOME/XDG/temp/DB per arm, owned loopback process, preflight empty store and
  active set, exact canonical project and location, distinct root sessions,
  pins rechecked around each arm, and cross-arm workspace/profile change
  detection. Config hashes are SHA-256 over the canonical JSON list of
  ordered `[region, relativePath, kind, fileShaOrNull]` entries (`region` is
  `workspace` or `profile`). Permission hashes cover the native ordered
  rules array, with no saved or session overrides. Canonical JSON uses
  sorted object keys, no extra whitespace, ASCII escaping, and unchanged
  array order. Obtain pins from a separately approved model-free inventory
  of the exact staged inputs. Ambient config discovery candidates block
  before launch. Staged config permits only the OpenCode schema URL,
  deny-only policies, ordered permissions, and no automatic update.
  Config substitutions, provider overrides and MCP config are not allowed.
- **Per-arm integrations:** control has no overlay; Spec Kit has pinned
  command files, local PowerShell helpers/templates and optional root config;
  EvoSpec has pinned command/skill files and exactly one local `evospec`
  server plugin (`.opencode/plugins/evospec/index.ts`). The plugin must
  reference the separately pinned, packaged `evospec-agent.exe` by its exact
  absolute path. No install/upgrade is run. Overlay file collisions block.
  Settings use the common config/plugin digests unless overridden by an arm;
  EvoSpec requires its own plugin inventory digest. For the latter, hash the
  ordered `/api/plugin` array with local `source.path` made workspace-relative
  (POSIX spelling). The runtime inventory must be active built-ins plus
  exactly the approved local plugin for EvoSpec. Unexpected command names
  and MCP servers are rejected. Protected inputs are checked between actions
  and after the arm. A positively linked running child is interrupted if
   detected in private mode only, but descendant execution invalidates
   continuation in both modes.
  Directory copies, host Location, permissions and hash checks are **not an
  OS sandbox**; they cannot prove absence of transient writes that were
  restored, undeclared reads, external process activity, or malicious code.
  Use an externally isolated operator environment if that is required.
  On Windows the runner enables kill-on-last-handle-close on a private Job
  Object, then attaches its gated launcher before allowing it to spawn.
  Normal teardown still requires zero active Job members before advancing.
  Abrupt owner exit closes its non-inherited Job handle. There is no
  PID-based cleanup fallback, and unverifiable closure blocks continuation.
- **Native control:** the owned process runs `opencode serve --hostname
  127.0.0.1 --port 0`. The runner reads the generated server password only
  from its private startup pipe and uses HTTP Basic (`opencode`); it never
  prints the password or copies provider credentials. `/api/info` binds the
  live version and PID, not the tag commit. The [tagged protocol][session-wire]
  and [handler][session-handler] define the resource flow: create and read back the
  fresh root, POST the prompt with `delivery: "queue", resume: true`, then
  poll session info, session inventory, paged messages, active sessions,
  pending permissions and forms. No permission or form reply is sent.
  Interrupt uses `resume=true`; the runner's queued submissions aren't
  steering input. An unexpectedly active owned root is interrupted even
  before dispatch. Only verified same-workspace descendants may be
  interrupted, under the same teardown deadline as the root. An
  acknowledgement is not termination. `POST .../wait` returns
  HTTP 204 at idle but supplies no outcome: the status must agree with the
  newly delivered turn and terminal `idle` message, with no active family
  member, pending permission, form or inbox item. A command HTTP 204 is
  admission only; exactly one new delivered user input in the private root
  must bind to that command's turn. No successor is dispatched before the
  preceding turn reconciles. If termination cannot be confirmed, the runner
  closes the owned host without a post-run settings request.
- **Accounting:** each unique assistant message contributes its five token
  counters and cost once. A completed compaction with an attributable
  model contributes once if it exposes its own counters and cost. The
  session-level cumulative counters and cost are a separate cross-check,
  not extra usage to add. They can include title/generate work or retry
  usage not represented by the final per-step projection; unexplained
  differences, missing counters, ambiguous identity and incomplete receipts
  block continuation. `native_derived_total` includes input, output,
  reasoning, cache read and cache write. `without_cache_read` excludes only
  cache read. `observed_counters` are per-component observed maxima, not a
  reconciled account; `tokens` is only populated when final usage agrees.
  The report does not claim provider-side billing or attempt counts.
- **Budgets:** one monotonic window spans all actions in the root, including
  blocked I/O and between-action checks. `seconds` is the elapsed time at the
  first session-info or owned inventory observation of the last subsequently
  verified terminal (or cancellation settlement if not seen sooner).
  Missing terminal evidence leaves `seconds` and `time_overshoot` null.
  `observation_window_seconds` includes reconciliation; the report counts
  how many attempted arm durations are actually known. If the wall limit
  wins, or session info, the owned inventory row, or message counters first
  show `>=` the limit, the runner requests interruption, then bounds wait
  and reconciliation separately. The two session projections are not added.
  Some V2.4.3 usage appears only after the provider step or interruption.
  An overshoot or detection after natural completion is possible; **this is
  not an intrastep or hard provider token cap**. A natural or failed terminal
  following a stop does not qualify as an attributable cancellation or
  free the next arm to launch. Unknown or exhausted campaign balance blocks
  the next launch. A reconciled budget stop also needs post-run settings,
  pinned-input and authorized-diff checks before continuing.
- **Retry visibility:** a projected `assistant.retry` or observed
  `session.retry.scheduled` invalidates the run; rate limiting is classified
  separately. Volatile SSE is a supplemental signal only: readiness, missing
  events, stream loss or silence are never used to prove progress, usage,
  termination, or absence of retries. The runner does not resend a prompt,
  assume native retries were vetoed, choose a different route, or assert
  that every provider attempt was observable.
- **Evaluation:** the frozen oracle and original suite are distinct pinned
  files **outside** the arms. `node-oracle` invokes the existing
  `node <oracle.mjs> <product-copy>` interface: exits 0/1/2 mean scoped
  `MODEL_ONLY` PASS/FAIL/NOT_OBSERVED, not a browser verdict.
  For `node-test`, stage the unchanged, hash-verified suite at `mirror_path`
  in the evaluator-only product copy and run it from that copy. Choose a
  vacant filename in the existing mirror directory that preserves the
  original relative imports, such as `tests/original.ac5.test.mjs`. Do not
  copy adjacent frozen fixture code into that directory. Collisions
  block; neither the original input nor the arm is modified. TAP must show
  the exact named, successful top-level checks with no skips.
  Optional `python-unittest` retains the test-body assertion check.
  `AC5_PRODUCT_ROOT` points to a fresh verified copy.
  Workers and helpers must leave the owned Job before a verdict is used.
   After verified native settlement (and private-process shutdown when
   applicable) and **before** evaluation, `emerging` records the
  changed suite and declared method artifacts with per-file hashes, change
  flags and the workspace digest. Changed-suite `PASS` means **artifact
  integrity only**; generated tests are never auto-executed. Unapproved
  files, links, and config deltas invalidate the snapshot. A successful arm
  needs a product diff. Browser evaluation serves the approved static site over
  loopback and opens a fresh Chromium context per evaluation, without saved
  storage or service workers. Pinned DOM checks, edits and reloads are not
  model-graded. Missing tools, incompatible versions, failed browser setup
  or lost evaluator evidence are `NOT_OBSERVED`. An observed app failure
  (for example, a bad response, page error or wrong DOM value) is `FAIL`.
  A `PASS` requires all named checks and verified DOM evidence. No backend
  server recipe is supported.
  Node suites and Playwright both use the same absolute `evaluators.node`
  executable and SHA-256 pin. A mismatch blocks before worker launch; no
  `PATH` fallback is used. Playwright also requires an explicit local,
  version-pinned `playwright-core` package and Chromium executable. The
  browser worker has its own scratch, home and temp outside the product copy.

Evidence is a redacted `manifest.json` with the original recipe digest,
`results.json`, `results.md` from the same result, per-arm reduced resource
`*.events.jsonl`, and `sha256.json` over the output files. It omits prompts,
raw messages/reasoning, credentials, and response bodies. Keep the original
manifest private to reproduce the run. Before creating evidence, the runner
checks the original filesystem identities of the evidence directory and its
parent and rejects aliased ancestry. Files are created exclusively, not
overwritten or reused. This is a check followed by a pathname open, not an
atomic directory-handle operation; use an operator-controlled lab without
concurrent renames. Retain the checksum receipt separately to detect
post-run modification. `PASS` means the gate was positively observed;
`FAIL` means a qualified check failed (including an observed budget stop);
`NOT_OBSERVED` means insufficient evidence, and `NOT_RUN` means not attempted.
A single arm or any incomplete result does not earn comparative `PASS`; no
winner is inferred. Exit `0` means every individual arm passed, `1` means an
arm did not pass, and `2` means input or evidence setup could not complete.

## Qualification evidence and commands

| Gate | Recorded evidence |
| --- | --- |
| Direct Build, not the runner | [Owner-reported][direct-build] standalone OpenCode V2.4.3, Build/Sol `high`: active session, pending question, interrupt acknowledgement and final interrupted state. Session and message matched at 4,528 input + 72 output + 56 reasoning = **4,656 tokens**, both cache counters zero; **66.055 s** of reported active execution. SSE missed transitions. Usage arrived during interruption settlement, not as a live cutoff; absence of retries was not established. No independent transcript inspection or runner qualification is implied. |
| Model-free runner tests | Synthetic resource lifecycle, budgets and accounting; local evaluator and process fixtures. Independent final-candidate validation is separate. |
| Windows source CI | [Historical job][windows-ci] recorded 14 errors at `real(Path(temporary), "directory")`, not an evaluator failure. Its log doesn't show the resolved path. Local Windows regression reproduces the exact failing comparison with a real NTFS short-name `TEMP` parent, while the adapted runner stages under the verified evidence parent. This demonstrates the failure mode, not the spelling of the hosted worker path. Exact candidate Windows/Linux CI is pending. |
| Real Chromium | Independent `RealBrowserTests.test_real_chromium_fresh_profile_dom_edit_reload_and_runtime_failure` passed on the prior transport candidate (Windows/Python 3.12.10, pinned Node 26.13.0, Playwright Core 1.65.1, Chromium headless 159.0.8154.6). This correction did not change the exercised browser/evaluator path, config, or test. This evidence does not qualify the native runner. |
| Owned native runner | Pending owner execution. The old runner helper was blocked before launch by `AMBIENT_CONFIG_DISCOVERY`; an older in-progress probe was cancelled without a terminal cleanup receipt. Neither is an auth, transport or native-runner PASS. |

The official [immutable V2.4.3 release][release] lists
`opencode-windows-x64.zip` at SHA-256
`4b78df40b66b70bb1f7c02690294d4a0467c38f4563b2f35309b402bc77ad92d`.
The previously verified executable SHA-256 was
`fe1f4ea81aae4936aa0c0a8f83c921fe8284aedc50ab23e64c987e2c65b00f1a`.
The [release tag][tag] identifies commit
`4e517ca4987fd57daffef1b47dd16c31c165b114`. These are input pins, not proof of
which host successfully ran.

### Owner command: model-free lab preparation and preflight (attach)

Run from the repository root with Python 3.11+ only against an existing,
operator-authorized, stock OpenCode V2.4.3 lab listener on the same machine.
`$env:AC5_LAB_ROOT` in this example is the owner's absolute path to an
existing, dedicated, alias-free scratch parent outside checkouts, ambient
project config, and the host's config and runtime state. Scratch and evidence
paths must not overlap the declared lab or canonical native system config
root, even when the system directory does not exist yet. The command
allocates an exclusive workspace only after these checks pass.

The owner supplies these existing values in the invoking process:

- `AC5_OPENCODE_SERVER_URL`: the authorized lab listener as
  `http://127.0.0.1:<port>` (no credentials, path, query or fragment).
- `OPENCODE_PASSWORD`, or legacy `OPENCODE_SERVER_PASSWORD`: the existing
  server password. It is sent only by HTTP Basic to that literal origin.

**Ordinary-global, lifecycle only.** To authorize the exact ordinary
source used by the running lab listener, leave `AC5_OPENCODE_LAB_CONFIG_DIR`
unset and run:

```powershell
python -B scripts/ac5_benchmark_runner/runner.py preflight --attached-host --ordinary-global-config "$HOME\.config\opencode\opencode.json" "$env:AC5_LAB_ROOT"
```

Use `opencode.jsonc` instead only if that is the exact single ordinary file
authorized for this listener. The flag is a source declaration, not a host
override. The runner verifies path and file identity from filesystem metadata
without opening the global document. It needs a directory containing only
that document, no home `.agents` or `.claude` discovery, and an absent or empty
native system config directory. The live location must report the exact typed
global document, then its directory, then the neutral staged document, with
no additional documents or roots except the empty system directory if present.
An alternate root, missing source, alias, ambiguous inventory, or extra layer
blocks. Do not remove files or change policies to make this pass.

The ordinary-global projection can include only the official `$schema`, `update`
of `disable`/`notify`, `share` of `disabled`/`manual`, and explicit false
`automations` or `warming` values. Config policy/permissions, agent/model/provider
overrides, integrations, and unknown settings block even if a later effective
projection looks stock. The runner checks allowed agent IDs, advertised agent
model overrides, and uniquely identifiable Build metadata and ordered rules
independently. It also checks saved permissions and integration inventories
where safe. It does not publish source contents, paths, configuration values,
or settings fingerprints.

**Empty isolated lab (existing mode).** Omit `--ordinary-global-config`.
`AC5_OPENCODE_LAB_CONFIG_DIR` must be the canonical path of the
**already-empty** global config directory the listener already uses. It is
a declaration for comparison; it never authorizes additional files or
directories. In this mode only, if the native system directory contains
configuration documents, `AC5_OPENCODE_MANAGED_CONFIG_DIR` explicitly
authorizes inspection of its
  recognized `opencode.json` and/or `opencode.jsonc`. It must match the
  native platform directory (`%ProgramData%\opencode`, falling back to
  `C:\ProgramData\opencode` on Windows; `/etc/opencode` on Linux). This
  does not authorize a user-global source. The runner only supports
  static, deny-only policy documents there, plus optional `$schema`.

```powershell
python -B scripts/ac5_benchmark_runner/runner.py preflight --attached-host "$env:AC5_LAB_ROOT"
```

There is no config, manifest or hash for the owner to author. The runner
stages a neutral `{}` project document exclusively in its new workspace,
then resolves the workspace through native OpenCode and verifies that same
document appears in the live configuration inventory. The command is
GET-only: no session creation, prompt, command execution, model/provider
probe, permission reply, saved-grant change, reload, or benchmark. It
does not launch the host, set OpenCode config variables, or access or copy
its credential store. GET can initialize native location services; it is
not a guarantee of zero internal host activity or DB writes. Only use a
trusted, already-authorized lab listener with known startup and policy context.

The redacted JSON reports independent session, config, Build rules,
saved-grant, agent, plugin, command and MCP checks. Local path, source, and
connection-input checks are recorded independently before the first
allocation or request. Rejected local prerequisites leave dependent checks
`NOT_RUN`, not “unreachable”; ordinary mode can still collect the independent
`/api/info` authentication/version/PID check without staging or initializing
the lab location. Exit `0` requires
all checks to pass, including cleanup; `1` means at least one failed,
was unobservable, or was blocked by a prerequisite. A 20-second bound
applies to the command. Interruption or expiry preserves completed checks;
in-flight checks, unconfirmed worker completion, and unconfirmed cleanup
are `NOT_OBSERVED`, not `NOT_RUN`. Scratch can remain: do not retry until
the original execution and its scratch are accounted for.
This is a snapshot of the current host's normalized, reported config and
inventories. The [tagged config API implementation][config-entry] does not
attest to pre-normalization content, substitution provenance, server
startup flags, or credentials/provider readiness. Use this only with
known lab startup and static sources; do not attach clients or add
integrations to the disposable locations. The MCP check covers reported
configured servers, not hidden client-hosted attachments. `PASS` means
the model-free prerequisites passed, not a policy
approval, native lifecycle pass, comparative eligibility, or permission
to reuse the receipt for a later run. `technical_smoke` and `campaign` both
remain `NOT_RUN`. The attached smoke and isolated campaign repeat their
applicable guards and their own inventory/parity checks.

`OPENCODE_CONFIG_DIR` affects native discovery at **server launch**, not
attachment; it does not move the normal data/auth store. That fact alone
does not prove existing policy was retained. Do not redirect or empty an
existing config root, discard policies, or restart/change any existing
service to try to make this command pass. If prior setup and applicable
policy preservation are unknown, stop. The isolated mode checks the exact
native system path and safe file kinds before location initialization, then
checks that the live ordered policy and settings layers match the authorized
files and that the policy enforcement plugins are active. Other system
entries, dynamic substitutions, unverified macOS managed preferences, and
pathless/remote/injected config entries block. No policies are disabled;
do not remove a source to get past a blocker.

**Owned launch is blocked.** `runner.py preflight` without `--attached-host`
reports `OWNED_SERVE_REGULAR_DB_SIDE_EFFECTS_UNCONTROLLED` without launching
or staging anything. Tagged V2.4.3 [starts automations and the session search
build even in foreground `serve`][serve-boot], and [file-backed database
startup applies migrations and can import legacy credentials][db-layer].
[Credentials use that database][credential-db]. A scratch DB would change
the credential, policy and grant context rather than preserve it. No
supported state-neutral foreground startup was established, so the runner
does not launch against normal state or fall back to private auth.

### Separate owner-only attached cancellation qualification

This older smoke **does invoke inference**. Only run it under separate
explicit authorization, with the process context described above.

The owner must already have the approved **Build / `openai/gpt-6.2-sol` /
`high`** route selected and usable on the lab host. HTTP server authentication
does not establish provider authentication. The unchanged policy must permit
the built-in question tool without an operator permission reply. If the host,
route or policy is unsuitable, stop: no credential provisioning or copying,
provider/model switch, automatic retry, or global policy change.

```powershell
python -B tests/ac5_benchmark_runner_native_smoke.py --attached-host
```

No recipe, inventory or hashes are supplied. The attached smoke requires
an explicit `AC5_LAB_ROOT` subject to the same staging checks; it never
discovers or falls back to a process temp directory. For ordinary-global
lifecycle only, pass the same `--ordinary-global-config` and exact source
as above; the smoke revalidates it independently and rechecks source integrity
after the final host read before both session creation and prompt submission.
This narrows, but does not eliminate, the race with concurrent source changes.
Source drift blocks the respective write, not the existing verified-root
cancellation path. The smoke explicitly sets Build through the [session
create route][session-handler] and verifies it on read-back and in assistant
step receipts; it does not use agent-list order to prove the default.
It makes two fresh
workspaces and requires the stock Build rules in **both**; matching two
altered rule sets is not enough.
There are no workspace config documents, saved grants, local plugins, MCP
servers or undeclared commands. This is current evidence from a
separate root, not an earlier approval or a release binary digest. The runner
generates a qualification manifest and input pin, verifies them, then matches
the effective inventory in the new execution root before dispatch. The JSON
receipt omits the URL, password, prompt text and response bodies. In
ordinary-global mode it reports the comparison status, not the internal
settings, qualification recipe, or their fingerprints.

This uses the same attached client, authenticated preparation, resource
observer, interrupt/wait/accounting and settings checks as `run`. It submits
one harmless prompt requesting a question, never answers a question, and
requests interruption at the first visible pending form or nonzero projected
usage, or an earlier budget/control stop. The target is five minutes wall,
reserving time for cancellation and reconciliation. **10,000 tokens excluding
cache reads is a first-observed stop threshold, not a hard cap.** The receipt
reports observed overshoot only if usage reconciles. A reconciled overshoot
after a question stop, or a verified interruption triggered by the threshold,
can qualify the smoke; neither turns a campaign budget stop into an arm PASS.
After admission a malformed projection fails qualification. Cancellation is
reported separately as `SKIPPED`, `ATTEMPTED_UNCONFIRMED`, or `CONFIRMED`
relative to the verified host and session. No watchdog kills the shared host;
uncertainty leaves scratch in place.

Native qualification requires exit `0` and a redacted receipt showing the
reported version, verified fresh root/effective settings, active execution,
at least one reconciled assistant Build step receipt
with nonzero budgeted usage on the approved model/effort (compaction alone
does not qualify), positive interrupt acknowledgement,
empty active/pending resources after wait, matching interrupted terminal
and all five reconciled counters, unchanged fixture/settings and scratch
removal. A late or missing receipt, permission
request, detected retry/rate limit, or natural completion is not PASS.
Even on PASS, retries hidden by the transport and a live token-threshold
cutoff are not qualified unless those boundaries are actually observed.
This qualifies the adapter lifecycle only, not any measured arm, evaluator,
Spec Kit/EvoSpec integration, B0 rerun or Feature C acceptance. The legacy
private-process CLI remains available for its original separately qualified
lab use; it is not the attached qualification path.

For focused model-free regression evidence:

```powershell
$env:AC5_VERIFY_BROWSER = '0'
python -B -m unittest discover -s tests -p test_ac5_benchmark_runner.py -v
```

For future, separately scoped browser qualification with existing Chromium,
an existing pinned Node.js executable, and cached `playwright-core`, set these pins for the test
process. This serves a disposable synthetic page, verifies edit/reload and
fresh browser state, then requires an actual JavaScript error to fail the
gate. It does not run native inference:

```powershell
$env:AC5_VERIFY_BROWSER = '1'
$env:AC5_NODE_EXECUTABLE = '<absolute existing node.exe>'
$env:AC5_NODE_SHA256 = '<approved lowercase executable SHA-256>'
$env:AC5_PLAYWRIGHT_CORE = '<absolute existing playwright-core package directory>'
$env:AC5_CHROMIUM_EXECUTABLE = '<absolute existing Chromium headless executable>'
$env:AC5_PLAYWRIGHT_VERSION = '1.65.1'
$env:AC5_CHROMIUM_VERSION = '159.0.8154.6'
python -B -m unittest discover -s tests -p test_ac5_benchmark_runner.py -k RealBrowserTests -v
```

Record source revision and actual browser exit/status separately from the
owner's native receipt. Synthetic PASS alone does not qualify a native gate.

[go]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7325609720
[direct-build]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7325563647
[retro]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7303100699
[release]: https://github.com/anomalyco/opencode/releases/tag/v2.4.3
[tag]: https://github.com/anomalyco/opencode/tree/4e517ca4987fd57daffef1b47dd16c31c165b114
[session-wire]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/protocol/src/groups/session.ts
[session-handler]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/server/src/handlers/session.ts
[serve-boot]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/server/src/process.ts
[db-layer]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/core/src/database/database.ts
[credential-db]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/core/src/credential.ts
[config-entry]: https://github.com/anomalyco/opencode/blob/4e517ca4987fd57daffef1b47dd16c31c165b114/packages/core/src/config.ts
[windows-ci]: https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46730258310/job/142939343446
