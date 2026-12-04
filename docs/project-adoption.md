# Project adoption and governance recovery

Use `/evospec.adopt` or explicitly ask EvoSpec to adopt the project. Both use
the same [Composed operation](agent-protocol.md#adoption-operation). A status
question does not start adoption. The initial target must have no Composed
ledger or legacy State marker; an already governed project uses the existing
Constitution consult and amendment flow instead. Keep the original framework
operational. Conversion, cutover, deletion, and publication are separate
decisions and are not performed by adoption.

## Build and approve an exact proposal

1. **Discover.** Probe only fixed layout markers and local Git identity, then
   inventory a bounded, authorized selection. Spec Kit's Constitution,
   specification, plan, Task, and research paths give candidate mappings.
   Unknown and custom layouts are interpreted through selected records, not
   through an implicit framework registry. Use ADRs, specifications,
   relevant code/tests, full local commit IDs, or original issue/PR material
   already present in an authorized local copy. A URL identifies a
   caller-supplied copy; Core does not fetch or authenticate it. Exclude
   private or sensitive content before selection. Core rejects unsafe paths,
   non-text content and common credential patterns, but cannot guarantee
   that an arbitrary authorized text file has no sensitive material.
2. **Map.** Keep source claims, observations, unknowns, and proposed current
   terms separate. For example, `T001` marked done in `tasks.md` is a source
   claim, not an EvoSpec Task attempt. Code can show observable behavior but
   does not establish approval or historical intent. Use exact locators and
   retain conflicting evidence, original IDs, original language, and
   explicitly attributable supersession. List excluded and unobserved sources
   and bound the scope of the investigation. Use concise, controlled
   American English for the normalized Constitution and summaries, not for
   rewriting quotes, identifiers, or timestamps.
3. **Approve separately.** Review the Core proposal: source identities and
   digests, mappings, gaps, omissions, exact target paths, and intended
   Constitution. The AC7 confirmation binds that material, repository, revision,
   session, and proposal issuance. Reply separately with its exact confirmation
   after reviewing the full presentation. The OpenCode adapter must observe and
   recheck that reply independently of ordinary host write permission. A
   command, a proposal, a claimed user role, or a transport allow is not
   approval. A rejected or ignored proposal is not persisted.
4. **Recover safely.** Only approved adoption can first publish the
   Constitution, project decision, and `specs/adoption-history.json` together
   through the existing continuity journal. The archive is an immutable,
   digest-owned document, not a second ledger. Its base64 source entries
   recover exact UTF-8 bytes, including line endings, titles, and dates.
   Source and target drift fail closed. After interruption inspect status and
   use plain `resume` with the pending revision and exact inputs; retain any
   conflicting third version separately. A governed mandate or reconciliation
   retains the archive digest as a journal read dependency. An adopted
   old-format journal without a read set can recover only if recorded digests
   prove the archive, Constitution, and project decisions are unchanged. If a
   recording reply was lost after publication, the same OpenCode session can
   recover the exact admission while its revision and original observed
   exchange still match, without a new permission request or write. Otherwise inspect
   status or history, never replay the write on uncertainty. A different
   historical import cannot replace the archive. Amend governance through AC7.

The operation supports up to 16 selectors, 64 KiB per original and 192 KiB
total, and 8 KiB of proposal metadata (besides AC7 terms). Narrow the selection
if it exceeds the bound; never truncate or summarize originals in their place.
No new current Feature, Task, mandate, check, or acceptance is created by
import. Continue with an explicit new Feature and obtain fresh evidence and
acceptance through the existing Composed workflow.

## Knowledge Gaps

A gap is an attributable question about historical knowledge. Each assessment
records its sources, findings and what remains missing:

| Status | Meaning | Later historical assessment may be |
| --- | --- | --- |
| `DOCUMENTED` | Selected evidence is sufficient for the historical question. | `CONFLICTING` |
| `PARTIAL` | Selected evidence answers only part of the question. | `DOCUMENTED`, `CONFLICTING`, `INDETERMINABLE` |
| `UNDOCUMENTED` | No answer is documented in the sources assessed so far. | `PARTIAL`, `DOCUMENTED`, `CONFLICTING`, `INDETERMINABLE` |
| `CONFLICTING` | Two or more attributable sources give incompatible answers. | `PARTIAL`, `DOCUMENTED`, `INDETERMINABLE` |
| `INDETERMINABLE` | Proportionate investigation could not establish the historical answer. This is not a decision, rejection, or proof that no decision existed. | `PARTIAL`, `DOCUMENTED`, `CONFLICTING` |

These transitions describe successive findings supplied with the adoption
proposal; the admitted chain is not editable. Use impact queries for relevant
paths later. Research before relying on an unknown, then seek a current
decision through the observed scoped clarification flow if needed. Supply
the exact decision question, the full canonical `paths` set returned by
impact, and the active predecessor ID if replacing a future rule. A subset
cannot clear any hold. The confirmation is for that transition only; it does
not authorize other work or change the historical gap.
Disclose relevant effect paths; Core can match explicit paths and supplied
artifact criterion targets, not infer arbitrary semantic relationships.

## Retrieve only what is needed

Default status reports only the adoption Decision ID and archive digest; it
does not return the history or original source content. Use the current
revision for the history summary, then request one metadata entry or one
original source page at a time. For offline export, decode the archive's
`originals` entries and verify them against the corresponding source SHA-256
digests. No OpenCode host is needed for provider-neutral reads or offline
export. No separate cache or service is required.

To reproduce the contextual byte check, set `EVOSPEC_ADOPTION_MEASURE=1` and run
`python -m unittest tests.test_adoption.AdoptionTests.test_pinned_evospec_history_is_retrievable_then_new_work_uses_real_evidence -v`
in a checkout with the four pinned historical blobs available. The fixture
verifies the blob digests from commit `be4b9e9a2ec1075109278539476c4d9a0a26be94`,
copies those originals only into a temporary project, and measures UTF-8
bytes as `len(json.dumps(projection).encode("utf-8"))` for default status,
summary, and the largest returned source page. This measures Core projection
size, not a transport envelope, model tokens, host latency, or native host
compatibility. The fixture reconstructs each original from the paged bytes
before creating and accepting new work with fresh evidence.
