"""Small session counters. No USB probes, worker threads, or per-frame logging."""
from collections import deque
import ctypes as C
from ctypes import wintypes as W
import threading
import time


class Transfers:
    __slots__ = ("count","elapsed","peak","last","slow","failed","error_cmd","error_code")

    def __init__(self):
        self.count=self.elapsed=self.peak=self.last=self.slow=self.failed=0
        self.error_cmd=self.error_code=0

    def record(self, duration):
        # Called under the existing USB session lock. Keep only nanosecond counters.
        self.count+=1
        self.elapsed+=duration
        self.last=duration
        if duration>self.peak:self.peak=duration
        if duration>=250_000_000:self.slow+=1

    def failure(self,cmd,exc):
        self.failed+=1
        self.error_cmd=cmd
        self.error_code=getattr(exc,"winerror",None) or exc.errno or 0

    def summary(self):
        avg=self.elapsed/max(1,self.count)/1e6
        return (f"成功 {self.count} 次，平均 {avg:.1f} ms，最近 {self.last/1e6:.1f} ms，"
                f"峰值 {self.peak/1e6:.1f} ms")


class Memory(C.Structure):
    _fields_=[("cb",W.DWORD),("faults",W.DWORD)]+[(name,C.c_size_t) for name in
        ("peak","working","pp","p","npp","np","page","maxpage","private")]


def resources():
    # Pseudo-handle -1 belongs to this process. No OpenProcess or enumerating other apps.
    process=W.HANDLE(-1)
    mem=Memory(cb=C.sizeof(Memory))
    handles=W.DWORD()
    if not C.windll.kernel32.K32GetProcessMemoryInfo(process,C.byref(mem),mem.cb):
        raise OSError("memory")
    if not C.windll.kernel32.GetProcessHandleCount(process,C.byref(handles)):
        raise OSError("handles")
    return (mem.private/1048576,handles.value,threading.active_count(),
            C.windll.user32.GetGuiResources(process,0),C.windll.user32.GetGuiResources(process,1),
            mem.working/1048576)


def resource_text(sample):
    if sample is None:return "尚未采样"
    private,handles,threads,gdi,user,working=sample
    return (f"私有 {private:.1f} MiB，工作集 {working:.1f} MiB，句柄 {handles}，"
            f"Python 线程 {threads}，GDI {gdi}，USER {user}")


