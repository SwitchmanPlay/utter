"""clipboard.py. The real clipboard calls run in clipboard_child.py on a private window station."""

import ctypes
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from utter import clipboard
from utter.selection import Restore

HERE = Path(__file__).parent


def test_round_trips_on_a_private_clipboard():
    sequence = ctypes.WinDLL("user32").GetClipboardSequenceNumber
    env = {**os.environ, "PYTHONPATH": str(HERE.parent / "src"), "PYTHONUTF8": "1"}
    for _ in range(3):  # the user may copy something while this runs
        before = sequence()
        child = subprocess.run(
            [sys.executable, str(HERE / "clipboard_child.py")],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=60,
        )
        if child.returncode == 77:
            pytest.skip(child.stdout.strip())
        assert child.returncode == 0, child.stdout + child.stderr
        assert "flow ok" in child.stdout
        if sequence() == before:
            return
    pytest.fail("the user's clipboard changed during the test")


@pytest.fixture
def user32(monkeypatch):
    calls = []
    fake = types.SimpleNamespace(
        calls=calls,
        open_results=[],
        OpenClipboard=lambda hwnd: calls.append("open") or fake.open_results.pop(0),
        CloseClipboard=lambda: calls.append("close"),
        EmptyClipboard=lambda: calls.append("empty") or 1,
        EnumClipboardFormats=lambda fmt: 0,
        SetClipboardData=lambda fmt, handle: None,
        CreateWindowExW=lambda *args: 1,
        GetClipboardSequenceNumber=lambda: 5,
    )
    monkeypatch.setattr(clipboard, "user32", fake)
    monkeypatch.setattr(clipboard.time, "sleep", lambda s: None)
    return fake


def test_busy_clipboard_is_retried(user32):
    user32.open_results = [0, 0, 1]
    assert clipboard.WinClipboard().snapshot() == []
    assert user32.calls == ["open", "open", "open", "close"]


def test_busy_clipboard_is_not_emptied(user32):
    user32.open_results = [0] * 100
    with pytest.raises(OSError):
        clipboard.WinClipboard().snapshot()
    assert clipboard.WinClipboard().restore([(13, b"x")], 5) is Restore.BUSY
    assert "empty" not in user32.calls


def test_memory_is_freed_when_windows_refuses_a_format(user32, monkeypatch):
    freed = []
    real = clipboard.kernel32
    monkeypatch.setattr(
        clipboard,
        "kernel32",
        types.SimpleNamespace(
            GlobalAlloc=real.GlobalAlloc,
            GlobalLock=real.GlobalLock,
            GlobalUnlock=real.GlobalUnlock,
            GlobalFree=lambda handle: freed.append(handle) or real.GlobalFree(handle),
        ),
    )
    user32.open_results = [1]
    assert clipboard.WinClipboard().restore([(13, b"x\0")], 5) is Restore.FAILED
    assert len(freed) == 1 and user32.calls[-1] == "close"


def test_clipboard_is_not_emptied_without_memory_for_the_content(user32, monkeypatch):
    monkeypatch.setattr(clipboard, "kernel32", types.SimpleNamespace(GlobalAlloc=lambda *args: None))
    user32.open_results = [1]
    assert clipboard.WinClipboard().restore([(13, b"x\0")], 5) is Restore.BUSY
    assert "empty" not in user32.calls


# ---- what a snapshot fetches: every format can cost the other app a rendering ---------

TEXT, DIB, DIBV5, LOCALE = 13, 8, 17, 16
QT_ALPHA = ["PNG", DIBV5, DIB, "image/png", "image/bmp", "image/jpeg", "image/webp", "image/xpm"]
QT_OPAQUE = [DIB, "image/png", "image/bmp", "image/jpeg", "image/xpm", DIBV5]


@pytest.fixture
def source(user32, monkeypatch):
    """An app that offers `formats` (ids or names); `cost` is the seconds one takes to render."""
    s = types.SimpleNamespace(formats=[], sizes={}, cost={}, fetched=[], now=0.0)

    def by_id(fmt):
        return s.formats[fmt - 0xC000] if fmt >= 0xC000 else fmt

    def ids():
        return [0xC000 + i if isinstance(f, str) else f for i, f in enumerate(s.formats)]

    def enum(fmt):
        listed = [0, *ids(), 0]
        return listed[listed.index(fmt) + 1]

    def fetch(fmt):
        s.fetched.append(by_id(fmt))
        s.now += s.cost.get(by_id(fmt), 0)
        return b"x" * s.sizes.get(by_id(fmt), 1)

    user32.open_results = [1]
    user32.EnumClipboardFormats = enum
    monkeypatch.setattr(clipboard, "_format_name", lambda fmt: by_id(fmt) if fmt >= 0xC000 else "")
    monkeypatch.setattr(clipboard, "_get_memory", fetch)
    monkeypatch.setattr(clipboard.time, "monotonic", lambda: s.now)
    s.snapshot = lambda: [by_id(fmt) for fmt, _ in clipboard.WinClipboard().snapshot()]
    return s


def test_needless_image_encodings_are_never_fetched(source):
    source.formats = QT_OPAQUE
    assert source.snapshot() == [DIB, DIBV5]
    source.fetched.clear()
    source.formats = QT_ALPHA
    clipboard.user32.open_results = [1]
    assert source.snapshot() == ["PNG", DIBV5, DIB]


def test_large_png_rendered_on_demand_is_skipped_if_the_dib_has_the_alpha(source):
    source.formats = ["DataObject", *QT_ALPHA]
    source.sizes = {DIBV5: 8_000_000}
    assert source.snapshot() == [DIBV5, DIB]
    clipboard.user32.open_results = [1, 1]
    source.formats = QT_ALPHA  # not an OLE clipboard: the PNG is already there
    assert "PNG" in source.snapshot()
    source.formats = ["DataObject", "PNG", DIB, DIBV5]  # the DIBv5 was made from the DIB
    assert "PNG" in source.snapshot()


def test_images_without_a_dib_are_kept(source):
    source.formats = ["image/webp", "image/png"]
    assert source.snapshot() == ["image/webp", "image/png"]


def test_essentials_come_first_and_the_order_is_kept(source):
    source.formats = ["Slow 1", "Slow 2", "Slow 3", TEXT, "HTML Format", "Rich Text Format", LOCALE]
    source.cost = {"Slow 1": 0.2, "Slow 2": 0.2, "Slow 3": 0.2}
    assert source.snapshot() == ["Slow 1", "Slow 2", TEXT, "HTML Format", "Rich Text Format", LOCALE]
    assert source.fetched[:4] == [TEXT, LOCALE, "HTML Format", "Rich Text Format"]


def test_optional_formats_have_a_size_limit(source):
    source.formats = ["Big 1", "Big 2", TEXT]
    source.sizes = {"Big 1": 65_000_000}
    assert source.snapshot() == ["Big 1", TEXT]


def test_skipped_formats_are_logged_by_name_only(source, caplog):
    source.formats = [DIB, "image/xpm"]
    with caplog.at_level("INFO"):
        source.snapshot()
    assert "image/xpm" in caplog.text and "xxx" not in caplog.text
