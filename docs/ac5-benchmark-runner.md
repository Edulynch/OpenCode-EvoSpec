# AC5 local benchmark runner

This development utility is separate from EvoSpec Core, installed OpenCode
resources, and existing sessions. The [owner GO][go] authorizes construction
and synthetic/disposable qualification only. It does **not** authorize a
measured campaign, an A/B/C pilot, or acceptance of B0 results. See the
[retrospective][retro] for the original telemetry and integrity gaps.

## Campaign interface (inference blocked on V2.4.3)

No manifest can launch a native arm on the sole supported host, V2.4.3.
This is missing functionality, not a skipped test. The host exposes session
fields, agent settings, and a model default, but even an explicit stored
model reference does not attest the effective route. Unlocking the gate
requires a public, non-mutating pre-dispatch attestation bound to the
isolated session and request, covering the effective provider, model and
variant after fallback and hooks. Until then the adapter refuses to dispatch
with `EFFECTIVE_NATIVE_ROUTE_UNATTESTED` when it reaches the route gate.
Do not change model, credentials, policy, or plugins to work around it.
The command below documents the future separately authorized interface,
not a runnable end-to-end campaign.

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
tree digest, not a claimed Git revision, binds the actual bytes. An optional
per-arm `overlay: {"path": "...", "sha256": "..."}` adds only new methodology
files (`.opencode/…`, `AGENTS.md`, `opencode.json[c]`); any file collision
blocks. A different configuration source set needs an explicit arm
`config_sha256`; agent, model/variant, ordered permissions and plugin
inventory pins are common. `fingerprint <path>` on the runner hashes a file
or staged tree; a tree digest covers names, directories, file SHA-256s and
executable bits. A recipe is trusted executable test input, not a file an
evaluated agent supplies or updates.

Example schema (replace the approver-supplied values and `<sha256>` strings
before use; this is not an approved campaign):

```json
{
  "schema": 1,
  "objective": "Deliver the stock edit and reload behavior and preserve the original regressions.",
  "baseline": {"path": "baseline", "sha256": "<sha256>"},
  "prompt": {"path": "prompt.txt", "sha256": "<sha256>"},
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
    "metric": "native_total",
    "arm_seconds": 1200,
    "arm_tokens": 50000,
    "total_seconds": 2400,
    "total_tokens": 100000,
    "business_seconds": 2650
  },
  "product_paths": ["web/index.html", "web/app.js"],
  "evaluators": {
    "oracle": {"path": "oracle.py", "sha256": "<sha256>", "tests": ["Oracle.test_stock"]},
    "original": {"path": "frozen_suite.py", "sha256": "<sha256>", "tests": ["Original.test_regression"]},
    "changed": {"path": "tests/stock_test.py", "tests": ["Changed.test_stock"]},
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
    {"id": "control", "changed_suite_sha256": "<sha256>"},
    {"id": "method", "overlay": {"path": "method", "sha256": "<sha256>"},
      "changed_suite_sha256": "<sha256>"}
  ]
}
```

Use an empty or explicitly staged **non-secret** profile blueprint (relative
to the private home; e.g. `config/opencode/opencode.json`). It may describe a
configuration the operator already uses; do not create an alternate
model/provider/permission configuration to get through qualification. The
runner does not inherit a selected TUI tab, copy accounts or credentials, set
model/variant/agent/permissions, or probe alternative providers. The optional
`host_environment` list names only already-provisioned, operator-authorized
provider `*_API_KEY` / `*_TOKEN` environment variables for the same selected
route, if it uses that host mechanism. Values are passed only to the isolated
native host and never written to reports; leave the list empty when not needed.
Do not include arbitrary secrets in the profile, prompt, or fixture. If the
selected route only works in the existing global/desktop credential store
and cannot be reproduced without copying/changing it, stop.

## What is actually checked

