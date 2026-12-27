"""Read selection: copy what is selected in the foreground app, then put the clipboard back.

No Qt and no Windows in here; the clipboard, the key press and the timer are passed in.
"""

from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)

NOTHING_SELECTED = "Select some text first, then press the hotkey."
NO_TEXT = "The selection has no text to read."
BUSY = "Another app is using the clipboard. Try again."

COPY_TIMEOUT = 0.8  # seconds; browsers and Electron apps can take well over 200 ms
RESTORE_DELAY_MS = 250
RESTORE_TRIES = 4


class Restore(Enum):
    DONE = "done"
    BUSY = "busy"  # nothing changed, try again later
    CHANGED = "changed"  # not the expected content any more; nothing changed
    FAILED = "failed"  # emptied, but nothing could be put back


class Clipboard(Protocol):
    def sequence(self) -> int: ...  # changes with every clipboard change
    def owner(self) -> int: ...  # window that filled the clipboard
    def read_text(self) -> str | None: ...  # "" = no text, None = busy
    def snapshot(self) -> Any: ...  # raises if the clipboard can't be saved
    def restore(self, snap: Any, expected: int) -> Restore: ...  # expected sequence number


class SelectionReader:
    def __init__(
        self,
        clipboard: Clipboard,
        send_copy: Callable[[], None],
        schedule: Callable[[int, Callable[[], None]], None],  # (milliseconds, function)
        on_text: Callable[[str], None],
        on_problem: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
    ):
        self._clipboard = clipboard
        self._send_copy = send_copy
        self._schedule = schedule
        self._on_text = on_text
        self._on_problem = on_problem
        self._clock = clock
        self._saved: Any = None  # the user's clipboard; None = nothing to put back
        # (sequence, owner, text) of the copy we made
        self._copied: tuple[int, int, str] | None = None
        self._before = 0  # sequence number before Ctrl+C
        self._deadline: float | None = None  # set while waiting for the copy
        self._timer: object = None  # only the latest scheduled step may run

    def read(self) -> None:
        """Hotkey pressed."""
        if self._deadline is not None:
            return  # still waiting for the previous copy
        user_copied = self._user_copied()
        if user_copied is None:
            self._on_problem(BUSY)  # the pending restore stays scheduled
            return
        self._timer = None
        # A second press before the restore keeps the first snapshot: the clipboard now holds
        # our own copy, not the user's content.
        if self._saved is None or user_copied:
            self._saved = self._copied = None
            try:
                self._saved = self._clipboard.snapshot()
            except Exception as exc:
                log.warning("clipboard not saved, so the selection is not copied: %s", exc)
                self._on_problem(BUSY)
                return
        self._before = self._clipboard.sequence()
        try:
            self._send_copy()
        except Exception as exc:
            log.warning("send_copy failed: %s", exc)
            self._fall_back()
            return
        self._deadline = self._clock() + COPY_TIMEOUT
        self._later(60, self._poll)

    def shutdown(self) -> None:
        """Put the clipboard back now if that is still pending."""
        self._timer = self._deadline = None
        if self._saved is not None and self._changed():
            if self._copied is None:
                self._remember_copy()
            self._restore(tries=1)

    def _later(self, ms: int, step: Callable[[], None]) -> None:
        self._timer = timer = object()
        self._schedule(ms, lambda: step() if self._timer is timer else None)

    def _changed(self) -> bool:
        """Does the clipboard hold something else than the user's content?"""
        return self._copied is not None or self._clipboard.sequence() != self._before

    def _remember_copy(self) -> str:
        # The text comes last: if something changes in between, the numbers are out of date and
        # _user_copied() looks again.
        sequence, owner = self._clipboard.sequence(), self._clipboard.owner()
        text = self._clipboard.read_text() or ""
        self._copied = (sequence, owner, text)
        return text

    def _user_copied(self) -> bool | None:
        """Did the user copy something after us? None = can't tell, the clipboard is busy."""
        if self._copied is None:
            return False
        sequence, owner, text = self._copied
        now = self._clipboard.sequence()
        if now == sequence:
            return False
        if self._clipboard.owner() != owner:
            return True
        # The same app: either it only rendered our copy late, or the user copied there again.
        current = self._clipboard.read_text()
        if current is None:
            return None
        if current != text:
            return True
        self._copied = (now, owner, text)
        return False

    def _poll(self) -> None:
        copied = self._clipboard.sequence() != self._before
        text = self._remember_copy() if copied else ""
        if not text.strip() and self._clock() < self._deadline:
            self._later(50, self._poll)
            return
        self._deadline = None
        if not copied:
            self._fall_back()
            return
        if text.strip():
            self._later(RESTORE_DELAY_MS, self._restore)
            self._on_text(text)
        else:  # an image, for example
            self._restore()
            self._on_problem(NO_TEXT)

    def _fall_back(self) -> None:
        """Nothing was copied: read what the user had in the clipboard."""
        if not self._changed():
            self._saved = None
        else:
            if self._copied is None:
                self._remember_copy()
            if not self._restore():
                self._on_problem(BUSY)
                return
        text = self._clipboard.read_text() or ""
        if text.strip():
            self._on_text(text)
        else:
            self._on_problem(NOTHING_SELECTED)

    def _restore(self, tries: int = RESTORE_TRIES) -> bool:
        for _ in range(3):
            user_copied = self._user_copied()
            if user_copied:
                log.info("clipboard not restored: something new was copied")
                self._saved = self._copied = None
                return True
            if user_copied is None:
                break
            result = self._clipboard.restore(self._saved, expected=self._copied[0])
            if result is Restore.DONE:
                self._saved = self._copied = None
                return True
            if result is Restore.FAILED:
                self._remember_copy()  # what is there now is our doing, not the user's
            if result is not Restore.CHANGED:
                break
        if tries > 1:
            self._later(RESTORE_DELAY_MS, lambda: self._restore(tries - 1))
        else:
            log.error("clipboard could not be restored")
            self._saved = self._copied = None
        return False
