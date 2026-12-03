# AC5: compact scoped decision confirmation

**Current disposition:** [PR #86](https://github.com/Edulynch/OpenCode-EvoSpec/pull/86) is merged at
`5542e410f123569d129ba30e97bcee3ed4adc47f`; [postmerge CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47031110007)
passed. The owner accepted scoped compact-confirmation evidence: a positive
Windows OpenCode 2.4.4 interaction reported by the operator, a bounded
inspection of the persisted admission, and deterministic negative coverage.
The live negative replies were rejected by the agent before adapter execution.
This is not exhaustive native qualification, proof of human authentication,
or a controlled comparative result. See the PR's qualification record.

The historical source candidate changes only the confirmation step for a scoped
`clarify` decision. See [design context #70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70)
and [Composed workflow context #72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
For use, see the [chat procedure](opencode.md#confirm-a-scoped-decision); for the
authority boundary, see [architecture](architecture.md#current-architecture-composed-continuity).
The historical matrix and Native Forms probe below are not a release or a
qualification of the current complete workflow.

## Candidate contract

- The adapter derives an ephemeral issuance from the host's assistant message
  ID and proposal tool call ID. Core adds it to the SHA-256 binding of the
  complete canonical proposal, repository identity and session. The compact
  `CONFIRM <code>` uses 20 lowercase hex digits of that binding. If another
  issuance in visible host context has the same code, compact recording is
  refused. The full line uses the complete binding and unchanged canonical
  terms; it must still match exactly. An already-open pre-upgrade OpenCode
  proposal needs reissuing. The provider-neutral exact-copy shape is unchanged.
- The adapter matches the running record call and latest completed proposal
  tool output from host context; arguments alone are not proof. Compact replies
  also need the exact adapter-generated `decision_presentation` as one normal
  assistant text block between the proposal and the reply, with all terms
  (question and decision up to 2,048 UTF-8 bytes each) paired with the
  command. Missing, split, crossed, or ambiguous presentations are refused
  before permission. The adapter rechecks the full proposal, the same block
  text and message ID (compact path), the unique raw user reply, and the
  original tool requester after ordinary host write permission. Exact-copy
  still works without that block. Assistant text is evidence of presentation,
  not approval; even a user-role reply is not proof of human presence because
  a host client can submit it programmatically.
- Only the compact reply ignores surrounding ASCII spaces, tabs, CR and LF.
  Core receives the original reply, not a reconstructed full confirmation.
  Core revalidates under the existing lock, revision and replay checks and
  atomically publishes the same decision and receipt fields as before.
  No issuance, reply text, or transcript is added to persistent EvoSpec state.

## Historical source evidence

Names below are relative to the historical evidence scratch directory. Hashes
are **direct SHA-256 digests of the input files**, not commits, runtime hashes,
or verification of the artifact authors' claims. The originals were not
modified or checked into this repository.

| Input | SHA-256 |
| --- | --- |
| `ac5-confirmation-84643c-repro/matrix-final.json` | `2d3f22ec9fd29222b5342899e474b75adf9b6c76eff777b488093b671f70de95` |
| `evospec-native-form-84643c-qual/README.md` | `160cd89622c6439dea34dc80ce1504663b95d014a50b5f8cfc1672d74d8c361b` |
| `evospec-native-form-84643c-qual/runtime.json` | `f2e54fc620ca4f06107da5c9b03ba43f4988e9c9f7e2397698969f95053ba818` |

### Exact-copy matrix (synthetic, not native)

The complete matrix identifies candidate
`84643cbbdbebea4799c421e753a60823da6b90a3`: 45 rows, 27 adapter under a mock
host and 18 on the separate caller-supplied Core route. Controls recorded a
decision, with the expected distinct `OPENCODE_SESSION_CONTEXT` and
`CALLER_SUPPLIED` provenance. Rejected rows retained the original ledger hash.
Totals: 34 `DECISION_AGREEMENT_REQUIRED`, 4 `INVALID_REQUEST` (one-line
terms), 4 no-error controls, 2 `STALE_REVISION`, and 1
`DECISION_AGREEMENT_REPLAY`. No native TUI or live model was tested here.

The table lists the full case labels, grouped by observed outcome:

| Outcome | Cases |
| --- | --- |
| `DECISION_AGREEMENT_REQUIRED` (19 adapter) | `adapter:space`, `adapter:tab`, `adapter:vt`, `adapter:ff`, `adapter:terminal-cr`, `adapter:terminal-lf`, `adapter:terminal-crlf`, `adapter:json-order`, `adapter:json-inline-space`, `adapter:json-format-lf`, `adapter:json-format-crlf`, `adapter:json-unicode-escape`, `adapter:content-change`, `adapter:no-user`, `adapter:assistant-labelled`, `adapter:other-session`, `adapter:record-args-changed`, `adapter:current-revision-old-confirmation`, `adapter:changed-reissue-old` |
| `DECISION_AGREEMENT_REQUIRED` (Core) | `core:space`, `core:tab`, `core:vt`, `core:ff`, `core:terminal-cr`, `core:terminal-lf`, `core:terminal-crlf`, `core:json-order`, `core:json-inline-space`, `core:json-format-lf`, `core:json-format-crlf`, `core:json-unicode-escape`, `core:content-change`, `core:no-receipt`, `core:other-session` |
| `INVALID_REQUEST` (one-line terms) | `adapter:decision-argument-interior-lf`, `adapter:decision-argument-terminal-lf`, `adapter:decision-argument-interior-crlf`, `adapter:decision-argument-terminal-crlf` |
| No error | `adapter:exact-control`, `adapter:identical-reissue-exact`, `adapter:changed-reissue-current`, `core:exact-caller-control` |
| `STALE_REVISION` | `adapter:identical-repeat-stale`, `core:identical-repeat-stale` |
| `DECISION_AGREEMENT_REPLAY` | `core:already-consumed-receipt` |

This matrix is preserved, not rerun verbatim. The production-adapter regression
in `tests/test_opencode_integration.py` exercises matching full-copy and compact
replies, input and transcript mismatches, one-line terms, reissuance,
permission interruption and drift, and concurrent/replayed submits under a
deterministic simulated host, with the real Core subprocess. The 13 full-copy
text mutations and exact caller control are also exercised directly in
`tests/test_continuity.py`, alongside the existing scoped decision, stale
revision and replay regressions. The historical identical-reissue control
accepted matching full text; the new host-issued full and compact forms
require the **new** line or code. No synthetic row identifies the cause of
earlier reported native confirmation rejections; that cause remains unknown.

The adapter regression also observes the exact generated assistant block in
the simulated transcript and records a superseding proposal with a 2,048-byte
question and 2,048-byte decision. This checks transport and exact binding,
not native rendering. **Historical preflight at this stage: `BLOCKED`; real TUI
`NOT RUN`.** The pinned V2 public definitions did not evidence a supported
inference-free production dispatch, and binary/helper prelaunch verification
was incomplete. No native operation was launched for this correction.

### Historical Native Forms probe: `NOT_QUALIFIED` / `NO_GO`

The probe inputs report Windows x64 OpenCode `2.4.3` (Windows build `26300`),
host tag target `4e517ca4987fd57daffef1b47dd16c31c165b114`, and the same
EvoSpec candidate above. Its README reports the lab source archive as
`4ffe0f4e7f39d7bbe419a8097c511e619f5f5d83`. `runtime.json` reports executable
SHA-256 `fe1f4ea81aae4936aa0c0a8f83c921fe8284aedc50ab23e64c987e2c65b00f1a`;
the executable and archives were not rehashed here. See the pinned
[form API contract](https://github.com/anomalyco/opencode/blob/v2.4.3/packages/protocol/src/groups/session.ts#L804-L881)
and [native renderer](https://github.com/anomalyco/opencode/blob/v2.4.3/packages/cli-rs/crates/tui/src/routes/session/form.rs).

The historical probe used a 100×30 TUI with automated ConPTY input and
reported Confirm, Reject and Escape on short forms. At supported maximum
term lengths, both message and description placements clipped the full
question, decision and choices; Page Down did not reveal them in the
confirmed case, yet a keyboard shortcut settled Confirm. **No clipped form
was sent to Core for recording.** The separate short control recorded once
in a fixture through `CALLER_SUPPLIED`, not the production transcript
adapter. Authentication, one-time form settlement and host write permission
were separate observations; an authenticated client could settle a form
even under write deny or while a separate ask remained pending.
This does not establish human origin, production-adapter integration, or
visibility for the compact chat candidate. Raw screens and transcripts were
not inspected for this report. This historical Native Forms probe does not establish compact native
presentation or permission UI behavior. The later, scoped compact positive
interaction and its limits are summarized above.
