# AC5 local benchmark runner

This development utility is separate from EvoSpec Core, installed OpenCode
resources, and existing sessions. The [owner GO][go] authorizes construction
and synthetic/disposable qualification only. It does **not** authorize a
measured campaign, an A/B/C pilot, or acceptance of B0 results. See the
[retrospective][retro] for the original telemetry and integrity gaps.

## Campaign interface (native qualification pending)

The runner supplies the approved agent and `model:{providerID,id,variant?}`
on private OpenCode V2.4.3 session creation. It verifies the native selection
and checks the route reported on each inference step and projected assistant.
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
exist and its parent must exist. Use a staged, clean filesystem snapshot of the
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

## What is actually checked

- **Isolation and parity:** separate exclusive file copies and isolated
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
  detected, but descendant execution invalidates continuation.
  Directory copies, host Location, permissions and hash checks are **not an
  OS sandbox**; they cannot prove absence of transient writes that were
  restored, undeclared reads, external process activity, or malicious code.
  Use an externally isolated operator environment if that is required.
  On Windows the runner enables kill-on-last-handle-close on a private Job
  Object, then attaches its gated launcher before allowing it to spawn.
  Normal teardown still requires zero active Job members before advancing.
  Abrupt owner exit closes its non-inherited Job handle. There is no
  PID-based cleanup fallback, and unverifiable closure blocks continuation.
- **Native control and accounting:** owned `opencode serve --hostname
  127.0.0.1 --port 0`; version/PID read from `/api/info` and executable bytes
  checked. The [V2.4.3 tag][tag] supplies the source commit; `/api/info` does
  not attest it. Subscribe to volatile SSE before creating a root and bind
  `session.created` to the create response and fresh stored root. Both
  per-session log modes omit `after` to read from the beginning. Their
  `log.synced` sequence is a watermark, not a promise the payload exists:
  V2.4.3 can advance a sequence without persisting the event. Only the
  independently proved creation at sequence zero is bridged; any later
  required gap is unresolved. `after`, when used by clients, is exclusive.
  The synthetic execution path verifies native permission requests without
  replies; an API request is not UI evidence. Capture loss, late conflicting
  duplicates, or volatile overflow block control even if an independent
  replay reconciles usage. Already queued observations are checked before
  every dispatch, including the first.
- **Budget gates:** terminal elapsed time (`seconds`) is measured from first
  dispatch to the last verified live terminal, not to idle settlement or the
  end of reconciliation. Without a verified terminal, `seconds` and
  `time_overshoot` are `null`. `observation_window_seconds` separately measures
  the runner's observation and reconciliation window. The duration subtotal
  (`observed_session_seconds`) sums only measured terminal durations;
  `session_duration_coverage` shows measured versus attempted arms and
  whether coverage is incomplete. Business time also bounds ordinary
  campaign/evaluator work; bounded shutdown/replay can extend past it. The
  first observed `>=` time or token limit sends a native interrupt even
  when an SSE read is stalled. An acknowledgement is not termination.
  A native command's HTTP 204 is admission only. Its single delivered user
  input is bound to the private session and stored turn. The next action
  cannot launch until the predecessor succeeds and its live/replayed terminal,
  delivered input, idle projection and usage reconcile, with no outstanding
  inbox or family activity. Actions share the root, live stream and budgets.
  At an exact limit the runner requests interruption; in-flight steps can
  add usage before cancellation. `native_derived_total` sums `input`,
  `output`, `reasoning`, `cache_read`, and `cache_write`; there is no
  serialized native total. The budget excludes only `cache_read`.
  Steps are bound by
  assistant message ID and their durable sequence; streamed boundaries and
  volatile usage totals are not counted. Compaction totals are counted once
  via `session.usage.recorded` and checked against the completion event
  and projection. Observed title/generate usage has no attributable model
  identity on that event and blocks comparison; failed steps without usage
  are unresolved. Trace rows may include byte lengths of supported complete
  text events, not raw text or a context/token-cost attribution. No exact
  intrastep/provider cap or monetary cost is claimed. Any observed
  `session.retry.scheduled` invalidates the run and requests interruption
  if it is still active. Rate limits retain their own classification.
  `admitted_submissions`, `observed_step_count`, and `retry_scheduled_events`
  are separate counts, not provider attempt counts. An already in-flight
  retry may run before interruption. The runner does not retry or change
  routes. Unknown or exhausted remaining balance
  prevents the next launch. A stopped arm need not finish implementation,
  but must pass post-run settings, pinned-input and authorized-diff checks
  before another arm starts. `observed_counters` carries available counters
  even when final usage is incomplete; `tokens` is non-null only when
  usage reconciles. Rejected route counters do not qualify the arm.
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
  After native shutdown and **before** evaluation, `emerging` records the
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
`results.json`, `results.md` from the same result, per-arm reduced
`*.events.jsonl`, and `sha256.json` over the output files. It omits prompts,
raw messages/reasoning, credentials, and response bodies. Keep the original
manifest private to reproduce the run. Files are created exclusively, not
overwritten or reused; retain the checksum receipt separately to detect
post-run modification. `PASS` means the gate was positively observed;
`FAIL` means a qualified check failed (including an observed budget stop);
`NOT_OBSERVED` means insufficient evidence, and `NOT_RUN` means not attempted.
A single arm or any incomplete result does not earn comparative `PASS`; no
winner is inferred. Exit `0` means every individual arm passed, `1` means an
arm did not pass, and `2` means input or evidence setup could not complete.

