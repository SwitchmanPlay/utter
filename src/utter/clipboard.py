"""Windows clipboard via ctypes: save every format that can be copied, put it back later.

Clipboard content is never logged, only format numbers and names.
"""

from __future__ import annotations

import ctypes
import logging
import time
from contextlib import contextmanager
from ctypes import wintypes as w

from utter.selection import Restore

log = logging.getLogger(__name__)

CF_TIFF, CF_DIB, CF_UNICODETEXT, CF_ENHMETAFILE, CF_HDROP, CF_LOCALE, CF_DIBV5 = 6, 8, 13, 14, 15, 16, 17
# Standard formats that are plain memory: text, SYLK, DIF, TIFF, OEM text, DIB, pen data, RIFF,
# WAVE, Unicode text, files, locale, DIBv5. Bitmap, palette and metafile are GDI handles that
# Windows recreates from the DIB or the enhanced metafile.
_MEMORY_FORMATS = {1, 4, 5, CF_TIFF, 7, CF_DIB, 10, 11, 12, CF_UNICODETEXT, CF_HDROP, CF_LOCALE, CF_DIBV5}
_REGISTERED_FORMATS = range(0xC000, 0x10000)  # "PNG", "HTML Format", ...
_OLE_BOOKKEEPING = {"DataObject", "Ole Private Data"}  # pointers into the app that copied

# Reading a format can make the other app render it, while we hold the clipboard on the UI thread.
# These are read first, in this order:
_EXCLUDE_MARKER = "ExcludeClipboardContentFromMonitorProcessing"
_ESSENTIAL = [
    _EXCLUDE_MARKER, "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard",
    CF_UNICODETEXT, CF_LOCALE, "HTML Format", "Rich Text Format",
    CF_HDROP, "Preferred DropEffect", CF_DIBV5, CF_DIB, "PNG",
]  # fmt: skip
# The rest only while this lasts:
_OPTIONAL_SECONDS = 0.3
_OPTIONAL_BYTES = 64_000_000
# The same picture again, not needed if there is a DIB. Qt apps offer all of these, and rendering
# them takes seconds for a large image.
_IMAGE_ENCODINGS = {
    CF_TIFF, "JFIF",
    *(f"image/{t}" for t in ("png", "bmp", "cur", "icns", "ico", "jfif", "jpeg", "jpg", "pbm", "pgm")),
    *(f"image/{t}" for t in ("ppm", "tif", "tiff", "wbmp", "webp", "xbm", "xpm")),
}
_LARGE_IMAGE = 4_000_000  # bytes of pixels; encoding a PNG of this size can take 0.3 s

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

    def read_text(self) -> str | None:
        """The text in the clipboard, "" if there is none, None if the clipboard is busy."""
        try:
            with _open():
                data = _get_memory(CF_UNICODETEXT)
        except ClipboardError:
            return None
        if not data:
            return ""
        text = data[: len(data) & ~1].decode("utf-16-le", errors="replace")
        return text.split("\0", 1)[0].replace("\r\n", "\n")

    def snapshot(self) -> Snapshot:
        """Copy the content, in the order the app offered it. Raises ClipboardError if busy.

        Formats that carry the same picture again or take too long are left out.
        """
        start = time.monotonic()
        with _open():
            names = {}  # format -> what the lists above call it: its number or registered name
            fmt = 0
            while fmt := user32.EnumClipboardFormats(fmt):
                names[fmt] = _format_name(fmt) if fmt in _REGISTERED_FORMATS else fmt
            wanted = [
                fmt for fmt, name in names.items()
                if _restorable(fmt, name) and not (CF_DIB in names and name in _IMAGE_ENCODINGS)
            ]
            essential = [fmt for fmt in wanted if names[fmt] in _ESSENTIAL]
            essential.sort(key=lambda fmt: _ESSENTIAL.index(names[fmt]))

            data: dict[int, bytes] = {}
            for fmt in essential:
                if names[fmt] == "PNG" and _png_is_slow(names, data):
                    continue
                data[fmt] = _get(fmt)
                if not data[fmt] and names[fmt] == _EXCLUDE_MARKER:
                    data[fmt] = b"\0"  # often set without data; that it is there is what counts
            optional_bytes = 0
            for fmt in wanted:
                if fmt in essential:
                    continue
                if time.monotonic() - start > _OPTIONAL_SECONDS or optional_bytes > _OPTIONAL_BYTES:
                    break
                data[fmt] = _get(fmt)
                optional_bytes += len(data[fmt])
        skipped = [str(name) for fmt, name in names.items() if not data.get(fmt)]
        if skipped:
            log.info("clipboard formats not saved: %s", ", ".join(skipped))
        return [(fmt, data[fmt]) for fmt in names if data.get(fmt)]

    def restore(self, snap: Snapshot, expected: int) -> Restore:
        """Replace the content with a snapshot, if the sequence number is still `expected`."""
        handles: list[tuple[int, int]] = []
        try:
            for fmt, data in snap:
                handle = _metafile_handle(data) if fmt == CF_ENHMETAFILE else _memory_handle(data)
                if handle:
                    handles.append((fmt, handle))
                else:
                    log.warning("clipboard format %s not restored: no memory", _describe(fmt))
            if snap and not handles:
                return Restore.BUSY
            with _open(self._own_window()):
                # Waiting for the clipboard takes time, and the user may have copied something.
                if user32.GetClipboardSequenceNumber() != expected:
                    return Restore.CHANGED
                if not user32.EmptyClipboard():
                    raise ClipboardError(f"EmptyClipboard: error {ctypes.get_last_error()}")
                count, refused = len(handles), []
                for fmt, handle in handles:
                    if not user32.SetClipboardData(fmt, handle):
                        error = ctypes.get_last_error()
                        log.warning("clipboard format %s not restored: error %s", _describe(fmt), error)
                        refused.append((fmt, handle))
                handles = refused  # Windows owns the others now
                return Restore.FAILED if refused and len(refused) == count else Restore.DONE
        except ClipboardError as exc:
            log.warning("clipboard not restored: %s", exc)
            return Restore.BUSY
        finally:
            for fmt, handle in handles:
                _free(fmt, handle)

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


