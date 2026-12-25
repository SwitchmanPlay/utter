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
    assert clipboard.WinClipboard().restore([(13, b"x")]) is False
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
    clipboard.WinClipboard().restore([(13, b"x\0")])
    assert len(freed) == 1 and user32.calls[-1] == "close"
