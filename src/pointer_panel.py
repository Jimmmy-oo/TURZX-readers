"""Temporary mouse controls. Only the existing display worker sends pixels."""
from PIL import Image, ImageDraw
import theme_panel
from overlay_layers import pack, join

MODES = (("fullscreen","全屏监控"),("reading","小说阅读"),("music","黑胶音乐"),("ai","AI 任务"))


def origin(mode, side):
    return 640 if mode=="reading" and side=="左侧" else 0


def buttons(mode, side):
    x = origin(mode,side)+50
    for i,(key,label) in enumerate(MODES):
        left = x+i*300
        yield key, label, (left,128,left+280,254)
    for i,(key,label) in enumerate((("dim","亮度  −"),("light","亮度  +"),("return","返回电脑"))):
        left = x+i*400
        yield key, label, (left,288,left+380,380)


def hit(mode,side,x,y):
    for key,_,(left,top,right,bottom) in buttons(mode,side):
        if left<=x<=right and top<=y<=bottom:
            return key
    if mode=="reading" and not origin(mode,side)<=x<origin(mode,side)+1280:
        return "previous" if y<240 else "next"


def plate(mode, side, brightness, page, hover):
    image = Image.new("RGBA",(1920,480),"#0D1627")
    draw = ImageDraw.Draw(image)
    start = origin(mode,side)
    def text(x,y,value,size,color="#F7F9FE",bold=False,anchor="lm"):
        draw.text((x,y),value,font=theme_panel.font(size,bold),anchor=anchor,fill=color)
    text(start+50,70,"小屏控制",42,bold=True)
    text(start+1230,70,f"亮度   {brightness}%",30,"#A3C9FF",anchor="rm")
    for key,label,box in buttons(mode,side):
        active = key==hover
        draw.rounded_rectangle(box,radius=26,fill="#1268D8" if key==mode else "#23344F",
                               outline="#71ECFF" if active else None,width=4)
        text((box[0]+box[2])//2,(box[1]+box[3])//2,label,34,"white",key==mode,"mm")
    hint = "滚轮翻页   ·   点击正文上半区或下半区翻页" if page else "滚轮调亮度"
    text(start+50,430,hint+"     /     右键或 Esc 返回",25,"#B4C4DC")
    if page:
        image.paste(page,(0 if start else 1280,0))
    else:
        draw.rounded_rectangle((1290,32,1882,448),radius=32,fill="#16243C")
        text(1340,108,"鼠标已进入小屏",38,bold=True)
        for i,s in enumerate(("单击切换模式，自动返回电脑","移回进入边缘即可退出","停留 15 秒无操作自动返回")):
            text(1340,210+i*70,s,28,"#B8CEE9")
    return image


class Panel:
    """Reuse compressed columns outside the cursor when the mouse moves."""
    def __init__(self):
        self.key = None

    def encode(self,frame,page_factory):
        x,y,mode,brightness = frame.pointer
        side = frame.values[3]
        hover = hit(mode,side,x,y)
        key = (mode,brightness,hover,frame.flip,frame.values,frame.style,frame.progress,frame.soft)
        if key!=self.key:
            page = page_factory(*frame.values[:3],frame.style,frame.progress,frame.soft) if mode=="reading" else None
            self.base = plate(mode,side,brightness,page,hover)
            self.strips = [pack(self.base.crop((i,0,i+240,480)),frame.flip) for i in range(0,1920,240)]
            self.key = key
        left = max(0,(x-4)//240)
        right = min(8,(x+36)//240+1)
        tile = self.base.crop((left*240,0,right*240,480))
        points = [(x-left*240+a,y+b) for a,b in ((0,0),(32,26),(18,27),(26,45),(16,49),(8,30),(0,39))]
        draw = ImageDraw.Draw(tile)
        draw.polygon(points, fill="white")
        draw.line(points+[points[0]],fill="#091226",width=3,joint="curve")
        return join([*self.strips[:left],pack(tile,frame.flip),*self.strips[right:]],frame.flip)
