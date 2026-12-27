import pytest

from utter.hotkeys import (
    ALREADY_USED,
    ASSIGNED_TWICE,
    MOD_ALT,
    MOD_CTRL,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyManager,
    HotkeyParseError,
    Layout,
    altgr_text,
    copy_events,
    describe_failures,
    needs_modifier,
    parse_hotkey,
    qt_to_pynput,
    stuck_keys,
)
from utter.settings import Hotkeys

CTRL_ALT = MOD_CTRL | MOD_ALT


@pytest.mark.parametrize(
    "qt, py",
    [
        ("Ctrl+Alt+R", "<ctrl>+<alt>+r"),
        ("Ctrl+Alt+Space", "<ctrl>+<alt>+<space>"),
        ("F5", "<f5>"),
        ("Shift+F12", "<shift>+<f12>"),
        ("Meta+U", "<cmd>+u"),
        ("Ctrl+Shift+Ins", "<ctrl>+<shift>+<insert>"),
        ("ctrl + alt + x", "<ctrl>+<alt>+x"),
        ("Ctrl+Alt+Ctrl+Y", "<ctrl>+<alt>+y"),
    ],
)
def test_conversion(qt, py):
    assert qt_to_pynput(qt) == py


BAD = ["", "   ", "Ctrl+Alt", "Ctrl+Foo", "A+B"]


@pytest.mark.parametrize("bad", BAD)
def test_rejects(bad):
    with pytest.raises(HotkeyParseError):
        qt_to_pynput(bad)
    with pytest.raises(HotkeyParseError):
        parse_hotkey(bad)


# ---- key codes -------------------------------------------------------------
# The parts of the real layouts the tests need, as VkKeyScanExW reports them:
# low byte = key code, high byte = 1 Shift, 6 AltGr.


def fake_layout(lang, keys):
    return Layout(lang, lambda ch: keys.get(ch, -1))


EN = fake_layout(0x409, {"a": 0x41, "/": 0xBF, "!": 0x131, "#": 0x133, "+": 0x1BB, ".": 0xBE, ",": 0xBC})
DE = fake_layout(
    0x407,
    {"a": 0x41, "/": 0x137, "!": 0x131, "#": 0xBF, "+": 0xBB, "ö": 0xC0, "ß": 0xDB, "€": 0x645, ".": 0xBE},
)
RU = fake_layout(0x419, {"к": 0x52, "ы": 0x53, "!": 0x131, ".": 0xBF, ",": 0x1BF, "/": 0x1DC})
UK = fake_layout(0x422, {"к": 0x52, "і": 0x53, "ґ": 0x655, ".": 0xBF, ",": 0x1BF, "/": 0x1DC})


@pytest.mark.parametrize("layouts", [[], [EN], [DE], [RU], [UK], [RU, EN], [UK, RU, DE, EN]])
@pytest.mark.parametrize(
    "seq, expected",
    [
        ("Ctrl+Alt+R", (CTRL_ALT, 0x52)),
        ("Ctrl+Alt+К", (CTRL_ALT, 0x52)),  # Cyrillic: recorded while a Russian layout was active
        ("Ctrl+Alt+Z", (CTRL_ALT, 0x5A)),
        ("Shift+7", (MOD_SHIFT, 0x37)),
        ("Ctrl+Alt+Space", (CTRL_ALT, 0x20)),
        ("Ins", (0, 0x2D)),
        ("F1", (0, 0x70)),
        ("F24", (0, 0x87)),
        ("Meta+PgDown", (MOD_WIN, 0x22)),
        ("Ctrl+Alt+Ctrl+Y", (CTRL_ALT, 0x59)),
    ],
)
def test_same_key_code_on_every_layout(layouts, seq, expected):
    assert parse_hotkey(seq, layouts) == expected


