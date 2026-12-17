"""Wide vinyl player. Artwork and translations come from local LX Music."""
import base64
import colorsys
import io
from functools import lru_cache
from PIL import Image, ImageDraw, ImageOps, ImageChops
from theme_panel import font, lyric_mask, prefix_width

CYAN = "#51eadc"
WHITE = "#f1f6ff"
MUTED = "#94a9c7"


def banner(image, message, center=960, y=406):
    if not message:
        return image
    d = ImageDraw.Draw(image)
    face = font(21, True)
    width = int(face.getlength(message)/2)+23
    d.rounded_rectangle((center-width,y-21,center+width,y+21),19,
                        fill="#101f39",outline="#428c9e",width=2)
    d.text((center,y-1),message,font=face,fill=CYAN,anchor="mm")
    return image


def clock(value):
    return "%02d:%02d" % divmod(int(max(0,value)),60)


def progress_pixels(pos, duration):
    # The overlay depends on the bar endpoint and the two displayed clocks.
    end = 496 + round(407 * min(1, pos/duration)) if duration else 496
    return end, clock(pos), clock(duration-pos) if duration else "--:--"


def rgb(h,s,v):
    return tuple(round(c*255) for c in colorsys.hsv_to_rgb(h%1,s,v))


@lru_cache(maxsize=1)
def artwork(data):
    cover=None
    hue=.49
    if isinstance(data,str) and len(data)<3_000_000 and data.startswith("data:image/") and ";base64," in data:
        try:
            raw=base64.b64decode(data.partition(",")[2],validate=True)
            with Image.open(io.BytesIO(raw),formats=["JPEG","PNG","WEBP"]) as src:
                if src.width*src.height<=12_000_000:
                    src.draft("RGB",(440,440))
                    cover=ImageOps.fit(src.convert("RGB"),(224,224),Image.Resampling.LANCZOS)
        except (ValueError,OSError,Image.DecompressionBombError):
            pass
    if cover:
        small=cover.resize((26,26)).quantize(colors=10).convert("RGB")
        best=0
        for count,color in small.getcolors():
            h,s,v=colorsys.rgb_to_hsv(*(c/255 for c in color))
            score=count*s*v
            if s>.12 and score>best:
                hue,best=h,score
    accent=rgb(hue,.59,1)
    if sum(c*m for c,m in zip(accent,(.21,.72,.07)))<145:
        accent=rgb(hue,.39,1)
    if not cover:
        cover=Image.new("RGB",(224,224),rgb(hue,.76,.35))
        d=ImageDraw.Draw(cover)
        for i in range(12):
            d.arc((7,7+i*6,217,217+i*6),180,355,fill=accent,width=2)
        d.text((112,57),"LX",font=font(33,True),anchor="mm",fill=WHITE)
    mask=Image.new("L",cover.size)
    ImageDraw.Draw(mask).ellipse((1,1,222,222),fill=255)
    return cover,mask,hue,accent


def fit(draw,pos,text,width,size,color,bold=False):
    f=font(size,bold)
    text=" ".join(text[:256].split())
    if f.getlength(text)>width:
        lo,hi=0,len(text)
        while hi-lo>1:
            mid=(lo+hi)//2
            if f.getlength(text[:mid]+"…")<=width:lo=mid
            else:hi=mid
        text=text[:lo]+"…"
    draw.text(pos,text,font=f,anchor="lm",fill=color)


@lru_cache(maxsize=1)
def track_header(status,title,singer,album="",data=""):
    _,_,hue,accent=artwork(data)
    left,right=rgb(hue,.57,.20),rgb(hue,.33,.063)
    bg=Image.new("RGB",(240,1))
    bg.putdata([tuple(round(a+(b-a)*min(1,i/145)) for a,b in zip(left,right)) for i in range(240)])
    bg=bg.resize((1920,480))
    d=ImageDraw.Draw(bg)
    edge=rgb(hue,.46,.39)
    d.ellipse((39,31,465,457),fill="#07090c")
    d.ellipse((42,32,458,448),outline=edge,width=2,fill="#121419")
    for i in range(5,95,3):
        r=(42+i,32+i,458-i,448-i)
        d.ellipse(r,outline="#24262b" if i%4 else "#35393e")
        for angle in (115,295):
            d.arc(r,angle,angle+36,fill="#404148")
            d.arc(r,angle+9,angle+19,fill="#505157")
    d.ellipse((136,126,364,354),outline=accent,width=2)
    d.line((954,62,954,418),fill=edge,width=1)
    name={"playing":"正在播放","paused":"已暂停","stoped":"已停止","error":"播放出错"}.get(status,"等待播放")
    d.ellipse((497,76,507,86),fill=accent)
    d.text((522,80),"MUSIC    /    "+name,font=font(20,True),fill=accent,anchor="lm")
    fit(d,(495,162),title or "自动识别播放器",422,43,WHITE,True)
    fit(d,(496,225),singer or "—",418,27,accent)
    fit(d,(496,276),album,418,21,MUTED)
    d.rounded_rectangle((496,355,903,360),3,fill=edge)
    return bg


