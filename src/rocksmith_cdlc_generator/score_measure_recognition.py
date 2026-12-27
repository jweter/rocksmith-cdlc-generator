from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
import re
import threading
import time
from typing import Callable, Literal, TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .hashing import sha256_file
from .private_score_bundle import verify_private_score_bundle
from .printed_notation_import import (
    PrintedNotationEvent,
    PrintedNotationFixture,
    PrintedNotationPage,
    PrintedNotationRestEvent,
    PrintedNotationTimeSignature,
)
from .score_measure_segmentation import (
    DetectedScoreMeasure,
    ScoreMeasureSegmentation,
    segment_score_measures,
)


VISION_RECOGNIZER_ID = "ollama-local-printed-score-candidate-recognizer"
VISION_RECOGNIZER_VERSION = "2"
PRIVATE_RECOGNITION_RELATIVE_PATH = Path("derived") / "printed-score" / "recognition"


class ScoreMeasureRecognitionError(RuntimeError):
    pass


class ScoreMeasureRecognitionCancelled(ScoreMeasureRecognitionError):
    """The user cancelled before candidate publication."""


class RecognitionCancellation:
    """One recognition pass; cancel only before its final candidate save begins.

    The existing blocking transport is allowed to return or time out. A lock
    defines the publication boundary so an accepted cancellation never races
    with the final candidate write.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requested = False
        self._saving = False

    def request(self) -> bool:
        with self._lock:
            if self._saving:
                return False
            self._requested = True
            return True

    @property
    def requested(self) -> bool:
        with self._lock:
            return self._requested

    def check(self) -> None:
        if self.requested:
            raise ScoreMeasureRecognitionCancelled("Printed-score recognition cancelled; no new candidate was saved.")

    def begin_save(self) -> None:
        with self._lock:
            if self._requested:
                raise ScoreMeasureRecognitionCancelled(
                    "Printed-score recognition cancelled; no new candidate was saved."
                )
            self._saving = True


def _check_cancellation(cancellation: RecognitionCancellation | None) -> None:
    if cancellation is not None:
        cancellation.check()


class SchemaValidationError(ScoreMeasureRecognitionError):
    """A structured response failed pydantic validation with an actionable per-field defect."""

    def __init__(self, message: str, *, detail: str, errors: tuple[dict, ...] = ()) -> None:
        super().__init__(message)
        self.detail = detail
        self.errors = errors


class VisionCandidateEvent(BaseModel):
    """Untrusted reconciled model proposal for one printed musical event."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["note", "rest"]
    beat: float = Field(ge=1)
    duration_beats: float = Field(gt=0)
    string: int | None = Field(default=None, ge=0)
    fret: int | None = Field(default=None, ge=0)
    notated_midi: int | None = Field(default=None, ge=0, le=127)
    techniques: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity: str | None = None

    @model_validator(mode="after")
    def note_and_rest_fields_are_consistent(self) -> "VisionCandidateEvent":
        if self.kind == "note":
            if self.string is None or self.fret is None:
                raise ValueError("note candidate requires string and fret")
        else:
            if self.string is not None or self.fret is not None:
                raise ValueError("rest candidate must not carry string/fret")
            if self.techniques:
                raise ValueError("rest candidate must not carry note techniques")
        return self


class VisionMeasureResponse(BaseModel):
    """Reconciled TAB + notation response consumed by the existing review UI."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    events: list[VisionCandidateEvent]
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity_notes: list[str] = Field(default_factory=list)


class VisionTabToken(BaseModel):
    """One fret token read only from the TAB band."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    string: int = Field(ge=0)
    fret: int = Field(ge=0)
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity: str | None = None


class VisionTabMeasureResponse(BaseModel):
    """TAB-only extraction pass; intentionally contains no rhythm inference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    notes: list[VisionTabToken]
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity_notes: list[str] = Field(default_factory=list)


class VisionRhythmEvent(BaseModel):
    """Standard-notation-only event; string/fret are intentionally absent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["note", "rest"]
    x: float = Field(ge=0.0, le=1.0)
    beat: float = Field(ge=1)
    duration_beats: float = Field(gt=0)
    notated_midi: int | None = Field(default=None, ge=0, le=127)
    techniques: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity: str | None = None

    @model_validator(mode="after")
    def rest_fields_are_consistent(self) -> "VisionRhythmEvent":
        if self.kind == "rest":
            if self.notated_midi is not None:
                raise ValueError("rhythm rest must not carry notated_midi")
            if self.techniques:
                raise ValueError("rhythm rest must not carry techniques")
        return self


