"""Candidate-only desktop preview; no install, export, or playback authority."""
from __future__ import annotations

from pathlib import Path
from queue import Empty,Queue
from threading import Thread, Event
import tkinter as tk
from tkinter import ttk, filedialog

from .adaptive_preview import MODES,preview_project,preview_rows
from .score_source import ArrangementRole


class AdaptivePreviewWindow(tk.Toplevel):
    def __init__(self,parent: tk.Misc,project: Path):
        super().__init__(parent)
        self.project=project
        self.last_preview=None
        self.last_preview_library_root=None
        self.audition_stop=Event()
        self.audition_results=Queue()
        self.export_results=Queue()
        self.library_source: tuple[Path,Path] | None=None
        self.input_label=tk.StringVar(value="Input: current reviewed project")
        self.title("Adaptive arrangement preview")
        self.geometry("780x540")
        self.minsize(600,420)
        self.mode=tk.StringVar(value=MODES[0])
        self.source=tk.StringVar(value="rhythm")
        self.capo=tk.StringVar(value="Auto")
        self.region=tk.StringVar(value="0-7")
        self.status=tk.StringVar(value="Candidate only. Original song unchanged. Synthetic audition available after generation.")
        controls=ttk.Frame(self,padding=12)
        controls.pack(fill="x")
        for i,(label,var,values) in enumerate((
            ("Style",self.mode,MODES),("Source role",self.source,("rhythm","lead","bass")),
            ("Output capo (cowboy/fingerstyle)",self.capo,("Auto",*(str(i) for i in range(8)))),
            ("Region (CAGED/lead/bass)",self.region,("0-7","5-12","10-17","12-24")),
        )):
            ttk.Label(controls,text=label).grid(row=i,column=0,sticky="w",padx=4,pady=3)
            ttk.Combobox(controls,textvariable=var,values=values,state="readonly").grid(
                row=i,column=1,sticky="ew",padx=4,pady=3)
        controls.columnconfigure(1,weight=1)
        self.generate_button=ttk.Button(controls,text="Generate candidate preview",command=self._generate)
        ttk.Label(controls,textvariable=self.input_label,wraplength=650).grid(
            row=4,column=0,columnspan=2,sticky="w",padx=4,pady=4)
        ttk.Button(controls,text="Choose local Rocksmith package",command=self._choose_library).grid(
            row=5,column=0,sticky="w",padx=4)
        ttk.Button(controls,text="Use current project",command=self._use_project).grid(
            row=5,column=1,sticky="w",padx=4)
        self.generate_button.grid(row=6,column=1,sticky="e",pady=6)
        self.audition_button=ttk.Button(controls,text="Listen (15s synthetic)",command=self._audition,state="disabled")
        self.audition_button.grid(row=7,column=0,sticky="w",padx=4,pady=4)
        self.stop_button=ttk.Button(controls,text="Stop audition",command=self.audition_stop.set,state="disabled")
        self.stop_button.grid(row=7,column=1,sticky="w",padx=4,pady=4)
        self.backing=tk.BooleanVar(value=False)
        self.backing_check=ttk.Checkbutton(controls,text="Include original project audio",
                                            variable=self.backing,state="disabled")
        self.backing_check.grid(row=9,column=0,sticky="w",padx=4)
        self.export_button=ttk.Button(controls,text="Save candidate XML",command=self._save_xml,
                                      state="disabled")
        self.export_button.grid(row=9,column=1,sticky="w",padx=4)
        self.prepare_button=ttk.Button(controls,text="Prepare DLC Builder files",
                                      command=self._prepare_dlc,state="disabled")
        self.prepare_button.grid(row=10,column=1,sticky="w",padx=4)
        self.midi_button=ttk.Button(controls,text="Save MIDI for DAW",command=self._save_midi,state="disabled")
        self.midi_button.grid(row=10,column=0,sticky="w",padx=4)
        self.audition_status=tk.StringVar(value="")
        ttk.Label(controls,textvariable=self.audition_status,wraplength=650).grid(
            row=8,column=0,columnspan=2,sticky="w")
        self.protocol("WM_DELETE_WINDOW",self._close)
        ttk.Label(self,textvariable=self.status,wraplength=700).pack(fill="x",padx=12,pady=4)
        frame=ttk.Frame(self,padding=12)
        frame.pack(fill="both",expand=True)
        self.tree=ttk.Treeview(frame,columns=("start","end","pitch","position","details"),show="headings")
        for name,width in (("start",80),("end",80),("pitch",100),("position",220),("details",100)):
            self.tree.heading(name,text=name.title())
            self.tree.column(name,width=width)
        scroll=ttk.Scrollbar(frame,orient="vertical",command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.tree.pack(fill="both",expand=True)
        self.results=Queue()

    def _choose_library(self):
        root=filedialog.askdirectory(parent=self,title="Select Rocksmith installation folder")
        if not root:
            return
        source=filedialog.askopenfilename(parent=self,title="Select local Rocksmith package",
                                          initialdir=root,filetypes=[("Rocksmith packages","*.psarc")])
        if not source:
            return
        live=Path(root).resolve()
        package=Path(source).resolve()
        if not package.is_relative_to(live):
            self.status.set("Choose a package inside the selected Rocksmith installation.")
            return
        self.library_source=(package,live)
        self.input_label.set(f"Input: private library preview ({package.name})")

    def _use_project(self):
        self.library_source=None
        self.input_label.set("Input: current reviewed project")

    def _generate(self):
        self.last_preview=None
        self.last_preview_library_root=None
        self.midi_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        self.prepare_button.configure(state="disabled")
        self.backing_check.configure(state="disabled")
        self.backing.set(False)
        self.audition_button.configure(state="disabled")
        self.generate_button.configure(state="disabled")
        self.status.set("Generating review-required candidate...")
        self.tree.delete(*self.tree.get_children())
        mode=self.mode.get()
        role=ArrangementRole(self.source.get())
        capo=None if self.capo.get()=="Auto" else int(self.capo.get())
        low,high=map(int,self.region.get().split("-"))
        library=self.library_source
        # Never access Tk from the worker thread; send only a result to the queue.
        def worker():
            try:
                if library:
                    from .adaptive_native_preview import preview_local_library
                    result=preview_local_library(library[0],rocksmith_root=library[1],
                                                 source_role=role.value,mode=mode,
                                                 capo=capo,low_fret=low,max_fret=high)
                else:
                    result=preview_project(self.project,source_role=role,mode=mode,
                                           capo=capo,low_fret=low,max_fret=high)
                self.results.put((result, library[1] if library else None))
            except Exception as exc:
                self.results.put(type(exc).__name__)
        Thread(target=worker,daemon=True).start()
        self.after(50,self._poll)

    def _poll(self):
        try:
            result=self.results.get_nowait()
        except Empty:
            self.after(50,self._poll)
            return
        self.generate_button.configure(state="normal")
        if isinstance(result,str):
            self.status.set(f"Preview failed: {result}. Original song unchanged.")
            return
        result, preview_library_root = result
        if result.draft.blocker:
            self.status.set(f"Blocked: {result.draft.blocker}. No candidate generated. "+ " ".join(result.notices))
            return
        self.status.set(f"{result.mode}: {result.original_note_count} original notes; "
                        f"{result.candidate_event_count} candidate events. "
                        "Showing up to 200 events. Candidate only; no PSARC. "+ " ".join(result.notices))
        self.last_preview=result
        self.last_preview_library_root=preview_library_root
        self.midi_button.configure(state="normal")
        if result.source_kind=="reviewed_project":
            self.backing_check.configure(state="normal")
            self.export_button.configure(state="normal")
            self.prepare_button.configure(state="normal")
        self.audition_button.configure(state="normal")
        for row in preview_rows(result):
            self.tree.insert("","end",values=row)
    def _audition(self):
        if self.last_preview is None:
            return
        preview=self.last_preview
        draft=preview.draft
        backing=self.backing.get() and preview.source_kind=="reviewed_project"
        self.audition_stop.clear()
        self.audition_button.configure(state="disabled")
        self.midi_button.configure(state="disabled")
        self.generate_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        self.prepare_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.audition_status.set("Preparing synthetic pitch preview (last generated arrangement).")
        stop=self.audition_stop
        def worker():
            try:
                from .adaptive_audition import render_candidate,play_candidate,mix_project_backing
                if backing:
                    import wave
                    from .waveform_cache import normalized_audio_path
                    with wave.open(str(normalized_audio_path(self.project)),"rb") as wav:
                        rate=wav.getframerate()
                    clip=render_candidate(draft,sample_rate=rate)
                    clip=mix_project_backing(clip,self.project,recording_sha256=preview.recording_sha256)
                else:
                    clip=render_candidate(draft)
                if not stop.is_set():
                    play_candidate(clip,stop)
                self.audition_results.put(None)
            except Exception as exc:
                self.audition_results.put(type(exc).__name__)
        Thread(target=worker,daemon=True).start()
        self.after(100,self._poll_audition)

    def _poll_audition(self):
        try:
            error=self.audition_results.get_nowait()
        except Empty:
            self.after(100,self._poll_audition)
            return
        self.audition_status.set(f"Audition unavailable: {error}" if error else "Audition ended.")
        self.generate_button.configure(state="normal")
        self.audition_button.configure(state="normal" if self.last_preview else "disabled")
        self.midi_button.configure(state="normal" if self.last_preview else "disabled")
        self.stop_button.configure(state="disabled")
        if self.last_preview and self.last_preview.source_kind=="reviewed_project":
            self.export_button.configure(state="normal")
            self.prepare_button.configure(state="normal")

    def _save_midi(self):
        preview=self.last_preview
        if preview is None or preview.draft.blocker:
            return
        folder=filedialog.askdirectory(parent=self,title="Choose separate MIDI candidate output folder")
        if not folder:
            return
        try:
            from .adaptive_midi import stage_candidate_midi
            # This is the last generated immutable candidate, not a live source edit.
            path=stage_candidate_midi(preview.draft,output_root=Path(folder),protected_root=self.project,
                                      library_root=self.last_preview_library_root)
        except (ValueError,OSError) as exc:
            self.audition_status.set(f"MIDI not saved: {exc}")
            return
        self.audition_status.set(f"DAW MIDI saved: {path}. Fixed 120 BPM transport; original seconds preserved.")

    def _save_xml(self):
        self._stage_output(prepare_dlc=False)

    def _prepare_dlc(self):
        self._stage_output(prepare_dlc=True)

    def _stage_output(self, *,prepare_dlc):
        preview=self.last_preview
        if preview is None or preview.source_kind!="reviewed_project":
            return
        folder=filedialog.askdirectory(parent=self,title="Choose separate candidate output folder")
        if not folder:
            return
        for button in (self.export_button,self.prepare_button,self.generate_button,self.audition_button,self.midi_button):
            button.configure(state="disabled")
        self.audition_status.set("Preparing separate adaptive files...")
        def worker():
            try:
                from .adaptive_export import stage_reviewed_project_candidate,prepare_adaptive_dlcbuilder
                export=prepare_adaptive_dlcbuilder if prepare_dlc else stage_reviewed_project_candidate
                path=export(preview,self.project,output_root=Path(folder))
                self.export_results.put((path,None))
            except Exception as exc:
                self.export_results.put((None,str(exc)))
        Thread(target=worker,daemon=True).start()
        self.after(100,self._poll_export)

    def _poll_export(self):
        try:
            path,error=self.export_results.get_nowait()
        except Empty:
            self.after(100,self._poll_export)
            return
        for button in (self.export_button,self.prepare_button,self.generate_button,self.audition_button,self.midi_button):
            button.configure(state="normal")
        self.audition_status.set(f"Candidate files not saved: {error}" if error else
                                 f"Candidate files saved: {path}. Not a playable package.")

    def _close(self):
        self.audition_stop.set()
        self.destroy()
