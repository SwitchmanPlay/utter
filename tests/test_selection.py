"""The read-selection flow with a fake clipboard and a fake clock."""

import pytest

from utter.selection import BUSY, NO_TEXT, NOTHING_SELECTED, Restore, SelectionReader

IMAGE = {"image": b"\x00\x01"}


class FakeClipboard:
    """`content` maps format names to data. Every change bumps `seq`, like Windows does."""

    def __init__(self, content):
        self.content = content
        self.seq = 10
        self.window = "original app"
        self.restored = []
        self.fail_snapshot = False
        self.fail_restores = 0
        self.busy = False
        self.before_restore = None  # runs while restore() waits for the clipboard

    def put(self, content, window):
        self.content, self.window = content, window
        self.seq += 1

    def sequence(self):
        return self.seq

    def owner(self):
        return self.window

    def read_text(self):
        return None if self.busy else self.content.get("text", "")

    def snapshot(self):
        if self.fail_snapshot:
            raise OSError("busy")
        return dict(self.content)

    def restore(self, snap, expected):
        if self.before_restore:
            action, self.before_restore = self.before_restore, None
            action()
        if self.busy:
            return Restore.BUSY
        if self.seq != expected:
            return Restore.CHANGED
        if self.fail_restores:
            self.fail_restores -= 1
            self.put({}, "utter")  # emptied, but nothing could be set
            return Restore.FAILED
        self.restored.append(snap)
        self.put(snap, "utter")
        return Restore.DONE


class Rig:
    def __init__(self, content):
        self.now = 0.0
        self.timers = []
        self.spoken = []
        self.problems = []
        self.copies = 0
        self.clip = FakeClipboard(content)
        self.selected = {"text": "selected"}
        self.copy_delay = 0.03
        self.copy_error = None
        self.reader = SelectionReader(
            self.clip, self.send_copy, self.schedule, self.spoken.append, self.problems.append,
            clock=lambda: self.now,
        )

    def schedule(self, ms, fn):
        self.timers.append((self.now + ms / 1000, len(self.timers), fn))

    def send_copy(self):
        self.copies += 1
        if self.copy_error:
            raise self.copy_error
        if self.selected is not None:
            self.schedule(self.copy_delay * 1000, lambda: self.clip.put(self.selected, "front app"))

    def run(self, seconds=5.0):
        end = self.now + seconds
        while due := [t for t in self.timers if t[0] <= end]:
            timer = min(due)
            self.timers.remove(timer)
            self.now = max(self.now, timer[0])
            timer[2]()
        self.now = end


@pytest.mark.parametrize("original", [{"text": "old"}, IMAGE, {"files": b"C:\\a.txt", "effect": b"\5"}, {}])
def test_reads_the_selection_and_restores_everything(original):
    r = Rig(original)
    r.reader.read()
    r.run()
    assert r.spoken == ["selected"] and r.problems == []
    assert r.clip.content == original and len(r.clip.restored) == 1


def test_waits_for_slow_apps():
    r = Rig(IMAGE)
    r.copy_delay = 0.7
    r.reader.read()
    r.run()
    assert r.spoken == ["selected"] and r.clip.content == IMAGE


def test_clipboard_is_not_cleared_before_the_copy():
    r = Rig(IMAGE)
    r.selected = None
    r.reader.read()
    assert r.clip.seq == 10


def test_nothing_selected_reads_the_clipboard_without_touching_it():
    r = Rig({"text": "old"})
    r.selected = None
    r.reader.read()
    r.run()
    assert r.spoken == ["old"] and r.clip.seq == 10


@pytest.mark.parametrize("original", [IMAGE, {}, {"text": "  "}])
def test_nothing_selected_and_no_text(original):
    r = Rig(original)
    r.selected = None
    r.reader.read()
    r.run()
    assert r.spoken == [] and r.problems == [NOTHING_SELECTED] and r.clip.seq == 10


def test_selected_image_is_not_read_and_the_clipboard_comes_back():
    r = Rig({"text": "old"})
    r.selected = IMAGE
    r.reader.read()
    r.run()
    assert r.spoken == [] and r.problems == [NO_TEXT]
    assert r.clip.content == {"text": "old"}


def test_failed_copy_falls_back_to_the_clipboard():
    r = Rig({"text": "old"})
    r.copy_error = OSError("blocked")
    r.reader.read()
    r.run()
    assert r.spoken == ["old"] and r.clip.seq == 10


