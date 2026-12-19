# ADR-012: MusicXML import uses the neutral symbolic-source contract

## Status

Accepted.

## Context

Milestone 8.5 needs notation interchange from tools that can export MusicXML. MusicXML can carry pitches, rhythm, tempo/time signatures, part identity, tablature string/fret data, and staff tuning, but documents may also contain repeats, navigation directives, grace-note semantics, and other constructs whose playback timing cannot be safely guessed.

## Decision

Implement a standard-library MusicXML adapter that supports `score-partwise` `.musicxml`/`.xml` documents and compressed `.mxl` containers. Convert imported events into the existing versioned `ImportedSource` model rather than introducing MusicXML-specific downstream state.

Automatic Bass-part selection must be conservative. Ambiguity requires an explicit part index. Exact import remains `symbolic_unverified` until later alignment/reconciliation against audio evidence.

Preserve tablature string/fret and staff tuning when explicitly encoded. Preserve selected technique/tie annotations. Repeat/navigation constructs are not expanded in this phase; the importer emits warnings so playback order can be resolved by the alignment stage. Grace notes without explicit playback duration are not assigned fabricated durations.

MusicXML documents with no explicit tempo use a clearly warned temporary 120 BPM source-time assumption solely so events can enter the neutral seconds-based contract; audio alignment is responsible for correcting that assumption.

## Consequences

MusicXML becomes the third symbolic input path after MIDI and Guitar Pro while sharing the same downstream alignment/reconciliation architecture. No new runtime dependency is required. More sophisticated repeat expansion and MusicXML edge cases remain isolated from Rocksmith export logic.

## Amendment (2026-12-19, #884 UAT-014): notation and tablature staves

A part that carries both a notation staff and a tablature staff lists every note twice in the XML. The importer reads the `<staff>` of each note and, when some staff of the part carries string/fret data, drops a note on a staff with none only if a tablature-staff note has the exact same start, duration and pitch. Techniques found only on the dropped copy (for example a staccato) are merged into its tablature twin. Notes with no tablature twin are kept, parts without any tablature staff are untouched, and the import warns with the number of dropped notes.

Limits: two intentionally doubled unison notes across staves of a tablature part would be merged, and the cause was inferred from the data pattern of the owner's real-song project (every Bass event present twice, half with string/fret) because the original MusicXML was not retained; it must be confirmed on the next real import of that song.

## Amendment (2026-12-19, #884 UAT-013): bar numbers

The importer now records a time-signature event at the start of every measure, carrying forward the last stated meter, instead of only where a score restates its meter. A score that says 4/4 once at the top used to yield a single signature event, which the bar map showed as one bar for the whole song; the Guitar Pro importer already recorded every measure header. Each imported note also carries its 1-based measure number (measure order in the file) and its beat within the measure, counted in the written beat unit (the denominator), so 6/8 counts eighths. Empty measures that do not advance time add no event.

Limits: measure numbers are file order, so a pickup measure is bar 1 rather than 0; repeats and endings are not expanded, so bars follow the written order; a measure whose meter is a complex or interchangeable signature keeps the previous meter and the existing warning.
