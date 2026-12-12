"""Local-only, non-destructive Rocksmith package intake for learning editions."""
from __future__ import annotations

from pathlib import Path
from tempfile import mkdtemp
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .local_psarc_workspace import copy_psarc_for_inspection, sha256_file
from .psarc_inspection import inspect_psarc_content


class AdaptiveLibraryCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)
    source_sha256: str
    private_copy: Path
    available_roles: tuple[Literal["lead","rhythm","bass"],...]
    review_required: Literal[True] = True
    harmony_ready: Literal[False] = False


def inspect_library_candidate(source: Path, *, workspace_root: Path,
                              rocksmith_root: Path,
                              bridge_path: Path | None=None) -> AdaptiveLibraryCandidate:
    """Inspect a fresh verified private copy; never import into the live game.

    The package inventory is not chart, rights, harmony or timing authority.
    Paths and copies stay local. No archive extraction or package writing.
    """
    source=source.expanduser().resolve()
    workspace=workspace_root.expanduser().resolve()
    live=rocksmith_root.expanduser().resolve()
    if workspace==live or workspace.is_relative_to(live) or live.is_relative_to(workspace):
        raise ValueError("private workspace and live installation must not overlap")
    if not live.is_dir() or not source.is_file() or not source.is_relative_to(live):
        raise ValueError("source must be inside the configured local installation")
    if source.suffix.casefold()!=".psarc":
        raise ValueError("source must be a PSARC package")
    workspace.mkdir(parents=True,exist_ok=True)
    # Fresh directory avoids reusing attacker-controlled preexisting copy paths.
    staging=Path(mkdtemp(prefix="adaptive-intake-",dir=workspace)).resolve()
    if not staging.is_relative_to(workspace) or staging.is_relative_to(live):
        raise ValueError("private staging escaped workspace")
    verified=copy_psarc_for_inspection(source,workspace_root=staging,rocksmith_root=live)
    private=verified.copy.resolve()
    if not private.is_relative_to(staging) or private.is_relative_to(live):
        raise ValueError("verified copy escaped private staging")
    if not verified.verified or sha256_file(private)!=verified.source_sha256:
        raise ValueError("private copy verification failed")
    inspection=inspect_psarc_content(private,bridge_path=bridge_path)
    if sha256_file(private)!=verified.source_sha256 or sha256_file(source)!=verified.source_sha256:
        raise ValueError("source or private copy changed during inspection")
    roles=tuple(role for role,entries in (
        ("lead",inspection.lead_sng),("rhythm",inspection.rhythm_sng),("bass",inspection.bass_sng))
        if entries)
    return AdaptiveLibraryCandidate(source_sha256=verified.source_sha256,
                                    private_copy=private,available_roles=roles)


def library_candidate_evidence(candidate: AdaptiveLibraryCandidate) -> dict:
    """Sanitized metadata only; never publish filenames or package contents."""
    return {"source_sha256":candidate.source_sha256,
            "available_roles":list(candidate.available_roles),
            "review_required":True,"harmony_ready":False}