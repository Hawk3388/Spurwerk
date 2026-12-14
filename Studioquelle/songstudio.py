"""Spurwerk – eigenständiger Mehrspur-Editor für Gesang, Beats und Keyboard."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import math
import queue
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import numpy as np
import sounddevice as sd

from mischpult import Asset, Clip, KEYS, Mixer, RATE, ROLES, Track, chroma, from_file, load_project, save_project
from autoexport import export_mix
from einstellungen import Settings, export_types
import updates
from transport import Transport, devices, output_audio
from audacity_import import load_audacity

import melodie
import schnitt
from arrangement import Arrangement, CLIP_INSET, HEADER_BOTTOM, LEFT, ROW, RULER, timestamp
from oberflaeche import (BG, PAPER, INK, SOFT, DARK, GRID, LIGHT, ACCENT, SUB, FIELD,
                        EDGE, COLORS, ROLE_ICON, Artwork, style, button, label, rule, toggle, dark_titlebar)
AUDIO = [("Audiodateien", "*.wav *.mp3 *.flac *.ogg *.aif *.aiff *.opus"), ("Alle Dateien", "*.*")]
PROJECT = [("Spurwerk-Projekt", "*.songstudio")]
AUDACITY_SUFFIXES = (".aup4", ".aup3", ".aup")
PROJECT_SUFFIXES = (".songstudio", *AUDACITY_SUFFIXES)
OPEN_PROJECT = [
    ("Alle Projekte", " ".join("*" + ext for ext in PROJECT_SUFFIXES)),
    ("Audacity-Projekt", " ".join("*" + ext for ext in AUDACITY_SUFFIXES)),
    *PROJECT,
]


def clock(frame):
    seconds = max(frame, 0) / RATE
    return f"{int(seconds)//60:02}:{seconds%60:04.1f}"




class Studio(Arrangement):
    def __init__(self, root):
        self.root = root
        self.tracks = ()
        self.project_end = 0
        self.saved = self.tracks
        self.path = None
        self.import_name = None
        self.selected = -1
        self.undo_stack, self.redo_stack = [], []
        self.cursor = 0
        self.mixer, self.transport = Mixer(), Transport()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.results = queue.Queue()
        self.rev = 0
        self.rendering = False
        self.mix_rev = 0
        self.mix = np.zeros((0, 2), dtype="float32")
        self.key = 0
        self.analysis = {}
        self.pending = None
        self.loop = False
        self.busy = False
        self.closed = False
        self.init_arrangement()
        self.input_id = self.output_id = None
        self.channels = 1
        self.listen = True
        self.record_role = "Gesang"
        self.record_row = None
        self.record_view = None
        self.last_folder = str(Path.home())
        self.root.title("Spurwerk")
        self.root.geometry(f"{min(1320,root.winfo_screenwidth()-40)}x{min(840,root.winfo_screenheight()-90)}")
        self.root.minsize(940, 620)
        self.root.configure(bg=BG)
        icon = Path(__file__).with_name("songstudio.ico")
        if icon.exists():
            self.root.iconbitmap(str(icon))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.build()
        self.refresh()
        self.bind()
        self.root.after(50, self.tick)

    def bind(self):
        actions = {"<Control-s>": self.save, "<Control-Shift-S>": lambda: self.save(as_new=True),
                   "<Control-o>": self.open_project, "<Control-n>": self.new,
                   "<Control-comma>": self.settings,
                   "<Control-z>": self.undo, "<Control-y>": self.redo,
                   "<Control-Shift-Z>": self.redo, "<space>": self.play,
                   "<Home>": lambda: self.jump(0), "<End>": lambda: self.jump(self.duration()),
                   "<Escape>": self.escape, "<Delete>": lambda: self.range_edit("delete"),
                   "<BackSpace>": lambda: self.range_edit("delete"), "<Control-k>": lambda: self.range_edit("delete"),
                   "<Control-1>": lambda: self.zoom(.5), "<Control-3>": lambda: self.zoom(2),
                   "<Control-2>": lambda: self.set_view(self.cursor-5*RATE,10*RATE),
                   "<l>": self.toggle_loop, "<Control-f>": self.fit_project, "<Control-e>": self.fit_selection, "<r>": self.record}
        for _, _, key, action in self.commands:
            if key:
                actions["<Control-"+key+">"] = action
        for key, action in actions.items():
            def handler(event, act=action):
                if event.widget.winfo_toplevel() != self.root:
                    return
                kind = event.widget.winfo_class()
                if kind in ("Entry","TEntry","Text","TCombobox","Spinbox","TSpinbox"):
                    return
                if event.keysym == "space" and kind in ("Button","TButton","Checkbutton"):
                    return
                act()
                return "break"
            self.root.bind(key, handler)

    def escape(self):
        if self.transport.mode or self.pending:
            self.stop()
        else:
            self.drag = self.region = None
            self.draw()

    def jump(self, frame):
        if self.transport.mode == "record":
            return
        self.seek(frame)
        if not self.view_start <= frame < self.view_start+self.span():
            self.set_view(frame-self.span()/2,self.span())

    def tool(self, parent, symbol, action, help_text, bg=SUB):
        item=button(parent,"",action,bg,INK,self.art.icon(symbol))
        item.pack(side="left",padx=1)
        def hint(_):
            self._previous_status=self.status["text"]
            self.info(help_text)
        def restore(_):
            if self.status["text"]==help_text:
                self.info(self._previous_status)
        item.bind("<Enter>",hint)
        item.bind("<Leave>",restore)
        return item

    def build(self):
        r = self.root
        style(r)
        self.art = Artwork(r)
        icon = self.art.icon
        top = tk.Frame(r,bg=BG,padx=18,pady=11)
        top.pack(fill="x")
        brand = tk.Canvas(top,width=34,height=34,bg=BG,highlightthickness=0)
        brand.pack(side="left")
        for i,h in enumerate((5,14,24,12,19,7)):
            x=4+5*i
            brand.create_line(x,17-h/2,x,17+h/2,width=3,capstyle="round",
                              fill=(ACCENT,ACCENT,ACCENT,"#71dbe4","#7ac2ff","#b49aff")[i])
        label(top,"Spurwerk",16,INK,True).pack(side="left",padx=(8,18))
        rule(top,True).pack(side="left",fill="y",pady=6)
        button(top,"  Exportieren",self.export_dialog,ACCENT,BG,icon("export","dark")).pack(side="right",padx=(12,0))
        for text,fn,symbol in (("Speichern",self.save,"save"),
                               ("Instrumental laden",lambda:self.import_audio("Beat"),"beat"),
                               ("Projekt öffnen",self.open_project,"open"),("Neu",self.new,"new")):
            button(top,"  "+text,fn,BG,LIGHT,icon(symbol,"muted")).pack(side="right",padx=1)
        self.project_label=label(top,"",10,SOFT)
        self.project_label.pack(side="left",padx=16,fill="x",expand=True)
        rule(r).pack(fill="x")
        footer=tk.Frame(r,bg=BG,padx=16,pady=5)
        footer.pack(side="bottom",fill="x")
        self.format_label=label(footer,"44,1 kHz    /    Stereo",9,SOFT)
        self.format_label.pack(side="right")
        self.range_label=label(footer,"",9,ACCENT)
        self.range_label.pack(side="right",padx=16)
        self.status=label(footer,"Bereit",9,SOFT)
        self.status.pack(side="left",fill="x",expand=True,padx=(0,12))
        rule(r).pack(side="bottom",fill="x")
        transport=tk.Frame(r,bg=SUB,padx=14,pady=10)
        transport.pack(fill="x")
        self.tool(transport,"back",lambda:self.jump(0),"Zum Anfang   ·   Pos1")
        self.play_btn=button(transport,"  Abspielen",self.play,ACCENT,BG,icon("play","dark"))
        self.play_btn.pack(side="left",padx=4)
        self.tool(transport,"stop",self.stop,"Stopp   ·   Esc",FIELD)
        self.record_btn=button(transport,"  Aufnehmen",self.record,"#482934","#ffb5b4",icon("record","accent"))
        self.record_btn.pack(side="left",padx=(5,3))
        button(transport,"Eingang …",self.record_dialog,SUB,LIGHT).pack(side="left")
        self.loop_button=button(transport,"Loop",self.toggle_loop,FIELD,LIGHT)
        self.loop_style=self.loop_button.cget("style")
        self.loop_button.config(width=7,padding=(4,6))
        self.loop_button.pack(side="left",padx=(8,0))
        panel=tk.Frame(transport,bg=BG,padx=15,pady=2)
        panel.pack(side="left",padx=(13,8))
        self.timer=label(panel,"00:00.0",17,ACCENT,True)
        self.timer.config(font=("Cascadia Mono",17))
        self.timer.pack(side="left")
        self.total=label(panel,"",10,SOFT)
        self.total.pack(side="left",padx=(10,0))
        button(transport,"  Einstellungen",self.settings,SUB,LIGHT,icon("sliders","muted")).pack(side="right")
        rule(transport,True).pack(side="right",fill="y",padx=12,pady=3)
        self.meter=tk.Canvas(transport,width=98,height=18,bg=SUB,highlightthickness=0)
        self.meter.pack(side="right")
        self.meter_title=label(transport,"AUSGANG",8,SOFT,True)
        def size_meter(event):
            self.meter.config(width=98 if event.width>=1040 else 64)
            if event.width>=1080 and not self.meter_title.winfo_manager():
                self.meter_title.pack(side="right",padx=9)
            elif event.width<1080:
                self.meter_title.pack_forget()
        transport.bind("<Configure>",size_meter)
        rule(r).pack(fill="x")
        body=tk.Frame(r,bg=BG)
        body.pack(fill="both",expand=True)
        sidebar=tk.Frame(body,bg=PAPER,width=314)
        sidebar.pack(side="right",fill="y")
        sidebar.pack_propagate(False)
        self.fx_tab = False
        self.shown_track = -1
        self.side_view=tk.Canvas(sidebar,bg=PAPER,bd=0,highlightthickness=0)
        side_scroll=ttk.Scrollbar(sidebar,command=self.side_view.yview)
        def scroll_extent(lo,hi):
            side_scroll.set(lo,hi)
            if float(lo)>0 or float(hi)<.999:
                if not side_scroll.winfo_manager():
                    side_scroll.pack(side="right",fill="y",before=self.side_view)
            elif side_scroll.winfo_manager():
                side_scroll.pack_forget()
        self.side_view.configure(yscrollcommand=scroll_extent)
        self.side_view.pack(fill="both",expand=True)
        self.side=tk.Frame(self.side_view,bg=PAPER,padx=16,pady=14)
        anchor=self.side_view.create_window(0,0,anchor="nw",window=self.side)
        self.side.bind("<Configure>",lambda _:self.side_view.configure(scrollregion=self.side_view.bbox("all")))
        self.side_view.bind("<Configure>",lambda e:self.side_view.itemconfig(anchor,width=e.width))
        def scroll_inspector(e):
            if str(e.widget).startswith(str(self.side_view)) and self.side.winfo_height()>self.side_view.winfo_height():
                self.side_view.yview_scroll(-int(e.delta/120),"units")
        r.bind_all("<MouseWheel>",scroll_inspector,add="+")
        rule(body,True).pack(side="right",fill="y")
        editor=tk.Frame(body,bg=DARK)
        editor.pack(side="left",fill="both",expand=True)
        bar=tk.Frame(editor,bg=SUB,padx=12,pady=6)
        bar.pack(fill="x")
        self.add=button(bar,"  Spur hinzufügen",self.add_menu,FIELD,INK,icon("plus"))
        self.add.pack(side="left",padx=(0,10))
        self.undo_btn=self.tool(bar,"undo",self.undo,"Rückgängig   ·   Strg+Z")
        self.redo_btn=self.tool(bar,"redo",self.redo,"Wiederherstellen   ·   Strg+Y")
        for w,name in ((self.undo_btn,"undo"),(self.redo_btn,"redo")):
            w.configure(image=(icon(name,"light"),"disabled",icon(name,"disabled")))
        rule(bar,True).pack(side="left",fill="y",padx=8,pady=6)
        self.edit_tools={}
        for name,action in (("Teilen   ·   Strg+I","split"),("Ausschneiden   ·   Strg+X","cut"),
                            ("Kopieren   ·   Strg+C","copy"),("Einfügen   ·   Strg+V","paste")):
            w=self.tool(bar,action,lambda a=action:self.range_edit(a),name)
            w.configure(image=(icon(action),"disabled",icon(action,"disabled")),padding=(5,4))
            self.edit_tools[action]=w
        self.editor_bar(bar)
        self.hscroll=ttk.Scrollbar(editor,orient="horizontal",command=self.scroll_time)

        self.board=tk.Canvas(editor,bg=DARK,highlightthickness=0,takefocus=True)
        scroll=ttk.Scrollbar(editor,command=self.board.yview)
        def board_extent(lo,hi):
            scroll.set(lo,hi)
            if float(lo)>0 or float(hi)<.999:
                if not scroll.winfo_manager():
                    scroll.pack(side="right",fill="y",before=self.board)
            elif scroll.winfo_manager():
                scroll.pack_forget()
        self.board.configure(yscrollcommand=board_extent)
        self.board.pack(fill="both",expand=True)
        self.start_buttons = [
            button(self.board, "  Projekt öffnen", self.open_project, ACCENT, BG, icon("open","dark")),
            button(self.board, "  Beat laden", lambda:self.import_audio("Beat"), FIELD, INK, icon("beat")),
            button(self.board, "  Gesang laden", lambda:self.import_audio("Gesang"), FIELD, INK, icon("mic"))]
        self.board.bind("<Configure>",lambda _:self.draw())
        self.board.bind("<Button-1>",self.press)
        self.board.bind("<B1-Motion>",self.move)
        self.board.bind("<ButtonRelease-1>",self.release)
        self.board.bind("<Button-3>",self.context_menu)
        self.track_menu=tk.Menu(self.board,tearoff=False)
        self.track_commands(self.track_menu)
        self.board.bind("<MouseWheel>",lambda e:self.board.yview_scroll(-int(e.delta/120),"units"))
        self.board.bind("<Double-Button-1>",self.double_click)
        self.board.bind("<Motion>",self.pointer)
        self.board.bind("<Leave>",lambda _:self.clear_snap())
        self.board.bind("<Control-MouseWheel>",self.wheel_zoom)
        self.board.bind("<Shift-MouseWheel>",self.wheel_pan)
        for key,direction in (("Left",-1),("Right",1)):
            self.board.bind("<"+key+">",lambda e,d=direction:self.nudge(d,False))
            self.board.bind("<Shift-"+key+">",lambda e,d=direction:self.nudge(d,True))

    def settings(self):
        if self.editable():
            self.stop()
            Settings(self)

    def add_empty_track(self, channels, role=None):
        if not self.editable():
            return
        self.stop()
        kind = "Mono" if channels==1 else "Stereo"
        names = {t.name for t in self.tracks}
        number = 1
        while f"{kind} {number}" in names:
            number += 1
        track = Track.empty(f"{kind} {number}",channels)
        if role=="Keyboard":
            track = replace(track,role="Keyboard",name=f"Keyboard {number}")
        elif role=="Gesang":
            track = replace(track,tune=True,clarity=True,balance=True)
        i = len(self.tracks)
        self.change(self.tracks+(track,),i,location=((i,),None,self.cursor))
        self.board.yview_moveto(1)
        self.board.focus_set()
        self.info(f"{track.name} · Klicke an den Einsatz und dann auf Aufnehmen.")

    def add_menu(self):
        menu=getattr(self,"import_menu",None)
        if menu is None:
            menu=self.import_menu=tk.Menu(self.add,tearoff=False)
            self.track_commands(menu)
            menu.add_separator()
            rgb=menu.winfo_rgb(menu.cget("background"))
            icon_tone="dark" if sum(rgb)>3*32768 else "light"
            for role in ROLES:
                name="Instrumental / Beat" if role=="Beat" else role
                menu.add_command(label="  "+name,image=self.art.icon(ROLE_ICON[role],icon_tone),compound="left",
                                 command=lambda r=role:self.import_audio(r))
        try:
            menu.tk_popup(self.add.winfo_rootx(),self.add.winfo_rooty()+self.add.winfo_height())
        finally:
            menu.grab_release()

    def info(self, text):
        self.status.config(text=text)

    def error(self, exc):
        self.info("Vorgang angehalten.")
        messagebox.showerror("Spurwerk", str(exc), parent=self.root)

    def work(self, job, done, failed=None):
        def run():
            try:
                result = job()
                self.results.put((done, result))
            except Exception as exc:
                self.results.put((failed or self.error, exc))
        self.executor.submit(run)

    def task(self, text, job, done):
        self.busy = True
        self.info(text)
        def finish(result):
            self.busy = False
            done(result)
        def fail(exc):
            self.busy = False
            self.error(exc)
        self.work(job, finish, fail)

    def editable(self):
        if self.transport.mode == "record":
            self.info("Beende zuerst die Aufnahme mit Stopp.")
            return False
        if self.busy:
            self.info("Der aktuelle Dateivorgang läuft.")
            return False
        return True

    def snapshot(self):
        return self.tracks, self.selected, (self.rows, self.region, self.cursor)

    def change(self, tracks, selection=None, location=None):
        if not self.editable():
            return
        self.undo_stack.append(self.snapshot())
        del self.undo_stack[:-20]
        self.redo_stack.clear()
        selected = self.selected if selection is None else selection
        if location is None and (len(tracks) != len(self.tracks) or selected != self.selected):
            location = ((), None, self.cursor)
        self.install(tuple(tracks), selected, location)

    def install(self, tracks, selection, location=None):
        self.tracks = tracks
        tops = [RULER]
        for track in tracks:
            tops.append(tops[-1]+ROW+(52 if track.channels==2 else 0))
        self.row_tops = tuple(tops)
        self.clip_edges = tuple(sorted({edge for t in tracks for clip in t.clips
                                       for edge in (clip.offset,clip.end)}))
        self.project_end = self.clip_edges[-1] if self.clip_edges else 0
        self.selected = min(selection, len(tracks)-1)
        if location is not None:
            self.rows, self.region, self.cursor = location
        self.rows = tuple(i for i in self.rows if i < len(tracks))
        self.drag = None
        self.view_start = min(self.view_start,max(0,self.full_span()-self.span()))
        self.rev += 1
        self.refresh()
        self.render()

    def undo(self):
        if self.editable() and self.undo_stack:
            self.stop()
            self.redo_stack.append(self.snapshot())
            self.install(*self.undo_stack.pop())

    def redo(self):
        if self.editable() and self.redo_stack:
            self.stop()
            self.undo_stack.append(self.snapshot())
            self.install(*self.redo_stack.pop())

    def edit(self, **changes):
        if self.selected < 0 or not self.editable():
            return
        old = self.tracks[self.selected]
        if old.auto_mix and old.role=="Gesang":
            if "gain" in changes:
                changes["gain"]=min(24,max(-60,changes["gain"]+old.import_gain))
            if changes.keys() & {"key","tuning_mode"} or any(
                    changes.get(option) is False for option in ("tune","clarity","balance")):
                changes["auto_mix"]=False
            if changes.get("auto_mix") is False:
                old=replace(old,dry=False).preview()
                old=replace(old,dry=self.tracks[self.selected].dry,gain=min(24,max(-60,old.gain)))
        elif changes.get("auto_mix"):
            changes["import_gain"]=0.
        if all(getattr(old, k) == v for k, v in changes.items()):
            return
        tracks = list(self.tracks)
        tracks[self.selected] = replace(old, **changes)
        self.change(tracks)

    def render(self):
        if self.rendering or self.mix_rev == self.rev:
            return
        self.rendering = True
        revision, tracks = self.rev, self.tracks
        transport = self.transport
        playback = transport.mode == "play"
        fmt = (transport.rate, transport.out_channels) if playback else None
        def calculate():
            mix, key = self.mixer.render(tracks)
            live = output_audio(mix, *fmt) if fmt else None
            return mix, key, live, dict(self.mixer.analysis)
        def finished(result):
            self.rendering = False
            if revision != self.rev:
                self.render()
                return
            self.mix, self.key, live, self.analysis = result
            self.mix_rev = revision
            self.total.config(text="/  "+clock(len(self.mix)))
            if fmt and transport.mode == "play" and fmt == (transport.rate, transport.out_channels):
                limit = round(self.play_end * transport.rate / RATE) if self.play_end is not None else None
                transport.audio = live[:limit]
            self.key_hint()
            if self.pending:
                action, self.pending = self.pending, None
                action()
        def failed(exc):
            self.rendering = False
            if revision != self.rev:
                self.render()
            else:
                self.pending = None
                self.error(exc)
        self.work(calculate, finished, failed)

    def ready(self, action):
        if self.mix_rev == self.rev:
            action()
        else:
            self.pending = action
            self.info("Spuren werden für die Wiedergabe gemischt …")
            self.render()

    def choose_dirty(self, action):
        if not self.editable():
            return
        self.stop()
        if self.tracks != self.saved:
            choice = messagebox.askyesnocancel("Änderungen speichern?", "Möchtest du dein Spurwerk-Projekt speichern?", parent=self.root)
            if choice is None:
                return
            if choice:
                self.save(after=action)
                return
        action()

    def reset_project(self, tracks, path, import_name=None):
        self.undo_stack.clear()
        self.redo_stack.clear()
        chroma.cache_clear()
        melodie.clear_cache()
        self.path = path
        self.import_name = import_name
        tracks = tuple(tracks)
        self.saved = None if import_name else tracks
        self.view_start, self.view_span = 0, None
        self.install(tracks, 0 if tracks else -1, ((),None,0))
        self.info("Projekt geöffnet." if path else "Neues Projekt.")

    def new(self):
        self.choose_dirty(lambda: self.reset_project([], None))

    def open_project(self):
        if not self.editable():
            return
        path = filedialog.askopenfilename(parent=self.root, title="Projekt öffnen", filetypes=OPEN_PROJECT, initialdir=self.last_folder)
        if path:
            self.open_file(path)

    def open_file(self, path):
        if Path(path).suffix.lower() in PROJECT_SUFFIXES:
            self.choose_dirty(lambda: self.open_path(path))
        else:
            self.import_paths([path], "Beat")

    def open_path(self, path):
        self.last_folder = str(Path(path).parent)
        if Path(path).suffix.lower() in AUDACITY_SUFFIXES:
            def imported(result):
                tracks,notes = result
                self.reset_project(tracks,None,Path(path).stem)
                n = sum(t.auto_mix and not t.mute for t in tracks)
                self.info(f"Audacity-Import · {len(tracks)} Spuren · Automix beim Export für {n} Gesangsspur(en)."
                          if n else f"Audacity-Import · {len(tracks)} Spuren · Export mit den Spureinstellungen.")
                if notes:
                    messagebox.showinfo("Hinweise zum Audacity-Import","\n\n".join(notes),parent=self.root)
            self.task("Audacity-Spuren und Clips werden geladen …",lambda:load_audacity(path),imported)
            return
        self.task("Projekt wird geöffnet …", lambda: load_project(path), lambda tracks: self.reset_project(tracks, path))

    def save(self, as_new=False, after=None):
        if not self.editable():
            return
        path = None if as_new else self.path
        if not path:
            path = filedialog.asksaveasfilename(parent=self.root, title="Projekt speichern", initialdir=self.last_folder,
                                                initialfile=self.project_name()+".songstudio", filetypes=PROJECT, defaultextension=".songstudio")
        if not path:
            return
        if Path(path).suffix.lower()!=".songstudio":
            self.error("Bitte für das Spurwerk-Projekt die Dateiendung .songstudio verwenden.")
            return
        tracks = self.tracks
        def done(_):
            self.saved, self.path = tracks, path
            self.last_folder = str(Path(path).parent)
            self.refresh()
            self.info("Projekt gespeichert · " + Path(path).name)
            if after:
                after()
        self.task("Originalspuren und Einstellungen werden gespeichert …", lambda: save_project(path, tracks), done)

    def import_audio(self, role):
        if not self.editable():
            return
        title = "Instrumental laden" if role == "Beat" else role + " importieren"
        paths = filedialog.askopenfilenames(parent=self.root, title=title, filetypes=AUDIO, initialdir=self.last_folder)
        if any(Path(p).suffix.lower() in PROJECT_SUFFIXES for p in paths):
            if len(paths) == 1:
                self.open_file(paths[0])
            else:
                self.info("Bitte öffne ein Projekt einzeln über „Projekt öffnen“.")
        elif paths:
            self.import_paths(paths, role)

    def import_paths(self, paths, role):
        self.last_folder = str(Path(paths[0]).parent)
        def done(items):
            selection=self.selected if role=="Melodievorlage" and self.selected>=0 and self.tracks[self.selected].role=="Gesang" else len(self.tracks)
            self.change(self.tracks + tuple(items), selection)
            self.info(f"{len(items)} Spur(en) hinzugefügt.")
        self.task("Audiodateien werden eingelesen …", lambda: [from_file(p, role) for p in paths], done)

    def export_dialog(self):
        if not self.editable():
            return
        if not any(t.role!="Melodievorlage" and t.clips for t in self.tracks):
            self.info("Für den Export eine Musik- oder Gesangsspur hinzufügen.")
            return
        formats = export_types()
        path = filedialog.asksaveasfilename(parent=self.root, title="Mix exportieren", initialdir=self.last_folder,
                   initialfile=self.project_name(),
                   filetypes=formats, defaultextension=formats[0][1][1:])
        if path:
            tracks, cached = self.tracks, self.mix if self.rev == self.mix_rev else None
            def progress(message):
                if message.strip() and not message.lstrip().startswith("→"):
                    self.results.put((self.info, message.strip()))
            self.task("Mix wird exportiert …", lambda: export_mix(path, tracks, self.mixer, cached, progress),
                      lambda mode: self.info(f"{mode} exportiert · {path}"))

    def toggle_loop(self):
        if self.transport.mode=="record":
            return
        self.loop = not self.loop
        self.loop_button.configure(text="Loop an" if self.loop else "Loop",
                                   style=self.play_btn.cget("style") if self.loop else self.loop_style)
        if self.transport.mode=="play":
            self.transport.loop_start = round(self.transport.record_start*self.transport.rate/RATE) if self.loop else None
        self.info("Loop aktiv · Die Auswahl oder der Abschnitt ab dem Startpunkt wiederholt sich." if self.loop else "Loop aus.")

    def play(self):
        if self.transport.mode == "record":
            self.stop()
            return
        if not self.editable():
            return
        if self.transport.mode or self.pending:
            self.stop()
            return
        if not self.tracks:
            self.info("Füge zuerst eine Spur hinzu.")
            return
        def start():
            if not len(self.mix):
                self.info("Für die Wiedergabe eine Musik- oder Gesangsspur hinzufügen.")
                return
            self.play_end = self.region[1] if self.region else None
            start_frame = self.cursor
            if self.region:
                start_frame = self.region[0]
                if start_frame >= len(self.mix):
                    self.info("Die Auswahl liegt hinter dem hörbaren Mix.")
                    return
            elif start_frame >= len(self.mix):
                start_frame = 0
            try:
                self.clear_snap()
                self.transport.begin(self.mix[:self.play_end], start_frame, self.output_id, loop=self.loop)
                self.play_btn.config(text="  Stopp",image=self.art.icon("stop","dark"))
                self.info("Wiedergabe · Änderungen am Stimmklang sind im Mix hörbar.")
            except Exception as exc:
                self.error(exc)
        self.ready(start)

    def seek(self, frame):
        if self.transport.mode == "record":
            return
        was_playing = self.transport.mode == "play"
        if was_playing:
            self.stop(reveal=False)
        self.region = None
        self.cursor = max(0, frame)
        self.range_overlay()
        self.mark_cursor()
        if was_playing:
            self.play()

    def stop(self, reveal=True):
        self.pending = None
        mode = self.transport.mode
        if not mode:
            return
        samples = self.transport.stop()
        self.play_end = None
        self.play_btn.config(text="  Abspielen",image=self.art.icon("play","dark"))
        if mode == "record":
            self.cursor = self.transport.record_start
            row, self.record_row = self.record_row, None
            if self.record_view is not None:
                self.view_start,self.view_span = self.record_view
                self.record_view = None
            self.record_btn.configure(text="  Aufnehmen")
        if mode == "record" and samples is not None:
            tracks = list(self.tracks)
            asset = Asset(samples)
            note = ""
            if row is None:
                row = len(tracks)
                number = 1+sum(t.role==self.record_role for t in tracks)
                tracks.append(Track(asset,f"{self.record_role} {number}",self.record_role,len(samples),offset=self.cursor))
            else:
                target = tracks[row]
                end = self.cursor+len(samples)
                covered = tuple(schnitt.section(target.clips,self.cursor,end))
                if covered:
                    tracks.append(replace(target.with_clips(covered),name=target.name+" · vorheriger Take",mute=True,solo=False))
                    note = " · Überlappender Take auf stummer Spur gesichert"
                clip = Clip(asset,0,len(samples),0,target.name)
                tracks[row] = schnitt.splice(target,self.cursor,end,(clip,),len(samples))
            self.change(tracks,row,location=((row,), self.region, self.cursor))
            self.info(self.transport.warning or f"Aufnahme in {tracks[row].name} übernommen"+note)
        else:
            self.info("Angehalten.")
        if mode=="record" and samples is None:
            self.draw()
        if reveal and not self.view_start <= self.cursor < self.view_start+self.span():
            self.set_view(self.cursor-self.span()*.15,self.span())
        else:
            self.mark_cursor()



    def project_name(self):
        return Path(self.path).stem if self.path else self.import_name or "Neuer Song"

    def refresh(self):
        name = self.project_name()
        if self.tracks != self.saved:
            name += "  •"
        self.project_label.config(text=name[:32])
        self.root.title(name + " – Spurwerk")
        self.undo_btn.config(state="normal" if self.undo_stack else "disabled")
        self.redo_btn.config(state="normal" if self.redo_stack else "disabled")

        self.total.config(text="/  "+clock(self.duration()))
        self.inspector()
        self.draw()



    def welcome(self, width, height):
        """Empty timeline with native, keyboard-accessible entry points."""
        c = self.board
        cx, cy = width//2, height//2
        y = cy - 72
        for line in range(24):
            phase = line/23
            points = []
            for i in range(-130,131):
                u = i/130
                amp = (1-abs(u))**1.7
                v = math.sin(10*u+phase*3.4) + .43*math.sin(21*u-phase*3.2)
                points.extend((cx+u*min(300,width*.45), y+amp*(36*v+20*(phase-.5))))
            color = "#%02x%02x%02x"%(round(95+71*phase),round(226-86*phase),round(198+57*phase))
            c.create_line(*points,fill=color,width=1)
        c.create_text(cx,cy+18,text="Dein neuer Song",fill=INK,font=("Segoe UI",21,"bold"))
        c.create_text(cx,cy+58,text="Öffne ein Projekt oder starte mit einer Audiospur.",
                      fill=SOFT,font=("Segoe UI",11))
        for w,dx in zip(self.start_buttons,(-154,0,154)):
            w.place(x=cx+dx,y=cy+112,anchor="center",width=144,height=40)

    def draw(self):
        c=self.board
        c.delete("all")
        left,scale=self.geometry()
        width=max(c.winfo_width(),left+2)
        height=max(c.winfo_height(),self.row_tops[-1]+4)
        c.configure(scrollregion=(0,0,width-1,height))
        if not self.tracks:
            self.hscroll.pack_forget()
            self.range_overlay()
            self.mark_cursor()
            self.welcome(width,height)
            return
        for w in self.start_buttons:
            w.place_forget()
        ruler="#1c2332"
        c.create_rectangle(0,0,width,RULER,fill=ruler,outline="")
        c.create_rectangle(0,RULER,left,height,fill=SUB,outline="")
        c.create_text(16,RULER//2,text=f"SPUREN    {len(self.tracks):02d}",fill=SOFT,anchor="w",font=("Segoe UI",9))
        target = 90 / scale
        unit = 1 if target < RATE*.001 else RATE
        decade = 10 ** math.floor(math.log10(target/unit))
        spacing = max(1,next(s for s in (1,2,5,10) if s*decade >= target/unit)*decade*unit)
        for index in range(math.ceil(self.view_start/spacing), math.floor((self.view_start+self.span())/spacing)+1):
            frame = round(index*spacing)
            x = self.x_at(frame)
            if x < left:
                continue
            c.create_line(x,RULER-6,x,height,fill=GRID)
            tick = (str(frame)+" smp" if unit==1 else timestamp(frame) if spacing<RATE
                    else clock(frame))
            c.create_text(x+4,RULER//2,text=tick,fill=SOFT,anchor="w",font=("Cascadia Mono",8))
            gx=x+spacing*scale/2
            c.create_line(gx,RULER-4,gx,RULER,fill=SOFT)
        extent = max(self.full_span(),self.span())
        if extent>self.span() and not self.hscroll.winfo_manager():
            self.hscroll.pack(side="bottom",fill="x",padx=(LEFT,0),before=self.board)
        elif extent<=self.span() and self.hscroll.winfo_manager():
            self.hscroll.pack_forget()
        self.hscroll.set(self.view_start/extent,min(1,(self.view_start+self.span())/extent))
        for y in self.row_tops:
            c.create_line(0,y,width,y,fill="#2a3038")
        c.create_line(left,0,left,height,fill=EDGE)
        for i,t in enumerate(self.tracks):
            y,bottom=self.row_tops[i:i+2]
            color=COLORS[t.role]
            selected=i in self.selected_rows()
            row="#27334a" if selected else SUB
            c.create_rectangle(0,y+1,left-1,bottom-1,fill=row,outline="")
            c.create_rectangle(0,y+1,4 if selected else 2,bottom-1,fill=color,outline="")
            c.create_image(22,y+21,image=self.art.icon(ROLE_ICON[t.role],"light" if selected else "muted"))
            name=t.name if len(t.name)<18 else t.name[:14]+"…"
            c.create_text(40,y+21,text=name,fill=INK,anchor="w",font=("Segoe UI",10,"bold"))
            kind = "Mono" if t.channels==1 else "Stereo"
            c.create_text(13,y+43,text=f"{t.role} · {kind}",fill=color,anchor="w",font=("Segoe UI",9))
            if t.channels==2:
                caption="Referenz" if t.role=="Melodievorlage" else f"{t.gain:+.1f} dB"
                c.create_text(14,y+104,text=caption,fill=SOFT,anchor="w",font=("Segoe UI",9))
            if not t.clips and width-left>325:
                c.create_text(left+15,(y+bottom)//2,anchor="w",text="Zum Aufnehmen Startpunkt anklicken und R drücken",
                              fill=SOFT,font=("Segoe UI",10))
            wave_top=y+HEADER_BOTTOM
            band=(bottom-CLIP_INSET-wave_top)/t.channels
            for ch in range(t.channels):
                mid=wave_top+band*(ch+.5)
                c.create_line(left+1,mid,width,mid,fill=GRID)
                if t.channels==2:
                    c.create_text(left-8,mid,text=("L","R")[ch],fill=SOFT,anchor="e",font=("Segoe UI",9))
            buttons=((12,"Aus" if t.mute else "Aktiv",not t.mute),) if t.role=="Melodievorlage" else ((12,"Stumm",t.mute),(77,"Solo",t.solo))
            for x,txt,on in buttons:
                c.create_rectangle(x,y+58,x+54,y+77,fill=color if on else FIELD,outline=color if on else "#3c4861")
                c.create_text(x+27,y+67,text=txt,fill=BG if on else LIGHT,font=("Segoe UI",8))
            for clip in t.clips:
                self.draw_clip(clip,t,y,bottom-CLIP_INSET,selected)
        self.range_overlay()
        self.mark_cursor()

    def mark_cursor(self):
        self.board.delete("cursor")
        frame = self.transport.location() if self.transport.mode else self.cursor
        self.timer.config(text=timestamp(frame).zfill(9))
        x = self.x_at(frame)
        if self.transport.mode=="record" and self.record_row is not None:
            self.draw_recording(self.record_row,frame)
        if not self.tracks or x < LEFT or x > self.board.winfo_width():
            return
        self.board.create_line(x, 23, x, max(self.board.winfo_height(),self.row_tops[-1]),
                               fill=ACCENT, width=1, tags="cursor")
        self.board.create_polygon(x-5,21,x+5,21,x,28,fill=ACCENT,outline="",tags="cursor")



    def rename(self):
        t = self.tracks[self.selected]
        value = simpledialog.askstring("Spurname", "Name der Spur", initialvalue=t.name, parent=self.root)
        if value and value.strip():
            self.edit(name=value.strip())

    def trim(self, front):
        t = self.tracks[self.selected]
        j,clip = self.clip_at(self.selected,self.cursor)
        if clip is None or self.cursor <= clip.offset:
            self.info("Setze den Abspielkopf innerhalb des Clips an die Schnittstelle.")
            return
        clips = list(t.clips)
        lo,hi = (self.cursor,clip.end) if front else (clip.offset,self.cursor)
        clips[j], = schnitt.section((clip,),lo,hi)
        tracks = list(self.tracks)
        tracks[self.selected] = t.with_clips(clips)
        self.change(tracks)

    def section(self, text):
        row=tk.Frame(self.side,bg=PAPER)
        row.pack(fill="x",pady=(9,5))
        label(row,text.upper(),9,SOFT,True).pack(side="left",padx=(0,10))
        rule(row).pack(side="left",fill="x",expand=True)

    def explanation(self, text):
        msg=label(self.side,text,10,SOFT)
        msg.config(wraplength=258,justify="left")
        msg.pack(anchor="w",pady=(2,10))

    def show_fx(self, enabled):
        self.fx_tab = enabled
        self.side_view.yview_moveto(0)
        self.inspector()

    def shortcuts(self):
        p=self.side
        label(p,"Schnellstart",15,INK,True).pack(anchor="w",pady=(2,6))
        self.explanation("Für eine Aufnahme legst du zuerst eine leere Spur an.")
        for text,channels,symbol in (("Mono · Mikrofon",1,"mic"),("Stereo · Keyboard",2,"keys")):
            button(p,"  "+text,lambda n=channels:self.add_empty_track(n,"Keyboard" if n==2 else "Gesang"),FIELD,INK,
                   self.art.icon(symbol)).pack(fill="x",pady=(0,6))
        self.section("Tastenkürzel")
        for text,key in (("Start / Stopp","Leertaste"),("Loop","L"),("Aufnehmen","R"),("Teilen","Strg + I"),
                         ("Einzoomen","Strg + 1"),("Alles anzeigen","Strg + F"),("Rückgängig","Strg + Z")):
            row=tk.Frame(p,bg=PAPER)
            row.pack(fill="x",pady=4)
            label(row,text,10,LIGHT).pack(side="left")
            k=label(row,"  "+key+"  ",9,LIGHT,bg=FIELD)
            k.config(pady=3)
            k.pack(side="right")
        self.section("Melodievorlage")
        self.explanation("Eine Originalstimme gibt die Zieltöne vor und bleibt im Mix stumm.")
        button(p,"  Vorlage laden",lambda:self.import_audio("Melodievorlage"),SUB,INK,
               self.art.icon("guide","muted")).pack(fill="x")

    def inspector(self):
        p=self.side
        for w in p.winfo_children():
            w.destroy()
        self.hint=None
        if self.selected != self.shown_track:
            self.side_view.yview_moveto(0)
            self.shown_track=self.selected
        if not 0<=self.selected<len(self.tracks):
            self.shortcuts()
            return
        t=self.tracks[self.selected]
        header=tk.Frame(p,bg=PAPER)
        header.pack(fill="x")
        label(header,"SPUR  %02d" % (self.selected+1),9,SOFT,True).pack(side="left")
        label(header,"   /   "+("Mono" if t.channels==1 else "Stereo"),9,SOFT).pack(side="left")
        menu=tk.Menubutton(header,image=self.art.icon("more","muted"),bg=PAPER,fg=INK,relief="flat",
                           activebackground=FIELD,cursor="hand2",padx=4)
        menu.pack(side="right")
        options=tk.Menu(menu,tearoff=False)
        menu["menu"]=options
        options.add_command(label="Umbenennen …",command=self.rename)
        options.add_command(label="Anfang am Abspielkopf kürzen",command=lambda:self.trim(True))
        options.add_command(label="Ende am Abspielkopf kürzen",command=lambda:self.trim(False))
        options.add_separator()
        options.add_command(label="Spur entfernen",command=lambda:self.change(self.tracks[:self.selected]+self.tracks[self.selected+1:]))
        title=label(p,t.name,13,INK,True)
        title.config(wraplength=256,justify="left",cursor="hand2")
        title.bind("<Double-Button-1>",lambda e:self.rename())
        title.pack(anchor="w",pady=(2,9))
        row=tk.Frame(p,bg=PAPER)
        row.pack(fill="x",pady=(0,4))
        label(row,"Spurtyp",10,COLORS[t.role],True).pack(side="left")
        role=ttk.Combobox(row,state="readonly",values=ROLES,width=17,font=("Segoe UI",10))
        role.set(t.role)
        role.pack(side="right")
        role.bind("<<ComboboxSelected>>",lambda _:self.edit(role=role.get()))
        if t.role=="Melodievorlage":
            self.section("Tonhöhenkorrektur")
            self.switch("Vorlage deaktivieren","mute",t)
            self.explanation("Richte die Vorlage am Gesang aus. Ihre Noten steuern die Korrektur. Die Vorlage selbst bleibt stumm.")
            return
        gain=t.gain-t.import_gain if t.role=="Gesang" and t.auto_mix else t.gain
        base=t.import_gain if t.role=="Gesang" and t.auto_mix else 0
        self.slider("Pegel im Automix" if t.auto_mix and t.role=="Gesang" else "Lautstärke","gain",
                    gain,min(-36,math.floor(gain)),min(24-base,max(12,math.ceil(gain))),"dB")
        if t.role!="Gesang":
            self.section("Gesang hinzufügen")
            self.explanation("Die Musik gibt die Tonart vor. Die Stimmkorrektur bearbeitet nur Gesangsspuren.")
            button(p,"  Gesang laden",lambda:self.import_audio("Gesang"),FIELD,INK,self.art.icon("mic")).pack(fill="x",pady=(2,8))
            button(p,"  Mono-Spur anlegen",lambda:self.add_empty_track(1,"Gesang"),SUB,INK,self.art.icon("plus")).pack(fill="x")
            self.section("Schnitt")
            self.explanation("Ziehe oben am Clip, um ihn zu verschieben. Ziehe in der Wellenform, um einen Bereich zu markieren.")
            return
        tabs=tk.Frame(p,bg=BG,padx=3,pady=3)
        tabs.pack(fill="x",pady=(10,8))
        for text,fx in (("Stimme",False),("Effekte",True)):
            chosen=self.fx_tab==fx
            b=button(tabs,text,lambda f=fx:self.show_fx(f),FIELD if chosen else BG,ACCENT if chosen else SOFT)
            b.configure(padding=(9,5))
            b.pack(side="left",expand=True,fill="x")
        self.switch("Original anhören","dry",t)
        if t.dry:
            self.explanation("Alle Stimmeffekte sind beim Abspielen und Exportieren aus.")
        if self.fx_tab:
            self.section("Raum und Breite")
            self.slider("Stereo-Hall","hall",t.hall,0,100,"%")
            self.explanation("Weicher Hall mit 30 ms Vorverzögerung.")
            self.slider("Chor","choir",t.choir,0,100,"%")
            self.explanation("Vier Stimmen im Stereobild.")
            self.switch("Kurzer Raum","room",t)
            self.section("Effektvorgaben")
            for text,hall,choir in (("Intim",12,0),("Breiter Refrain",27,45),("Große Bühne",52,26)):
                active=(hall,choir)==(t.hall,t.choir) and not t.room and not t.dry
                button(p,text,lambda h=hall,c=choir:self.edit(hall=h,choir=c,room=False,dry=False),
                       FIELD if active else SUB,ACCENT if active else LIGHT).pack(fill="x",pady=2)
            button(p,"Effekte zurücksetzen",lambda:self.edit(hall=0,choir=0,room=False),PAPER,SOFT).pack(fill="x",pady=4)
            return
        self.switch("Automix beim Export","auto_mix",t)
        if t.auto_mix:
            self.explanation("Beim Export werden Klang und Pegel an die Vorlage angepasst." if any(v.role=="Melodievorlage" and v.clips and not v.mute for v in self.tracks) else "Tonhöhe und Pegel folgen der Begleitung.")
        self.section("Tonhöhe")
        presets=tk.Frame(p,bg=SUB,padx=3,pady=3)
        presets.pack(fill="x",pady=(2,7))
        for name,strength in (("Natürlich",65),("Pop",76),("Hart",100)):
            chosen=not t.dry and (t.tune or t.auto_mix) and t.strength==strength
            item=button(presets,name,lambda s=strength:self.edit(
                tune=True,clarity=True,balance=True,dry=False,strength=s),
                "#204741" if chosen else SUB,ACCENT if chosen else LIGHT)
            item.config(padding=(6,4))
            item.pack(side="left",expand=True,fill="x")
        v=t.preview() if not t.dry else replace(t,dry=False).preview()
        self.switch("Tonhöhe korrigieren","tune",v)
        if v.tune:
            self.slider("Stärke","strength",t.strength,0,100,"%")
            self.switch("Melodie folgen","tuning_mode",v)
            keybox=ttk.Combobox(p,state="readonly",values=("Tonart automatisch",)+KEYS,font=("Segoe UI",10))
            keybox.current(v.key+1)
            keybox.pack(fill="x",pady=(6,1))
            keybox.bind("<<ComboboxSelected>>",lambda _:self.edit(key=keybox.current()-1))
            self.hint=label(p,"",9,SOFT)
            self.hint.config(wraplength=258,justify="left")
            self.hint.pack(anchor="w",pady=(3,2))
            self.key_hint()
        self.section("Klang")
        self.switch("Stimme klarer","clarity",v)
        self.switch("Pegel zur Musik","balance",v)
        if v.tuning_mode=="music":
            button(p,"  Melodievorlage laden",lambda:self.import_audio("Melodievorlage"),SUB,LIGHT,
                   self.art.icon("guide","muted")).pack(fill="x",pady=(8,0))

    def switch(self,title,field,t):
        mode=field=="tuning_mode"
        on=(t.tuning_mode=="music") if mode else getattr(t,field)
        def change():
            value=("scale" if on else "music") if mode else not on
            self.edit(**{field:value})
        toggle(self.side,title,on,change).pack(fill="x",pady=3)

    def slider(self,title,field,value,low,high,unit):
        row=tk.Frame(self.side,bg=PAPER)
        row.pack(fill="x",pady=(7,0))
        label(row,title,10,LIGHT).pack(side="left")
        readout=label(row,f"{value:.0f} {unit}",9,ACCENT,True)
        readout.pack(side="right")
        rail=tk.Canvas(self.side,height=20,bg=PAPER,highlightthickness=1,
                       highlightbackground=PAPER,highlightcolor=SOFT,takefocus=True,cursor="hand2")
        rail.pack(fill="x")
        def draw(v):
            rail.delete("all")
            end=max(12,rail.winfo_width()-8)
            x=7+(end-7)*(v-low)/(high-low)
            rail.create_line(7,10,end,10,fill=FIELD,width=4,capstyle="round")
            rail.create_line(7,10,x,10,fill=ACCENT,width=4,capstyle="round")
            rail.create_oval(x-5,5,x+5,15,fill=INK,outline="")
            readout.config(text=f"{v:.0f} {unit}")
        def at(x):
            return round(low+(high-low)*max(0,min(1,(x-7)/max(1,rail.winfo_width()-15))))
        rail.bind("<Configure>",lambda _:draw(value))
        rail.bind("<Button-1>",lambda e:(rail.focus_set(),draw(at(e.x))))
        rail.bind("<B1-Motion>",lambda e:draw(at(e.x)))
        rail.bind("<ButtonRelease-1>",lambda e:self.edit(**{field:at(e.x)}))
        rail.bind("<Left>",lambda _:self.edit(**{field:max(low,value-1)}))
        rail.bind("<Right>",lambda _:self.edit(**{field:min(high,value+1)}))

    def key_hint(self):
        if self.hint is None or not 0<=self.selected<len(self.tracks):
            return
        t=self.tracks[self.selected]
        if self.mix_rev!=self.rev:
            self.hint.config(text="Tonhöhen werden analysiert …")
            return
        key=self.key if t.key<0 or t.auto_mix else t.key
        lines=[KEYS[key] if key else "Chromatisch"]
        if t.dry:
            lines.append("Original aktiv")
        elif (t.tuning_mode=="music" or t.auto_mix) and t in self.analysis:
            local,guide,voiced=self.analysis[t]
            if guide:
                lines.append(f"Vorlage {round(100*guide/voiced)} %")
            if local:
                lines.append(f"Instrumental {round(100*local/voiced)} %")
            if not (guide or local):
                lines.append("Tonart als Ziel")
        self.hint.config(text="  ·  ".join(lines))

    def record(self):
        if self.transport.mode=="record":
            self.stop()
            return
        if not self.editable():
            return
        self.stop()
        if self.selected<0:
            self.record_dialog()
            return
        try:
            device = self.input_id if self.input_id is not None else sd.default.device[0]
            if device is None or device<0:
                self.record_dialog()
                return
            self.begin_recording(device,self.selected)
        except Exception as exc:
            self.error(exc)

    def begin_recording(self, input_id, row):
        frame = self.cursor
        target = self.tracks[row] if row is not None else None
        channels = target.channels if target else self.channels
        def begin():
            if target is not None and (self.selected!=row or self.tracks[row] is not target):
                self.info("Zielspur geändert. Starte die Aufnahme erneut.")
                return
            try:
                self.clear_snap()
                self.transport.begin(self.mix,frame,self.output_id,input_id,channels,self.listen)
            except Exception as exc:
                self.error(f"{exc}\n\nÜber „Eingang …“ kannst du das Aufnahmegerät wählen.")
                return
            self.record_row = row
            self.record_view = (self.view_start,self.view_span)
            self.view_span = self.span()
            self.record_btn.configure(text="  Stopp")
            name = target.name if target else self.record_role
            self.info(f"Aufnahme läuft · {name} · Start bei {timestamp(frame)}")
        if self.listen:
            self.ready(begin)
        else:
            begin()

    def record_dialog(self):
        if not self.editable():
            return
        self.stop()
        row = self.selected if self.selected>=0 else None
        target = self.tracks[row] if row is not None else None
        try:
            devs = devices()
        except Exception as exc:
            self.error(exc)
            return
        ins = [(i,n,d) for i,n,d in devs if d["max_input_channels"]]
        outs = [(i,n,d) for i,n,d in devs if d["max_output_channels"]]
        if not ins:
            self.error("Windows meldet keinen Audioeingang. Prüfe Mikrofon oder Line-In und öffne die Aufnahme erneut.")
            return
        dlg=tk.Toplevel(self.root)
        dlg.title("Aufnehmen")
        if sys.platform=="win32":
            dlg.after_idle(lambda:dark_titlebar(dlg) if dlg.winfo_exists() else None)
        dlg.configure(bg=BG,padx=20,pady=16)
        dlg.transient(self.root)
        dlg.resizable(False,False)
        dlg.grab_set()
        def combo(title, choices):
            label(dlg,title,10,INK,True).pack(anchor="w",pady=(6,3))
            w=ttk.Combobox(dlg,state="readonly",values=choices,width=57)
            w.pack(fill="x")
            return w
        if target:
            label(dlg,"Aufnahme in "+target.name,12,INK,True).pack(anchor="w")
            role=tk.StringVar(dlg,value=target.role)
        else:
            role=combo("Neue Spur", ("Gesang","Keyboard"))
            role.set(self.record_role)
        source=combo("Eingang", [n for _,n,_ in ins])
        channel=combo("Kanäle", ("Mono","Stereo"))
        dest=combo("Ausgang für die Begleitung", [n for _,n,_ in outs])
        default_in, default_out = sd.default.device
        def pick(box, options, idx):
            match=next((k for k,(i,_,_) in enumerate(options) if i==idx), None)
            if match is not None:
                box.current(match)
            elif options:
                box.current(0)
        pick(dest,outs,self.output_id if self.output_id is not None else default_out)
        def set_channels(*_):
            j=source.current()
            stereo=j>=0 and ins[j][2]["max_input_channels"]>=2
            if target:
                channel.config(values=("Mono","Stereo"),state="disabled")
                channel.current(target.channels-1)
            else:
                channel.config(values=("Mono","Stereo") if stereo else ("Mono",))
                channel.current(1 if stereo and role.get()=="Keyboard" else 0)
            if j>=0 and outs:
                host = ins[j][2]["hostapi"]
                current = dest.current()
                if current < 0 or outs[current][2]["hostapi"] != host:
                    same = [(k, i) for k,(i,_,dev) in enumerate(outs) if dev["hostapi"] == host]
                    if same:
                        preferred = sd.query_hostapis(host)["default_output_device"]
                        dest.current(next((k for k,i in same if i==preferred), same[0][0]))
        def set_source(*_):
            if role.get()=="Keyboard":
                line=next((k for k,(_,name,_) in enumerate(ins) if any(s in name.lower() for s in ("line in","line-in","line input","line eingang","line-eingang"))),None)
                if line is None:
                    source.set("")
                else:
                    source.current(line)
            else:
                pick(source,ins,self.input_id if self.input_id is not None else default_in)
            set_channels()
        if not target:
            role.bind("<<ComboboxSelected>>",set_source)
        source.bind("<<ComboboxSelected>>",set_channels)
        set_source()
        if self.input_id is not None:
            pick(source,ins,self.input_id)
            set_channels()
            if not target and self.channels==2 and len(channel["values"])==2:
                channel.current(1)
        backing=tk.BooleanVar(value=self.listen and bool(outs))
        tk.Checkbutton(dlg,text="Vorhandene Spuren beim Aufnehmen hören",variable=backing,bg=BG,
                       fg=INK,selectcolor=FIELD,activebackground=BG,activeforeground=INK,
                       anchor="w").pack(fill="x",pady=(10,0))
        hint=label(dlg,"Verbinde LINE OUT oder PHONES am Keyboard mit LINE IN.\nDen Eingang kannst du auch ohne Begleitung aufnehmen.",9,SOFT)
        hint.config(justify="left")
        hint.pack(anchor="w",pady=8)
        def start():
            if source.current()<0 or (backing.get() and dest.current()<0):
                hint.config(text="Wähle den angeschlossenen Ein- und Ausgang.",fg=ACCENT)
                return
            if channel.current()+1 > ins[source.current()][2]["max_input_channels"]:
                hint.config(text="Für diese Stereo-Spur einen Eingang mit zwei Kanälen wählen.",fg=ACCENT)
                return
            self.input_id=ins[source.current()][0]
            self.output_id=outs[dest.current()][0] if dest.current()>=0 else None
            if not target:
                self.record_role=role.get()
            self.channels=channel.current()+1
            self.listen=backing.get()
            dlg.destroy()
            self.begin_recording(self.input_id,row)
        actions=tk.Frame(dlg,bg=BG)
        actions.pack(fill="x")
        button(actions,"Aufnahme starten",start,ACCENT,BG,self.art.icon("record","dark")).pack(side="right")
        button(actions,"Abbrechen",dlg.destroy).pack(side="right",padx=8)
        dlg.bind("<Escape>",lambda _:dlg.destroy())

    def tick(self):
        if self.closed:
            return
        while not self.results.empty():
            callback, result = self.results.get()
            callback(result)
            if self.closed:
                return
        if self.transport.mode:
            frame = self.transport.location()
            if self.transport.mode=="play" and self.loop and self.view_span and frame < self.view_start:
                self.set_view(frame-self.view_span*.05,self.view_span)
            if self.transport.mode=="record" and self.view_span and frame>=self.view_start+self.view_span:
                self.view_start = frame-self.view_span//8
                self.draw()
            elif (self.transport.mode=="play" and self.view_span is not None
                    and self.view_start+self.span() <= frame < self.duration()
                    and frame < (self.play_end or self.duration())):
                self.set_view(frame-self.span()*.05,self.span())
            else:
                self.mark_cursor()
            if self.transport.finished.is_set():
                self.stop()
        self.paint_meter()
        self.root.after(50,self.tick)

    def paint_meter(self):
        mode=self.transport.mode
        peaks=self.transport.input_peaks if mode=="record" else self.transport.output_peaks if mode=="play" else (0.,0.)
        steps=tuple(int(np.clip((20*np.log10(max(.001,float(v)))+54)/54,0,1)*16) for v in peaks)
        state=(mode,steps,self.meter["width"])
        if state==getattr(self,"meter_state",None):
            return
        self.meter_state=state
        self.meter_title.config(text="EINGANG" if mode=="record" else "AUSGANG")
        self.meter.delete("all")
        for ch,level in enumerate(steps):
            for i in range(16):
                tint=("#82c7a6" if i<12 else ACCENT if i<15 else "#f37873") if i<level else "#363e47"
                step=max(1,int(self.meter["width"])//16)
                self.meter.create_rectangle(step*i,2+ch*8,step*i+step-2,7+ch*8,fill=tint,outline="")

    def close(self, update=None):
        if self.busy:
            self.info("Der Dateivorgang wird abgeschlossen. Danach kannst du schließen.")
            return
        if self.transport.mode=="record":
            self.stop()
        def finish():
            if update is not None:
                try:
                    updates.install(update)
                except (OSError, ValueError) as exc:
                    self.error(updates.error_message(exc))
                    return
            self.closed=True
            self.executor.shutdown(wait=False,cancel_futures=True)
            self.root.destroy()
        self.choose_dirty(finish)


def main():
    updates.remove_installed_setup()
    root=tk.Tk()
    app=Studio(root)
    if len(sys.argv)>1:
        root.after_idle(lambda: app.open_file(sys.argv[1]))
    root.mainloop()


if __name__=="__main__":
    main()

