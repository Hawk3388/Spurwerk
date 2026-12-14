"""Gemeinsames Erscheinungsbild für Studio, Spurkanal und Aufnahmefenster."""
from pathlib import Path
import math
import sys
import tkinter as tk
from tkinter import font, ttk

BG, PAPER, INK, SOFT = "#10131c", "#191e2b", "#f0f4fc", "#a4b1ca"
DARK, GRID, LIGHT, ACCENT = "#111621", "#232b3e", "#d4dff2", "#62e2c2"
SUB, FIELD, EDGE = "#161b28", "#293247", "#30394e"
COLORS = {"Beat":"#78bbff","Gesang":"#ffad88","Keyboard":"#61dfc1","Melodievorlage":"#b9a2ff"}
ROLE_ICON = {"Beat":"beat","Gesang":"mic","Keyboard":"keys","Melodievorlage":"guide"}
SYMBOLS = "wave new open save export plus down undo redo play pause stop record back mic keys guide beat sliders more volume compare check arrow".split()


def welcome_wave(root):
    """Render the start screen's ribbon once, using subpixel coverage for the fine lines."""
    import numpy as np
    w,h = 580,130
    canvas=np.empty((h,w,3),float)
    canvas[:]=[int(DARK[i:i+2],16) for i in (1,3,5)]
    u=np.linspace(-1,1,w)
    x=np.arange(w)
    for phase in np.linspace(0,1,25):
        wave=np.sin(10*u+phase*3.4)+.43*np.sin(21*u-phase*3.2)
        y=h/2+(1-abs(u))**1.7*(39*wave+20*(phase-.5))
        color=np.array((94+70*phase,235-91*phase,199+56*phase))
        for offset in (-1,0,1):
            row=np.rint(y).astype(int)+offset
            opacity=(.88*np.maximum(0,1.12-abs(row-y))*(1-u**4))[:,None]
            canvas[row,x]+=opacity*(color-canvas[row,x])
    pixels=f"P6 {w} {h} 255\n".encode()+canvas.astype("uint8").tobytes()
    return tk.PhotoImage(master=root,data=pixels,format="PPM")


class Artwork:
    def __init__(self,root):
        folder=Path(__file__).parent/"medien"
        atlas=tk.PhotoImage(master=root,file=folder/"symbole.png")
        self.symbols={}
        self.wave=welcome_wave(root)
        for i,name in enumerate(SYMBOLS):
            for row,tone in enumerate(("light","muted","dark","accent","disabled")):
                icon=tk.PhotoImage(master=root,width=20,height=20)
                root.tk.call(icon,"copy",atlas,"-from",20*i,20*row,20*i+20,20*row+20)
                self.symbols[name,tone]=icon

        # Thin strokes on the editor toolbar, antialiased for crisp diagonals.
        paths={
            "split":[(9.5,2,9.5,18),(6,5,3,5,3,15,6,15),(13,5,16,5,16,15,13,15)],
            "cut":[(6,7,16,16),(6,13,16,4)],
            "copy":[(7,7,16,7,16,17,7,17,7,7),(4,13,3,13,3,3,12,3,12,4)],
            "paste":[(6,4,3,4,3,17,16,17,16,4,13,4),(7,3,12,3,12,6,7,6,7,3),
                     (7,10,12,10),(7,13,11,13)]}
        for name,lines in paths.items():
            segments=[(x,y,u-x,v-y) for line in lines for x,y,u,v in zip(line[::2],line[1::2],line[2::2],line[3::2])]
            for tone,fg in (("light",LIGHT),("disabled","#556178")):
                icon=tk.PhotoImage(master=root,width=20,height=20)
                for x in range(20):
                    for y in range(20):
                        distance=20.
                        for a,b,dx,dy in segments:
                            f=max(0,min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)))
                            distance=min(distance,math.hypot(x-a-f*dx,y-b-f*dy))
                        if name=="cut":
                            distance=min(distance,*(abs(math.hypot(x-4,y-c)-2.4) for c in (5,15)))
                        if distance<1.3:
                            opacity=min(1.,1.3-distance)
                            rgb=[round(int(fg[i:i+2],16)*opacity+int(SUB[i:i+2],16)*(1-opacity)) for i in (1,3,5)]
                            icon.put("#%02x%02x%02x"%tuple(rgb),to=(x,y))
                self.symbols[name,tone]=icon

    def icon(self,name,tone="light"):
        return self.symbols[name,tone]


