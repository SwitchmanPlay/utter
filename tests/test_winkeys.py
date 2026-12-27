"""winkeys.py against the real Windows API. Nothing here presses a key: SendInput is replaced,
and the registered hotkeys use all four modifiers plus F23/F24."""

import sys
import threading
import time
import types

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

import ctypes
from ctypes import wintypes as w

from utter import winkeys
from utter.hotkeys import ALREADY_USED, MOD_ALT, MOD_CTRL, MOD_SHIFT, MOD_WIN, Hotkey, parse_hotkey
from utter.settings import Hotkeys

CTRL_ALT = MOD_CTRL | MOD_ALT
KLIDS = {"en": "00000409", "de": "00000407", "ru": "00000419", "uk": "00000422", "uk-enhanced": "00020422"}
KLF_NOTELLSHELL = 0x80


@pytest.fixture(scope="module")
def layouts():
    """Real layouts, loaded without activating them. Those the user didn't have are unloaded."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.LoadKeyboardLayoutW.argtypes = [w.LPCWSTR, w.UINT]
    user32.LoadKeyboardLayoutW.restype = w.HKL
    user32.UnloadKeyboardLayout.argtypes = [w.HKL]
    before = [layout.id for layout in winkeys.installed_layouts()]
    loaded = {}
    try:
        for name, klid in KLIDS.items():
            hkl = user32.LoadKeyboardLayoutW(klid, KLF_NOTELLSHELL)
            if hkl:
                loaded[name] = winkeys.layout_from_handle(hkl)
        if len(loaded) != len(KLIDS):
            pytest.skip(f"only these keyboard layouts could be loaded: {list(loaded)}")
        yield loaded
    finally:
        for hkl in {layout.id for layout in loaded.values()} - set(before):
            user32.UnloadKeyboardLayout(hkl)
        assert [layout.id for layout in winkeys.installed_layouts()] == before


@pytest.mark.parametrize("layout", KLIDS)
def test_default_hotkeys_do_not_depend_on_the_layout(layouts, layout):
    defaults = vars(Hotkeys()).values()
    assert [parse_hotkey(seq, [layouts[layout]]).vk for seq in defaults] == [0x52, 0x43, 0x20, 0x58, 0x55]


def test_characters_on_real_layouts(layouts):
    def key(seq, *names):
        return parse_hotkey(seq, [layouts[n] for n in names])

    everything = list(KLIDS)
    assert key("Ctrl+Alt+К", "ru") == key("Ctrl+Alt+К", "uk") == key("Ctrl+Alt+К", "en") == (CTRL_ALT, 0x52)
    assert key("Ctrl+Alt+Ö", *everything) == (CTRL_ALT, 0xC0)
    assert key("Ctrl+/", *everything) == (MOD_CTRL, 0xBF)
    assert key("Ctrl+/", "de") == (MOD_CTRL | MOD_SHIFT, 0x37)
    assert key("Ctrl+Shift+!", *everything) == (MOD_CTRL | MOD_SHIFT, 0x31)
    assert key("Ctrl+Alt+Ґ", "uk-enhanced") == (CTRL_ALT, 0x55)


def test_static_cyrillic_table_matches_windows(layouts):
    for name, letters in {
        "ru": "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
        "uk": "абвгдеєжзиіїйклмнопрстуфхцчшщьюя",
    }.items():
        for ch in letters:
            assert parse_hotkey(ch, [layouts[name]]) == parse_hotkey(ch, []), ch


def test_altgr_collisions_of_the_default_hotkeys(layouts):
    """The defaults that also type a character with AltGr: only show/hide on Ukrainian."""
    found = {}
    for name, layout in layouts.items():
        for action, seq in vars(Hotkeys()).items():
            text = winkeys.text_with_altgr(parse_hotkey(seq).vk, False, False, layout.id)
            if text:
                found[name, action] = text
    assert found == {("uk", "show_window"): "ґ", ("uk-enhanced", "show_window"): "ґ"}
    assert winkeys.text_with_altgr(ord("E"), False, False, layouts["de"].id) == "€"


def test_altgr_text_follows_shift_and_caps_lock(layouts):
    def text(name, shift, caps):
        return winkeys.text_with_altgr(0x55, shift, caps, layouts[name].id)

    combinations = [(False, False), (True, False), (False, True), (True, True)]
    assert [text("uk", *c) for c in combinations] == ["ґ", "Ґ", "Ґ", "ґ"]
    # The enhanced layout itself ignores Caps Lock on AltGr characters.
    assert [text("uk-enhanced", *c) for c in combinations] == ["ґ", "Ґ", "ґ", "Ґ"]


# ---- registering -------------------------------------------------------------

ALL_MODS = MOD_CTRL | MOD_ALT | MOD_SHIFT | MOD_WIN
F23, F24 = Hotkey(ALL_MODS, 0x86), Hotkey(ALL_MODS, 0x87)


@pytest.fixture
def native():
    managers = [winkeys.NativeHotkeys(), winkeys.NativeHotkeys()]
    errors = managers[0].start([(F24, lambda: None)])
    managers[0].stop()
    if errors != [None]:
        pytest.skip(f"no global hotkeys in this session: {errors}")
    yield managers
    for m in managers:
        m.stop()


def test_conflict_is_reported_and_the_others_work(native):
    first, second = native
    assert first.start([(F24, lambda: None)]) == [None]
    assert second.start([(F24, lambda: None), (F23, lambda: None)]) == [ALREADY_USED, None]


def test_keys_are_free_after_stop(native):
    first, second = native
    for _ in range(20):
        assert first.start([(F24, lambda: None)]) == [None]
        first.stop()
        assert second.start([(F24, lambda: None)]) == [None]
        second.stop()
    assert "utter-hotkeys" not in [t.name for t in threading.enumerate()]


def test_hotkey_message_calls_the_right_callback(native):
    calls, done = [], threading.Event()
    native[0].start([(F23, lambda: calls.append("F23")), (F24, lambda: (calls.append("F24"), done.set()))])
    winkeys.user32.PostThreadMessageW(native[0]._thread_id, winkeys.WM_HOTKEY, 2, 0)
    assert done.wait(2)
    assert calls == ["F24"]


def test_holding_the_hotkey_fires_once(native, monkeypatch):
    down, fired = {0x87}, []  # F24 is held
    monkeypatch.setattr(winkeys, "_is_down", lambda vk: vk in down)

    def press():
        winkeys.user32.PostThreadMessageW(native[0]._thread_id, winkeys.WM_HOTKEY, 2, 0)
        time.sleep(0.1)

    native[0].start([(F23, lambda: None), (F24, lambda: fired.append(1))])
    press()
    press()
    assert len(fired) == 1
    down.clear()
    time.sleep(0.1)
    press()
    assert len(fired) == 2


# ---- AltGr and typing, with a fake user32 --------------------------------------


@pytest.fixture
def fake(monkeypatch):
    """user32 with settable key states that records what would be typed."""
    f = types.SimpleNamespace(down=set(), sent=[], accept=None, caps=False)

    def send_input(count, inputs, size):
        assert size == (40 if sys.maxsize > 2**32 else 28)
        f.sent.append([(i.ki.wVk, i.ki.wScan, i.ki.dwFlags) for i in inputs])
        return count if f.accept is None else f.accept

    real = winkeys.user32
    monkeypatch.setattr(
        winkeys,
        "user32",
        types.SimpleNamespace(
            GetAsyncKeyState=lambda vk: -32768 if vk in f.down else 0,
            GetKeyState=lambda vk: int(vk == 0x14 and f.caps),
            SendInput=send_input,
            MapVirtualKeyExW=real.MapVirtualKeyExW,
            GetForegroundWindow=lambda: None,
            GetWindowThreadProcessId=lambda hwnd, pid: 0,
            GetKeyboardLayout=real.GetKeyboardLayout,
        ),
    )
    return f


def test_altgr_character_is_typed_instead_of_firing(fake, monkeypatch):
    monkeypatch.setattr(winkeys, "text_with_altgr", lambda vk, shift, caps, hkl: "Ґ" if caps else "ґ")
    fired = []
    key = Hotkey(CTRL_ALT, 0x55)
    fake.down = {0xA5}  # right Alt
    winkeys._fire(key, lambda: fired.append(1))
    assert not fired
    assert fake.sent == [[(0, ord("ґ"), 4), (0, ord("ґ"), 4 | 2)]]
    fake.down = {0xA2, 0xA4}  # left Ctrl + left Alt
    winkeys._fire(key, lambda: fired.append(1))
    assert fired and len(fake.sent) == 1
    fake.down, fake.caps = {0xA5}, True
    winkeys._fire(key, lambda: fired.append(1))
    assert fake.sent[-1][0] == (0, ord("Ґ"), 4)


def test_send_copy_uses_the_key_code_of_c(fake):
    fake.down = {0xA2, 0xA5}
    winkeys.send_copy()
    [events] = fake.sent
    assert [(vk, flags) for vk, _, flags in events] == [
        (0xA5, 2 | 1),  # right Alt up (extended key)
        (0xA2, 2),
        (0xA2, 0),
        (0x43, 0),
        (0x43, 2),
        (0xA2, 2),
        (0xA2, 0),  # and down again, the user still holds them
        (0xA5, 1),
        (0xE8, 0),
        (0xE8, 2),
    ]
    assert all(scan for vk, scan, _ in events if vk != 0xE8)


def test_send_copy_raises_when_input_is_blocked(fake):
    fake.accept = 0
    with pytest.raises(OSError):
        winkeys.send_copy()
    assert len(fake.sent) == 1  # nothing was pressed, nothing to release


def test_send_copy_cleans_up_after_a_partial_insert(fake):
    fake.accept = 2  # Ctrl down, C down
    with pytest.raises(OSError):
        winkeys.send_copy()
    assert [(vk, flags) for [(vk, _, flags)] in fake.sent[1:]] == [(0x43, 2), (0xA2, 2)]