def _restorable(fmt: int, name: int | str) -> bool:
    if fmt in _REGISTERED_FORMATS:
        return name not in _OLE_BOOKKEEPING
    return fmt in _MEMORY_FORMATS or fmt == CF_ENHMETAFILE


def _png_is_slow(names: dict[int, int | str], data: dict[int, bytes]) -> bool:
    """A large PNG that the app would only encode now (OLE renders on demand), although it also
    offers a DIBv5, which has the transparency too. A DIBv5 listed after the DIB doesn't count:
    Windows made it from the DIB."""
    order = list(names)
    return (
        not _OLE_BOOKKEEPING.isdisjoint(names.values())
        and len(data.get(CF_DIBV5, b"")) > _LARGE_IMAGE
        and (CF_DIB not in order or order.index(CF_DIBV5) < order.index(CF_DIB))
    )


def _get(fmt: int) -> bytes:
    return _get_metafile() if fmt == CF_ENHMETAFILE else _get_memory(fmt)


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


def _memory_handle(data: bytes) -> int | None:
    handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
    pointer = kernel32.GlobalLock(handle) if handle else None
    if pointer:
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        return handle
    if handle:
        kernel32.GlobalFree(handle)
    return None


def _get_metafile() -> bytes:
    handle = user32.GetClipboardData(CF_ENHMETAFILE)
    size = gdi32.GetEnhMetaFileBits(handle, 0, None) if handle else 0
    buf = ctypes.create_string_buffer(size) if size else None
    return buf.raw if buf and gdi32.GetEnhMetaFileBits(handle, size, buf) == size else b""


def _metafile_handle(data: bytes) -> int | None:
    return gdi32.SetEnhMetaFileBits(len(data), data)


def _free(fmt: int, handle: int) -> None:
    if fmt == CF_ENHMETAFILE:
        gdi32.DeleteEnhMetaFile(handle)
    else:
        kernel32.GlobalFree(handle)