## Qualification evidence and commands

Historical observations below predate the reviewed correction:

| Gate | Recorded evidence |
| --- | --- |
| Model-free regressions | Covers synthetic native transport and local evaluator fixtures. Does not qualify native execution or real Chromium. |
| Initial V2.4.3 probe | Observed private PID, loopback `/api/info`, location and volatile SSE. The old candidate rejected the real marker-only durable bootstrap; deterministic regressions cover the cursor correction. |
| Corrected route-free native smoke | `CANCELLED` before any terminal exit code or bootstrap receipt. Descendant and cleanup state is unconfirmed. Do not rerun or reuse the cancelled job or its resources. |
| Real Chromium | Prior live observation: positive and negative checks ran and the browser fixture was removed before cancellation of the separate native job. This is not a terminal qualification round `PASS` or final-revision verification. |
| Native execution, usage and interruption | `BLOCKED` / `NOT_OBSERVED`: no inference dispatched and no live counters or execution cancellation qualified. No measured campaign or pilot ran. |

### Reviewed correction in Draft PR #85

The [owner review][review] and [GO][go] cover the correction, not a campaign.
Independent static re-review accepted all five findings as addressed.

- **Model-free PASS:** On Windows Python 3.11 and 3.12, each focused run
  passed 50 tests with the one real Chromium test skipped. Fixtures exercised
  all three arm recipes, Node/Playwright pin rejection, an unchanged frozen
  Node suite passing the good evaluator mirror and failing the bad one, and
  Windows Job kill-on-close after abrupt owner exit. Basedpyright reported
  zero errors locally and for the scoped Linux/Python 3.11 target; the latter
  was not a Linux runtime test.
- **Native bootstrap BLOCKED:** One owned Python 3.13 `--bootstrap-only`
  invocation took 1,073 ms and exited `1` with `AMBIENT_CONFIG_DISCOVERY`
  before creating an OpenCode process or Job. The receipt does not identify
  which path triggered the guard. V2.4.3 has no supported `serve` option
  to disable both ancestor and system discovery; the guard remains in place.
  No session or prompt was created. Only the positively identified inputs
  and scratch for this invocation were removed. The separate direct version
  probe exited `0` without an observed version; descendant termination for
  that probe was not confirmed and its resources were retained. Live
  transport, runtime version, and logs remain unqualified.
- **NOT RUN:** Real Chromium on this candidate, native Spec Kit/EvoSpec
  arms, and inferential smoke. `OPENAI_API_KEY` was absent in the validation
  shell; no shared OAuth credentials were copied and no fallback was used.
  Live identity, tokens, and active interruption remain unqualified.

The official [immutable V2.4.3 release][release] (ID `462612441`) lists
`opencode-windows-x64.zip` at SHA-256
`4b78df40b66b70bb1f7c02690294d4a0467c38f4563b2f35309b402bc77ad92d`.
The verified Windows executable SHA-256 was
`fe1f4ea81aae4936aa0c0a8f83c921fe8284aedc50ab23e64c987e2c65b00f1a`.
The [release tag][tag] identifies source commit
`4e517ca4987fd57daffef1b47dd16c31c165b114`. These pins do not establish a
native runtime result.

### Native smoke preflight: BLOCKED before launch

The [smoke GO][smoke-go] covers one disposable Build session using
`openai/gpt-6.2-sol` (`high`), with a five-minute wall limit and a stop at
the first accounted nonzero step or first observation of at least 10,000
tokens excluding `cache.read`, whichever comes first. It is not a campaign.

- **Observed locally:** `opencode --version` exited `0` and reported `2.4.3`;
  `opencode serve --help` exited `0` and listed host, port, CORS, service,
  and stdio options, but no retry or isolation switch. The official stable
  [tag commit][tag] above does not attest the installed build.
- **Transport blocker:** The tagged [retry runner][retry-runner] and
  [retry policy][retry-policy] show default retries for selected errors and
  a veto through the `session.retry` hook. Reacting to
  `session.retry.scheduled` cannot guarantee that a retry is prevented.
  No already-authorized, verified isolated hook and normal-auth path was
  available for this preflight. An isolated DB does not inherit DB-stored
  auth. Global settings were not inspected, and actual credentials and
  provider availability were not verified.
- **NOT OBSERVED:** No lab, server, session, or prompt was created; zero
  requests were submitted. The `input`, `output`, `reasoning`, `cache.read`,
  and `cache.write` counters are unknown, not measured zeros. Live model
  identity, active cancellation, and final usage were not observed.
  An interrupt is not a guarantee of complete usage accounting.