def style(root):
    theme=ttk.Style(root)
    theme.theme_use("clam")
    theme.configure("TCombobox",fieldbackground=FIELD,background=FIELD,foreground=INK,
                    arrowcolor=SOFT,bordercolor=EDGE,lightcolor=EDGE,darkcolor=EDGE,padding=(7,4))
    theme.map("TCombobox",fieldbackground=[("readonly",FIELD)],foreground=[("readonly",INK)],
              selectbackground=[("readonly",FIELD)],selectforeground=[("readonly",INK)])
    for orient in ("Horizontal","Vertical"):
        name = orient+".TScrollbar"
        theme.configure(name,background="#414e67",troughcolor=BG,bordercolor=BG,
                        lightcolor=FIELD,darkcolor=FIELD,arrowsize=10,gripcount=0)
        theme.layout(name, [(name+".trough", {"sticky":"nswe","children":[
            (name+".thumb",{"expand":True,"sticky":"nswe"})]})])
        theme.map(name,background=[("active","#61738d")])
    root.option_add("*TCombobox*Listbox.font",("Segoe UI",10))
    root.option_add("*TCombobox*Listbox.background",PAPER)
    root.option_add("*TCombobox*Listbox.foreground",INK)
    root.option_add("*TCombobox*Listbox.selectBackground","#21645c")
    root.option_add("*TCombobox*Listbox.selectForeground",INK)
    if sys.platform=="win32":
        # Windows paints disabled menu entries with a light embossed edge.
        # Use the system surface and selection colors together for native menus.
        root.option_add("*Menu.background","SystemWindow")
        root.option_add("*Menu.foreground","SystemWindowText")
        menu_font = font.nametofont("TkMenuFont",root=root)
        if 0 < menu_font.cget("size") < 11:
            menu_font.configure(size=11)
        root.option_add("*Menu.font","TkMenuFont")
        root.after_idle(lambda:dark_titlebar(root))
    else:
        root.option_add("*Menu.background",PAPER)
        root.option_add("*Menu.foreground",INK)
        root.option_add("*Menu.activeBackground",FIELD)
        root.option_add("*Menu.activeForeground",INK)
        root.option_add("*Menu.font",("Segoe UI",10))


def dark_titlebar(window):
    import ctypes as c
    from ctypes import wintypes
    ancestor=c.windll.user32.GetAncestor
    ancestor.argtypes=(wintypes.HWND,wintypes.UINT)
    ancestor.restype=wintypes.HWND
    handle=ancestor(window.winfo_id(),2)
    enabled=wintypes.BOOL(True)
    c.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(handle),20,c.byref(enabled),c.sizeof(enabled))


def label(parent,text,size=10,color=INK,bold=False,bg=None):
    return tk.Label(parent,text=text,anchor="w",bg=bg or parent["bg"],fg=color,
                    font=("Segoe UI",size,"bold" if bold else "normal"),bd=0,padx=0,pady=0)


def rounded_tile(root,fill,surround):
    """Small antialiased nine-slice surface; text and icons stay native at any width."""
    image=tk.PhotoImage(master=root,width=18,height=18)
    colors=[[int(c[i:i+2],16) for i in (1,3,5)] for c in (fill,surround)]
    for y in range(18):
        row=[]
        for x in range(18):
            distance=math.hypot(max(0,5.5-x,x-11.5),max(0,5.5-y,y-11.5))
            coverage=min(1.,max(0.,6.-distance))
            rgb=tuple(round(a*coverage+b*(1-coverage)) for a,b in zip(*colors))
            row.append("#%02x%02x%02x"%rgb)
        image.put("{"+" ".join(row)+"}",to=(0,y))
    return image


def button(parent,text,action,bg=FIELD,fg=INK,icon=None):
    root=parent._root()
    themes=root.__dict__.setdefault("_studio_buttons",{})
    surround=parent["bg"]
    key=(bg,fg,surround)
    if key not in themes:
        theme=ttk.Style(root)
        name=f"Studio{len(themes)}"
        hover="#87efd4" if bg==ACCENT else "#384660"
        tiles=[rounded_tile(root,tint,surround) for tint in (bg,hover,"#40c8ac" if bg==ACCENT else "#45536a")]
        theme.element_create(name,"image",tiles[0],("pressed",tiles[2]),("active",tiles[1]),
                             ("focus",tiles[1]),border=7,padding=2,sticky="nsew")
        theme.layout(name+".TButton",[(name,{"sticky":"nsew","children":[
            ("Button.padding",{"sticky":"nsew","children":[("Button.label",{"sticky":""})]})]})])
        theme.configure(name+".TButton",foreground=fg,font=("Segoe UI",10),anchor="center")
        theme.map(name+".TButton",foreground=[("disabled","#737d89")])
        themes[key]=(name+".TButton",tiles)
    w=ttk.Button(parent,text=text,command=action,style=themes[key][0],image=icon or "",
                 compound="left",cursor="hand2",padding=(10,6) if text else (7,6),width=0)
    if icon:
        w.image=icon
    return w


def rule(parent,vertical=False):
    return tk.Frame(parent,bg=EDGE,width=1 if vertical else 0,height=0 if vertical else 1)


def toggle(parent,title,on,action):
    row=tk.Frame(parent,bg=parent["bg"],cursor="hand2",takefocus=True,highlightthickness=1,
                 highlightbackground=parent["bg"],highlightcolor=ACCENT)
    txt=label(row,title,10)
    txt.pack(side="left")
    track=tk.Canvas(row,width=33,height=19,bg=row["bg"],highlightthickness=0)
    track.pack(side="right")
    tint=ACCENT if on else "#414e68"
    track.create_line(9,9,24,9,fill=tint,width=15,capstyle="round")
    x=24 if on else 9
    track.create_oval(x-5,4,x+5,14,fill="#12322f" if on else "#ced9ee",outline="")
    for w in (row,txt,track):
        w.bind("<Button-1>",lambda _:action())
    row.bind("<space>",lambda _:(action(),"break")[1])
    row.bind("<Return>",lambda _:(action(),"break")[1])
    return row

