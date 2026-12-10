"""Border tool options builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.commands.border_commands import EditBorderCommand, EditBorderLayerEffectsCommand
from app.layers.border_layer import BorderLayer
from app.io.border_preset_manager import (
    BorderPreset,
    delete_border_preset,
    is_builtin_border_preset,
    list_border_presets,
    load_border_preset,
    save_border_preset,
)
from app.io.palette_manager import (
    ColorPalette,
    ensure_default_palette,
    list_palettes,
    load_palette,
)
from app.panels.tool_options.helpers import (
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.panels.tool_options.sidebar_widgets import (
    BorderPresetSidebar,
    render_border_preview,
)
from app.tools.border_tool import BorderTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel

_PALETTE_GRID_COLS = 4

_LINE_TYPES = ["Solid", "Dotted", "Dashed", "Dash-Dot", "Hatch"]
_LINE_TYPE_MAP = {
    "Solid": "solid", "Dotted": "dotted", "Dashed": "dashed",
    "Dash-Dot": "dash_dot", "Hatch": "hatch",
}
_LINE_TYPE_REVERSE = {
    "solid": "Solid", "dotted": "Dotted", "dashed": "Dashed",
    "dash_dot": "Dash-Dot", "hatch": "Hatch",
}

_CAP_TYPES = ["Flat", "Round", "Square"]
_CAP_MAP = {"Flat": "flat", "Round": "round", "Square": "square"}
_CAP_REVERSE = {"flat": "Flat", "round": "Round", "square": "Square"}


class BorderOptions:
    """Builds and manages the border tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._border_tool: BorderTool | None = None
        self._bsp_preset_sidebar: BorderPresetSidebar | None = None

    def create(self, tool: BorderTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._border_tool = tool
        tool.on_selection_changed = self._on_selection_changed

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        place_btn = QPushButton("Place")
        place_btn.setCheckable(True)
        place_btn.setChecked(tool.mode != "select")  # L07: init from tool state
        place_btn.setToolTip("Click hex edges to place border segments")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")
        select_btn.setToolTip("Click an existing border segment to select and edit it")

        self._bo_mode_group = QButtonGroup(widget)
        self._bo_mode_group.setExclusive(True)
        self._bo_mode_group.addButton(place_btn, 0)
        self._bo_mode_group.addButton(select_btn, 1)
        self._bo_mode_group.idToggled.connect(self._on_bo_mode_changed)

        # Fixed 2-column grid so buttons share the row 50/50 (and a
        # solo button in its own row keeps the same single-column
        # width).  Matches the Mode-group layout convention used in
        # Image / Fill / Hexside.
        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(place_btn, 0, 0)
        mode_grid.addWidget(select_btn, 0, 1)
        mode_gl.addLayout(mode_grid)
        layout.addWidget(mode_group)

        # ===== Presets group =====
        preset_group = QGroupBox("Presets")
        preset_gl = QVBoxLayout(preset_group)
        preset_gl.setContentsMargins(6, 4, 6, 4)
        preset_gl.setSpacing(4)

        # Preview label
        self._bsp_preview = QLabel()
        self._bsp_preview.setFixedHeight(40)
        self._bsp_preview.setScaledContents(False)
        from PySide6.QtWidgets import QSizePolicy
        self._bsp_preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed,
        )
        self._bsp_preview.setStyleSheet(
            "background-color: #d0d0d0; border: 1px solid #999; padding: 2px;"
        )
        self._bsp_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preset_gl.addWidget(self._bsp_preview)

        # Combo
        combo_layout = QHBoxLayout()
        self._bsp_combo = QComboBox()
        self._bsp_combo.setMinimumWidth(60)
        self._bsp_combo.setToolTip("Select a saved border preset")
        self._bsp_combo.currentTextChanged.connect(self._bsp_on_selected)
        combo_layout.addWidget(self._bsp_combo, stretch=1)
        preset_gl.addLayout(combo_layout)

        # Expand button
        self._bsp_expand_btn = QPushButton("Expand")
        self._bsp_expand_btn.setCheckable(True)
        self._bsp_expand_btn.setToolTip("Show all presets in expanded sidebar")
        self._bsp_expand_btn.clicked.connect(self._bsp_on_toggle_sidebar)
        preset_gl.addWidget(self._bsp_expand_btn)

        # Buttons
        btn_layout = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.setToolTip("Apply selected preset to current settings")
        load_btn.clicked.connect(self._bsp_on_load)
        btn_layout.addWidget(load_btn)

        save_btn = QPushButton("Save")
        save_btn.setToolTip("Save current settings as a new preset")
        save_btn.clicked.connect(self._bsp_on_save)
        btn_layout.addWidget(save_btn)

        del_btn = QPushButton("Delete")
        del_btn.setToolTip("Delete selected preset")
        del_btn.clicked.connect(self._bsp_on_delete)
        btn_layout.addWidget(del_btn)
        preset_gl.addLayout(btn_layout)

        layout.addWidget(preset_group)

        # Populate preset combo
        self._bsp_refresh_combo()
        self._bsp_update_preview()

        # ===== Color group (with palette) =====
        self._bo_selected_palette_idx = -1
        self._bo_current_palette: ColorPalette | None = None
        self._bo_palette_color_buttons: list[QPushButton] = []

        color_group = QGroupBox("Color")
        color_gl = QVBoxLayout(color_group)
        color_gl.setContentsMargins(6, 4, 6, 4)
        color_gl.setSpacing(4)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._bo_color_btn = QPushButton()
        self._bo_color_btn.setFixedSize(40, 25)
        self._bo_color_btn.setToolTip("Click to choose the border color")
        update_color_btn(self._bo_color_btn, QColor(tool.color))
        self._bo_color_btn.clicked.connect(self._on_bo_color_pick)
        color_row.addWidget(self._bo_color_btn)
        color_row.addStretch()
        color_gl.addLayout(color_row)

        # Palette section
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        color_gl.addWidget(separator)

        self._bo_palette_combo = QComboBox()
        self._bo_palette_combo.setToolTip("Select a color palette for the border swatch grid")
        color_gl.addLayout(make_palette_row(self._bo_palette_combo, self.dock))

        self._bo_color_grid_widget = QWidget()
        self._bo_color_grid_layout = QGridLayout(self._bo_color_grid_widget)
        self._bo_color_grid_layout.setSpacing(3)
        self._bo_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        color_gl.addWidget(self._bo_color_grid_widget)

        # Width / Opacity / Offset sliders live inside the Color group.
        width_row = QHBoxLayout()
        width_row.addWidget(QLabel("Width:"))
        self._bo_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_width_slider.setRange(1, 80)
        self._bo_width_slider.setValue(int(tool.width * 2))
        self._bo_width_slider.setToolTip("Border line width (0.5–40 world pixels)")
        self._bo_width_slider.valueChanged.connect(self._on_bo_width_slider)
        width_row.addWidget(self._bo_width_slider, stretch=1)
        self._bo_width_spin = QDoubleSpinBox()
        self._bo_width_spin.setRange(0.5, 40.0)
        self._bo_width_spin.setSingleStep(0.5)
        self._bo_width_spin.setValue(tool.width)
        self._bo_width_spin.setFixedWidth(65)
        self._bo_width_spin.setToolTip("Border line width (0.5–40 world pixels)")
        self._bo_width_spin.valueChanged.connect(self._on_bo_width_spin)
        width_row.addWidget(self._bo_width_spin)
        color_gl.addLayout(width_row)

        # Main line opacity (0..1). Independent of the outline opacity.
        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Opacity:"))
        self._bo_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_opacity_slider.setRange(0, 100)
        self._bo_opacity_slider.setValue(int(round(float(getattr(tool, "opacity", 1.0)) * 100)))
        self._bo_opacity_slider.setToolTip(
            "Main border line opacity (0–100 %). Independent of the outline opacity."
        )
        self._bo_opacity_slider.valueChanged.connect(self._on_bo_opacity_slider)
        op_row.addWidget(self._bo_opacity_slider, stretch=1)
        self._bo_opacity_spin = QSpinBox()
        self._bo_opacity_spin.setRange(0, 100)
        self._bo_opacity_spin.setSuffix("%")
        self._bo_opacity_spin.setValue(int(round(float(getattr(tool, "opacity", 1.0)) * 100)))
        self._bo_opacity_spin.setFixedWidth(65)
        self._bo_opacity_spin.setToolTip(
            "Main border line opacity (0–100 %). Independent of the outline opacity."
        )
        self._bo_opacity_spin.valueChanged.connect(self._on_bo_opacity_spin)
        op_row.addWidget(self._bo_opacity_spin)
        color_gl.addLayout(op_row)

        offset_row = QHBoxLayout()
        offset_row.addWidget(QLabel("Offset:"))
        self._bo_offset_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_offset_slider.setRange(0, 500)
        self._bo_offset_slider.setValue(int(tool.offset * 10))
        self._bo_offset_slider.setToolTip("Perpendicular offset of the border line from the hex edge (0–50)")
        self._bo_offset_slider.valueChanged.connect(self._on_bo_offset_slider)
        offset_row.addWidget(self._bo_offset_slider, stretch=1)
        self._bo_offset_spin = QDoubleSpinBox()
        self._bo_offset_spin.setRange(0.0, 50.0)
        self._bo_offset_spin.setSingleStep(0.5)
        self._bo_offset_spin.setValue(tool.offset)
        self._bo_offset_spin.setFixedWidth(65)
        self._bo_offset_spin.setToolTip("Perpendicular offset of the border line from the hex edge (0–50)")
        self._bo_offset_spin.valueChanged.connect(self._on_bo_offset_spin)
        offset_row.addWidget(self._bo_offset_spin)
        color_gl.addLayout(offset_row)

        layout.addWidget(color_group)

        # ===== Line Type group =====
        line_type_group = QGroupBox("Line Type")
        lt_gl = QVBoxLayout(line_type_group)
        lt_gl.setContentsMargins(6, 4, 6, 4)
        lt_gl.setSpacing(4)

        self._bo_line_type_combo = QComboBox()
        self._bo_line_type_combo.addItems(_LINE_TYPES)
        self._bo_line_type_combo.setToolTip(
            "Choose the border line style "
            "(Solid / Dotted / Dashed / Dash-Dot / Hatch)"
        )
        current_label = _LINE_TYPE_REVERSE.get(tool.line_type, "Solid")
        idx = self._bo_line_type_combo.findText(current_label)
        if idx >= 0:
            self._bo_line_type_combo.setCurrentIndex(idx)
        self._bo_line_type_combo.currentTextChanged.connect(self._on_bo_line_type_changed)
        lt_gl.addWidget(self._bo_line_type_combo)

        # Outer line-type container — groups ALL style-related rows so the
        # whole block can be hidden / shown together.  Element/Gap rows
        # live in an inner sub-container that is DISABLED for Solid
        # (nothing to configure), while Cap and Hatch sit directly on
        # the outer container so their own enable state is independent
        # of the Solid toggle.
        self._bo_lt_container = QWidget()
        lt_c_layout = QVBoxLayout(self._bo_lt_container)
        lt_c_layout.setContentsMargins(0, 0, 0, 0)

        # Inner: Element + Gap (Solid hides these)
        self._bo_elem_gap_container = QWidget()
        elem_gap_layout = QVBoxLayout(self._bo_elem_gap_container)
        elem_gap_layout.setContentsMargins(0, 0, 0, 0)

        es_row = QHBoxLayout()
        es_row.addWidget(QLabel("Element Size:"))
        self._bo_element_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_element_slider.setRange(1, 60)
        self._bo_element_slider.setValue(int(tool.element_size * 2))
        self._bo_element_slider.setToolTip("Length of each dash or dot element (0.5–30)")
        self._bo_element_slider.valueChanged.connect(self._on_bo_element_slider)
        es_row.addWidget(self._bo_element_slider, stretch=1)
        self._bo_element_spin = QDoubleSpinBox()
        self._bo_element_spin.setRange(0.5, 30.0)
        self._bo_element_spin.setSingleStep(0.5)
        self._bo_element_spin.setValue(tool.element_size)
        self._bo_element_spin.setFixedWidth(65)
        self._bo_element_spin.setToolTip("Length of each dash or dot element (0.5–30)")
        self._bo_element_spin.valueChanged.connect(self._on_bo_element_spin)
        es_row.addWidget(self._bo_element_spin)
        elem_gap_layout.addLayout(es_row)

        gs_row = QHBoxLayout()
        gs_row.addWidget(QLabel("Gap Size:"))
        self._bo_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_gap_slider.setRange(1, 60)
        self._bo_gap_slider.setValue(int(tool.gap_size * 2))
        self._bo_gap_slider.setToolTip("Space between dash / dot elements (0.5–30)")
        self._bo_gap_slider.valueChanged.connect(self._on_bo_gap_slider)
        gs_row.addWidget(self._bo_gap_slider, stretch=1)
        self._bo_gap_spin = QDoubleSpinBox()
        self._bo_gap_spin.setRange(0.5, 30.0)
        self._bo_gap_spin.setSingleStep(0.5)
        self._bo_gap_spin.setValue(tool.gap_size)
        self._bo_gap_spin.setFixedWidth(65)
        self._bo_gap_spin.setToolTip("Space between dash / dot elements (0.5–30)")
        self._bo_gap_spin.valueChanged.connect(self._on_bo_gap_spin)
        gs_row.addWidget(self._bo_gap_spin)
        elem_gap_layout.addLayout(gs_row)
        lt_c_layout.addWidget(self._bo_elem_gap_container)

        # Cap style — relevant for solid (end-caps of the whole stroke)
        # and dashed (end-caps of each dash segment).
        self._bo_cap_container = QWidget()
        cap_c_layout = QHBoxLayout(self._bo_cap_container)
        cap_c_layout.setContentsMargins(0, 0, 0, 0)
        cap_c_layout.addWidget(QLabel("Cap:"))
        self._bo_cap_combo = QComboBox()
        self._bo_cap_combo.addItems(_CAP_TYPES)
        self._bo_cap_combo.setCurrentText(
            _CAP_REVERSE.get(tool.dash_cap, "Round"),
        )
        self._bo_cap_combo.setToolTip("End-cap style for each dash segment (Flat / Round / Square)")
        self._bo_cap_combo.currentTextChanged.connect(self._on_bo_cap_changed)
        cap_c_layout.addWidget(self._bo_cap_combo)
        lt_c_layout.addWidget(self._bo_cap_container)
        self._bo_cap_container.setEnabled(tool.line_type in ("solid", "dashed", "dash_dot"))

        # Hatch rotation (only relevant for "hatch" line type)
        self._bo_hatch_container = QWidget()
        hatch_layout = QVBoxLayout(self._bo_hatch_container)
        hatch_layout.setContentsMargins(0, 0, 0, 0)
        hr_row = QHBoxLayout()
        hr_row.addWidget(QLabel("Hatch Rotation:"))
        self._bo_hatch_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_hatch_slider.setRange(-90, 90)
        self._bo_hatch_slider.setValue(int(round(tool.hatch_rotation)))
        self._bo_hatch_slider.setToolTip("Hatch line angle in world space (−90° … +90°)")
        self._bo_hatch_slider.valueChanged.connect(self._on_bo_hatch_slider)
        hr_row.addWidget(self._bo_hatch_slider, stretch=1)
        self._bo_hatch_spin = QDoubleSpinBox()
        self._bo_hatch_spin.setRange(-90.0, 90.0)
        self._bo_hatch_spin.setSingleStep(5.0)
        self._bo_hatch_spin.setDecimals(1)
        self._bo_hatch_spin.setSuffix("°")
        self._bo_hatch_spin.setValue(tool.hatch_rotation)
        self._bo_hatch_spin.setFixedWidth(65)
        self._bo_hatch_spin.setToolTip("Hatch line angle in world space (−90° … +90°)")
        self._bo_hatch_spin.valueChanged.connect(self._on_bo_hatch_spin)
        hr_row.addWidget(self._bo_hatch_spin)
        hatch_layout.addLayout(hr_row)
        lt_c_layout.addWidget(self._bo_hatch_container)
        self._bo_hatch_container.setVisible(tool.line_type == "hatch")

        self._bo_elem_gap_container.setEnabled(tool.line_type != "solid")

        # ----- Fixed count (optional, overrides gap_size) -----
        # Checkbox sits flush with the other checkboxes in this group
        # (same left indent, one widget per line).  Disabled while
        # line_type == "solid" (fixed-count is meaningless there).
        _initial_count = int(getattr(tool, "element_count", 0))
        self._bo_fixed_count_cb = QCheckBox("Fixed count")
        self._bo_fixed_count_cb.setToolTip(
            "Render a fixed number of evenly-distributed dots / dashes /"
            " hatches per stroke instead of using the Gap spacing.\n"
            "Not available for Solid line type."
        )
        self._bo_fixed_count_cb.setChecked(_initial_count > 0)
        self._bo_fixed_count_cb.setEnabled(tool.line_type != "solid")
        self._bo_fixed_count_cb.toggled.connect(self._on_bo_fixed_count_toggled)
        lt_c_layout.addWidget(self._bo_fixed_count_cb)

        # Count spin — indented row below the checkbox, same style as
        # other named parameters in this group.
        count_row = QHBoxLayout()
        count_row.addWidget(QLabel("Count:"))
        self._bo_count_spin = QSpinBox()
        self._bo_count_spin.setRange(1, 60)
        self._bo_count_spin.setValue(max(1, _initial_count))
        self._bo_count_spin.setFixedWidth(60)
        self._bo_count_spin.setToolTip("Number of elements (dots / dashes / hatches) per stroke")
        self._bo_count_spin.valueChanged.connect(self._on_bo_count_changed)
        self._bo_count_spin.setEnabled(
            tool.line_type != "solid" and self._bo_fixed_count_cb.isChecked(),
        )
        count_row.addWidget(self._bo_count_spin)
        count_row.addStretch()
        lt_c_layout.addLayout(count_row)

        self._bo_include_corners_cb = QCheckBox("Include hex corners")
        self._bo_include_corners_cb.setToolTip(
            "When Fixed count is on: ON places the first and last "
            "element exactly on the hex corners (adjacent borders share "
            "the corner element automatically).  OFF keeps the corners "
            "empty and spaces the elements fully INSIDE the stroke."
        )
        self._bo_include_corners_cb.setChecked(bool(getattr(tool, "include_corners", True)))
        self._bo_include_corners_cb.toggled.connect(self._on_bo_include_corners_toggled)
        self._bo_include_corners_cb.setEnabled(
            tool.line_type != "solid" and self._bo_fixed_count_cb.isChecked(),
        )
        lt_c_layout.addWidget(self._bo_include_corners_cb)

        lt_gl.addWidget(self._bo_lt_container)
        layout.addWidget(line_type_group)

        # ===== Outline group =====
        outline_group = QGroupBox("Outline")
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)
        outline_gl.setSpacing(4)

        self._bo_outline_cb = QCheckBox("Enable Outline")
        self._bo_outline_cb.setChecked(tool.outline)
        self._bo_outline_cb.setToolTip("Draw a contrasting outline around the border line")
        self._bo_outline_cb.toggled.connect(self._on_bo_outline_toggled)
        outline_gl.addWidget(self._bo_outline_cb)

        self._bo_ol_container = QWidget()
        ol_c_layout = QVBoxLayout(self._bo_ol_container)
        ol_c_layout.setContentsMargins(0, 0, 0, 0)

        ol_row = QHBoxLayout()
        ol_row.addWidget(QLabel("Color:"))
        self._bo_ol_color_btn = QPushButton()
        self._bo_ol_color_btn.setFixedSize(40, 25)
        self._bo_ol_color_btn.setToolTip("Click to choose the outline color")
        update_color_btn(self._bo_ol_color_btn, QColor(tool.outline_color))
        self._bo_ol_color_btn.clicked.connect(self._on_bo_outline_color_pick)
        ol_row.addWidget(self._bo_ol_color_btn)
        ol_row.addStretch()
        ol_c_layout.addLayout(ol_row)

        ol_w_row = QHBoxLayout()
        ol_w_row.addWidget(QLabel("Width:"))
        self._bo_ol_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_ol_width_slider.setRange(1, 40)
        self._bo_ol_width_slider.setValue(int(tool.outline_width * 2))
        self._bo_ol_width_slider.setToolTip("Width of the border outline (0.5–20 world pixels)")
        self._bo_ol_width_slider.valueChanged.connect(self._on_bo_ol_width_slider)
        ol_w_row.addWidget(self._bo_ol_width_slider, stretch=1)
        self._bo_ol_width_spin = QDoubleSpinBox()
        self._bo_ol_width_spin.setRange(0.5, 20.0)
        self._bo_ol_width_spin.setSingleStep(0.5)
        self._bo_ol_width_spin.setValue(tool.outline_width)
        self._bo_ol_width_spin.setFixedWidth(65)
        self._bo_ol_width_spin.setToolTip("Width of the border outline (0.5–20 world pixels)")
        self._bo_ol_width_spin.valueChanged.connect(self._on_bo_ol_width_spin)
        ol_w_row.addWidget(self._bo_ol_width_spin)
        ol_c_layout.addLayout(ol_w_row)

        ol_op_row = QHBoxLayout()
        ol_op_row.addWidget(QLabel("Opacity:"))
        self._bo_ol_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._bo_ol_opacity_slider.setRange(0, 100)
        self._bo_ol_opacity_slider.setValue(int(round(tool.outline_opacity * 100)))
        self._bo_ol_opacity_slider.setToolTip(
            "Outline opacity (0–100 %). Independent of the main border opacity."
        )
        self._bo_ol_opacity_slider.valueChanged.connect(self._on_bo_ol_opacity_slider)
        ol_op_row.addWidget(self._bo_ol_opacity_slider, stretch=1)
        self._bo_ol_opacity_spin = QSpinBox()
        self._bo_ol_opacity_spin.setRange(0, 100)
        self._bo_ol_opacity_spin.setSuffix("%")
        self._bo_ol_opacity_spin.setValue(int(round(tool.outline_opacity * 100)))
        self._bo_ol_opacity_spin.setFixedWidth(65)
        self._bo_ol_opacity_spin.setToolTip(
            "Outline opacity (0–100 %). Independent of the main border opacity."
        )
        self._bo_ol_opacity_spin.valueChanged.connect(self._on_bo_ol_opacity_spin)
        ol_op_row.addWidget(self._bo_ol_opacity_spin)
        ol_c_layout.addLayout(ol_op_row)

        self._bo_ol_container.setEnabled(tool.outline)
        outline_gl.addWidget(self._bo_ol_container)
        layout.addWidget(outline_group)

        # (Offset slider was moved up into the Width group above.)

        # Initialize palette
        ensure_default_palette()
        self._bo_refresh_palette_combo()
        self._bo_palette_combo.currentTextChanged.connect(self._bo_on_palette_changed)
        idx = self._bo_palette_combo.findText("Default")
        if idx >= 0:
            self._bo_palette_combo.setCurrentIndex(idx)
        else:
            self._bo_on_palette_changed(self._bo_palette_combo.currentText())

        # ===== Shadow group =====
        layer = self._get_layer()
        shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._shadow_cb.setToolTip("Apply a drop shadow to all borders on this layer")
        self._shadow_cb.toggled.connect(self._on_shadow_toggled)
        shadow_gl.addWidget(self._shadow_cb)

        self._shadow_container = QWidget()
        sc_layout = QVBoxLayout(self._shadow_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)

        # Type
        st_row = QHBoxLayout()
        st_row.addWidget(QLabel("Type:"))
        self._shadow_type_combo = QComboBox()
        self._shadow_type_combo.addItems(["Outer", "Inner"])
        self._shadow_type_combo.setCurrentText(
            "Inner" if (layer and layer.shadow_type == "inner") else "Outer"
        )
        self._shadow_type_combo.setToolTip("Outer: shadow behind borders; Inner: shadow inside")
        self._shadow_type_combo.currentTextChanged.connect(self._on_shadow_type)
        st_row.addWidget(self._shadow_type_combo, 1)
        sc_layout.addLayout(st_row)

        # Color
        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Color:"))
        self._shadow_color_btn = QPushButton()
        self._shadow_color_btn.setFixedSize(40, 25)
        self._shadow_color_btn.setToolTip("Click to choose the shadow color")
        update_color_btn(self._shadow_color_btn, QColor(layer.shadow_color if layer else "#000000"))
        self._shadow_color_btn.clicked.connect(self._on_shadow_color)
        sc_row.addWidget(self._shadow_color_btn)
        sc_row.addStretch()
        sc_layout.addLayout(sc_row)

        # Opacity
        so_row = QHBoxLayout()
        so_row.addWidget(QLabel("Opacity:"))
        self._shadow_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_opacity_slider.setRange(0, 100)
        self._shadow_opacity_slider.setValue(int((layer.shadow_opacity if layer else 0.5) * 100))
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0–100 %)")
        self._shadow_opacity_slider.valueChanged.connect(self._on_shadow_opacity_slider)
        so_row.addWidget(self._shadow_opacity_slider, 1)
        self._shadow_opacity_spin = QSpinBox()
        self._shadow_opacity_spin.setRange(0, 100)
        self._shadow_opacity_spin.setSuffix("%")
        self._shadow_opacity_spin.setFixedWidth(65)
        self._shadow_opacity_spin.setToolTip("Shadow opacity (0 – 100%)")
        self._shadow_opacity_spin.setValue(int(round((layer.shadow_opacity if layer else 0.5) * 100)))
        self._shadow_opacity_spin.valueChanged.connect(self._on_shadow_opacity_spin)
        so_row.addWidget(self._shadow_opacity_spin)
        sc_layout.addLayout(so_row)

        # Angle
        sa_row = QHBoxLayout()
        sa_row.addWidget(QLabel("Angle:"))
        self._shadow_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_angle_slider.setRange(0, 360)
        self._shadow_angle_slider.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_slider.setToolTip("Shadow cast direction (0–360°)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("°")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setToolTip("Shadow cast direction (0–360°)")
        self._shadow_angle_spin.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(layer.shadow_distance if layer else 5))
        self._shadow_dist_slider.setToolTip("Shadow offset distance from the layer (0–50)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setFixedWidth(60)
        self._shadow_dist_spin.setToolTip("Shadow offset distance from the layer (0–50)")
        self._shadow_dist_spin.setValue(layer.shadow_distance if layer else 5.0)
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_slider.setToolTip("How far the shadow grows outward before blurring (0–100 %)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setToolTip("How far the shadow grows outward before blurring (0–100 %)")
        self._shadow_spread_spin.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(layer.shadow_size if layer else 5))
        self._shadow_size_slider.setToolTip("Shadow blur radius in world pixels (0–50)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setFixedWidth(60)
        self._shadow_size_spin.setToolTip("Shadow blur radius in world pixels (0–50)")
        self._shadow_size_spin.setValue(layer.shadow_size if layer else 5.0)
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(layer.shadow_enabled if layer else False)
        layout.addWidget(shadow_group)

        # Keep Mode buttons in sync when tool toggles mode via V key
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._border_tool:
            return
        btn_id = 1 if self._border_tool.mode == "select" else 0
        self._bo_mode_group.blockSignals(True)
        btn = self._bo_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._bo_mode_group.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def close_sidebar(self) -> None:
        """Hide border preset sidebar and uncheck expand button."""
        if self._bsp_preset_sidebar:
            self._bsp_preset_sidebar.hide()
        try:
            if hasattr(self, "_bsp_expand_btn"):
                self._bsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Selection sync ---

    def _on_selection_changed(self, obj) -> None:
        """Called when the selected border object changes."""
        if obj:
            self._sync_widgets_from_object(obj)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh called by the dock on tool-reactivation /
        layer-change."""
        tool = self._border_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        """Sync all border widgets from a selected BorderObject."""
        tool = self._border_tool
        if tool is None:
            return

        # Safety-net: copy every dataclass field from obj → tool so no
        # style field is forgotten when a new one is added to the model.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(obj, tool)

        # Update tool properties so new placements inherit current selection's style
        tool.color = obj.color
        tool.width = obj.width
        tool.line_type = obj.line_type
        tool.element_size = obj.element_size
        tool.gap_size = obj.gap_size
        tool.dash_cap = obj.dash_cap
        tool.opacity = float(getattr(obj, "opacity", 1.0))
        tool.outline = obj.outline
        tool.outline_color = obj.outline_color
        tool.outline_width = obj.outline_width
        tool.outline_opacity = getattr(obj, "outline_opacity", 1.0)
        tool.offset = obj.offset  # L14: preserve sign (negative offset is valid)
        tool.element_count = int(getattr(obj, "element_count", 0))
        tool.include_corners = bool(getattr(obj, "include_corners", True))
        tool.hatch_rotation = float(getattr(obj, "hatch_rotation", 45.0))

        # Sync widgets
        update_color_btn(self._bo_color_btn, QColor(obj.color))

        self._bo_width_slider.blockSignals(True)
        self._bo_width_slider.setValue(int(obj.width * 2))
        self._bo_width_slider.blockSignals(False)
        self._bo_width_spin.blockSignals(True)
        self._bo_width_spin.setValue(obj.width)
        self._bo_width_spin.blockSignals(False)

        main_op_pct = int(round(float(getattr(obj, "opacity", 1.0)) * 100))
        self._bo_opacity_slider.blockSignals(True)
        self._bo_opacity_slider.setValue(main_op_pct)
        self._bo_opacity_slider.blockSignals(False)
        self._bo_opacity_spin.blockSignals(True)
        self._bo_opacity_spin.setValue(main_op_pct)
        self._bo_opacity_spin.blockSignals(False)

        self._bo_line_type_combo.blockSignals(True)
        lt_label = _LINE_TYPE_REVERSE.get(obj.line_type, "Solid")
        idx = self._bo_line_type_combo.findText(lt_label)
        if idx >= 0:
            self._bo_line_type_combo.setCurrentIndex(idx)
        self._bo_line_type_combo.blockSignals(False)
        self._bo_elem_gap_container.setEnabled(obj.line_type != "solid")

        self._bo_cap_combo.blockSignals(True)
        self._bo_cap_combo.setCurrentText(_CAP_REVERSE.get(obj.dash_cap, "Round"))
        self._bo_cap_combo.blockSignals(False)
        self._bo_cap_container.setEnabled(obj.line_type in ("solid", "dashed", "dash_dot"))

        self._bo_element_slider.blockSignals(True)
        self._bo_element_slider.setValue(int(obj.element_size * 2))
        self._bo_element_slider.blockSignals(False)
        self._bo_element_spin.blockSignals(True)
        self._bo_element_spin.setValue(obj.element_size)
        self._bo_element_spin.blockSignals(False)

        self._bo_gap_slider.blockSignals(True)
        self._bo_gap_slider.setValue(int(obj.gap_size * 2))
        self._bo_gap_slider.blockSignals(False)
        self._bo_gap_spin.blockSignals(True)
        self._bo_gap_spin.setValue(obj.gap_size)
        self._bo_gap_spin.blockSignals(False)

        self._bo_outline_cb.blockSignals(True)
        self._bo_outline_cb.setChecked(obj.outline)
        self._bo_outline_cb.blockSignals(False)
        update_color_btn(self._bo_ol_color_btn, QColor(obj.outline_color))
        self._bo_ol_width_slider.blockSignals(True)
        self._bo_ol_width_slider.setValue(int(obj.outline_width * 2))
        self._bo_ol_width_slider.blockSignals(False)
        self._bo_ol_width_spin.blockSignals(True)
        self._bo_ol_width_spin.setValue(obj.outline_width)
        self._bo_ol_width_spin.blockSignals(False)
        op_pct = int(round(getattr(obj, "outline_opacity", 1.0) * 100))
        self._bo_ol_opacity_slider.blockSignals(True)
        self._bo_ol_opacity_slider.setValue(op_pct)
        self._bo_ol_opacity_slider.blockSignals(False)
        self._bo_ol_opacity_spin.blockSignals(True)
        self._bo_ol_opacity_spin.setValue(op_pct)
        self._bo_ol_opacity_spin.blockSignals(False)
        self._bo_ol_container.setEnabled(obj.outline)

        abs_offset = abs(obj.offset)
        self._bo_offset_slider.blockSignals(True)
        self._bo_offset_slider.setValue(int(abs_offset * 10))
        self._bo_offset_slider.blockSignals(False)
        self._bo_offset_spin.blockSignals(True)
        self._bo_offset_spin.setValue(abs_offset)
        self._bo_offset_spin.blockSignals(False)

        # Hatch rotation
        hr = float(getattr(obj, "hatch_rotation", 45.0))
        self._bo_hatch_slider.blockSignals(True)
        self._bo_hatch_slider.setValue(int(round(hr)))
        self._bo_hatch_slider.blockSignals(False)
        self._bo_hatch_spin.blockSignals(True)
        self._bo_hatch_spin.setValue(hr)
        self._bo_hatch_spin.blockSignals(False)

        # Fixed-count + include-corners
        count = int(getattr(obj, "element_count", 0))
        fc_applicable = obj.line_type in ("dashed", "dotted")
        self._bo_fixed_count_cb.blockSignals(True)
        self._bo_fixed_count_cb.setChecked(count > 0)
        self._bo_fixed_count_cb.blockSignals(False)
        self._bo_fixed_count_cb.setEnabled(fc_applicable)
        self._bo_count_spin.blockSignals(True)
        self._bo_count_spin.setValue(max(1, count))
        self._bo_count_spin.blockSignals(False)
        self._bo_count_spin.setEnabled(fc_applicable and count > 0)
        inc_c = bool(getattr(obj, "include_corners", True))
        self._bo_include_corners_cb.blockSignals(True)
        self._bo_include_corners_cb.setChecked(inc_c)
        self._bo_include_corners_cb.blockSignals(False)
        self._bo_include_corners_cb.setEnabled(fc_applicable and count > 0)

    def _apply_to_selected(self, **changes) -> None:
        """Apply property changes to the selected border via an undoable command."""
        if (
            self._border_tool
            and self._border_tool.mode == "select"
            and self._border_tool._selected is not None
        ):
            layer = self._border_tool._get_active_border_layer()
            if layer:
                cmd = EditBorderCommand(layer, self._border_tool._selected, **changes)
                self._border_tool._command_stack.execute(cmd)

    # --- Mode ---

    def _on_bo_mode_changed(self, button_id: int, checked: bool) -> None:
        if checked and self._border_tool:
            self._border_tool.mode = "place" if button_id == 0 else "select"
            self._border_tool._selected = None
            self._border_tool._notify_selection()
            self.dock._tool_manager.notify_cursor_changed()
            try:
                self.refresh_ui_from_tool()
            except Exception:
                pass

    # --- Color ---

    def _on_bo_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._border_tool.color), self.dock, "Pick Border Color",
        )
        if color.isValid():
            self._border_tool.color = color.name()
            update_color_btn(self._bo_color_btn, color)
            self._apply_to_selected(color=color.name())

    # --- Width slider/spin sync ---

    def _on_bo_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._border_tool.width = real_val
        self._bo_width_spin.blockSignals(True)
        self._bo_width_spin.setValue(real_val)
        self._bo_width_spin.blockSignals(False)
        self._apply_to_selected(width=real_val)

    def _on_bo_width_spin(self, value: float) -> None:
        self._border_tool.width = value
        self._bo_width_slider.blockSignals(True)
        self._bo_width_slider.setValue(int(value * 2))
        self._bo_width_slider.blockSignals(False)
        self._apply_to_selected(width=value)

    def _on_bo_opacity_slider(self, value: int) -> None:
        self._border_tool.opacity = value / 100.0
        self._bo_opacity_spin.blockSignals(True)
        self._bo_opacity_spin.setValue(value)
        self._bo_opacity_spin.blockSignals(False)
        self._apply_to_selected(opacity=value / 100.0)

    def _on_bo_opacity_spin(self, value: int) -> None:
        self._border_tool.opacity = value / 100.0
        self._bo_opacity_slider.blockSignals(True)
        self._bo_opacity_slider.setValue(value)
        self._bo_opacity_slider.blockSignals(False)
        self._apply_to_selected(opacity=value / 100.0)

    # --- Line type ---

    def _on_bo_line_type_changed(self, label: str) -> None:
        lt = _LINE_TYPE_MAP.get(label, "solid")
        self._border_tool.line_type = lt
        self._bo_elem_gap_container.setEnabled(lt != "solid")
        self._bo_cap_container.setEnabled(lt in ("solid", "dashed", "dash_dot"))
        self._bo_hatch_container.setVisible(lt == "hatch")
        # Fixed-count only makes sense for dashed / dotted (not solid, not hatch).
        fc_applicable = lt in ("dashed", "dotted")
        self._bo_fixed_count_cb.setEnabled(fc_applicable)
        fc_on = fc_applicable and self._bo_fixed_count_cb.isChecked()
        self._bo_count_spin.setEnabled(fc_on)
        self._bo_include_corners_cb.setEnabled(fc_on)
        self._apply_to_selected(line_type=lt)

    def _on_bo_cap_changed(self, text: str) -> None:
        cap = _CAP_MAP.get(text, "round")
        self._border_tool.dash_cap = cap
        self._apply_to_selected(dash_cap=cap)

    def _on_bo_fixed_count_toggled(self, checked: bool) -> None:
        count = int(self._bo_count_spin.value()) if checked else 0
        self._border_tool.element_count = count
        self._bo_count_spin.setEnabled(checked)
        self._bo_include_corners_cb.setEnabled(checked)
        self._apply_to_selected(element_count=count)

    def _on_bo_count_changed(self, value: int) -> None:
        if not self._bo_fixed_count_cb.isChecked():
            return
        self._border_tool.element_count = int(value)
        self._apply_to_selected(element_count=int(value))

    def _on_bo_include_corners_toggled(self, checked: bool) -> None:
        self._border_tool.include_corners = bool(checked)
        self._apply_to_selected(include_corners=bool(checked))

    def _on_bo_hatch_slider(self, value: int) -> None:
        val = float(value)
        self._border_tool.hatch_rotation = val
        self._bo_hatch_spin.blockSignals(True)
        self._bo_hatch_spin.setValue(val)
        self._bo_hatch_spin.blockSignals(False)
        self._apply_to_selected(hatch_rotation=val)

    def _on_bo_hatch_spin(self, value: float) -> None:
        self._border_tool.hatch_rotation = float(value)
        self._bo_hatch_slider.blockSignals(True)
        self._bo_hatch_slider.setValue(int(round(value)))
        self._bo_hatch_slider.blockSignals(False)
        self._apply_to_selected(hatch_rotation=float(value))

    # --- Element Size slider/spin sync ---

    def _on_bo_element_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._border_tool.element_size = real_val
        self._bo_element_spin.blockSignals(True)
        self._bo_element_spin.setValue(real_val)
        self._bo_element_spin.blockSignals(False)
        self._apply_to_selected(element_size=real_val)

    def _on_bo_element_spin(self, value: float) -> None:
        self._border_tool.element_size = value
        self._bo_element_slider.blockSignals(True)
        self._bo_element_slider.setValue(int(value * 2))
        self._bo_element_slider.blockSignals(False)
        self._apply_to_selected(element_size=value)

    # --- Gap Size slider/spin sync ---

    def _on_bo_gap_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._border_tool.gap_size = real_val
        self._bo_gap_spin.blockSignals(True)
        self._bo_gap_spin.setValue(real_val)
        self._bo_gap_spin.blockSignals(False)
        self._apply_to_selected(gap_size=real_val)

    def _on_bo_gap_spin(self, value: float) -> None:
        self._border_tool.gap_size = value
        self._bo_gap_slider.blockSignals(True)
        self._bo_gap_slider.setValue(int(value * 2))
        self._bo_gap_slider.blockSignals(False)
        self._apply_to_selected(gap_size=value)

    # --- Outline ---

    def _on_bo_outline_toggled(self, checked: bool) -> None:
        self._border_tool.outline = checked
        self._bo_ol_container.setEnabled(checked)
        self._apply_to_selected(outline=checked)

    def _on_bo_outline_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._border_tool.outline_color), self.dock, "Pick Outline Color",
        )
        if color.isValid():
            self._border_tool.outline_color = color.name()
            update_color_btn(self._bo_ol_color_btn, color)
            self._apply_to_selected(outline_color=color.name())

    def _on_bo_ol_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._border_tool.outline_width = real_val
        self._bo_ol_width_spin.blockSignals(True)
        self._bo_ol_width_spin.setValue(real_val)
        self._bo_ol_width_spin.blockSignals(False)
        self._apply_to_selected(outline_width=real_val)

    def _on_bo_ol_width_spin(self, value: float) -> None:
        self._border_tool.outline_width = value
        self._bo_ol_width_slider.blockSignals(True)
        self._bo_ol_width_slider.setValue(int(value * 2))
        self._bo_ol_width_slider.blockSignals(False)
        self._apply_to_selected(outline_width=value)

    def _on_bo_ol_opacity_slider(self, value: int) -> None:
        self._border_tool.outline_opacity = value / 100.0
        self._bo_ol_opacity_spin.blockSignals(True)
        self._bo_ol_opacity_spin.setValue(value)
        self._bo_ol_opacity_spin.blockSignals(False)
        self._apply_to_selected(outline_opacity=value / 100.0)

    def _on_bo_ol_opacity_spin(self, value: int) -> None:
        self._border_tool.outline_opacity = value / 100.0
        self._bo_ol_opacity_slider.blockSignals(True)
        self._bo_ol_opacity_slider.setValue(value)
        self._bo_ol_opacity_slider.blockSignals(False)
        self._apply_to_selected(outline_opacity=value / 100.0)

    # --- Offset slider/spin sync ---

    def _on_bo_offset_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._border_tool.offset = real_val
        self._bo_offset_spin.blockSignals(True)
        self._bo_offset_spin.setValue(real_val)
        self._bo_offset_spin.blockSignals(False)
        self._apply_to_selected(offset=real_val)

    def _on_bo_offset_spin(self, value: float) -> None:
        self._border_tool.offset = value
        self._bo_offset_slider.blockSignals(True)
        self._bo_offset_slider.setValue(int(value * 10))
        self._bo_offset_slider.blockSignals(False)
        self._apply_to_selected(offset=value)

    # --- Palette ---

    def _bo_refresh_palette_combo(self) -> None:
        self._bo_palette_combo.blockSignals(True)
        current = self._bo_palette_combo.currentText()
        self._bo_palette_combo.clear()
        for name in list_palettes():
            self._bo_palette_combo.addItem(name)
        idx = self._bo_palette_combo.findText(current)
        if idx >= 0:
            self._bo_palette_combo.setCurrentIndex(idx)
        self._bo_palette_combo.blockSignals(False)

    def refresh_palette_catalog(self) -> None:
        """Reload palette combo (called when the palette editor reports changes)."""
        if not hasattr(self, "_bo_palette_combo"):
            return
        self._bo_refresh_palette_combo()

    def _bo_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._bo_current_palette = load_palette(name)
        except FileNotFoundError:
            self._bo_current_palette = None
        self._bo_selected_palette_idx = -1
        self._bo_rebuild_color_grid()

    def _bo_rebuild_color_grid(self) -> None:
        for btn in self._bo_palette_color_buttons:
            self._bo_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._bo_palette_color_buttons.clear()

        if not self._bo_current_palette:
            return

        for i, pc in enumerate(self._bo_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._bo_on_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._bo_color_grid_layout.addWidget(btn, row, col)
            self._bo_palette_color_buttons.append(btn)

    def _bo_on_palette_color_clicked(self, idx: int) -> None:
        if not self._bo_current_palette or idx >= len(self._bo_current_palette.colors):
            return

        # Deselect previous
        if 0 <= self._bo_selected_palette_idx < len(self._bo_palette_color_buttons):
            old_pc = self._bo_current_palette.colors[self._bo_selected_palette_idx]
            style_palette_swatch(
                self._bo_palette_color_buttons[self._bo_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._bo_selected_palette_idx = idx
        pc = self._bo_current_palette.colors[idx]
        style_palette_swatch(
            self._bo_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set border color
        color = QColor(pc.color)
        self._border_tool.color = color.name()
        update_color_btn(self._bo_color_btn, color)
        self._apply_to_selected(color=color.name())

    # --- Preset sidebar ---

    def _bsp_on_toggle_sidebar(self, checked: bool) -> None:
        """Toggle the expanded preset browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._bsp_preset_sidebar:
                self._bsp_preset_sidebar = BorderPresetSidebar(self.dock.window())
                self._bsp_preset_sidebar.preset_clicked.connect(
                    self._bsp_on_sidebar_preset_clicked,
                )
                self._bsp_preset_sidebar.closed.connect(
                    self._bsp_on_preset_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._bsp_preset_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._bsp_preset_sidebar, Qt.Orientation.Horizontal,
                )
            self._bsp_preset_sidebar.show()
            self._bsp_sync_sidebar()
        else:
            if self._bsp_preset_sidebar:
                self._bsp_preset_sidebar.hide()
            self.dock._restore_panel_width()

    def _bsp_sync_sidebar(self) -> None:
        """Update preset sidebar contents from disk."""
        if not self._bsp_preset_sidebar or not self._bsp_preset_sidebar.isVisible():
            return
        names = list_border_presets()
        selected = self._bsp_combo.currentText() or None
        self._bsp_preset_sidebar.set_presets(names, selected)

    def _bsp_on_sidebar_preset_clicked(self, name: str) -> None:
        """Handle preset selection from the sidebar - load it."""
        idx = self._bsp_combo.findText(name)
        if idx >= 0:
            self._bsp_combo.setCurrentIndex(idx)
        self._bsp_on_load()
        if self._bsp_preset_sidebar:
            self._bsp_preset_sidebar.set_selected(name)

    def _bsp_on_preset_sidebar_closed(self) -> None:
        """Handle preset sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_bsp_expand_btn"):
                self._bsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Presets ---

    def _bsp_refresh_combo(self) -> None:
        """Reload border preset combo from disk."""
        self._bsp_combo.blockSignals(True)
        current = self._bsp_combo.currentText()
        self._bsp_combo.clear()
        names = list_border_presets()
        self._bsp_combo.addItems(names)
        idx = self._bsp_combo.findText(current)
        if idx >= 0:
            self._bsp_combo.setCurrentIndex(idx)
        elif names:
            self._bsp_combo.setCurrentIndex(0)
        self._bsp_combo.blockSignals(False)

    def _bsp_on_selected(self, name: str) -> None:
        """Update preview and auto-load when preset selection changes."""
        self._bsp_update_preview()
        if name:
            self._bsp_on_load()

    def _bsp_update_preview(self) -> None:
        """Render the preview for the currently selected preset."""
        name = self._bsp_combo.currentText()
        if name:
            try:
                preset = load_border_preset(name)
            except (FileNotFoundError, Exception):
                preset = self._bsp_current_as_preset()
        else:
            preset = self._bsp_current_as_preset()
        w = max(self._bsp_preview.width(), 200)
        h = max(self._bsp_preview.height(), 40)
        self._bsp_preview.setPixmap(render_border_preview(preset, w, h))

    def _bsp_current_as_preset(self) -> BorderPreset:
        """Capture current border tool settings as a preset."""
        tool = self._border_tool
        layer = self._get_layer()
        def _lg(name, default):
            return getattr(layer, name, default) if layer is not None else default
        return BorderPreset(
            name="(current)",
            color=tool.color,
            width=tool.width,
            opacity=float(getattr(tool, "opacity", 1.0)),
            line_type=tool.line_type,
            element_size=tool.element_size,
            gap_size=tool.gap_size,
            dash_cap=tool.dash_cap,
            outline=tool.outline,
            outline_color=tool.outline_color,
            outline_width=tool.outline_width,
            outline_opacity=float(getattr(tool, "outline_opacity", 1.0)),
            offset=tool.offset,
            hatch_rotation=float(getattr(tool, "hatch_rotation", 45.0)),
            element_count=int(getattr(tool, "element_count", 0)),
            include_corners=bool(getattr(tool, "include_corners", True)),
            shadow_enabled=bool(_lg("shadow_enabled", False)),
            shadow_type=_lg("shadow_type", "outer"),
            shadow_color=_lg("shadow_color", "#000000"),
            shadow_opacity=float(_lg("shadow_opacity", 0.5)),
            shadow_angle=float(_lg("shadow_angle", 120.0)),
            shadow_distance=float(_lg("shadow_distance", 5.0)),
            shadow_spread=float(_lg("shadow_spread", 0.0)),
            shadow_size=float(_lg("shadow_size", 5.0)),
        )

    def _bsp_sync_effects_widgets(self, preset: BorderPreset) -> None:
        """Mirror the preset's shadow values into the Effects-group widgets."""
        def _sv(w, fn, *args):
            try:
                w.blockSignals(True); fn(*args); w.blockSignals(False)
            except Exception:
                pass
        _sv(self._shadow_cb, self._shadow_cb.setChecked, bool(preset.shadow_enabled))
        self._shadow_container.setEnabled(bool(preset.shadow_enabled))
        _sv(self._shadow_type_combo, self._shadow_type_combo.setCurrentText,
            "Inner" if preset.shadow_type == "inner" else "Outer")
        update_color_btn(self._shadow_color_btn, QColor(preset.shadow_color))
        _sv(self._shadow_opacity_slider, self._shadow_opacity_slider.setValue,
            int(round(preset.shadow_opacity * 100)))
        _sv(self._shadow_opacity_spin, self._shadow_opacity_spin.setValue, int(round(float(preset.shadow_opacity) * 100)))
        _sv(self._shadow_angle_slider, self._shadow_angle_slider.setValue, int(round(preset.shadow_angle)))
        _sv(self._shadow_angle_spin, self._shadow_angle_spin.setValue, int(round(preset.shadow_angle)))
        _sv(self._shadow_dist_slider, self._shadow_dist_slider.setValue, int(round(preset.shadow_distance)))
        _sv(self._shadow_dist_spin, self._shadow_dist_spin.setValue, float(preset.shadow_distance))
        _sv(self._shadow_spread_slider, self._shadow_spread_slider.setValue, int(round(preset.shadow_spread)))
        _sv(self._shadow_spread_spin, self._shadow_spread_spin.setValue, int(round(preset.shadow_spread)))
        _sv(self._shadow_size_slider, self._shadow_size_slider.setValue, int(round(preset.shadow_size)))
        _sv(self._shadow_size_spin, self._shadow_size_spin.setValue, float(preset.shadow_size))

    def _bsp_on_load(self) -> None:
        """Apply selected preset to border tool and sync UI."""
        name = self._bsp_combo.currentText()
        if not name:
            return
        try:
            preset = load_border_preset(name)
        except FileNotFoundError:
            QMessageBox.warning(self.dock, "Preset Not Found", f"Preset '{name}' not found.")
            self._bsp_refresh_combo()
            return

        tool = self._border_tool

        # Apply all settings to tool
        tool.color = preset.color
        tool.width = preset.width
        tool.line_type = preset.line_type
        tool.element_size = preset.element_size
        tool.gap_size = preset.gap_size
        tool.dash_cap = preset.dash_cap
        tool.outline = preset.outline
        tool.outline_color = preset.outline_color
        tool.outline_width = preset.outline_width
        tool.outline_opacity = float(preset.outline_opacity)
        tool.opacity = float(preset.opacity)
        tool.offset = abs(preset.offset)
        tool.hatch_rotation = float(preset.hatch_rotation)
        tool.element_count = int(getattr(preset, "element_count", 0))
        tool.include_corners = bool(getattr(preset, "include_corners", True))

        # Apply layer-level shadow effect via the undoable command.
        layer = self._get_layer()
        if layer is not None:
            self._apply_layer_effect(
                shadow_enabled=bool(preset.shadow_enabled),
                shadow_type=preset.shadow_type,
                shadow_color=preset.shadow_color,
                shadow_opacity=float(preset.shadow_opacity),
                shadow_angle=float(preset.shadow_angle),
                shadow_distance=float(preset.shadow_distance),
                shadow_spread=float(preset.shadow_spread),
                shadow_size=float(preset.shadow_size),
            )
            try:
                self._bsp_sync_effects_widgets(preset)
            except Exception:
                pass

        # Sync UI widgets (block signals to avoid cascading updates)

        # Color
        update_color_btn(self._bo_color_btn, QColor(preset.color))

        # Width
        self._bo_width_slider.blockSignals(True)
        self._bo_width_slider.setValue(int(preset.width * 2))
        self._bo_width_slider.blockSignals(False)
        self._bo_width_spin.blockSignals(True)
        self._bo_width_spin.setValue(preset.width)
        self._bo_width_spin.blockSignals(False)

        # Line type
        self._bo_line_type_combo.blockSignals(True)
        lt_label = _LINE_TYPE_REVERSE.get(preset.line_type, "Solid")
        idx = self._bo_line_type_combo.findText(lt_label)
        if idx >= 0:
            self._bo_line_type_combo.setCurrentIndex(idx)
        self._bo_line_type_combo.blockSignals(False)
        self._bo_elem_gap_container.setEnabled(preset.line_type != "solid")

        # Cap
        self._bo_cap_combo.blockSignals(True)
        self._bo_cap_combo.setCurrentText(
            _CAP_REVERSE.get(preset.dash_cap, "Round"),
        )
        self._bo_cap_combo.blockSignals(False)
        self._bo_cap_container.setEnabled(preset.line_type in ("solid", "dashed", "dash_dot"))

        # Element size
        self._bo_element_slider.blockSignals(True)
        self._bo_element_slider.setValue(int(preset.element_size * 2))
        self._bo_element_slider.blockSignals(False)
        self._bo_element_spin.blockSignals(True)
        self._bo_element_spin.setValue(preset.element_size)
        self._bo_element_spin.blockSignals(False)

        # Gap size
        self._bo_gap_slider.blockSignals(True)
        self._bo_gap_slider.setValue(int(preset.gap_size * 2))
        self._bo_gap_slider.blockSignals(False)
        self._bo_gap_spin.blockSignals(True)
        self._bo_gap_spin.setValue(preset.gap_size)
        self._bo_gap_spin.blockSignals(False)

        # Outline
        self._bo_outline_cb.blockSignals(True)
        self._bo_outline_cb.setChecked(preset.outline)
        self._bo_outline_cb.blockSignals(False)
        update_color_btn(self._bo_ol_color_btn, QColor(preset.outline_color))
        self._bo_ol_width_slider.blockSignals(True)
        self._bo_ol_width_slider.setValue(int(preset.outline_width * 2))
        self._bo_ol_width_slider.blockSignals(False)
        self._bo_ol_width_spin.blockSignals(True)
        self._bo_ol_width_spin.setValue(preset.outline_width)
        self._bo_ol_width_spin.blockSignals(False)
        self._bo_ol_container.setEnabled(preset.outline)

        # Offset (abs for backward compat with presets that stored negative values)
        self._bo_offset_slider.blockSignals(True)
        self._bo_offset_slider.setValue(int(abs(preset.offset) * 10))
        self._bo_offset_slider.blockSignals(False)
        self._bo_offset_spin.blockSignals(True)
        self._bo_offset_spin.setValue(abs(preset.offset))
        self._bo_offset_spin.blockSignals(False)

        # Opacity
        self._bo_opacity_slider.blockSignals(True)
        self._bo_opacity_slider.setValue(int(round(float(preset.opacity) * 100)))
        self._bo_opacity_slider.blockSignals(False)
        self._bo_opacity_spin.blockSignals(True)
        self._bo_opacity_spin.setValue(int(round(float(preset.opacity) * 100)))
        self._bo_opacity_spin.blockSignals(False)

        # Outline opacity
        self._bo_ol_opacity_slider.blockSignals(True)
        self._bo_ol_opacity_slider.setValue(int(round(float(preset.outline_opacity) * 100)))
        self._bo_ol_opacity_slider.blockSignals(False)
        self._bo_ol_opacity_spin.blockSignals(True)
        self._bo_ol_opacity_spin.setValue(int(round(float(preset.outline_opacity) * 100)))
        self._bo_ol_opacity_spin.blockSignals(False)

        # Hatch rotation
        self._bo_hatch_slider.blockSignals(True)
        self._bo_hatch_slider.setValue(int(round(float(preset.hatch_rotation))))
        self._bo_hatch_slider.blockSignals(False)
        self._bo_hatch_spin.blockSignals(True)
        self._bo_hatch_spin.setValue(float(preset.hatch_rotation))
        self._bo_hatch_spin.blockSignals(False)

        # Fixed count + include-corners
        count = int(getattr(preset, "element_count", 0))
        fc_applicable = preset.line_type in ("dashed", "dotted")
        self._bo_fixed_count_cb.blockSignals(True)
        self._bo_fixed_count_cb.setChecked(count > 0)
        self._bo_fixed_count_cb.blockSignals(False)
        self._bo_fixed_count_cb.setEnabled(fc_applicable)
        self._bo_count_spin.blockSignals(True)
        self._bo_count_spin.setValue(max(1, count))
        self._bo_count_spin.blockSignals(False)
        self._bo_count_spin.setEnabled(fc_applicable and count > 0)
        inc_corners = bool(getattr(preset, "include_corners", True))
        self._bo_include_corners_cb.blockSignals(True)
        self._bo_include_corners_cb.setChecked(inc_corners)
        self._bo_include_corners_cb.blockSignals(False)
        self._bo_include_corners_cb.setEnabled(fc_applicable and count > 0)

        self._bsp_update_preview()

    def _bsp_on_save(self) -> None:
        """Save current border tool settings as a named preset."""
        name, ok = QInputDialog.getText(
            self.dock, "Save Border Preset", "Preset name:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()

        # Check for overwrite
        existing = list_border_presets()
        if name in existing:
            reply = QMessageBox.question(
                self.dock, "Overwrite Preset",
                f"Preset '{name}' already exists. Overwrite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        preset = self._bsp_current_as_preset()
        preset.name = name
        save_border_preset(preset)
        self._bsp_refresh_combo()
        idx = self._bsp_combo.findText(name)
        if idx >= 0:
            self._bsp_combo.setCurrentIndex(idx)
        self._bsp_update_preview()
        self._bsp_sync_sidebar()

    def _bsp_on_delete(self) -> None:
        """Delete the selected border preset."""
        name = self._bsp_combo.currentText()
        if not name:
            return
        if is_builtin_border_preset(name):
            QMessageBox.information(
                self.dock, "Built-in Preset",
                f"'{name}' is a built-in preset and cannot be deleted.",
            )
            return
        reply = QMessageBox.question(
            self.dock, "Delete Preset",
            f"Delete preset '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        delete_border_preset(name)
        self._bsp_refresh_combo()
        self._bsp_update_preview()
        self._bsp_sync_sidebar()

    def sync_shadow_from_layer(self) -> None:
        """Sync shadow widgets from the currently active BorderLayer."""
        layer = self._get_layer()
        if not layer:
            return
        self._shadow_cb.blockSignals(True)
        self._shadow_cb.setChecked(layer.shadow_enabled)
        self._shadow_cb.blockSignals(False)
        self._shadow_container.setEnabled(layer.shadow_enabled)
        self._shadow_type_combo.blockSignals(True)
        self._shadow_type_combo.setCurrentText(
            "Inner" if layer.shadow_type == "inner" else "Outer"
        )
        self._shadow_type_combo.blockSignals(False)
        update_color_btn(self._shadow_color_btn, QColor(layer.shadow_color))
        self._shadow_opacity_slider.blockSignals(True)
        self._shadow_opacity_slider.setValue(int(layer.shadow_opacity * 100))
        self._shadow_opacity_slider.blockSignals(False)
        self._shadow_opacity_spin.blockSignals(True)
        self._shadow_opacity_spin.setValue(int(round(layer.shadow_opacity * 100)))
        self._shadow_opacity_spin.blockSignals(False)
        self._shadow_angle_slider.blockSignals(True)
        self._shadow_angle_slider.setValue(int(layer.shadow_angle))
        self._shadow_angle_slider.blockSignals(False)
        self._shadow_angle_spin.blockSignals(True)
        self._shadow_angle_spin.setValue(int(layer.shadow_angle))
        self._shadow_angle_spin.blockSignals(False)
        self._shadow_dist_slider.blockSignals(True)
        self._shadow_dist_slider.setValue(int(layer.shadow_distance))
        self._shadow_dist_slider.blockSignals(False)
        self._shadow_dist_spin.blockSignals(True)
        self._shadow_dist_spin.setValue(layer.shadow_distance)
        self._shadow_dist_spin.blockSignals(False)
        self._shadow_spread_slider.blockSignals(True)
        self._shadow_spread_slider.setValue(int(layer.shadow_spread))
        self._shadow_spread_slider.blockSignals(False)
        self._shadow_spread_spin.blockSignals(True)
        self._shadow_spread_spin.setValue(int(layer.shadow_spread))
        self._shadow_spread_spin.blockSignals(False)
        self._shadow_size_slider.blockSignals(True)
        self._shadow_size_slider.setValue(int(layer.shadow_size))
        self._shadow_size_slider.blockSignals(False)
        self._shadow_size_spin.blockSignals(True)
        self._shadow_size_spin.setValue(layer.shadow_size)
        self._shadow_size_spin.blockSignals(False)

    # --- Layer helper ---

    def _get_layer(self):
        if self._border_tool is None:
            return None
        return self._border_tool._get_active_border_layer()

    def _apply_layer_effect(self, **changes) -> None:
        layer = self._get_layer()
        if layer is None:
            return
        cmd = EditBorderLayerEffectsCommand(layer, **changes)
        self._border_tool._command_stack.execute(cmd)

    # --- Shadow handlers ---

    def _on_shadow_toggled(self, checked: bool) -> None:
        self._shadow_container.setEnabled(checked)
        self._apply_layer_effect(shadow_enabled=checked)

    def _on_shadow_type(self, text: str) -> None:
        self._apply_layer_effect(shadow_type="inner" if text == "Inner" else "outer")

    def _on_shadow_color(self) -> None:
        layer = self._get_layer()
        if layer is None:
            return
        old_color = QColor(layer.shadow_color)
        dlg = QColorDialog(old_color, self.dock.widget())
        if dlg.exec():
            update_color_btn(self._shadow_color_btn, dlg.selectedColor())
            self._apply_layer_effect(shadow_color=dlg.selectedColor().name())

    def _on_shadow_opacity_slider(self, val: int) -> None:
        self._shadow_opacity_spin.blockSignals(True)
        self._shadow_opacity_spin.setValue(val)
        self._shadow_opacity_spin.blockSignals(False)
        self._apply_layer_effect(shadow_opacity=val / 100.0)

    def _on_shadow_opacity_spin(self, val: int) -> None:
        self._shadow_opacity_slider.blockSignals(True)
        self._shadow_opacity_slider.setValue(val)
        self._shadow_opacity_slider.blockSignals(False)
        self._apply_layer_effect(shadow_opacity=val / 100.0)

    def _on_shadow_angle_slider(self, val: int) -> None:
        self._shadow_angle_spin.blockSignals(True)
        self._shadow_angle_spin.setValue(val)
        self._shadow_angle_spin.blockSignals(False)
        self._apply_layer_effect(shadow_angle=float(val))

    def _on_shadow_angle_spin(self, val: int) -> None:
        self._shadow_angle_slider.blockSignals(True)
        self._shadow_angle_slider.setValue(val)
        self._shadow_angle_slider.blockSignals(False)
        self._apply_layer_effect(shadow_angle=float(val))

    def _on_shadow_dist_slider(self, val: int) -> None:
        self._shadow_dist_spin.blockSignals(True)
        self._shadow_dist_spin.setValue(float(val))
        self._shadow_dist_spin.blockSignals(False)
        self._apply_layer_effect(shadow_distance=float(val))

    def _on_shadow_dist_spin(self, val: float) -> None:
        self._shadow_dist_slider.blockSignals(True)
        self._shadow_dist_slider.setValue(int(val))
        self._shadow_dist_slider.blockSignals(False)
        self._apply_layer_effect(shadow_distance=val)

    def _on_shadow_spread_slider(self, val: int) -> None:
        self._shadow_spread_spin.blockSignals(True)
        self._shadow_spread_spin.setValue(val)
        self._shadow_spread_spin.blockSignals(False)
        self._apply_layer_effect(shadow_spread=float(val))

    def _on_shadow_spread_spin(self, val: int) -> None:
        self._shadow_spread_slider.blockSignals(True)
        self._shadow_spread_slider.setValue(val)
        self._shadow_spread_slider.blockSignals(False)
        self._apply_layer_effect(shadow_spread=float(val))

    def _on_shadow_size_slider(self, val: int) -> None:
        self._shadow_size_spin.blockSignals(True)
        self._shadow_size_spin.setValue(float(val))
        self._shadow_size_spin.blockSignals(False)
        self._apply_layer_effect(shadow_size=float(val))

    def _on_shadow_size_spin(self, val: float) -> None:
        self._shadow_size_slider.blockSignals(True)
        self._shadow_size_slider.setValue(int(val))
        self._shadow_size_slider.blockSignals(False)
        self._apply_layer_effect(shadow_size=val)
