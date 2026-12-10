"""Terrain Overview dialog: pick hexes on the map, arrange them in a grid,
add labels + descriptions, export as PNG or PDF."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QMarginsF, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QPageLayout, QPageSize, QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from app.hex.hex_grid_config import MM_TO_PX
from app.hex.hex_math import (
    Hex, HEX_DIRECTIONS, axial_to_offset, hex_neighbor,
)
from app.io.hex_render import render_hex_group
from app.models.project import Project


# Page formats in mm (width, height) for portrait orientation
_PAGE_FORMATS_MM: dict[str, tuple[float, float]] = {
    "Native":    (0.0, 0.0),   # placeholder — special-cased
    "A4":        (210.0, 297.0),
    "A3":        (297.0, 420.0),
    "US Letter": (215.9, 279.4),
    "US Legal":  (215.9, 355.6),
}


@dataclass
class OverviewSlot:
    hexes: list[Hex] = field(default_factory=list)
    label: str = ""
    description: str = ""


def _hexes_adjacent(a: Hex, b: Hex) -> bool:
    return any(hex_neighbor(a, d) == b for d in range(6))


class _StopPickingBar(QFrame):
    """Floating banner shown over the canvas while picking is active."""

    def __init__(self, on_stop, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame { background-color: rgba(40, 40, 40, 235); "
            "border-radius: 10px; border: 1px solid #888; } "
            "QLabel { color: #eee; background: transparent; border: none; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 14)
        layout.setSpacing(6)

        title = QLabel("Picking hexes for Terrain Overview")
        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSize(11)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        hint = QLabel(
            "Left-click a hex to add it. Right-click a selected hex to remove."
        )
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)

        self._stop_btn = QPushButton("Stop Picking")
        self._stop_btn.setStyleSheet(
            "QPushButton { background-color: #d63b3b; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #e85454; }"
        )
        self._stop_btn.clicked.connect(on_stop)
        layout.addWidget(self._stop_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.adjustSize()


class TerrainOverviewDialog(QDialog):
    """Non-modal dialog for building & exporting a terrain overview sheet."""

    # Signals used by main window to wire canvas selection mode.
    request_selection_mode = Signal(bool)  # True = start picking, False = stop

    def __init__(self, project: Project, canvas, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Terrain Overview")
        self.setModal(False)
        self.resize(1100, 680)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self._project = project
        self._canvas = canvas
        self._slots: list[OverviewSlot] = []
        self._picking: bool = False
        # Cached thumbnail images per slot signature
        self._thumb_cache: dict[tuple, QImage] = {}
        # Floating "Stop Picking" bar shown while dialog is hidden
        self._stop_bar: _StopPickingBar | None = None

        self._build_ui()
        self._load_from_project()

        # Wire canvas signal (uses the same instance as the main window's canvas)
        self._canvas.overview_hex_clicked.connect(self._on_canvas_hex_clicked)
        # Watch main window resize/move so the floating bar stays anchored
        self._canvas.window().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt override)
        if obj is self._canvas.window() and event.type() in (
            QEvent.Type.Resize, QEvent.Type.Move,
        ):
            if self._stop_bar is not None and self._stop_bar.isVisible():
                self._reposition_stop_bar()
        return super().eventFilter(obj, event)

    # -- UI -----------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # Two-column layout:
        #   LEFT  — big Pick button on top, then Layout + Page Format
        #           groups beneath (static editor controls).
        #   RIGHT — Slots list + Selected Slot editor + slot action
        #           buttons + Preview + export buttons.
        two_col = QHBoxLayout()
        two_col.setSpacing(10)

        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        right_col = QVBoxLayout()
        right_col.setSpacing(6)

        # ---------- LEFT COLUMN ----------
        # Big "Pick Hexes on Map" button at the top of the left column.
        self._pick_btn = QPushButton("Pick Hexes on Map")
        self._pick_btn.setCheckable(True)
        self._pick_btn.setMinimumHeight(60)
        _pick_font = QFont()
        _pick_font.setPointSize(14)
        _pick_font.setBold(True)
        self._pick_btn.setFont(_pick_font)
        self._pick_btn.toggled.connect(self._on_pick_toggled)
        left_col.addWidget(self._pick_btn)

        self._hint_label = QLabel(
            "Left-click a hex to add it as a new slot. Right-click a "
            "selected hex to remove. Press Escape to stop picking."
        )
        self._hint_label.setStyleSheet("color: #666;")
        self._hint_label.setWordWrap(True)
        left_col.addWidget(self._hint_label)

        # Layout options
        opts_box = QGroupBox("Layout")
        opts_form = QFormLayout(opts_box)
        self._columns_spin = QSpinBox()
        self._columns_spin.setRange(1, 10)
        self._columns_spin.setValue(3)
        self._columns_spin.valueChanged.connect(self._refresh_preview)
        self._columns_spin.valueChanged.connect(lambda _v: self._save_to_project())
        opts_form.addRow("Columns:", self._columns_spin)

        self._thumb_scale_spin = QDoubleSpinBox()
        self._thumb_scale_spin.setRange(0.1, 4.0)
        self._thumb_scale_spin.setSingleStep(0.1)
        self._thumb_scale_spin.setValue(1.0)
        self._thumb_scale_spin.setSuffix("×")
        self._thumb_scale_spin.setToolTip(
            "Hex render size. 1.0× = original map resolution."
        )
        self._thumb_scale_spin.valueChanged.connect(self._on_scale_changed)
        opts_form.addRow("Hex size:", self._thumb_scale_spin)

        self._show_labels_cb = QCheckBox("Show slot labels")
        self._show_labels_cb.setChecked(True)
        self._show_labels_cb.toggled.connect(self._refresh_preview)
        self._show_labels_cb.toggled.connect(lambda _v: self._save_to_project())
        opts_form.addRow(self._show_labels_cb)

        self._show_desc_cb = QCheckBox("Show descriptions")
        self._show_desc_cb.setChecked(True)
        self._show_desc_cb.toggled.connect(self._refresh_preview)
        self._show_desc_cb.toggled.connect(lambda _v: self._save_to_project())
        opts_form.addRow(self._show_desc_cb)

        self._show_slot_num_cb = QCheckBox("Show slot numbers")
        self._show_slot_num_cb.setChecked(False)
        self._show_slot_num_cb.toggled.connect(self._refresh_preview)
        self._show_slot_num_cb.toggled.connect(lambda _v: self._save_to_project())
        opts_form.addRow(self._show_slot_num_cb)

        left_col.addWidget(opts_box)

        # Page format options
        page_box = QGroupBox("Page Format")
        page_form = QFormLayout(page_box)
        self._page_format_combo = QComboBox()
        for name in _PAGE_FORMATS_MM.keys():
            self._page_format_combo.addItem(name, name)
        self._page_format_combo.setCurrentText("A4")
        self._page_format_combo.currentIndexChanged.connect(self._on_page_settings_changed)
        page_form.addRow("Format:", self._page_format_combo)

        self._orientation_combo = QComboBox()
        self._orientation_combo.addItem("Portrait", "portrait")
        self._orientation_combo.addItem("Landscape", "landscape")
        self._orientation_combo.currentIndexChanged.connect(self._on_page_settings_changed)
        page_form.addRow("Orientation:", self._orientation_combo)

        self._margin_spin = QDoubleSpinBox()
        self._margin_spin.setRange(0.0, 40.0)
        self._margin_spin.setSingleStep(1.0)
        self._margin_spin.setValue(10.0)
        self._margin_spin.setSuffix(" mm")
        self._margin_spin.valueChanged.connect(self._on_page_settings_changed)
        page_form.addRow("Margin:", self._margin_spin)

        self._page_info_label = QLabel()
        self._page_info_label.setStyleSheet("color: #666; font-size: 11px;")
        page_form.addRow(self._page_info_label)

        left_col.addWidget(page_box)
        left_col.addStretch(1)

        # Delete Everything sits at the bottom of the left column so the
        # destructive action is visually separated from the per-slot
        # editor on the right.  Asks for confirmation.
        self._delete_all_btn = QPushButton("Delete Everything…")
        self._delete_all_btn.setToolTip(
            "Wipe EVERY slot and reset all overview settings.  Asks for "
            "confirmation first.  Cannot be undone."
        )
        self._delete_all_btn.setStyleSheet(
            "QPushButton { background-color: #d63b3b; color: white; "
            "font-weight: bold; padding: 6px 14px; border-radius: 4px; "
            "border: none; } "
            "QPushButton:hover { background-color: #e85454; }"
        )
        self._delete_all_btn.clicked.connect(self._on_delete_everything)
        left_col.addWidget(self._delete_all_btn)

        # ---------- RIGHT COLUMN ----------
        # Splitter: slot editor | preview
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # -- Slot editor (left) --
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        left_layout.addWidget(QLabel("Slots (in order):"))
        self._slot_list = QListWidget()
        self._slot_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._slot_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._slot_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._slot_list.setToolTip("Drag rows to reorder.")
        self._slot_list.currentRowChanged.connect(self._on_current_slot_changed)
        self._slot_list.model().rowsMoved.connect(self._on_rows_moved)
        left_layout.addWidget(self._slot_list, 1)

        # Slot editor fields
        editor_box = QGroupBox("Selected Slot")
        editor_form = QFormLayout(editor_box)
        self._slot_hexes_label = QLabel("—")
        editor_form.addRow("Hexes:", self._slot_hexes_label)

        self._slot_label_edit = QLineEdit()
        self._slot_label_edit.textChanged.connect(self._on_label_edited)
        editor_form.addRow("Label:", self._slot_label_edit)

        self._slot_desc_edit = QTextEdit()
        self._slot_desc_edit.setPlaceholderText("Description…")
        self._slot_desc_edit.setFixedHeight(80)
        self._slot_desc_edit.textChanged.connect(self._on_desc_edited)
        editor_form.addRow("Description:", self._slot_desc_edit)
        left_layout.addWidget(editor_box)

        # Slot buttons
        btn_row1 = QHBoxLayout()
        self._pair_btn = QPushButton("Pair with Next")
        self._pair_btn.setToolTip(
            "Combine this slot with the next slot (must be a single hex "
            "adjacent to a single hex)."
        )
        self._pair_btn.clicked.connect(self._on_pair_with_next)
        btn_row1.addWidget(self._pair_btn)

        self._split_btn = QPushButton("Split")
        self._split_btn.setToolTip("Split a paired slot back into two slots.")
        self._split_btn.clicked.connect(self._on_split)
        btn_row1.addWidget(self._split_btn)
        left_layout.addLayout(btn_row1)

        btn_row2 = QHBoxLayout()
        self._up_btn = QPushButton("Move Up")
        self._up_btn.clicked.connect(lambda: self._move_slot(-1))
        btn_row2.addWidget(self._up_btn)
        self._down_btn = QPushButton("Move Down")
        self._down_btn.clicked.connect(lambda: self._move_slot(+1))
        btn_row2.addWidget(self._down_btn)
        self._remove_btn = QPushButton("Remove")
        self._remove_btn.clicked.connect(self._on_remove_slot)
        btn_row2.addWidget(self._remove_btn)
        left_layout.addLayout(btn_row2)

        splitter.addWidget(left)

        # -- Preview (right) --
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("Preview:"))
        self._preview_scroll = QScrollArea()
        self._preview_scroll.setWidgetResizable(False)
        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._preview_label.setStyleSheet("background: white;")
        self._preview_scroll.setWidget(self._preview_label)
        right_layout.addWidget(self._preview_scroll, 1)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([340, 640])
        right_col.addWidget(splitter, 1)

        # Bottom row: Export buttons + Close, right-aligned.
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self._export_png_btn = QPushButton("Export PNG…")
        self._export_png_btn.clicked.connect(self._on_export_png)
        bottom.addWidget(self._export_png_btn)
        self._export_pdf_btn = QPushButton("Export PDF…")
        self._export_pdf_btn.clicked.connect(self._on_export_pdf)
        bottom.addWidget(self._export_pdf_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        bottom.addWidget(close_btn)
        right_col.addLayout(bottom)

        # Wire the two columns into the dialog root.  Stretch ratio 1:2
        # (left = static controls, right = slot editor + preview).  We
        # wrap each column in a QWidget so the stretch factors apply at
        # the parent QHBoxLayout level AND we can cap the left column's
        # maximum width so the splitter in the right column keeps the
        # bulk of the horizontal space.
        left_wrap = QWidget()
        left_wrap.setLayout(left_col)
        left_wrap.setMaximumWidth(340)
        right_wrap = QWidget()
        right_wrap.setLayout(right_col)
        two_col.addWidget(left_wrap, 1)
        two_col.addWidget(right_wrap, 2)
        root.addLayout(two_col, 1)

        self._update_button_states()
        self._update_page_info()
        self._refresh_preview()

    # -- Project persistence -----------------------------------------------

    def _load_from_project(self) -> None:
        """Load slots + settings from project.overview_data (if any)."""
        data = self._project.overview_data or {}
        slots_data = data.get("slots", [])
        loaded: list[OverviewSlot] = []
        for s in slots_data:
            if not isinstance(s, dict):
                continue
            hexes = [Hex(int(q), int(r)) for q, r in s.get("hexes", [])]
            if not hexes:
                continue
            loaded.append(OverviewSlot(
                hexes=hexes,
                label=str(s.get("label", "")),
                description=str(s.get("description", "")),
            ))
        self._slots = loaded

        settings = data.get("settings", {})
        if settings:
            self._columns_spin.blockSignals(True)
            self._thumb_scale_spin.blockSignals(True)
            self._show_labels_cb.blockSignals(True)
            self._show_desc_cb.blockSignals(True)
            self._show_slot_num_cb.blockSignals(True)
            self._page_format_combo.blockSignals(True)
            self._orientation_combo.blockSignals(True)
            self._margin_spin.blockSignals(True)
            try:
                self._columns_spin.setValue(int(settings.get("columns", 3)))
                self._thumb_scale_spin.setValue(float(settings.get("hex_scale", 1.0)))
                self._show_labels_cb.setChecked(bool(settings.get("show_labels", True)))
                self._show_desc_cb.setChecked(bool(settings.get("show_desc", True)))
                self._show_slot_num_cb.setChecked(bool(settings.get("show_slot_num", False)))
                pf = settings.get("page_format", "A4")
                idx = self._page_format_combo.findData(pf)
                if idx >= 0:
                    self._page_format_combo.setCurrentIndex(idx)
                ori = settings.get("orientation", "portrait")
                idx = self._orientation_combo.findData(ori)
                if idx >= 0:
                    self._orientation_combo.setCurrentIndex(idx)
                self._margin_spin.setValue(float(settings.get("margin_mm", 10.0)))
            finally:
                self._columns_spin.blockSignals(False)
                self._thumb_scale_spin.blockSignals(False)
                self._show_labels_cb.blockSignals(False)
                self._show_desc_cb.blockSignals(False)
                self._show_slot_num_cb.blockSignals(False)
                self._page_format_combo.blockSignals(False)
                self._orientation_combo.blockSignals(False)
                self._margin_spin.blockSignals(False)

        self._refresh_slot_list()
        # Immediately render the preview using the loaded slots so the
        # user sees their previous content the moment the dialog opens,
        # not only after clicking a slot or changing a setting.
        self._refresh_preview()

    def _save_to_project(self) -> None:
        """Serialize slots + settings into project.overview_data and mark dirty."""
        self._project.overview_data = {
            "slots": [
                {
                    "hexes": [[h.q, h.r] for h in s.hexes],
                    "label": s.label,
                    "description": s.description,
                }
                for s in self._slots
            ],
            "settings": {
                "columns": int(self._columns_spin.value()),
                "hex_scale": float(self._thumb_scale_spin.value()),
                "show_labels": self._show_labels_cb.isChecked(),
                "show_desc": self._show_desc_cb.isChecked(),
                "show_slot_num": self._show_slot_num_cb.isChecked(),
                "page_format": self._page_format_combo.currentData(),
                "orientation": self._orientation_combo.currentData(),
                "margin_mm": float(self._margin_spin.value()),
            },
        }
        self._project.dirty = True

    def _on_page_settings_changed(self, *_args) -> None:
        self._update_page_info()
        self._save_to_project()

    def _update_page_info(self) -> None:
        pf = self._page_format_combo.currentData()
        if pf == "Native":
            self._page_info_label.setText(
                "Native: exported as a single image / one PDF page sized to fit content."
            )
            return
        w_mm, h_mm = _PAGE_FORMATS_MM[pf]
        if self._orientation_combo.currentData() == "landscape":
            w_mm, h_mm = h_mm, w_mm
        margin = self._margin_spin.value()
        usable_w = w_mm - margin * 2
        usable_h = h_mm - margin * 2
        self._page_info_label.setText(
            f"{pf} {w_mm:.0f} × {h_mm:.0f} mm  →  usable {usable_w:.0f} × {usable_h:.0f} mm. "
            f"Content spanning multiple pages is split at row boundaries."
        )

    # -- Selection mode -----------------------------------------------------

    def _on_pick_toggled(self, checked: bool) -> None:
        self._picking = checked
        self._canvas.set_overview_mode(checked)
        self._canvas.set_overview_slots(
            [s.hexes for s in self._slots] if checked else []
        )
        self._pick_btn.setText("Stop Picking" if checked else "Pick Hexes on Map")
        if checked:
            self._show_stop_bar()
            self.hide()
        else:
            self._hide_stop_bar()
            # Restore dialog visibility (unless the dialog itself is being closed)
            if not self.isHidden() or self.isVisible():
                pass
            self.show()
            self.raise_()
            self.activateWindow()
            # Update preview since selections may have changed while dialog was hidden
            self._refresh_slot_list()
            self._refresh_preview()

    def _show_stop_bar(self) -> None:
        """Create and position the floating 'Stop Picking' bar over the canvas."""
        if self._stop_bar is None:
            # Parent to the top-level window so it floats above everything
            top = self._canvas.window()
            self._stop_bar = _StopPickingBar(
                on_stop=lambda: self._pick_btn.setChecked(False), parent=top,
            )
        self._reposition_stop_bar()
        self._stop_bar.show()
        self._stop_bar.raise_()

    def _hide_stop_bar(self) -> None:
        if self._stop_bar is not None:
            self._stop_bar.hide()

    def _reposition_stop_bar(self) -> None:
        """Center the stop bar horizontally near the top of the canvas."""
        if self._stop_bar is None:
            return
        canvas = self._canvas
        top_left_global = canvas.mapToGlobal(canvas.rect().topLeft())
        parent = self._stop_bar.parentWidget()
        if parent is None:
            return
        anchor = parent.mapFromGlobal(top_left_global)
        bar_size = self._stop_bar.sizeHint()
        x = anchor.x() + (canvas.width() - bar_size.width()) // 2
        y = anchor.y() + 18
        self._stop_bar.setGeometry(x, y, bar_size.width(), bar_size.height())

    def _on_canvas_hex_clicked(self, hex_coord, button_int, modifiers_int) -> None:
        if not self._picking:
            return
        right = button_int == int(Qt.MouseButton.RightButton.value)

        if right:
            # Remove any slot containing this hex
            for i, s in enumerate(self._slots):
                if hex_coord in s.hexes:
                    del self._slots[i]
                    self._refresh_slot_list()
                    self._sync_canvas_selection()
                    self._refresh_preview()
                    return
            return

        # Left click: if hex already in some slot, do nothing
        for s in self._slots:
            if hex_coord in s.hexes:
                return
        self._slots.append(OverviewSlot(hexes=[hex_coord]))
        self._refresh_slot_list()
        self._slot_list.setCurrentRow(len(self._slots) - 1)
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _sync_canvas_selection(self) -> None:
        if self._picking:
            self._canvas.set_overview_slots([s.hexes for s in self._slots])

    # -- Slot list ----------------------------------------------------------

    def _hex_label(self, h: Hex) -> str:
        cfg = self._project.grid_config
        col, row = axial_to_offset(h, cfg.first_row_offset, cfg.orientation)
        return cfg.format_coordinate(col, row)

    def _slot_summary(self, s: OverviewSlot) -> str:
        hex_str = " + ".join(self._hex_label(h) for h in s.hexes)
        title = s.label.strip()
        if title:
            return f"{hex_str}  —  {title}"
        return hex_str

    def _refresh_slot_list(self) -> None:
        current = self._slot_list.currentRow()
        self._slot_list.blockSignals(True)
        self._slot_list.clear()
        for i, s in enumerate(self._slots):
            item = QListWidgetItem(f"{i + 1}.  {self._slot_summary(s)}")
            self._slot_list.addItem(item)
        if 0 <= current < len(self._slots):
            self._slot_list.setCurrentRow(current)
        self._slot_list.blockSignals(False)
        self._update_button_states()
        self._load_current_slot_editor()

    def _current_slot(self) -> OverviewSlot | None:
        idx = self._slot_list.currentRow()
        if 0 <= idx < len(self._slots):
            return self._slots[idx]
        return None

    def _on_current_slot_changed(self, _row: int) -> None:
        self._load_current_slot_editor()
        self._update_button_states()
        self._refresh_preview()

    def _load_current_slot_editor(self) -> None:
        s = self._current_slot()
        self._slot_label_edit.blockSignals(True)
        self._slot_desc_edit.blockSignals(True)
        if s is None:
            self._slot_hexes_label.setText("—")
            self._slot_label_edit.setText("")
            self._slot_desc_edit.setPlainText("")
            self._slot_label_edit.setEnabled(False)
            self._slot_desc_edit.setEnabled(False)
        else:
            self._slot_hexes_label.setText(
                ", ".join(self._hex_label(h) for h in s.hexes)
            )
            self._slot_label_edit.setText(s.label)
            self._slot_desc_edit.setPlainText(s.description)
            self._slot_label_edit.setEnabled(True)
            self._slot_desc_edit.setEnabled(True)
        self._slot_label_edit.blockSignals(False)
        self._slot_desc_edit.blockSignals(False)

    def _on_label_edited(self, text: str) -> None:
        s = self._current_slot()
        if s is None:
            return
        s.label = text
        idx = self._slot_list.currentRow()
        self._slot_list.blockSignals(True)
        self._slot_list.item(idx).setText(f"{idx + 1}.  {self._slot_summary(s)}")
        self._slot_list.blockSignals(False)
        self._refresh_preview()
        self._save_to_project()

    def _on_desc_edited(self) -> None:
        s = self._current_slot()
        if s is None:
            return
        s.description = self._slot_desc_edit.toPlainText()
        self._refresh_preview()
        self._save_to_project()

    def _update_button_states(self) -> None:
        idx = self._slot_list.currentRow()
        has_sel = 0 <= idx < len(self._slots)
        self._remove_btn.setEnabled(has_sel)
        self._up_btn.setEnabled(has_sel and idx > 0)
        self._down_btn.setEnabled(has_sel and idx < len(self._slots) - 1)

        # Pair: current is single-hex, next exists, next is single-hex, adjacent
        can_pair = False
        if has_sel and idx + 1 < len(self._slots):
            a = self._slots[idx]
            b = self._slots[idx + 1]
            if len(a.hexes) == 1 and len(b.hexes) == 1:
                can_pair = _hexes_adjacent(a.hexes[0], b.hexes[0])
        self._pair_btn.setEnabled(can_pair)

        # Split: current has 2 hexes
        self._split_btn.setEnabled(has_sel and len(self._slots[idx].hexes) == 2)

    def _on_pair_with_next(self) -> None:
        idx = self._slot_list.currentRow()
        if idx < 0 or idx + 1 >= len(self._slots):
            return
        a = self._slots[idx]
        b = self._slots[idx + 1]
        if len(a.hexes) != 1 or len(b.hexes) != 1:
            return
        if not _hexes_adjacent(a.hexes[0], b.hexes[0]):
            return
        # Merge b into a; keep a's label/description
        a.hexes.append(b.hexes[0])
        del self._slots[idx + 1]
        self._refresh_slot_list()
        self._slot_list.setCurrentRow(idx)
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _on_split(self) -> None:
        idx = self._slot_list.currentRow()
        if idx < 0:
            return
        s = self._slots[idx]
        if len(s.hexes) != 2:
            return
        h1, h2 = s.hexes[0], s.hexes[1]
        s.hexes = [h1]
        new_slot = OverviewSlot(hexes=[h2])
        self._slots.insert(idx + 1, new_slot)
        self._refresh_slot_list()
        self._slot_list.setCurrentRow(idx)
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _on_rows_moved(self, _parent, src_start, src_end, _dest_parent, dest_row) -> None:
        """Handle drag-and-drop reordering: sync self._slots to the new list order."""
        # QListWidget InternalMove already reordered the list widget items; we
        # need to mirror the move on our data model.  The signal fires per range;
        # for a single-selection move src_start == src_end.
        src = src_start
        dst = dest_row
        # Qt's dest_row is the insertion index *before* removal, so adjust:
        if dst > src:
            dst -= 1
        if src == dst or not (0 <= src < len(self._slots)):
            return
        slot = self._slots.pop(src)
        dst = max(0, min(len(self._slots), dst))
        self._slots.insert(dst, slot)
        # Rebuild list so item text (numbering) is fresh; keep selection on moved slot.
        self._refresh_slot_list()
        self._slot_list.setCurrentRow(dst)
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _move_slot(self, delta: int) -> None:
        idx = self._slot_list.currentRow()
        new_idx = idx + delta
        if idx < 0 or not (0 <= new_idx < len(self._slots)):
            return
        self._slots[idx], self._slots[new_idx] = self._slots[new_idx], self._slots[idx]
        self._refresh_slot_list()
        self._slot_list.setCurrentRow(new_idx)
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _on_remove_slot(self) -> None:
        idx = self._slot_list.currentRow()
        if idx < 0:
            return
        del self._slots[idx]
        self._refresh_slot_list()
        if self._slots:
            self._slot_list.setCurrentRow(min(idx, len(self._slots) - 1))
        self._sync_canvas_selection()
        self._refresh_preview()
        self._save_to_project()

    def _on_delete_everything(self) -> None:
        """Wipe EVERY slot (including their labels / descriptions) and
        clear the project's stored overview_data.  Confirmation dialog
        first — the operation is not undoable."""
        if not self._slots and not self._project.overview_data:
            QMessageBox.information(
                self, "Delete Everything",
                "The Terrain Overview is already empty.",
            )
            return
        ans = QMessageBox.warning(
            self, "Delete Everything",
            "This will wipe EVERY overview slot (including all labels "
            "and descriptions) and reset the stored overview settings.\n\n"
            "This cannot be undone.  Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._slots = []
        self._thumb_cache.clear()
        # Clear the canvas selection + re-render the empty overview.
        self._sync_canvas_selection()
        self._refresh_slot_list()
        self._refresh_preview()
        # Also wipe the persisted blob so the dialog opens empty next time.
        self._project.overview_data = None
        self._project.dirty = True

    # -- Preview / composition ---------------------------------------------

    def _on_scale_changed(self, _value: float) -> None:
        self._thumb_cache.clear()
        self._refresh_preview()
        self._save_to_project()

    def _thumb_for_slot(self, slot: OverviewSlot, scale: float) -> QImage | None:
        key = (tuple((h.q, h.r) for h in slot.hexes), round(scale, 3))
        if key in self._thumb_cache:
            return self._thumb_cache[key]
        img = render_hex_group(
            self._project, slot.hexes, scale=scale, transparent_bg=True,
            show_border_outline=True,
        )
        if img is not None:
            self._thumb_cache[key] = img
        return img

    def _compose_sheet(
        self, scale: float, highlight_index: int = -1,
        return_row_ys: bool = False,
    ) -> QImage | tuple[QImage, list[int]]:
        """Compose the overview sheet as a QImage.

        Layout: `columns` slots per row, each slot renders its hex image
        followed by (optional) label + description text below.
        Cells are the same width per column.

        Args:
            highlight_index: If >= 0, draw a colored border around that slot's
                             cell (used for preview to show the selected slot).
                             Pass -1 to disable (e.g. on export).
        """
        columns = max(1, int(self._columns_spin.value()))
        show_labels = self._show_labels_cb.isChecked()
        show_desc = self._show_desc_cb.isChecked()
        show_slot_num = self._show_slot_num_cb.isChecked()

        margin = int(20 * scale)
        cell_pad = int(14 * scale)
        text_gap = int(6 * scale)

        # Render every slot to compute per-cell size.
        thumbs: list[QImage | None] = [self._thumb_for_slot(s, scale) for s in self._slots]

        # Font metrics
        label_font = QFont()
        label_font.setBold(True)
        label_font.setPixelSize(max(11, int(15 * scale)))
        desc_font = QFont()
        desc_font.setPixelSize(max(10, int(12 * scale)))
        num_font = QFont()
        num_font.setBold(True)
        num_font.setPixelSize(max(10, int(13 * scale)))
        label_fm = QFontMetrics(label_font)
        desc_fm = QFontMetrics(desc_font)
        num_fm = QFontMetrics(num_font)

        # Cell size = max thumb size in each column, plus max text height per row
        max_thumb_w = max(
            (t.width() if t is not None else 1 for t in thumbs), default=1
        )
        max_thumb_h = max(
            (t.height() if t is not None else 1 for t in thumbs), default=1
        )

        # Row-wise text heights (based on description word-wrap width).
        # For simplicity, all cells use the same width.
        cell_w = max_thumb_w + cell_pad * 2

        # Compute wrapped description height per slot
        text_widths = cell_w - cell_pad * 2
        text_heights: list[int] = []
        for s in self._slots:
            th = 0
            if show_slot_num:
                th += num_fm.height() + text_gap
            if show_labels and s.label.strip():
                th += label_fm.height() + text_gap
            if show_desc and s.description.strip():
                # Wrap description
                lines = self._wrap_text(s.description, desc_fm, text_widths)
                th += desc_fm.height() * len(lines)
            text_heights.append(th)

        # Row = every `columns` slots. Row height = max thumb + max text within row.
        rows: list[tuple[int, int]] = []  # (row_thumb_h, row_text_h)
        for r_start in range(0, len(self._slots), columns):
            row_slots = self._slots[r_start:r_start + columns]
            row_thumbs = thumbs[r_start:r_start + columns]
            row_text_h = max(text_heights[r_start:r_start + columns], default=0)
            row_thumb_h = max(
                (t.height() if t is not None else 1 for t in row_thumbs),
                default=1,
            )
            rows.append((row_thumb_h, row_text_h))

        # Total sheet size
        total_w = margin * 2 + cell_w * columns
        total_h = margin * 2
        for row_thumb_h, row_text_h in rows:
            total_h += row_thumb_h + text_gap + row_text_h + cell_pad * 2

        if not self._slots:
            total_w = 400
            total_h = 200

        image = QImage(total_w, total_h, QImage.Format.Format_ARGB32)
        image.fill(QColor(255, 255, 255))

        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if not self._slots:
            painter.setPen(QColor(140, 140, 140))
            f = QFont()
            f.setPixelSize(18)
            painter.setFont(f)
            painter.drawText(
                image.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "No hexes selected.\nClick “Pick Hexes on Map” and choose some.",
            )
            painter.end()
            if return_row_ys:
                return image, [0, total_h]
            return image

        # Draw slots
        row_ys: list[int] = [margin]  # first row band top; row bands split rows
        y = margin
        idx = 0
        for row_idx, (row_thumb_h, row_text_h) in enumerate(rows):
            x = margin
            for c in range(columns):
                if idx >= len(self._slots):
                    break
                s = self._slots[idx]
                t = thumbs[idx]

                cell_h = row_thumb_h + text_gap + row_text_h + cell_pad * 2
                cell_x = x
                cell_y = y - cell_pad
                # Solid white cell background (guarantees clean white around
                # the hex regardless of the sheet background).
                painter.fillRect(cell_x, cell_y, cell_w, cell_h, QColor(255, 255, 255))

                # Highlight border for the currently-selected slot
                if idx == highlight_index:
                    hl_pen_w = max(2, int(3 * scale))
                    from PySide6.QtGui import QPen
                    painter.save()
                    painter.setPen(QPen(QColor(30, 130, 220), hl_pen_w))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    inset = hl_pen_w // 2
                    painter.drawRect(
                        cell_x + inset, cell_y + inset,
                        cell_w - hl_pen_w, cell_h - hl_pen_w,
                    )
                    painter.restore()

                # Thumb: centered horizontally, top-aligned within row_thumb_h
                if t is not None:
                    tx = x + (cell_w - t.width()) // 2
                    ty = y + (row_thumb_h - t.height()) // 2
                    painter.drawImage(tx, ty, t)

                # Text below thumb
                ty = y + row_thumb_h + text_gap
                if show_slot_num:
                    painter.setFont(num_font)
                    painter.setPen(QColor(100, 100, 100))
                    painter.drawText(
                        x + cell_pad, ty + num_fm.ascent(),
                        f"#{idx + 1}",
                    )
                    ty += num_fm.height() + text_gap
                if show_labels and s.label.strip():
                    painter.setFont(label_font)
                    painter.setPen(QColor(0, 0, 0))
                    painter.drawText(
                        x + cell_pad, ty + label_fm.ascent(),
                        s.label.strip(),
                    )
                    ty += label_fm.height() + text_gap
                if show_desc and s.description.strip():
                    painter.setFont(desc_font)
                    painter.setPen(QColor(50, 50, 50))
                    lines = self._wrap_text(s.description, desc_fm, text_widths)
                    for line in lines:
                        painter.drawText(x + cell_pad, ty + desc_fm.ascent(), line)
                        ty += desc_fm.height()

                x += cell_w
                idx += 1
            y += row_thumb_h + text_gap + row_text_h + cell_pad * 2
            row_ys.append(y)  # boundary between this row and the next

        painter.end()
        if return_row_ys:
            return image, row_ys
        return image

    # -- Page-format composition -------------------------------------------

    def _check_page_overflow(self, scale: float) -> str | None:
        """Return a warning message if sheet content is wider than the page, else None."""
        page_format = self._page_format_combo.currentData() or "Native"
        if page_format == "Native":
            return None
        result = self._compose_sheet(scale, highlight_index=-1, return_row_ys=False)
        img = result if isinstance(result, QImage) else result[0]
        w_mm, h_mm = _PAGE_FORMATS_MM[page_format]
        if self._orientation_combo.currentData() == "landscape":
            w_mm, h_mm = h_mm, w_mm
        page_w_px = int(round(w_mm * MM_TO_PX))
        margin_px = int(round(self._margin_spin.value() * MM_TO_PX))
        usable_w = page_w_px - margin_px * 2
        if img.width() > usable_w:
            overflow_mm = (img.width() - usable_w) / MM_TO_PX
            return (
                f"Sheet content ({img.width() / MM_TO_PX:.0f} mm wide) exceeds "
                f"the usable page width ({usable_w / MM_TO_PX:.0f} mm) by "
                f"{overflow_mm:.0f} mm. Content on the right will be clipped.\n\n"
                f"To fit within the page, reduce the Hex size, lower Columns, "
                f"or switch to Landscape / a larger page format."
            )
        return None

    def _compose_pages(self, scale: float) -> list[QImage]:
        """Compose the overview as one or more page-sized QImages.

        Native format => single image = the full sheet (no page splitting).
        A4/Letter etc. => one QImage per page, scaled to fit page width,
        with row-boundary splitting when content exceeds usable page height.
        """
        page_format = self._page_format_combo.currentData() or "Native"
        result = self._compose_sheet(scale, highlight_index=-1, return_row_ys=True)
        full_image, row_ys = result

        if page_format == "Native" or len(row_ys) < 2:
            return [full_image]

        w_mm, h_mm = _PAGE_FORMATS_MM[page_format]
        if self._orientation_combo.currentData() == "landscape":
            w_mm, h_mm = h_mm, w_mm

        page_w_px = int(round(w_mm * MM_TO_PX))
        page_h_px = int(round(h_mm * MM_TO_PX))
        margin_px = int(round(self._margin_spin.value() * MM_TO_PX))
        usable_w = max(1, page_w_px - margin_px * 2)
        usable_h = max(1, page_h_px - margin_px * 2)

        # Always render at 1:1 world→mm scale so hexes have their true physical
        # size (a hex_size of 1.0× produces hexes at the map's real mm size).
        # If content is wider than the page, it is clipped horizontally — the
        # user is expected to lower hex_size or increase page margin.
        fit_scale = 1.0

        pages: list[QImage] = []
        n_rows = len(row_ys) - 1
        row_idx = 0
        while row_idx < n_rows:
            start_y = row_ys[row_idx]
            end_idx = row_idx
            used = 0
            while end_idx < n_rows:
                row_h = row_ys[end_idx + 1] - row_ys[end_idx]
                if (used + row_h) * fit_scale > usable_h and end_idx > row_idx:
                    break
                used += row_h
                end_idx += 1
            end_y = row_ys[end_idx]

            chunk = full_image.copy(
                0, start_y, full_image.width(), end_y - start_y,
            )
            target_w = int(chunk.width() * fit_scale)
            target_h = int(chunk.height() * fit_scale)

            page = QImage(page_w_px, page_h_px, QImage.Format.Format_ARGB32)
            page.fill(QColor(255, 255, 255))
            p = QPainter(page)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawImage(
                QRectF(margin_px, margin_px, target_w, target_h),
                chunk,
                QRectF(0, 0, chunk.width(), chunk.height()),
            )
            # Small page number footer (bottom-right, inside margin)
            if len(pages) >= 0:  # always draw; final count added after loop
                pass
            p.end()
            pages.append(page)
            row_idx = end_idx

        # Add page-of-N footer
        total = len(pages)
        for i, page in enumerate(pages, start=1):
            p = QPainter(page)
            p.setPen(QColor(140, 140, 140))
            f = QFont()
            f.setPixelSize(max(10, int(11 * MM_TO_PX * 0.4)))
            p.setFont(f)
            footer = f"Page {i} / {total}"
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(footer)
            p.drawText(
                page.width() - margin_px - tw,
                page.height() - margin_px // 2,
                footer,
            )
            p.end()
        return pages

    @staticmethod
    def _wrap_text(text: str, fm: QFontMetrics, max_width: int) -> list[str]:
        """Simple greedy word-wrap. Newlines in source are respected."""
        result: list[str] = []
        for paragraph in text.splitlines() or [""]:
            words = paragraph.split()
            if not words:
                result.append("")
                continue
            line = ""
            for w in words:
                cand = w if not line else line + " " + w
                if fm.horizontalAdvance(cand) <= max_width:
                    line = cand
                else:
                    if line:
                        result.append(line)
                    line = w
            if line:
                result.append(line)
        return result

    def _refresh_preview(self) -> None:
        # Preview scale: fixed to 0.4× thumb scale, but capped so image fits.
        preview_scale = max(0.15, min(0.6, self._thumb_scale_spin.value() * 0.5))
        image = self._compose_sheet(
            preview_scale, highlight_index=self._slot_list.currentRow(),
        )
        pm = QPixmap.fromImage(image)
        self._preview_label.setPixmap(pm)
        self._preview_label.resize(pm.size())

    # -- Export -------------------------------------------------------------

    def _on_export_png(self) -> None:
        if not self._slots:
            QMessageBox.information(self, "Export", "No slots to export.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Terrain Overview", "terrain_overview.png",
            "PNG Images (*.png)",
        )
        if not path:
            return
        scale = float(self._thumb_scale_spin.value())
        warning = self._check_page_overflow(scale)
        if warning:
            reply = QMessageBox.warning(
                self, "Page Overflow", warning + "\n\nExport anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        pages = self._compose_pages(scale)

        import os
        saved: list[str] = []
        if len(pages) == 1:
            if pages[0].save(path):
                saved.append(path)
        else:
            base, ext = os.path.splitext(path)
            if not ext:
                ext = ".png"
            n_digits = max(2, len(str(len(pages))))
            for i, page in enumerate(pages, start=1):
                page_path = f"{base}_page{i:0{n_digits}d}{ext}"
                if page.save(page_path):
                    saved.append(page_path)

        if not saved:
            QMessageBox.warning(self, "Export", "Failed to save PNG.")
            return
        summary = "\n".join(saved)
        QMessageBox.information(
            self, "Export",
            f"Saved {len(saved)} PNG page(s):\n\n{summary}",
        )

    def _on_export_pdf(self) -> None:
        if not self._slots:
            QMessageBox.information(self, "Export", "No slots to export.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Terrain Overview", "terrain_overview.pdf",
            "PDF Files (*.pdf)",
        )
        if not path:
            return

        from PySide6.QtGui import QPdfWriter

        scale = float(self._thumb_scale_spin.value())
        warning = self._check_page_overflow(scale)
        if warning:
            reply = QMessageBox.warning(
                self, "Page Overflow", warning + "\n\nExport anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        pages = self._compose_pages(scale)
        if not pages:
            QMessageBox.warning(self, "Export", "No pages to export.")
            return

        # First page determines PDF page size (all subsequent pages share it).
        first = pages[0]
        mm_per_px = 1.0 / MM_TO_PX
        w_mm = first.width() * mm_per_px
        h_mm = first.height() * mm_per_px

        writer = QPdfWriter(path)
        writer.setPageLayout(QPageLayout(
            QPageSize(QSizeF(w_mm, h_mm), QPageSize.Unit.Millimeter),
            QPageLayout.Orientation.Portrait,
            QMarginsF(0, 0, 0, 0),
        ))
        resolution = writer.resolution()
        pdf_scale = resolution / 96.0

        painter = QPainter(writer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        try:
            for i, page_img in enumerate(pages):
                if i > 0:
                    writer.newPage()
                painter.resetTransform()
                painter.scale(pdf_scale, pdf_scale)
                painter.drawImage(0, 0, page_img)
        finally:
            painter.end()
        QMessageBox.information(
            self, "Export",
            f"Saved PDF with {len(pages)} page(s):\n{path}",
        )

    # -- Close --------------------------------------------------------------

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.key() == Qt.Key.Key_Escape and self._picking:
            self._pick_btn.setChecked(False)
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        # Ensure canvas returns to normal mode
        if self._picking:
            self._pick_btn.setChecked(False)
        self._hide_stop_bar()
        if self._stop_bar is not None:
            self._stop_bar.deleteLater()
            self._stop_bar = None
        try:
            self._canvas.overview_hex_clicked.disconnect(self._on_canvas_hex_clicked)
        except (RuntimeError, TypeError):
            pass
        try:
            self._canvas.window().removeEventFilter(self)
        except RuntimeError:
            pass
        self._canvas.set_overview_mode(False)
        self._canvas.set_overview_slots([])
        super().closeEvent(event)
