# Adaptive Arrangement and Fretboard Learning Engine

Owner approval: 2026-12-12, both guitar and bass. Proposed implementation defaults below are engineering decisions, not additional owner commitments.

## Product outcome
Generate a distinct playable Rocksmith 2014 learning/performance edition from a structured Guitar Pro/notation project or a lawful local existing Rocksmith arrangement. Reuse the current score import, PSARC read-only import, reviewed export, timing, tuning, validation and packaging infrastructure. Original remains immutable. Do not bypass the existing Product Reality gate or treat a draft as playable.

## Modes
- Six-string guitar: Cowboy Chords (open shapes first, optional global capo), Acoustic Rhythm (beat-aware strums), CAGED Rhythm (connected movable forms, partial shapes, triads), CAGED Lead (exact-pitch remapping versus explicitly new chord-tone exercises), arpeggios and acoustic fingerstyle.
- Four-string bass: roots, root–fifth–octave, chord tones, linked positions (bass-adapted CAGED-like octave/arpeggio vocabulary, not six-string shapes), groove, walking bass. More tunings/string counts only after explicit support and validation.
- Independent difficulty controls: fret span, movement, barre allowance, rhythm density, subdivision, technique difficulty, signature-riff preservation. Different learning and fidelity objectives are explicit.
- Audio: original mix default, guitar/bass-reduced if qualified stems exist; optional generated accompaniment/click track. Preserve key unless explicitly changed and backing follows; acoustic input detection/pickup and actual playability require separate verification.

## Architecture and invariants
1. Import strongest available local structured source, preserve event identity and source hash; Rocksmith package reads only with supported lawful inputs. Do not infer harmony from a single power chord or melody without evidence; bass notes alone do not establish major/minor.
2. Derive explicit confidence-aware harmonic spans, including chord quality, slash bass, source citations, modulation, silence and ambiguities; preserve exact reviewed recording-clock boundaries and timeline revision/hash. Never fill unannotated gaps. Block unresolved harmonic spans unless user explicitly chooses a documented fallback.
3. Generate pitch-validated voicing candidates and deterministic sequence optimization, with separate bass monophonic candidate mapping, global capo selection and source-linked generated event provenance. Preserve sounding pitch classes and bass inversion when known; document intentional simplifications, substitutions and changed rhythms. One capo per arrangement. No unsupported shapes/tunings silently converted.
4. Render alternative arrangement in workspace with comparison, preview, audit, independent IDs, versioned settings; use existing staging/validated XML/PSARC export. Never overwrite official/CDLC files, source files or live profile. No copyrighted fixture/source media in Git.
5. Machine tests: exact pitch/harmony, no invented third, capo global consistency, source hash unchanged, no timing drift/phase change or gap fill, string/fret/range, ergonomic feasibility, deterministic output, unique IDs, stale authority, XML and PSARC reimport parity. Independent synthetic and lawful private real-song evidence; test Windows flow unattended, then limited human gameplay for musical feel and note detection.

## Ordered slices (all pending unless verified)
| Slice | Deliverable / acceptance |
|---|---|
| AR-01 | Explicit aligned harmony candidate primitive: major/minor/power, standard tuning, open chord global capo, CAGED major candidates, roots/root-fifth-octave bass. Synthetic pitch/clock/no-partial-output tests. No packaging claim. |
| AR-02 | Extract confidence-aware harmony from structured score and reviewed tracks; preserve inversions, exact rests, provenance and timeline revision; ambiguity fixtures including power chords and chromatic passages. |
| AR-03 | Guitar open/partial/extended chord vocabulary and global capo/transition optimization; original key, difficult progression blocker, no mandatory retuning. |
| AR-04 | Bass root, fifth, octave and chord-tone sequence optimization across tunings and positions; preserve inversion and groove boundaries; validate pitch/range. |
| AR-05 | Beat-aware strumming and bass groove; mixed meter, tempo changes, syncopation, no re-alignment. |
| AR-06 | Guitar CAGED rhythm, triads and connected position progression; exact pitches and ergonomic limits; bass linked octave/arpeggio regions. |
| AR-07 | CAGED lead: exact melody repositioning vs deliberate chord-tone exercises; provenance and technique handling. |
| AR-08 | Walking bass and fingerstyle, controlled difficulty and rest-aware voice leading. |
| AR-09 | Read-only existing Rocksmith library/package intake; structured harmony evidence and safe local reference comparison. |
| AR-10 | Windows Song Workspace controls, comparison/audition, distinct edition identity and optional backing audio. |
| AR-11 | Validated export via existing XML/PSARC path; compare against EOF and package re-import; unique IDs, no overwrite. |
| AR-12 | Independent unattended real-song acceptance for both instruments and selective final gameplay verification. |