- **Isolation and parity:** separate exclusive file copies and isolated
  HOME/XDG/temp/DB per arm, owned loopback process, preflight empty store and
  active set, exact canonical project and location, distinct root sessions,
  pins rechecked around each arm, and cross-arm workspace/profile change
  detection. Config hashes are SHA-256 over the canonical JSON list of
  ordered `[region, relativePath, kind, fileShaOrNull]` entries (`region` is
  `workspace` or `profile`). Permission hashes cover the native ordered
  rules array, with no saved or session overrides. Plugin inventory must
  match the pin and contain only active built-ins from the pinned executable;
  this checks configuration drift, not effective model resolution.
  Unattested external plugin hooks (including a methodology that needs such
  a plugin), alternate routes, and descendant execution are explicitly
  unsupported. A proven in-scope running child is interrupted if detected,
  but family attribution remains unqualified and no next arm starts.
  Directory copies, host Location, permissions and hash checks are **not an
  OS sandbox**; they cannot prove absence of transient writes that were
  restored, undeclared reads, external process activity, or malicious code.
  Use an externally isolated operator environment if that is required.
  On Windows the runner attaches a gated launcher to a private Job Object
  before the launcher can spawn native or evaluator children, then requires
  zero active Job members before advancing. No PID-only or unidentified
  process cleanup fallback is used. Unverifiable closure blocks continuation.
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
  replay reconciles usage.
- **Budget gates:** terminal elapsed time (`seconds`) is measured from prompt
  dispatch to the verified live terminal, not to idle settlement or the
  end of reconciliation. Without a verified terminal, `seconds` and
  `time_overshoot` are `null`. `observation_window_seconds` separately measures
  the runner's observation and reconciliation window. The duration subtotal
  (`observed_session_seconds`) sums only measured terminal durations;
  `session_duration_coverage` shows measured versus attempted prompts and
  whether coverage is incomplete. Business time also bounds ordinary
  campaign/evaluator work; bounded shutdown/replay can extend past it. The
  first observed `>=` time or token limit sends a native interrupt even
  when an SSE read is stalled. An acknowledgement is not termination.
  The runner requires the terminal event, exclusive replay watermarks,
  agreement of live/replayed terminal, the admitted prompt and stored idle
  outcome, with no remaining family activity. Usage reconciliation is a
  separate gate. At an exact limit the arm is interrupted, with zero overshoot
  unless later accounting adds usage. Native totals sum `input`, `output`,
  `reasoning`, `cache_read`, `cache_write`; `without_cache_read` excludes
  only `cache_read` from the budget but still reports it. Steps are bound by
  assistant message ID and their durable sequence; streamed boundaries and
  volatile usage totals are not counted. Compaction totals are counted once
  via `session.usage.recorded` and checked against the completion event
  and projection. Observed title/generate usage has no attributable model
  identity on that event and blocks comparison; failed steps without usage
  are unresolved. Trace rows may include byte lengths of supported complete
  text events, not raw text or a context/token-cost attribution. No exact
  intrastep/provider cap or monetary cost is claimed. Do not retry a provider limit
  with another provider or session. Unknown or exhausted remaining balance
  prevents the next launch. A stopped arm need not finish implementation,
  but must pass post-run settings, pinned-input and authorized-diff checks
  before another arm starts. Reconciled counters remain in evidence even
  when continuation is blocked later.
- **Evaluation:** common independent Python `unittest` oracle and frozen
  original suite are separate hashed files **outside** all arm roots. Each
  named test must finish successfully and execute a real `unittest`
  assertion from the test body or a helper it invokes; `setUp`/`tearDown`
  alone, `pass`, skipped, and zero collected are not success.
  `AC5_PRODUCT_ROOT` points to a fresh evaluated copy. The changed suite is
  a separate exact arm file with an independently preregistered hash and
  test IDs. Arbitrary edits to assertion files are not auto-approved.
  Only exact product/test paths may differ; a product diff is required.
  The Python worker and any surviving helpers must leave the owned Job
  before its verdict is used. This is for trusted fixtures, not adversarial
  Python sandboxing. Browser evaluation serves the approved static site over
  loopback and opens a fresh Chromium context per evaluation, without saved
  storage or service workers. Pinned DOM checks, edits and reloads are not
  model-graded. Missing tools, incompatible versions, failed browser setup
  or lost evaluator evidence are `NOT_OBSERVED`. An observed app failure
  (for example, a bad response, page error or wrong DOM value) is `FAIL`.
  A `PASS` requires all named checks and verified DOM evidence. No backend
  server recipe is supported.
  The evaluator requires an explicit local `playwright-core` package
  directory and Chromium executable. Node loads only that trusted,
  version-pinned package, never a product-supplied module or a remote
  package. The browser worker has its own scratch, home and temp, beside
  but outside the product copy.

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