class VisionRhythmMeasureResponse(BaseModel):
    """Notation-only extraction pass; intentionally contains no TAB inference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    events: list[VisionRhythmEvent]
    confidence: float = Field(ge=0.0, le=1.0)
    ambiguity_notes: list[str] = Field(default_factory=list)


class RecognizedMeasureCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    measure_index: int = Field(ge=0)
    system_index: int = Field(ge=0)
    region: tuple[int, int, int, int]
    geometry_confidence: float = Field(ge=0.0, le=1.0)
    geometry_review_required: bool
    response: VisionMeasureResponse
    deterministic_warnings: list[str] = Field(default_factory=list)
    review_required: bool = True


class PrintedScoreRecognitionCandidateSet(BaseModel):
    """Private, untrusted recognition result bound to exact page/derivative identity."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    recognizer_id: Literal["ollama-local-printed-score-candidate-recognizer"] = VISION_RECOGNIZER_ID
    recognizer_version: str = VISION_RECOGNIZER_VERSION
    model: str
    bundle_id: str
    printed_page: int = Field(ge=1)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    derivative_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    derivative_relative_path: str
    tuning_midi: list[int]
    time_signature_numerator: int = Field(ge=1)
    time_signature_denominator: int = Field(ge=1)
    measures: list[RecognizedMeasureCandidate]
    warnings: list[str] = Field(default_factory=list)

    def write_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return path


JsonTransport = Callable[[str, dict, float], dict]
RecognitionProgress = Callable[[str], None]
ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
_JSON_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.IGNORECASE | re.DOTALL)


def _emit_progress(progress: RecognitionProgress | None, message: str) -> None:
    if progress is not None:
        progress(message)


def _local_ollama_url(base_url: str) -> str:
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"}:
        raise ScoreMeasureRecognitionError("Ollama base URL must use http or https")
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ScoreMeasureRecognitionError(
            "Printed score image recognition is local-only; refusing to send a private score "
            f"crop to non-loopback host {parsed.hostname!r}."
        )
    return base_url.rstrip("/") + "/api/chat"


def _post_json(url: str, payload: dict, timeout_seconds: float) -> dict:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ScoreMeasureRecognitionError(
            f"Local Ollama request failed with HTTP {exc.code}: {detail[:500]}"
        ) from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ScoreMeasureRecognitionError(
                f"Local Ollama request timed out after {timeout_seconds:g}s waiting for a response."
            ) from exc
        raise ScoreMeasureRecognitionError(
            "Could not reach local Ollama. Start Ollama and confirm the configured vision model "
            "is installed before running printed-score recognition."
        ) from exc
    except TimeoutError as exc:
        raise ScoreMeasureRecognitionError(
            f"Local Ollama request timed out after {timeout_seconds:g}s waiting for a response."
        ) from exc


def _padded_png_base64(crop: Image.Image) -> str:
    grayscale = crop.convert("L")
    padded = Image.new("L", (grayscale.width + 24, grayscale.height + 24), 255)
    padded.paste(grayscale, (12, 12))
    output = BytesIO()
    padded.save(output, format="PNG", optimize=True)
    return base64.b64encode(output.getvalue()).decode("ascii")


def _measure_crop(page: Image.Image, measure: DetectedScoreMeasure) -> Image.Image:
    region = measure.region
    return page.crop((region.x0, region.y0, region.x1, region.y1)).convert("L")


def _measure_png_base64(page: Image.Image, measure: DetectedScoreMeasure) -> str:
    """Backward-compatible whole-measure crop helper used by tests/investigation tooling."""

    return _padded_png_base64(_measure_crop(page, measure))


def _measure_band_png_base64(
    page: Image.Image,
    measure: DetectedScoreMeasure,
    *,
    band: Literal["notation", "tab"],
) -> str:
    crop = _measure_crop(page, measure)
    split = round(crop.height * 0.56)
    overlap = max(6, round(crop.height * 0.04))
    if band == "notation":
        selected = crop.crop((0, 0, crop.width, min(crop.height, split + overlap)))
    else:
        selected = crop.crop((0, max(0, split - overlap), crop.width, crop.height))
    return _padded_png_base64(selected)


def _tab_prompt(*, measure_number: int, tuning_midi: list[int]) -> str:
    tuning_text = ", ".join(str(value) for value in tuning_midi)
    return f"""Read ONLY the tablature band from one electric-bass measure.
This crop is private source material. Extract facts only; do not explain or reproduce it.

Practice measure number: {measure_number}
Four bass strings are indexed LOWEST to HIGHEST starting at 0.
Open-string MIDI pitches low-to-high: [{tuning_text}].
On the printed TAB, the VISUAL TOP line is string 3, then 2, then 1, and the VISUAL BOTTOM line is string 0.

Return EVERY printed fret token in strict left-to-right order, including repeated 0s and repeated frets.
Each printed fret token is one sounded note. Do not infer beat, duration, pitch spelling, or rests here.
For each token, x is the horizontal center of the token normalized from 0.0 at the left crop edge to 1.0 at the right crop edge.
If a fret or string line is unclear, keep the token but lower confidence and describe the ambiguity.
Do not collapse a beamed run into one event and do not summarize repeated notes.
"""


