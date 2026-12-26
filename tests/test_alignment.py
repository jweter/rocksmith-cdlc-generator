from pathlib import Path

import pytest

from rocksmith_cdlc_generator.alignment import align_source_to_tempo_map, map_source_time
from rocksmith_cdlc_generator.beats import BeatEvent, TempoMap
from rocksmith_cdlc_generator.source_import import (
    ImportedSource,
    SourceNoteEvent,
    SourceProvenance,
    SourceTempoEvent,
    SourceTrack,
)


def _source() -> ImportedSource:
    return ImportedSource(
        provenance=SourceProvenance(
            source_type="midi",
            source_filename="bass.mid",
            source_sha256="a" * 64,
            importer="test",
            importer_version="1",
        ),
        tempo_events=[SourceTempoEvent(tick=0, time_seconds=0.0, bpm=120.0)],
        tracks=[
            SourceTrack(
                source_track_index=2,
                name="Bass",
                instrument="bass",
                notes=[
                    SourceNoteEvent(
                        start_seconds=i * 0.5,
                        duration_seconds=0.25,
                        midi=40,
                        import_confidence=1.0,
                    )
                    for i in range(24)
                ],
            )
        ],
    )


def _tempo_map(offset: float = 1.25, drift: float = 0.0) -> TempoMap:
    beats = []
    time = offset
    for i in range(24):
        beats.append(
            BeatEvent(
                time=time,
                beat=i % 4 + 1,
                measure=i // 4 + 1,
                bpm=120.0,
                confidence=0.95,
                is_downbeat=i % 4 == 0,
            )
        )
        time += 0.5 + drift * i
    return TempoMap(engine="synthetic", beats=beats)


def test_alignment_recovers_global_offset_and_is_monotonic() -> None:
    report = align_source_to_tempo_map(
        _source(),
        _tempo_map(),
        source_path=Path("bass.json"),
        track_index=2,
        audio_beat_index=0,
        anchor_stride_beats=4,
    )
    assert report.global_offset_seconds == pytest.approx(1.25)
    assert report.median_abs_residual_seconds == pytest.approx(0.0, abs=1e-9)
    mapped = [map_source_time(report, value) for value in (0.0, 1.0, 2.0, 4.0)]
    assert mapped == sorted(mapped)
    assert mapped[2] == pytest.approx(3.25)


def test_piecewise_anchors_follow_live_tempo_drift() -> None:
    report = align_source_to_tempo_map(
        _source(),
        _tempo_map(drift=0.0015),
        source_path=Path("bass.json"),
        track_index=2,
        audio_beat_index=0,
        anchor_stride_beats=4,
    )
    assert len(report.anchors) > 2
    assert report.max_abs_residual_seconds < 0.02
    assert report.confidence > 0.70