def test_failed_snapshot_leaves_the_clipboard_alone():
    r = Rig(IMAGE)
    r.clip.fail_snapshot = True
    r.reader.read()
    r.run()
    assert r.copies == 0 and r.spoken == [] and r.problems == [BUSY] and r.clip.seq == 10
    r.clip.fail_snapshot = False  # and the next press works
    r.reader.read()
    r.run()
    assert r.spoken == ["selected"] and r.clip.content == IMAGE


def test_second_press_keeps_the_original():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    assert r.spoken == ["selected"] and r.clip.content == {"text": "selected"}
    r.selected = {"text": "second"}
    r.reader.read()
    r.run()
    assert r.spoken == ["selected", "second"]
    assert r.clip.content == IMAGE and len(r.clip.restored) == 1


def test_second_press_while_waiting_for_the_copy_is_ignored():
    r = Rig(IMAGE)
    r.copy_delay = 0.5
    r.reader.read()
    r.run(0.1)
    r.reader.read()
    r.run()
    assert r.copies == 1 and r.spoken == ["selected"] and r.clip.content == IMAGE


@pytest.mark.parametrize("error", [None, OSError("blocked")])
def test_second_press_without_a_copy_reads_the_original(error):
    r = Rig({"text": "old"})
    r.reader.read()
    r.run(0.1)
    r.selected, r.copy_error = None, error
    r.reader.read()
    r.run()
    assert r.spoken == ["selected", "old"] and r.clip.content == {"text": "old"}


def test_something_the_user_copied_meanwhile_is_kept():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.clip.put({"text": "new"}, "another app")
    r.run()
    assert r.clip.content == {"text": "new"} and r.clip.restored == []


def test_second_press_after_the_user_copied_saves_the_new_content():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.clip.put({"text": "new"}, "another app")
    r.reader.read()
    r.run()
    assert r.clip.content == {"text": "new"} and r.spoken == ["selected", "selected"]


def test_delayed_rendering_does_not_look_like_a_new_copy():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.clip.seq += 1  # same owner window
    r.run()
    assert r.clip.content == IMAGE


def test_restore_is_retried():
    r = Rig(IMAGE)
    r.clip.fail_restores = 2
    r.reader.read()
    r.run()
    assert r.clip.content == IMAGE
    r.clip.fail_restores = 99  # gives up at some point
    r.reader.read()
    r.run()
    assert r.timers == []


def test_shutdown_restores_a_pending_clipboard_once():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.reader.shutdown()
    assert r.clip.content == IMAGE
    r.run()
    assert len(r.clip.restored) == 1


def test_shutdown_with_nothing_to_restore():
    r = Rig(IMAGE)
    r.reader.shutdown()
    r.selected = None
    r.reader.read()
    r.reader.shutdown()  # while waiting for the copy
    r.run()
    assert r.clip.seq == 10 and r.spoken == [] and r.problems == []


@pytest.mark.parametrize("new", [{"text": "new"}, IMAGE])
def test_new_copy_in_the_same_app_is_kept(new):
    r = Rig({"text": "old"})
    r.reader.read()
    r.run(0.1)
    r.clip.put(new, "front app")  # same owner window as the copy we made
    r.run()
    assert r.clip.content == new and r.clip.restored == []


def test_new_copy_in_the_same_app_survives_quitting():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.clip.put({"text": "new"}, "front app")
    r.reader.shutdown()
    assert r.clip.content == {"text": "new"}


@pytest.mark.parametrize("window", ["front app", "another app"])
def test_copy_made_while_restore_waits_for_the_clipboard_is_kept(window):
    r = Rig(IMAGE)
    r.clip.before_restore = lambda: r.clip.put({"text": "new"}, window)
    r.reader.read()
    r.run()
    assert r.clip.content == {"text": "new"} and r.clip.restored == []


def test_late_rendering_while_restore_waits_still_restores():
    r = Rig(IMAGE)
    r.clip.before_restore = lambda: setattr(r.clip, "seq", r.clip.seq + 1)
    r.reader.read()
    r.run()
    assert r.clip.content == IMAGE


def test_busy_clipboard_is_not_taken_for_a_new_copy():
    r = Rig(IMAGE)
    r.reader.read()
    r.run(0.1)
    r.clip.seq += 1  # rendered late, and now another app holds the clipboard
    r.clip.busy = True
    r.reader.read()
    assert r.problems == [BUSY] and r.copies == 1
    r.run(0.4)
    r.clip.busy = False
    r.run()
    assert r.clip.content == IMAGE
