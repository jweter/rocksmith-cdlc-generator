from __future__ import annotations

from pathlib import Path

from .guitarpro_import import import_guitarpro
from .hashing import sha256_file
from .models import ProjectManifest, ScoreCandidateRef
from .musicxml_import import import_musicxml

_GP_SUFFIXES = {".gp3", ".gp4", ".gp5"}
_XML_SUFFIXES = {".musicxml", ".xml", ".mxl"}


class DuplicateScoreCandidateError(ValueError):
    """Raised when a source file with an already-registered sha256 is registered again."""


def register_score_candidate(
    project_dir: Path,
    source_path: Path,
    *,
    instrument: str = "bass",
    track_index: int | None = None,
) -> ScoreCandidateRef:
    """Register one structured score as an independent immutable candidate.

    Purely additive bookkeeping (docs/multi-source-score-reconciliation.md, step 1):
    no ranking/comparison/consensus, and it never touches the authoritative
    source/arrangement fields or the sources/imported outputs used by authoring.
    """
    project_dir = project_dir.resolve()
    if not (project_dir / "project.json").is_file():
        raise FileNotFoundError(f"Project manifest not found: {project_dir / 'project.json'}")
    source_path = source_path.resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"Score candidate not found: {source_path}")

    suffix = source_path.suffix.lower()
    if suffix not in _GP_SUFFIXES | _XML_SUFFIXES:
        raise ValueError("Score candidates must be .gp3/.gp4/.gp5 or .musicxml/.xml/.mxl")

    manifest = ProjectManifest.load(project_dir)
    digest = sha256_file(source_path)
    for existing in manifest.score_candidates:
        if existing.sha256 == digest:
            raise DuplicateScoreCandidateError(
                f"Score already registered as candidate {existing.candidate_id}"
            )

    if suffix in _GP_SUFFIXES:
        imported = import_guitarpro(source_path, track_index=track_index, instrument=instrument)  # type: ignore[arg-type]
    else:
        imported = import_musicxml(source_path, part_index=track_index, instrument=instrument)  # type: ignore[arg-type]

    candidate_id = f"cand-{digest[:12]}"
    destination = project_dir / "sources" / "candidates" / f"{candidate_id}.json"
    imported.write_json(destination)

    ref = ScoreCandidateRef(
        candidate_id=candidate_id,
        source_path=str(source_path),
        source_filename=source_path.name,
        sha256=digest,
        importer_id=imported.provenance.importer,
        importer_version=imported.provenance.importer_version,
        instrument=instrument,  # type: ignore[arg-type]
        normalized_path=str(destination.relative_to(project_dir)),
    )
    manifest.score_candidates.append(ref)
    manifest.save(project_dir)
    return ref
