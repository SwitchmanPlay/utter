"""Runs in its own process, started by test_clipboard.py: real clipboard calls on a private window
station. The clipboard belongs to the window station, so the user's clipboard is never touched.

A second window plays the other app and fills the clipboard with raw API calls.
"""

import ctypes
import struct
import sys
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


def declare(dll, name, restype, *argtypes):
    getattr(dll, name).restype = restype
    getattr(dll, name).argtypes = argtypes


declare(user32, "CreateWindowStationW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID)
declare(user32, "SetProcessWindowStation", w.BOOL, w.HANDLE)
declare(user32, "GetProcessWindowStation", w.HANDLE)
declare(user32, "CreateDesktopW", w.HANDLE, w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID)
declare(user32, "SetThreadDesktop", w.BOOL, w.HANDLE)
declare(
    user32, "GetUserObjectInformationW", w.BOOL,
    w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD),
)
declare(user32, "OpenClipboard", w.BOOL, w.HWND)
declare(user32, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
declare(user32, "GetClipboardData", w.HANDLE, w.UINT)
declare(user32, "RegisterClipboardFormatW", w.UINT, w.LPCWSTR)
declare(
    user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
)
declare(kernel32, "GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t)
declare(kernel32, "GlobalLock", w.LPVOID, w.HGLOBAL)
declare(kernel32, "GlobalUnlock", w.BOOL, w.HGLOBAL)
declare(gdi32, "CreateEnhMetaFileW", w.HDC, w.HDC, w.LPCWSTR, w.LPVOID, w.LPCWSTR)
declare(gdi32, "CloseEnhMetaFile", w.HANDLE, w.HDC)
declare(gdi32, "GetEnhMetaFileBits", w.UINT, w.HANDLE, w.UINT, w.LPVOID)
declare(gdi32, "CreateBitmap", w.HBITMAP, ctypes.c_int, ctypes.c_int, w.UINT, w.UINT, w.LPVOID)


def station_name():
    buf, need = ctypes.create_unicode_buffer(256), w.DWORD()
    ok = user32.GetUserObjectInformationW(
        user32.GetProcessWindowStation(), 2, buf, ctypes.sizeof(buf), ctypes.byref(need)
    )
    return buf.value if ok else ""


def refused(what):
    print(f"Windows refused a private {what}: error {ctypes.get_last_error()}")
    sys.exit(77)  # test_clipboard.py skips


def isolate():
    before = station_name()
    station = user32.CreateWindowStationW(None, 0, 0x37F, None)
    if not station or not user32.SetProcessWindowStation(station):
        refused("window station")
    desktop = user32.CreateDesktopW("utter-test", None, None, 0, 0x1FF, None)
    if not desktop or not user32.SetThreadDesktop(desktop):
        refused("desktop")
    if station_name() in ("", before, "WinSta0"):
        sys.exit("still on the user's window station")


isolate()  # before anything below touches the clipboard

from utter.clipboard import WinClipboard  # noqa: E402
from utter.selection import NO_TEXT, NOTHING_SELECTED, Restore, SelectionReader  # noqa: E402

CF_BITMAP, CF_DIB, CF_UNICODETEXT, CF_ENHMETAFILE, CF_HDROP, CF_DIBV5 = 2, 8, 13, 14, 15, 17
PNG = user32.RegisterClipboardFormatW("PNG")
DROP_EFFECT = user32.RegisterClipboardFormatW("Preferred DropEffect")
DATA_OBJECT = user32.RegisterClipboardFormatW("DataObject")
EXCLUDE = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
IN_HISTORY = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
JPEG, CUSTOM = user32.RegisterClipboardFormatW("image/jpeg"), user32.RegisterClipboardFormatW("My Format")


def new_window():
    hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)
    assert hwnd, ctypes.get_last_error()
    return hwnd


APP, OTHER_APP = new_window(), new_window()


def memory(data):
    handle = kernel32.GlobalAlloc(2, len(data))
    ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
    kernel32.GlobalUnlock(handle)
    return handle


def fill(items, window=APP):
    """items: {format: bytes, a ready handle, or None for a promise nobody keeps}"""
    assert user32.OpenClipboard(window), ctypes.get_last_error()
    assert user32.EmptyClipboard()
    for fmt, data in items.items():
        handle = memory(data) if isinstance(data, bytes) else data
        assert user32.SetClipboardData(fmt, handle) or data is None
    assert user32.CloseClipboard()


def content(fmt, size):
    """First `size` bytes of a format, None if it isn't there."""
    assert user32.OpenClipboard(None)
    try:
        handle = user32.GetClipboardData(fmt)
        if not handle:
            return None
        data = ctypes.string_at(kernel32.GlobalLock(handle), size)
        kernel32.GlobalUnlock(handle)
        return data
    finally:
        user32.CloseClipboard()


def text(value):
    return value.encode("utf-16-le") + b"\0\0"


DIB = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 32, 0, 16, 0, 0, 0, 0) + bytes(range(16))
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
FILES = struct.pack("<IiiII", 20, 0, 0, 0, 1) + "C:\\a.txt\0C:\\ї.png\0\0".encode("utf-16-le")
CONTENTS = {
    "text": {CF_UNICODETEXT: text("Привіт, ґанок\r\n😀")},
    "image": {CF_DIB: DIB, PNG: PNG_BYTES},
    "files": {CF_HDROP: FILES, DROP_EFFECT: b"\5\0\0\0"},
    "empty": {},
}