- **Separate CI failure:** The [Windows/Python 3.11 job][windows-ci]
  observed `UNSAFE_PATH` in source tests; see the earlier trace in
  [#68][issue-68]. No cause was proved. The runner, tests, and benchmark plan
  were left unchanged because transport proof precedes runner work.
  Focused regressions, real Chromium, native runtime, and post-fix CI were
  not run for this update.

Reproduce in PowerShell with existing Node and each Windows Python 3.11
and 3.12 interpreter selected as `python`. The type checks use cached
basedpyright (`--offline`):

```powershell
$env:AC5_VERIFY_BROWSER = '0'
python -B -m unittest discover -s tests -p test_ac5_benchmark_runner.py -v
python -B -c "from pathlib import Path; ps=('scripts/ac5_benchmark_runner/runner.py','tests/test_ac5_benchmark_runner.py','tests/ac5_benchmark_runner_native_smoke.py'); [compile(Path(p).read_bytes(),p,'exec') for p in ps]"
uvx --offline --from basedpyright basedpyright
uvx --offline --from basedpyright basedpyright --pythonplatform Linux --pythonversion 3.11 scripts/ac5_benchmark_runner/runner.py tests/test_ac5_benchmark_runner.py tests/ac5_benchmark_runner_native_smoke.py
```

For separately authorized Nox qualification use **one** new scratch root.
Put the example `host` object under `host` in a private recipe outside that
root. Pin the actual executable and an empty profile directory.
`--bootstrap-only` uses `host_environment: []` and sends no prompt.
`--disposable-native-only` selects **`openai/gpt-6.2-sol` variant `high`**
for exactly one new Build session; `host_environment` may name only an
already provisioned `OPENAI_API_KEY` if authorized for that route. Do not
copy auth or change the orchestrating session model. Auth is a prerequisite,
not established by the recipe; if the approved route is unavailable, stop.

Run once from the repo root with Windows Python 3.11+ and PowerShell 7.
Use an exact private recipe and a nonexistent scratch root whose parent
already exists. The PowerShell wait gives the Python owner its own outer
300-second deadline, without a detached process or PID lookup:

```powershell
$start = [Diagnostics.ProcessStartInfo]::new()
$start.FileName = '<absolute existing python.exe>'
$start.UseShellExecute = $false
$argv = @('-B', (Join-Path $PWD 'tests/ac5_benchmark_runner_native_smoke.py'),
          '<absolute private host-recipe.json>', '--scratch-root', '<absolute new owned root>',
          '--disposable-native-only')
foreach ($arg in $argv) { $start.ArgumentList.Add($arg) }
$wall = [Diagnostics.Stopwatch]::StartNew()
$owner = [Diagnostics.Process]::Start($start)
try {
    if (-not $owner.WaitForExit([int][Math]::Max(0, 300000 - $wall.ElapsedMilliseconds))) {
        if (-not $owner.HasExited) {
            try { $owner.Kill() } catch [InvalidOperationException] { if (-not $owner.HasExited) { throw } }
        }
        Write-Warning 'Wall deadline reached; teardown and scratch cleanup NOT_OBSERVED.'
        exit 124
    }
    exit $owner.ExitCode
} finally {
    $owner.Dispose()
}
```

The harness copies an executable to `<new-owned-root>/opencode.exe`, uses
`work/smoke.txt` as a harmless read fixture, and keeps its private profile,
DB and temp under `host/`. It binds loopback on an OS-assigned port and
reports sanitized JSON to stdout. Only the new owned Job and scratch root
are eligible for cleanup; leave an uncertain root in place and report it.
Do not reuse the cancelled smoke or run both modes as retries.

The smoke requests active interruption on the first accounted nonzero step,
the first observation of at least 10,000 non-`cache.read` tokens, or an
earlier control error or deadline. Within the 300-second wall limit it
reserves a tail for cancellation, replay and normal Job closure. Python's
watchdog also exits abruptly with code `124` if the run does not return.
An abrupt exit is a last resort, **not** an observed native cancellation,
zero-member check, or cleanup receipt. Leave uncertain scratch in place.
The first observed accounting boundary can exceed the token threshold.
`interrupted:false`, natural completion before interruption, a scheduled
retry, or missing usage/termination evidence cannot qualify the smoke.
Record status/exit, observed and
reconciled counters (including cache read), reported identities, overshoot,
termination, Job closure and scratch cleanup. This is not an EvoSpec
workflow, Feature C acceptance, or a benchmark arm.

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

Record the release/tag, local executable SHA-256, native reported version,
actual exit status, both bootstrap watermarks, and distinct browser
evidence. Synthetic PASS alone does not qualify any native gate.

[go]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7320911306
[review]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7320729806
[retro]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7303100699
[release]: https://github.com/anomalyco/opencode/releases/tag/v2.4.3
[tag]: https://github.com/anomalyco/opencode/tree/4e517ca4987fd57daffef1b47dd16c31c165b114
[smoke-go]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7323729409
[retry-runner]: https://github.com/anomalyco/opencode/blob/v2.4.3/packages/core/src/session/runner/retry.ts
[retry-policy]: https://github.com/anomalyco/opencode/blob/v2.4.3/packages/core/src/model-retry.ts
[windows-ci]: https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46730258310/job/142939343446
[issue-68]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68