class Health:
    LIMIT=64*1024
    def __init__(self,path,usb):
        self.path=path
        self.usb=usb
        self.lock=threading.Lock()
        self.history=deque(maxlen=11)
        self.hour=deque(maxlen=11)
        self.hour_due=0
        self.context=None
        self.warning=""
        self.warn_due=0
        self.dropped=self.restored=0
        self.outage=None
        self.last_recovery=None
        self.online=False
        self.last_count=self.last_failed=self.last_slow=0
        self.report_due=0
        self.log_error=False
        self.config="正常"
        self.original_hook=None
        self.hook_due=0

    def log(self,message):
        try:
            with self.lock:
                if self.path.exists() and self.path.stat().st_size>=self.LIMIT:
                    self.path.replace(self.path.with_suffix(".1.log"))
                with self.path.open("a",encoding="utf-8") as file:
                    file.write(time.strftime("%Y-%m-%d %H:%M:%S ")+message[:500]+"\n")
                self.log_error=False
        except OSError:
            self.log_error=True

    def config_event(self,reason):
        self.config=reason
        self.log("配置 · "+reason)

    def lost(self,reason):
        if not self.online:return
        self.online=False
        self.dropped+=1
        self.outage=time.monotonic()
        self.last_count=self.usb.count
        self.log(f"USB 断开 · {reason} · 本次运行第 {self.dropped} 次")

    def success(self):
        if self.online or not self.usb.count:return
        if self.outage is not None:
            if self.usb.count<=self.last_count:return
            self.last_recovery=time.monotonic()-self.outage
            self.restored+=1
            self.log(f"USB 恢复 · {self.last_recovery:.2f} 秒 · 本次运行第 {self.restored} 次")
            self.outage=None
        self.online=True

    def connection(self):
        text=f"断开 {self.dropped} 次，恢复 {self.restored} 次"
        if self.outage is not None:
            text+=f"，已断开 {time.monotonic()-self.outage:.1f} 秒"
        elif self.last_recovery is not None:
            text+=f"，上次恢复用时 {self.last_recovery:.2f} 秒"
        return text

    def errors(self):
        u=self.usb
        msg=f"慢传输（≥250 ms）{u.slow} 次，I/O 失败 {u.failed} 次"
        if u.failed:msg+=f"，最近命令 {u.error_cmd}，错误码 {u.error_code}"
        return msg

    def observe(self,context,now,sample):
        # Ignore isolated allocation spikes and normal changes of display mode.
        if context!=self.context:
            self.context=context
            self.history.clear()
            self.hour.clear()
            self.hour_due=0
        self.history.append(sample)
        self.check_growth(self.history,now,"短期")
        if now>=self.hour_due:
            self.hour_due=now+360
            self.hour.append(sample)
            self.check_growth(self.hour,now,"长时")

    def check_growth(self,window,now,period):
        if len(window)<window.maxlen or now<self.warn_due:return
        growing=[]
        for (name,limit),values in zip((("私有内存 MiB",24),("句柄",64),("Python 线程",5),
                                       ("GDI",40),("USER",32)),zip(*window)):
            growth=min(values[-3:])-max(values[:3])
            if growth>=limit and sum(y>x for x,y in zip(values,values[1:]))>=5:
                growing.append(f"{name} +{growth:.0f}")
        if growing:
            self.warning=time.strftime("%H:%M:%S ")+period+" · "+"，".join(growing)
            self.warn_due=now+1800
            self.log("持续增长，建议复查 · "+self.warning)

    def sample(self,context):
        now=time.monotonic()
        try:
            self.observe(context,now,resources())
        except (OSError,AttributeError):
            if not self.history:self.warning="系统资源采样不可用"
        u=self.usb
        if (self.last_failed,self.last_slow)!=(u.failed,u.slow):
            self.log("USB · "+self.errors())
            self.last_failed,self.last_slow=u.failed,u.slow
        if now>=self.report_due:
            self.report_due=now+1800
            self.summary("自检")

    def summary(self,kind):
        sample=self.history[-1] if self.history else None
        self.log(f"{kind} · {resource_text(sample)} · USB {self.usb.summary()} · {self.errors()} · {self.connection()}")

    def thread_error(self,args):
        # Never retain exception objects, thread objects, paths or book content.
        if args.exc_type is not SystemExit and time.monotonic()>=self.hook_due:
            self.hook_due=time.monotonic()+60
            self.warning="线程异常 · "+args.exc_type.__name__
            self.log(self.warning)
        self.original_hook(args)

    def install(self):
        self.original_hook=threading.excepthook
        threading.excepthook=self.thread_error

    def close(self):
        if threading.excepthook==self.thread_error:
            threading.excepthook=self.original_hook
        self.summary("退出")

    def describe(self):
        try:
            sample=resources()
        except (OSError,AttributeError):
            sample=None
        lines=["USB 传输 · 本次运行",self.usb.summary(),self.errors(),self.connection(),
               "计时含 USB 会话建立、读写与等待应答，不含画面绘制。","",
               "进程资源 · 每分钟检查一次",resource_text(sample),
               "最近告警 · "+(self.warning or "暂无"),"配置备份 · "+self.config,
               "","最近记录 · "+self.path.name]
        if self.log_error:lines.append("日志写入失败，请检查目录权限和可用空间。")
        try:
            with self.path.open("rb") as file:
                file.seek(max(0,file.seek(0,2)-8192))
                lines.extend(reversed(file.read().decode("utf-8","replace").splitlines()[-12:]))
        except OSError:
            lines.append("暂无可读取的记录。")
        return "\n".join(lines)
