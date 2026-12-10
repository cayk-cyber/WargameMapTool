"""Import dialog for ``.hexmap-bundle`` files — shows summary + conflict mode."""

from __future__ import annotations

import json
import os
import zipfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
)

from app.io.project_bundle import (
    CONFLICT_OVERWRITE,
    CONFLICT_RENAME,
    CONFLICT_SKIP,
)


class BundleImportDialog(QDialog):
    """Pre-import dialog: read manifest from the ZIP, show summary +
    conflict-mode selector.  Returns the chosen conflict mode via
    ``conflict_mode()``.
    """

    def __init__(self, bundle_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import Project Bundle")
        self.setModal(True)
        self.setMinimumWidth(460)

        self._bundle_path = bundle_path
        self._conflict_mode = CONFLICT_RENAME

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        header = QLabel(f"<b>{os.path.basename(bundle_path)}</b>")
        header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(header)

        manifest = self._read_manifest(bundle_path)
        summary = manifest.get("summary", {}) if manifest else {}
        app_ver = manifest.get("app_version", "?") if manifest else "?"
        created = manifest.get("created_at", "?") if manifest else "?"
        warnings = manifest.get("warnings", []) if manifest else []

        info = QLabel(
            f"<b>Created:</b> {created}<br>"
            f"<b>Source app version:</b> {app_ver}<br>"
            f"<br>"
            f"<b>Bundle contents:</b><br>"
            f"&nbsp;&nbsp;Textures: {summary.get('textures', 0)}<br>"
            f"&nbsp;&nbsp;Patterns: {summary.get('patterns', 0)}<br>"
            f"&nbsp;&nbsp;Brushes: {summary.get('brushes', 0)}<br>"
            f"&nbsp;&nbsp;Palettes: {summary.get('palettes', 0)}<br>"
            f"&nbsp;&nbsp;Presets: {summary.get('presets', 0)}<br>"
            f"&nbsp;&nbsp;User assets: {summary.get('user_assets', 0)}<br>"
            f"&nbsp;&nbsp;Backgrounds: {summary.get('backgrounds', 0)}<br>"
        )
        info.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(info)

        if warnings:
            w = QLabel(
                "<span style='color:#b85c00;'><b>Warnings from export:</b></span><br>"
                + "<br>".join(f"&nbsp;&nbsp;{w}" for w in warnings[:5])
                + (f"<br>&nbsp;&nbsp;… ({len(warnings) - 5} more)" if len(warnings) > 5 else "")
            )
            w.setTextFormat(Qt.TextFormat.RichText)
            w.setWordWrap(True)
            layout.addWidget(w)

        conflict_label = QLabel(
            "<b>If a texture / brush / palette / preset already exists on this PC:</b>"
        )
        conflict_label.setWordWrap(True)
        layout.addWidget(conflict_label)

        self._mode_group = QButtonGroup(self)
        self._rename_rb = QRadioButton(
            "Rename imported copies  (safest — never overwrites existing files)"
        )
        self._rename_rb.setChecked(True)
        self._skip_rb = QRadioButton(
            "Skip existing  (keep the local files, discard the bundled copies)"
        )
        self._overwrite_rb = QRadioButton(
            "Overwrite existing  (bundled files replace local ones)"
        )
        self._mode_group.addButton(self._rename_rb, 0)
        self._mode_group.addButton(self._skip_rb, 1)
        self._mode_group.addButton(self._overwrite_rb, 2)
        layout.addWidget(self._rename_rb)
        layout.addWidget(self._skip_rb)
        layout.addWidget(self._overwrite_rb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _read_manifest(self, bundle_path: str) -> dict | None:
        try:
            with zipfile.ZipFile(bundle_path, "r") as zf:
                if "manifest.json" not in zf.namelist():
                    return None
                with zf.open("manifest.json") as f:
                    return json.loads(f.read().decode("utf-8"))
        except (zipfile.BadZipFile, OSError, json.JSONDecodeError):
            return None

    def _accept(self) -> None:
        if self._skip_rb.isChecked():
            self._conflict_mode = CONFLICT_SKIP
        elif self._overwrite_rb.isChecked():
            self._conflict_mode = CONFLICT_OVERWRITE
        else:
            self._conflict_mode = CONFLICT_RENAME
        self.accept()

    def conflict_mode(self) -> str:
        return self._conflict_mode
