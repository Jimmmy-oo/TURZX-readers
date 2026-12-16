"""The tests run only against generated books in a temporary directory."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile
import pytest
import reader as r
import bookshelf
import desktop_ui as ui


@pytest.fixture
def app(tmp_path,monkeypatch):
    monkeypatch.setattr(r,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(r,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(r,"APP_DIR",tmp_path)
    monkeypatch.setattr(r,"DesktopControls",Mock())
    monkeypatch.setattr(r.messagebox,"showwarning",Mock())
    monkeypatch.setattr(r.messagebox,"askyesno",Mock(return_value=True))
    root=r.tk.Tk()
    root.withdraw()
    a=r.Reader(root)
    a.queue_frame=Mock()
    a.desktop.session_locked=False
    yield a
    a.close()


def book(folder,name="原书.txt",encoding="utf-8-sig"):
    path=folder/name
    path.write_text("第1话 远行\n"+"海风吹过小岛，水面上泊着一艘小船。\n"*200,encoding=encoding)
    return path.resolve()


def move_sample(path):
    target=path.with_name("新位置"+path.suffix)
    assert target.parent==path.parent and not target.exists()
    path.rename(target)
    return target


def read_state():
    return json.loads(r.STATE.read_text("utf8"))


@pytest.mark.parametrize("encoding",["utf-8-sig","gb18030","utf-16"])
def test_relocate_current_and_scroll(app,tmp_path,encoding,monkeypatch):
    a=app
    old=book(tmp_path,encoding=encoding)
    a.open_book(old)
    a.set_chapter_mode("hua")
    a.next()
    a.next()
    a.save_progress()
    record=deepcopy(a.state[str(old)])
    new=move_sample(old)
    prior=a.chapter_cancel
    a.ui.open_panel("shelf")
    monkeypatch.setattr(r.filedialog,"askopenfilename",lambda **kw:str(new))
    a.ui.manage_book(old,True)
    new=verified_copy(new,a.path)
    r.messagebox.askyesno.assert_not_called()
    r.messagebox.showwarning.assert_not_called()
    s=read_state()
    assert prior.is_set()
    assert str(old) not in s and s[str(new)]==record
    assert s["_shelf"]==[str(new)] and s["_last_book"]==str(new)
    assert s["_chapter_modes"]=={str(new):"hua"}
    assert a.chapter_mode=="hua" and a.encoding==encoding and a.path==new and a.text_path==new
    assert a.history==record["line_history"] and a.chapter_key[0]==new
    assert a.previous_book()==new
    a.previous()
    assert a.history[-1]<record["history"][-1]
    a.next()
    assert a.history[-1]==record["history"][-1]
    a.state=read_state()
    a.path=None
    a.text_encoding.set("自动编码")
    a.open_book(a.previous_book(),start_display=False)
    assert a.encoding==encoding and a.chapter_mode=="hua" and a.history==record["line_history"]


def test_epub_relocation(app,tmp_path):
    old=tmp_path/"样本.epub"
    with ZipFile(old,"w") as z:
        z.writestr("META-INF/container.xml",'<container><rootfile full-path="book.opf"/></container>')
        z.writestr("book.opf",'<package><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml","<h1>第一章 夜空</h1>"+"<p>银河在上，林间有风。</p>"*200)
    a=app
    a.open_book(old)
    a.next()
    old_cache=a.text_path
    record=deepcopy(a.state[str(old)])
    new=move_sample(old)
    assert a.relocate_book(old,new)
    new=verified_copy(new,a.path)
    assert a.text_path!=old_cache and a.text_path.read_bytes()==old_cache.read_bytes()
    assert a.history==record["line_history"] and read_state()[str(new)]==record
    content=new.read_bytes()
    a.remove_book(new)
    assert new.read_bytes()==content


def test_remove_active_with_confirmation(app,tmp_path):
    a=app
    path=book(tmp_path)
    a.open_book(path)
    a.set_chapter_mode("episode")
    a.next()
    a.save_progress()
    before=read_state()
    raw=path.read_bytes()
    a.ui.open_panel("shelf")
    a.ui.p=ui.Painter()
    a.ui.targets=[]
    a.ui.shelf()
    a.ui.scale=1
    a.ui.ox=a.ui.oy=0
    hit=a.ui.find(type("Point",(),dict(x=423,y=208)))
    assert hit>=0
    click=a.ui.targets[hit][-1]
    r.messagebox.askyesno.return_value=False
    click()
    assert json.loads(json.dumps(a.state))==before and a.path==path
    assert r.messagebox.askyesno.call_args.kwargs["default"]=="no"
    r.messagebox.askyesno.return_value=True
    prior=a.chapter_cancel
    click()
    assert prior.is_set() and a.path is None and a.chapter_key is None
    assert not a.lines and not a.chapter_by_title and not a.forward_offsets
    assert a.screen_mode=="fullscreen" and a.ui.view=="shelf"
    assert len(a.active_hotkeys(a.parse_hotkeys(a.hotkey_pair)))==1
    a.refresh()
    a.save_progress()
    s=read_state()
    assert str(path) not in s and not s["_shelf"] and "_last_book" not in s
    assert not s["_chapter_modes"] and not bookshelf.shelves(s)
    assert path.read_bytes()==raw and a.previous_book() is None


def test_preserve_other_open_book(app,tmp_path):
    a=app
    p=book(tmp_path)
    q=book(tmp_path,"另一本.txt")
    a.open_book(p)
    a.set_chapter_mode("hua")
    a.next()
    a.open_book(q)
    a.set_chapter_mode("episode")
    prior=a.chapter_key
    other=deepcopy(a.state[str(q)])
    target=move_sample(p)
    before=deepcopy(a.state)
    with pytest.raises(ValueError,match="已有书架记录"):
        a.relocate_book(p,q)
    assert a.state==before
    assert a.relocate_book(p,target)
    target=verified_copy(target,Path(a.state["_shelf"][1]))
    assert a.state["_shelf"]==[str(q),str(target)] and a.state["_last_book"]==str(q)
    assert a.state[str(target)]==before[str(p)]
    a.remove_book(target)
    assert a.path==q and a.chapter_key==prior and a.state[str(q)]==other
    assert a.state["_chapter_modes"]=={str(q):"episode"} and target.exists()


def test_version_mismatch(app,tmp_path):
    a=app
    old=book(tmp_path)
    a.open_book(old)
    a.set_chapter_mode("hua")
    for _ in range(10):a.next()
    a.save_progress()
    new=move_sample(old)
    new.write_text("新内容是一个中文句子。\n"*100,encoding="utf8")
    before=deepcopy(a.state)
    r.messagebox.askyesno.return_value=False
    assert not a.relocate_book(old,new)
    assert a.state==before and json.loads(json.dumps(before))==read_state()
    r.messagebox.askyesno.return_value=True
    assert a.relocate_book(old,new)
    new=verified_copy(new,a.path)
    s=read_state()
    assert a.chapter_mode=="hua"
    assert s[str(new)]["page"]==before[str(old)]["page"]
    assert a.history==s[str(new)]["line_history"]
    assert abs(a.history[-1]/a.total_bytes-before[str(old)]["history"][-1]/before[str(old)]["text_bytes"])<0.005
    with new.open(encoding=a.encoding) as f:
        for pos in a.history:
            f.seek(pos)
            assert f.read(1)


def test_save_failure_and_bad_input(app,tmp_path,monkeypatch):
    a=app
    old=book(tmp_path)
    a.open_book(old)
    a.save_progress()
    before=deepcopy(a.state)
    target=move_sample(old)
    with pytest.raises(OSError):a.relocate_book(old,tmp_path/"missing.txt")
    wrong=book(tmp_path,"other.epub")
    with pytest.raises(ValueError):a.relocate_book(old,wrong)
    with monkeypatch.context() as patch:
        patch.setattr(r,"write_state",Mock(side_effect=OSError("read-only")))
        with pytest.raises(OSError):a.remove_book(old)
        with pytest.raises(OSError):a.relocate_book(old,target)
    assert a.state==before and json.loads(json.dumps(before))==read_state() and a.path==old
    assert target.is_file() and wrong.is_file()


@pytest.mark.parametrize("enc",["utf-8-sig","gb18030","utf-16"])
def test_rebase_characters(tmp_path,enc):
    path=book(tmp_path,encoding=enc)
    n=path.stat().st_size
    old={"text_bytes":n*2,"line_history":list(range(0,n*2,31)),"history":[0,n]}
    bookshelf.remap_history(old,path,enc,n)
    with path.open(encoding=enc) as f:
        for pos in old["line_history"]+old["history"]:
            f.seek(pos)
            assert f.read(1)


def test_cold_relocate_missing_last_book(app,tmp_path,monkeypatch):
    a=app
    old=tmp_path/"已移走.txt"
    subfolder=tmp_path/"子目录"
    subfolder.mkdir()
    new=book(subfolder,"更新后的名字.txt","gb18030")
    stat=new.stat()
    with new.open(encoding="gb18030") as text:
        text.readline()
        pos=text.tell()
    record={"signature":[stat.st_size,stat.st_mtime_ns],"encoding":"gb18030",
            "page":3,"history":[0,pos],"line_history":[0,pos],"line_size":a.layout_size,
            "layout":a.style.save(),"text_bytes":stat.st_size}
    r.write_state({"_last_book":str(old),"_shelf":[str(old)],str(old):record,
                   "_chapter_modes":{str(old):"hua"}})
    a.state=r.load_state()
    a.select_screen_mode(True)
    assert a.path is None and a.previous_book() is None
    a.ui.open_panel("shelf")
    a.ui.p=ui.Painter()
    a.ui.targets=[]
    a.ui.shelf()
    a.ui.scale=1
    a.ui.ox=a.ui.oy=0
    hit=a.ui.find(type("Point",(),dict(x=412,y=263)))
    assert hit>=0
    choose=Mock(side_effect=["",str(new)])
    monkeypatch.setattr(r.filedialog,"askopenfilename",choose)
    click=a.ui.targets[hit][-1]
    click()
    assert a.state["_last_book"]==str(old)
    click()
    r.messagebox.askyesno.assert_not_called()
    r.messagebox.showwarning.assert_not_called()
    new=verified_copy(new,a.path)
    assert a.previous_book()==new and a.screen_mode=="fullscreen"
    assert a.path==new and a.history==[0,pos] and a.chapter_mode=="hua"
    assert a.state["_chapter_modes"]=={str(new):"hua"}
    a.select_screen_mode(False)
    assert a.lines[0].startswith("海风")
    assert a.history[-1]==pos and a.page_number==3


def test_missing_book_can_be_removed_without_touching_current(app,tmp_path):
    path=book(tmp_path)
    app.open_book(path)
    broken=tmp_path/"失效文件.epub"
    app.state["_shelf"] += [str(broken),str(broken)]
    app.state[str(broken)]={"signature":[1,2]}
    app.remove_book(broken)
    assert read_state()["_shelf"]==[str(path)]
    assert str(broken) not in read_state()
    assert app.path==path and app.screen_mode=="reading"


def test_corrupt_epub_does_not_replace_link(app,tmp_path):
    old=tmp_path/"absent.epub"
    app.state["_shelf"]=[str(old)]
    app.state[str(old)]={"signature":[123,456],"page":4}
    before=deepcopy(app.state)
    path=book(tmp_path,"invalid.epub")
    with pytest.raises(ValueError):
        app.relocate_book(old,path)
    assert app.state==before


def dropped_epub(tmp_path):
    old=tmp_path/"远方 星海🌊.EPUB"
    with ZipFile(old,"w") as z:
        z.writestr("META-INF/container.xml",'<container><rootfile full-path="book.opf"/></container>')
        z.writestr("book.opf",'<package><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml","<h1>第一章 夜空</h1>"+"<p>银河在上，林间有风。</p>"*200)
    return old.resolve()


def verified_copy(src,dest):
    assert dest!=src and dest.name==src.name and dest.parent.parent==r.BOOK_CACHE/"Library"
    assert dest.read_bytes()==src.read_bytes() and not dest.samefile(src)
    return dest


def wait_import(app):
    import time
    end=time.monotonic()+5
    while app.book_jobs:
        assert time.monotonic()<end
        app.root.update()
        time.sleep(.008)


def drop(app,*paths):
    before=(app.path,app.screen_mode,app.state.get("_last_book"),app.ui.view,list(app.history))
    app.drop_books([str(p) for p in paths])
    wait_import(app)
    assert before==(app.path,app.screen_mode,app.state.get("_last_book"),app.ui.view,app.history)


def test_drop_single_resume(app,tmp_path):
    source=book(tmp_path,"中文 空格🌊.TXT","gb18030")
    app.select_screen_mode(True)
    drop(app,source)
    path=verified_copy(source,Path(read_state()["_shelf"][0]))
    assert app.path is None and app.previous_book() is None
    app.ui.open_shelf_book(path)
    app.set_chapter_mode("hua")
    app.next()
    app.save_progress()
    pos=app.history[-1]
    drop(app,source)
    assert len(bookshelf.shelves(app.state))==1
    move_sample(source)
    epub=dropped_epub(tmp_path)
    drop(app,epub)
    other=verified_copy(epub,Path(app.state["_shelf"][0]))
    move_sample(epub)
    app.ui.open_shelf_book(other)
    assert app.path==other and app.text_path!=other
    app.ui.open_shelf_book(path)
    assert app.encoding=="gb18030" and app.chapter_mode=="hua"
    assert app.history[-1]==pos>0 and bookshelf.shelves(read_state())==[str(path),str(other)]


def test_drop_batch(app,tmp_path):
    old=book(tmp_path)
    app.ui.open_shelf_book(bookshelf.library_copy(r.BOOK_CACHE,old))
    current=app.path
    app.next()
    app.save_progress()
    before=deepcopy(app.state[str(current)])
    a=book(tmp_path,"新书.txt")
    b=dropped_epub(tmp_path)
    bad=book(tmp_path,"坏.epub")
    app.ui.open_panel("shelf")
    drop(app,old,a,b,a,bad,tmp_path,tmp_path/"a.pdf")
    state=read_state()
    last,one,two=map(Path,bookshelf.shelves(state))
    verified_copy(a,one)
    verified_copy(b,two)
    assert last==current and state[str(current)]==before and app.screen_mode=="reading"
    assert "新增 2 本" in app.ui.shelf_message and str(two) not in state
    drop(app,a,b)
    assert read_state()==state and "新增 0 本" in app.ui.shelf_message


def test_drop_invalid(app,tmp_path):
    empty=tmp_path/"空.txt"
    empty.touch()
    before=deepcopy(app.state)
    drop(app,empty,book(tmp_path,"坏.epub"),tmp_path/"not-here.txt",book(tmp_path,"无关.exe"),tmp_path)
    r.messagebox.showwarning.assert_called_once()
    assert app.state==before and app.path is None


def test_drop_save_failure(app,tmp_path,monkeypatch):
    before=deepcopy(app.state)
    monkeypatch.setattr(r,"write_state",Mock(side_effect=OSError("无法保存")))
    drop(app,book(tmp_path),dropped_epub(tmp_path))
    assert app.state==before
    r.messagebox.showwarning.assert_called_once()


def test_cached_versions_and_prune(app,tmp_path):
    import os,cache_policy
    source=book(tmp_path,"c"*64+".txt")
    os.utime(source,(1_600_000_000,1_600_000_000))
    drop(app,source)
    first=verified_copy(source,Path(app.state["_shelf"][0]))
    before=first.read_bytes()
    source.write_text("修订版",encoding="utf-8")
    drop(app,source)
    second=verified_copy(source,Path(app.state["_shelf"][0]))
    assert first!=second
    cache_policy.trim(r.BOOK_CACHE,cache_policy.BOOK,0,set())
    app.remove_book(first)
    assert first.read_bytes()==before and source.read_bytes()==second.read_bytes()


def test_explicit_open(app,tmp_path,monkeypatch):
    source=book(tmp_path)
    monkeypatch.setattr(r.filedialog,"askopenfilename",lambda **kw:str(source))
    app.open_dialog()
    verified_copy(source,app.path)
    assert app.screen_mode=="reading"
    app.next()
    pos=app.history[-1]
    app.open_dialog()
    assert app.history[-1]==pos>0 and len(bookshelf.shelves(app.state))==1


def test_drop_disk_failure(app,tmp_path,monkeypatch):
    import tempfile
    source=book(tmp_path)
    before=deepcopy(app.state)
    monkeypatch.setattr(tempfile,"NamedTemporaryFile",Mock(side_effect=OSError("disk full")))
    drop(app,source)
    assert app.state==before and source.is_file()
    r.messagebox.showwarning.assert_called_once()


def test_drop_windows_message(app,tmp_path):
    # Deliver a Unicode DROPFILES block to the real wrapper, without USB or global hotkeys.
    import ctypes as c
    import desktop_controls as d
    import threading,struct
    from collections import deque
    root=app.root
    root.geometry("+12000+12000")
    root.deiconify()
    root.update()
    ctrl=d.DesktopControls.__new__(d.DesktopControls)
    ctrl.root=root
    ctrl.drop_hwnd=None
    ctrl.closed=ctrl.refresh_media=False
    ctrl.volume=d.VolumeMatch()
    ctrl.drop_proc=d.SubclassProc(ctrl.drop_message)
    ctrl.events=deque()
    ctrl.wake=threading.Event()
    ctrl.on_drop=app.drop_books
    mode=app.screen_mode
    path=book(tmp_path,"中文 长篇🌊.txt")
    other=dropped_epub(tmp_path)
    try:
        for paths in ([path,other],[path]):
            ctrl.enable_drop()
            hwnd=ctrl.drop_hwnd
            assert hwnd and d.user.GetWindowLongW(hwnd,-20)&16
            payload=struct.pack("<Iiiii",20,0,0,0,1)+("\0".join(map(str,paths))+"\0\0").encode("utf-16le")
            data=d.bind(d.kernel,"GlobalAlloc",c.c_void_p,d.W.UINT,c.c_size_t)(0,len(payload))
            assert data
            c.memmove(data,payload,len(payload))
            ctrl.wake.clear()
            assert d.post(hwnd,d.WM_DROPFILES,data,0)
            root.update()
            assert ctrl.wake.is_set() and len(ctrl.events)==1
            ctrl.dispatch()
            wait_import(app)
            one,two=map(Path,bookshelf.shelves(app.state))
            verified_copy(path,one)
            verified_copy(other,two)
            assert app.path is None and app.screen_mode==mode
            ctrl.disable_drop()
            assert not d.user.GetWindowLongW(hwnd,-20)&16
            root.withdraw()
            root.update()
            root.deiconify()
            root.update()
        assert app.path is None and app.screen_mode==mode
    finally:
        ctrl.disable_drop()