@lru_cache(maxsize=4)
def stamp(text):
    return lyric_mask(text,130,21)[0]


@lru_cache(maxsize=2)
def ramp(hue,height):
    img=Image.new("L",(46,1))
    img.putdata([255-round(255*i/45) for i in range(46)])
    return img.resize((46,height))


def line(img,text,y,size,ink,accent,hue,sung=None,alpha=1):
    if not text or alpha<=0:
        return
    text=text[:512]
    mask,original=lyric_mask(text,832,size)
    if mask is None:return
    w,h=mask.size
    x,y=1432-w//2,round(y-h/2)
    if alpha<.995:
        mask=mask.point([round(i*alpha) for i in range(256)])
    img.paste(ink,(x,y,x+w,y+h),mask)
    if sung is None or sung<=0:return
    n=min(int(sung),len(text))
    a=prefix_width(size,text[:n])
    b=prefix_width(size,text[:n+1])
    cut=round((3+a+(b-a)*(sung-n))*w/original)
    if n==len(text):cut=w+23
    stop=max(0,min(w,cut-23))
    if stop:
        img.paste(accent,(x,y,x+stop,y+h),mask.crop((0,0,stop,h)))
    end=min(w,cut+23)
    if end>stop:
        start=stop-cut+23
        gradient=ramp(hue,h).crop((start,0,start+end-stop,h))
        img.paste(accent,(x+stop,y,x+end,y+h),ImageChops.multiply(gradient,mask.crop((stop,0,end,h))))


def render_music(view, details=None, message="", *, economical=False, foreground=False, rotation=None):
    status,title,singer,pos,duration,words=view
    data,album,translation,prev,phase=details if isinstance(details,tuple) else ("","","","",1)
    label,mask,hue,accent=artwork(data)
    if foreground:
        deck=Image.new("RGBA",(1920,480))
    else:
        deck=track_header(status,title,singer,album,data).copy()
        seconds=pos if rotation is None else rotation
        spin=label.rotate(-30*(seconds%12),Image.Resampling.BILINEAR)
        deck.paste(spin,(138,128),mask)
    d=ImageDraw.Draw(deck)
    if not foreground:
        d.ellipse((243,233,257,247),fill="#0a1016",outline="#a2b2bc",width=2)
    end, elapsed, remaining = progress_pixels(pos, duration)
    if end>496:d.rounded_rectangle((496,355,end,360),3,fill=accent)
    d.ellipse((end-6,351,end+6,363),fill=WHITE)
    for x,c,ink in ((496,elapsed,WHITE),(903,"−"+remaining if duration else remaining,MUTED)):
        glyph=stamp(c)
        d.bitmap((x-glyph.width if x==903 else x,375),glyph,fill=ink)
    if words and status in ("playing","paused"):
        active,following,sung=words
        ease=phase*phase*(3-2*phase)
        # Keep the current line, translation and neighbours in disjoint lanes.
        # No previous frame is composited into a newly rendered image.
        rise=round((1-ease)*22)
        y=182 if translation else 226
        line(deck,prev,65+rise,32,MUTED,accent,hue)
        line(deck,active,y+rise,54,"#e7ebf3",accent,hue,sung)
        line(deck,translation,278+rise,32,"#bac7d6",accent,hue,alpha=ease)
        line(deck,following,380+rise,32,MUTED,accent,hue,alpha=.35+.65*ease)
    else:
        line(deck,"暂无同步歌词" if status in ("playing","paused") else "等待音乐播放",213,44,WHITE,accent,hue)
        line(deck,"洛雪开放 API 或 Windows 音乐会话" if not status else album,291,26,MUTED,accent,hue)
    return banner(deck,message,1432,444)


def release_music():
    for cached in (artwork,track_header,stamp,ramp):
        cached.cache_clear()
