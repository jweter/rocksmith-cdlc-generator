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

## AR-04a — bass chord-tone sequences with position optimization (2026-12-12)

AR-04a adds `adaptive_bass_sequence.build_bass_sequence_draft`. Notes come only from the span's own chord tones: root, root-fifth-octave, or arpeggio with the chord's own third (power chords block rather than invent a third). A deterministic global least-hand-movement search chooses the octave and string/fret of every note across all chord changes, inside the tuning's real range (E, Drop D, Eb and D standard, `max_fret` 0-24, default 12); each position is checked against the tuning before it is emitted. A slash-bass inversion is preserved with the roots-only pattern and blocked for other patterns or for a non-chord tone. Span boundaries are exact and notes are evenly spaced within a span; a beat-aware groove is AR-05 and walking bass is AR-08. Review-required output only; no export, package or gameplay claim. No external code copied.
