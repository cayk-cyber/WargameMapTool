"""About dialog – shows the application logo, name, version and copyright."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.io.debug_log import clear_log, log_file_path, read_log
from app.version import VERSION


def _icon_path() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
    return os.path.join(base, "assets", "icon.ico")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About")
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 15)
        layout.setSpacing(15)

        row = QHBoxLayout()
        row.setSpacing(20)

        logo = QLabel()
        pm = QPixmap(_icon_path())
        if not pm.isNull():
            pm = pm.scaled(
                128, 128,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            logo.setPixmap(pm)
        logo.setFixedSize(128, 128)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(logo)

        text_box = QWidget()
        text_layout = QVBoxLayout(text_box)
        text_layout.setContentsMargins(0, 10, 0, 10)
        text_layout.setSpacing(6)

        name_label = QLabel("Wargame Map Tool")
        name_font = QFont()
        name_font.setPointSize(16)
        name_font.setBold(True)
        name_label.setFont(name_font)
        text_layout.addWidget(name_label)

        version_label = QLabel(f"Version {VERSION}")
        version_font = QFont()
        version_font.setPointSize(10)
        version_label.setFont(version_font)
        text_layout.addWidget(version_label)

        text_layout.addStretch(1)

        copyright_label = QLabel("© Jakob Stegmann")
        copyright_font = QFont()
        copyright_font.setPointSize(9)
        copyright_label.setFont(copyright_font)
        text_layout.addWidget(copyright_label)

        row.addWidget(text_box, 1)
        layout.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        debug_btn = QPushButton("Debug…")
        debug_btn.clicked.connect(self._open_debug_dialog)
        buttons.addButton(debug_btn, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        try:
            buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        except Exception:
            pass
        layout.addWidget(buttons)

        self.setFixedSize(self.sizeHint())

    def _open_debug_dialog(self) -> None:
        dlg = DebugLogDialog(self)
        dlg.exec()


class DebugLogDialog(QDialog):
    """Read-only viewer for the bug log with Refresh / Copy / Clear."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Debug Log")
        self.setModal(True)
        self.resize(820, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self._path_label = QLabel(f"File: {log_file_path()}")
        self._path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._path_label.setStyleSheet("color: #555;")
        layout.addWidget(self._path_label)

        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(9)
        self._text.setFont(mono)
        self._text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self._text, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self._reload)
        btn_row.addWidget(self._refresh_btn)

        self._copy_btn = QPushButton("Copy to Clipboard")
        self._copy_btn.clicked.connect(self._copy_to_clipboard)
        btn_row.addWidget(self._copy_btn)

        self._clear_btn = QPushButton("Clear Log")
        self._clear_btn.clicked.connect(self._clear)
        btn_row.addWidget(self._clear_btn)

        btn_row.addStretch(1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        layout.addLayout(btn_row)

        self._reload()

    def _reload(self) -> None:
        text = read_log()
        if not text:
            text = "(log is empty — no errors have been recorded yet)"
        self._text.setPlainText(text)
        # Scroll to end so the latest entry is visible.
        sb = self._text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _copy_to_clipboard(self) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self._text.toPlainText())

    def _clear(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Log",
            "Delete the entire debug log?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            clear_log()
            self._reload()