@pytest.mark.parametrize(
    "seq, layouts, expected",
    [
        ("Ctrl+/", [EN], (MOD_CTRL, 0xBF)),
        ("Ctrl+/", [DE], (MOD_CTRL | MOD_SHIFT, 0x37)),  # needs Shift on a German keyboard
        ("Ctrl+/", [DE, EN], (MOD_CTRL, 0xBF)),  # the unshifted match wins
        ("Ctrl+#", [EN, DE], (MOD_CTRL, 0xBF)),
        ("Ctrl++", [EN], (MOD_CTRL | MOD_SHIFT, 0xBB)),
        ("Ctrl++", [DE], (MOD_CTRL, 0xBB)),
        ("Ctrl+Shift+!", [EN], (MOD_CTRL | MOD_SHIFT, 0x31)),
        ("Ctrl+.", [RU, EN], (MOD_CTRL, 0xBE)),  # Latin layouts before the others
        ("Ctrl+.", [RU], (MOD_CTRL, 0xBF)),
        ("Ctrl+Alt+Ö", [EN, DE], (CTRL_ALT, 0xC0)),
        ("Ctrl+Alt+ß", [DE], (CTRL_ALT, 0xDB)),
        ("Ctrl+Alt+Ґ", [UK], (CTRL_ALT, 0x55)),
        ("€", [DE], (CTRL_ALT, 0x45)),  # AltGr is Ctrl+Alt
    ],
)
def test_other_characters_use_the_layouts(seq, layouts, expected):
    assert parse_hotkey(seq, layouts) == expected
    assert parse_hotkey(seq, layouts[::-1]) == expected  # the order of the list doesn't matter


def test_cyrillic_works_without_a_cyrillic_layout():
    letters = {"й": 0x51, "ё": 0xC0, "ж": 0xBA, "э": 0xDE, "ъ": 0xDD, "ю": 0xBE, "б": 0xBC, "х": 0xDB}
    letters |= {"і": 0x53, "ї": 0xDD, "є": 0xDE, "ґ": 0x55}
    for ch, vk in letters.items():
        assert parse_hotkey(f"Ctrl+Alt+{ch.upper()}", [EN]) == (CTRL_ALT, vk)
    for ch in "абвгдеёжзийклмнопрстуфхцчшщъыьэюяґєії":
        parse_hotkey(ch, [])


@pytest.mark.parametrize("ch", ["中", "ö", "😀"])
def test_unknown_character_is_an_error(ch):
    with pytest.raises(HotkeyParseError, match="keyboard layout"):
        parse_hotkey(f"Ctrl+{ch}", [EN])


def test_everything_the_old_parser_accepted_has_a_key_code():
    from utter.hotkeys import _SPECIAL

    for name in [*_SPECIAL, *(f"f{n}" for n in range(1, 25))]:
        assert parse_hotkey(f"Ctrl+{name}").vk


# ---- manager ---------------------------------------------------------------


class FakeBackend:
    def __init__(self, taken=()):
        self.taken = taken
        self.items = []
        self.running = False

    def resolve(self, seq):
        return parse_hotkey(seq, [EN, RU])

    def start(self, items):
        assert not self.running
        self.items = items
        self.running = True
        return [ALREADY_USED if key in self.taken else None for key, _ in items]

    def stop(self):
        self.running = False


def test_manager_reports_conflicts_and_keeps_the_rest():
    fired = []
    m = HotkeyManager(FakeBackend(taken=[(CTRL_ALT, 0x20)]))
    m.start({"Ctrl+Alt+R": lambda: fired.append("r"), "Ctrl+Alt+Space": lambda: None, "": None, "Foo": None})
    assert list(m.active) == ["Ctrl+Alt+R"]
    assert m.failed["Ctrl+Alt+Space"] == ALREADY_USED
    assert "Foo" in m.failed
    m._backend.items[0][1]()
    assert fired == ["r"]


@pytest.mark.parametrize("second", ["Ctrl+Alt+R", "Ctrl+Alt+К", "Alt+Ctrl+r"])
def test_same_key_twice_is_reported(second):
    m = HotkeyManager(FakeBackend())
    m.start([("Ctrl+Alt+R", lambda: None), ("F9", lambda: None), (second, lambda: None)])
    assert m.errors == [None, None, ASSIGNED_TWICE]
    assert len(m._backend.items) == 2


def test_pause_and_resume():
    b = FakeBackend()
    m = HotkeyManager(b)
    m.resume()
    assert not b.running  # nothing to resume
    m.start({"F9": lambda: None})
    m.pause()
    m.pause()
    assert m.paused and not b.running
    m.resume()
    assert not m.paused and b.running and list(m.active) == ["F9"]
    m.pause()
    m.start({"F8": lambda: None})  # Apply while paused
    assert not m.paused and b.running and list(m.active) == ["F8"]
    m.pause()
    m.stop()
    m.resume()
    assert not b.running  # stopped for good


