"""Global hotkeys + the Ctrl+C behind "read selection".

Everything that decides something is pure Python and unit-tested here. Windows uses RegisterHotKey
and SendInput (winkeys.py); other systems fall back to pynput. Both are imported lazily so the
module can be imported on machines without a display (CI).
"""

from __future__ import annotations

import logging
import sys
from typing import Callable, Iterable, NamedTuple

log = logging.getLogger(__name__)

_MODIFIERS = {
    "ctrl": "<ctrl>",
    "control": "<ctrl>",
    "alt": "<alt>",
    "shift": "<shift>",
    "meta": "<cmd>",
    "win": "<cmd>",
    "cmd": "<cmd>",
    "super": "<cmd>",
}
_SPECIAL = {
    "space": "<space>",
    "tab": "<tab>",
    "enter": "<enter>",
    "return": "<enter>",
    "esc": "<esc>",
    "escape": "<esc>",
    "backspace": "<backspace>",
    "del": "<delete>",
    "delete": "<delete>",
    "ins": "<insert>",
    "insert": "<insert>",
    "home": "<home>",
    "end": "<end>",
    "pgup": "<page_up>",
    "pageup": "<page_up>",
    "pgdown": "<page_down>",
    "pagedown": "<page_down>",
    "up": "<up>",
    "down": "<down>",
    "left": "<left>",
    "right": "<right>",
    "pause": "<pause>",
    "scrolllock": "<scroll_lock>",
    "printscreen": "<print_screen>",
    "capslock": "<caps_lock>",
    "numlock": "<num_lock>",
}

# RegisterHotKey modifier bits
MOD_ALT, MOD_CTRL, MOD_SHIFT, MOD_WIN = 1, 2, 4, 8
_MOD_BITS = {"<ctrl>": MOD_CTRL, "<alt>": MOD_ALT, "<shift>": MOD_SHIFT, "<cmd>": MOD_WIN}
_VK = {
    "<backspace>": 0x08,
    "<tab>": 0x09,
    "<enter>": 0x0D,
    "<pause>": 0x13,
    "<caps_lock>": 0x14,
    "<esc>": 0x1B,
    "<space>": 0x20,
    "<page_up>": 0x21,
    "<page_down>": 0x22,
    "<end>": 0x23,
    "<home>": 0x24,
    "<left>": 0x25,
    "<up>": 0x26,
    "<right>": 0x27,
    "<down>": 0x28,
    "<print_screen>": 0x2C,
    "<insert>": 0x2D,
    "<delete>": 0x2E,
    "<num_lock>": 0x90,
    "<scroll_lock>": 0x91,
}
_VK |= {f"<f{n}>": 0x6F + n for n in range(1, 25)}
# Russian and Ukrainian letters -> the key they sit on, for hotkeys recorded on a layout that
# is no longer installed ("ґ" is AltGr+U).
_CYRILLIC_VK = dict(zip("йцукенгшщзфывапролдячсмитьіґ", map(ord, "QWERTYUIOPASDFGHJKLZXCVBNMSU")))
_CYRILLIC_VK |= {
    "ё": 0xC0, "х": 0xDB, "ъ": 0xDD, "ї": 0xDD, "ж": 0xBA, "э": 0xDE, "є": 0xDE, "б": 0xBC, "ю": 0xBE,
}

ALREADY_USED = "already used by another app"
ASSIGNED_TWICE = "assigned twice"


class HotkeyParseError(ValueError):
    pass


class Hotkey(NamedTuple):
    mods: int  # MOD_* bits
    vk: int  # Windows virtual-key code


class Layout(NamedTuple):
    """An installed keyboard layout. `scan` works like VkKeyScanExW: low byte = key code,
    high byte = 1 Shift | 2 Ctrl | 4 Alt, -1 = the layout can't type the character."""

    id: int
    scan: Callable[[str], int]


def _parse(seq: str) -> tuple[list[str], str]:
    """Split a Qt key sequence string into (modifiers, key), both in pynput spelling."""
    if not seq or not seq.strip():
        raise HotkeyParseError("empty hotkey")
    parts = [p.strip() for p in seq.replace(" ", "").split("+") if p.strip()]
    # "Ctrl++" (plus key) shows up as an empty part; handle it
    if seq.strip().endswith("+") and (not parts or parts[-1].lower() in _MODIFIERS):
        parts.append("+")
    if not parts:
        raise HotkeyParseError(f"cannot parse hotkey {seq!r}")
    mods: list[str] = []
    key: str | None = None
    for p in parts:
        low = p.lower()
        if low in _MODIFIERS:
            m = _MODIFIERS[low]
            if m not in mods:
                mods.append(m)
            continue
        if key is not None:
            raise HotkeyParseError(f"more than one non-modifier key in {seq!r}")
        if low in _SPECIAL:
            key = _SPECIAL[low]
        elif len(low) >= 2 and low[0] == "f" and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
            key = f"<{low}>"
        elif len(p) == 1:
            key = low
        else:
            raise HotkeyParseError(f"unsupported key {p!r} in {seq!r}")
    if key is None:
        raise HotkeyParseError(f"hotkey {seq!r} has no main key")
    return mods, key


