"""Windows side of hotkeys.py: RegisterHotKey, keyboard layouts and SendInput via ctypes.

Hotkeys are key codes, not characters, so they work the same on every keyboard layout.
"""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes as w
from typing import Callable

from utter.hotkeys import (
    ALREADY_USED,
    MOD_SHIFT,
    MODIFIER_VKS,
    Hotkey,
    Layout,
    altgr_text,
    copy_events,
    parse_hotkey,
    stuck_keys,
)

log = logging.getLogger(__name__)

MOD_NOREPEAT = 0x4000
WM_QUIT, WM_TIMER, WM_USER, WM_HOTKEY = 0x0012, 0x0113, 0x0400, 0x0312
HELD_CHECK_MS = 20
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 1, 2, 4
VK_SHIFT, VK_CONTROL, VK_MENU, VK_CAPITAL, VK_RMENU = 0x10, 0x11, 0x12, 0x14, 0xA5
_EXTENDED_VKS = (0xA3, 0xA5, 0x5B, 0x5C)  # right Ctrl, right Alt, both Win keys


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", w.WORD),
        ("wScan", w.WORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):  # not used, but it sets the size of INPUT
    _fields_ = [
        ("dx", w.LONG),
        ("dy", w.LONG),
        ("mouseData", w.DWORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


def _declare(dll, name: str, restype, *argtypes) -> None:
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = argtypes


# Own instances: ctypes.windll is shared with every other library in the process.
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_declare(kernel32, "GetCurrentThreadId", w.DWORD)
_declare(user32, "RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_declare(user32, "UnregisterHotKey", w.BOOL, w.HWND, ctypes.c_int)
_declare(user32, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
_declare(user32, "GetMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_declare(user32, "PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_declare(user32, "SetTimer", ctypes.c_size_t, w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p)
_declare(user32, "KillTimer", w.BOOL, w.HWND, ctypes.c_size_t)
_declare(user32, "GetKeyboardLayoutList", ctypes.c_int, ctypes.c_int, ctypes.POINTER(w.HKL))
_declare(user32, "GetKeyboardLayout", w.HKL, w.DWORD)
_declare(user32, "GetForegroundWindow", w.HWND)
_declare(user32, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
_declare(user32, "VkKeyScanExW", ctypes.c_short, w.WCHAR, w.HKL)
_declare(user32, "MapVirtualKeyExW", w.UINT, w.UINT, w.UINT, w.HKL)
_declare(
    user32, "ToUnicodeEx", ctypes.c_int,
    w.UINT, w.UINT, ctypes.POINTER(ctypes.c_ubyte), w.LPWSTR, ctypes.c_int, w.UINT, w.HKL,
)
_declare(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
_declare(user32, "GetKeyState", ctypes.c_short, ctypes.c_int)
_declare(user32, "SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)


# ---- layouts ---------------------------------------------------------------


def layout_from_handle(hkl: int) -> Layout:
    # VkKeyScanExW takes one UTF-16 unit
    return Layout(hkl, lambda ch: user32.VkKeyScanExW(ch, hkl) if len(ch) == 1 and ch <= "\uffff" else -1)


def installed_layouts() -> list[Layout]:
    count = user32.GetKeyboardLayoutList(0, None)
    handles = (w.HKL * count)()
    count = user32.GetKeyboardLayoutList(count, handles)
    return [layout_from_handle(h) for h in handles[:count] if h]


def _foreground_layout() -> int | None:
    thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    return user32.GetKeyboardLayout(thread)


def text_with_altgr(vk: int, shift: bool, caps_lock: bool, hkl: int | None) -> str:
    """What the layout types for AltGr (= Ctrl+Alt) plus this key, "" if nothing."""
    state = (ctypes.c_ubyte * 256)()
    for key in (VK_CONTROL, VK_MENU, *([VK_SHIFT] if shift else [])):
        state[key] = 0x80
    state[VK_CAPITAL] = int(caps_lock)  # low bit = toggled on
    buf = ctypes.create_unicode_buffer(8)
    # Flag 4: don't change the keyboard state (dead keys). A negative result is a dead key.
    n = user32.ToUnicodeEx(vk, user32.MapVirtualKeyExW(vk, 0, hkl), state, buf, len(buf), 4, hkl)
    return buf[: abs(n)]


# ---- hotkeys ---------------------------------------------------------------


class NativeHotkeys:
    """One thread that owns the registered hotkeys and waits for them."""

    def __init__(self):
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def resolve(self, seq: str) -> Hotkey:
        return parse_hotkey(seq, installed_layouts())

    def start(self, items: list[tuple[Hotkey, Callable[[], None]]]) -> list[str | None]:
        """Register and return one error (or None) per item."""
        self.stop()
        errors: list[str | None] = ["the hotkey thread did not start"] * len(items)
        ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(items, errors, ready), name="utter-hotkeys", daemon=True
        )
        self._thread.start()
        ready.wait()
        return errors

    def stop(self) -> None:
        """Unregister everything; the keys are free again when this returns."""
        thread, self._thread = self._thread, None
        if thread is None or not thread.is_alive():
            return
        user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if thread is not threading.current_thread():
            thread.join(2.0)
            if thread.is_alive():  # pragma: no cover
                log.error("the hotkey thread did not stop")

    def _run(self, items, errors: list[str | None], ready: threading.Event) -> None:
        registered = []
        try:
            try:
                msg = w.MSG()
                # Creates the message queue, so that stop() can post to it.
                user32.PeekMessageW(ctypes.byref(msg), None, WM_USER, WM_USER, 0)
                self._thread_id = kernel32.GetCurrentThreadId()
                for i, (key, _cb) in enumerate(items):
                    if user32.RegisterHotKey(None, i + 1, key.mods | MOD_NOREPEAT, key.vk):
                        registered.append(i + 1)
                        errors[i] = None
                    else:
                        errors[i] = _register_error(ctypes.get_last_error())
            finally:
                ready.set()
            # MOD_NOREPEAT forgets that a key is held once send_copy() has typed another one, so
            # remember it here until the key is up. Otherwise holding the hotkey reads twice.
            held: set[int] = set()
            timer = 0
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in registered and msg.wParam not in held:
                    held.add(msg.wParam)
                    timer = timer or user32.SetTimer(None, 0, HELD_CHECK_MS, None)
                    _fire(*items[msg.wParam - 1])
                elif msg.message == WM_TIMER:
                    held = {i for i in held if _is_down(items[i - 1][0].vk)}
                    if not held:
                        user32.KillTimer(None, timer)
                        timer = 0
        finally:
            for hotkey_id in registered:
                user32.UnregisterHotKey(None, hotkey_id)


def _is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _register_error(code: int) -> str:
    if code == ERROR_HOTKEY_ALREADY_REGISTERED:
        return ALREADY_USED
    return f"Windows error {code}: {ctypes.FormatError(code).strip()}"


def _fire(key: Hotkey, callback: Callable[[], None]) -> None:
    try:
        text = altgr_text(
            key.mods,
            _is_down(VK_RMENU),
            lambda: text_with_altgr(
                key.vk,
                bool(key.mods & MOD_SHIFT),
                bool(user32.GetKeyState(VK_CAPITAL) & 1),
                _foreground_layout(),
            ),
        )
        if text:
            type_text(text)
            return
    except Exception:
        log.exception("AltGr check failed")
    callback()


# ---- typing ----------------------------------------------------------------


def _send(keys: list[KEYBDINPUT]) -> int:
    """Returns how many events Windows took."""
    inputs = (INPUT * len(keys))(*(INPUT(type=1, ki=k) for k in keys))
    return user32.SendInput(len(keys), inputs, ctypes.sizeof(INPUT))


def _check_sent(sent: int, count: int) -> None:
    if sent != count:
        raise OSError(f"SendInput took {sent} of {count} events (error {ctypes.get_last_error()})")


def type_text(text: str) -> None:
    units = memoryview(text.encode("utf-16-le")).cast("H")
    keys = [
        KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | up) for unit in units for up in (0, KEYEVENTF_KEYUP)
    ]
    _check_sent(_send(keys), len(keys))


def _held_modifiers() -> set[int]:
    return {vk for vk in MODIFIER_VKS if _is_down(vk)}


def _key_input(vk: int, release: bool, hkl: int | None) -> KEYBDINPUT:
    flags = KEYEVENTF_KEYUP if release else 0
    if vk in _EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    return KEYBDINPUT(vk, user32.MapVirtualKeyExW(vk, 0, hkl), flags)


def send_copy() -> None:
    """Press Ctrl+C in the foreground app, by key code so that the layout doesn't matter."""
    hkl = _foreground_layout()
    while True:
        down = _held_modifiers()
        events = copy_events(down)
        keys = [_key_input(vk, release, hkl) for vk, release in events]
        # The modifiers are pressed again at the end, which must not happen to one that the user
        # has let go of by now. So look again right before sending.
        if _held_modifiers() == down:
            break
    sent = _send(keys)
    try:
        _check_sent(sent, len(keys))
    except OSError:
        for vk in stuck_keys(events[:sent], down):
            _send([_key_input(vk, True, hkl)])
        raise