def test_automatic_start_search_can_skip_intro_beats() -> None:
    tempo = _tempo_map()
    intro = [
        BeatEvent(time=0.10 + i * 0.65, beat=i % 4 + 1, measure=1, bpm=92.3, confidence=0.8)
        for i in range(4)
    ]
    shifted = []
    base = intro[-1].time + 0.65
    for i, beat in enumerate(tempo.beats):
        shifted.append(beat.model_copy(update={"time": base + i * 0.5, "measure": i // 4 + 2}))
    report = align_source_to_tempo_map(
        _source(),
        TempoMap(engine="synthetic", beats=intro + shifted),
        source_path=Path("bass.json"),
        track_index=2,
        anchor_stride_beats=4,
    )
    assert report.audio_beat_start_index == 4
    assert report.global_offset_seconds == pytest.approx(base)


def test_explicit_imported_beat_grid_overrides_synthetic_tempo_derivation() -> None:
    source = _source().model_copy(
        update={
            "tempo_events": [SourceTempoEvent(tick=0, time_seconds=0.0, bpm=60.0)],
            "beat_times_seconds": [0.20, 0.72, 1.25, 1.77, 2.31],
        }
    )
    offset = 1.10
    audio = TempoMap(
        engine="synthetic",
        beats=[
            BeatEvent(
                time=time + offset,
                beat=index % 4 + 1,
                measure=index // 4 + 1,
                bpm=120.0,
                confidence=0.95,
                is_downbeat=index % 4 == 0,
            )
            for index, time in enumerate(source.beat_times_seconds)
        ],
    )
    report = align_source_to_tempo_map(
        source,
        audio,
        source_path=Path("psarc.json"),
        track_index=2,
        audio_beat_index=0,
        anchor_stride_beats=2,
    )
    assert report.global_offset_seconds == pytest.approx(offset)
    assert report.max_abs_residual_seconds < 1e-9


def test_locally_corrupt_region_warns_even_when_global_median_is_clean() -> None:
    # Mirrors EOF's src/beat.c eof_detect_tempo_map_corruption: corruption is checked
    # per beat/segment, not only in aggregate. Here beats 9-11 (inside the [8, 12]
    # piecewise-linear region) are pushed 0.3s late while every anchor point (0, 4, 8,
    # 12, 16, 20, 23) and every other beat stays exact, so the corpus-wide median and
    # RMS residual stay ~0 (only 3 of 24 points are off) even though that one region is
    # badly misaligned.
    base = _tempo_map()
    bumped_beats = [
        beat.model_copy(update={"time": beat.time + 0.3}) if index in (9, 10, 11) else beat
        for index, beat in enumerate(base.beats)
    ]
    tempo_map = TempoMap(engine="synthetic", beats=bumped_beats)

    report = align_source_to_tempo_map(
        _source(),
        tempo_map,
        source_path=Path("bass.json"),
        track_index=2,
        audio_beat_index=0,
        anchor_stride_beats=4,
    )

    assert report.median_abs_residual_seconds < 0.01
    assert not any("exceeds 80 ms" in warning for warning in report.warnings)

    bad_region = next(
        region for region in report.regions if region.source_start_seconds == pytest.approx(4.0)
    )
    assert bad_region.rms_residual_seconds > 0.08
    assert any(
        "locally inconsistent" in warning and "4.000s and 6.000s" in warning
        for warning in report.warnings
    )


def test_rejects_bad_explicit_audio_beat_index() -> None:
    with pytest.raises(ValueError, match="outside"):
        align_source_to_tempo_map(
            _source(),
            _tempo_map(),
            source_path=Path("bass.json"),
            track_index=2,
            audio_beat_index=999,
        )


def test_periodic_beat_grid_cannot_claim_verified_absolute_phase() -> None:
    # A perfect 120-BPM clock has the same beat intervals after every
    # measure-spaced offset; its residual error alone cannot distinguish
    # the true initial beat from a two-bar-late alternative.
    report = align_source_to_tempo_map(
        _source(), _tempo_map(), source_path=Path("bass.json"),
        track_index=2, anchor_stride_beats=4,
    )
    assert report.audio_beat_start_index == 0
    assert report.phase_ambiguous is True
    assert report.equivalent_phase_candidates >= 2
    assert report.confidence < .70
    assert all(region.confidence < .70 for region in report.regions)
    assert any("REPEATED_PHASE_AMBIGUITY" in warning for warning in report.warnings)


def test_explicit_beat_phase_may_retain_high_timing_confidence() -> None:
    report = align_source_to_tempo_map(
        _source(), _tempo_map(), source_path=Path("bass.json"),
        track_index=2, audio_beat_index=0, anchor_stride_beats=4,
    )
    assert report.phase_ambiguous is False
    assert report.equivalent_phase_candidates == 1
    assert report.confidence > .70
    assert all(region.confidence > .70 for region in report.regions)


def test_stale_or_forged_periodic_phase_cannot_inflate_trust_on_reload() -> None:
    from rocksmith_cdlc_generator.alignment import AlignmentReport

    report = align_source_to_tempo_map(
        _source(), _tempo_map(), source_path=Path("bass.json"),
        track_index=2, anchor_stride_beats=4,
    )
    assert report.phase_ambiguous
    tampered = report.model_dump(mode="json")
    tampered["confidence"] = .96
    with pytest.raises(ValueError, match="ambiguous phase cannot contain high-confidence"):
        AlignmentReport.model_validate(tampered)
    tampered = report.model_dump(mode="json")
    tampered["equivalent_phase_candidates"] = 1
    with pytest.raises(ValueError, match="phase ambiguity flag"):
        AlignmentReport.model_validate(tampered)


def _long_source(beats: int, step: float = 0.5) -> ImportedSource:
    return _source().model_copy(
        update={
            "tracks": [
                _source().tracks[0].model_copy(
                    update={
                        "notes": [
                            SourceNoteEvent(
                                start_seconds=i * step,
                                duration_seconds=step / 2,
                                midi=40,
                                import_confidence=1.0,
                            )
                            for i in range(beats)
                        ]
                    }
                )
            ]
        }
    )


def test_beat_tracker_jitter_cannot_pick_a_late_start_beat() -> None:
    # Regression for the 13.9 s shift: a 120 BPM score against a ~161 BPM recording
    # whose beat tracker jitters. The window at beat 32 happens to be the cleanest, so
    # picking the lowest score moved every instrument 32 beats (8 bars) late, although
    # the score only fits the recording from the start. Jitter-sized score differences
    # must not decide; the start that keeps the most of the score inside the recording
    # does, and the result stays flagged ambiguous.
    interval = 0.3715
    times = []
    t = 0.6
    for i in range(408):
        times.append(t)
        wobble = 0.0 if 32 <= i <= 50 else 0.004 * (1 if i % 2 else -1) * interval
        t += interval + wobble
    beats = [
        BeatEvent(time=x, beat=i % 4 + 1, measure=i // 4 + 1, bpm=161.5, confidence=0.1,
                  is_downbeat=i % 4 == 0)
        for i, x in enumerate(times)
    ]
    report = align_source_to_tempo_map(
        _long_source(417), TempoMap(engine="synthetic", beats=beats),
        source_path=Path("bass.json"), track_index=2, anchor_stride_beats=8,
    )
    assert report.audio_beat_start_index == 0
    warning = next(w for w in report.warnings if "REPEATED_PHASE_AMBIGUITY" in w)
    assert "Selected beat index 0 at 0.600 s" in warning
    assert "latest candidate is 0.000 s" not in warning
    assert " s later." in warning
    assert report.phase_ambiguous is True
    assert any("REPEATED_PHASE_AMBIGUITY" in w for w in report.warnings)


def test_a_clearly_different_intro_still_wins_over_the_coverage_tie_break() -> None:
    # A real intro at a different tempo is distinguished by far more than the jitter
    # band, so the coverage preference must not override it (the existing intro test
    # relies on the same property).
    intro = [
        BeatEvent(time=0.10 + i * 0.65, beat=i % 4 + 1, measure=1, bpm=92.3, confidence=0.8)
        for i in range(4)
    ]
    base = intro[-1].time + 0.65
    body = [
        BeatEvent(time=base + i * 0.5, beat=i % 4 + 1, measure=i // 4 + 2, bpm=120.0, confidence=0.8)
        for i in range(40)
    ]
    report = align_source_to_tempo_map(
        _source(), TempoMap(engine="synthetic", beats=intro + body),
        source_path=Path("bass.json"), track_index=2, anchor_stride_beats=4,
    )
    assert report.audio_beat_start_index == 4


def test_reports_from_the_jitter_selected_start_method_are_no_longer_current() -> None:
    report = align_source_to_tempo_map(
        _source(), _tempo_map(), source_path=Path("bass.json"), track_index=2,
        anchor_stride_beats=4,
    )
    payload = report.model_dump(mode="json")
    payload["method"] = "beat-grid-piecewise-linear-v7"
    with pytest.raises(ValueError):
        type(report).model_validate(payload)

def test_phase_count_uses_minimum_not_selected_start(monkeypatch):
    from rocksmith_cdlc_generator import alignment as a

    band = a.PHASE_EQUIVALENCE_BAND
    scores = [0.75 * band, 0.0, 1.5 * band]
    monkeypatch.setattr(a, "_window_score", lambda src, times, start: scores[start])
    beats = [
        BeatEvent(time=i * 0.5, beat=i % 4 + 1, measure=i // 4 + 1,
                  bpm=120, confidence=1.0, is_downbeat=i % 4 == 0)
        for i in range(7)
    ]
    # Five source beats fit at exactly three full-window starts in seven audio beats.
    start, warnings, count = a._choose_audio_start(
        [i * 0.5 for i in range(5)], TempoMap(engine="synthetic", beats=beats)
    )
    assert start == 0
    assert warnings
    assert count == 2


def test_dense_anchor_lookup_does_not_scan_per_note() -> None:
    import pytest

    from rocksmith_cdlc_generator.alignment import AlignmentAnchor, _interpolate

    class IndexedAnchors(list[AlignmentAnchor]):
        def __iter__(self):
            raise AssertionError("full anchor scan per note")

    anchors = IndexedAnchors(
        AlignmentAnchor(
            source_time_seconds=i + 13.9, audio_time_seconds=i * 1.01,
            source_beat_index=i, audio_beat_index=i, confidence=1.0,
        )
        for i in range(1024)
    )
    for position in (0, 0.25, 511, 511.75, 1023, 1024):
        assert _interpolate(anchors, position + 13.9) == pytest.approx(position * 1.01)


def test_short_matching_tail_cannot_displace_recording_origin() -> None:
    from types import SimpleNamespace

    from rocksmith_cdlc_generator.alignment import _choose_audio_start

    source = [i * 0.4 for i in range(17)]
    times = [i * 0.45 for i in range(13)]
    times.extend(5.4 + i * 0.4 for i in range(1, 5))
    grid = SimpleNamespace(beats=[SimpleNamespace(time=t) for t in times])
    assert _choose_audio_start(source, grid)[0] == 0


def test_full_window_limit_reports_unverified_origin_without_inventing_ties() -> None:
    from types import SimpleNamespace

    from rocksmith_cdlc_generator.alignment import _choose_audio_start

    source = [i * 0.5 for i in range(17)]
    grid = SimpleNamespace(beats=[SimpleNamespace(time=t) for t in source])
    start, warnings, count = _choose_audio_start(source, grid)
    assert (start, count) == (0, 1)
    assert any(w.startswith("SINGLE_PHASE_CANDIDATE:") for w in warnings)
    grid.beats.append(SimpleNamespace(time=8.5))
    start, warnings, count = _choose_audio_start(source, grid)
    assert (start, count) == (0, 2)
    assert not any(w.startswith("SINGLE_PHASE_CANDIDATE:") for w in warnings)
    assert any(w.startswith("REPEATED_PHASE_AMBIGUITY:") for w in warnings)


def test_forced_origin_requires_explicit_confirmation_for_high_confidence() -> None:
    grid = _tempo_map()
    grid.beats = grid.beats[:8]
    auto = align_source_to_tempo_map(_source(), grid, source_path=Path("bass.json"), track_index=2)
    assert not auto.phase_ambiguous
    assert auto.confidence <= 0.59
    assert all(region.confidence <= 0.59 for region in auto.regions)
    explicit = align_source_to_tempo_map(
        _source(), grid, source_path=Path("bass.json"), track_index=2, audio_beat_index=0
    )
    assert explicit.confidence > 0.70


def test_phase_confidence_independent_of_warning_text(monkeypatch) -> None:
    import rocksmith_cdlc_generator.alignment as alignment

    choose = alignment._choose_audio_start

    def translated(source, tempo):
        start, _, count = choose(source, tempo)
        return start, ["Translated diagnostic"], count

    monkeypatch.setattr(alignment, "_choose_audio_start", translated)
    grid = _tempo_map()
    grid.beats = grid.beats[:8]
    result = align_source_to_tempo_map(_source(), grid, source_path=Path("lead.json"), track_index=2)
    assert result.confidence <= 0.59
    assert all(region.confidence <= 0.59 for region in result.regions)
