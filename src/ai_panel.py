"""Compact status-only display. Never draw prompts, titles, paths or identifiers."""
import time
from PIL import Image,ImageDraw
from theme_panel import font
from ai_status import LABELS

ACTIVE={"task_started","CASCADE_RUN_STATUS_RUNNING"}


def display_key(snapshot,now):
    # Repaint only on a change of displayed second, minute, age-out or carousel.
    key=[int(now//60)]
    for name,values in snapshot:
        visible=tuple((i,status,ts) for i,(status,ts) in enumerate(values or (),1) if now-ts<3600)
        key.append((name,values is None,visible))
        if len(visible)>3:
            key.append(int(now//6)*3%len(visible))
        key.extend(int(now-ts) for _,status,ts in visible if status=="task_started")
    return tuple(key)


def render(snapshot):
    im=Image.new("RGB",(1920,480),"#0b1120")
    d=ImageDraw.Draw(im)
    def label(x,y,s,size,ink,bold=False,anchor="lm"):
        d.text((x,y),s,fill=ink,font=font(size,bold),anchor=anchor)
    now=time.time()
    label(70,56,"AI    /    任务监控",29,"#eff5ff",True)
    label(1848,56,time.strftime("%m 月 %d 日      %H:%M"),24,"#9cabc8",anchor="rm")
    data=dict(snapshot)
    for i,(name,color) in enumerate((("Codex","#60e6c1"),("agy","#acacff"))):
        x=62+i*916
        d.rounded_rectangle((x,104,x+878,426),26,fill="#141f33",outline="#28364c",width=2)
        label(x+40,162,name,39,color,True)
        values=data.get(name,())
        if values is None:
            label(x+40,279,"本机状态暂不可用",33,"#c5cddc")
            continue
        visible=[(j,s,ts) for j,(s,ts) in enumerate(values,1) if now-ts<3600]
        active=sum(s in ACTIVE for j,s,ts in visible)
        label(x+834,162,f"{active} 项执行中" if active else "暂无运行记录",23,"#b3c5de",anchor="rm")
        d.line((x+40,202,x+833,202),fill="#2d3a50")
        if not visible:
            label(x+40,279,"近一小时无更新",32,"#a1b0c8")
        for k in range(min(3,len(visible))):
            j,status,ts=visible[(k+(int(now//6)*3 if len(visible)>3 else 0))%len(visible)]
            y=244+66*k
            text=LABELS.get(status,"未知")
            ink=color if status in ACTIVE else "#ffca82" if text.startswith("等待") else "#c5d5ea"
            d.ellipse((x+41,y-5,x+51,y+5),fill=ink)
            label(x+78,y,f"任务 {j:02d}",23,"#92a6c4")
            label(x+264,y,text,27,ink,True)
            age=max(0,int(now-ts))
            detail=f"运行 {age//60:02d}:{age%60:02d}" if status=="task_started" else "更新 "+time.strftime("%H:%M:%S",time.localtime(ts))
            label(x+835,y,detail,23,"#b6c6de",anchor="rm")
    return im
