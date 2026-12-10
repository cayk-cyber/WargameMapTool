"""Text tool options builder."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.commands.text_commands import EditTextCommand
from app.io.text_preset_manager import (
    TextPreset,
    delete_text_preset,
    is_builtin_text_preset,
    list_text_presets,
    load_text_preset,
    save_text_preset,
)
from app.panels.tool_options.helpers import update_color_btn
from app.panels.tool_options.sidebar_widgets import (
    TextPresetSidebar,
    render_text_preset_preview_pm,
)
from app.tools.text_tool import TextTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class TextOptions:
    """Builds and manages the text tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._text_tool: TextTool | None = None
        self._tsp_preset_sidebar: TextPresetSidebar | None = None

    def create(self, tool: TextTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        self._text_tool = tool
        tool.on_selection_changed = self._on_selection_changed

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        place_btn = QPushButton("Place")
        place_btn.setCheckable(True)
        place_btn.setChecked(tool.mode == "place")
        place_btn.setToolTip("Place new text objects on the canvas")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")
        select_btn.setToolTip("Select and edit existing text objects")

        self._text_mode_group = QButtonGroup(widget)
        self._text_mode_group.setExclusive(True)
        self._text_mode_group.addButton(place_btn, 0)
        self._text_mode_group.addButton(select_btn, 1)
        self._text_mode_group.idToggled.connect(self._on_text_mode_changed)

        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(place_btn, 0, 0)
        mode_grid.addWidget(select_btn, 0, 1)
        mode_gl.addLayout(mode_grid)

        # "Draw over Grid" sits in the Mode group (same placement convention
        # as the Asset layer) so the rendering toggle lives next to the
        # Place / Select buttons it affects.
        self._text_over_grid_cb = QCheckBox("Draw over Grid")
        self._text_over_grid_cb.setChecked(tool.over_grid)
        self._text_over_grid_cb.setToolTip(
            "Render this text above the hex grid (like sketch objects)"
        )
        self._text_over_grid_cb.toggled.connect(self._on_text_over_grid_changed)
        mode_gl.addWidget(self._text_over_grid_cb)

        layout.addWidget(mode_group)

        # ===== Preset group =====
        preset_group = QGroupBox("Presets")
        preset_gl = QVBoxLayout(preset_group)
        preset_gl.setContentsMargins(6, 4, 6, 4)
        preset_gl.setSpacing(4)

        # Preview label
        self._text_preset_preview = QLabel()
        self._text_preset_preview.setFixedHeight(40)
        self._text_preset_preview.setScaledContents(False)
        from PySide6.QtWidgets import QSizePolicy
        self._text_preset_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._text_preset_preview.setStyleSheet(
            "background-color: #d0d0d0; border: 1px solid #999; padding: 2px;"
        )
        self._text_preset_preview.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        preset_gl.addWidget(self._text_preset_preview)

        # Combo + buttons row
        combo_layout = QHBoxLayout()
        self._text_preset_combo = QComboBox()
        self._text_preset_combo.setMinimumWidth(60)
        self._text_preset_combo.setToolTip("Select a saved text style preset")
        self._text_preset_combo.currentTextChanged.connect(
            self._on_text_preset_selected
        )
        combo_layout.addWidget(self._text_preset_combo, stretch=1)
        preset_gl.addLayout(combo_layout)

        # Expand button
        self._tsp_expand_btn = QPushButton("Expand")
        self._tsp_expand_btn.setCheckable(True)
        self._tsp_expand_btn.setToolTip("Show all presets in expanded sidebar")
        self._tsp_expand_btn.clicked.connect(self._tsp_on_toggle_sidebar)
        preset_gl.addWidget(self._tsp_expand_btn)

        btn_layout2 = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.setToolTip("Apply selected preset to current settings")
        load_btn.clicked.connect(self._on_text_preset_load)
        btn_layout2.addWidget(load_btn)

        save_btn = QPushButton("Save")
        save_btn.setToolTip("Save current settings as a new preset")
        save_btn.clicked.connect(self._on_text_preset_save)
        btn_layout2.addWidget(save_btn)

        del_btn = QPushButton("Delete")
        del_btn.setToolTip("Delete selected preset")
        del_btn.clicked.connect(self._on_text_preset_delete)
        btn_layout2.addWidget(del_btn)
        preset_gl.addLayout(btn_layout2)

        layout.addWidget(preset_group)

        # Populate preset combo
        self._refresh_text_preset_combo()
        self._update_text_preset_preview()

        # ===== Text group =====
        text_group = QGroupBox("Text")
        text_gl = QVBoxLayout(text_group)
        text_gl.setContentsMargins(6, 4, 6, 4)
        text_gl.setSpacing(4)

        # Text content
        text_gl.addWidget(QLabel("Content:"))
        self._text_content_edit = QLineEdit()
        self._text_content_edit.setText(tool.pending_text)
        self._text_content_edit.setPlaceholderText("Enter text to place...")
        self._text_content_edit.setToolTip("Text content that will be placed on the canvas")
        self._text_content_edit.textChanged.connect(self._on_text_content_changed)
        text_gl.addWidget(self._text_content_edit)

        # Open-content-on-placement: when on, a small prompt dialog pops up
        # for every placement so the user can type the text per-click.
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
        text_gl.addWidget(self._text_open_on_place_cb)

        # Font family
        font_layout = QHBoxLayout()
        font_layout.addWidget(QLabel("Font:"))
        from PySide6.QtWidgets import QFontComboBox, QSizePolicy
        self._text_font_combo = QFontComboBox()
        self._text_font_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._text_font_combo.setCurrentFont(QFont(tool.font_family))
        self._text_font_combo.setToolTip("Select the font family for the text")
        self._text_font_combo.currentFontChanged.connect(self._on_text_font_changed)
        font_layout.addWidget(self._text_font_combo)
        text_gl.addLayout(font_layout)

        # Font size
        size_slider_row = QHBoxLayout()
        size_slider_row.addWidget(QLabel("Size:"))
        self._text_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_size_slider.setRange(1, 500)
        self._text_size_slider.setValue(int(tool.font_size))
        self._text_size_slider.setToolTip("Font size in points (1–500 pt)")
        self._text_size_slider.valueChanged.connect(self._on_text_size_slider)
        size_slider_row.addWidget(self._text_size_slider, stretch=1)
        self._text_size_spin = QDoubleSpinBox()
        self._text_size_spin.setRange(1.0, 500.0)
        self._text_size_spin.setSingleStep(1.0)
        self._text_size_spin.setDecimals(1)
        self._text_size_spin.setValue(tool.font_size)
        self._text_size_spin.setSuffix(" pt")
        self._text_size_spin.setFixedWidth(75)
        self._text_size_spin.setToolTip("Font size in points (1–500 pt)")
        self._text_size_spin.valueChanged.connect(self._on_text_size_spin)
        size_slider_row.addWidget(self._text_size_spin)
        text_gl.addLayout(size_slider_row)

        # Bold / Italic
        style_layout = QHBoxLayout()
        self._text_bold_cb = QCheckBox("B")
        self._text_bold_cb.setChecked(tool.bold)
        self._text_bold_cb.setStyleSheet("font-weight: bold;")
        self._text_bold_cb.setToolTip("Apply bold weight to the text")
        self._text_bold_cb.toggled.connect(self._on_text_bold_changed)
        style_layout.addWidget(self._text_bold_cb)

        self._text_italic_cb = QCheckBox("I")
        self._text_italic_cb.setChecked(tool.italic)
        self._text_italic_cb.setStyleSheet("font-style: italic;")
        self._text_italic_cb.setToolTip("Apply italic style to the text")
        self._text_italic_cb.toggled.connect(self._on_text_italic_changed)
        style_layout.addWidget(self._text_italic_cb)

        self._text_underline_cb = QCheckBox("U")
        self._text_underline_cb.setChecked(tool.underline)
        self._text_underline_cb.setStyleSheet("text-decoration: underline;")
        self._text_underline_cb.setToolTip("Apply underline decoration to the text")
        self._text_underline_cb.toggled.connect(self._on_text_underline_changed)
        style_layout.addWidget(self._text_underline_cb)
        style_layout.addStretch()
        text_gl.addLayout(style_layout)

        layout.addWidget(text_group)

        # ===== Style group =====
        style_group = QGroupBox("Style")
        style_gl = QVBoxLayout(style_group)
        style_gl.setContentsMargins(6, 4, 6, 4)
        style_gl.setSpacing(4)

        # Color
        color_layout = QHBoxLayout()
        color_layout.addWidget(QLabel("Color:"))
        self._text_color_btn = QPushButton()
        self._text_color_btn.setFixedSize(40, 25)
        self._text_color_btn.setToolTip("Click to choose the text color")
        update_color_btn(self._text_color_btn, QColor(tool.color))
        self._text_color_btn.clicked.connect(self._on_text_color_pick)
        color_layout.addWidget(self._text_color_btn)
        color_layout.addStretch()
        style_gl.addLayout(color_layout)

        # Alignment
        align_layout = QHBoxLayout()
        align_layout.addWidget(QLabel("Align:"))
        self._text_align_combo = QComboBox()
        self._text_align_combo.addItem("Left", "left")
        self._text_align_combo.addItem("Center", "center")
        self._text_align_combo.addItem("Right", "right")
        self._text_align_combo.setToolTip("Horizontal text alignment")
        idx = self._text_align_combo.findData(tool.alignment)
        if idx >= 0:
            self._text_align_combo.setCurrentIndex(idx)
        self._text_align_combo.currentIndexChanged.connect(self._on_text_align_changed)
        # dock_widget pins every QComboBox to SizePolicy.Ignored
        # horizontally so a long palette name can't widen the panel.
        # A trailing addStretch() would starve the combo of width → the
        # combo renders 0-pixel wide, only the label shows.  Give the
        # combo the row stretch instead.
        align_layout.addWidget(self._text_align_combo, stretch=1)
        style_gl.addLayout(align_layout)

        # Opacity
        opacity_layout = QHBoxLayout()
        opacity_layout.addWidget(QLabel("Opacity:"))
        self._text_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_opacity_slider.setRange(0, 100)
        self._text_opacity_slider.setValue(int(tool.opacity * 100))
        self._text_opacity_slider.setToolTip("Text opacity (0–100%)")
        self._text_opacity_slider.valueChanged.connect(self._on_text_opacity_changed)
        opacity_layout.addWidget(self._text_opacity_slider, stretch=1)
        self._text_opacity_label = QLabel(f"{int(tool.opacity * 100)}%")
        self._text_opacity_label.setFixedWidth(35)
        opacity_layout.addWidget(self._text_opacity_label)
        style_gl.addLayout(opacity_layout)

        # Rotation
        rot_slider_row = QHBoxLayout()
        rot_slider_row.addWidget(QLabel("Rotation:"))
        self._text_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_rot_slider.setRange(0, 359)
        self._text_rot_slider.setValue(int(tool.rotation) % 360)
        self._text_rot_slider.setToolTip("Text rotation angle (0–359°)")
        self._text_rot_slider.valueChanged.connect(self._on_text_rot_slider)
        rot_slider_row.addWidget(self._text_rot_slider, stretch=1)
        self._text_rot_spin = QSpinBox()
        self._text_rot_spin.setRange(0, 359)
        self._text_rot_spin.setSuffix("°")
        self._text_rot_spin.setWrapping(True)
        self._text_rot_spin.setValue(int(tool.rotation) % 360)
        self._text_rot_spin.setFixedWidth(60)
        self._text_rot_spin.setToolTip("Text rotation angle (0–359°)")
        self._text_rot_spin.valueChanged.connect(self._on_text_rotation_changed)
        rot_slider_row.addWidget(self._text_rot_spin)
        style_gl.addLayout(rot_slider_row)

        # Rotation preset buttons
        self._text_rot_buttons: list[QPushButton] = []
        rot_btn_layout = QHBoxLayout()
        rot_btn_layout.setSpacing(2)
        for deg in (0, 45, 90, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.rotation) % 360)
            btn.setToolTip(f"Set text rotation to {deg}°")
            btn.clicked.connect(
                lambda _, d=deg: self._set_text_rotation(d)
            )
            rot_btn_layout.addWidget(btn)
            self._text_rot_buttons.append(btn)
        rot_btn_layout.addStretch()
        style_gl.addLayout(rot_btn_layout)

        # Bend: slider from -100 to +100 (maps to -1.0..+1.0 bend); 0 = center
        bend_row = QHBoxLayout()
        bend_row.addWidget(QLabel("Bend:"))
        self._text_bend_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_bend_slider.setRange(-100, 100)
        self._text_bend_slider.setValue(int(round(getattr(tool, "bend", 0.0) * 100)))
        self._text_bend_slider.setToolTip(
            "Curve the text along an arc. 0 = straight; positive = arches up, "
            "negative = arches down. ±100 = 180° arc."
        )
        self._text_bend_slider.valueChanged.connect(self._on_text_bend_slider)
        bend_row.addWidget(self._text_bend_slider, stretch=1)
        self._text_bend_spin = QDoubleSpinBox()
        self._text_bend_spin.setRange(-1.0, 1.0)
        self._text_bend_spin.setSingleStep(0.05)
        self._text_bend_spin.setDecimals(2)
        self._text_bend_spin.setValue(float(getattr(tool, "bend", 0.0)))
        self._text_bend_spin.setFixedWidth(65)
        self._text_bend_spin.setToolTip("Text arc bend (−1.0–+1.0; 0 = straight)")
        self._text_bend_spin.valueChanged.connect(self._on_text_bend_spin)
        bend_row.addWidget(self._text_bend_spin)
        style_gl.addLayout(bend_row)

        layout.addWidget(style_group)

        # ===== Outline group =====
        outline_group = QGroupBox("Outline")
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)
        outline_gl.setSpacing(4)

        self._text_outline_cb = QCheckBox("Enable Outline")
        self._text_outline_cb.setChecked(tool.outline)
        self._text_outline_cb.setToolTip("Draw an outline stroke around each text glyph")
        self._text_outline_cb.toggled.connect(self._on_text_outline_toggled)
        outline_gl.addWidget(self._text_outline_cb)

        self._text_outline_row = QWidget()
        ol_vl = QVBoxLayout(self._text_outline_row)
        ol_vl.setContentsMargins(0, 0, 0, 0)

        ol_color_row = QHBoxLayout()
        ol_color_row.addWidget(QLabel("Color:"))
        self._text_ol_color_btn = QPushButton()
        self._text_ol_color_btn.setFixedSize(40, 25)
        self._text_ol_color_btn.setToolTip("Click to choose the text-outline color")
        update_color_btn(self._text_ol_color_btn, QColor(tool.outline_color))
        self._text_ol_color_btn.clicked.connect(self._on_text_outline_color_pick)
        ol_color_row.addWidget(self._text_ol_color_btn)
        ol_color_row.addStretch()
        ol_vl.addLayout(ol_color_row)

        ol_w_row = QHBoxLayout()
        ol_w_row.addWidget(QLabel("Width:"))
        self._text_ol_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._text_ol_width_slider.setRange(1, 100)  # 0.1-10.0 in 0.1 steps
        self._text_ol_width_slider.setValue(int(tool.outline_width * 10))
        self._text_ol_width_slider.setToolTip("Text-outline stroke width (0.1–10.0 px)")
        self._text_ol_width_slider.valueChanged.connect(self._on_text_ol_width_slider)
        ol_w_row.addWidget(self._text_ol_width_slider, stretch=1)
        self._text_ol_width_spin = QDoubleSpinBox()
        self._text_ol_width_spin.setRange(0.1, 10.0)
        self._text_ol_width_spin.setSingleStep(0.1)
        self._text_ol_width_spin.setDecimals(1)
        self._text_ol_width_spin.setValue(tool.outline_width)
        self._text_ol_width_spin.setFixedWidth(60)
        self._text_ol_width_spin.setToolTip("Text-outline stroke width (0.1–10.0 px)")
        self._text_ol_width_spin.valueChanged.connect(self._on_text_ol_width_spin)
        ol_w_row.addWidget(self._text_ol_width_spin)
        ol_vl.addLayout(ol_w_row)

        outline_gl.addWidget(self._text_outline_row)
        self._text_outline_row.setEnabled(tool.outline)

        layout.addWidget(outline_group)

        # (The old "Rendering" group was folded into the Mode group above —
        # "Draw over Grid" now sits next to the Place / Select buttons.)

        # ===== Shadow group (layer-level) =====
        _layer = tool._get_active_text_layer()
        shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setChecked(_layer.shadow_enabled if _layer else False)
        self._shadow_cb.setToolTip("Enable a drop/inner shadow on the entire text layer")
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
            "Inner" if (_layer and _layer.shadow_type == "inner") else "Outer"
        )
        self._shadow_type_combo.setToolTip("Shadow type: Outer = drop shadow, Inner = inner shadow")
        self._shadow_type_combo.currentTextChanged.connect(self._on_shadow_type)
        st_row.addWidget(self._shadow_type_combo, 1)
        sc_layout.addLayout(st_row)

        # Color
        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Color:"))
        self._shadow_color_btn = QPushButton()
        self._shadow_color_btn.setFixedSize(40, 25)
        self._shadow_color_btn.setToolTip("Click to choose the shadow color")
        update_color_btn(self._shadow_color_btn, QColor(_layer.shadow_color if _layer else "#000000"))
        self._shadow_color_btn.clicked.connect(self._on_shadow_color)
        sc_row.addWidget(self._shadow_color_btn)
        sc_row.addStretch()
        sc_layout.addLayout(sc_row)

        # Opacity
        so_row = QHBoxLayout()
        so_row.addWidget(QLabel("Opacity:"))
        self._shadow_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_opacity_slider.setRange(0, 100)
        self._shadow_opacity_slider.setValue(int((_layer.shadow_opacity if _layer else 0.5) * 100))
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0.0–1.0)")
        self._shadow_opacity_slider.valueChanged.connect(self._on_shadow_opacity_slider)
        so_row.addWidget(self._shadow_opacity_slider, 1)
        self._shadow_opacity_spin = QSpinBox()
        self._shadow_opacity_spin.setRange(0, 100)
        self._shadow_opacity_spin.setSuffix("%")
        self._shadow_opacity_spin.setFixedWidth(65)
        self._shadow_opacity_spin.setValue(int(round((_layer.shadow_opacity if _layer else 0.5) * 100)))
        self._shadow_opacity_spin.setToolTip("Shadow opacity (0 – 100%)")
        self._shadow_opacity_spin.valueChanged.connect(self._on_shadow_opacity_spin)
        so_row.addWidget(self._shadow_opacity_spin)
        sc_layout.addLayout(so_row)

        # Angle
        sa_row = QHBoxLayout()
        sa_row.addWidget(QLabel("Angle:"))
        self._shadow_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_angle_slider.setRange(0, 360)
        self._shadow_angle_slider.setValue(int(_layer.shadow_angle if _layer else 120))
        self._shadow_angle_slider.setToolTip("Shadow cast angle (0–360°)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("°")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setValue(int(_layer.shadow_angle if _layer else 120))
        self._shadow_angle_spin.setToolTip("Shadow cast angle (0–360°)")
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(_layer.shadow_distance if _layer else 5))
        self._shadow_dist_slider.setToolTip("Shadow offset distance (0–50 px)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setFixedWidth(60)
        self._shadow_dist_spin.setValue(_layer.shadow_distance if _layer else 5.0)
        self._shadow_dist_spin.setToolTip("Shadow offset distance (0–50 px)")
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(_layer.shadow_spread if _layer else 0))
        self._shadow_spread_slider.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setValue(int(_layer.shadow_spread if _layer else 0))
        self._shadow_spread_spin.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(_layer.shadow_size if _layer else 5))
        self._shadow_size_slider.setToolTip("Shadow blur radius (0–50 px)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setFixedWidth(60)
        self._shadow_size_spin.setValue(_layer.shadow_size if _layer else 5.0)
        self._shadow_size_spin.setToolTip("Shadow blur radius (0–50 px)")
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(_layer.shadow_enabled if _layer else False)
        layout.addWidget(shadow_group)

        # Keep Mode buttons in sync when the tool toggles mode via V key.
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not hasattr(self, "_text_tool") or self._text_tool is None:
            return
        btn_id = 1 if self._text_tool.mode == "select" else 0
        self._text_mode_group.blockSignals(True)
        btn = self._text_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._text_mode_group.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def close_sidebar(self) -> None:
        """Hide text preset sidebar and uncheck expand button."""
        if self._tsp_preset_sidebar:
            self._tsp_preset_sidebar.hide()
        try:
            if hasattr(self, "_tsp_expand_btn"):
                self._tsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Text tool handlers ---

    def _on_text_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        if button_id == 0:
            self._text_tool.mode = "place"
            self._text_tool._selected = None
            self._text_tool._notify_selection()
        else:
            self._text_tool.mode = "select"
        self.dock._tool_manager.notify_cursor_changed()
        try:
            self.refresh_ui_from_tool()
        except Exception:
            pass

    # --- Selection sync ---

    def _on_selection_changed(self, obj) -> None:
        """Called when the selected text object changes."""
        if obj:
            self._sync_widgets_from_object(obj)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh (tool-reactivation / layer-change)."""
        tool = self._text_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        """Sync all text widgets from a selected TextObject."""
        tool = self._text_tool
        if tool is None:
            return

        # Safety-net: copy every dataclass field from obj → tool.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(obj, tool)

        # Update tool properties so new placements inherit current selection's style
        tool.pending_text = obj.text
        tool.font_family = obj.font_family
        tool.font_size = obj.font_size
        tool.bold = obj.bold
        tool.italic = obj.italic
        tool.underline = obj.underline
        tool.color = obj.color
        tool.alignment = obj.alignment
        tool.opacity = obj.opacity
        tool.rotation = obj.rotation
        tool.bend = obj.bend
        tool.outline = obj.outline
        tool.outline_color = obj.outline_color
        tool.outline_width = obj.outline_width
        tool.over_grid = obj.over_grid

        # Sync all other widgets via existing helper
        self._sync_text_ui_from_tool()

    def _apply_to_selected(self, **changes) -> None:
        """Apply property changes to the selected text object via an undoable command."""
        if (
            self._text_tool
            and self._text_tool.mode == "select"
            and self._text_tool._selected is not None
        ):
            layer = self._text_tool._get_active_text_layer()
            if layer:
                cmd = EditTextCommand(layer, self._text_tool._selected, **changes)
                self._text_tool._command_stack.execute(cmd)

    def _on_text_content_changed(self, text: str) -> None:
        self._text_tool.pending_text = text
        self._apply_to_selected(text=text)

    def _on_text_open_on_place_toggled(self, checked: bool) -> None:
        # Pure workflow state (not stored on the TextObject / preset) —
        # only flips the tool flag so the next placement decides whether
        # to open the prompt dialog.
        self._text_tool.open_content_on_placement = bool(checked)

    def _on_text_font_changed(self, font) -> None:
        self._text_tool.font_family = font.family()
        self._apply_to_selected(font_family=font.family())

    def _on_text_bold_changed(self, checked: bool) -> None:
        self._text_tool.bold = checked
        self._apply_to_selected(bold=checked)

    def _on_text_italic_changed(self, checked: bool) -> None:
        self._text_tool.italic = checked
        self._apply_to_selected(italic=checked)

    def _on_text_underline_changed(self, checked: bool) -> None:
        self._text_tool.underline = checked
        self._apply_to_selected(underline=checked)

    # --- Size slider/spin sync ---

    def _on_text_size_slider(self, value: int) -> None:
        self._text_tool.font_size = float(value)
        self._text_size_spin.blockSignals(True)
        self._text_size_spin.setValue(float(value))
        self._text_size_spin.blockSignals(False)
        self._apply_to_selected(font_size=float(value))

    def _on_text_size_spin(self, value: float) -> None:
        self._text_tool.font_size = value
        self._text_size_slider.blockSignals(True)
        self._text_size_slider.setValue(int(value))
        self._text_size_slider.blockSignals(False)
        self._apply_to_selected(font_size=value)

    def _on_text_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._text_tool.color), self.dock, "Pick Text Color"
        )
        if color.isValid():
            self._text_tool.color = color.name()
            update_color_btn(self._text_color_btn, color)
            self._apply_to_selected(color=color.name())

    def _on_text_align_changed(self) -> None:
        alignment = self._text_align_combo.currentData()
        self._text_tool.alignment = alignment
        self._apply_to_selected(alignment=alignment)

    def _on_text_opacity_changed(self, value: int) -> None:
        opacity = value / 100.0
        self._text_tool.opacity = opacity
        self._text_opacity_label.setText(f"{value}%")
        self._apply_to_selected(opacity=opacity)

    def _on_text_rot_slider(self, value: int) -> None:
        self._text_tool.rotation = float(value)
        self._text_rot_spin.blockSignals(True)
        self._text_rot_spin.setValue(value)
        self._text_rot_spin.blockSignals(False)
        self._sync_text_rot_buttons(value)
        self._apply_to_selected(rotation=float(value))

    def _on_text_rotation_changed(self, value: int) -> None:
        self._text_tool.rotation = float(value)
        self._text_rot_slider.blockSignals(True)
        self._text_rot_slider.setValue(value)
        self._text_rot_slider.blockSignals(False)
        self._sync_text_rot_buttons(value)
        self._apply_to_selected(rotation=float(value))

    def _set_text_rotation(self, degrees: int) -> None:
        """Set rotation from preset button (syncs slider + spin)."""
        self._text_tool.rotation = float(degrees)
        self._text_rot_slider.blockSignals(True)
        self._text_rot_slider.setValue(degrees)
        self._text_rot_slider.blockSignals(False)
        self._text_rot_spin.blockSignals(True)
        self._text_rot_spin.setValue(degrees)
        self._text_rot_spin.blockSignals(False)
        self._sync_text_rot_buttons(degrees)
        self._apply_to_selected(rotation=float(degrees))

    def _on_text_bend_slider(self, value: int) -> None:
        bend = value / 100.0
        self._text_tool.bend = bend
        self._text_bend_spin.blockSignals(True)
        self._text_bend_spin.setValue(bend)
        self._text_bend_spin.blockSignals(False)
        self._apply_to_selected(bend=bend)

    def _on_text_bend_spin(self, value: float) -> None:
        self._text_tool.bend = float(value)
        self._text_bend_slider.blockSignals(True)
        self._text_bend_slider.setValue(int(round(value * 100)))
        self._text_bend_slider.blockSignals(False)
        self._apply_to_selected(bend=float(value))

    def _sync_text_rot_buttons(self, value: int) -> None:
        """Highlight the preset button matching the current rotation value."""
        _PRESETS = (0, 45, 90, 180, 270)
        for i, preset in enumerate(_PRESETS):
            self._text_rot_buttons[i].setChecked(preset == value)

    # --- Outline width slider/spin sync ---

    def _on_text_ol_width_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._text_tool.outline_width = real_val
        self._text_ol_width_spin.blockSignals(True)
        self._text_ol_width_spin.setValue(real_val)
        self._text_ol_width_spin.blockSignals(False)
        self._apply_to_selected(outline_width=real_val)

    def _on_text_ol_width_spin(self, value: float) -> None:
        self._text_tool.outline_width = value
        self._text_ol_width_slider.blockSignals(True)
        self._text_ol_width_slider.setValue(int(value * 10))
        self._text_ol_width_slider.blockSignals(False)
        self._apply_to_selected(outline_width=value)

    def _on_text_outline_toggled(self, checked: bool) -> None:
        self._text_tool.outline = checked
        self._text_outline_row.setEnabled(checked)
        self._apply_to_selected(outline=checked)

    def _on_text_outline_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._text_tool.outline_color), self.dock, "Pick Outline Color"
        )
        if color.isValid():
            self._text_tool.outline_color = color.name()
            update_color_btn(self._text_ol_color_btn, color)
            self._apply_to_selected(outline_color=color.name())

    # --- Text preset handlers ---

    def _refresh_text_preset_combo(self) -> None:
        """Reload the preset combo from disk."""
        self._text_preset_combo.blockSignals(True)
        current = self._text_preset_combo.currentText()
        self._text_preset_combo.clear()
        names = list_text_presets()
        self._text_preset_combo.addItems(names)
        # Restore selection if still exists
        idx = self._text_preset_combo.findText(current)
        if idx >= 0:
            self._text_preset_combo.setCurrentIndex(idx)
        elif names:
            self._text_preset_combo.setCurrentIndex(0)
        self._text_preset_combo.blockSignals(False)
        self._update_text_preset_preview()
        self._tsp_sync_sidebar()

    def _on_text_preset_selected(self, name: str) -> None:
        """Update preview and auto-load when preset selection changes."""
        self._update_text_preset_preview()
        if name:
            self._on_text_preset_load()

    def _update_text_preset_preview(self) -> None:
        """Render a preview of the selected preset or current tool settings."""
        name = self._text_preset_combo.currentText()
        if name:
            try:
                preset = load_text_preset(name)
            except (FileNotFoundError, json.JSONDecodeError):
                preset = self._current_tool_as_preset()
        else:
            preset = self._current_tool_as_preset()

        self._render_text_preset_preview(preset)

    def _current_tool_as_preset(self) -> TextPreset:
        """Build a TextPreset from the current tool settings (for preview)."""
        tool = self._text_tool
        layer = self._get_text_layer()
        def _lg(name, default):
            return getattr(layer, name, default) if layer is not None else default
        return TextPreset(
            name=tool.pending_text or "Sample",
            font_family=tool.font_family,
            font_size=tool.font_size,
            bold=tool.bold,
            italic=tool.italic,
            underline=tool.underline,
            color=tool.color,
            alignment=tool.alignment,
            opacity=tool.opacity,
            rotation=tool.rotation,
            outline=tool.outline,
            outline_color=tool.outline_color,
            outline_width=tool.outline_width,
            over_grid=tool.over_grid,
            bend=float(getattr(tool, "bend", 0.0)),
            shadow_enabled=bool(_lg("shadow_enabled", False)),
            shadow_type=_lg("shadow_type", "outer"),
            shadow_color=_lg("shadow_color", "#000000"),
            shadow_opacity=float(_lg("shadow_opacity", 0.5)),
            shadow_angle=float(_lg("shadow_angle", 120.0)),
            shadow_distance=float(_lg("shadow_distance", 5.0)),
            shadow_spread=float(_lg("shadow_spread", 0.0)),
            shadow_size=float(_lg("shadow_size", 5.0)),
        )

    def _render_text_preset_preview(self, preset: TextPreset) -> None:
        """Paint a preview pixmap for the given preset."""
        w = self._text_preset_preview.width() or 180
        h = self._text_preset_preview.height() or 40

        pixmap = QPixmap(w, h)
        pixmap.fill(QColor("#d0d0d0"))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        font = QFont(preset.font_family, int(preset.font_size))
        font.setBold(preset.bold)
        font.setItalic(preset.italic)
        font.setUnderline(preset.underline)

        # Scale font to fit within preview height
        fm = QFontMetrics(font)
        max_font_h = h - 6
        if fm.height() > max_font_h:
            scale_factor = max_font_h / fm.height()
            font.setPointSizeF(preset.font_size * scale_factor)
            fm = QFontMetrics(font)

        sample = preset.name
        text_width = fm.horizontalAdvance(sample)
        text_height = fm.height()

        # Center text in preview
        x = (w - text_width) / 2
        y = (h + fm.ascent() - fm.descent()) / 2

        painter.setOpacity(preset.opacity)

        if preset.outline:
            path = QPainterPath()
            path.addText(x, y, font, sample)
            pen = QPen(QColor(preset.outline_color), preset.outline_width * 2)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(QColor(preset.color))
            painter.drawPath(path)
        else:
            painter.setPen(QColor(preset.color))
            painter.setFont(font)
            painter.drawText(int(x), int(y), sample)

        painter.end()
        self._text_preset_preview.setPixmap(pixmap)

    def _on_text_preset_load(self) -> None:
        """Apply the selected preset to the text tool settings."""
        name = self._text_preset_combo.currentText()
        if not name:
            return
        try:
            preset = load_text_preset(name)
        except (FileNotFoundError, json.JSONDecodeError):
            QMessageBox.warning(self.dock, "Load Preset", f"Could not load preset '{name}'.")
            return

        tool = self._text_tool

        # Apply all settings to the tool
        tool.font_family = preset.font_family
        tool.font_size = preset.font_size
        tool.bold = preset.bold
        tool.italic = preset.italic
        tool.underline = preset.underline
        tool.color = preset.color
        tool.alignment = preset.alignment
        tool.opacity = preset.opacity
        tool.rotation = preset.rotation
        tool.outline = preset.outline
        tool.outline_color = preset.outline_color
        tool.outline_width = preset.outline_width
        tool.over_grid = preset.over_grid
        tool.bend = float(getattr(preset, "bend", 0.0))

        # Apply layer-level shadow effect via the undoable command.
        layer = self._get_text_layer()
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
                self._tp_sync_effects_widgets(preset)
            except Exception:
                pass

        # Sync all UI widgets to match the new values
        self._sync_text_ui_from_tool()
        self._tsp_sync_sidebar()

    def _tp_sync_effects_widgets(self, preset: TextPreset) -> None:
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

    def _sync_text_ui_from_tool(self) -> None:
        """Update all text option widgets to match current tool values."""
        tool = self._text_tool

        self._text_content_edit.blockSignals(True)
        self._text_content_edit.setText(tool.pending_text)
        self._text_content_edit.blockSignals(False)

        self._text_open_on_place_cb.blockSignals(True)
        self._text_open_on_place_cb.setChecked(
            bool(getattr(tool, "open_content_on_placement", False))
        )
        self._text_open_on_place_cb.blockSignals(False)

        self._text_font_combo.blockSignals(True)
        self._text_font_combo.setCurrentFont(QFont(tool.font_family))
        self._text_font_combo.blockSignals(False)

        self._text_size_slider.blockSignals(True)
        self._text_size_slider.setValue(int(tool.font_size))
        self._text_size_slider.blockSignals(False)
        self._text_size_spin.blockSignals(True)
        self._text_size_spin.setValue(tool.font_size)
        self._text_size_spin.blockSignals(False)

        self._text_bold_cb.blockSignals(True)
        self._text_bold_cb.setChecked(tool.bold)
        self._text_bold_cb.blockSignals(False)

        self._text_italic_cb.blockSignals(True)
        self._text_italic_cb.setChecked(tool.italic)
        self._text_italic_cb.blockSignals(False)

        self._text_underline_cb.blockSignals(True)
        self._text_underline_cb.setChecked(tool.underline)
        self._text_underline_cb.blockSignals(False)

        update_color_btn(self._text_color_btn, QColor(tool.color))

        idx = self._text_align_combo.findData(tool.alignment)
        if idx >= 0:
            self._text_align_combo.blockSignals(True)
            self._text_align_combo.setCurrentIndex(idx)
            self._text_align_combo.blockSignals(False)

        self._text_opacity_slider.blockSignals(True)
        self._text_opacity_slider.setValue(int(tool.opacity * 100))
        self._text_opacity_slider.blockSignals(False)
        self._text_opacity_label.setText(f"{int(tool.opacity * 100)}%")

        rot_val = int(tool.rotation) % 360
        self._text_rot_slider.blockSignals(True)
        self._text_rot_slider.setValue(rot_val)
        self._text_rot_slider.blockSignals(False)
        self._text_rot_spin.blockSignals(True)
        self._text_rot_spin.setValue(rot_val)
        self._text_rot_spin.blockSignals(False)
        self._sync_text_rot_buttons(rot_val)

        bend_val = float(getattr(tool, "bend", 0.0))
        self._text_bend_slider.blockSignals(True)
        self._text_bend_slider.setValue(int(round(bend_val * 100)))
        self._text_bend_slider.blockSignals(False)
        self._text_bend_spin.blockSignals(True)
        self._text_bend_spin.setValue(bend_val)
        self._text_bend_spin.blockSignals(False)

        self._text_outline_cb.blockSignals(True)
        self._text_outline_cb.setChecked(tool.outline)
        self._text_outline_cb.blockSignals(False)
        self._text_outline_row.setEnabled(tool.outline)

        update_color_btn(self._text_ol_color_btn, QColor(tool.outline_color))

        self._text_ol_width_slider.blockSignals(True)
        self._text_ol_width_slider.setValue(int(tool.outline_width * 10))
        self._text_ol_width_slider.blockSignals(False)
        self._text_ol_width_spin.blockSignals(True)
        self._text_ol_width_spin.setValue(tool.outline_width)
        self._text_ol_width_spin.blockSignals(False)

        self._text_over_grid_cb.blockSignals(True)
        self._text_over_grid_cb.setChecked(tool.over_grid)
        self._text_over_grid_cb.blockSignals(False)

    def _on_text_preset_save(self) -> None:
        """Save current text settings as a named preset."""
        name, ok = QInputDialog.getText(
            self.dock, "Save Text Preset", "Preset name:"
        )
        if not ok or not name.strip():
            return
        name = name.strip()

        # Check if exists
        existing = list_text_presets()
        if name in existing:
            reply = QMessageBox.question(
                self.dock, "Overwrite Preset",
                f"Preset '{name}' already exists. Overwrite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        tool = self._text_tool
        layer = self._get_text_layer()
        def _lg(name_, default):
            return getattr(layer, name_, default) if layer is not None else default
        preset = TextPreset(
            name=name,
            font_family=tool.font_family,
            font_size=tool.font_size,
            bold=tool.bold,
            italic=tool.italic,
            underline=tool.underline,
            color=tool.color,
            alignment=tool.alignment,
            opacity=tool.opacity,
            rotation=tool.rotation,
            outline=tool.outline,
            outline_color=tool.outline_color,
            outline_width=tool.outline_width,
            over_grid=tool.over_grid,
            bend=float(getattr(tool, "bend", 0.0)),
            shadow_enabled=bool(_lg("shadow_enabled", False)),
            shadow_type=_lg("shadow_type", "outer"),
            shadow_color=_lg("shadow_color", "#000000"),
            shadow_opacity=float(_lg("shadow_opacity", 0.5)),
            shadow_angle=float(_lg("shadow_angle", 120.0)),
            shadow_distance=float(_lg("shadow_distance", 5.0)),
            shadow_spread=float(_lg("shadow_spread", 0.0)),
            shadow_size=float(_lg("shadow_size", 5.0)),
        )
        save_text_preset(preset)
        self._refresh_text_preset_combo()

        # Select the newly saved preset
        idx = self._text_preset_combo.findText(name)
        if idx >= 0:
            self._text_preset_combo.setCurrentIndex(idx)

    def _on_text_preset_delete(self) -> None:
        """Delete the selected preset."""
        name = self._text_preset_combo.currentText()
        if not name:
            return
        if is_builtin_text_preset(name):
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
        if reply == QMessageBox.StandardButton.Yes:
            delete_text_preset(name)
            self._refresh_text_preset_combo()

    # --- Preset sidebar ---

    def _tsp_on_toggle_sidebar(self, checked: bool) -> None:
        """Toggle the expanded preset browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._tsp_preset_sidebar:
                self._tsp_preset_sidebar = TextPresetSidebar(self.dock.window())
                self._tsp_preset_sidebar.preset_clicked.connect(
                    self._tsp_on_sidebar_preset_clicked,
                )
                self._tsp_preset_sidebar.closed.connect(
                    self._tsp_on_preset_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._tsp_preset_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._tsp_preset_sidebar, Qt.Orientation.Horizontal,
                )
            self._tsp_preset_sidebar.show()
            self._tsp_sync_sidebar()
        else:
            if self._tsp_preset_sidebar:
                self._tsp_preset_sidebar.hide()
            self.dock._restore_panel_width()

    def _tsp_sync_sidebar(self) -> None:
        """Update preset sidebar contents from disk."""
        if not self._tsp_preset_sidebar or not self._tsp_preset_sidebar.isVisible():
            return
        names = list_text_presets()
        selected = self._text_preset_combo.currentText() or None
        self._tsp_preset_sidebar.set_presets(names, selected)

    def _tsp_on_sidebar_preset_clicked(self, name: str) -> None:
        """Handle preset selection from the sidebar - load it."""
        idx = self._text_preset_combo.findText(name)
        if idx >= 0:
            self._text_preset_combo.setCurrentIndex(idx)
        self._on_text_preset_load()
        if self._tsp_preset_sidebar:
            self._tsp_preset_sidebar.set_selected(name)

    def _tsp_on_preset_sidebar_closed(self) -> None:
        """Handle preset sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_tsp_expand_btn"):
                self._tsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Rendering ---

    def _on_text_over_grid_changed(self, checked: bool) -> None:
        self._text_tool.over_grid = checked
        # Apply to ALL objects in the layer (not just selected)
        layer = self._text_tool._get_active_text_layer()
        if layer and layer.objects:
            from app.commands.text_commands import SetAllTextOverGridCommand
            cmd = SetAllTextOverGridCommand(layer, checked)
            self._text_tool._command_stack.execute(cmd)

    # --- Shadow (layer-level) ---

    def sync_shadow_from_layer(self) -> None:
        """Sync shadow widgets from the currently active TextLayer."""
        layer = self._get_text_layer()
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

    def _get_text_layer(self):
        """Return the currently active TextLayer, or None."""
        if self._text_tool is None:
            return None
        return self._text_tool._get_active_text_layer()

    def _apply_layer_effect(self, **changes) -> None:
        from app.commands.text_commands import EditTextLayerEffectsCommand
        layer = self._get_text_layer()
        if layer is None:
            return
        cmd = EditTextLayerEffectsCommand(layer, **changes)
        self._text_tool._command_stack.execute(cmd)

    def _on_shadow_toggled(self, checked: bool) -> None:
        self._shadow_container.setEnabled(checked)
        self._apply_layer_effect(shadow_enabled=checked)

    def _on_shadow_type(self, text: str) -> None:
        self._apply_layer_effect(shadow_type="inner" if text == "Inner" else "outer")

    def _on_shadow_color(self) -> None:
        layer = self._get_text_layer()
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