def check(items):
    for fmt, data in items.items():
        assert content(fmt, len(data)) == data, fmt
    if not items:
        assert user32.CountClipboardFormats() == 0


clip = WinClipboard()

# ---- snapshot, overwrite, restore
for name, items in CONTENTS.items():
    fill(items)
    snap = clip.snapshot()
    fill({CF_UNICODETEXT: text("selected")}, OTHER_APP)
    assert clip.read_text() == "selected"
    assert clip.restore(snap, clip.sequence()) is Restore.DONE, name
    check(items)
    print("round trip ok:", name)

fill(CONTENTS["text"])
assert clip.read_text() == "Привіт, ґанок\n😀"
fill(CONTENTS["image"])
assert clip.read_text() == ""

# ---- a picture that is only there as a GDI handle comes back through CF_DIB
fill({CF_BITMAP: gdi32.CreateBitmap(4, 4, 1, 32, bytes(range(64)))})
pixels = content(CF_DIB, 40 + 64)
snap = clip.snapshot()
assert CF_BITMAP not in dict(snap)
fill({})
assert clip.restore(snap, clip.sequence()) is Restore.DONE
assert user32.IsClipboardFormatAvailable(CF_BITMAP) and content(CF_DIB, 40 + 64) == pixels

# ---- enhanced metafile, and OLE's bookkeeping left out
fill({CF_ENHMETAFILE: gdi32.CloseEnhMetaFile(gdi32.CreateEnhMetaFileW(None, None, None, None)), DATA_OBJECT: b"x"})
snap = clip.snapshot()
assert DATA_OBJECT not in dict(snap)
fill({})
assert clip.restore(snap, clip.sequence()) is Restore.DONE
assert user32.OpenClipboard(None)
handle = user32.GetClipboardData(CF_ENHMETAFILE)
assert gdi32.GetEnhMetaFileBits(handle, 0, None) == len(dict(snap)[CF_ENHMETAFILE]) > 0
user32.CloseClipboard()
print("bitmap and metafile ok")

# ---- order kept, needless encodings left out, privacy marker without data kept
fill({CUSTOM: b"c", JPEG: b"j", PNG: PNG_BYTES, CF_DIB: DIB, IN_HISTORY: b"\0\0\0\0", EXCLUDE: None})
snap = clip.snapshot()
assert [fmt for fmt, _ in snap][:5] == [CUSTOM, PNG, CF_DIB, IN_HISTORY, EXCLUDE], snap
fill({})
assert clip.restore(snap, clip.sequence()) is Restore.DONE
assert user32.IsClipboardFormatAvailable(EXCLUDE)
check({CUSTOM: b"c", PNG: PNG_BYTES, CF_DIB: DIB})

# ---- a sequence number that is out of date changes nothing
fill(CONTENTS["files"])
assert clip.restore(snap, clip.sequence() - 1) is Restore.CHANGED
check(CONTENTS["files"])
print("markers and order ok")

# ---- the whole flow
timers, spoken, problems = [], [], []


def run():
    while timers:
        timers.pop(0)()


for name, items in CONTENTS.items():
    for selected, said, problem in (
        ({CF_UNICODETEXT: text("selected")}, ["selected"], []),
        (CONTENTS["image"], [], [NO_TEXT]),
    ):
        spoken.clear(), problems.clear()
        fill(items)
        now = iter(range(1000))
        SelectionReader(
            clip, lambda: fill(selected, OTHER_APP), lambda ms, fn: timers.append(fn),
            spoken.append, problems.append, clock=lambda: next(now),
        ).read()
        run()
        assert (spoken, problems) == (said, problem), name
        check(items)

fill(CONTENTS["files"])
sequence = clip.sequence()
SelectionReader(
    clip, lambda: None, lambda ms, fn: timers.append(fn), spoken.append, problems.append,
    clock=lambda: next(now),
).read()
run()
assert problems[-1] == NOTHING_SELECTED and clip.sequence() == sequence

# ---- the user copies something in another app before the restore
fill(CONTENTS["image"])
SelectionReader(
    clip, lambda: fill({CF_UNICODETEXT: text("selected")}, OTHER_APP), lambda ms, fn: timers.append(fn),
    spoken.append, problems.append,
).read()
timers.pop(0)()
fill(CONTENTS["files"], APP)
run()
check(CONTENTS["files"])

# ---- the same in the app whose selection was read
fill(CONTENTS["image"])
SelectionReader(
    clip, lambda: fill({CF_UNICODETEXT: text("selected")}, OTHER_APP), lambda ms, fn: timers.append(fn),
    spoken.append, problems.append,
).read()
timers.pop(0)()
fill({CF_UNICODETEXT: text("new")}, OTHER_APP)
run()
check({CF_UNICODETEXT: text("new")})
print("flow ok")
