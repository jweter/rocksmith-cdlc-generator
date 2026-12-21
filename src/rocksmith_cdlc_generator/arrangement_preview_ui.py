from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from .desktop_theme import PALETTE
from .reviewed_positions import load_current_reviewed_positions, set_reviewed_position
from .score_preview import load_score_fanout_preview_snapshot
from .song_preview import PreviewReviewItem, PreviewReviewQueue, SongPreviewSnapshot, build_preview_review_queue
from .song_preview_fretboard import explicit_tuning_is_valid, note_matches_explicit_tuning
from .timing_review_ui import TimingReviewSongWorkspaceWindow


def mousewheel_scroll_units(delta: int) -> int:
    """Convert a Windows/Mac ``<MouseWheel>`` event delta into ``yview_scroll`` units.

    Windows (this product's primary platform) delivers ``event.delta`` as a signed
    multiple of 120 per wheel notch; a positive delta means the wheel spun away from
    the user (scroll content up), which ``tkinter``'s ``yview_scroll`` expresses as a
    *negative* unit count. Smaller/fractional deltas (some trackpads, or synthetic
    test events) are rounded to the nearest whole notch but never collapse to zero
    while ``delta`` itself is non-zero, so a small nudge still moves the view by one
    unit in the correct direction.
    """

    if delta == 0:
        return 0
    units = -1 * round(delta / 120)
    if units == 0:
        units = -1 if delta > 0 else 1
    return units


def format_current_review_task(
    item: PreviewReviewItem | None,
    *,
    index: int | None,
    total: int,
) -> str:
    """Render one compact, read-only task strip above the long review surface."""

    if total == 0:
        return "Current review task: none — no arrangement events currently require review."
    if item is None or index is None:
        return f"Current review task: {total} event(s) waiting — use Next review to begin."
    physical = (
        f"string {item.string_index + 1}, fret {item.fret}"
        if item.string_index is not None and item.fret is not None
        else "physical position unresolved"
    )
    return (
        f"Current review task {index + 1}/{total}: {item.instrument.title()} "
        f"at {item.start_seconds:.3f}s · {item.note_name or item.midi} · {physical}"
    )