def qt_to_pynput(seq: str) -> str:
    """Convert a Qt key sequence string ("Ctrl+Alt+R", "F5", "Shift+Space") to pynput syntax
    ("<ctrl>+<alt>+r", "<f5>", "<shift>+<space>")."""
    mods, key = _parse(seq)
    return "+".join([*mods, key])


def parse_hotkey(seq: str, layouts: Iterable[Layout] = ()) -> Hotkey:
    """Convert a Qt key sequence string to a Windows hotkey, independent of the active layout.

    `layouts` are only needed for keys other than A-Z, 0-9 and the named ones.
    """
    names, key = _parse(seq)
    mods = sum(_MOD_BITS[m] for m in names)
    if key in _VK:
        return Hotkey(mods, _VK[key])
    if key.isascii() and key.isalnum():
        return Hotkey(mods, ord(key.upper()))
    code = _scan_layouts(key, layouts)
    if code is None:
        raise HotkeyParseError(f"no key for {key!r} on the installed keyboard layouts")
    state = code >> 8
    if state & 1:
        mods |= MOD_SHIFT
    if state & 6:
        mods |= MOD_CTRL | MOD_ALT
    return Hotkey(mods, code & 0xFF)


def _scan_layouts(ch: str, layouts: Iterable[Layout]) -> int | None:
    """Key code + shift state for a character: unshifted before Shift before AltGr, then Latin
    layouts before the others, then by layout id."""
    hits = []
    for layout in layouts:
        code = layout.scan(ch)
        state = code >> 8
        if code != -1 and state in (0, 1, 6, 7):
            hits.append((state, layout.scan("a") == -1, layout.id, code))
    if hits:
        return min(hits)[-1]
    return _CYRILLIC_VK.get(ch)


def resolve_hotkey(seq: str):
    """The key a hotkey string stands for. Equal results mean the same key."""
    return _default_backend().resolve(seq)


# Rarely needed for anything else, so they may be hotkeys on their own.
_FREE_KEYS = {"<insert>", "<pause>", "<scroll_lock>", "<print_screen>"}
_FREE_KEYS |= {f"<f{n}>" for n in range(1, 25)}


def needs_modifier(seq: str) -> bool:
    """True for typing and navigation keys without Ctrl, Alt or Win. A registered hotkey is taken
    away from every app, so a bare "A" or Esc could no longer be used anywhere."""
    mods, key = _parse(seq)
    return key not in _FREE_KEYS and not {"<ctrl>", "<alt>", "<cmd>"}.intersection(mods)


def describe_failures(names: Iterable[str], seqs: Iterable[str], errors: Iterable[str | None]) -> str:
    """One message for the user about all hotkeys that don't work ("" = all fine)."""
    parts = []
    for name, seq, err in zip(names, seqs, errors):
        if err in (ALREADY_USED, ASSIGNED_TWICE):
            parts.append(f"{name}: {seq} is {err}.")
        elif err:
            parts.append(f"{name}: {seq} does not work ({err}).")
    return " ".join([*parts, "Pick another one in Settings > Hotkeys."]) if parts else ""


def altgr_text(mods: int, right_alt_down: bool, typed: Callable[[], str]) -> str:
    """The character the user meant to type, or "" if the hotkey should fire.

    Windows reports AltGr as Ctrl+Alt, so AltGr+U ("ґ" on a Ukrainian layout) also triggers a
    Ctrl+Alt+U hotkey. `typed` returns what the active layout types for the key with Ctrl+Alt.
    """
    ctrl_alt = MOD_CTRL | MOD_ALT
    if mods & ctrl_alt != ctrl_alt or not right_alt_down:
        return ""
    text = typed()
    return text if text.isprintable() else ""


_VK_SHIFTS = (0xA0, 0xA1)
_VK_ALTS = (0xA4, 0xA5)
_VK_WINS = (0x5B, 0x5C)
_VK_CTRLS = (0xA2, 0xA3)
MODIFIER_VKS = _VK_SHIFTS + _VK_ALTS + _VK_WINS + _VK_CTRLS  # release order: Ctrl last
_VK_MASK = 0xE8  # unassigned key code


def copy_events(down: set[int]) -> list[tuple[int, bool]]:
    """(key code, is release) events for Ctrl+C, given the modifier keys that are down now.

    The user is still holding the hotkey; without the releases the app would see Ctrl+Alt+C. They
    are pressed again at the end, otherwise a held Ctrl+Alt+R would go on as a plain "r".
    Releasing Win or Alt on its own opens the Start menu or the menu bar, and Ctrl+Shift or
    Alt+Shift can switch the layout, hence the masking key.

    AltGr is right Alt plus a left Ctrl that Windows presses and releases along with it. Pressing
    that Ctrl again here changes nothing, and it goes up when the user lets go of AltGr.
    """
    mask = [(_VK_MASK, False), (_VK_MASK, True)]
    held = [vk for vk in MODIFIER_VKS if vk in down]
    ctrl, c = _VK_CTRLS[0], ord("C")
    events = []
    if down.intersection(_VK_WINS) or (down.intersection(_VK_ALTS) and not down.intersection(_VK_CTRLS)):
        events += mask
    events += [(vk, True) for vk in held]
    events += [(ctrl, False), (c, False), (c, True), (ctrl, True)]
    events += [(vk, False) for vk in reversed(held)]
    if down.difference(_VK_CTRLS):
        events += mask
    return events