## First slice scope and limits
AR-01 is a pure candidate helper, not full harmony analysis. It accepts only explicitly annotated spans on the caller's aligned clock, not raw audio, score files or PSARC. Initial bass is E standard, fret 0–5; guitar E standard with capo 0–7. CAGED enumerates major shapes, including potentially difficult full forms; ergonomics, minor CAGED, partials and sequence selection are later slices. Bass subdivisions are evenly spaced within given spans, not an inferred beat grid. Outputs are always review-required. A timeline identifier is carried, not independently verified; hash-bound authority must be enforced at integration. No generated edition is promoted by this helper.

Reference boundary: existing audited EOF parity matrix sections on chord template import, capo in src/rs.c and note gaps govern later export; these are intentional new musical adaptations rather than EOF import parity. No third-party code copied. Retain existing reviewed exporter and independently verify the capo-relative/absolute fret distinction there.

## AR-02a — conservative reviewed chord extraction (2026-12-12)

AR-01 merged via #848, merge f676dd4b3c43195482a328ca8095754a307b76dd; all nine exact-head checks and Codex review passed. AR-02a consumes the existing reviewed export projection and explicit reviewed chord membership. It identifies exact major/minor/power pitch sets, preserves inversion evidence and recording-clock intervals, leaves gaps untouched, and binds results to a SHA-256 of the full projection. Guitar and bass candidate generation share this projection. It blocks untrusted, non-coextensive, articulated, overlapping, single-note or unsupported evidence rather than guessing. Inversions are retained but blocked at AR-01's root-position-only boundary.

This is a bounded subset of AR-02: automatic chord membership from structured source, multi-track harmonic reconciliation, inversion-aware generation, extended chords and calibrated confidence remain open. A projection digest is not an independent audio timing proof. The project adapter invokes the existing reviewed-source loader, not a new timing solver. Existing EOF chord template and capo parity records govern later export; no external implementation copied. No GUI or package claim.


## AR-02b ? automatic physical chord candidates (2026-12-12)

AR-02a merged #849 at 26ce87f206804ffea4f17c15fe4c0529d82eb951; nine CI checks and Codex review passed. AR-02b proposes complete coextensive same-source and recording-clock buckets on one six-string guitar track when tuning, string, fret and pitch agree. Explicit reviewed groups always take precedence. No source or review authority is written. Physical candidates are visibly distinct from reviewed membership and retain existing trust, articulation, overlap and inversion gates. GP importer retains separate beat notes but does not carry voice identity in this projection, so this is a candidate heuristic, not proof of voice membership; composed tracks, capo, missing tuning, conflicting strings and staggered events are excluded. No external code copied; existing EOF chord membership and capo parity matrix consulted. Multi-track harmony, inversion generation and calibrated confidence remain open.


## AR-02c ? cross-track harmonic evidence (2026-12-12)

