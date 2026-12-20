from __future__ import annotations

from pathlib import Path

import pytest

from rocksmith_cdlc_generator.models import AudioMetadata, ProjectManifest
from rocksmith_cdlc_generator.multi_source_registration import (
    DuplicateScoreCandidateError,
    register_score_candidate,
)
from rocksmith_cdlc_generator.source_import import ImportedSource

from .test_musicxml_import import BASS_XML


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    project.mkdir()
    ProjectManifest(
        project_name="p",
        title="t",
        source_original_path="a.wav",
        source_project_path="source/a.wav",
        source_sha256="0" * 64,
        source_metadata=AudioMetadata(duration_seconds=1.0, sample_rate_hz=44100, channels=2),
    ).save(project)
    return project


def test_manifest_defaults_to_no_candidates(tmp_path: Path) -> None:
    assert ProjectManifest.load(_project(tmp_path)).score_candidates == []


def test_register_two_independent_candidates(tmp_path: Path) -> None:
    project = _project(tmp_path)
    a = tmp_path / "a.musicxml"
    b = tmp_path / "b.musicxml"
    a.write_text(BASS_XML, encoding="utf-8")
    b.write_text(BASS_XML.replace('tempo="60"', 'tempo="90"'), encoding="utf-8")

    ref_a = register_score_candidate(project, a)
    ref_b = register_score_candidate(project, b)

    manifest = ProjectManifest.load(project)
    assert [c.candidate_id for c in manifest.score_candidates] == [ref_a.candidate_id, ref_b.candidate_id]
    assert ref_a.candidate_id != ref_b.candidate_id
    for ref in manifest.score_candidates:
        stored = ImportedSource.model_validate_json((project / ref.normalized_path).read_text(encoding="utf-8"))
        assert stored.provenance.source_sha256 == ref.sha256
    # authoritative imports are untouched
    assert not (project / "sources" / "imported").exists()


def test_duplicate_hash_is_rejected(tmp_path: Path) -> None:
    project = _project(tmp_path)
    a = tmp_path / "a.musicxml"
    copy = tmp_path / "copy.musicxml"
    a.write_text(BASS_XML, encoding="utf-8")
    copy.write_text(BASS_XML, encoding="utf-8")
    register_score_candidate(project, a)
    with pytest.raises(DuplicateScoreCandidateError):
        register_score_candidate(project, copy)
    assert len(ProjectManifest.load(project).score_candidates) == 1


def test_unsupported_suffix_and_missing_project(tmp_path: Path) -> None:
    project = _project(tmp_path)
    txt = tmp_path / "tab.txt"
    txt.write_text("e|---", encoding="utf-8")
    with pytest.raises(ValueError):
        register_score_candidate(project, txt)
    with pytest.raises(FileNotFoundError):
        register_score_candidate(tmp_path / "nope", txt)
