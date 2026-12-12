"""Candidate-only desktop preview; no install, export, or playback authority."""
from __future__ import annotations

from pathlib import Path
from queue import Empty,Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk

from .adaptive_preview import MODES,preview_project,preview_rows
from .score_source import ArrangementRole


class AdaptivePreviewWindow(tk.Toplevel):
    def __init__(self,parent: tk.Misc,project: Path):
        super().__init__(parent)
        self.project=project
        self.title("Adaptive arrangement preview")
        self.geometry("780x540")
        self.minsize(600,420)
        self.mode=tk.StringVar(value=MODES[0])
        self.source=tk.StringVar(value="rhythm")
        self.capo=tk.StringVar(value="Auto")
        self.region=tk.StringVar(value="0-7")
        self.status=tk.StringVar(value="Candidate only. Original song unchanged. Playback/export unavailable.")
        controls=ttk.Frame(self,padding=12)
        controls.pack(fill="x")
        for i,(label,var,values) in enumerate((
            ("Style",self.mode,MODES),("Source role",self.source,("rhythm","lead")),
            ("Output capo (cowboy/fingerstyle)",self.capo,("Auto",*(str(i) for i in range(8)))),
            ("Region (CAGED/lead/bass)",self.region,("0-7","5-12","10-17","12-24")),
        )):
            ttk.Label(controls,text=label).grid(row=i,column=0,sticky="w",padx=4,pady=3)
            ttk.Combobox(controls,textvariable=var,values=values,state="readonly").grid(
                row=i,column=1,sticky="ew",padx=4,pady=3)
        controls.columnconfigure(1,weight=1)
        self.generate_button=ttk.Button(controls,text="Generate candidate preview",command=self._generate)
        self.generate_button.grid(row=4,column=1,sticky="e",pady=6)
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

    def _generate(self):
        self.generate_button.configure(state="disabled")
        self.status.set("Generating review-required candidate...")
        self.tree.delete(*self.tree.get_children())
        mode=self.mode.get()
        role=ArrangementRole(self.source.get())
        capo=None if self.capo.get()=="Auto" else int(self.capo.get())
        low,high=map(int,self.region.get().split("-"))
        # Never access Tk from the worker thread; send only a result to the queue.
        def worker():
            try:
                self.results.put(preview_project(self.project,source_role=role,mode=mode,
                                                 capo=capo,low_fret=low,max_fret=high))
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
        if result.draft.blocker:
            self.status.set(f"Blocked: {result.draft.blocker}. No candidate generated.")
            return
        self.status.set(f"{result.mode}: {result.original_note_count} original notes; "
                        f"{result.candidate_event_count} candidate events. "
                        "Showing up to 200 events. Review required; no export.")
        for row in preview_rows(result):
            self.tree.insert("","end",values=row)