def test_failure_text_names_the_action():
    text = describe_failures(
        ["Read selected text", "Pause / resume", "Stop"],
        ["Ins", "Ctrl+Alt+Space", "Ctrl+Foo"],
        [None, ALREADY_USED, "unsupported key 'Foo'"],
    )
    assert text == (
        "Pause / resume: Ctrl+Alt+Space is already used by another app. "
        "Stop: Ctrl+Foo does not work (unsupported key 'Foo'). "
        "Pick another one in Settings > Hotkeys."
    )
    assert describe_failures(["Stop"], ["F9"], [None]) == ""


# ---- AltGr -----------------------------------------------------------------


def test_altgr_types_the_character_instead_of_firing():
    assert altgr_text(CTRL_ALT, True, lambda: "ґ") == "ґ"
    assert altgr_text(CTRL_ALT | MOD_SHIFT, True, lambda: "Ґ") == "Ґ"


def test_hotkey_fires_when_it_is_not_altgr_text():
    assert altgr_text(CTRL_ALT, False, lambda: "ґ") == ""  # left Alt
    assert altgr_text(CTRL_ALT, True, lambda: "") == ""  # this layout has no AltGr character here
    assert altgr_text(CTRL_ALT, True, lambda: "\x12") == ""  # control character
    assert altgr_text(MOD_ALT, True, lambda: "ґ") == ""
    assert altgr_text(0, True, lambda: "ґ") == ""


# ---- Ctrl+C ----------------------------------------------------------------

LSHIFT, LCTRL, RCTRL, LALT, RALT, LWIN, MASK, C = 0xA0, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0xE8, 0x43
CTRL_C = [(LCTRL, False), (C, False), (C, True), (LCTRL, True)]


def test_copy_without_modifiers_is_just_ctrl_c():
    assert copy_events(set()) == CTRL_C


def test_copy_releases_what_is_down_and_presses_it_again():
    """The user still holds the keys: a held R must not repeat as a plain "r"."""
    assert copy_events({LCTRL, LALT, LSHIFT}) == [
        (LSHIFT, True), (LALT, True), (LCTRL, True),  # Ctrl last
        *CTRL_C,
        (LCTRL, False), (LALT, False), (LSHIFT, False),
        (MASK, False), (MASK, True),  # or releasing Alt would open the menu bar
    ]
    assert copy_events({RCTRL}) == [(RCTRL, True), *CTRL_C, (RCTRL, False)]


@pytest.mark.parametrize("held", [LWIN, LALT, RALT])
def test_copy_masks_keys_that_open_a_menu(held):
    mask = [(MASK, False), (MASK, True)]
    assert copy_events({held}) == [*mask, (held, True), *CTRL_C, (held, False), *mask]


@pytest.mark.parametrize("down", [set(), {LCTRL}, {LCTRL, LALT}, {LWIN, LSHIFT}, {LCTRL, RALT}])
def test_nothing_stays_down_wherever_the_copy_stops(down):
    events = copy_events(down)
    for sent in range(len(events) + 1):
        pressed = set(down)
        for vk, release in events[:sent] + [(vk, True) for vk in stuck_keys(events[:sent], down)]:
            (pressed.discard if release else pressed.add)(vk)
        assert pressed <= down, sent
    assert stuck_keys(events, down) == [] and pressed == down


# ---- keys that must not be taken from every app ---------------------------------


@pytest.mark.parametrize(
    "seq",
    ["A", "Shift+A", "К", "7", "/", "€", "Space", "Shift+Space", "Return", "Enter", "Esc", "Tab",
     "Backspace", "Del", "Left", "Up", "Home", "End", "PgUp", "PgDown", "CapsLock"],
)
def test_typing_keys_need_a_modifier(seq):
    assert needs_modifier(seq)
    for modifier in ("Ctrl", "Alt", "Meta"):
        assert not needs_modifier(f"{modifier}+{seq}")


@pytest.mark.parametrize(
    "seq", ["Ins", "F1", "F24", "Shift+F5", "Pause", "ScrollLock", "PrintScreen", *vars(Hotkeys()).values()]
)
def test_other_keys_work_alone(seq):
    assert not needs_modifier(seq)