| Gate | Recorded evidence |
| --- | --- |
| Model-free regressions | `PASS` on the corrected candidate; uses synthetic transport/browser inputs and an owned benign Python evaluator process tree. Opt-in real Chromium was not run on this revision. |
| Initial V2.4.3 probe | Observed private PID, loopback `/api/info`, location and volatile SSE. The old candidate rejected the real marker-only durable bootstrap; deterministic regressions cover the cursor correction. |
| Corrected route-free native smoke | `CANCELLED` before any terminal exit code or bootstrap receipt. Descendant and cleanup state is unconfirmed. Do not rerun or reuse the cancelled job or its resources. |
| Real Chromium | Prior live observation: positive and negative checks ran and the browser fixture was removed before cancellation of the separate native job. This is not a terminal qualification round `PASS` or final-revision verification. |
| Native execution, usage and interruption | `BLOCKED` / `NOT_OBSERVED`: no inference dispatched and no live counters or execution cancellation qualified. No measured campaign or pilot ran. |

The V2.4.3 Windows executable inspected had SHA-256
`fe1f4ea81aae4936aa0c0a8f83c921fe8284aedc50ab23e64c987e2c65b00f1a`.
The [release tag][tag] identifies source commit
`4e517ca4987fd57daffef1b47dd16c31c165b114`; it is not attestation of the binary.

Reproduce model-free checks in PowerShell without the real-browser option:

```powershell
$env:AC5_VERIFY_BROWSER = '0'
python -B -m unittest discover -s tests -p test_ac5_benchmark_runner.py -v
python -B -c "from pathlib import Path; ps=('scripts/ac5_benchmark_runner/runner.py','tests/test_ac5_benchmark_runner.py','tests/ac5_benchmark_runner_native_smoke.py'); [compile(Path(p).read_bytes(),p,'exec') for p in ps]"
```

For a future, separately authorized **route-free** qualification in a new
fixture, put the example `host` object under the top-level `host` key in a
private JSON file. Use an
empty pinned `profile` directory and `host_environment: []`. The smoke
copies the pinned executable bytes to a read-only, single-link file in its
own disposable root. This also accepts a regular hardlinked source tooling
file without relaxing input alias checks for the runner or arm fixtures.
Pin the actual approved executable. `--bootstrap-only` checks owned PID,
location, volatile creation, stored identity, both log modes, and owned
tree closure, without sending a prompt or querying the model catalog.
`--disposable-native-only` reports the route blocker with no launch.
Neither can qualify live usage or cancellation.

```powershell
python -B tests/ac5_benchmark_runner_native_smoke.py <private-host-recipe.json> --bootstrap-only
python -B tests/ac5_benchmark_runner_native_smoke.py <private-host-recipe.json> --disposable-native-only
```

For future, separately scoped browser qualification with existing Chromium,
Node.js on `PATH`, and cached `playwright-core`, set these pins for the test
process. This serves a disposable synthetic page, verifies edit/reload and
fresh browser state, then requires an actual JavaScript error to fail the
gate. It does not run native inference:

```powershell
$env:AC5_VERIFY_BROWSER = '1'
$env:AC5_PLAYWRIGHT_CORE = '<absolute existing playwright-core package directory>'
$env:AC5_CHROMIUM_EXECUTABLE = '<absolute existing Chromium headless executable>'
$env:AC5_PLAYWRIGHT_VERSION = '1.65.1'
$env:AC5_CHROMIUM_VERSION = '159.0.8154.6'
python -B -m unittest discover -s tests -p test_ac5_benchmark_runner.py -k RealBrowserTests -v
```

Record the release/tag, local executable SHA-256, native reported version,
actual exit status, both bootstrap watermarks, and distinct browser
evidence. Synthetic PASS alone does not qualify any native gate.

[go]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7303671060
[retro]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-7303100699
[tag]: https://github.com/anomalyco/opencode/tree/4e517ca4987fd57daffef1b47dd16c31c165b114
