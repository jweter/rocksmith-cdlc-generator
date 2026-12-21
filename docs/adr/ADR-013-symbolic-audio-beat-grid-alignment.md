# ADR-013: Symbolic-to-audio beat-grid alignment

## Status

Accepted

## Context

Imported MIDI, Guitar Pro, and MusicXML sources describe musical time, but their timestamps usually do not match the exact recording used for Rocksmith authoring. A fixed offset is insufficient for live tempo drift or imperfect source tempo maps. Unconstrained dynamic time warping could reorder events or hide a bad symbolic source.

## Decision

Align imported symbolic time to `analysis/tempo_map.json` using a monotonic piecewise-linear beat mapping.

The first implementation:
- derives a symbolic beat grid from imported tempo events;
- estimates a plausible audio start beat from local beat-interval similarity unless explicitly overridden;
- pairs symbolic and analyzed audio beats in order;
- places warp anchors at a configurable beat stride;
- interpolates monotonically between anchors;
- records global offset, residual statistics, per-region confidence, and warnings in `analysis/alignment.json`;
- exposes low-confidence alignment rather than silently promoting symbolic notes to verified status.

The alignment layer does not change source notes and does not mark them `symbolic_verified`. Verification belongs to the later reconciliation stage where pitch/onset evidence can also be considered.

## Consequences

This approach handles recording offsets and gradual tempo drift while preserving event order. It is deterministic, lightweight, and testable without a GPU. It cannot yet resolve complex repeat/navigation playback order or missing/extra measures automatically; those conditions remain warnings/manual alignment concerns until a later structural alignment pass is added.

## Amendment (2026-12-19, #884 UAT-010): beat grid reaches the end of the recording

A beat tracker can stop before the music does (148.97 s of a 153.90 s recording on the owner real-song test). After tracking, `beat_grid_tail.extend_to_audio_end` appends beats at the median of the last 16 detected intervals, through the last 50 ms window whose peak is above about -50 dBFS, at most 30 s past the last detected beat. At least four detected beats are required, with the last three intervals within 3% of the recent median and a median interval of 0.15–2 seconds. The audio transport plays only the supplied grid or reviewed anchors; it never appends hidden playback-only clicks. Existing short grids require a fresh tempo analysis before they can expose inferred tail beats. Each appended beat has `inferred=true` and confidence 0, detected beats are never moved or removed, and a silent or faded tail gets no beats. The beat-grid review excludes inferred beats from its statistics and reports their count with a warning. Limits: the tail assumes the recent tempo holds (a final ritardando or tempo change is not modelled), 16-bit PCM only, and inferred beats are timing aids, not independent phase evidence.
