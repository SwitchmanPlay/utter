"""Settings dialog and app wiring. Qt runs offscreen: no windows, no real clipboard, and the
app itself is never started (it would touch the autostart entry and the global hotkeys)."""

import os
import types

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QMimeData, Qt, QTimer, QUrl
from PySide6.QtGui import QFocusEvent, QImage, QKeySequence
from PySide6.QtWidgets import QApplication

from utter.app import UtterApp
from utter.hotkeys import ALREADY_USED, HotkeyManager, qt_to_pynput
from utter.selection import SelectionReader
from utter.settings import Settings
from utter.ui import settings_dialog
from utter.ui.qt_clipboard import QtClipboard
from utter.ui.settings_dialog import SettingsDialog


@pytest.fixture(scope="module")
def qapp():
    qapp = QApplication.instance() or QApplication([])
    assert qapp.platformName() == "offscreen"
    return qapp


class FakeBackend:
    taken = ()

    def __init__(self):
        self.running = False

    resolve = staticmethod(qt_to_pynput)

    def start(self, items):
        self.running = True
        return [ALREADY_USED if key in self.taken else None for key, _ in items]

    def stop(self):
        self.running = False


@pytest.fixture
def warnings(monkeypatch):
    shown = []
    monkeypatch.setattr(
        settings_dialog.QMessageBox, "warning", lambda parent, title, text: shown.append(text)
    )
    return shown


class FakeApp(types.SimpleNamespace):
    pass  # unlike SimpleNamespace itself this can be weakly referenced, which Qt signals need


@pytest.fixture
def app(qapp):
    """The hotkey methods of UtterApp on a stand-in object."""
    a = FakeApp(
        settings=Settings(),
        hotkeys=HotkeyManager(FakeBackend()),
        notes=[],
        status=[],
        _bridge=types.SimpleNamespace(fired=types.SimpleNamespace(emit=lambda name: None)),
        _settings_dialog=None,
        _hotkey_problems="",
        _apply_autostart=lambda: None,
        _apply_overlay_settings=lambda: None,
    )
    a.window = types.SimpleNamespace(set_idle_status=a.status.append, refresh_models=lambda: None)
    a.tray = types.SimpleNamespace(notify=lambda title, text, msecs=0: a.notes.append(text))
    for name in (
        "apply_hotkeys", "_check_hotkeys", "_notify_hotkey_problems", "_capture_hotkeys",
        "_on_settings_applied", "_settings_closed",
    ):
        setattr(a, name, types.MethodType(getattr(UtterApp, name), a))
    return a


@pytest.fixture
def dialog(qapp, app, monkeypatch):
    monkeypatch.setattr(app.settings, "save", lambda: None)
    monkeypatch.setattr(settings_dialog, "list_output_devices", lambda: [])
    dlg = SettingsDialog(app.settings, tab="hotkeys")
    dlg.hotkey_capture.connect(app._capture_hotkeys)
    dlg.applied.connect(app._on_settings_applied)
    dlg.finished.connect(app._settings_closed)
    app.apply_hotkeys()
    yield dlg
    dlg.close()
    dlg.deleteLater()


def test_conflict_names_the_action(app):
    app.hotkeys._backend.taken = ["<ctrl>+<alt>+<space>"]
    app._notify_hotkey_problems(app.apply_hotkeys())
    text = (
        "Pause / resume: Ctrl+Alt+Space is already used by another app. "
        "Pick another one in Settings > Hotkeys."
    )
    assert app.notes == [text] and app.status == [text]


def test_duplicate_in_the_settings_file_is_reported(app):
    app.settings.hotkeys.stop = "Ctrl+Alt+R"
    assert app.apply_hotkeys().startswith("Stop: Ctrl+Alt+R is assigned twice.")


def test_apply_warns_once_in_the_dialog(app, dialog, warnings):
    app.hotkeys._backend.taken = ["<ctrl>+<alt>+<space>"]
    dialog._ok()
    assert len(warnings) == 1 and "Pause / resume" in warnings[0]
    assert app.notes == []
    assert app.hotkeys._backend.running


def test_duplicate_in_the_dialog_changes_nothing(app, dialog, warnings):
    dialog.hk_edits["read_selection"].setKeySequence(QKeySequence("F7"))
    dialog.hk_edits["stop"].setKeySequence(QKeySequence("F7"))
    assert not dialog._apply()
    assert warnings == ["“F7” is assigned twice (Read selected text and Stop)."]
    assert app.settings.hotkeys == Settings().hotkeys


