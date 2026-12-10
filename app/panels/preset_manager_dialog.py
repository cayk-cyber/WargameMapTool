"""Centralised Preset Manager dialog.

Lets the user browse, rename, duplicate, delete, import and export
EVERY custom (user-made) preset across all preset-backed layer types.
Built-in presets ship read-only with the application and are hidden
from the manager; only presets the user created locally appear here.

Supported preset types:
    * Draw
    * Border
    * Paths (shared Path Center + Freeform Path preset pool)
    * Hexside
    * Text

When a new preset type is added to the project, extend ``_TYPES`` below
so it shows up here automatically.
"""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from dataclasses import dataclass, replace
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.io import (
    border_preset_manager,
    draw_preset_manager,
    hexside_preset_manager,
    path_preset_manager,
    text_preset_manager,
)
from app.io.user_data import (
    get_border_presets_dir,
    get_draw_presets_dir,
    get_hexside_presets_dir,
    get_path_presets_dir,
    get_text_presets_dir,
)
from app.panels.tool_options.sidebar_widgets import (
    render_border_preview,
    render_draw_preview,
    render_hexside_preview,
    render_path_preview,
    render_text_preset_preview_pm,
)


_PREVIEW_W = 360
_PREVIEW_H = 90


@dataclass(frozen=True)
class _PresetTypeInfo:
    """Static descriptor for one preset type."""
    key: str
    label: str
    list_fn: Callable[[], list[str]]
    load_fn: Callable[[str], Any]
    save_fn: Callable[[Any], None]
    delete_fn: Callable[[str], bool]
    is_builtin_fn: Callable[[str], bool]
    preview_fn: Callable[[Any, int, int], QPixmap]
    dir_fn: Callable[[], str]


_TYPES: list[_PresetTypeInfo] = [
    _PresetTypeInfo(
        key="draw", label="Draw",
        list_fn=draw_preset_manager.list_draw_presets,
        load_fn=draw_preset_manager.load_draw_preset,
        save_fn=draw_preset_manager.save_draw_preset,
        delete_fn=draw_preset_manager.delete_draw_preset,
        is_builtin_fn=draw_preset_manager.is_builtin_draw_preset,
        preview_fn=render_draw_preview,
        dir_fn=get_draw_presets_dir,
    ),
    _PresetTypeInfo(
        key="border", label="Border",
        list_fn=border_preset_manager.list_border_presets,
        load_fn=border_preset_manager.load_border_preset,
        save_fn=border_preset_manager.save_border_preset,
        delete_fn=border_preset_manager.delete_border_preset,
        is_builtin_fn=border_preset_manager.is_builtin_border_preset,
        preview_fn=render_border_preview,
        dir_fn=get_border_presets_dir,
    ),
    _PresetTypeInfo(
        key="path", label="Paths",
        list_fn=path_preset_manager.list_path_presets,
        load_fn=path_preset_manager.load_path_preset,
        save_fn=path_preset_manager.save_path_preset,
        delete_fn=path_preset_manager.delete_path_preset,
        is_builtin_fn=path_preset_manager.is_builtin_path_preset,
        preview_fn=render_path_preview,
        dir_fn=get_path_presets_dir,
    ),
    _PresetTypeInfo(
        key="hexside", label="Hexside",
        list_fn=hexside_preset_manager.list_hexside_presets,
        load_fn=hexside_preset_manager.load_hexside_preset,
        save_fn=hexside_preset_manager.save_hexside_preset,
        delete_fn=hexside_preset_manager.delete_hexside_preset,
        is_builtin_fn=hexside_preset_manager.is_builtin_hexside_preset,
        preview_fn=render_hexside_preview,
        dir_fn=get_hexside_presets_dir,
    ),
    _PresetTypeInfo(
        key="text", label="Text",
        list_fn=text_preset_manager.list_text_presets,
        load_fn=text_preset_manager.load_text_preset,
        save_fn=text_preset_manager.save_text_preset,
        delete_fn=text_preset_manager.delete_text_preset,
        is_builtin_fn=text_preset_manager.is_builtin_text_preset,
        preview_fn=render_text_preset_preview_pm,
        dir_fn=get_text_presets_dir,
    ),
]


