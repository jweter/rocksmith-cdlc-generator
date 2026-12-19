# Canonical official-song benchmarks and multi-engine transcription: reconciliation (#866)

Owner-approved 2026-12-17; reconciled against `main` on 2026-12-19. #866 extends #772 (auto-cdlc
evaluation) and #693 (private library corpus); it does not duplicate them. This file maps each of
its 34 milestones to what already exists, what is missing and what gates it. **No milestone is
complete here.** A box in #866 is checked only with a merged implementation and the applicable
independent evidence.

Status words used below:

- `PARTIAL`: merged code covers part of the milestone; the gap is stated.
- `SYNTHETIC_ONLY`: proven only on original synthetic fixtures, never on a real or official song.
- `LOCAL_NOT_IN_GIT`: evidence exists on the owner's machine and cannot be checked from GitHub.
- `NOT_STARTED`: no merged code or document covers it.
- `OWNER_GATED`: needs an owner decision, approval or physical action before any work.

Standing limits for every row: no private audio, extracted charts, packages or paths in GitHub;
sanitized aggregates only; no paid runs, live game mutation, unapproved heavy models or
owner-control changes; synthetic evidence is never presented as private musical or gameplay
acceptance; existing score and timing authority is preserved.

## Official canonical reference program (CAN), P0 foundation