class ArrangementPreviewSongWorkspaceWindow(TimingReviewSongWorkspaceWindow):
    """Bass/Lead/Rhythm inspection with explicit provenance-aware position review."""

    def __init__(self, parent: tk.Misc, project: Path, *, run_callback=None) -> None:
        self.score_preview: SongPreviewSnapshot | None = None
        self.preview_review_queue = PreviewReviewQueue()
        self._preview_review_index: int | None = None
        super().__init__(parent, project, run_callback=run_callback)

    def set_project(self, project: Path) -> None:
        self.score_preview = None
        self.preview_review_queue = PreviewReviewQueue()
        self._preview_review_index = None
        super().set_project(project)

    def _build_layout(self) -> None:
        super()._build_layout()
        self._build_scrollable_arrangement_preview_tab()
        self._build_arrangement_preview()

    def _build_scrollable_arrangement_preview_tab(self) -> None:
        """#454: give the whole Arrangement Preview tab body one page-level vertical scroll region.

        Every ``_build_arrangement_preview`` override across the mixin chain
        (``EOFMeasureReviewMixin``, ``LiveReviewEnhancementMixin``,
        ``OfficialTabReferenceMixin``, and this class itself) packs its own controls
        straight into ``self.arrangement_preview_tab`` with ``fill="x"``, one below
        another. At laptop resolutions with Windows display scaling that combined
        content routinely extends past the visible notebook height, and none of those
        mixins' own nested scrollbars (for example the official TAB image canvas) can
        reach content packed *outside* themselves -- only inside their own canvas.

        Wrapping the notebook tab in a ``Canvas`` + vertical ``Scrollbar`` here keeps
        every mixin's existing packing code completely unchanged: they still just pack
        into ``self.arrangement_preview_tab``, which now happens to live inside a
        scroll region instead of being the notebook tab frame itself.
        """

        container = ttk.Frame(self.notebook)
        self.notebook.add(container, text="Arrangement Preview")
        container.rowconfigure(1, weight=1)
        container.columnconfigure(0, weight=1)

        # Keep the primary review task and navigation visible while scrolling
        # through secondary panels (#563). Only the body row can expand.
        self.arrangement_preview_header = ttk.Frame(container, padding=(12, 8, 12, 0))
        self.arrangement_preview_header.grid(row=0, column=0, columnspan=2, sticky="ew")

        canvas = tk.Canvas(container, highlightthickness=0, background=PALETTE.canvas, borderwidth=0)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")

        # Every mixin keeps packing into this same attribute; only its parent changes,
        # so no other module needs to know the tab body is now scrollable.
        self.arrangement_preview_tab = ttk.Frame(canvas, padding=12)
        content_window = canvas.create_window((0, 0), window=self.arrangement_preview_tab, anchor="nw")

        def _sync_scrollregion(_event: object = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _sync_content_width(event: tk.Event) -> None:
            # Only height should ever require scrolling here (#454 asks for vertical
            # scrolling, not horizontal); pin the content frame's width to the
            # viewport so every existing `fill="x"` child keeps behaving exactly as it
            # did when packed directly into the notebook tab, and resizing/maximizing
            # the main window recomputes it on the resulting <Configure> event.
            canvas.itemconfigure(content_window, width=event.width)

        def _on_mousewheel(event: tk.Event) -> None:
            canvas.yview_scroll(mousewheel_scroll_units(event.delta), "units")

        def _bind_mousewheel(_event: object = None) -> None:
            canvas.bind_all("<MouseWheel>", _on_mousewheel)

        def _unbind_mousewheel(_event: object = None) -> None:
            canvas.unbind_all("<MouseWheel>")

        self.arrangement_preview_tab.bind("<Configure>", _sync_scrollregion)
        canvas.bind("<Configure>", _sync_content_width)
        # Scope the global wheel binding to only while the pointer is actually over
        # this tab's scroll region (Enter/Leave fire per-widget in Tk, including when
        # the pointer crosses into a nested child canvas), so wheel input never steals
        # events destined for another tab or dialog, and a nested canvas such as the
        # official TAB image viewer's is free to bind its own wheel handling later
        # without this page-level binding fighting it.
        canvas.bind("<Enter>", _bind_mousewheel)
        canvas.bind("<Leave>", _unbind_mousewheel)

        self.arrangement_preview_scroll_canvas = canvas

    def _build_arrangement_preview(self) -> None:
        controls = ttk.Frame(self.arrangement_preview_header)
        controls.pack(fill="x", pady=(0, 4))
        self.preview_status_var = tk.StringVar(value="Waiting for authoritative score fan-out…")
        ttk.Label(
            controls, textvariable=self.preview_status_var, wraplength=420, justify="left",
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(controls, text="◀ Previous review", command=lambda: self._move_review(-1)).pack(side="right")
        ttk.Button(controls, text="Next review ▶", command=lambda: self._move_review(1)).pack(side="right", padx=(6, 0))
        ttk.Button(controls, text="Zoom −", command=lambda: self._change_zoom(0.5)).pack(side="right", padx=(6, 0))
        ttk.Button(controls, text="Zoom +", command=lambda: self._change_zoom(2.0)).pack(side="right", padx=(6, 0))

        self.current_review_task_var = tk.StringVar(
            value="Current review task: waiting for authoritative score fan-out…"
        )
        current_task = ttk.Label(
            self.arrangement_preview_header,
            textvariable=self.current_review_task_var,
            wraplength=960,
            justify="left",
            font=("Segoe UI", 10, "bold"),
        )
        current_task.pack(fill="x", pady=(0, 4))
        self.arrangement_preview_header.bind(
            "<Configure>",
            lambda event: current_task.configure(wraplength=max(1, event.width - 24)),
        )

        self.arrangement_canvas = tk.Canvas(
            self.arrangement_preview_tab,
            height=300,
            highlightthickness=1,
            background=PALETTE.canvas,
            highlightbackground=PALETTE.border_strong,
        )
        self.arrangement_canvas.pack(fill="both", expand=True)
        self.arrangement_canvas.bind("<Configure>", lambda _event: self._draw_arrangement_preview())
        self.arrangement_canvas.bind("<Button-1>", self._arrangement_clicked)

        lower = ttk.Panedwindow(self.arrangement_preview_tab, orient="horizontal")
        lower.pack(fill="x", pady=(8, 0))
        fret_box = ttk.LabelFrame(lower, text="Synchronized fretboard", padding=8)
        detail_box = ttk.LabelFrame(lower, text="Current review item", padding=8)
        lower.add(fret_box, weight=3)
        lower.add(detail_box, weight=2)

        # fretboard_content_frame/position_review_frame and their *_unavailable_label
        # siblings are mutually exclusive and toggled by
        # _update_arrangement_preview_availability(); each pair stays the only content
        # of its parent so pack()/pack_forget() never reorders anything else (issue #563:
        # a score-only project with no arrangement draft otherwise renders a full-height
        # fretboard canvas and reviewed-position controls that can never be actionable).
        self.fretboard_content_frame = ttk.Frame(fret_box)
        header = ttk.Frame(self.fretboard_content_frame)
        header.pack(fill="x", pady=(0, 4))
        ttk.Label(header, text="Arrangement").pack(side="left")
        self.fretboard_role_var = tk.StringVar(value="lead")
        self.fretboard_role_combo = ttk.Combobox(
            header,
            textvariable=self.fretboard_role_var,
            values=("lead", "rhythm", "bass"),
            state="readonly",
            width=9,
        )
        self.fretboard_role_combo.pack(side="left", padx=(5, 0))
        self.fretboard_role_combo.bind("<<ComboboxSelected>>", self._fretboard_role_combo_selected)
        self.fretboard_canvas = tk.Canvas(
            self.fretboard_content_frame,
            height=190,
            highlightthickness=1,
            background=PALETTE.canvas,
            highlightbackground=PALETTE.border,
        )
        self.fretboard_canvas.pack(fill="x", expand=True)
        self.fretboard_canvas.bind("<Configure>", lambda _event: self._draw_fretboard())
        self.fretboard_unavailable_label = ttk.Label(
            fret_box,
            text="Synchronized fretboard becomes available once score fan-out produces an arrangement draft.",
            wraplength=380,
            justify="left",
            foreground=PALETTE.text_muted,
        )

        self.preview_detail_var = tk.StringVar(
            value="Review-required events from all arrangements are ordered chronologically."
        )
        ttk.Label(detail_box, textvariable=self.preview_detail_var, wraplength=430, justify="left").pack(anchor="w")

        self.position_review_frame = ttk.Frame(detail_box)
        self.position_review_unavailable_label = ttk.Label(
            detail_box,
            text="Reviewed-position controls become available once score fan-out produces an arrangement draft.",
            wraplength=430,
            justify="left",
            foreground=PALETTE.text_muted,
        )

        position_box = ttk.LabelFrame(self.position_review_frame, text="Human-reviewed physical position", padding=7)
        position_box.pack(fill="x", pady=(10, 0))
        row = ttk.Frame(position_box)
        row.pack(fill="x")
        ttk.Label(row, text="String (1-based)").pack(side="left")
        self.position_string_var = tk.StringVar(value="")
        ttk.Spinbox(row, from_=1, to=8, width=5, textvariable=self.position_string_var).pack(side="left", padx=(5, 12))
        ttk.Label(row, text="Fret").pack(side="left")
        self.position_fret_var = tk.StringVar(value="")
        ttk.Spinbox(row, from_=0, to=36, width=5, textvariable=self.position_fret_var).pack(side="left", padx=(5, 0))
        self.accept_position_button = ttk.Button(
            position_box,
            text="Accept Position",
            command=self._accept_reviewed_position,
            state="disabled",
        )
        self.accept_position_button.pack(anchor="e", pady=(7, 0))
        self.position_status_var = tk.StringVar(
            value="Choose a review item. Acceptance is pitch-checked against the source tuning."
        )
        ttk.Label(position_box, textvariable=self.position_status_var, wraplength=410, justify="left").pack(anchor="w", pady=(7, 0))

        ttk.Label(
            self.position_review_frame,
            text=(
                "Accept Position records only string/fret placement. It does not confirm mapping, rights, "
                "timing, note pitch, techniques, overall note trust, validation, or package readiness."
            ),
            wraplength=430,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        self._update_arrangement_preview_availability()

    def _update_arrangement_preview_availability(self) -> None:
        """Show compact status text instead of full-height controls that cannot act yet.

        ``fretboard_content_frame``/``fretboard_unavailable_label`` and
        ``position_review_frame``/``position_review_unavailable_label`` are each the
        only content of their parent LabelFrame, so toggling which one is packed never
        reorders anything else in the tab (see the construction comment in
        ``_build_arrangement_preview``).
        """

        if not hasattr(self, "fretboard_content_frame"):
            return
        available = self.score_preview is not None
        if available:
            self.fretboard_unavailable_label.pack_forget()
            self.fretboard_content_frame.pack(fill="x", expand=True)
            self.position_review_unavailable_label.pack_forget()
            self.position_review_frame.pack(fill="x", expand=True)
        else:
            self.fretboard_content_frame.pack_forget()
            self.fretboard_unavailable_label.pack(fill="x", anchor="w")
            self.position_review_frame.pack_forget()
            self.position_review_unavailable_label.pack(fill="x", anchor="w")

    def refresh(self) -> None:
        super().refresh()
        if getattr(self, "_refresh_failed", False):
            if hasattr(self, "current_review_task_var"):
                self.current_review_task_var.set(
                    "Current review task: unavailable — workspace refresh failed."
                )
            return
        try:
            self.score_preview = load_score_fanout_preview_snapshot(self.project)
            self.preview_review_queue = build_preview_review_queue(self.score_preview)
        except Exception as exc:
            self.score_preview = None
            self.preview_review_queue = PreviewReviewQueue()
            self._preview_review_index = None
            if hasattr(self, "preview_status_var"):
                self.preview_status_var.set(f"Arrangement preview unavailable: {exc}")
            if hasattr(self, "current_review_task_var"):
                self.current_review_task_var.set(
                    "Current review task: unavailable — authoritative score fan-out could not be loaded."
                )
        else:
            roles = ", ".join(arr.instrument.title() for arr in self.score_preview.arrangements)
            self.preview_status_var.set(
                f"{roles} · {sum(arr.note_count for arr in self.score_preview.arrangements)} events · "
                f"{len(self.preview_review_queue.items)} require review"
            )
            available = [arr.instrument for arr in self.score_preview.arrangements]
            self.fretboard_role_combo.configure(values=available)
            if self.fretboard_role_var.get() not in available and available:
                self.fretboard_role_var.set(available[0])
        self._update_arrangement_preview_availability()
        if self.score_preview is not None:
            self._refresh_current_review_task()
        self._draw_arrangement_preview()
        self._draw_fretboard()

    def _refresh_current_review_task(self) -> None:
        if not hasattr(self, "current_review_task_var"):
            return
        self.current_review_task_var.set(
            format_current_review_task(
                self._current_review_item(),
                index=self._preview_review_index,
                total=len(self.preview_review_queue.items),
            )
        )

    def _arrangement_clicked(self, event: tk.Event) -> None:
        if self.score_preview is None or self.snapshot is None:
            return
        width = max(self.arrangement_canvas.winfo_width(), 240)
        margin = 70.0
        usable = max(width - 2 * margin, 1.0)
        start, end = self._view_bounds()
        fraction = min(max((float(event.x) - margin) / usable, 0.0), 1.0)
        self._seek_to(start + fraction * (end - start))

    def _timeline_clicked(self, event: tk.Event) -> None:
        super()._timeline_clicked(event)
        self._draw_arrangement_preview()
        self._draw_fretboard()

    def _seek_to(self, seconds: float) -> None:
        super()._seek_to(seconds)
        if hasattr(self, "arrangement_canvas"):
            self._draw_arrangement_preview()
            self._draw_fretboard()

    def _stop(self) -> None:
        super()._stop()
        if hasattr(self, "arrangement_canvas"):
            self._draw_arrangement_preview()
            self._draw_fretboard()

    def _change_zoom(self, factor: float, *, focus_time: float | None = None) -> None:
        super()._change_zoom(factor, focus_time=focus_time)
        if hasattr(self, "arrangement_canvas"):
            self._draw_arrangement_preview()

    def _pan(self, fraction: float) -> None:
        super()._pan(fraction)
        if hasattr(self, "arrangement_canvas"):
            self._draw_arrangement_preview()

    def _preview_x(self, when: float, width: float) -> float:
        start, end = self._view_bounds()
        span = max(end - start, 0.001)
        margin = 70.0
        return margin + ((when - start) / span) * max(width - 2 * margin, 1.0)

    def _draw_arrangement_preview(self) -> None:
        if not hasattr(self, "arrangement_canvas"):
            return
        canvas = self.arrangement_canvas
        canvas.delete("all")
        preview = self.score_preview
        if preview is None or self.snapshot is None:
            canvas.create_text(
                20,
                30,
                text="Run score fan-out and promote shared timing to inspect synchronized arrangement events here.",
                anchor="w",
                fill=PALETTE.text_muted,
            )
            return
        width = max(canvas.winfo_width(), 320)
        height = max(canvas.winfo_height(), 220)
        start, end = self._view_bounds()
        lanes = preview.arrangements
        lane_height = max((height - 35) / max(len(lanes), 1), 45)
        current_review = self._current_review_item()

        for lane_index, arrangement in enumerate(lanes):
            y0 = 20 + lane_index * lane_height
            y1 = y0 + lane_height - 8
            center = (y0 + y1) / 2
            lane_fill = PALETTE.surface if lane_index % 2 == 0 else PALETTE.surface_alt
            canvas.create_rectangle(70, y0, width - 70, y1, fill=lane_fill, outline=PALETTE.border)
            canvas.create_text(
                8,
                center,
                text=arrangement.instrument.title(),
                anchor="w",
                fill=PALETTE.text,
                font=("Segoe UI", 10, "bold"),
            )
            canvas.create_line(70, center, width - 70, center, fill=PALETTE.border_strong)
            for event_index, note in enumerate(arrangement.notes):
                if note.end_seconds < start or note.start_seconds > end:
                    continue
                x1 = self._preview_x(max(note.start_seconds, start), width)
                x2 = self._preview_x(min(note.end_seconds, end), width)
                if x2 - x1 < 3:
                    x2 = x1 + 3
                selected_review = bool(
                    current_review is not None
                    and current_review.instrument == arrangement.instrument
                    and current_review.event_index == event_index
                )
                if selected_review:
                    fill = PALETTE.accent
                    outline = PALETTE.text
                    outline_width = 3
                elif note.needs_review:
                    fill = PALETTE.warning
                    outline = PALETTE.warning
                    outline_width = 2
                else:
                    fill = PALETTE.border_strong
                    outline = PALETTE.info
                    outline_width = 1
                canvas.create_rectangle(
                    x1,
                    y0 + 9,
                    x2,
                    y1 - 9,
                    width=outline_width,
                    fill=fill,
                    outline=outline,
                )
                if note.string_index is not None and note.fret is not None and x2 - x1 > 28:
                    text_fill = PALETTE.canvas if note.needs_review and not selected_review else PALETTE.text
                    canvas.create_text(
                        (x1 + x2) / 2,
                        center,
                        text=f"s{note.string_index + 1}/f{note.fret}",
                        fill=text_fill,
                    )

        if self._selected_time is not None:
            x = self._preview_x(self._selected_time, width)
            canvas.create_line(x, 5, x, height - 5, width=3, fill=PALETTE.accent_hover)
            canvas.create_text(
                min(max(x + 5, 75), width - 75),
                8,
                text=f"{self._selected_time:.2f}s",
                anchor="nw",
                fill=PALETTE.accent_hover,
            )

    def _current_review_item(self) -> PreviewReviewItem | None:
        items = self.preview_review_queue.items
        index = self._preview_review_index
        if index is None or index < 0 or index >= len(items):
            return None
        return items[index]

    def _move_review(self, delta: int) -> None:
        items = self.preview_review_queue.items
        if not items:
            self.preview_detail_var.set("No score-fan-out events currently require review.")
            self.accept_position_button.configure(state="disabled")
            return
        if self._preview_review_index is None:
            index = 0 if delta >= 0 else len(items) - 1
        else:
            index = (self._preview_review_index + delta) % len(items)
        self._preview_review_index = index
        item = items[index]
        self._refresh_current_review_task()
        self._seek_to(item.start_seconds)
        self.fretboard_role_var.set(item.instrument)
        physical = (
            f"string {item.string_index + 1}, fret {item.fret}"
            if item.string_index is not None and item.fret is not None
            else "physical position unresolved"
        )
        techniques = ", ".join(item.techniques) if item.techniques else "none"
        self.preview_detail_var.set(
            f"{index + 1}/{len(items)} · {item.instrument.title()} event {item.event_index} · "
            f"{item.start_seconds:.3f}s recording time · {item.note_name or item.midi} · {physical}\n"
            f"confidence {item.import_confidence:.2f} · trust {item.trust_class.value} · techniques: {techniques}"
        )
        self.position_string_var.set(str(item.string_index + 1) if item.string_index is not None else "")
        self.position_fret_var.set(str(item.fret) if item.fret is not None else "")
        self.accept_position_button.configure(state="normal")
        try:
            layer = load_current_reviewed_positions(self.project)
            reviewed = (
                layer is not None
                and layer.decision_for(item.instrument, self._part_index(item.instrument), item.event_index) is not None
            )
        except Exception:
            reviewed = False
        self.position_status_var.set(
            "This event already has a current human-reviewed position; accepting again replaces that decision."
            if reviewed
            else "Position has not yet been explicitly accepted for this event."
        )
        self._draw_arrangement_preview()
        self._draw_fretboard()

    def _part_index(self, instrument: str) -> int:
        if self.score_preview is None:
            raise ValueError("Arrangement preview is unavailable")
        arrangement = next(
            (item for item in self.score_preview.arrangements if item.instrument == instrument),
            None,
        )
        if arrangement is None:
            raise ValueError(f"{instrument} arrangement is unavailable")
        return arrangement.part_index

    def _accept_reviewed_position(self) -> None:
        item = self._current_review_item()
        if item is None:
            return
        try:
            string_number = int(self.position_string_var.get())
            fret = int(self.position_fret_var.get())
            if string_number < 1:
                raise ValueError("String must be 1 or greater")
            set_reviewed_position(
                self.project,
                arrangement=item.instrument,
                event_index=item.event_index,
                string_index=string_number - 1,
                fret=fret,
            )
        except (OSError, ValueError, IndexError) as exc:
            messagebox.showerror("Position Review", str(exc), parent=self)
            return

        self.position_status_var.set(
            "Position accepted. Imported score data was not changed; current guitar drafts are now stale until regenerated."
        )
        self.refresh()
        self._seek_to(item.start_seconds)

    def _fretboard_role_combo_selected(self, _event: tk.Event | None = None) -> None:
        self._draw_fretboard()
        self._release_role_combo_focus()

    def _release_role_combo_focus(self) -> None:
        """Issue #796 slice 42: a readonly ``ttk.Combobox`` keeps keyboard focus after
        the user picks a role. Left alone, the next key the user presses (notably the
        window-level ``<space>`` play/pause binding in ``TimingReviewSongWorkspaceWindow``)
        is intercepted by the combobox itself instead of reaching playback -- the
        Bass/Lead/Rhythm switch must never retain that stale focus. Returning focus to
        the workspace window after every role change (whichever role combobox fired it:
        this one, or ``EOFMeasureReviewMixin``'s synchronized ``eof_live_role_combo``)
        restores normal keyboard behavior immediately.
        """
        for combo_name in ("fretboard_role_combo", "eof_live_role_combo"):
            combo = getattr(self, combo_name, None)
            if combo is None:
                continue
            try:
                combo.selection_clear()
            except tk.TclError:
                pass
        try:
            self.focus_set()
        except tk.TclError:
            pass

    def _draw_fretboard(self) -> None:
        if not hasattr(self, "fretboard_canvas"):
            return
        canvas = self.fretboard_canvas
        canvas.delete("all")
        preview = self.score_preview
        if preview is None:
            return
        role = self.fretboard_role_var.get()
        arrangement = next((item for item in preview.arrangements if item.instrument == role), None)
        if arrangement is None:
            return
        # A missing tuning is not evidence of standard tuning. Never draw a
        # plausible-looking fretboard with invented open-string pitches.
        tuning = arrangement.tuning_midi
        if not explicit_tuning_is_valid(role, tuning):
            canvas.create_text(
                max(canvas.winfo_width(), 250) / 2,
                max(canvas.winfo_height(), 100) / 2,
                text="Tuning unverified — fretboard unavailable",
                fill=PALETTE.text_muted,
            )
            return
        strings = len(tuning)
        width = max(canvas.winfo_width(), 500)
        height = max(canvas.winfo_height(), 150)
        left = 42
        right = width - 12
        top = 18
        bottom = height - 22
        max_fret = 24

        for fret in range(max_fret + 1):
            x = left + (right - left) * fret / max_fret
            canvas.create_line(
                x,
                top,
                x,
                bottom,
                width=2 if fret == 0 else 1,
                fill=PALETTE.border_strong if fret else PALETTE.info,
            )
            if fret in {0, 3, 5, 7, 9, 12, 15, 17, 19, 21, 24}:
                canvas.create_text(x, bottom + 10, text=str(fret), anchor="n", fill=PALETTE.text_muted)
        for string_index in range(strings):
            y = top + (bottom - top) * string_index / max(strings - 1, 1)
            canvas.create_line(left, y, right, y, fill=PALETTE.info)
            canvas.create_text(4, y, text=f"S{string_index + 1}", anchor="w", fill=PALETTE.text)

        when = float(self._selected_time or 0.0)
        active = [
            note for note in arrangement.notes
            if note.start_seconds <= when <= note.end_seconds
            and note_matches_explicit_tuning(note, instrument=role, tuning_midi=tuning)
        ]
        if not active:
            upcoming = [
                note for note in arrangement.notes
                if when <= note.start_seconds <= when + 0.20
                and note_matches_explicit_tuning(note, instrument=role, tuning_midi=tuning)
            ]
            active = upcoming[:4]
        for note in active:
            if note.string_index is None or note.fret is None or note.string_index >= strings or note.fret > max_fret:
                continue
            x = left + (right - left) * note.fret / max_fret
            y = top + (bottom - top) * note.string_index / max(strings - 1, 1)
            fill = PALETTE.warning if note.needs_review else PALETTE.accent
            canvas.create_oval(x - 8, y - 8, x + 8, y + 8, fill=fill, outline=PALETTE.text, width=2)
            canvas.create_text(x, y, text=str(note.fret), fill=PALETTE.canvas, font=("Segoe UI", 8, "bold"))

    def _poll_playback(self) -> None:
        playing = self.transport is not None and self.transport.playing
        super()._poll_playback()
        if playing and self.winfo_exists():
            self._draw_arrangement_preview()
            self._draw_fretboard()
