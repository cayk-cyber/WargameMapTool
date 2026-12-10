"""Pattern Manager dialog — import, rename, delete grayscale patterns
used by the Structure effect.

Deliberately simpler than the Texture Manager:
 - no Game taxonomy
 - no Category taxonomy
 - no per-pattern Edit dialog
Just: Import / Rename / Delete + a search filter + the usual thumbnail
grid + preview area.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.io.pattern_library import (
    LibraryPattern,
    PatternCatalog,
    delete_pattern,
    import_pattern,
    load_catalog,
    rename_pattern,
)

_THUMB_SIZE = 64
_GRID_COLS = 4


class PatternManagerDialog(QDialog):
    """Flat Pattern-library manager (no game / category / edit)."""

    catalog_changed = Signal()

    def __init__(self, parent=None, initial_pattern_id: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Pattern Manager")
        self.setMinimumSize(520, 500)

        self._catalog: PatternCatalog = load_catalog()
        self._selected_pattern: LibraryPattern | None = None
        self._initial_pattern_id: str | None = initial_pattern_id
        self._thumb_cache: dict[str, QPixmap] = {}
        self._pattern_buttons: dict[str, QToolButton] = {}
        self._last_grid_signature: tuple[str, ...] | None = None

        # Progressive thumbnail loader so large libraries don't freeze
        # the dialog open.
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(False)
        self._thumb_timer.setInterval(0)
        self._thumb_timer.timeout.connect(self._load_next_thumb_batch)
        self._thumb_pending: list[tuple[str, LibraryPattern]] = []

        self._build_ui()
        self._refresh()
        if self._initial_pattern_id:
            self._finish_preselection(self._initial_pattern_id)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # --- Action row ---
        action_layout = QHBoxLayout()

        import_btn = QPushButton("Import…")
        import_btn.clicked.connect(self._on_import)
        action_layout.addWidget(import_btn)

        self._rename_btn = QPushButton("Rename")
        self._rename_btn.setEnabled(False)
        self._rename_btn.clicked.connect(self._on_rename)
        action_layout.addWidget(self._rename_btn)

        self._delete_btn = QPushButton("Delete")
        self._delete_btn.setEnabled(False)
        self._delete_btn.clicked.connect(self._on_delete)
        action_layout.addWidget(self._delete_btn)

        action_layout.addStretch()
        layout.addLayout(action_layout)

        # --- Filter row (Search only) ---
        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("Search:"))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Filter by name…")
        self._search_edit.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(self._search_edit, stretch=1)
        layout.addLayout(filter_layout)

        # --- Thumbnail grid ---
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setMinimumHeight(200)
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(6)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._grid_container)
        layout.addWidget(self._scroll, stretch=1)

        # --- Preview ---
        preview_group = QGroupBox("Preview")
        preview_layout = QVBoxLayout(preview_group)

        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_label.setMinimumSize(200, 200)
        self._preview_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding,
        )
        self._preview_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._preview_label.setToolTip(
            "Double-click to view the pattern at full size",
        )
        self._preview_label.mouseDoubleClickEvent = self._on_preview_double_clicked
        preview_layout.addWidget(self._preview_label)

        self._info_label = QLabel("No pattern selected")
        self._info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(self._info_label)

        layout.addWidget(preview_group)

        # --- Close button ---
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------
    # Refresh / grid rebuild
    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        self._catalog = load_catalog()
        self._rebuild_grid()
        self._update_preview()

    def _filtered_patterns(self) -> list[LibraryPattern]:
        search = self._search_edit.text().strip().lower()
        result = []
        for p in self._catalog.patterns:
            if search and search not in p.display_name.lower():
                continue
            result.append(p)
        return result

    def _rebuild_grid(self) -> None:
        filtered = self._filtered_patterns()
        signature = tuple(p.id for p in filtered)
        if signature == self._last_grid_signature:
            self._update_selection_highlight()
            return

        self._thumb_timer.stop()
        self._thumb_pending = []

        for btn in self._pattern_buttons.values():
            self._grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._pattern_buttons.clear()

        for i, pat in enumerate(filtered):
            btn = self._make_empty_thumb_button(pat)
            row = i // _GRID_COLS
            col = i % _GRID_COLS
            self._grid_layout.addWidget(btn, row, col)
            self._pattern_buttons[pat.id] = btn
            self._thumb_pending.append((pat.id, pat))

        self._last_grid_signature = signature
        self._update_selection_highlight()
        if self._thumb_pending:
            self._thumb_timer.start()

    def _load_next_thumb_batch(self) -> None:
        batch = self._thumb_pending[:20]
        del self._thumb_pending[:20]
        for pid, pat in batch:
            btn = self._pattern_buttons.get(pid)
            if btn is None:
                continue
            pm = self._get_thumbnail(pat)
            if pm:
                btn.setIcon(QIcon(pm))
                btn.setIconSize(QSize(_THUMB_SIZE, _THUMB_SIZE))
        if not self._thumb_pending:
            self._thumb_timer.stop()

    def _make_empty_thumb_button(self, pat: LibraryPattern) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(_THUMB_SIZE + 16, _THUMB_SIZE + 30)
        btn.setToolTip(
            f"{pat.display_name}\n(Double-click for full preview)"
        )
        btn.setText(pat.display_name[:10])
        btn.setStyleSheet("QToolButton { padding: 2px; }")
        btn.clicked.connect(
            lambda checked=False, p=pat: self._on_pattern_clicked(p)
        )
        from app.panels.tool_options.helpers import install_texture_doubleclick
        install_texture_doubleclick(
            btn,
            lambda p=pat: p.file_path(),
            lambda p=pat: p.display_name,
        )
        return btn

    def _get_thumbnail(self, pat: LibraryPattern) -> QPixmap | None:
        if pat.id in self._thumb_cache:
            return self._thumb_cache[pat.id]
        if not pat.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pm = load_thumb(pat.file_path(), _THUMB_SIZE)
        if pm is None:
            return None
        self._thumb_cache[pat.id] = pm
        return pm

    def _finish_preselection(self, pattern_id: str) -> None:
        pat = next(
            (p for p in self._catalog.patterns if p.id == pattern_id),
            None,
        )
        if pat is None:
            return
        self._on_pattern_clicked(pat)
        btn = self._pattern_buttons.get(pat.id)
        if btn is not None:
            try:
                self._scroll.ensureWidgetVisible(btn, 40, 40)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Selection + preview
    # ------------------------------------------------------------------

    def _on_pattern_clicked(self, pat: LibraryPattern) -> None:
        self._selected_pattern = pat
        self._update_selection_highlight()
        self._update_preview()
        self._rename_btn.setEnabled(True)
        self._delete_btn.setEnabled(not pat.builtin)

    def _update_selection_highlight(self) -> None:
        for pid, btn in self._pattern_buttons.items():
            if self._selected_pattern and pid == self._selected_pattern.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; "
                    "border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 2px; }")

    def _update_preview(self) -> None:
        pat = self._selected_pattern
        if pat is None or not pat.exists():
            self._preview_label.clear()
            self._info_label.setText("No pattern selected")
            return
        image = QImage(pat.file_path())
        if image.isNull():
            self._preview_label.clear()
            self._info_label.setText("Cannot load image")
            return
        scaled = image.scaled(
            200, 200,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._preview_label.setPixmap(QPixmap.fromImage(scaled))
        kind = "built-in" if pat.builtin else "user"
        self._info_label.setText(
            f"{pat.display_name}  |  {kind}  |  "
            f"{image.width()}x{image.height()} px"
        )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_filter_changed(self) -> None:
        self._rebuild_grid()

    def _on_preview_double_clicked(self, _event) -> None:
        pat = self._selected_pattern
        if pat is None or not pat.exists():
            return
        from app.panels.tool_options.helpers import TextureFullViewDialog
        dlg = TextureFullViewDialog(
            pat.file_path(),
            title=pat.display_name,
            parent=self,
        )
        dlg.exec()

    def _on_import(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import Patterns", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp);;All Files (*)",
        )
        if not paths:
            return
        for src in paths:
            base = os.path.splitext(os.path.basename(src))[0]
            try:
                new_pat = import_pattern(src, base)
            except OSError as exc:
                QMessageBox.warning(
                    self, "Import failed", f"{os.path.basename(src)}:\n{exc}"
                )
                continue
            self._selected_pattern = new_pat
        self._refresh()
        self.catalog_changed.emit()

    def _on_rename(self) -> None:
        pat = self._selected_pattern
        if pat is None:
            return
        new_name, ok = QInputDialog.getText(
            self, "Rename Pattern",
            "New name:", text=pat.display_name,
        )
        if not ok or not new_name.strip():
            return
        rename_pattern(pat.id, new_name.strip())
        self._refresh()
        self.catalog_changed.emit()

    def _on_delete(self) -> None:
        pat = self._selected_pattern
        if pat is None or pat.builtin:
            return
        if QMessageBox.question(
            self, "Delete Pattern",
            f"Delete pattern '{pat.display_name}'?\n"
            "This removes the file from disk. Any layer that still "
            "references it will lose its Structure pattern.",
        ) != QMessageBox.StandardButton.Yes:
            return
        delete_pattern(pat.id)
        self._selected_pattern = None
        self._refresh()
        self.catalog_changed.emit()
