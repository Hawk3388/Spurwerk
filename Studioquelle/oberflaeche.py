"""Gemeinsames Erscheinungsbild für Studio, Spurkanal und Aufnahmefenster."""
from pathlib import Path
import math
import sys
import tkinter as tk
from tkinter import font, ttk

BG, PAPER, INK, SOFT = "#14171c", "#20242b", "#f0f1f3", "#a3adba"
DARK, GRID, LIGHT, ACCENT = "#181c22", "#303640", "#dce1e8", "#ff995d"
SUB, FIELD, EDGE = "#1b1f26", "#303640", "#353c46"
COLORS = {"Beat":"#88b6fa","Gesang":"#ffae79","Keyboard":"#79cbb8","Melodievorlage":"#bba0e8"}
ROLE_ICON = {"Beat":"beat","Gesang":"mic","Keyboard":"keys","Melodievorlage":"guide"}
SYMBOLS = "wave new open save export plus down undo redo play pause stop record back mic keys guide beat sliders more volume compare check arrow".split()


class Artwork:
    def __init__(self,root):
        folder=Path(__file__).parent/"medien"
        self.cover=tk.PhotoImage(master=root,file=folder/"session.png")
        atlas=tk.PhotoImage(master=root,file=folder/"symbole.png")
        self.symbols={}
        for i,name in enumerate(SYMBOLS):
            for row,tone in enumerate(("light","muted","dark","accent","disabled")):
                icon=tk.PhotoImage(master=root,width=20,height=20)
                root.tk.call(icon,"copy",atlas,"-from",20*i,20*row,20*i+20,20*row+20)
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
    theme.configure("Vertical.TScrollbar",background=EDGE,troughcolor=DARK,borderwidth=0,
                    arrowcolor=SOFT,arrowsize=10,gripcount=0)
    root.option_add("*TCombobox*Listbox.background",PAPER)
    root.option_add("*TCombobox*Listbox.foreground",INK)
    root.option_add("*TCombobox*Listbox.selectBackground","#514133")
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
        hover="#ffae7e" if bg==ACCENT else "#3d454f"
        tiles=[rounded_tile(root,tint,surround) for tint in (bg,hover,"#b9754c" if bg==ACCENT else "#444e5c")]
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
    tint=ACCENT if on else "#444d59"
    track.create_line(9,9,24,9,fill=tint,width=15,capstyle="round")
    x=24 if on else 9
    track.create_oval(x-5,4,x+5,14,fill="#30231c" if on else "#c6cdd6",outline="")
    for w in (row,txt,track):
        w.bind("<Button-1>",lambda _:action())
    row.bind("<space>",lambda _:(action(),"break")[1])
    row.bind("<Return>",lambda _:(action(),"break")[1])
    return row