class PresetManagerDialog(QDialog):
    """Browse, rename, duplicate, delete, import and export user-made
    presets across every preset-backed layer type."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preset Manager")
        self.resize(820, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        # Left: type sidebar
        type_wrap = QWidget()
        type_wrap.setMinimumWidth(130)
        type_wrap.setMaximumWidth(180)
        tv = QVBoxLayout(type_wrap)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(2)
        tv.addWidget(QLabel("<b>Layer Type</b>"))
        self._type_list = QListWidget()
        for t in _TYPES:
            it = QListWidgetItem(t.label)
            it.setData(Qt.ItemDataRole.UserRole, t.key)
            self._type_list.addItem(it)
        self._type_list.setCurrentRow(0)
        self._type_list.currentItemChanged.connect(self._on_type_changed)
        tv.addWidget(self._type_list, stretch=1)
        splitter.addWidget(type_wrap)

        # Right: preset list + preview + per-preset action row
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 0, 0, 0)
        rv.setSpacing(6)
        self._list_label = QLabel()
        rv.addWidget(self._list_label)

        self._preset_list = QListWidget()
        self._preset_list.currentItemChanged.connect(self._on_preset_changed)
        self._preset_list.itemDoubleClicked.connect(
            lambda _it: self._on_rename(),
        )
        rv.addWidget(self._preset_list, stretch=1)

        # Preview
        pv_wrap = QFrame()
        pv_wrap.setFrameShape(QFrame.Shape.StyledPanel)
        pv_wrap.setStyleSheet("background-color: #d0d0d0;")
        pv_layout = QVBoxLayout(pv_wrap)
        pv_layout.setContentsMargins(4, 4, 4, 4)
        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_label.setFixedHeight(_PREVIEW_H + 8)
        self._preview_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed,
        )
        pv_layout.addWidget(self._preview_label)
        rv.addWidget(pv_wrap)

        # Per-preset actions
        actions_row = QHBoxLayout()
        self._btn_rename = QPushButton("Rename")
        self._btn_rename.setToolTip("Rename the selected preset")
        self._btn_rename.clicked.connect(self._on_rename)
        actions_row.addWidget(self._btn_rename)
        self._btn_duplicate = QPushButton("Duplicate")
        self._btn_duplicate.setToolTip(
            "Make a copy of the selected preset under a new name"
        )
        self._btn_duplicate.clicked.connect(self._on_duplicate)
        actions_row.addWidget(self._btn_duplicate)
        self._btn_delete = QPushButton("Delete")
        self._btn_delete.setToolTip("Delete the selected preset (asks for confirmation)")
        self._btn_delete.clicked.connect(self._on_delete)
        actions_row.addWidget(self._btn_delete)
        actions_row.addStretch(1)
        rv.addLayout(actions_row)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        # Bottom row: Import / Export + Close
        bottom = QHBoxLayout()
        self._btn_import = QPushButton("Import…")
        self._btn_import.setToolTip(
            "Import a single preset JSON file into the selected layer type"
        )
        self._btn_import.clicked.connect(self._on_import)
        bottom.addWidget(self._btn_import)
        self._btn_export_one = QPushButton("Export Selected…")
        self._btn_export_one.setToolTip("Export the selected preset to a JSON file")
        self._btn_export_one.clicked.connect(self._on_export_selected)
        bottom.addWidget(self._btn_export_one)
        self._btn_export_all = QPushButton("Export All…")
        self._btn_export_all.setToolTip(
            "Export every custom preset of the current layer type as a ZIP"
        )
        self._btn_export_all.clicked.connect(self._on_export_all)
        bottom.addWidget(self._btn_export_all)
        bottom.addStretch(1)
        self._btn_close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self._btn_close.rejected.connect(self.reject)
        bottom.addWidget(self._btn_close)
        root.addLayout(bottom)

        self._reload_preset_list()

    # ---------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------

    def _current_type(self) -> _PresetTypeInfo:
        row = self._type_list.currentRow()
        if row < 0 or row >= len(_TYPES):
            row = 0
        return _TYPES[row]

    def _current_preset_name(self) -> str | None:
        it = self._preset_list.currentItem()
        return it.text() if it is not None else None

    def _reload_preset_list(self) -> None:
        self._preset_list.blockSignals(True)
        self._preset_list.clear()
        t = self._current_type()
        try:
            all_names = sorted(t.list_fn())
        except Exception:
            all_names = []
        # Hide every built-in — the manager is for user-made presets only.
        custom = [n for n in all_names if not t.is_builtin_fn(n)]
        for n in custom:
            self._preset_list.addItem(QListWidgetItem(n))
        self._list_label.setText(
            f"<b>My Custom {t.label} Presets</b>  ({len(custom)})"
        )
        self._preset_list.blockSignals(False)
        # Select the first row by default to immediately show a preview.
        if custom:
            self._preset_list.setCurrentRow(0)
        else:
            self._update_preview(None)
            self._update_action_buttons(False)

    def _update_preview(self, name: str | None) -> None:
        t = self._current_type()
        if not name:
            self._preview_label.clear()
            return
        try:
            preset = t.load_fn(name)
            pm = t.preview_fn(preset, _PREVIEW_W, _PREVIEW_H)
            if pm is not None and not pm.isNull():
                self._preview_label.setPixmap(pm)
                return
        except Exception:
            pass
        self._preview_label.setText("(preview unavailable)")

    def _update_action_buttons(self, has_selection: bool) -> None:
        self._btn_rename.setEnabled(has_selection)
        self._btn_duplicate.setEnabled(has_selection)
        self._btn_delete.setEnabled(has_selection)
        self._btn_export_one.setEnabled(has_selection)

    # ---------------------------------------------------------------
    # Slots
    # ---------------------------------------------------------------

    def _on_type_changed(self, current, previous) -> None:
        self._reload_preset_list()

    def _on_preset_changed(self, current, previous) -> None:
        self._update_preview(current.text() if current is not None else None)
        self._update_action_buttons(current is not None)

    def _on_rename(self) -> None:
        name = self._current_preset_name()
        if name is None:
            return
        t = self._current_type()
        new_name, ok = QInputDialog.getText(
            self, "Rename Preset", "New name:", text=name,
        )
        new_name = new_name.strip() if ok else ""
        if not ok or not new_name or new_name == name:
            return
        if new_name in t.list_fn():
            QMessageBox.warning(
                self, "Rename Preset",
                f"A preset named '{new_name}' already exists.",
            )
            return
        try:
            preset = t.load_fn(name)
            preset.name = new_name
            t.save_fn(preset)
            t.delete_fn(name)
        except Exception as e:
            QMessageBox.critical(self, "Rename failed", str(e))
            return
        self._reload_preset_list()
        self._select_name(new_name)

    def _on_duplicate(self) -> None:
        name = self._current_preset_name()
        if name is None:
            return
        t = self._current_type()
        base = f"{name} (copy)"
        candidate = base
        existing = set(t.list_fn())
        i = 2
        while candidate in existing:
            candidate = f"{base} {i}"
            i += 1
        new_name, ok = QInputDialog.getText(
            self, "Duplicate Preset", "New name:", text=candidate,
        )
        new_name = new_name.strip() if ok else ""
        if not ok or not new_name:
            return
        if new_name in t.list_fn():
            QMessageBox.warning(
                self, "Duplicate Preset",
                f"A preset named '{new_name}' already exists.",
            )
            return
        try:
            preset = t.load_fn(name)
            try:
                preset = replace(preset, name=new_name)
            except TypeError:
                preset.name = new_name
            t.save_fn(preset)
        except Exception as e:
            QMessageBox.critical(self, "Duplicate failed", str(e))
            return
        self._reload_preset_list()
        self._select_name(new_name)

    def _on_delete(self) -> None:
        name = self._current_preset_name()
        if name is None:
            return
        t = self._current_type()
        ans = QMessageBox.question(
            self, "Delete Preset",
            f"Delete the {t.label} preset '{name}'?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            t.delete_fn(name)
        except Exception as e:
            QMessageBox.critical(self, "Delete failed", str(e))
            return
        self._reload_preset_list()

    def _on_import(self) -> None:
        t = self._current_type()
        path, _ = QFileDialog.getOpenFileName(
            self, f"Import {t.label} Preset",
            "", "Preset JSON (*.json);;All Files (*)",
        )
        if not path or not os.path.isfile(path):
            return
        # Validate the JSON is a dict with a name field.
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as e:
            QMessageBox.critical(
                self, "Import failed",
                f"Not a valid preset file:\n{e}",
            )
            return
        if not isinstance(data, dict):
            QMessageBox.critical(
                self, "Import failed",
                "The file does not contain a preset object.",
            )
            return
        name = str(data.get("name", "")).strip() or os.path.splitext(
            os.path.basename(path),
        )[0]
        # Prevent overwriting a built-in preset by name.
        if t.is_builtin_fn(name):
            QMessageBox.warning(
                self, "Import",
                f"'{name}' is the name of a built-in preset and cannot be "
                "overwritten.  Rename the preset file or edit the "
                "'name' field inside it.",
            )
            return
        if name in t.list_fn():
            ans = QMessageBox.question(
                self, "Import",
                f"A preset named '{name}' already exists.\nOverwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        # Copy the file into the target preset dir.
        dst = os.path.join(t.dir_fn(), f"{_safe_filename(name)}.json")
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(path, dst)
            # Normalise the "name" field inside the JSON so the loader
            # matches the on-disk filename.
            data["name"] = name
            with open(dst, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
        except Exception as e:
            QMessageBox.critical(self, "Import failed", str(e))
            return
        self._reload_preset_list()
        self._select_name(name)

    def _on_export_selected(self) -> None:
        name = self._current_preset_name()
        if name is None:
            return
        t = self._current_type()
        dst, _ = QFileDialog.getSaveFileName(
            self, f"Export {t.label} Preset",
            f"{_safe_filename(name)}.json",
            "Preset JSON (*.json);;All Files (*)",
        )
        if not dst:
            return
        src = os.path.join(t.dir_fn(), f"{_safe_filename(name)}.json")
        if not os.path.isfile(src):
            # Fall back to writing via the manager API so the JSON on
            # disk is always canonical.
            try:
                preset = t.load_fn(name)
                data = preset.serialize() if hasattr(preset, "serialize") else {}
                with open(dst, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
            except Exception as e:
                QMessageBox.critical(self, "Export failed", str(e))
                return
        else:
            try:
                shutil.copyfile(src, dst)
            except Exception as e:
                QMessageBox.critical(self, "Export failed", str(e))
                return
        QMessageBox.information(
            self, "Export complete", f"Preset exported to:\n{dst}",
        )

    def _on_export_all(self) -> None:
        t = self._current_type()
        names = [
            n for n in t.list_fn() if not t.is_builtin_fn(n)
        ]
        if not names:
            QMessageBox.information(
                self, "Export All",
                f"No custom {t.label} presets to export.",
            )
            return
        dst, _ = QFileDialog.getSaveFileName(
            self, f"Export All Custom {t.label} Presets",
            f"{t.key}_presets.zip",
            "ZIP Archive (*.zip);;All Files (*)",
        )
        if not dst:
            return
        src_dir = t.dir_fn()
        written = 0
        try:
            with zipfile.ZipFile(
                dst, "w", compression=zipfile.ZIP_DEFLATED,
            ) as zf:
                for n in names:
                    fname = f"{_safe_filename(n)}.json"
                    src = os.path.join(src_dir, fname)
                    if os.path.isfile(src):
                        zf.write(src, arcname=fname)
                        written += 1
                    else:
                        # Serialize via manager API as fallback.
                        try:
                            preset = t.load_fn(n)
                            data = (
                                preset.serialize()
                                if hasattr(preset, "serialize") else {}
                            )
                            zf.writestr(
                                fname,
                                json.dumps(data, indent=2, ensure_ascii=False),
                            )
                            written += 1
                        except Exception:
                            pass
        except Exception as e:
            QMessageBox.critical(self, "Export All failed", str(e))
            return
        QMessageBox.information(
            self, "Export complete",
            f"Exported {written} {t.label} preset(s) to:\n{dst}",
        )

    # ---------------------------------------------------------------

    def _select_name(self, name: str) -> None:
        for i in range(self._preset_list.count()):
            if self._preset_list.item(i).text() == name:
                self._preset_list.setCurrentRow(i)
                return


def _safe_filename(name: str) -> str:
    """Strip path separators so the preset name can be used as a file
    name on all platforms."""
    out = (
        name.replace("/", "_")
        .replace("\\", "_")
        .replace(":", "_")
        .replace("*", "_")
        .replace("?", "_")
        .replace("\"", "_")
        .replace("<", "_")
        .replace(">", "_")
        .replace("|", "_")
    )
    return out.strip() or "preset"
