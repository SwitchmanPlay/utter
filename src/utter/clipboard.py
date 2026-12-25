"""Windows clipboard via ctypes: save every format that can be copied, put it back later.

Clipboard content is never logged, only format numbers and names.
"""

from __future__ import annotations

import ctypes
import logging
import time
from contextlib import contextmanager
from ctypes import wintypes as w

log = logging.getLogger(__name__)

CF_UNICODETEXT, CF_ENHMETAFILE = 13, 14
# Standard formats that are plain memory: text, SYLK, DIF, TIFF, OEM text, DIB, pen data, RIFF,
# WAVE, Unicode text, files, locale, DIBv5. Bitmap, palette and metafile are GDI handles that
# Windows recreates from the DIB or the enhanced metafile.
_MEMORY_FORMATS = {1, 4, 5, 6, 7, 8, 10, 11, 12, CF_UNICODETEXT, 15, 16, 17}
_REGISTERED_FORMATS = range(0xC000, 0x10000)  # "PNG", "HTML Format", ...
_OLE_BOOKKEEPING = {"DataObject", "Ole Private Data"}  # pointers into the app that copied

_GMEM_MOVEABLE = 2
_HWND_MESSAGE = w.HWND(-3)
_OPEN_TRIES = 10

Snapshot = list[tuple[int, bytes]]


class ClipboardError(OSError):
    pass


def _declare(dll, name: str, restype, *argtypes) -> None:
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = argtypes


# Own instances: ctypes.windll is shared with every other library in the process.
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_declare(user32, "GetClipboardSequenceNumber", w.DWORD)
_declare(user32, "GetClipboardOwner", w.HWND)
_declare(user32, "OpenClipboard", w.BOOL, w.HWND)
_declare(user32, "CloseClipboard", w.BOOL)
_declare(user32, "EmptyClipboard", w.BOOL)
_declare(user32, "EnumClipboardFormats", w.UINT, w.UINT)
_declare(user32, "GetClipboardFormatNameW", ctypes.c_int, w.UINT, w.LPWSTR, ctypes.c_int)
_declare(user32, "GetClipboardData", w.HANDLE, w.UINT)
_declare(user32, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
_declare(
    user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
)
_declare(kernel32, "GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t)
_declare(kernel32, "GlobalFree", w.HGLOBAL, w.HGLOBAL)
_declare(kernel32, "GlobalLock", w.LPVOID, w.HGLOBAL)
_declare(kernel32, "GlobalUnlock", w.BOOL, w.HGLOBAL)
_declare(kernel32, "GlobalSize", ctypes.c_size_t, w.HGLOBAL)
_declare(gdi32, "GetEnhMetaFileBits", w.UINT, w.HANDLE, w.UINT, w.LPVOID)
_declare(gdi32, "SetEnhMetaFileBits", w.HANDLE, w.UINT, w.LPCVOID)
_declare(gdi32, "DeleteEnhMetaFile", w.BOOL, w.HANDLE)


class WinClipboard:
    """Use it from one thread that runs a message loop (the Qt thread)."""

    def __init__(self):
        self._window: int | None = None

    def sequence(self) -> int:
        return user32.GetClipboardSequenceNumber()

    def owner(self) -> int:
        return user32.GetClipboardOwner() or 0

    def read_text(self) -> str:
        """The text in the clipboard, "" if there is none (or the clipboard is busy)."""
        try:
            with _open():
                data = _get_memory(CF_UNICODETEXT)
        except ClipboardError:
            return ""
        if not data:
            return ""
        text = data[: len(data) & ~1].decode("utf-16-le", errors="replace")
        return text.split("\0", 1)[0].replace("\r\n", "\n")

    def snapshot(self) -> Snapshot:
        """Copy the content, in the order the app offered it. Raises ClipboardError if busy."""
        snap: Snapshot = []
        with _open():
            fmt = 0
            while fmt := user32.EnumClipboardFormats(fmt):
                if not _restorable(fmt):
                    continue
                data = _get_metafile() if fmt == CF_ENHMETAFILE else _get_memory(fmt)
                if data:
                    snap.append((fmt, data))
                else:
                    log.info("clipboard format %s has no data to save", _describe(fmt))
        return snap

    def restore(self, snap: Snapshot) -> bool:
        """Replace the content with a snapshot. False = the clipboard is busy, nothing changed."""
        try:
            with _open(self._own_window()):
                if not user32.EmptyClipboard():
                    raise ClipboardError(f"EmptyClipboard: error {ctypes.get_last_error()}")
                for fmt, data in snap:
                    if not (_set_metafile(data) if fmt == CF_ENHMETAFILE else _set_memory(fmt, data)):
                        error = ctypes.get_last_error()
                        log.warning("clipboard format %s not restored: error %s", _describe(fmt), error)
        except ClipboardError as exc:
            log.warning("clipboard not restored: %s", exc)
            return False
        return True

    def _own_window(self) -> int:
        # SetClipboardData fails after EmptyClipboard if the clipboard was opened without a window.
        if self._window is None:
            self._window = user32.CreateWindowExW(
                0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None
            )
            if not self._window:
                raise ClipboardError(f"CreateWindowEx: error {ctypes.get_last_error()}")
        return self._window


@contextmanager
def _open(window: int | None = None):
    for attempt in range(_OPEN_TRIES):  # another app may hold it for a moment
        if attempt:
            time.sleep(0.01)
        if user32.OpenClipboard(window):
            break
    else:
        raise ClipboardError(f"OpenClipboard: error {ctypes.get_last_error()}")
    try:
        yield
    finally:
        user32.CloseClipboard()


def _format_name(fmt: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClipboardFormatNameW(fmt, buf, len(buf))
    return buf.value


def _describe(fmt: int) -> str:
    return f"{fmt} ({_format_name(fmt)})" if fmt in _REGISTERED_FORMATS else str(fmt)


def _restorable(fmt: int) -> bool:
    if fmt in _REGISTERED_FORMATS:
        return _format_name(fmt) not in _OLE_BOOKKEEPING
    return fmt in _MEMORY_FORMATS or fmt == CF_ENHMETAFILE


def _get_memory(fmt: int) -> bytes:
    handle = user32.GetClipboardData(fmt)
    size = kernel32.GlobalSize(handle) if handle else 0
    pointer = kernel32.GlobalLock(handle) if size else None
    if not pointer:
        return b""
    try:
        return ctypes.string_at(pointer, size)
    finally:
        kernel32.GlobalUnlock(handle)


def _set_memory(fmt: int, data: bytes) -> bool:
    handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
    pointer = kernel32.GlobalLock(handle) if handle else None
    if pointer:
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if user32.SetClipboardData(fmt, handle):
            return True  # Windows owns the memory now
    if handle:
        kernel32.GlobalFree(handle)
    return False


def _get_metafile() -> bytes:
    handle = user32.GetClipboardData(CF_ENHMETAFILE)
    size = gdi32.GetEnhMetaFileBits(handle, 0, None) if handle else 0
    buf = ctypes.create_string_buffer(size) if size else None
    return buf.raw if buf and gdi32.GetEnhMetaFileBits(handle, size, buf) == size else b""


def _set_metafile(data: bytes) -> bool:
    handle = gdi32.SetEnhMetaFileBits(len(data), data)
    if handle and user32.SetClipboardData(CF_ENHMETAFILE, handle):
        return True
    if handle:
        gdi32.DeleteEnhMetaFile(handle)
    return False