def test_new_hotkey_on_a_typing_key_is_refused(app, dialog, warnings):
    dialog.hk_edits["stop"].setKeySequence(QKeySequence("Esc"))
    assert not dialog._apply()
    assert len(warnings) == 1 and "Stop" in warnings[0] and "Ctrl, Alt or Win" in warnings[0]
    assert app.settings.hotkeys == Settings().hotkeys
    dialog.hk_edits["stop"].setKeySequence(QKeySequence("Ins"))
    assert dialog._apply() and app.settings.hotkeys.stop == "Ins"


def test_saved_hotkey_on_a_typing_key_stays(app, qapp, warnings, monkeypatch):
    monkeypatch.setattr(app.settings, "save", lambda: None)
    monkeypatch.setattr(settings_dialog, "list_output_devices", lambda: [])
    app.settings.hotkeys.stop = "esc"  # edited by hand
    dlg = SettingsDialog(app.settings)
    assert dlg._apply() and warnings == []
    app.apply_hotkeys()
    assert "Esc" in app.hotkeys.active
    dlg.hk_edits["read_clipboard"].setKeySequence(QKeySequence("Tab"))
    assert not dlg._apply()
    dlg.deleteLater()


def focus(edit, gained):
    kind = QEvent.Type.FocusIn if gained else QEvent.Type.FocusOut
    QApplication.sendEvent(edit, QFocusEvent(kind, Qt.FocusReason.MouseFocusReason))


@pytest.mark.parametrize("leave", ["other field", "blur", "apply", "ok", "cancel", "close", "hide"])
def test_hotkeys_pause_while_a_field_has_the_focus(app, dialog, leave):
    backend = app.hotkeys._backend
    dialog.show()
    first, second = list(dialog.hk_edits.values())[:2]
    focus(first, True)
    assert not backend.running
    if leave == "other field":
        focus(first, False)
        focus(second, True)
        assert not backend.running
        focus(second, False)
    elif leave == "blur":
        focus(first, False)
    else:
        {
            "apply": dialog._apply, "ok": dialog._ok, "cancel": dialog.reject,
            "close": dialog.close, "hide": dialog.hide,
        }[leave]()
    assert backend.running and not app.hotkeys.paused
    assert app.notes == []


def test_real_focus_changes_pause_and_resume(app, dialog, qapp):
    dialog.show()
    dialog.activateWindow()
    qapp.processEvents()
    dialog.hk_edits["stop"].setFocus()
    qapp.processEvents()
    assert app.hotkeys.paused
    dialog.tabs.setCurrentIndex(0)
    qapp.processEvents()
    assert not app.hotkeys.paused


# ---- the Qt clipboard used outside Windows (offscreen: private to this process) -----------


def mime(**content):
    data = QMimeData()
    if "text" in content:
        data.setText(content["text"])
        data.setData("application/x-custom", b"\x00\x01")
    if "image" in content:
        data.setImageData(content["image"])
    if "urls" in content:
        data.setUrls(content["urls"])
    return data


@pytest.mark.parametrize(
    "original",
    [
        {"text": "old"},
        {"image": QImage(b"\x01\x02\x03\xff" * 16, 4, 4, QImage.Format.Format_RGB32)},
        {"urls": [QUrl("file:///a.txt")]},
        {},
    ],
    ids=lambda content: next(iter(content), "empty"),
)
def test_read_selection_restores_the_qt_clipboard(qapp, original):
    clip = qapp.clipboard()
    clip.setMimeData(mime(**original)) if original else clip.clear()
    spoken = []
    SelectionReader(
        QtClipboard(clip), lambda: clip.setText("selected"), QTimer.singleShot, spoken.append, spoken.append
    ).read()
    QTimer.singleShot(500, qapp.quit)
    qapp.exec()
    assert spoken == ["selected"]
    now = clip.mimeData()
    if not original:
        assert now is None or not now.formats()
        return
    assert now.hasImage() == ("image" in original)
    assert now.urls() == original.get("urls", [])
    if "text" in original:
        assert now.text() == "old" and now.data("application/x-custom") == b"\x00\x01"
    if "image" in original:
        assert QImage(now.imageData()).pixel(1, 1) == original["image"].pixel(1, 1)
