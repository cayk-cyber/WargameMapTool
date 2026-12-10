"""Blueprint tool options builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.panels.tool_options.helpers import update_color_btn
from app.tools.blueprint_tool import BlueprintTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class BlueprintOptions:
    """Builds and manages the Blueprint tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._tool: BlueprintTool | None = None

    def create(self, tool: BlueprintTool) -> QWidget:
        self._tool = tool
        tool._mode_changed_cb = self._on_mode_changed_externally

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        hex_btn = QPushButton("Hex")
        hex_btn.setCheckable(True)
        hex_btn.setToolTip("Click a hex to toggle a colour mark on it")
        free_btn = QPushButton("Freeform")
        free_btn.setCheckable(True)
        free_btn.setToolTip("Freehand-draw a path on the map")
        text_btn = QPushButton("Text")
        text_btn.setCheckable(True)
        text_btn.setToolTip("Click to place a text label")
        sel_btn = QPushButton("Select")
        sel_btn.setCheckable(True)
        sel_btn.setToolTip("Select / move / delete existing paths and texts (V to toggle)")

        self._btn_hex = hex_btn
        self._btn_free = free_btn
        self._btn_text = text_btn
        self._btn_select = sel_btn

        self._mode_group = QButtonGroup(widget)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(hex_btn, 0)
        self._mode_group.addButton(free_btn, 1)
        self._mode_group.addButton(text_btn, 2)
        self._mode_group.addButton(sel_btn, 3)
        self._mode_group.idToggled.connect(self._on_mode_toggled)
        self._set_mode_buttons_from_tool()

        mg = QGridLayout()
        mg.setSpacing(4)
        mg.addWidget(hex_btn, 0, 0)
        mg.addWidget(free_btn, 0, 1)
        mg.addWidget(text_btn, 1, 0)
        mg.addWidget(sel_btn, 1, 1)
        mode_gl.addLayout(mg)
        layout.addWidget(mode_group)

        # ===== Fill group =====
        color_group = QGroupBox("Fill")
        cg = QVBoxLayout(color_group)
        cg.setContentsMargins(6, 4, 6, 4)
        cg.setSpacing(4)
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._color_btn = QPushButton()
        self._color_btn.setFixedSize(60, 25)
        self._color_btn.setToolTip("Click to pick the active colour for the Blueprint layer")
        update_color_btn(self._color_btn, QColor(tool.current_color))
        self._color_btn.clicked.connect(self._on_color_pick)
        color_row.addWidget(self._color_btn)
        color_row.addStretch()
        cg.addLayout(color_row)
        self._fill_group = color_group
        layout.addWidget(color_group)

        # ===== Freeform group =====
        free_group = QGroupBox("Freeform")
        fg = QVBoxLayout(free_group)
        fg.setContentsMargins(6, 4, 6, 4)
        fg.setSpacing(4)
        # Size slider + spin
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Size:"))
        self._size_slider = QSlider(Qt.Orientation.Horizontal)
        self._size_slider.setRange(1, 80)
        self._size_slider.setValue(int(round(tool.path_width)))
        self._size_slider.setToolTip("Stroke width for new paths (world pixels)")
        self._size_slider.valueChanged.connect(self._on_size_slider)
        size_row.addWidget(self._size_slider, stretch=1)
        self._size_spin = QDoubleSpinBox()
        self._size_spin.setRange(0.5, 100.0)
        self._size_spin.setSingleStep(0.5)
        self._size_spin.setDecimals(1)
        self._size_spin.setValue(tool.path_width)
        self._size_spin.setFixedWidth(70)
        self._size_spin.valueChanged.connect(self._on_size_spin)
        size_row.addWidget(self._size_spin)
        fg.addLayout(size_row)
        # Smoothness slider
        sm_row = QHBoxLayout()
        sm_row.addWidget(QLabel("Smoothness:"))
        self._smooth_slider = QSlider(Qt.Orientation.Horizontal)
        self._smooth_slider.setRange(0, 100)
        self._smooth_slider.setValue(int(round(tool.path_smoothness * 100)))
        self._smooth_slider.setToolTip(
            "Douglas-Peucker simplification of the drawn stroke. "
            "0 = keep every sample, 1 = heavy smoothing."
        )
        self._smooth_slider.valueChanged.connect(self._on_smooth_slider)
        sm_row.addWidget(self._smooth_slider, stretch=1)
        self._smooth_label = QLabel(f"{int(round(tool.path_smoothness * 100))}%")
        self._smooth_label.setFixedWidth(40)
        sm_row.addWidget(self._smooth_label)
        fg.addLayout(sm_row)
        self._freeform_group = free_group
        layout.addWidget(free_group)

        # ===== Text group =====
        text_group = QGroupBox("Text")
        tg = QVBoxLayout(text_group)
        tg.setContentsMargins(6, 4, 6, 4)
        tg.setSpacing(4)
        # Content
        content_row = QHBoxLayout()
        content_row.addWidget(QLabel("Content:"))
        self._text_content_edit = QLineEdit()
        self._text_content_edit.setText(tool.pending_text)
        self._text_content_edit.setPlaceholderText("Text to place on click…")
        self._text_content_edit.setToolTip(
            "Text content placed on the next left-click in Text mode"
        )
        self._text_content_edit.textChanged.connect(self._on_text_content_changed)
        content_row.addWidget(self._text_content_edit, stretch=1)
        tg.addLayout(content_row)
        # Open-content-on-placement checkbox — mirrors the Text layer's
        # equivalent.  When on, every Text-mode click pops a tiny input
        # dialog so the user can type content directly without round-
        # tripping through the Tool Options field.
        self._text_open_on_place_cb = QCheckBox("Open Content on Placement")
        self._text_open_on_place_cb.setToolTip(
            "When enabled, a small dialog opens on every placement so you "
            "can type the text content directly.  The dialog's input field "
            "is auto-focused — just start typing and press Enter to confirm."
        )
        self._text_open_on_place_cb.setChecked(
            bool(getattr(tool, "open_content_on_placement", False))
        )
        self._text_open_on_place_cb.toggled.connect(
            self._on_text_open_on_place_toggled,
        )
        tg.addWidget(self._text_open_on_place_cb)
        # Size
        ts_row = QHBoxLayout()
        ts_row.addWidget(QLabel("Size:"))
        self._text_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_size_slider.setRange(6, 200)
        self._text_size_slider.setValue(int(round(tool.text_size)))
        self._text_size_slider.setToolTip("Font size in points for new texts")
        self._text_size_slider.valueChanged.connect(self._on_text_size_slider)
        ts_row.addWidget(self._text_size_slider, stretch=1)
        self._text_size_spin = QDoubleSpinBox()
        self._text_size_spin.setRange(1.0, 400.0)
        self._text_size_spin.setSingleStep(1.0)
        self._text_size_spin.setDecimals(1)
        self._text_size_spin.setSuffix(" pt")
        self._text_size_spin.setValue(tool.text_size)
        self._text_size_spin.setFixedWidth(80)
        self._text_size_spin.valueChanged.connect(self._on_text_size_spin)
        ts_row.addWidget(self._text_size_spin)
        tg.addLayout(ts_row)
        self._text_group = text_group
        layout.addWidget(text_group)

        self._update_group_visibility()

        layout.addStretch()
        return widget

    def close_sidebar(self) -> None:
        """Blueprint has no sidebar — no-op to satisfy the dispatch interface."""
        return

    def refresh_ui_from_tool(self) -> None:
        if self._tool is None:
            return
        self._set_mode_buttons_from_tool()
        self._update_group_visibility()
        update_color_btn(self._color_btn, QColor(self._tool.current_color))
        self._size_slider.blockSignals(True)
        self._size_slider.setValue(int(round(self._tool.path_width)))
        self._size_slider.blockSignals(False)
        self._size_spin.blockSignals(True)
        self._size_spin.setValue(self._tool.path_width)
        self._size_spin.blockSignals(False)
        self._smooth_slider.blockSignals(True)
        self._smooth_slider.setValue(int(round(self._tool.path_smoothness * 100)))
        self._smooth_slider.blockSignals(False)
        self._smooth_label.setText(f"{int(round(self._tool.path_smoothness * 100))}%")
        self._text_size_slider.blockSignals(True)
        self._text_size_slider.setValue(int(round(self._tool.text_size)))
        self._text_size_slider.blockSignals(False)
        self._text_size_spin.blockSignals(True)
        self._text_size_spin.setValue(self._tool.text_size)
        self._text_size_spin.blockSignals(False)
        self._text_content_edit.blockSignals(True)
        self._text_content_edit.setText(self._tool.pending_text)
        self._text_content_edit.blockSignals(False)
        self._text_open_on_place_cb.blockSignals(True)
        self._text_open_on_place_cb.setChecked(
            bool(getattr(self._tool, "open_content_on_placement", False))
        )
        self._text_open_on_place_cb.blockSignals(False)

    # ---- mode wiring ----

    _MODE_FOR_ID = {0: "hex", 1: "freeform", 2: "text", 3: "select"}
    _ID_FOR_MODE = {"hex": 0, "freeform": 1, "text": 2, "select": 3}

    def _set_mode_buttons_from_tool(self) -> None:
        if self._tool is None:
            return
        wanted = self._ID_FOR_MODE.get(self._tool.mode, 0)
        btn = self._mode_group.button(wanted)
        if btn is not None and not btn.isChecked():
            self._mode_group.blockSignals(True)
            btn.setChecked(True)
            self._mode_group.blockSignals(False)

    def _on_mode_toggled(self, mode_id: int, checked: bool) -> None:
        if not checked or self._tool is None:
            return
        new_mode = self._MODE_FOR_ID.get(mode_id, "hex")
        if new_mode != self._tool.mode:
            if new_mode != "select":
                self._tool._pre_select_mode = new_mode
            self._tool.mode = new_mode
            self.dock._tool_manager.notify_cursor_changed()
        self._update_group_visibility()

    def _on_mode_changed_externally(self) -> None:
        """Called when the tool flipped its own mode (e.g. via `V` hotkey)."""
        self._set_mode_buttons_from_tool()
        self._update_group_visibility()
        self.dock._tool_manager.notify_cursor_changed()

    def _update_group_visibility(self) -> None:
        """Show only the groups relevant to the current mode.
        Hex       -> Fill only.
        Freeform  -> Fill + Freeform.
        Text      -> Fill + Text.
        Select    -> Fill + Freeform + Text (so the user can tweak defaults).
        """
        if self._tool is None:
            return
        mode = self._tool.mode
        self._fill_group.setVisible(True)
        self._freeform_group.setVisible(mode in ("freeform", "select"))
        self._text_group.setVisible(mode in ("text", "select"))

    # ---- color ----

    def _on_color_pick(self) -> None:
        if self._tool is None:
            return
        # Seed the dialog with the selected object's colour when in
        # Select mode — makes "tweak the colour of the thing I just
        # clicked on" a single interaction.
        sel = self._current_selection()
        seed_color = (
            QColor(sel.color) if sel is not None
            else QColor(self._tool.current_color)
        )
        dlg = QColorDialog(seed_color, self.dock.window())
        if dlg.exec() == QColorDialog.DialogCode.Accepted:
            c = dlg.currentColor()
            if c.isValid():
                self._tool.current_color = c.name()
                update_color_btn(self._color_btn, c)
                # Apply the colour to the currently-selected blueprint
                # object (path / text / marked-hex if any) — user
                # expectation: "I selected this, now change its colour".
                self._apply_color_to_selection(c.name())

    # ---- freeform sliders ----

    def _on_size_slider(self, val: int) -> None:
        if self._tool is None:
            return
        self._tool.path_width = float(val)
        self._size_spin.blockSignals(True)
        self._size_spin.setValue(float(val))
        self._size_spin.blockSignals(False)
        # In Select mode, also push the new width onto the selected path.
        self._apply_width_to_selection(float(val))

    def _on_size_spin(self, val: float) -> None:
        if self._tool is None:
            return
        self._tool.path_width = float(val)
        self._size_slider.blockSignals(True)
        self._size_slider.setValue(int(round(val)))
        self._size_slider.blockSignals(False)
        self._apply_width_to_selection(float(val))

    # ---- Select-mode "edit selected" helpers ----

    def _current_selection(self):
        """Return the currently-selected BlueprintPath / BlueprintText,
        or None if none selected or not in Select mode."""
        if self._tool is None or self._tool.mode != "select":
            return None
        sel = getattr(self._tool, "_selected_path", None)
        if sel is not None:
            return sel
        return getattr(self._tool, "_selected_text", None)

    def _apply_color_to_selection(self, color_hex: str) -> None:
        """When a path / text is selected in Select mode, push the new
        colour onto it as an undoable edit.  No-op otherwise."""
        sel = self._current_selection()
        if sel is None or self._tool is None:
            return
        from app.commands.blueprint_commands import (
            EditBlueprintPathCommand, EditBlueprintTextCommand,
        )
        layer = self._tool._get_active_layer()
        if layer is None:
            return
        if sel is self._tool._selected_path:
            self._tool._command_stack.execute(
                EditBlueprintPathCommand(layer, sel, color=color_hex),
            )
        else:
            self._tool._command_stack.execute(
                EditBlueprintTextCommand(layer, sel, color=color_hex),
            )

    def _apply_width_to_selection(self, width: float) -> None:
        """Push the width onto a selected path (texts have no width)."""
        if self._tool is None or self._tool.mode != "select":
            return
        sel = getattr(self._tool, "_selected_path", None)
        if sel is None:
            return
        from app.commands.blueprint_commands import EditBlueprintPathCommand
        layer = self._tool._get_active_layer()
        if layer is None:
            return
        self._tool._command_stack.execute(
            EditBlueprintPathCommand(layer, sel, width=float(width)),
        )

    def _on_smooth_slider(self, val: int) -> None:
        if self._tool is None:
            return
        self._tool.path_smoothness = val / 100.0
        self._smooth_label.setText(f"{val}%")

    # ---- text size ----

    def _on_text_size_slider(self, val: int) -> None:
        if self._tool is None:
            return
        self._tool.text_size = float(val)
        self._text_size_spin.blockSignals(True)
        self._text_size_spin.setValue(float(val))
        self._text_size_spin.blockSignals(False)

    def _on_text_size_spin(self, val: float) -> None:
        if self._tool is None:
            return
        self._tool.text_size = float(val)
        self._text_size_slider.blockSignals(True)
        self._text_size_slider.setValue(int(round(val)))
        self._text_size_slider.blockSignals(False)

    def _on_text_content_changed(self, txt: str) -> None:
        if self._tool is None:
            return
        self._tool.pending_text = txt

    def _on_text_open_on_place_toggled(self, checked: bool) -> None:
        """Toggle the per-placement input-dialog prompt."""
        if self._tool is None:
            return
        self._tool.open_content_on_placement = bool(checked)
