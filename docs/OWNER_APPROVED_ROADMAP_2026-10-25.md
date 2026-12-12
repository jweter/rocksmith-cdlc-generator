# Owner-approved roadmap direction — 2026-10-25

Status: OWNER-APPROVED — standing development direction and implementation authorization, reaffirmed 2026-11-01.

This document records the owner's accepted product objectives and constitutes standing authorization to plan, implement, test, review, and deliver development work that advances those objectives during an owner-authorized Iron God session. The owner has already specified **what to achieve**. Iron God and its qualified builders are responsible for deciding **how to achieve it**. Ordinary roadmap-derived development does not require a second, per-slice owner approval, a manually maintained approved-item list, or a fresh permission request whenever the backlog is exhausted.

## Standing development authorization and autonomous continuation (owner decision 2026-11-01)

- **Scope comes from this roadmap.** Treat the outcomes, constraints, and acceptance criteria below as approved development direction. The "Next slices" are starting points, not an exhaustive ceiling or an approval queue. Continue deriving dependency-ready slices until the outcomes are demonstrably achieved, or a genuine blocker requires guidance.
- **Plan from evidence, not guesses.** Reconcile this document with the project's authoritative local roadmap, AGENTS.md, current source, GitHub issues and reviews, verified acceptance evidence, existing PRs and file ownership, and the shared engineering, working, and development memory layers. Do not treat GitHub main as newer than an authoritative local version merely because it is remote; preserve dirty worktrees and reconcile conflicting changes.
- **Reuse existing implementations.** Before proposing a new feature or helper, search code, preserved branches, verified history, and shared memory for reusable work. Decompose larger outcomes into bounded, testable slices with explicit dependencies, allowed paths, baseline identity, verification steps, and traceability to the roadmap. Avoid duplicate, disconnected, or repeatedly failed work.
- **Proceed without routine reapproval.** The autonomous planner may generate, prioritize, and execute roadmap-derived slices without separately asking the owner to approve each slice. Use an available, capability-appropriate builder; a local worker's measured Level 1–2 limits do not limit the owner's roadmap authorization or justify silently skipping complex work. If a qualified implementer or necessary test environment is unavailable, record the blocker and keep other eligible repositories progressing.
- **Ask only when actual direction is missing.** Investigate unresolved details first using project context and verified evidence. If materially conflicting objectives, missing requirements, or choices with significant consequences remain, ask one focused clarification instead of inventing owner intent. Preserve all unaffected authorized work in the meantime.
- **Preserve engineering and product gates.** Maintain exact-head verification, native tests, canonical preflight, required GitHub CI/reviews, branch protection, provenance, product-reality checks, file-ownership reservations, resource limits, and safe publication/merge rules. Failed gates require repair, retry within bounded policy, or a recorded blocker—not a bypass. Never count an unmerged PR or synthetic-only result as a completed product outcome.
- **Separate scope authorization from runtime control.** This roadmap is ongoing authorization for development objectives; it is not itself a Take the Wheel execution grant. Iron God must still obey the existing authenticated owner-controller session, Give Me Control revocation, release pinning, and worker/lease fences. Shared memory provides context and verified lessons, never execution authority.
- **Respect scope and stop conditions.** Do not silently expand into unrelated products, alter owner-control safeguards, expose secrets, spend money, destroy user data, or install/deploy an unapproved engine release. If an unavoidable action falls outside the roadmap's authorization, ask first. Record progress, failures, merged deliverables, and remaining roadmap gaps in shared memory so subsequent cycles continue from verified evidence rather than start over.

The product-specific objectives, owner decisions, and acceptance criteria that follow remain in force. This authorization clarification does not replace or weaken them.

## First usable product milestone
- Import a song, generate a playable Rocksmith CDLC arrangement, validate it, and export a game-compatible artifact.
- Prioritize the complete user workflow while retaining measurable musical correctness and valid fingering/tempo/notes as acceptance requirements.
- No claim of playability from synthetic/unit checks alone: validate a real export and in-game Product Reality where available.

## Next slices
1. Audit current import-to-export chain and identify first broken real-song seam.
2. Repair the smallest end-to-end seam with regression tests and provenance.
3. Validate an exported playable arrangement and document accuracy limitations.

**Implementation evidence note (2026-11-11; does not change owner-approved scope):** private Rocksmith/CDLC packages **and** personal audio/source material were copied into an isolated, local, hash-verified test corpus. The original libraries were not modified. This is a copy/inventory milestone, **not** real-song generation, three-arrangement differential verification or playable CDLC acceptance. Track the bounded remaining work in [#693](https://github.com/jweter/rocksmith-cdlc-generator/issues/693), the [corpus specification](private-rocksmith-library-regression-corpus.md), and the [verified 2026-11-11 handoff](private-rocksmith-corpus-local-handoff-2026-11-11.md). Maintain two independent test claims: (1) fidelity when importing a reference and (2) musical accuracy when generating without feeding that reference as input. The owner must control any in-game install/playback acceptance.


## Owner-approved capability track — Adaptive Arrangement and Fretboard Learning (2026-12-12)

Owner explicitly requested generation for **both guitar and bass** from structured scores and lawful existing Rocksmith arrangements. This is an additive future capability, not a replacement for faithful original charts or the current Product Reality Gate. A derived edition deliberately changes notes for learning or performance; do not score it as a failed faithful transcription.

See [adaptive-arrangement-engine.md](adaptive-arrangement-engine.md) for the detailed scope, dependencies, acceptance criteria and ordered slices. Guitar: Cowboy Chords, acoustic rhythm, CAGED rhythm/lead, triads, arpeggios and fingerstyle. Bass: roots, root–fifth–octave, chord tones, connected positions, groove and walking bass. Reuse one source-aligned recording clock, preserve rests and source provenance, never invent uncertain harmony, and create separate local staged editions with unique package identities. Both instruments are first-class. No automatic live-library overwrite or commercial material in Git. Existing review, exact-head CI and Product Reality requirements remain in force.