| ID | Status | Existing evidence | Gap and next slice |
|---|---|---|---|
| CAN-01 inventory official base songs and DLC | PARTIAL, LOCAL_NOT_IN_GIT | `private_library_corpus.py` (#695) inventory and mirror helpers; 2026-11-11 local snapshot of 320/320 matching copies and 26/26 sampled PSARC headers (see `docs/private-rocksmith-corpus-local-handoff-2026-11-11.md`) | The snapshot is a copy smoke, not a classified official-song inventory. Next: a sanitized inventory that counts official base songs versus DLC versus other content, without titles or paths. |
| CAN-02 protected read-only mirror, hash inventory | PARTIAL, LOCAL_NOT_IN_GIT | Mirror layout and hashing in `private_library_corpus.py`; layout in `docs/private-rocksmith-library-regression-corpus.md` | Re-verify the mirror against the live library and record a sanitized pass or fail; the owner's machine is the only place this can run. |
| CAN-03 extract notes, chords, tuning, techniques, timing, sections, phrases, difficulty | PARTIAL | `private_psarc_extraction.py`, `psarc_inspection.py`, `psarc_verification.py`, `packaged_reference_sets.py`, `official_tab_reference.py` | Per the plan, extraction through the pinned PSARC bridge across Bass, Lead and Rhythm of a Tier A song is still outstanding, and so are sections, phrases and difficulty levels. |
| CAN-04 normalize to the internal format with exact recording and version provenance | PARTIAL | Note lists consumed by `corpus_differential.py`; reference sets in `packaged_reference_sets.py` | `canonical_normalized_reference.py` defines the versioned, digest-bound shape (family, version, arrangement, tier, tuning, notes, beats, package and recording SHA-256, extractor) and feeds `corpus_differential.py`. Nothing yet produces one from a real package: the extraction step (CAN-03) and the owner's machine are still needed, so this stays partial. |
| CAN-05 separate verified official from trusted CDLC and unknown content | PARTIAL | Tier A, B and C in the corpus items; Tier C verdicts are capped at `REVIEW_REQUIRED` in `corpus_differential.py` | Tier assignment from package content is not automated; unknown content must stay Tier C until the owner promotes it. |
| CAN-06 freeze development, validation and held-out splits by song family | PARTIAL | `canonical_corpus_splits.py` and `cdlc-corpus-splits freeze|extend|check`: deterministic split by opaque family digest (every version and arrangement of a family stays together), a digest-bound manifest, `extend` that never moves an existing family, batch leakage check (one validation per manifest, constant-time family lookups; reject empty, duplicate or incomplete batches and malformed manifest metadata), 22 tests | The manifest has not been built from a real corpus: CAN-01 produces the family list on the owner's machine. Raw titles and paths are refused; only HMAC digests are accepted. |
| CAN-07 compare both engines on identical audio against the official reference | NOT_STARTED | The synthetic benchmark (#775, #869 to #871) scores upstream and our output on one fixture | Needs CAN-03 to CAN-06 and a real run of the upstream engine, which is not installed. |
| CAN-08 one-to-one note P/R/F1, octave-correct pitch, onset and duration, string and fret, chord root and type, techniques, beat and bar, DD, packaging | PARTIAL | `corpus_differential.py` (pitch-matched notes, onset phase and drift, string/fret agreement), `corpus_section_agreement.py`, `corpus_technique_agreement.py`, `benchmark.py` | Chord root and type, beat and bar, Dynamic Difficulty and packaging metrics are missing; none has run on an official song. |
| CAN-09 whole-bar phase shifts, first entrance, late landmarks, drift, phantom sustains, no global re-alignment masking | SYNTHETIC_ONLY | `test_corpus_differential.py` (beat, bar and period shifts of periodic riffs are failures; drift is measured); #867, #869, #870, #871 synthetic entrance, off-score silence, delay, drift and mixture controls | Same checks on real recordings are not shown. Slices 45 and 46 in #796 are the packaged sentinels. |
| CAN-10 stratify weaknesses by role, genre, tuning, density, technique | NOT_STARTED | None | Needs CAN-07 and CAN-08 results on a real corpus. |
| CAN-11 automated correction, mutation and regression tests, held-out promotion gate | PARTIAL | Mutation helpers `mutate_timing_phase` and `mutate_pitch`; `benchmark_promotion.py` | No automated correction loop and no held-out gate, because there is no frozen split yet (CAN-06). |
| CAN-12 unattended Iron God runner with exact SHA, model and input hashes and explicit verdicts | PARTIAL | `cdlc-corpus-diff` harness (PASS, FAIL, REVIEW_REQUIRED exit codes, input hashes, build identity), the #612 private worker, `unattended_auto_cdlc_probe.py` | No `ENVIRONMENT_FAILURE` verdict, no model hash, and no scheduled run on a Tier A song. |
| CAN-13 historical accuracy dashboard | NOT_STARTED | None | Needs repeated sanitized runs first. |
| CAN-14 refresh inventory for new official DLC, keep frozen splits | NOT_STARTED | None | Needs CAN-01 and CAN-06. |

## Multi-engine program (EXT)

| ID | Status | Existing evidence | Gap and next slice |
|---|---|---|---|
| EXT-01 audit upstream source, release, dependencies, model licenses | PARTIAL | Upstream auto-cdlc pinned at reviewed commit `cd7826f6a05a9acf8ff1825d52af9e2656d27d01`; license-aware reference noted in `PROJECT_PLAN.md` | Written audit in `docs/engineering/auto-cdlc-upstream-audit.md` (dependencies, copyleft and non-commercial terms, network behaviour). The licences of the Beat This and `kuielab_b_bass` weights are still unverified against their primary repositories, so this stays partial. |
| EXT-02 isolated local Auto-CDLC environment | OWNER_GATED | `auto_cdlc_readiness.py`, `auto_cdlc_doctor_cli.py` (readiness only) | The upstream Python 3.13 model environment is deliberately not imported; installing it is a package install and a heavy-model decision, and this laptop has about 3 GiB free RAM against a 7 GiB gate. |
| EXT-03 shared private benchmark corpus | PARTIAL | Same as CAN-01 to CAN-06 | Tracked there. |
| EXT-04 head-to-head benchmark on identical recordings | SYNTHETIC_ONLY | #775 benchmark scores upstream and our output on the original sample clock | No real recording. Needs CAN-07. |
| EXT-05 versioned interchangeable engine interface with provenance and fail-closed errors | PARTIAL | `BassStemSeparator` protocol in `stems.py` (audio-separator and, with #877, ONNX HT-Demucs); `benchmark_adapters.py` | Opt-in version-one transcription boundary (transcribe_checked) validates engine identity, schema and source hash. Production adapter integration and real-engine acceptance remain. |
| EXT-06 optional Auto-CDLC adapter, independently validated | PARTIAL | Offline artifact adapter for `.mid`, `.svl` and `diagnostico.json`; opt-in `cdlc-auto-cdlc-run`; guarded `build-psarc` backend (#771) | Real-run acceptance, authenticated upstream input and output provenance and real Windows and Wwise acceptance remain for #772. |
| EXT-07 compare MDX and Demucs, select separation by evidence | PARTIAL | `bass_model_candidates.py` model-card comparison; stem grader (#873); ONNX HT-Demucs engine (#877) | Nothing has been run. Next: run the approved model on the synthetic mixture and grade it once onnxruntime is installed and RAM allows. |
| EXT-08 reconcile pYIN and CREPE and other note candidates, octave-correct matching | PARTIAL | Octave-correct note F1 in the synthetic benchmark; pYIN transcription in `transcription.py` | No CREPE, no candidate reconciliation. |
| EXT-09 independent beat, downbeat, measure and recording-clock verification | PARTIAL | `eof_recording_clock.py`, `beat_quality.py`, `beat_trackers.py`, synthetic phase benchmark | Independent verification on real material is not shown. |
| EXT-10 calibrated note, bar and song confidence | NOT_STARTED | Confidence is reported but not calibrated | Needs real labeled results. |
| EXT-11 bounded automated correction with rollback on regression | NOT_STARTED | None | Needs CAN-11. |
| EXT-12 optimize string, fret, hand positions, techniques, playability | PARTIAL | `playability_validation.py`, `fretboard_candidate_inventory.py`, `eof_hand_position_*`, `eof_fhp_experiment.py` | Optimization is not built; validation is. |
| EXT-13 lead and rhythm transcription, chord root and type beyond major and minor | PARTIAL | `adaptive_guitar_vocabulary` supplies dom7, maj7, min7, sus2, sus4 only when explicitly annotated | Audio-derived chord recognition is not built. |
| EXT-14 integrate Cowboy Chords, capo, CAGED, adaptive bass and difficulty | PARTIAL | Adaptive Arrangement AR-01 to AR-12d, see `docs/adaptive-arrangement-engine.md` | Real-song acceptance and gameplay verification remain owner-gated. |
| EXT-15 compare packaging, DD, tones, lyrics, art, GP5, SVL, XML, DLC Builder, previews, click, no-bass backing; verify Wwise and PSARC independently | PARTIAL | `psarc_verification.py`, Wwise audio round-trip qualification (AR-11d), click track rendering, tone modules | No comparison across engines; lyrics and art need rights review. |
| EXT-16 unattended library-scale processing and batching | NOT_STARTED | `local_tone_batch.py` covers tones only | Needs the unattended runner (CAN-12). |
| EXT-17 continuous comparative regression, version-bound evidence | PARTIAL | Receipts bind to build identity; regression memory in the control plane | Not version-bound to engine releases. |
| EXT-18 track upstream releases and evaluate before promotion | NOT_STARTED | None | Owner decision on cadence. |
| EXT-19 optimize runtime, caching, RAM and GPU and disk | PARTIAL | Host concurrency admission, Job Object containment, RSS and GPU telemetry (#796 slices 03 to 10, 21) | Nothing measured on a real model yet. |
| EXT-20 prepare upstream contributions | OWNER_GATED | None | Needs rights and sharing approval. |

## Order of work

1. CAN-06 frozen split assigner (code implemented; needs the real family list from CAN-01).
2. EXT-05 checked transcription boundary integration (#880 merged) and EXT-01 upstream audit document (this change).
3. CAN-01, CAN-02 and CAN-05 sanitized inventory counts, run on the owner's machine.
4. CAN-03 and CAN-04 extraction and normalization for one Tier A Bass, Lead and Rhythm song.
5. EXT-07 first graded run of the approved Bass separator on the synthetic mixture.
6. CAN-07 to CAN-09 on that Tier A song, then widen.

Blocked until the owner acts: installing `onnxruntime` and the upstream auto-cdlc environment,
freeing about 7 GiB of RAM, and any real-song, gameplay or paid run.
