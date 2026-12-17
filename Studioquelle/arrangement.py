"""Auswahl, Clipbearbeitung und horizontaler Ausschnitt der Zeitleiste."""
import math
from bisect import bisect_left, bisect_right
from dataclasses import replace
import tkinter as tk

import numpy as np

import schnitt
from mischpult import RATE
from oberflaeche import Dropdown, ACCENT, COLORS, DARK, EDGE, FIELD, INK, LIGHT, SOFT, button, label

LEFT, ROW, RULER = 182, 96, 32
CLIP_INSET, HEADER_BOTTOM = 1, 21
SNAP_PIXELS = 8


def timestamp(frame):
    millis = round(frame * 1000 / RATE)
    return f"{millis//60000}:{millis//1000%60:02}.{millis%1000:03}"


class Arrangement:
    def init_arrangement(self):
        self.region = None
        self.rows = ()
        self.clipboard = None
        self.view_start = 0
        self.view_span = None
        self.play_end = None
        self.drag = None
        self.clip_edges = ()
        self.row_tops = (RULER,)
        self.snap_enabled = tk.BooleanVar(master=self.root, value=True)

    def editor_bar(self, bar):
        menu_button = button(bar, "Bearbeiten  ▾", None, FIELD, INK)
        menu_button.pack(side="left",padx=(4,0))
        menu = self.edit_menu = Dropdown(menu_button, self.menu_state)
        self.commands = (
            ("Alles auswählen", "Strg+A", "a", self.select_all),
            ("Kopieren", "Strg+C", "c", lambda: self.range_edit("copy")),
            ("Ausschneiden", "Strg+X", "x", lambda: self.range_edit("cut")),
            ("Einfügen", "Strg+V", "v", lambda: self.range_edit("paste")),
            ("Löschen und Lücke schließen", "Entf", None, lambda: self.range_edit("delete")),
            ("Löschen und Lücke lassen", "Strg+Alt+K", "Alt-k", lambda: self.range_edit("gap")),
            ("An Auswahlgrenzen teilen", "Strg+I", "i", lambda: self.range_edit("split")),
            ("Auf Auswahl zuschneiden", "Strg+T", "t", lambda: self.range_edit("trim")),
            ("Auf neue Spur duplizieren", "Strg+D", "d", lambda: self.range_edit("duplicate")),
        )
        for title, hotkey, _, action in self.commands:
            menu.add_command(label=title, accelerator=hotkey, command=action)
        menu.add_separator()
        menu.add_command(label="Rückgängig", accelerator="Strg+Z", command=self.undo)
        menu.add_command(label="Wiederherstellen", accelerator="Strg+Y", command=self.redo)
        menu.add_separator()
        self.track_commands(menu)
        menu.add_checkbutton(label="An Clipgrenzen einrasten",variable=self.snap_enabled,command=self.clear_snap)
        menu.add_separator()
        menu.add_command(label="Ganzes Projekt anzeigen",accelerator="Strg+F",command=self.fit_project)
        menu.add_command(label="Auswahl vergrößern",accelerator="Strg+E",command=self.fit_selection)
        zoom = tk.Frame(bar, bg=bar["bg"])
        self.zoom_items={}
        zoom.pack(side="right")
        for title, action in (("−", lambda: self.zoom(2)), ("+", lambda: self.zoom(.5)),
                              ("Gesamt", self.fit_project), ("Auswahl", self.fit_selection)):
            w = button(zoom, title, action, FIELD, INK)
            w.configure(padding=(7,3))
            self.zoom_items[title]=w
        self.edit_anchor=menu_button
        self.edit_bar=bar
        bar.bind("<Configure>",lambda _:self.show_edit_tools())
        self.show_edit_tools()

    def show_edit_tools(self):
        # Keep the transport still when the time selection changes.
        width=self.edit_bar.winfo_width()
        for title,w in self.zoom_items.items():
            visible = title in ("+","−") or (width>=1080 and (title=="Gesamt" or self.region))
            if visible and not w.winfo_manager():
                w.pack(side="left",padx=2)
            elif not visible and w.winfo_manager():
                w.pack_forget()
        for key,w in self.edit_tools.items():
            visible=width>=1210 and (self.region or (key=="paste" and self.clipboard))
            if visible and not w.winfo_manager():
                w.pack(side="left",before=self.edit_anchor,padx=1)
            elif not visible and w.winfo_manager():
                w.pack_forget()

    def menu_state(self):
        for i, (_, _, key, _) in enumerate(self.commands):
            enabled = bool(self.region)
            if key == "v":
                enabled = self.clipboard is not None
            elif key in ("i","a"):
                enabled = bool(self.tracks)
            self.edit_menu.entryconfigure(i,state="normal" if enabled else "disabled")
        for index,stack in ((len(self.commands)+1,self.undo_stack),(len(self.commands)+2,self.redo_stack)):
            self.edit_menu.entryconfigure(index,state="normal" if stack else "disabled")

    def track_commands(self, menu):
        menu.add_command(label="Mono-Spur hinzufügen",command=lambda:self.add_empty_track(1))
        menu.add_command(label="Stereo-Spur hinzufügen",command=lambda:self.add_empty_track(2))
        menu.add_separator()
        self.instrument_commands(menu)

    def context_menu(self, event):
        if not self.editable():
            return
        x = event.x_root-self.board.winfo_rootx()
        i = self.row_at(event.y_root-self.board.winfo_rooty())
        self.board.focus_set()
        menu = self.edit_menu
        if not 0 <= i < len(self.tracks) or x < LEFT:
            menu = self.track_menu
        elif not (i in self.selected_rows() and self.region and self.region[0] <= self.frame_at(x) < self.region[1]):
            self.stop(reveal=False)
            self.selected, self.rows = i,(i,)
            self.cursor, self.region = self.selection_frame(x),None
            self.inspector()
            self.draw()
        menu.tk_popup(event.x_root,event.y_root)

    def selected_rows(self):
        return self.rows or ((self.selected,) if self.selected >= 0 else ())

    def select_all(self):
        if self.tracks and self.editable():
            self.stop()
            self.rows = tuple(range(len(self.tracks)))
            self.region = (0, self.duration()) if self.duration() else None
            self.cursor = 0
            self.draw()

    def range_edit(self, action):
        if not self.editable():
            return
        rows = self.selected_rows()
        if action == "paste" and not self.clipboard:
            self.info("Kopiere zuerst einen Zeitbereich mit Strg+C oder Strg+X.")
            return
        if action not in ("paste", "split") and (not self.region or not rows):
            self.info("Ziehe in der Wellenform, um einen Zeitbereich auszuwählen.")
            return
        self.stop()
        lo, hi = self.region or (self.cursor, self.cursor)
        tracks = list(self.tracks)
        region = self.region
        if action in ("copy", "cut"):
            self.clipboard = schnitt.copy_range(tracks, rows, lo, hi)
            self.edit_tools["paste"].config(state="normal")
            self.show_edit_tools()
            if action == "copy":
                self.info(f"{timestamp(hi-lo)} aus {len(rows)} Spur(en) kopiert.")
                return
        if action == "paste":
            try:
                tracks, rows = schnitt.paste(tracks, rows, lo, hi, self.clipboard)
            except ValueError as exc:
                self.info(str(exc))
                return
            region = (lo, lo+self.clipboard.length)
        elif action == "duplicate":
            first = len(tracks)
            for i in rows:
                original = tracks[i]
                duplicate = original.with_clips(schnitt.section(original.clips, lo, hi))
                tracks.append(replace(duplicate,name=original.name+" (Kopie)"))
            rows = tuple(range(first, len(tracks)))
        else:
            for i in rows:
                track = tracks[i]
                if action == "split":
                    tracks[i] = schnitt.split(track, (lo, hi))
                elif action == "trim":
                    tracks[i] = track.with_clips(schnitt.section(track.clips, lo, hi))
                else:
                    gap = hi-lo if action == "gap" else 0
                    tracks[i] = schnitt.splice(track, lo, hi, length=gap)
            if action in ("cut", "delete"):
                region = None
        if tuple(tracks) == self.tracks:
            self.info("An dieser Stelle gibt es nichts zu bearbeiten.")
            return
        self.change(tracks, rows[0], location=(rows, region, lo))
        messages = dict(cut="Ausgeschnitten", paste="Eingefügt", delete="Gelöscht", gap="Bereich entfernt",
                        trim="Zugeschnitten", split="Clip geteilt", duplicate="Auswahl dupliziert")
        self.info(messages[action] + " · Strg+Z macht den Schnitt rückgängig.")

    def duration(self):
        return self.project_end

    def nudge(self, direction, extend):
        if not self.editable() or not self.tracks:
            return "break"
        self.stop()
        step = max(1, round(1/self.geometry()[1]))
        if extend:
            lo,hi = self.region or (self.cursor,self.cursor)
            if direction < 0:
                lo = max(0,lo-step)
                edge = lo
            else:
                hi += step
                edge = hi
            self.region = (lo,hi) if lo<hi else None
            self.cursor = lo
        else:
            if self.region:
                self.cursor = self.region[0 if direction<0 else 1]
                self.region = None
            else:
                self.cursor = max(0,self.cursor+direction*step)
            edge = self.cursor
        if not self.view_start <= edge <= self.view_start+self.span():
            self.set_view(edge-self.span()/2,self.span())
        else:
            self.draw()
        return "break"

    def wheel_zoom(self, event):
        self.zoom(.5 if event.delta>0 else 2,event.x)
        return "break"

    def wheel_pan(self, event):
        self.scroll_time("scroll",-1 if event.delta>0 else 1,"units")
        return "break"

    def full_span(self):
        extent = max(self.duration(), self.cursor, self.region[1] if self.region else 0)
        if self.transport.mode=="record" and self.view_span is not None:
            extent = max(extent,self.view_start+self.view_span)
        return max(RATE if self.duration() else 15*RATE, math.ceil(extent*1.03))

    def span(self):
        if self.view_span is None and self.drag and self.drag[0]=="range":
            return self.drag[3]
        return self.view_span or self.full_span()

    def geometry(self):
        return LEFT, max(1, self.board.winfo_width()-LEFT-2) / self.span()

    def frame_at(self, x):
        return max(0, round(self.view_start+(x-LEFT)/self.geometry()[1]))

    def x_at(self, frame):
        return LEFT+(frame-self.view_start)*self.geometry()[1]

    def snap_edge(self, x):
        if not self.snap_enabled.get() or not self.clip_edges or x < LEFT:
            return None
        frame = self.frame_at(x)
        index = bisect_left(self.clip_edges,frame)
        neighbors = self.clip_edges[max(0,index-1):index+1]
        visible = (edge for edge in neighbors if self.view_start <= edge <= self.view_start+self.span())
        nearest = min(visible,key=lambda edge:abs(self.x_at(edge)-x),default=None)
        if nearest is not None and abs(self.x_at(nearest)-x) <= SNAP_PIXELS:
            return nearest
        return None

    def selection_frame(self, x):
        edge = self.snap_edge(x)
        return self.frame_at(x) if edge is None else edge

    def clear_snap(self):
        self.board.delete("snap")

    def snap_guide(self, x):
        self.clear_snap()
        edge = self.snap_edge(x)
        if edge is not None:
            pos = self.x_at(edge)
            self.board.create_line(pos,RULER-5,pos,self.row_tops[-1],fill="#85decf",
                                   dash=(4,3),width=1,tags="snap")

    def set_view(self, start, span):
        self.view_span = max(16, min(round(span), max(60*RATE, self.full_span()*4)))
        self.view_start = round(max(0, min(start, self.full_span()-self.view_span)))
        self.draw()

    def zoom(self, factor, x=None):
        if x is None:
            focus = sum(self.region)/2 if self.region else self.cursor
            if not self.view_start <= focus <= self.view_start + self.span():
                focus = self.view_start+self.span()/2
        else:
            focus = self.frame_at(max(LEFT,x))
        fraction = (focus-self.view_start)/self.span()
        span = max(16, round(self.span()*factor))
        self.set_view(focus-fraction*span, span)

    def fit_project(self):
        self.view_span, self.view_start = None, 0
        self.draw()

    def fit_selection(self):
        if self.region:
            lo,hi = self.region
            self.set_view(lo, hi-lo)
        else:
            self.info("Ziehe zuerst einen Zeitbereich in der Wellenform auf.")

    def scroll_time(self, mode, amount, unit=None):
        if mode == "moveto":
            start = float(amount)*max(self.full_span(), self.span())
        else:
            start = self.view_start+int(amount)*self.span()*(.85 if unit=="pages" else .08)
        self.set_view(start, self.span())

    def range_overlay(self):
        c = self.board
        c.delete("selection")
        self.show_edit_tools()
        for action,w in self.edit_tools.items():
            enabled = self.clipboard is not None if action=="paste" else bool(self.tracks if action=="split" else self.region)
            w.config(state="normal" if enabled else "disabled")
        rows = self.selected_rows()
        if not self.region:
            self.range_label.config(text="")
            return
        lo,hi = self.region
        value = (f"{lo} – {hi} smp" if hi-lo<RATE*.001 else timestamp(lo)+" – "+timestamp(hi))
        self.range_label.config(text="Auswahl   "+value+"    /    "+timestamp(hi-lo))
        x1,x2 = max(LEFT,self.x_at(lo)), min(c.winfo_width(),self.x_at(hi))
        if x2 <= x1:
            return
        for i in rows:
            y = self.row_tops[i]
            top, bottom = y+CLIP_INSET, self.row_tops[i+1]-CLIP_INSET
            c.create_rectangle(x1,top,x2,bottom,fill="#273848",outline="",tags="selection")
            for clip in self.tracks[i].clips:
                a,b = max(x1,self.x_at(clip.offset)), min(x2,self.x_at(clip.end))
                if b <= a:
                    continue
                c.create_rectangle(a,top,b,bottom,fill="#385c83",outline="",tags="selection")
                c.create_rectangle(a,top,b,y+HEADER_BOTTOM,fill="#2465ab",outline="",tags="selection")
        # Keep names and sample traces in front during both dragging and repainting.
        c.tag_raise("clip_detail")

    def draw_notes(self, track, y, bottom, color):
        c = self.board
        width = c.winfo_width()
        notes = track.notes
        if track.mute:
            color = "#858d96"
        caption = "Noten einzeichnen" if not notes else "Noten bearbeiten"
        c.create_text(LEFT+12,y+11,text=caption+"  ›",anchor="w",fill=color,
                      font=("Segoe UI",9,"bold"),tags="clip_detail")
        if not notes:
            return
        low, high = min(n.pitch for n in notes), max(n.pitch for n in notes)
        centre = (y+HEADER_BOTTOM+bottom)/2
        scale = (bottom-y-HEADER_BOTTOM-16)/max(12,high-low)
        for n in notes:
            a, b = max(LEFT,self.x_at(n.start)), min(width,self.x_at(n.end))
            if b > a:
                mid = centre+((low+high)/2-n.pitch)*scale
                c.create_rectangle(a,mid-2,max(a+2,b-1),mid+2,fill=color,outline="",
                                   tags=("clip_detail","note"))

    def draw_clip(self, clip, t, y, bottom, selected):
        c = self.board
        start = max(clip.offset, self.view_start)
        end = min(clip.end, self.view_start+self.span())
        if end <= start:
            return
        a,b = self.x_at(start), self.x_at(end)
        colors = {"Beat":"#19344f","Gesang":"#432f31","Keyboard":"#153c3b","Melodievorlage":"#322a4d"}
        color = "#858d96" if t.mute else COLORS[t.role]
        fill = "#30353b" if t.mute else colors[t.role]
        c.create_rectangle(a,y+CLIP_INSET,max(a+1,b-1),bottom,fill=fill,outline="")
        c.create_rectangle(a,y+CLIP_INSET,max(a+1,b-1),y+HEADER_BOTTOM,
                           fill="#664139" if selected and t.role=="Gesang" else FIELD if selected else fill,outline="")
        c.create_line(a,y+CLIP_INSET,b-1,y+CLIP_INSET,fill=color)
        if b-a>24:
            c.create_line(a,y+CLIP_INSET,a,bottom,fill=color if selected else EDGE)
        if b-a>35:
            c.create_text(a+6,y+(CLIP_INSET+HEADER_BOTTOM)/2,text=(clip.name or t.name)[:max(1,int((b-a-12)/8))],anchor="w",fill=LIGHT,font=("Segoe UI",8,"bold"),tags="clip_detail")
        source = clip.start + start-clip.offset
        length = end-start
        n = max(1,min(length, math.ceil(b-a)))
        bounds = np.linspace(source,source+length,n+1,dtype=np.int64)
        wave_top = y+HEADER_BOTTOM
        band = (bottom-wave_top)/t.channels
        mids = [wave_top+(i+.5)*band for i in range(t.channels)]
        if t.channels==2:
            c.create_line(a,wave_top+band,b,wave_top+band,fill=EDGE,tags="clip_detail")
        if length <= n*2:
            # At sample zoom show the actual signed waveform (both channels if stereo).
            samples = clip.asset.samples[source:source+length]
            xs = np.linspace(a,b,len(samples),endpoint=False)
            for i,mid in enumerate(mids):
                channel = samples[:,min(i,samples.shape[1]-1)]
                points = np.column_stack((xs,mid-np.clip(channel,-1,1)*(band/2-1)))
                if len(points)>1:
                    c.create_line(points.ravel().tolist(),fill=color,tags="clip_detail")
                else:
                    c.create_oval(a-1,points[0][1]-1,a+1,points[0][1]+1,fill=color,outline="",tags="clip_detail")
            return
        if length/n >= 512:
            first = bounds[:-1]//512
            last = (bounds[1:]-1)//512
            peaks = clip.asset.peaks
            amp = np.maximum.reduceat(peaks[first[0]:last[-1]+1],first-first[0],axis=0)
            amp = np.maximum(amp,peaks[last])
        else:
            samples = clip.asset.samples[source:source+length]
            amp = np.maximum.reduceat(np.abs(samples),bounds[:-1]-source,axis=0)
        xs = np.linspace(a,b,n)
        for i,mid in enumerate(mids):
            channel = amp[:,min(i,amp.shape[1]-1)]
            heights = np.clip(channel**.54,0,1)*(band/2-1)
            if n>1:
                points = np.column_stack((np.concatenate((xs,xs[::-1])), np.concatenate((mid-heights,mid+heights[::-1]))))
                c.create_polygon(points.ravel().tolist(),fill=color,outline="",tags="clip_detail")
            c.create_line(a,mid,b,mid,fill=color,tags="clip_detail")

    def row_at(self, y):
        return bisect_right(self.row_tops,self.board.canvasy(y))-1

    def draw_recording(self, row, frame):
        transport = self.transport
        a = max(LEFT,self.x_at(transport.record_start))
        b = min(self.board.winfo_width(),self.x_at(frame))
        if b<=a:
            return
        top,bottom = self.row_tops[row]+HEADER_BOTTOM,self.row_tops[row+1]-CLIP_INSET
        self.board.create_rectangle(a,top,b,bottom,fill="#482e33",outline="",tags="cursor")
        # Show at most one captured block per screen pixel during a long take.
        peaks = transport.preview
        lo = max(0,bisect_left(peaks,(self.view_start,))-1)
        hi = bisect_right(peaks,(self.view_start+self.span()+1,))
        stride = max(1,math.ceil((hi-lo)/max(1,b-a)))
        visible = peaks[lo:hi:stride]
        if visible:
            channels = self.tracks[row].channels
            band = (bottom-top)/channels
            xs = np.clip([self.x_at(pos) for pos,_ in visible]+[b],a,b)
            for ch in range(channels):
                mid = top+(ch+.5)*band
                amp = np.array([v[ch] for _,v in visible]+[visible[-1][1][ch]])
                heights = np.clip(amp**.54,0,1)*(band/2-1)
                self.board.create_polygon(list(zip(xs,mid-heights))+list(zip(xs[::-1],mid+heights[::-1])),
                                          fill="#ffaba8",outline="",tags="cursor")
        self.board.create_line(a,bottom,b,bottom,fill="#f37873",width=2,tags="cursor")

    def clip_at(self, row, frame):
        return next(((j, clip) for j,clip in enumerate(self.tracks[row].clips)
                     if clip.offset <= frame < clip.end), (None,None))

    def press(self, event):
        if not self.editable():
            return
        self.board.focus_set()
        self.drag = None
        i = self.row_at(event.y)
        frame = self.frame_at(event.x)
        if i < 0:
            if event.x >= LEFT:
                self.seek(self.selection_frame(event.x))
            return
        if i >= len(self.tracks):
            return
        old_rows = self.selected_rows()
        old = self.selected
        self.selected = i
        t = self.tracks[i]
        dy = self.board.canvasy(event.y)-self.row_tops[i]
        if t.instrument and event.x >= LEFT and not event.state & 1:
            self.open_roll(i, frame if dy >= HEADER_BOTTOM else None)
            return
        if event.x < LEFT:
            if event.state & 1 and old >= 0:
                self.rows = tuple(range(min(old,i),max(old,i)+1))
            else:
                self.rows = (i,)
            if 57 <= dy <= 78:
                if 12 <= event.x <= 67:
                    if t.role == "Melodievorlage":
                        self.edit(monitor_guide=not t.monitor_guide)
                    else:
                        self.edit(mute=not t.mute)
                    return
                if 77 <= event.x <= 132:
                    if t.role == "Melodievorlage":
                        self.edit(mute=not t.mute)
                    else:
                        self.edit(solo=not t.solo)
                    return
            self.stop(reveal=False)
            clips = [clip for row in self.rows for clip in self.tracks[row].clips]
            self.region = None
            if clips:
                self.cursor = min(clip.offset for clip in clips)
                self.region = (self.cursor, max(clip.end for clip in clips))
                if len(self.rows) == 1:
                    self.drag = ("lane", i, event.x, self.geometry()[1])
        else:
            self.stop(reveal=False)
            j,clip = self.clip_at(i, frame)
            if clip and CLIP_INSET <= dy < HEADER_BOTTOM and not event.state & 1:
                self.rows = (i,)
                self.region = (clip.offset, clip.end)
                self.cursor = clip.offset
                self.drag = ("clip", i, j, frame)
            else:
                frame = self.selection_frame(event.x)
                anchor = frame
                anchor_row = i
                if event.state & 1:
                    if self.region:
                        lo,hi = self.region
                        anchor = hi if abs(frame-lo) <= abs(frame-hi) else lo
                    else:
                        anchor = self.cursor
                    anchor_row = old if old >= 0 else i
                self.drag = ("range", anchor_row, anchor, self.span())
                self.update_range(anchor_row, i, anchor, frame)
        if old != i:
            self.inspector()
        if old_rows != self.selected_rows():
            self.draw()
        else:
            self.range_overlay()
            self.mark_cursor()
        if self.drag and self.drag[0]=="range":
            self.snap_guide(event.x)

    def update_range(self, row1, row2, start, end):
        self.rows = tuple(range(min(row1,row2), max(row1,row2)+1))
        self.region = tuple(sorted((start,end))) if start!=end else None
        self.cursor = min(start,end)

    def move(self, event):
        if not self.drag:
            return
        kind, i, anchor, initial = self.drag
        if kind == "lane":
            target = max(0, self.cursor + round((event.x-anchor)/initial))
            self.move_guide(i, target)
            return
        if event.x < LEFT or event.x >= self.board.winfo_width()-1:
            self.scroll_time("scroll", -1 if event.x < LEFT else 1, "units")
        x = max(LEFT,min(self.board.winfo_width()-1,event.x))
        frame = self.frame_at(x)
        if kind == "range":
            row = max(0,min(self.row_at(event.y),len(self.tracks)-1))
            self.update_range(i,row,anchor,self.selection_frame(x))
            self.range_overlay()
            self.mark_cursor()
            self.snap_guide(x)
        else:
            t = self.tracks[i]
            clip = t.clips[anchor]
            target = schnitt.move_clip(t,anchor,clip.offset+frame-initial).clips[anchor].offset
            self.move_guide(i, target)

    def move_guide(self, row, target):
        x = self.x_at(target)
        self.board.delete("move")
        self.board.create_line(x,self.row_tops[row],x,self.row_tops[row+1],fill=ACCENT,width=2,tags="move")
        self.info("Beginn  " + timestamp(target))

    def release(self, event):
        if not self.drag:
            return
        kind, i, anchor, initial = self.drag
        if kind == "range":
            self.move(event)
            old_span = self.span()
            self.drag = None
            if self.span() != old_span:
                self.draw()
        else:
            t = self.tracks[i]
            moved = t
            if kind == "lane":
                if abs(event.x - anchor) >= 3:
                    delta = max(-self.cursor, round((event.x - anchor)/initial))
                    moved = t.with_clips(replace(c, offset=c.offset+delta) for c in t.clips)
                    region = (moved.clips[0].offset, moved.clips[-1].end)
            elif abs(event.x-self.x_at(initial)) >= 3:
                frame = self.frame_at(max(LEFT,min(self.board.winfo_width()-1,event.x)))
                moved = schnitt.move_clip(t,anchor,t.clips[anchor].offset+frame-initial)
                clip = moved.clips[anchor]
                region = (clip.offset, clip.end)
            if moved is not t:
                tracks = list(self.tracks)
                tracks[i] = moved
                self.change(tracks,i,location=((i,),region,region[0]))
        self.drag = None
        self.board.delete("move")

    def double_click(self, event):
        if not self.editable():
            return
        self.drag = None
        i = self.row_at(event.y)
        if not 0 <= i < len(self.tracks):
            return
        if event.x < LEFT:
            if self.board.canvasy(event.y)-self.row_tops[i] < 42:
                self.selected = i
                self.rename()
            return
        if self.tracks[i].instrument:
            self.open_roll(i,self.frame_at(event.x))
            return
        _,clip = self.clip_at(i,self.frame_at(event.x))
        if clip:
            self.stop(reveal=False)
            self.selected, self.rows = i,(i,)
            self.region = (clip.offset,clip.end)
            self.cursor = clip.offset
            self.inspector()
            self.draw()

    def pointer(self, event):
        i = self.row_at(event.y)
        cursor = ""
        if 0 <= i < len(self.tracks) and event.x >= LEFT and self.tracks[i].instrument:
            cursor = "hand2"
        elif 0 <= i < len(self.tracks) and event.x >= LEFT:
            dy = self.board.canvasy(event.y)-self.row_tops[i]
            _,clip = self.clip_at(i,self.frame_at(event.x))
            cursor = "fleur" if clip and CLIP_INSET <= dy < HEADER_BOTTOM else "xterm"
        if (cursor=="xterm" or i<0 and event.x>=LEFT) and not self.transport.mode:
            self.snap_guide(event.x)
        else:
            self.clear_snap()
        self.board.configure(cursor=cursor)
