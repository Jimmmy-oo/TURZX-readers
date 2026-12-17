"""Per-theme corrections in upright panel pixels. No changes to vendor archives."""
import json
from pathlib import Path

SIZE = 1920, 480
BUILTIN = "blue-v1"


def path_for(directory, key):
    return Path(directory) / "theme-layouts" / (key + ".json")


def load(directory, key, *, bindings=False):
    if directory is None:
        return {}
    try:
        path = path_for(directory, key)
        if path.stat().st_size > 65536:
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        edits = {k: tuple(v) for k, v in raw.items() if not k.startswith(("@","_"))
                and isinstance(v, list) and len(v)==3 and type(v[2]) is bool
                and all(type(n) is int and abs(n)<limit for n, limit in zip(v, SIZE))}
        if bindings and isinstance(raw.get("_bindings"),dict):
            from dashboard_fields import Binding
            for name,values in list(raw["_bindings"].items())[:48]:
                try:
                    if name and not name.startswith(("@","_")):
                        edits["@"+name] = Binding(**values)
                except (TypeError,ValueError):
                    continue
        return edits
    except (ValueError, OSError, RecursionError):
        return {}


def save(directory, key, edits):
    from dataclasses import asdict
    payload = {k:v for k,v in edits.items() if not k.startswith("@")}
    widgets = {k[1:]:asdict(v) for k,v in edits.items() if k.startswith("@")}
    if widgets:
        payload["_bindings"] = widgets
    data = json.dumps(payload,ensure_ascii=False,indent=2)
    if len(widgets)>48 or len(data.encode("utf-8"))>65536:
        raise OSError("布局过大，最多可绑定 48 项数据。")
    path = path_for(directory, key)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(data, encoding="utf-8",newline="\n")
    tmp.replace(path)


def playback(directory,key):
    edits = load(directory,key,bindings=True)
    bindings = {k[1:]:edits.pop(k) for k in list(edits) if k.startswith("@")}
    if not bindings:
        return edits,None
    from dashboard_fields import Widgets
    widgets = Widgets(bindings,edits)
    return {**edits,**{k:(0,0,True) for k in bindings}}, widgets if widgets.active else None


def painter(edits):
    # Used by the built-in dial. Each instrument retains its own live values.
    def group(key, label, draw):
        dx, dy, hidden = edits.get(key, (0, 0, False))
        return (None if hidden else draw), dx, dy
    return group
