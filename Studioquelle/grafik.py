"""Erzeugt Songstudios eigene Plattengrafik und das Symbolset (nur zum Bearbeiten der Grafiken)."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "medien"
OUT.mkdir(exist_ok=True)
SYMBOLS = ("wave","new","open","save","export","plus","down","undo","redo","play","pause","stop","record",
           "back","mic","keys","guide","beat","sliders","more","volume","compare","check","arrow")
TINTS = ("#e6e9ef","#9da6b6","#15171b","#ff995d","#505964")
S = 4


def glyph(name, color):
    image = Image.new("RGBA",(24*S,24*S))
    d = ImageDraw.Draw(image)
    def coords(points):
        return [round(v*S) for v in points]
    def line(*points,w=1.65):
        d.line(coords(points),fill=color,width=round(w*S),joint="curve")
    def box(points,r=2,fill=None):
        d.rounded_rectangle(coords(points),radius=r*S,outline=color,width=round(1.6*S),fill=fill)
    def circle(points,fill=None):
        d.ellipse(coords(points),fill=fill,outline=color,width=round(1.6*S))
    def tri(*points):
        d.polygon(coords(points),fill=color)
    if name in ("wave","beat"):
        for x,h in zip((3,7,11,15,19,22),(3,6,9,4,7,2)):
            line(x,12-h,x,12+h,w=2)
    elif name=="new":
        box((5,3,19,21));line(9,12,15,12);line(12,9,12,15)
    elif name=="open":
        line(3,18,3,6,9,6,11,8,19,8,19,10);line(3,18,6,11,22,11,19,19,3,19)
    elif name=="save":
        box((4,3,20,21));line(8,3,8,9,16,9,16,3);box((8,13,16,21),0)
    elif name=="export":
        line(12,15,12,3,7,8);line(12,3,17,8);line(4,14,4,20,20,20,20,14)
    elif name=="plus":
        line(12,5,12,19);line(5,12,19,12)
    elif name=="down":
        line(6,9,12,15,18,9)
    elif name in ("undo","redo"):
        line(9,5,4,10,9,15);line(5,10,14,10,17,11,19,13,19,18)
        if name=="redo": image=image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    elif name=="play": tri(7,3,20,12,7,21)
    elif name=="pause": box((6,4,9,20),0,color);box((15,4,18,20),0,color)
    elif name=="stop": box((5,5,19,19),2,color)
    elif name=="record": circle((4,4,20,20),color)
    elif name=="back": line(5,5,5,19,w=2);tri(18,4,7,12,18,20)
    elif name=="mic":
        box((9,2,15,14),3);d.arc(coords((5,4,19,18)),0,180,fill=color,width=7);line(12,18,12,21);line(8,21,16,21)
    elif name=="keys":
        box((2,5,22,19));line(8,6,8,18);line(15,6,15,18);box((7,6,9,12),0,color);box((14,6,16,12),0,color)
    elif name=="guide":
        line(9,17,9,6,20,3,20,15);line(9,9,20,6);circle((3,15,9,20),color);circle((14,13,20,18),color)
    elif name=="sliders":
        for y,x in ((5,8),(12,16),(19,10)):
            line(3,y,x-2,y);line(x+2,y,21,y);circle((x-2,y-2,x+2,y+2))
    elif name=="more":
        for x in (4,12,20): circle((x-1.6,10.4,x+1.6,13.6),color)
    elif name=="volume":
        line(3,10,6,10,12,5,12,19,6,14,3,14,3,10);d.arc(coords((9,4,22,20)),295,65,fill=color,width=7)
    elif name=="compare":
        line(12,3,12,21);line(3,9,7,5,7,13);line(21,15,17,19,17,11)
    elif name=="check": line(4,12,9,17,20,6,w=2.2)
    elif name=="arrow": line(5,12,19,12,13,6);line(19,12,13,18)
    return image.resize((20,20),Image.Resampling.LANCZOS)


def record_cover():
    size=540
    y,x=np.mgrid[0:size,0:size]/size
    dx,dy=x-.64,y-.50
    r=np.hypot(dx,dy)
    angle=np.arctan2(dy,dx)
    rng=np.random.default_rng(16)
    grain=rng.normal(0,1.3,(size,size))
    paper=(1-.17*x-.10*y)[:,:,None]*np.array([245,137,77])
    light=(.5+.5*np.cos(2*(angle+.85)+.32*r))**7
    grooves=(.5+.5*np.cos(540*r+.5*np.sin(4*angle)))**2
    bands=(.5+.5*np.cos(79*r))**6
    sheen=(11+48*light+grooves*(8+34*light)+bands*5)
    disc=sheen[:,:,None]*np.array([1.13,1.03,1.02])+[12,15,18]
    shadow=np.exp(-((np.hypot(dx-.012,dy-.021)-.50)/.031)**2)
    paper=paper*(1-.28*shadow[:,:,None])
    rgb=np.where((r<.505)[:,:,None],disc,paper)
    label=(r<.151)
    col=np.where((dy+dx*.42>.010)[:,:,None], [252,181,111], [251,140,75])
    rgb=np.where(label[:,:,None],col,rgb)
    for rad in (.133,.141,.485,.495):
        mask=np.abs(r-rad)<.001
        rgb[mask]*=.6
    rgb[r<.012]=[42,40,38]
    rgb[r<.005]=[224,184,147]
    rgb+=grain[:,:,None]
    return Image.fromarray(np.uint8(np.clip(rgb,0,255)))


if __name__=="__main__":
    atlas=Image.new("RGBA",(len(SYMBOLS)*20,len(TINTS)*20))
    for j,color in enumerate(TINTS):
        for i,name in enumerate(SYMBOLS):
            atlas.paste(glyph(name,color),(i*20,j*20))
    atlas.save(OUT/"symbole.png")
    record_cover().resize((172,172),Image.Resampling.LANCZOS).save(OUT/"session.png")
    icon=Image.new("RGBA",(256,256),(0,0,0,0))
    draw=ImageDraw.Draw(icon)
    draw.rounded_rectangle((4,4,252,252),radius=52,fill="#fb965b")
    for x,h in zip((51,89,127,165,203),(28,54,76,39,58)):
        draw.rounded_rectangle((x-10,128-h,x+10,128+h),radius=10,fill="#201b19")
    icon.save(OUT.parent/"songstudio.ico",sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])