def _rhythm_prompt(
    *,
    measure_number: int,
    numerator: int,
    denominator: int,
    tab_note_count: int,
    retry_for_count: bool = False,
) -> str:
    retry_text = (
        "\nA previous notation pass disagreed with the TAB token count. Re-scan every notehead carefully from left to right."
        if retry_for_count
        else ""
    )
    return f"""Read ONLY the standard-notation staff from one electric-bass measure.
This crop is private source material. Extract facts only; do not explain or reproduce it.

Practice measure number: {measure_number}
Meter: {numerator}/{denominator}
A separate TAB-only pass detected {tab_note_count} printed fret tokens for this same bass part.
Use that number only as a cross-check: do not invent noteheads, but do not omit repeated/beamed noteheads either.{retry_text}

Return every sounded notehead and every EXPLICIT rest in strict left-to-right order.
For each event, x is its horizontal center normalized from 0.0 to 1.0 across this crop.
beat is 1-based within the measure. duration_beats uses the printed meter's denominator beat unit.
For sixteenth-note groups in 4/4, each sixteenth has duration_beats 0.25; preserve every notehead.
For note events, optionally provide notated_midi as an independent pitch cross-check and report only visibly supported techniques.
For rests, notated_midi must be null and techniques must be empty.
If anything is unclear, lower confidence and describe the ambiguity instead of guessing.
"""


def _ollama_payload(
    *,
    model: str,
    image_base64: str,
    prompt: str,
    response_model: type[BaseModel] = VisionMeasureResponse,
) -> dict:
    return {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [image_base64],
            }
        ],
        "format": response_model.model_json_schema(),
        "stream": False,
        "options": {"temperature": 0},
    }


