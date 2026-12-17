"""Read-only local task lifecycle indicators. Never relay task text."""
import re
from datetime import datetime
import time
from contextlib import closing
from pathlib import Path

HOME = Path.home()
START = re.compile(rb'(?m)^\{"timestamp":"(?P<ts>[^"]{1,40})",(?:"ordinal":\d+,)?"type":"event_msg","payload":\{"type":"(task_started|task_complete|task_failed|turn_aborted|request_user_input|exec_approval_request|apply_patch_approval_request|user_message)"')
LABELS = {"task_started":"执行中", "task_complete":"已完成", "turn_aborted":"已中断","task_failed":"失败",
          "request_user_input":"等待回复", "exec_approval_request":"等待审批",
          "apply_patch_approval_request":"等待审批", "user_message":"已收到输入",
          "running":"执行中","queued":"排队中","submitted":"待复核","accepted":"已验收",
          "blocked":"受阻","revision":"待修改","dispatching":"处理中","completed":"已完成",
          "unknown":"结果未知","claimed":"已领取","failed":"失败",
          "CASCADE_RUN_STATUS_IDLE":"空闲","CASCADE_RUN_STATUS_RUNNING":"执行中",
          "CASCADE_RUN_STATUS_WAITING_FOR_USER":"等待确认"}


def rows(path, sql):
    import sqlite3
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.04)) as db:
        db.execute("pragma query_only=ON")
        db.execute("pragma cache_size=-128")
        return db.execute(sql).fetchall()


def codex(cache):
    root = HOME/".codex"
    # Windows can keep an old mtime while Codex appends to an open rollout.
    # Use the thread index for recency and the lifecycle event for actual status.
    paths = rows(root/"state_5.sqlite",
                 "select rollout_path from threads where archived=0 and thread_source='user' "
                 "and updated_at>=unixepoch()-3600 order by updated_at desc limit 12")
    active = {}
    for (name,) in paths:
        p = Path(name.removeprefix("\\\\?\\"))
        if not p.is_relative_to(root/"sessions") or p.suffix != ".jsonl":
            continue
        try:
            size = p.stat().st_size
            old, state, stamp = cache.get(name,(0,"",0))
            if old != size:
                if old>size:
                    old,state,stamp=0,"",0
                # Search backwards on first use. Large tool outputs can put the
                # latest lifecycle event several MiB behind the end of a log.
                edge=size
                floor=max(0,old-256,size-16*1024**2)
                with p.open("rb") as f:
                    while edge>floor:
                        left=max(floor,edge-512*1024)
                        f.seek(left)
                        chunk=f.read(edge-left+256)
                        latest=None
                        for match in START.finditer(chunk):
                            latest=match
                        if latest:
                            state=latest[2].decode()
                            stamp=datetime.fromisoformat(latest["ts"].decode()).timestamp()
                            break
                        edge=left
                cache[name]=size,state,stamp
            if state:
                active[name] = (state, stamp)
        except OSError:
            continue
    for name in list(cache):
        if name not in active and (name,) not in paths:
            del cache[name]
    return active


def agy():
    return {key:(status,stamp) for key,status,stamp in rows(
        HOME/".gemini/antigravity/conversation_summaries.db",
        "select conversation_id,status,strftime('%s',last_modified_time) from conversation_summaries order by last_modified_time desc limit 12")}


class Watch:
    def __init__(self):
        self.cache = {}
        self.sources = {"Codex":lambda:codex(self.cache),"agy":agy}
        self.snapshot = ()
        self.previous = {}
        self.summary = "等待状态采样"
        self.message = ""
        self.end = 0

    def compact(self):
        values=dict(self.snapshot)
        def label(name):
            if name not in values:
                return name+"  读取中"
            if values[name] is None:
                return name+"  不可用"
            recent=[s for s,t in values[name] if time.time()-t<3600]
            if not recent:
                return name+"  无近期记录"
            active=sum(s in ("task_started","CASCADE_RUN_STATUS_RUNNING") for s in recent)
            waiting=next((LABELS[s] for s in recent if LABELS.get(s,"").startswith("等待")),None)
            text=waiting or (f"执行中 ×{active}" if active else LABELS.get(recent[0],"状态未知"))
            return name+"  "+text
        return label("Codex"),label("agy"),0

    def scan(self):
        import sqlite3
        info, notices, snapshot = [], [], []
        now = time.time()
        for name, source in self.sources.items():
            try:
                states = {key:(status,float(stamp)) for key,(status,stamp) in source().items()
                          if stamp is not None and 0 < float(stamp) < now+5}
            except (sqlite3.Error,OSError,ValueError,TypeError):
                snapshot.append((name,None))
                info.append(name+"   状态不可用")
                continue
            last = self.previous.get(name)
            self.previous[name] = states
            recent = sorted(states.items(),key=lambda item:item[1][1],reverse=True)
            snapshot.append((name,tuple(value for _,value in recent)))
            if recent:
                status, stamp = recent[0][1]
                label = LABELS.get(status, "状态未知")
                if now-stamp > 3600:
                    label = "近期无更新"
                active = sum(kind in ("task_started","running","dispatching","CASCADE_RUN_STATUS_RUNNING")
                             and now-ts < 3600 for kind,ts in states.values())
                if active:
                    label = f"执行中 {active} 项 · 最近 {label}"
                info.append(name+"   "+label+"   "+time.strftime("%m-%d %H:%M",time.localtime(stamp)))
            else:
                info.append(name+"   近期无更新")
            if last is not None:
                for key,(status,stamp) in recent:
                    if (status in LABELS and now-60 <= stamp <= now+5
                            and last.get(key,(None,))[0] != status):
                        notices.append((status in ("blocked","submitted","failed") or
                                        LABELS[status].startswith("等待"),stamp,name+" · "+LABELS[status]))
        self.snapshot = tuple(snapshot)
        self.summary = "\n".join(info)
        if notices:
            self.message = max(notices)[2]
            self.end = time.monotonic()+6
        return self.message if time.monotonic()<self.end else ""
