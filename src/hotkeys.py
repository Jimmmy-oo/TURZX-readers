"""Names and virtual key codes for configurable global shortcuts."""
import re

PREVIOUS = 1
NEXT = 2
SWITCH = 3
DEFAULTS = ("Up", "Down", "End")
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
KEYS = {
    "pgup": 0x21, "pageup": 0x21, "pgdn": 0x22, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "home": 0x24, "end": 0x23, "space": 0x20,
}

def parse(text):
    parts = text.casefold().replace(" ", "").split("+")
    if not 1 <= len(parts) <= 2 or len(parts) == 2 and parts[0] not in MODIFIERS:
        raise ValueError("请输入一个键，或一个修饰键加一个键。")
    modifiers = MODIFIERS[parts[0]] if len(parts) == 2 else 0
    name = parts[-1]
    if name in KEYS:
        return modifiers, KEYS[name]
    if re.fullmatch(r"f(?:[1-9]|1[0-9]|2[0-4])", name):
        return modifiers, 0x6F + int(name[1:])
    if modifiers and re.fullmatch(r"[a-z0-9]", name):
        return modifiers, ord(name.upper())
    raise ValueError("可用 PgUp、PgDn、方向键、F1–F24，或 Alt+J 这类组合。")