def _extract_response_content(body: dict) -> str:
    try:
        content = body["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise ScoreMeasureRecognitionError("Local Ollama response did not contain message.content") from exc
    if not isinstance(content, str):
        raise ScoreMeasureRecognitionError("Local Ollama response message.content was not text")
    match = _JSON_FENCE.match(content)
    return match.group(1).strip() if match else content.strip()


# Pydantic locations can contain arbitrary model-generated extra keys. Only
# the fixed schema vocabulary and list indices may cross the diagnostics boundary.
_SCHEMA_DIAGNOSTIC_FIELDS = frozenset(
    {
        "events", "notes", "confidence", "ambiguity_notes", "x", "string",
        "fret", "ambiguity", "kind", "beat", "duration_beats", "notated_midi",
        "techniques",
    }
)


def _validation_location(item: dict) -> str:
    return ".".join(
        str(part)
        if isinstance(part, int) or (isinstance(part, str) and part in _SCHEMA_DIAGNOSTIC_FIELDS)
        else "<extra-field>"
        for part in item.get("loc", ())
    ) or "<root>"


def _validation_summary(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for item in exc.errors()[:4]:
            location = _validation_location(item)
            parts.append(f"{location}:{item.get('type', 'invalid')}")
        if parts:
            return ", ".join(parts)
    return type(exc).__name__


def _validation_defect_detail(exc: ValidationError) -> str:
    """Describe validation defects without reproducing untrusted score content."""

    parts: list[str] = []
    for item in exc.errors()[:4]:
        location = _validation_location(item)
        error_type = item.get("type", "invalid")
        value = item.get("input")
        # The normalized crop coordinate is non-musical geometry. Preserve a
        # bounded numeric value for the existing x-range correction workflow.
        if (
            location.endswith(".x")
            and error_type in {"greater_than_equal", "less_than_equal"}
            and type(value) in (int, float)
            and -1_000_000 <= value <= 1_000_000
        ):
            parts.append(f"{location} (got {value!r}): {error_type}; expected 0.0 to 1.0")
        else:
            parts.append(f"{location}: {error_type}")
    return "; ".join(parts)


def _parse_schema_response(body: dict, response_model: type[ResponseModel]) -> ResponseModel:
    content = _extract_response_content(body)
    try:
        return response_model.model_validate_json(content)
    except ValidationError as exc:
        raise SchemaValidationError(
            f"Local vision model response failed {response_model.__name__}: {_validation_summary(exc)}",
            detail=_validation_defect_detail(exc),
            errors=tuple(exc.errors()),
        ) from None
    except Exception as exc:
        raise ScoreMeasureRecognitionError(
            f"Local vision model response failed {response_model.__name__}: {_validation_summary(exc)}"
        ) from exc


def _parse_ollama_response(body: dict) -> VisionMeasureResponse:
    """Compatibility parser for existing tests/callers; also accepts a single JSON code fence."""

    return _parse_schema_response(body, VisionMeasureResponse)


def _call_with_heartbeat(
    call: Callable[[], dict],
    *,
    progress: RecognitionProgress | None,
    progress_label: str,
    stage: str,
    heartbeat_seconds: float,
) -> dict:
    """Run a blocking transport call, emitting a periodic elapsed-time heartbeat.

    A single measure's Ollama request can legitimately take up to the configured
    timeout with no intermediate signal from the transport itself. Without a
    heartbeat the UI shows the same status text for that entire window and a user
    cannot tell active local inference apart from a stalled request.
    """

    if progress is None or heartbeat_seconds <= 0:
        return call()

    stop = threading.Event()
    started = time.monotonic()

    def _tick() -> None:
        while not stop.wait(heartbeat_seconds):
            elapsed = time.monotonic() - started
            _emit_progress(
                progress,
                f"{progress_label}: still waiting for {stage} response ({elapsed:.0f}s elapsed)…",
            )

    ticker = threading.Thread(target=_tick, daemon=True)
    ticker.start()
    try:
        return call()
    finally:
        stop.set()
        ticker.join(timeout=1.0)


_STAGE_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


def _stage_slug(stage: str) -> str:
    slug = _STAGE_SLUG_PATTERN.sub("-", stage.strip().lower()).strip("-")
    return slug or "stage"


def _write_recognition_failure_diagnostics(
    project_dir: Path,
    *,
    measure_number: int,
    stage: str,
    attempts: list[dict[str, object]],
) -> Path:
    """Persist raw structured responses from a failed recognition attempt as private review evidence.

    Issue #562: a fail-closed schema-retry failure previously discarded the model's own raw
    output, leaving no evidence for a human to inspect without re-running local Ollama inference.
    This never writes the private score image itself, only the model's text output and the
    validation defect that rejected it, and lands under the same gitignored
    ``derived/printed-score/recognition`` tree as the recognizer's other private outputs.
    """

    destination = (
        Path(project_dir).expanduser().resolve()
        / PRIVATE_RECOGNITION_RELATIVE_PATH
        / "diagnostics"
        / f"measure-{measure_number:03d}-{_stage_slug(stage)}-failure.json"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(
            {"measure_number": measure_number, "stage": stage, "attempts": attempts},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return destination


_X_OVERSHOOT_REPAIR_TOLERANCE = 0.2
_BOUND_VIOLATION_ERROR_TYPES = {"less_than_equal", "greater_than_equal"}


def _attempt_representational_x_repair(
    body: dict,
    response_model: type[ResponseModel],
    exc: SchemaValidationError,
) -> tuple[ResponseModel, list[str]] | None:
    """Deterministically clamp a marginally out-of-crop ``x`` coordinate.

    Issue #562: a real local `gemma3:4b` response reported ``events.7.x == 1.1``
    against the normalized ``0.0..1.0`` schema, and the model repeated the same
    violation on the one retry this project grants, so recognition failed closed
    with no reviewable candidate at all. ``x`` is a purely geometric ordering/
    matching coordinate (see ``_reconcile_staged_measure``), never a musical fact
    -- unlike string, fret, pitch, duration, or technique, a small crop-edge
    overshoot in it does not represent an invented note. This repair therefore
    applies only when every reported defect is this exact bound violation on an
    ``x`` field, within a small tolerance, and it always marks the repaired
    event's ``ambiguity`` (and the response's ``ambiguity_notes``) so the human
    review boundary sees a flagged, not confirmed, position. Any other defect,
    or an overshoot outside tolerance, refuses the repair and preserves the
    existing fail-closed behavior.
    """

    if not exc.errors:
        return None
    try:
        raw = json.loads(_extract_response_content(body))
    except (ScoreMeasureRecognitionError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    list_field = "events" if "events" in raw else "notes" if "notes" in raw else None
    if list_field is None or not isinstance(raw.get(list_field), list):
        return None

    repair_notes: list[str] = []
    for error in exc.errors:
        loc = error.get("loc") or ()
        if error.get("type") not in _BOUND_VIOLATION_ERROR_TYPES or len(loc) != 3:
            return None
        field, index, coordinate = loc
        if field != list_field or coordinate != "x" or not isinstance(index, int):
            return None
        items = raw[list_field]
        if not (0 <= index < len(items)) or not isinstance(items[index], dict):
            return None
        item = items[index]
        original = item.get("x")
        if not isinstance(original, (int, float)) or isinstance(original, bool):
            return None
        clamped = min(1.0, max(0.0, float(original)))
        if abs(float(original) - clamped) > _X_OVERSHOOT_REPAIR_TOLERANCE:
            return None
        note = (
            f"AUTOMATED REPAIR: {list_field}.{index}.x clamped from {original!r} to {clamped!r} "
            "(marginal out-of-crop coordinate overshoot); position is review-required, not confirmed."
        )
        item["x"] = clamped
        existing_ambiguity = item.get("ambiguity")
        item["ambiguity"] = f"{existing_ambiguity}; {note}" if existing_ambiguity else note
        repair_notes.append(note)

    if not repair_notes:
        return None
    ambiguity_notes = raw.get("ambiguity_notes")
    if isinstance(ambiguity_notes, list):
        ambiguity_notes.extend(repair_notes)
    else:
        raw["ambiguity_notes"] = list(repair_notes)

    try:
        repaired = response_model.model_validate(raw)
    except ValidationError:
        return None
    return repaired, repair_notes


def _request_schema_with_retry(
    *,
    post: JsonTransport,
    endpoint: str,
    model: str,
    image_base64: str,
    prompt: str,
    response_model: type[ResponseModel],
    timeout_seconds: float,
    measure_number: int,
    progress_label: str,
    stage: str,
    progress: RecognitionProgress | None,
    heartbeat_seconds: float = 15.0,
    project_dir: Path | None = None,
    cancellation: RecognitionCancellation | None = None,
) -> ResponseModel:
    current_prompt = prompt
    last_error: ScoreMeasureRecognitionError | None = None
    failed_attempts: list[dict[str, object]] = []
    for attempt in (1, 2):
        _check_cancellation(cancellation)
        if attempt == 2:
            _emit_progress(
                progress,
                f"{progress_label}: retrying {stage} after malformed structured response…",
            )
        _check_cancellation(cancellation)
        try:
            body = _call_with_heartbeat(
                lambda: post(
                    endpoint,
                    _ollama_payload(
                        model=model,
                        image_base64=image_base64,
                        prompt=current_prompt,
                        response_model=response_model,
                    ),
                    timeout_seconds,
                ),
                progress=progress,
                progress_label=progress_label,
                stage=stage,
                heartbeat_seconds=heartbeat_seconds,
            )
        except ScoreMeasureRecognitionError as exc:
            _check_cancellation(cancellation)
            raise ScoreMeasureRecognitionError(
                f"Measure {measure_number} {stage} request failed: {exc}"
            ) from exc
        _check_cancellation(cancellation)
        try:
            return _parse_schema_response(body, response_model)
        except ScoreMeasureRecognitionError as exc:
            last_error = exc
            try:
                raw_content = _extract_response_content(body)
            except ScoreMeasureRecognitionError:
                raw_content = None
            failed_attempts.append(
                {
                    "attempt": attempt,
                    "raw_response": raw_content,
                    "validation_defect": getattr(exc, "detail", None),
                }
            )
            current_prompt = _retry_prompt_for_failure(prompt, exc)
    _check_cancellation(cancellation)
    assert last_error is not None
    if isinstance(last_error, SchemaValidationError):
        repair = _attempt_representational_x_repair(body, response_model, last_error)
        if repair is not None:
            result, repair_notes = repair
            for note in repair_notes:
                _emit_progress(progress, f"{progress_label}: {stage} {note}")
            return result
    _check_cancellation(cancellation)
    diagnostics_suffix = ""
    if project_dir is not None:
        try:
            _write_recognition_failure_diagnostics(
                project_dir,
                measure_number=measure_number,
                stage=stage,
                attempts=failed_attempts,
            )
        except OSError:
            # Diagnostic persistence is secondary to the schema rejection.
            # Report the write failure without exposing private project paths.
            diagnostics_suffix = " Private failure diagnostics could not be saved."
    detail_suffix = f" Defect(s): {last_error.detail}" if isinstance(last_error, SchemaValidationError) else ""
    raise ScoreMeasureRecognitionError(
        f"Measure {measure_number} {stage} failed structured recognition after one retry: "
        f"{last_error}{detail_suffix}{diagnostics_suffix}"
    ) from last_error


def _retry_prompt_for_failure(prompt: str, exc: ScoreMeasureRecognitionError) -> str:
    if isinstance(exc, SchemaValidationError):
        return (
            prompt
            + "\n\nSTRICT RETRY RULE: Your previous response failed schema validation with the following "
            f"defect(s): {exc.detail}. Return exactly one JSON object matching the supplied schema with every "
            "listed field corrected to satisfy its stated constraint (for example, x must stay within 0.0 to 1.0 "
            "of this crop, not the full page). No Markdown fence, prose, comments, or extra keys. Only fix the "
            "schema formatting/range violation itself; do not change musical facts (notes, frets, rests, timing) "
            "to satisfy the schema."
        )
    return (
        prompt
        + "\n\nSTRICT RETRY RULE: Return exactly one JSON object matching the supplied schema. "
        "No Markdown fence, prose, comments, or extra keys. Do not change musical facts merely to satisfy the schema."
    )


def _reconcile_staged_measure(
    tab: VisionTabMeasureResponse,
    rhythm: VisionRhythmMeasureResponse,
    *,
    measure_number: int,
) -> VisionMeasureResponse:
    tab_notes = sorted(tab.notes, key=lambda note: note.x)
    rhythm_notes = sorted((event for event in rhythm.events if event.kind == "note"), key=lambda event: event.x)
    rests = sorted((event for event in rhythm.events if event.kind == "rest"), key=lambda event: event.x)

    if not tab_notes:
        raise ScoreMeasureRecognitionError(
            f"Measure {measure_number} TAB pass returned no fret tokens; refusing to create an empty transcription."
        )
    if len(tab_notes) != len(rhythm_notes):
        raise ScoreMeasureRecognitionError(
            f"Measure {measure_number} staged recognition unresolved: TAB found {len(tab_notes)} note tokens "
            f"but notation found {len(rhythm_notes)} sounded notes. No candidates were promoted."
        )

    events: list[tuple[float, VisionCandidateEvent]] = []
    ambiguity_notes = [*tab.ambiguity_notes, *rhythm.ambiguity_notes]
    for tab_note, rhythm_note in zip(tab_notes, rhythm_notes):
        alignment_delta = abs(tab_note.x - rhythm_note.x)
        ambiguity_parts = [part for part in (tab_note.ambiguity, rhythm_note.ambiguity) if part]
        if alignment_delta > 0.16:
            ambiguity_parts.append(f"TAB/notation horizontal alignment differs by {alignment_delta:.3f}")
        events.append(
            (
                rhythm_note.x,
                VisionCandidateEvent(
                    kind="note",
                    beat=rhythm_note.beat,
                    duration_beats=rhythm_note.duration_beats,
                    string=tab_note.string,
                    fret=tab_note.fret,
                    notated_midi=rhythm_note.notated_midi,
                    techniques=list(rhythm_note.techniques),
                    confidence=min(tab_note.confidence, rhythm_note.confidence),
                    ambiguity="; ".join(ambiguity_parts) if ambiguity_parts else None,
                ),
            )
        )
    for rest in rests:
        events.append(
            (
                rest.x,
                VisionCandidateEvent(
                    kind="rest",
                    beat=rest.beat,
                    duration_beats=rest.duration_beats,
                    string=None,
                    fret=None,
                    notated_midi=None,
                    techniques=[],
                    confidence=rest.confidence,
                    ambiguity=rest.ambiguity,
                ),
            )
        )
    events.sort(key=lambda item: item[0])
    return VisionMeasureResponse(
        events=[event for _x, event in events],
        confidence=min(tab.confidence, rhythm.confidence),
        ambiguity_notes=ambiguity_notes,
    )


def _interval_coverage(events: list[VisionCandidateEvent]) -> float:
    intervals = sorted((event.beat - 1.0, event.beat - 1.0 + event.duration_beats) for event in events)
    merged: list[list[float]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1] + 1e-9:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return sum(end - start for start, end in merged)


def _deterministic_warnings(
    response: VisionMeasureResponse,
    *,
    tuning_midi: list[int],
    numerator: int,
) -> list[str]:
    warnings: list[str] = []
    if not response.events:
        warnings.append("vision_returned_no_events")
        return warnings

    for index, event in enumerate(response.events):
        end_beat = event.beat - 1.0 + event.duration_beats
        if end_beat > numerator + 1e-6:
            warnings.append(
                f"event_{index}:extends_past_measure:end={end_beat:g},limit={numerator}"
            )
        if event.confidence < 0.80:
            warnings.append(f"event_{index}:low_model_confidence={event.confidence:.3f}")
        if event.ambiguity:
            warnings.append(f"event_{index}:model_reported_ambiguity")
        if event.kind == "note":
            assert event.string is not None and event.fret is not None
            if event.string >= len(tuning_midi):
                warnings.append(
                    f"event_{index}:string_out_of_range={event.string};strings={len(tuning_midi)}"
                )
                continue
            tab_midi = tuning_midi[event.string] + event.fret
            if event.notated_midi is None:
                warnings.append(f"event_{index}:no_independent_pitch_cross_check")
            elif tab_midi != event.notated_midi:
                warnings.append(
                    f"event_{index}:tab_notation_pitch_mismatch:tab_midi={tab_midi},"
                    f"notated_midi={event.notated_midi}"
                )

    note_fingerings = [(event.string, event.fret) for event in response.events if event.kind == "note"]
    if len(note_fingerings) >= 4 and len(set(note_fingerings)) == 1:
        string, fret = note_fingerings[0]
        warnings.append(
            f"suspicious_uniform_tab_fingering:notes={len(note_fingerings)},string={string},fret={fret}"
        )

    coverage = _interval_coverage(response.events)
    if abs(coverage - numerator) > 1e-6:
        warnings.append(
            f"measure_coverage_mismatch:coverage={coverage:g},expected={numerator}"
        )
    return warnings


def recognize_score_measure_candidates(
    project_dir: Path,
    printed_page: int,
    *,
    model: str = "gemma3:4b",
    limit: int = 8,
    time_signature_numerator: int = 4,
    time_signature_denominator: int = 4,
    expected_system_count: int | None = None,
    base_url: str = "http://127.0.0.1:11434",
    timeout_seconds: float = 180.0,
    heartbeat_seconds: float = 15.0,
    transport: JsonTransport | None = None,
    progress: RecognitionProgress | None = None,
    cancellation: RecognitionCancellation | None = None,
) -> PrintedScoreRecognitionCandidateSet:
    """Generate untrusted candidates using independent TAB and notation passes.

    Private image bytes are allowed to leave the process only to a loopback Ollama endpoint.
    TAB string/fret facts and standard-notation rhythm are read independently, then reconciled
    by left-to-right note order and horizontal position. A note-count disagreement fails closed
    instead of emitting the sparse false transcription seen in the first BWV1007 laptop pass.
    Every resulting candidate remains review-required regardless of model confidence.
    """

    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be > 0")
    if heartbeat_seconds < 0:
        raise ValueError("heartbeat_seconds must be >= 0")
    _check_cancellation(cancellation)
    endpoint = _local_ollama_url(base_url)
    bundle = verify_private_score_bundle(project_dir)
    _emit_progress(progress, f"Page {printed_page}: segmenting notation/TAB measure geometry…")
    segmentation: ScoreMeasureSegmentation = segment_score_measures(
        project_dir,
        printed_page,
        limit=limit,
        expected_system_count=expected_system_count,
    )

    _check_cancellation(cancellation)
    project_root = Path(project_dir).expanduser().resolve()
    derivative = (project_root / segmentation.derivative_relative_path).resolve()
    if not derivative.is_relative_to(project_root) or not derivative.is_file():
        raise ScoreMeasureRecognitionError("Normalized score derivative is unavailable")
    if sha256_file(derivative) != segmentation.derivative_sha256:
        raise ScoreMeasureRecognitionError("Normalized score derivative changed before recognition")

    total = len(segmentation.measures)
    if total == 0:
        raise ScoreMeasureRecognitionError(
            f"Page {printed_page}: no measures were segmented; recognition cannot continue."
        )
    _emit_progress(progress, f"Page {printed_page}: segmented {total} measure(s); starting local Ollama recognition…")

    post = transport or _post_json
    recognized: list[RecognizedMeasureCandidate] = []
    with Image.open(derivative) as opened:
        page_image = opened.convert("L")
        for ordinal, measure in enumerate(segmentation.measures, start=1):
            _check_cancellation(cancellation)
            measure_number = measure.measure_index + 1
            progress_label = f"Measure {ordinal} of {total}"
            if measure_number != ordinal:
                progress_label += f" (source measure {measure_number})"
            _emit_progress(progress, f"{progress_label}: reading TAB fret tokens…")
            tab_image = _measure_band_png_base64(page_image, measure, band="tab")
            tab = _request_schema_with_retry(
                post=post,
                endpoint=endpoint,
                model=model,
                image_base64=tab_image,
                prompt=_tab_prompt(measure_number=measure_number, tuning_midi=bundle.tuning_midi),
                response_model=VisionTabMeasureResponse,
                timeout_seconds=timeout_seconds,
                measure_number=measure_number,
                progress_label=progress_label,
                stage="TAB pass",
                progress=progress,
                heartbeat_seconds=heartbeat_seconds,
                project_dir=project_root,
                cancellation=cancellation,
            )
            _emit_progress(
                progress,
                f"{progress_label}: TAB found {len(tab.notes)} note token(s); reading notation rhythm…",
            )
            notation_image = _measure_band_png_base64(page_image, measure, band="notation")
            rhythm = _request_schema_with_retry(
                post=post,
                endpoint=endpoint,
                model=model,
                image_base64=notation_image,
                prompt=_rhythm_prompt(
                    measure_number=measure_number,
                    numerator=time_signature_numerator,
                    denominator=time_signature_denominator,
                    tab_note_count=len(tab.notes),
                ),
                response_model=VisionRhythmMeasureResponse,
                timeout_seconds=timeout_seconds,
                measure_number=measure_number,
                progress_label=progress_label,
                stage="notation pass",
                progress=progress,
                heartbeat_seconds=heartbeat_seconds,
                project_dir=project_root,
                cancellation=cancellation,
            )
            rhythm_note_count = sum(event.kind == "note" for event in rhythm.events)
            if rhythm_note_count != len(tab.notes):
                _emit_progress(
                    progress,
                    f"{progress_label}: note-count mismatch ({len(tab.notes)} TAB vs {rhythm_note_count} notation); rechecking notation once…",
                )
                rhythm = _request_schema_with_retry(
                    post=post,
                    endpoint=endpoint,
                    model=model,
                    image_base64=notation_image,
                    prompt=_rhythm_prompt(
                        measure_number=measure_number,
                        numerator=time_signature_numerator,
                        denominator=time_signature_denominator,
                        tab_note_count=len(tab.notes),
                        retry_for_count=True,
                    ),
                    response_model=VisionRhythmMeasureResponse,
                    timeout_seconds=timeout_seconds,
                    measure_number=measure_number,
                    progress_label=progress_label,
                    stage="notation count recheck",
                    progress=progress,
                    heartbeat_seconds=heartbeat_seconds,
                    project_dir=project_root,
                    cancellation=cancellation,
                )
            _check_cancellation(cancellation)
            _emit_progress(progress, f"{progress_label}: reconciling TAB positions with notation timing…")
            response = _reconcile_staged_measure(tab, rhythm, measure_number=measure_number)
            deterministic = _deterministic_warnings(
                response,
                tuning_midi=bundle.tuning_midi,
                numerator=time_signature_numerator,
            )
            recognized.append(
                RecognizedMeasureCandidate(
                    measure_index=measure.measure_index,
                    system_index=measure.system_index,
                    region=(
                        measure.region.x0,
                        measure.region.y0,
                        measure.region.x1,
                        measure.region.y1,
                    ),
                    geometry_confidence=measure.confidence,
                    geometry_review_required=measure.review_required,
                    response=response,
                    deterministic_warnings=deterministic,
                    review_required=True,
                )
            )
            _emit_progress(progress, f"{progress_label}: candidate ready; continuing…")

    _check_cancellation(cancellation)
    warnings = list(segmentation.warnings)
    warnings.extend(
        f"measure_{measure.measure_index}:{warning}"
        for measure in recognized
        for warning in measure.deterministic_warnings
    )
    result = PrintedScoreRecognitionCandidateSet(
        model=model,
        bundle_id=bundle.bundle_id,
        printed_page=printed_page,
        source_sha256=segmentation.source_sha256,
        derivative_sha256=segmentation.derivative_sha256,
        derivative_relative_path=segmentation.derivative_relative_path,
        tuning_midi=list(bundle.tuning_midi),
        time_signature_numerator=time_signature_numerator,
        time_signature_denominator=time_signature_denominator,
        measures=recognized,
        warnings=warnings,
    )
    _emit_progress(progress, f"Page {printed_page}: saving {len(recognized)} review-required measure candidate(s)…")
    destination = (
        project_root
        / PRIVATE_RECOGNITION_RELATIVE_PATH
        / f"page-{printed_page:03d}-{segmentation.derivative_sha256[:12]}-candidates.json"
    )
    if cancellation is not None:
        cancellation.begin_save()
    result.write_json(destination)
    _emit_progress(progress, f"Page {printed_page}: recognition complete; opening human review…")
    return result


def materialize_unreviewed_printed_notation_fixture(
    candidates: PrintedScoreRecognitionCandidateSet,
    *,
    bpm: float,
) -> PrintedNotationFixture:
    """Convert model proposals into a fixture that is explicitly blocked on human review."""

    note_events: list[PrintedNotationEvent] = []
    rest_events: list[PrintedNotationRestEvent] = []
    for measure in candidates.measures:
        canonical_measure = measure.measure_index + 1
        for event in measure.response.events:
            confidence = {
                "vision": event.confidence,
                "rhythm": event.confidence,
            }
            if event.kind == "note":
                assert event.string is not None and event.fret is not None
                confidence["fret"] = event.confidence
                note_events.append(
                    PrintedNotationEvent(
                        measure=canonical_measure,
                        beat=event.beat,
                        duration_beats=event.duration_beats,
                        string=event.string,
                        fret=event.fret,
                        techniques=list(event.techniques),
                        field_confidence=confidence,
                        review_required=True,
                        region=measure.region,
                        human_reviewed=False,
                    )
                )
            else:
                confidence["rest"] = event.confidence
                rest_events.append(
                    PrintedNotationRestEvent(
                        measure=canonical_measure,
                        beat=event.beat,
                        duration_beats=event.duration_beats,
                        field_confidence=confidence,
                        review_required=True,
                        region=measure.region,
                        human_reviewed=False,
                    )
                )

    return PrintedNotationFixture(
        instrument="bass",
        tuning_midi=list(candidates.tuning_midi),
        bpm=bpm,
        time_signature=PrintedNotationTimeSignature(
            numerator=candidates.time_signature_numerator,
            denominator=candidates.time_signature_denominator,
        ),
        pages=[
            PrintedNotationPage(
                page_number=candidates.printed_page,
                events=note_events,
                rests=rest_events,
            )
        ],
    )
