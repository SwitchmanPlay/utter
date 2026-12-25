"""Clipboard access through Qt, for the systems clipboard.py doesn't cover (macOS, Linux)."""

from __future__ import annotations

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QClipboard

from utter.selection import Restore


class QtClipboard:
    def __init__(self, clip: QClipboard):
        self._clip = clip
        self._changes = 0
        clip.dataChanged.connect(self._on_change)

    def _on_change(self) -> None:
        self._changes += 1

    def sequence(self) -> int:
        return self._changes

    owner = sequence  # Qt doesn't say who copied: treat every change as a new copy

    def read_text(self) -> str:
        return self._clip.text()

    def snapshot(self) -> QMimeData:
        copy = QMimeData()
        source = self._clip.mimeData()
        if source is None:
            return copy
        for fmt in source.formats():
            copy.setData(fmt, source.data(fmt))
        if source.hasImage():
            copy.setImageData(source.imageData())
        return copy

    def restore(self, snap: QMimeData, expected: int) -> Restore:
        if self.sequence() != expected:
            return Restore.CHANGED
        if snap.formats():
            self._clip.setMimeData(snap)
        else:
            self._clip.clear()
        return Restore.DONE