def stuck_keys(sent: list[tuple[int, bool]], down: set[int]) -> list[int]:
    """Keys to release if only these events of copy_events(down) got through, last one first.
    Keys in `down` are not included: they go up when the user lets go of them."""
    pressed: list[int] = []
    for vk, release in sent:
        if not release:
            pressed.append(vk)
        elif vk in pressed:
            pressed.remove(vk)
    return [vk for vk in reversed(pressed) if vk not in down]


Bindings = dict[str, Callable[[], None]] | list[tuple[str, Callable[[], None]]]


class HotkeyManager:
    """Registers global hotkeys; callbacks are invoked on the backend's own thread.

    Wrap callbacks with something that hops to the Qt thread (see app.py).
    """

    def __init__(self, backend=None):
        self._backend = backend or _default_backend()
        self._bindings: Bindings = []
        self.paused = False
        self.active: dict[str, str] = {}  # qt string -> pynput string
        self.failed: dict[str, str] = {}  # qt string -> error
        self.errors: list[str | None] = []  # one per binding, in order; None = works

    def start(self, bindings: Bindings) -> None:
        """bindings: {"Ctrl+Alt+R": callback, ...} or a list of such pairs, which can also hold
        (and report) the same key twice. Re-registering replaces everything."""
        self.stop()
        self._bindings = bindings
        pairs = list(bindings.items() if isinstance(bindings, dict) else bindings)
        self.errors = [None] * len(pairs)
        keys: dict = {}  # resolved key -> index in pairs
        for i, (qt_seq, _cb) in enumerate(pairs):
            if not qt_seq:
                continue
            try:
                key = self._backend.resolve(qt_seq)
            except HotkeyParseError as exc:
                self.errors[i] = str(exc)
                continue
            if key in keys:
                self.errors[i] = ASSIGNED_TWICE
                continue
            keys[key] = i
        if keys:
            results = self._backend.start([(k, _guard(pairs[i][1], pairs[i][0])) for k, i in keys.items()])
            for i, err in zip(keys.values(), results):
                self.errors[i] = err
        self.failed = {seq: err for (seq, _), err in zip(pairs, self.errors) if err}
        self.active = {
            pairs[i][0]: qt_to_pynput(pairs[i][0]) for i in keys.values() if self.errors[i] is None
        }

    def stop(self) -> None:
        self.paused = False
        self._bindings = []
        self._backend.stop()

    def pause(self) -> None:
        """Release the keys for a moment so they can be typed into the settings dialog."""
        if self._bindings:
            self._backend.stop()
            self.paused = True

    def resume(self) -> None:
        if self.paused:
            self.start(self._bindings)


def _default_backend():
    if sys.platform == "win32":
        from utter.winkeys import NativeHotkeys

        return NativeHotkeys()
    return _PynputHotkeys()


class _PynputHotkeys:
    """Fallback for macOS/Linux. Compares characters, so it depends on the active layout."""

    def __init__(self):
        self._listener = None

    resolve = staticmethod(qt_to_pynput)

    def start(self, items: list[tuple[str, Callable[[], None]]]) -> list[str | None]:
        try:
            from pynput import keyboard

            self._listener = keyboard.GlobalHotKeys(dict(items))
            self._listener.daemon = True
            self._listener.start()
        except Exception as exc:  # pragma: no cover
            log.error("failed to start hotkeys: %s", exc)
            self._listener = None
            return [str(exc)] * len(items)
        return [None] * len(items)

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:  # pragma: no cover
                pass
            self._listener = None


def _guard(cb: Callable[[], None], name: str) -> Callable[[], None]:
    def wrapped():
        try:
            cb()
        except Exception:  # pragma: no cover
            log.exception("hotkey handler %s failed", name)

    return wrapped


def send_copy() -> None:
    """Simulate Ctrl+C in the foreground app so the current selection lands in the clipboard.

    Releases our own modifiers first (the user is still holding the hotkey), otherwise the
    target app would see Ctrl+Alt+C.
    """
    if sys.platform == "win32":
        from utter.winkeys import send_copy as native_copy

        native_copy()
        return
    from pynput.keyboard import Controller, Key

    kb = Controller()
    for k in (Key.alt, Key.alt_l, Key.alt_r, Key.shift, Key.shift_l, Key.shift_r, Key.cmd, Key.ctrl, Key.ctrl_l, Key.ctrl_r):
        try:
            kb.release(k)
        except Exception:
            pass
    with kb.pressed(Key.ctrl):
        kb.press("c")
        kb.release("c")
