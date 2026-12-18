"""Opt-in GitHub stable updates. Loaded only on demand, no access tokens."""
from pathlib import Path
import sys
import hashlib
import json
import re
import time
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

CURRENT = "0.3.1"
REPO = "Jimmmy-oo/TURZX-readers"
API = "https://api.github.com/repos/" + REPO + "/releases/latest"
BASE = "https://github.com/" + REPO + "/releases/download/"
ROOT = Path(sys.executable).parent / ".updates"
HOSTS = {"api.github.com","github.com","release-assets.githubusercontent.com",
         "objects.githubusercontent.com","github-releases.githubusercontent.com"}


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in HOSTS:
            raise ValueError("拒绝非 GitHub 下载地址")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch(url):
    request = Request(url,headers={"User-Agent":"TurzxReader/"+CURRENT})
    from urllib.error import HTTPError
    opener=build_opener(ReleaseRedirect)
    for attempt in range(3):
        try:
            return opener.open(request,timeout=25)
        except HTTPError as exc:
            if exc.code<500 or attempt==2:
                raise
        except OSError:
            if attempt==2:
                raise
        time.sleep(attempt+1)


def release(data):
    if not isinstance(data,dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError("无法确认正式版本")
    tag = data.get("tag_name")
    if not isinstance(tag,str) or not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}",tag):
        raise ValueError("版本号异常")
    if tuple(map(int,tag[1:].split('.'))) <= tuple(map(int,CURRENT.split('.'))):
        return None
    name = f"TurzxReader-{tag[1:]}-windows-x64-Setup.exe"
    expected = BASE+tag+"/"+name
    assets = [a for a in data.get("assets",[]) if a.get("name")==name]
    if len(assets)!=1:
        raise ValueError("未找到对应的 Windows x64 安装包")
    asset = assets[0]
    size = asset.get("size")
    digest = asset.get("digest") or ""
    if (asset.get("state")!="uploaded" or asset.get("browser_download_url")!=expected or
            type(size) is not int or not 0<size<=512*1024**2 or
            not re.fullmatch(r"sha256:[a-f0-9]{64}",digest)):
        raise ValueError("安装包地址、大小或 SHA-256 不符合要求")
    return tag,name,expected,size,digest[7:]


def latest():
    with fetch(API) as response:
        raw=response.read(524289)
        if len(raw)>524288:
            raise ValueError("版本信息过大")
    return release(json.loads(raw))


def checked(path,size,digest):
    if not path.is_file() or path.is_symlink() or path.stat().st_size!=size:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source,"sha256").hexdigest()==digest


def download(info):
    import tempfile
    tag,name,address,size,digest = info
    ROOT.mkdir(exist_ok=True)
    if ROOT.is_junction() or ROOT.is_symlink():
        raise ValueError("下载目录不能是链接")
    dest=ROOT/name
    if checked(dest,size,digest):
        return dest,size,digest
    tmp=None
    try:
        with fetch(address) as response, tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as out:
            tmp=Path(out.name)
            while block:=response.read(256*1024):
                if out.tell()+len(block)>size:
                    raise ValueError("下载超过预期长度")
                out.write(block)
        if not checked(tmp,size,digest):
            raise ValueError("文件大小或 SHA-256 校验失败，已取消更新")
        tmp.replace(dest)
        return dest,size,digest
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def launch(package):
    import subprocess
    from tkinter import messagebox
    path,size,digest=package
    try:
        if not checked(path,size,digest):
            raise ValueError("安装包校验失败")
        subprocess.Popen([str(path)],cwd=str(path.parent))
    except (OSError,ValueError) as exc:
        messagebox.showerror("无法启动安装程序",str(exc))


def run(app, action, complete, quiet=False):
    import threading
    from concurrent.futures import Future
    from tkinter import messagebox
    job=app.update_job=Future()
    def work():
        try:
            job.set_result(action())
        except Exception as exc:
            job.set_exception(exc)
    def poll():
        if app.closing:
            return
        if not job.done():
            app.root.after(250,poll)
            return
        app.update_job=None
        if job.exception() is not None:
            if not quiet:
                messagebox.showerror("软件更新",str(job.exception()),parent=app.root)
            return
        complete(job.result())
    threading.Thread(target=work,name="ReaderUpdate",daemon=True).start()
    app.root.after(250,poll)


def check(app, automatic=False):
    from tkinter import messagebox
    if app.update_job is not None:
        if not automatic:
            messagebox.showinfo("软件更新","正在检查或下载更新，请稍候。",parent=app.root)
        return
    if automatic and 0<=time.time()-app.last_checked<86400:
        return
    def ready(package):
        if messagebox.askyesno("校验通过","安装包已通过 SHA-256 校验。现在退出阅读器并启动安装向导？\n请在向导中确认安装目录。",parent=app.root):
            app.pending_install=package
            app.close()
    def result(info):
        app.last_checked=int(time.time())
        if app.auto_updates:
            app.schedule_save()
        if automatic:
            if info and app.auto_updates:
                app.desktop.show_notice(f"发现 {info[0]}，可在设置中选择软件更新。","图显阅读器 · 更新")
            return
        if not info:
            messagebox.showinfo("软件更新",f"已是最新正式版 v{CURRENT}。",parent=app.root)
        elif messagebox.askyesno("发现新版本",f"{info[0]}  ·  Windows x64  ·  {info[3]/1048576:.1f} MiB\n从 GitHub 下载安装程序？校验后会再次询问。",parent=app.root):
            run(app,lambda:download(info),ready)
    run(app,latest,result,automatic)


def menu(app):
    import tkinter as tk
    old=getattr(app,"updates_popup",None)
    if old:
        old.destroy()
    popup=app.updates_popup=tk.Menu(app.root,tearoff=False)
    popup.enabled=tk.BooleanVar(app.root,value=app.auto_updates)
    def toggle():
        app.auto_updates=not app.auto_updates
        app.save_progress()
        app.daily_update()
    popup.add_command(label=f"当前版本  v{CURRENT} · 本地优化版",state="disabled")
    popup.add_command(label="检查更新…" if not app.update_job else "正在检查或下载…",
                      command=lambda:check(app))
    popup.add_checkbutton(label="每天自动检查更新",variable=popup.enabled,
                          command=toggle)
    x,y=app.root.winfo_pointerxy()
    try:
        popup.tk_popup(x,y)
    finally:
        popup.grab_release()
