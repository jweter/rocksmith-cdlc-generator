"""Local unfinished project form state, separate from project manifests."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

_FIELDS = ("artist", "title", "audio", "score", "root")


def load_draft(path: Path) -> dict[str, str]:
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {key: values[key] for key in _FIELDS if isinstance(values.get(key), str)}


def save_draft(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {key: values[key] for key in _FIELDS if isinstance(values.get(key), str)}
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def clear_draft(path: Path) -> None:
    path.unlink(missing_ok=True)