AR-02b merged #850 at c56cc3ddb6ce3afb9e94aacf36774348941e746b; nine CI checks and Codex review passed. AR-02c compares a resolved primary guitar projection against distinct secondary guitar/bass projections of the same recording and score. It records bass events, onset pitch class and corroborating chord identities, flags conflicting chords, non-chord bass notes, inversions, overlapping or untrusted evidence and notes outside primary harmony. It binds the combined candidate revision to all projection contents and preserves original event boundaries; a 1 ns comparison tolerance covers numerical roundoff only. No unrelated pitches are pooled into inferred chords. Conservative scope: secondary melody and passing tones may block; silent tracks do not establish corroboration. This is snapshot-level analysis, not a live atomic multi-role loader or independent clock verification. Capo source pitch qualification and inversion-aware generation remain open. Existing EOF reviewed chord/capo parity remains the export reference; no upstream code copied.


AR-02c review hardening (#851): composed-source projections are blocked until note-origin independence can be demonstrated. Secondary chord interval comparisons use the same 1 ns numerical comparison tolerance as coverage checks; candidate event times remain unchanged. Material interval differences still block.

## AR-03a — guitar chord vocabulary, global capo and transition optimization (2026-12-12)

AR-03a adds `adaptive_guitar_vocabulary.build_vocabulary_draft`. It widens the explicit harmony qualities to dom7, maj7, min7, sus2 and sus4 (AR-01's builder still draws only on its own open triads, so those qualities still block there), and adds original standard-tuning open and partial shapes. Every shape is proved by test to sound exactly its quality's pitch classes at every capo 0-7, so the sounding key is preserved and no chord is invented. One global capo is chosen per arrangement by a deterministic least-effort path over the progression (fretted strings plus left-hand transition cost, a fixed penalty for using a capo, ties broken to the lowest capo and index path). A progression whose cheapest path still exceeds the transition limit is blocked as `DIFFICULT_PROGRESSION`; one with no shared capo is `NO_SHARED_OPEN_CHORD_CAPO`. Nothing is simplified, substituted or retuned silently.

Open in AR-03: barre and movable vocabulary (AR-06), timing-aware transition feasibility (AR-05), bass (AR-04), and consuming extended qualities from extraction (AR-02 currently produces major, minor and power only). Candidates remain review-required; no export, package or gameplay claim. No external code copied.


## AR-02d through AR-10 candidate batch (2026-12-12)

AR-02c #851 verified merged at caf4bb71f9d01be81b6092d244e3543627c7548d, exact repaired head c8d9ca33fc359e26bf902ff04dedd1dda4668f29 passed all nine CI checks and Codex review. The following ten separately committed candidate increments build on that merge. All remain review-required; this table is not evidence of complete roadmap acceptance.

| Slice | Implemented candidate scope | Remaining acceptance / limitations |
|---|---|---|
| AR-02d | Chord-tone inversion metadata, exact lowest guitar pitch or bass onset; cross-track bass onset drives candidate inversion | Existing RFO inversion restriction remains; unsupported voicing blocks |
| AR-02e | Atomic multi-role reviewed loader, recorded minimum import confidence and conservative 0.8 threshold | Threshold is policy, not calibrated probability; source capo pitch convention still blocked; composed-origin independence open |
| AR-03 | Exact low-position partial voicings, explicitly supplied dom7/maj7/min7/sus2/sus4, global capo and bounded transition search | Seventh-chord recognition not inferred; 24 candidates per chord/capo and heuristic playability; not a human fingering proof |
| AR-04 | Roots, root-fifth-octave and inversion-aware chord tones in selectable four-string tuning/region; bounded sequence search | Beat-aware integration uses separate module; advanced groove/technique and original bass feel not verified |
| AR-05 | Beat subdivisions from supplied TempoMap, preserve chord boundaries, syncopation and rests, grid digest | Caller must prove grid authority; straight subdivisions, no swing/accent or live promoted-grid adapter yet |
| AR-06 | Exact CAGED-derived major/minor fragments in one region; bass regional chord tones | Connected region changes, explicit CAGED4BASS progression and ergonomic fingering review remain |
| AR-07 | Exact monophonic lead pitch remap, distinct labelled chord-tone exercise | Complex articulations, polyphony, explicit shape-to-scale progression and beat-aware exercise pending |
| AR-08 | Alternating low/high fingerstyle pattern, chord-tone walking on supplied beat grid | No integrated melody, passing chromatic notes, swing, or real-song musicality verification |
| AR-09 | Verified private package copy and role inventory, sanitized evidence | No guitar/bass chart extraction to adaptive authority; no actual private commercial package exercised; rights and timeline acceptance unchanged |
| AR-10 | Song Workspace preview with style/source/region/capo and event comparison, no install/export | No audio audition, backing choices, difficulty ladder, real desktop interaction or distinct export IDs verified |

AR-11 validated XML/PSARC export and AR-12 independent real-song acceptance remain untouched. Current work is intentionally opt-in and does not write live game files or grant source/timing/export authority. Existing EOF parity remains the reference; no upstream code copied. Candidate optimizers use bounded heuristics and source times without re-solving alignment. Integrate with current promoted beat grid and perform unattended real-song/desktop tests before release.

## Integrated AR-03 vocabulary (2026-12-12)

Claude's #852 merged at 48e384b91f32b3be491ea8ab856d23eb2ca7ce3b. The batch uses its canonical Quality names and shared span validation, curated chord vocabulary and bounded transition solver; the generated partial search is an explicit expansion of that same solver. Inversions are filtered by the lowest sounding pitch in either vocabulary. Original #852 tests retained; AR-07 roundoff review finding corrected with a 1 ns comparison tolerance, not a new timing solve.

## Promoted beat-grid integration (2026-12-12)

#853 merged at 1b8f76f646d4a9480fb58d22d80b8cb3cfaa1ebf after nine successful exact-head checks and clean Codex review. The adaptive preview now reads the promoted AcceptedScoreTimingMap and reviewed export projection in one score transaction for Cowboy beat strum, Bass beat roots, Fingerstyle and Walking bass. No new meter, beat confidence, or audio alignment is invented: the subdivision helper consumes the actual reviewed score-beat times. Projection identity binds the full authority and note snapshot; every note interval is checked against the existing promoted transform. The synthetic four-second offset regression rejects a shifted projection even when score and recording hashes match; valid offbeat starts, tempo changes, and rests remain unchanged. Numerical boundary tolerance is 1 ns, never a beat snap. This is verification against current promoted authority, not independent audio-phase proof. Private real-song, meter-aware accents, multitrack preview and package acceptance remain open. No source or export authority is changed.

## AR-09b: native library chart intake (2026-12-12)

Owner clarification: existing approved timing is accurate; the historical For Whom the Bell Tolls issue is not a current blocker. Inherit the established recording clock without reopening alignment or requiring additional timing review. Focus on musical adaptation. #854 merged at 4cff643fb1614704ea31eae8086ee0155265865f. The separate charts bridge command and adaptive_library_charts reader convert lead, rhythm and bass from a verified private package copy. They retain native chart attacks, zero/absent sustain, chord templates, individual chord-note details, tuning, capo and ebeats; multi-level arrangements select each phrase's explicit maximum difficulty rather than the global highest level. Temporary extraction is removed; original game files are untouched. Ambiguous roles and unsafe archive/output paths fail rather than choosing silently. Inventory is candidate-only and not yet a direct harmony/preview or package input. The XML capo interpretation follows the existing audited exporter; real imported package and SNG bridge round-trip verification remains outstanding. Local Python tests use synthetic fixtures and a mocked bridge. Laptop has only .NET 8 SDK, so .NET 10 bridge compilation must be verified in normal CI. No new alignment or timing acceptance gate.

## AR-09c / AR-10: native library candidate preview

#855 merged at 759897e159f9082ce25e63416a8a883ab23371c7 after all nine CI checks (including Windows PSARC bridge) and clean Codex review. Local native chord snapshots now enter the shared harmony dispatcher directly. Eight guitar/bass styles tested from extracted-chart fixtures. Explicit chord attacks, sounding pitch and native beat times are retained. Zero/unknown sustain uses a disclosed generated short practice window ending at the next half-beat or earlier source attack. Positive sustain windows are clipped at intervening source attacks with a notice. Original single-note passages and unsupported/ambiguous chord attacks are explicitly omitted from this chord-only edition; no claim of full song coverage or melody transcription. UI can choose a local package or current project; library preview uses ephemeral private copies. No new timing authority or alignment, no export or playback. Actual library package and interactive UI remain unverified.

## AR-04b / AR-09d / AR-10b: bass transitions, native melody and audition

#856 merged at b6808f46418a7f81a6cf40ff32970dcd57db974d, all nine CI checks and clean Codex review. Claude's read-only bass review is addressed: retain best internal phrase per entry/exit pair and best partial sequence per exit rather than truncating at 32, exempt open strings from the fret-shift heuristic, distinguish unsupported inversion in root/fifth/octave. Default region 0-7 remains intentional for beginner use; 5-12 and wider selectable regions are available. Native monophonic lead and bass charts can now be remapped at exact sounding pitch and original attacks, using original bass tuning; positive sustain is retained and generated short practice durations disclosed. Polyphony and unsupported techniques are not silently discarded in exact modes. A bounded synthetic 15-second audition is available for the last generated candidate via a dedicated output stream using the existing preferred device, with Stop and close cancellation; not a realistic guitar amp or original backing mix. No original audio, approved timing or audio preferences changed. Actual package, desktop audio and complex/mixed song coverage, backing selection and export remain open.

## AR-09e / AR-10c / AR-11a: mixed riffs, original audio and private export

#857 merged at 0cf01a077b70b1382b1738969c7692241a21a143 after all nine CI checks and clean exact-head Codex review. Cowboy chords + riffs adapts supported chords and preserves monophonic single-note riffs at their native sounding pitches and attacks under one output capo; unsupported or overlapping riffs/chords block the mixed mode rather than silently dropping them. Native source grid and chart remain untouched. Current reviewed project previews can audition a mix with hash-verified normalized original audio at the same recording offset; this is not stem removal. The candidate XML adapter uses existing Rocksmith guitar/bass builders, verifies intervals/physical positions and non-overlap, emits separate variant titles/IDs and reuses the live-install write guard. Reviewed-project UI can save private XML or prepare self-contained DLC Builder inputs (original WAV, cover, preview WAV, .rs2dlc, XML and hashed receipt) with no canonical project modification. Package readiness remains false: actual packager registration, variant-specific integration with existing validation gates, private library audio decoding, modified backing selection, actual gameplay and real-song acceptance remain open. No new timing review is imposed.

## AR-11b / AR-12a: automated private package and read-back runner

#858's source-revision review finding is fixed at fe66451501d51a0f63ac8f553549e4a3ecce7064. The new build-adaptive-psarc CLI accepts one reviewed-project mode or --suite (Cowboy chords, CAGED rhythm, Bass roots, Bass chord tones), explicit output folder, locally pinned cdlc-pack.exe and optional Wwise/bridge paths. It reuses existing source arrangement validation, validates the generated XML structure, invokes the pinned packager in a fresh private variant directory, verifies PSARC header and existing content inspection, independently decodes the packaged SNG chart and compares notes/chords, physical positions, capo, tuning and beat grid with the staged XML. Asset/package hashes are checked before/after; no live install or canonical project writes. The suite runs all four modes and records a local per-mode result. PASS means package/read-back only, not gameplay or canonical registration; safe_for_manual_installation remains false. Mocked executable and decoder tests plus actual XML fixtures pass; this is not a real package test. Local SDK is .NET 8.0.428, while the current bridge requires .NET 10; cdlc-pack.exe/WwiseConsole.exe/decoder were not found on PATH or packager in checked tool directories. No automatic installation/download or tool-pin change. Native-library backing/export, modified backing stems and real package/gameplay acceptance remain open.

Example (PowerShell; use already-authorized paths and exact pinned hash):

    cdlc build-adaptive-psarc PROJECT --suite --source-role rhythm --output PRIVATE_OUTPUT --packager PACKAGER_EXE --packager-sha256 PINNED_SHA256 --bridge BRIDGE_DLL
