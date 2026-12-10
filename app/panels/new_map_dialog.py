"""New Map dialog with live hex preview and preset management."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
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

from app.hex.hex_grid_config import MM_TO_PX, HexGridConfig
from app.hex.hex_grid_renderer import HexGridRenderer
from app.hex.hex_math import Layout, hex_corners, hex_to_pixel, offset_to_axial
from app.io.preset_manager import delete_preset, is_builtin_preset, list_presets, load_preset, save_preset

# Paper format dimensions in mm (width x height, portrait orientation)
PAPER_FORMATS = {
    # ISO 216
    "A0": (841.0, 1189.0),
    "A1": (594.0, 841.0),
    "A2": (420.0, 594.0),
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    # US / ANSI
    "Letter (8.5×11)": (215.9, 279.4),
    "Legal (8.5×14)": (215.9, 355.6),
    "Tabloid (11×17)": (279.4, 431.8),
    "ANSI C (17×22)": (431.8, 558.8),
    "ANSI D (22×34)": (558.8, 863.6),
    "ANSI E (34×44)": (863.6, 1117.6),
}


class HexPreviewWidget(QWidget):
    """Renders a small preview of hexes with current settings."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 300)
        self._config = HexGridConfig()
        self._renderer = HexGridRenderer()
        self._fill_color: QColor = QColor("#c3d89b")

    def set_config(self, config: HexGridConfig) -> None:
        self._config = config
        self.update()

    def set_fill_color(self, color: QColor) -> None:
        self._fill_color = QColor(color)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Background
        painter.fillRect(self.rect(), QColor("#e8e8e8"))

        # Create a preview config with small grid for display
        preview = replace(
            self._config,
            width=min(self._config.width, 4),
            height=min(self._config.height, 4),
        )

        # Compute bounds and scale to fit widget
        layout = preview.create_layout()
        bounds = preview.get_effective_bounds()
        if bounds.isEmpty():
            painter.end()
            return

        # Scale to fit with margin
        margin = 20
        available_w = self.width() - margin * 2
        available_h = self.height() - margin * 2
        if available_w <= 0 or available_h <= 0:
            painter.end()
            return

        scale_x = available_w / bounds.width()
        scale_y = available_h / bounds.height()
        scale = min(scale_x, scale_y)

        # Center in widget
        scaled_w = bounds.width() * scale
        scaled_h = bounds.height() * scale
        offset_x = (self.width() - scaled_w) / 2 - bounds.x() * scale
        offset_y = (self.height() - scaled_h) / 2 - bounds.y() * scale

        painter.translate(offset_x, offset_y)
        painter.scale(scale, scale)

        viewport = bounds.adjusted(
            -preview.hex_size, -preview.hex_size,
            preview.hex_size, preview.hex_size,
        )

        # Draw light gray background for the map area
        painter.fillRect(bounds, QColor("#d0d0d0"))

        # Half-hex clipping
        if preview.half_hexes:
            painter.setClipRect(preview.get_half_hex_bounds())

        # 1. Border fill first (fills outer border strip, same as canvas render order)
        self._renderer.paint_border_fill(painter, layout, preview)

        # 2. Fill color for each hex (on top of border fill, clipped to map bounds)
        if self._fill_color.isValid():
            painter.save()
            painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._fill_color)
            # Use get_all_hexes so the staggered-edge extras are previewed too.
            for hex_axial in preview.get_all_hexes():
                corners = hex_corners(layout, hex_axial)
                polygon = QPolygonF([QPointF(c[0], c[1]) for c in corners])
                painter.drawPolygon(polygon)
            painter.restore()

        # 3. Grid overlay (hex lines, dots, coordinates)
        self._renderer.paint(painter, viewport, layout, preview)
        painter.end()


class NewMapDialog(QDialog):
    """Dialog for creating a new map or editing visual grid settings."""

    def __init__(self, parent=None, settings_only: bool = False):
        super().__init__(parent)
        self._settings_only = settings_only
        self._fill_color = QColor("#c3d89b")
        # Base config holds the fields that the dialog UI does NOT
        # expose (canvas_bg_color, show_grid, global_lighting_*,
        # grain_*).  It is replaced by _apply_config() when a preset
        # or the current project's config is loaded, and re-applied in
        # _build_config() so those fields survive the UI round-trip.
        self._base_config = HexGridConfig()
        self.setWindowTitle("Map Settings" if settings_only else "New Map")
        self.setMinimumSize(1050, 780)

        # Outer layout: content + buttons
        outer_layout = QVBoxLayout(self)

        # Main layout: settings columns left, preview right
        main_layout = QHBoxLayout()

        # Settings in three columns
        settings_columns = QHBoxLayout()
        settings_columns.setSpacing(8)

        # --- LEFT COLUMN: Presets, Paper Format, Grid ---
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        # Presets
        preset_group = QGroupBox("Presets")
        preset_layout = QVBoxLayout(preset_group)

        self._preset_combo = QComboBox()
        self._refresh_presets()
        preset_layout.addWidget(self._preset_combo)

        preset_btn_layout = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.clicked.connect(self._on_load_preset)
        preset_btn_layout.addWidget(load_btn)

        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self._on_save_preset)
        preset_btn_layout.addWidget(save_btn)

        delete_btn = QPushButton("Delete")
        delete_btn.clicked.connect(self._on_delete_preset)
        preset_btn_layout.addWidget(delete_btn)

        preset_layout.addLayout(preset_btn_layout)
        left_col.addWidget(preset_group)

        if settings_only:
            preset_group.setEnabled(False)

        # Paper Format
        paper_group = QGroupBox("Paper Format")
        paper_form = QFormLayout(paper_group)

        self._paper_format_combo = QComboBox()
        for name in PAPER_FORMATS:
            self._paper_format_combo.addItem(name)
        self._paper_format_combo.setCurrentText("A4")
        paper_form.addRow("Format:", self._paper_format_combo)

        self._paper_orient_combo = QComboBox()
        self._paper_orient_combo.addItem("Portrait")
        self._paper_orient_combo.addItem("Landscape")
        self._paper_orient_combo.setCurrentIndex(1)  # Default: Landscape
        paper_form.addRow("Orientation:", self._paper_orient_combo)

        self._paper_margin_spin = QDoubleSpinBox()
        self._paper_margin_spin.setRange(0.0, 50.0)
        self._paper_margin_spin.setSingleStep(1.0)
        self._paper_margin_spin.setValue(10.0)
        self._paper_margin_spin.setSuffix(" mm")
        paper_form.addRow("Margin:", self._paper_margin_spin)

        apply_paper_btn = QPushButton("Set Map to Paper Format")
        apply_paper_btn.clicked.connect(self._on_apply_paper_format)
        paper_form.addRow(apply_paper_btn)

        left_col.addWidget(paper_group)

        if settings_only:
            paper_group.setEnabled(False)

        # Grid
        grid_group = QGroupBox("Grid")
        grid_form = QFormLayout(grid_group)

        self._hex_size_spin = QDoubleSpinBox()
        self._hex_size_spin.setRange(5.0, 50.0)
        self._hex_size_spin.setSingleStep(0.5)
        self._hex_size_spin.setValue(19.0)
        self._hex_size_spin.setSuffix(" mm")
        grid_form.addRow("Hex Size:", self._hex_size_spin)

        self._width_spin = QSpinBox()
        self._width_spin.setRange(1, 100)
        self._width_spin.setValue(20)
        grid_form.addRow("Columns (Width):", self._width_spin)

        # Anchor combo: which side gets added-to / removed-from on width change.
        # Only meaningful in settings_only mode (resizing an existing map).
        self._col_anchor_combo = QComboBox()
        self._col_anchor_combo.addItem("Add/Remove on Right", "right")
        self._col_anchor_combo.addItem("Add/Remove on Left", "left")
        self._col_anchor_combo.setToolTip(
            "When resizing, choose whether new columns appear on the right "
            "(default) or left side of the map. Existing content shifts "
            "accordingly."
        )

        self._height_spin = QSpinBox()
        self._height_spin.setRange(1, 100)
        self._height_spin.setValue(20)
        grid_form.addRow("Rows (Height):", self._height_spin)

        self._row_anchor_combo = QComboBox()
        self._row_anchor_combo.addItem("Add/Remove on Bottom", "bottom")
        self._row_anchor_combo.addItem("Add/Remove on Top", "top")
        self._row_anchor_combo.setToolTip(
            "When resizing, choose whether new rows appear on the bottom "
            "(default) or top of the map. Existing content shifts accordingly."
        )

        if settings_only:
            grid_form.addRow("Column Side:", self._col_anchor_combo)
            grid_form.addRow("Row Side:", self._row_anchor_combo)

        self._orientation_combo = QComboBox()
        self._orientation_combo.addItem("Upright (Pointy-Top)", "pointy")
        self._orientation_combo.addItem("Flat (Flat-Top)", "flat")
        self._orientation_combo.setCurrentIndex(1)  # Default: flat
        grid_form.addRow("Orientation:", self._orientation_combo)

        self._first_row_combo = QComboBox()
        self._first_row_combo.addItem("Offset Down (Even)", "even")
        self._first_row_combo.addItem("Offset Up (Odd)", "odd")
        grid_form.addRow("First Row:", self._first_row_combo)

        self._staggered_edge_cb = QCheckBox("Staggered edge")
        self._staggered_edge_cb.setToolTip(
            "Every other column (Flat-Top) or row (Pointy-Top) gets one "
            "extra hex at its end, producing the classic 'staggered' map "
            "outline used in many wargames.\n\n"
            "Flat-Top + Offset Up   -> extra hex on columns 1, 3, 5, …\n"
            "Flat-Top + Offset Down -> extra hex on columns 2, 4, 6, …\n"
            "Pointy-Top + Offset Up   -> extra hex on rows 1, 3, 5, …\n"
            "Pointy-Top + Offset Down -> extra hex on rows 2, 4, 6, …"
        )
        grid_form.addRow(self._staggered_edge_cb)

        left_col.addWidget(grid_group)

        if settings_only:
            self._hex_size_spin.setEnabled(False)
            self._orientation_combo.setEnabled(False)
            self._first_row_combo.setEnabled(False)

        left_col.addStretch()
        settings_columns.addLayout(left_col)

        # --- MIDDLE COLUMN: Lines, Center Dots, Coordinates ---
        mid_col = QVBoxLayout()
        mid_col.setSpacing(8)

        # Lines
        lines_group = QGroupBox("Lines")
        lines_form = QFormLayout(lines_group)

        self._grid_style_combo = QComboBox()
        self._grid_style_combo.addItem("Full Lines", "lines")
        self._grid_style_combo.addItem("Crossings Only", "crossings")
        lines_form.addRow("Style:", self._grid_style_combo)

        self._line_width_spin = QDoubleSpinBox()
        self._line_width_spin.setRange(0.5, 10.0)
        self._line_width_spin.setSingleStep(0.5)
        self._line_width_spin.setValue(1.0)
        lines_form.addRow("Line Width:", self._line_width_spin)

        self._edge_color = QColor(0, 0, 0)
        self._edge_color_btn = QPushButton()
        self._edge_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._edge_color_btn, self._edge_color)
        self._edge_color_btn.clicked.connect(lambda: self._pick_color("edge"))
        lines_form.addRow("Edge Color:", self._edge_color_btn)

        self._grid_opacity_spin = QSpinBox()
        self._grid_opacity_spin.setRange(0, 100)
        self._grid_opacity_spin.setSingleStep(5)
        self._grid_opacity_spin.setValue(100)
        self._grid_opacity_spin.setSuffix(" %")
        lines_form.addRow("Opacity:", self._grid_opacity_spin)

        mid_col.addWidget(lines_group)

        # Center Dots
        dots_group = QGroupBox("Center Dots")
        dots_form = QFormLayout(dots_group)

        self._show_dots_cb = QCheckBox("Show")
        dots_form.addRow(self._show_dots_cb)

        self._dot_size_spin = QDoubleSpinBox()
        self._dot_size_spin.setRange(1.0, 10.0)
        self._dot_size_spin.setSingleStep(0.5)
        self._dot_size_spin.setValue(3.0)
        self._dot_size_spin.setEnabled(False)
        dots_form.addRow("Size:", self._dot_size_spin)

        self._dot_color = QColor(0, 0, 0)
        self._dot_color_btn = QPushButton()
        self._dot_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._dot_color_btn, self._dot_color)
        self._dot_color_btn.clicked.connect(lambda: self._pick_color("dot"))
        self._dot_color_btn.setEnabled(False)
        dots_form.addRow("Color:", self._dot_color_btn)

        self._dot_outline_cb = QCheckBox("Outline")
        self._dot_outline_cb.setEnabled(False)
        dots_form.addRow(self._dot_outline_cb)

        self._dot_outline_width_spin = QDoubleSpinBox()
        self._dot_outline_width_spin.setRange(0.5, 10.0)
        self._dot_outline_width_spin.setSingleStep(0.5)
        self._dot_outline_width_spin.setValue(1.0)
        self._dot_outline_width_spin.setEnabled(False)
        dots_form.addRow("Outline Width:", self._dot_outline_width_spin)

        self._dot_outline_color = QColor(255, 255, 255)
        self._dot_outline_color_btn = QPushButton()
        self._dot_outline_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._dot_outline_color_btn, self._dot_outline_color)
        self._dot_outline_color_btn.clicked.connect(lambda: self._pick_color("dot_outline"))
        self._dot_outline_color_btn.setEnabled(False)
        dots_form.addRow("Outline Color:", self._dot_outline_color_btn)

        self._dot_opacity_spin = QSpinBox()
        self._dot_opacity_spin.setRange(0, 100)
        self._dot_opacity_spin.setSingleStep(5)
        self._dot_opacity_spin.setValue(100)
        self._dot_opacity_spin.setSuffix(" %")
        self._dot_opacity_spin.setEnabled(False)
        dots_form.addRow("Opacity:", self._dot_opacity_spin)

        self._show_dots_cb.toggled.connect(self._dot_size_spin.setEnabled)
        self._show_dots_cb.toggled.connect(self._dot_color_btn.setEnabled)
        self._show_dots_cb.toggled.connect(self._dot_outline_cb.setEnabled)
        self._show_dots_cb.toggled.connect(self._dot_opacity_spin.setEnabled)
        self._show_dots_cb.toggled.connect(self._on_dots_toggled)
        self._dot_outline_cb.toggled.connect(self._on_dot_outline_toggled)

        mid_col.addWidget(dots_group)

        # Coordinates
        coords_group = QGroupBox("Coordinates")
        coords_form = QFormLayout(coords_group)

        self._show_coords_cb = QCheckBox("Show")
        coords_form.addRow(self._show_coords_cb)

        self._coord_pos_combo = QComboBox()
        self._coord_pos_combo.addItem("Top", "top")
        self._coord_pos_combo.addItem("Bottom", "bottom")
        self._coord_pos_combo.setEnabled(False)
        coords_form.addRow("Position:", self._coord_pos_combo)

        self._coord_offset_spin = QDoubleSpinBox()
        self._coord_offset_spin.setRange(-0.5, 0.5)
        self._coord_offset_spin.setSingleStep(0.05)
        self._coord_offset_spin.setValue(0.0)
        self._coord_offset_spin.setEnabled(False)
        coords_form.addRow("Y-Offset:", self._coord_offset_spin)

        self._coord_offset_x_spin = QDoubleSpinBox()
        self._coord_offset_x_spin.setRange(-0.5, 0.5)
        self._coord_offset_x_spin.setSingleStep(0.05)
        self._coord_offset_x_spin.setValue(0.0)
        self._coord_offset_x_spin.setEnabled(False)
        coords_form.addRow("X-Offset:", self._coord_offset_x_spin)

        self._coord_rotation_combo = QComboBox()
        self._coord_rotation_combo.addItem("None", 0)
        self._coord_rotation_combo.addItem("90° Right", 90)
        self._coord_rotation_combo.addItem("180°", 180)
        self._coord_rotation_combo.addItem("90° Left", 270)
        self._coord_rotation_combo.setEnabled(False)
        coords_form.addRow("Rotation:", self._coord_rotation_combo)

        self._coord_format_combo = QComboBox()
        self._coord_format_combo.addItem("0101", "numeric")
        self._coord_format_combo.addItem("01.01", "numeric_dot")
        self._coord_format_combo.addItem("A1", "letter")
        self._coord_format_combo.addItem(
            "A1, B1 … Z1, AA1, BB1 … ZZ1", "letter_rep",
        )
        self._coord_format_combo.addItem("1,1", "plain")
        self._coord_format_combo.setCurrentIndex(1)  # Default: 01.01
        self._coord_format_combo.setEnabled(False)
        coords_form.addRow("Format:", self._coord_format_combo)

        self._coord_font_scale_spin = QSpinBox()
        self._coord_font_scale_spin.setRange(5, 50)
        self._coord_font_scale_spin.setSingleStep(1)
        self._coord_font_scale_spin.setValue(18)
        self._coord_font_scale_spin.setSuffix(" %")
        self._coord_font_scale_spin.setEnabled(False)
        coords_form.addRow("Font Size:", self._coord_font_scale_spin)

        self._coord_start_one_cb = QCheckBox("Start at 1")
        self._coord_start_one_cb.setEnabled(False)
        coords_form.addRow(self._coord_start_one_cb)

        self._coord_opacity_spin = QSpinBox()
        self._coord_opacity_spin.setRange(0, 100)
        self._coord_opacity_spin.setSingleStep(5)
        self._coord_opacity_spin.setValue(100)
        self._coord_opacity_spin.setSuffix(" %")
        self._coord_opacity_spin.setEnabled(False)
        coords_form.addRow("Opacity:", self._coord_opacity_spin)

        # --- Coordinate stroke (outline around glyphs) -------------------
        self._coord_stroke_cb = QCheckBox("Stroke")
        self._coord_stroke_cb.setToolTip(
            "Draw a stroke (outline) around each coordinate label so it stays\n"
            "readable against any background colour."
        )
        self._coord_stroke_cb.setEnabled(False)
        coords_form.addRow(self._coord_stroke_cb)

        self._coord_stroke_color = QColor(255, 255, 255)
        self._coord_stroke_color_btn = QPushButton()
        self._coord_stroke_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._coord_stroke_color_btn, self._coord_stroke_color)
        self._coord_stroke_color_btn.clicked.connect(lambda: self._pick_color("coord_stroke"))
        self._coord_stroke_color_btn.setEnabled(False)
        coords_form.addRow("Stroke Color:", self._coord_stroke_color_btn)

        self._coord_stroke_width_spin = QDoubleSpinBox()
        self._coord_stroke_width_spin.setRange(0.1, 10.0)
        self._coord_stroke_width_spin.setSingleStep(0.1)
        self._coord_stroke_width_spin.setDecimals(1)
        self._coord_stroke_width_spin.setValue(2.0)
        self._coord_stroke_width_spin.setSuffix(" px")
        self._coord_stroke_width_spin.setEnabled(False)
        coords_form.addRow("Stroke Width:", self._coord_stroke_width_spin)

        self._show_coords_cb.toggled.connect(self._coord_pos_combo.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_offset_spin.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_offset_x_spin.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_rotation_combo.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_format_combo.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_font_scale_spin.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_start_one_cb.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_opacity_spin.setEnabled)
        self._show_coords_cb.toggled.connect(self._coord_stroke_cb.setEnabled)
        # The stroke sub-widgets follow BOTH the "show coords" toggle AND
        # the stroke checkbox — hide colour/width when stroke is off.
        def _sync_stroke_widgets(_=None):
            on = self._show_coords_cb.isChecked() and self._coord_stroke_cb.isChecked()
            self._coord_stroke_color_btn.setEnabled(on)
            self._coord_stroke_width_spin.setEnabled(on)
        self._show_coords_cb.toggled.connect(_sync_stroke_widgets)
        self._coord_stroke_cb.toggled.connect(_sync_stroke_widgets)

        mid_col.addWidget(coords_group)
        mid_col.addStretch()
        settings_columns.addLayout(mid_col)

        # --- RIGHT COLUMN: Border, Megahexes, Fill Color ---
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        # Border / Half Hexes
        border_group = QGroupBox("Border / Edges")
        border_form = QFormLayout(border_group)

        self._half_hexes_cb = QCheckBox("Half Hexes (tileable)")
        border_form.addRow(self._half_hexes_cb)

        self._show_border_cb = QCheckBox("Show Border")
        border_form.addRow(self._show_border_cb)

        self._border_color = QColor(0, 0, 0)
        self._border_color_btn = QPushButton()
        self._border_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._border_color_btn, self._border_color)
        self._border_color_btn.clicked.connect(lambda: self._pick_color("border"))
        self._border_color_btn.setEnabled(False)
        border_form.addRow("Color:", self._border_color_btn)

        self._border_margin_spin = QDoubleSpinBox()
        self._border_margin_spin.setRange(0.0, 150.0)
        self._border_margin_spin.setSingleStep(0.5)
        self._border_margin_spin.setValue(2.0)
        self._border_margin_spin.setSuffix(" mm")
        self._border_margin_spin.setEnabled(False)
        border_form.addRow("Margin:", self._border_margin_spin)

        self._border_fill_cb = QCheckBox("Fill")
        self._border_fill_cb.setEnabled(False)
        border_form.addRow(self._border_fill_cb)

        # Fill mode: "Color" uses the colour button; "Texture" uses a
        # texture picked from the texture library (with a Zoom slider).
        # The widgets of the inactive mode are greyed out.
        self._border_fill_mode_combo = QComboBox()
        self._border_fill_mode_combo.addItems(["Color", "Texture"])
        self._border_fill_mode_combo.setEnabled(False)
        self._border_fill_mode_combo.currentTextChanged.connect(
            self._on_border_fill_mode_changed,
        )
        border_form.addRow("Fill Mode:", self._border_fill_mode_combo)

        self._border_fill_color = QColor(255, 255, 255)
        self._border_fill_color_btn = QPushButton()
        self._border_fill_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._border_fill_color_btn, self._border_fill_color)
        self._border_fill_color_btn.clicked.connect(lambda: self._pick_color("border_fill"))
        self._border_fill_color_btn.setEnabled(False)
        border_form.addRow("Fill Color:", self._border_fill_color_btn)

        # Texture picker row: short id/name label + "Choose…" button.
        self._border_fill_texture_id = ""
        tex_row = QHBoxLayout()
        self._border_fill_texture_label = QLabel("(none)")
        self._border_fill_texture_label.setMinimumWidth(100)
        tex_row.addWidget(self._border_fill_texture_label, stretch=1)
        self._border_fill_texture_btn = QPushButton("Choose…")
        self._border_fill_texture_btn.setEnabled(False)
        self._border_fill_texture_btn.clicked.connect(self._on_pick_border_fill_texture)
        tex_row.addWidget(self._border_fill_texture_btn)
        tex_row_widget = QWidget()
        tex_row_widget.setLayout(tex_row)
        tex_row.setContentsMargins(0, 0, 0, 0)
        border_form.addRow("Fill Texture:", tex_row_widget)

        # Texture zoom: slider + spin pair, synced both ways.
        # Slider range 5..1000 maps to 0.05..10.00 (× 100).
        zoom_row = QHBoxLayout()
        zoom_row.setContentsMargins(0, 0, 0, 0)
        self._border_fill_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._border_fill_tex_zoom_slider.setRange(5, 1000)
        self._border_fill_tex_zoom_slider.setValue(100)
        self._border_fill_tex_zoom_slider.setEnabled(False)
        self._border_fill_tex_zoom_slider.valueChanged.connect(
            self._on_border_fill_tex_zoom_slider,
        )
        zoom_row.addWidget(self._border_fill_tex_zoom_slider, stretch=1)
        self._border_fill_tex_zoom_spin = QDoubleSpinBox()
        self._border_fill_tex_zoom_spin.setRange(0.05, 10.0)
        self._border_fill_tex_zoom_spin.setSingleStep(0.05)
        self._border_fill_tex_zoom_spin.setDecimals(2)
        self._border_fill_tex_zoom_spin.setValue(1.0)
        self._border_fill_tex_zoom_spin.setFixedWidth(65)
        self._border_fill_tex_zoom_spin.setEnabled(False)
        self._border_fill_tex_zoom_spin.valueChanged.connect(
            self._on_border_fill_tex_zoom_spin,
        )
        zoom_row.addWidget(self._border_fill_tex_zoom_spin)
        zoom_row_widget = QWidget()
        zoom_row_widget.setLayout(zoom_row)
        border_form.addRow("Texture Zoom:", zoom_row_widget)

        self._show_border_cb.toggled.connect(self._on_border_toggled)
        self._border_fill_cb.toggled.connect(self._on_border_fill_toggled)
        self._half_hexes_cb.toggled.connect(self._on_half_hexes_toggled)

        right_col.addWidget(border_group)

        # Megahexes
        megahex_group = QGroupBox("Megahexes")
        megahex_form = QFormLayout(megahex_group)

        self._megahex_cb = QCheckBox("Enable Megahexes")
        megahex_form.addRow(self._megahex_cb)

        _spin_h = self._hex_size_spin.sizeHint().height()

        self._megahex_radius_spin = QSpinBox()
        self._megahex_radius_spin.setRange(1, 10)
        self._megahex_radius_spin.setValue(1)
        self._megahex_radius_spin.setMinimumHeight(_spin_h)
        self._megahex_radius_spin.setEnabled(False)
        megahex_form.addRow("Radius:", self._megahex_radius_spin)

        self._megahex_mode_combo = QComboBox()
        self._megahex_mode_combo.addItem("Hex Edges", "hex_edges")
        self._megahex_mode_combo.addItem("Geometric", "geometric")
        self._megahex_mode_combo.setMinimumHeight(_spin_h)
        self._megahex_mode_combo.setEnabled(False)
        megahex_form.addRow("Mode:", self._megahex_mode_combo)

        self._megahex_color = QColor(100, 100, 100)
        self._megahex_color_btn = QPushButton()
        self._megahex_color_btn.setFixedSize(40, 25)
        self._update_color_btn(self._megahex_color_btn, self._megahex_color)
        self._megahex_color_btn.clicked.connect(lambda: self._pick_color("megahex"))
        self._megahex_color_btn.setEnabled(False)
        megahex_form.addRow("Color:", self._megahex_color_btn)

        self._megahex_width_spin = QDoubleSpinBox()
        self._megahex_width_spin.setRange(1.0, 10.0)
        self._megahex_width_spin.setSingleStep(0.5)
        self._megahex_width_spin.setValue(3.0)
        self._megahex_width_spin.setMinimumHeight(_spin_h)
        self._megahex_width_spin.setEnabled(False)
        megahex_form.addRow("Width:", self._megahex_width_spin)

        self._megahex_offset_q_spin = QSpinBox()
        self._megahex_offset_q_spin.setRange(-20, 20)
        self._megahex_offset_q_spin.setValue(0)
        self._megahex_offset_q_spin.setMinimumHeight(_spin_h)
        self._megahex_offset_q_spin.setEnabled(False)
        megahex_form.addRow("Offset Q:", self._megahex_offset_q_spin)

        self._megahex_offset_r_spin = QSpinBox()
        self._megahex_offset_r_spin.setRange(-20, 20)
        self._megahex_offset_r_spin.setValue(0)
        self._megahex_offset_r_spin.setMinimumHeight(_spin_h)
        self._megahex_offset_r_spin.setEnabled(False)
        megahex_form.addRow("Offset R:", self._megahex_offset_r_spin)

        self._megahex_opacity_spin = QSpinBox()
        self._megahex_opacity_spin.setRange(0, 100)
        self._megahex_opacity_spin.setSingleStep(5)
        self._megahex_opacity_spin.setValue(100)
        self._megahex_opacity_spin.setSuffix(" %")
        self._megahex_opacity_spin.setMinimumHeight(_spin_h)
        self._megahex_opacity_spin.setEnabled(False)
        megahex_form.addRow("Opacity:", self._megahex_opacity_spin)

        # Connect enable/disable
        self._megahex_cb.toggled.connect(self._megahex_radius_spin.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_mode_combo.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_color_btn.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_width_spin.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_offset_q_spin.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_offset_r_spin.setEnabled)
        self._megahex_cb.toggled.connect(self._megahex_opacity_spin.setEnabled)

        right_col.addWidget(megahex_group)

        # Fill Color (only for new map, not settings)
        if not settings_only:
            fill_group = QGroupBox("Fill Color")
            fill_form = QFormLayout(fill_group)

            self._fill_color_btn = QPushButton()
            self._fill_color_btn.setFixedSize(40, 25)
            self._update_color_btn(self._fill_color_btn, self._fill_color)
            self._fill_color_btn.clicked.connect(lambda: self._pick_color("fill"))
            fill_form.addRow("Color:", self._fill_color_btn)

            right_col.addWidget(fill_group)

        right_col.addStretch()

        settings_columns.addLayout(right_col)

        main_layout.addLayout(settings_columns, stretch=0)

        # Right: preview
        right_layout = QVBoxLayout()
        preview_label = QLabel("Preview")
        preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(preview_label)

        self._preview = HexPreviewWidget()
        right_layout.addWidget(self._preview, stretch=1)

        # Map size info
        self._size_info_label = QLabel()
        self._size_info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(self._size_info_label)

        self._size_warning_label = QLabel()
        self._size_warning_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._size_warning_label.setStyleSheet("color: #d05030; font-weight: bold;")
        self._size_warning_label.setWordWrap(True)
        self._size_warning_label.hide()
        right_layout.addWidget(self._size_warning_label)

        main_layout.addLayout(right_layout, stretch=1)

        outer_layout.addLayout(main_layout, stretch=1)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = button_box.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Apply" if settings_only else "OK")
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        outer_layout.addWidget(button_box)

        # Connect all signals to update preview
        self._hex_size_spin.valueChanged.connect(self._update_preview)
        self._width_spin.valueChanged.connect(self._update_preview)
        self._height_spin.valueChanged.connect(self._update_preview)
        self._orientation_combo.currentIndexChanged.connect(self._update_preview)
        self._first_row_combo.currentIndexChanged.connect(self._update_preview)
        self._grid_style_combo.currentIndexChanged.connect(self._update_preview)
        self._line_width_spin.valueChanged.connect(self._update_preview)
        self._show_dots_cb.toggled.connect(self._update_preview)
        self._dot_size_spin.valueChanged.connect(self._update_preview)
        self._dot_outline_cb.toggled.connect(self._update_preview)
        self._dot_outline_width_spin.valueChanged.connect(self._update_preview)
        self._show_coords_cb.toggled.connect(self._update_preview)
        self._coord_pos_combo.currentIndexChanged.connect(self._update_preview)
        self._coord_format_combo.currentIndexChanged.connect(self._update_preview)
        self._coord_offset_spin.valueChanged.connect(self._update_preview)
        self._coord_offset_x_spin.valueChanged.connect(self._update_preview)
        self._coord_rotation_combo.currentIndexChanged.connect(self._update_preview)
        self._coord_font_scale_spin.valueChanged.connect(self._update_preview)
        self._coord_start_one_cb.toggled.connect(self._update_preview)
        self._half_hexes_cb.toggled.connect(self._update_preview)
        self._staggered_edge_cb.toggled.connect(self._update_preview)
        self._show_border_cb.toggled.connect(self._update_preview)
        self._border_margin_spin.valueChanged.connect(self._update_preview)
        self._border_fill_cb.toggled.connect(self._update_preview)
        self._megahex_cb.toggled.connect(self._update_preview)
        self._megahex_radius_spin.valueChanged.connect(self._update_preview)
        self._megahex_mode_combo.currentIndexChanged.connect(self._update_preview)
        self._megahex_width_spin.valueChanged.connect(self._update_preview)
        self._megahex_offset_q_spin.valueChanged.connect(self._update_preview)
        self._megahex_offset_r_spin.valueChanged.connect(self._update_preview)
        self._megahex_opacity_spin.valueChanged.connect(self._update_preview)
        self._grid_opacity_spin.valueChanged.connect(self._update_preview)
        self._dot_opacity_spin.valueChanged.connect(self._update_preview)
        self._coord_opacity_spin.valueChanged.connect(self._update_preview)
        self._coord_stroke_cb.toggled.connect(self._update_preview)
        self._coord_stroke_width_spin.valueChanged.connect(self._update_preview)

        # Initial preview
        self._update_preview()

    # --- Config build / apply ---

    def _build_config(self) -> HexGridConfig:
        """Build a HexGridConfig from current dialog values.

        Fields NOT exposed by the dialog UI (canvas_bg_color, show_grid,
        global_lighting_*, grain_*) are preserved from
        ``self._base_config`` so loading a preset — or editing an
        existing project — keeps those settings intact.
        """
        hex_size_mm = self._hex_size_spin.value()
        hex_size_px = HexGridConfig.mm_to_pixel_size(hex_size_mm)
        base = self._base_config

        return HexGridConfig(
            hex_size=hex_size_px,
            hex_size_mm=hex_size_mm,
            width=self._width_spin.value(),
            height=self._height_spin.value(),
            orientation=self._orientation_combo.currentData(),
            line_width=self._line_width_spin.value(),
            edge_color=QColor(self._edge_color),
            show_center_dots=self._show_dots_cb.isChecked(),
            show_coordinates=self._show_coords_cb.isChecked(),
            first_row_offset=self._first_row_combo.currentData(),
            center_dot_size=self._dot_size_spin.value(),
            center_dot_color=QColor(self._dot_color),
            coord_position=self._coord_pos_combo.currentData(),
            coord_format=self._coord_format_combo.currentData(),
            coord_offset_y=self._coord_offset_spin.value(),
            coord_offset_x=self._coord_offset_x_spin.value(),
            coord_rotation=int(self._coord_rotation_combo.currentData()),
            coord_font_scale=self._coord_font_scale_spin.value(),
            coord_start_one=self._coord_start_one_cb.isChecked(),
            coord_stroke_enabled=self._coord_stroke_cb.isChecked(),
            coord_stroke_color=QColor(self._coord_stroke_color),
            coord_stroke_width=float(self._coord_stroke_width_spin.value()),
            show_border=self._show_border_cb.isChecked(),
            border_color=QColor(self._border_color),
            border_margin=self._border_margin_spin.value(),
            border_fill=self._border_fill_cb.isChecked(),
            border_fill_color=QColor(self._border_fill_color),
            border_fill_mode=(
                "texture"
                if self._border_fill_mode_combo.currentText() == "Texture"
                else "color"
            ),
            border_fill_texture_id=self._border_fill_texture_id,
            border_fill_texture_zoom=self._border_fill_tex_zoom_spin.value(),
            half_hexes=self._half_hexes_cb.isChecked(),
            staggered_edge=self._staggered_edge_cb.isChecked(),
            grid_style=self._grid_style_combo.currentData(),
            center_dot_outline=self._dot_outline_cb.isChecked(),
            center_dot_outline_width=self._dot_outline_width_spin.value(),
            center_dot_outline_color=QColor(self._dot_outline_color),
            grid_opacity=self._grid_opacity_spin.value(),
            center_dot_opacity=self._dot_opacity_spin.value(),
            coord_opacity=self._coord_opacity_spin.value(),
            megahex_opacity=self._megahex_opacity_spin.value(),
            megahex_enabled=self._megahex_cb.isChecked(),
            megahex_radius=self._megahex_radius_spin.value(),
            megahex_mode=self._megahex_mode_combo.currentData(),
            megahex_color=QColor(self._megahex_color),
            megahex_width=self._megahex_width_spin.value(),
            megahex_offset_q=self._megahex_offset_q_spin.value(),
            megahex_offset_r=self._megahex_offset_r_spin.value(),
            default_fill_color=self._fill_color.name() if not self._settings_only else "",
            # Preserve fields NOT exposed by this dialog's UI — they
            # are set by other dialogs (View menu, Global Lighting) but
            # saved WITH the preset, so they must survive the round-trip.
            canvas_bg_color=QColor(base.canvas_bg_color),
            show_grid=base.show_grid,
            global_lighting_enabled=base.global_lighting_enabled,
            global_lighting_color=QColor(base.global_lighting_color),
            global_lighting_opacity=base.global_lighting_opacity,
            grain_enabled=base.grain_enabled,
            grain_intensity=base.grain_intensity,
            grain_scale=base.grain_scale,
            grain_monochrome=base.grain_monochrome,
            grain_seed=base.grain_seed,
        )

    def _apply_config(self, config: HexGridConfig) -> None:
        """Populate all UI widgets from a HexGridConfig.

        Also stores the config as ``self._base_config`` so that non-UI
        fields (canvas_bg_color, show_grid, global_lighting_*, grain_*)
        survive the round-trip when _build_config() is called on OK.
        """
        self._base_config = config
        self._hex_size_spin.setValue(config.hex_size_mm)
        self._width_spin.setValue(config.width)
        self._height_spin.setValue(config.height)

        # Orientation combo
        idx = self._orientation_combo.findData(config.orientation)
        if idx >= 0:
            self._orientation_combo.setCurrentIndex(idx)

        # First row combo
        idx = self._first_row_combo.findData(config.first_row_offset)
        if idx >= 0:
            self._first_row_combo.setCurrentIndex(idx)

        self._line_width_spin.setValue(config.line_width)

        self._edge_color = QColor(config.edge_color)
        self._update_color_btn(self._edge_color_btn, self._edge_color)

        self._show_dots_cb.setChecked(config.show_center_dots)
        self._dot_size_spin.setValue(config.center_dot_size)
        self._dot_color = QColor(config.center_dot_color)
        self._update_color_btn(self._dot_color_btn, self._dot_color)

        self._show_coords_cb.setChecked(config.show_coordinates)

        idx = self._coord_pos_combo.findData(config.coord_position)
        if idx >= 0:
            self._coord_pos_combo.setCurrentIndex(idx)

        self._coord_offset_spin.setValue(config.coord_offset_y)
        self._coord_offset_x_spin.setValue(getattr(config, "coord_offset_x", 0.0))
        rot_idx = self._coord_rotation_combo.findData(int(getattr(config, "coord_rotation", 0)))
        if rot_idx >= 0:
            self._coord_rotation_combo.setCurrentIndex(rot_idx)
        self._coord_font_scale_spin.setValue(config.coord_font_scale)
        self._coord_start_one_cb.setChecked(config.coord_start_one)
        self._coord_stroke_cb.setChecked(bool(getattr(config, "coord_stroke_enabled", False)))
        self._coord_stroke_color = QColor(getattr(config, "coord_stroke_color", QColor(255, 255, 255)))
        self._update_color_btn(self._coord_stroke_color_btn, self._coord_stroke_color)
        self._coord_stroke_width_spin.setValue(float(getattr(config, "coord_stroke_width", 2.0)))

        idx = self._coord_format_combo.findData(config.coord_format)
        if idx >= 0:
            self._coord_format_combo.setCurrentIndex(idx)

        idx = self._grid_style_combo.findData(config.grid_style)
        if idx >= 0:
            self._grid_style_combo.setCurrentIndex(idx)

        self._dot_outline_cb.setChecked(config.center_dot_outline)
        self._dot_outline_width_spin.setValue(config.center_dot_outline_width)
        self._dot_outline_color = QColor(config.center_dot_outline_color)
        self._update_color_btn(self._dot_outline_color_btn, self._dot_outline_color)

        self._grid_opacity_spin.setValue(config.grid_opacity)
        self._dot_opacity_spin.setValue(config.center_dot_opacity)
        self._coord_opacity_spin.setValue(config.coord_opacity)

        self._half_hexes_cb.setChecked(config.half_hexes)
        self._staggered_edge_cb.setChecked(bool(getattr(config, "staggered_edge", False)))
        self._show_border_cb.setChecked(config.show_border)
        self._border_color = QColor(config.border_color)
        self._update_color_btn(self._border_color_btn, self._border_color)
        self._border_margin_spin.setValue(config.border_margin)
        self._border_fill_cb.setChecked(config.border_fill)
        self._border_fill_color = QColor(config.border_fill_color)
        self._update_color_btn(self._border_fill_color_btn, self._border_fill_color)
        mode_label = (
            "Texture"
            if getattr(config, "border_fill_mode", "color") == "texture"
            else "Color"
        )
        idx = self._border_fill_mode_combo.findText(mode_label)
        if idx >= 0:
            self._border_fill_mode_combo.setCurrentIndex(idx)
        self._border_fill_texture_id = getattr(config, "border_fill_texture_id", "")
        if self._border_fill_texture_id:
            from app.io.texture_library import load_catalog
            tex = load_catalog().find_by_id(self._border_fill_texture_id)
            self._border_fill_texture_label.setText(
                tex.display_name if tex else "(missing)",
            )
        else:
            self._border_fill_texture_label.setText("(none)")
        zoom_val = float(getattr(config, "border_fill_texture_zoom", 1.0))
        self._border_fill_tex_zoom_spin.blockSignals(True)
        self._border_fill_tex_zoom_spin.setValue(zoom_val)
        self._border_fill_tex_zoom_spin.blockSignals(False)
        self._border_fill_tex_zoom_slider.blockSignals(True)
        self._border_fill_tex_zoom_slider.setValue(int(round(zoom_val * 100)))
        self._border_fill_tex_zoom_slider.blockSignals(False)
        self._refresh_border_enables()

        # Megahexes
        self._megahex_cb.setChecked(config.megahex_enabled)
        self._megahex_radius_spin.setValue(config.megahex_radius)
        idx = self._megahex_mode_combo.findData(config.megahex_mode)
        if idx >= 0:
            self._megahex_mode_combo.setCurrentIndex(idx)
        self._megahex_color = QColor(config.megahex_color)
        self._update_color_btn(self._megahex_color_btn, self._megahex_color)
        self._megahex_width_spin.setValue(config.megahex_width)
        self._megahex_offset_q_spin.setValue(config.megahex_offset_q)
        self._megahex_offset_r_spin.setValue(config.megahex_offset_r)
        self._megahex_opacity_spin.setValue(config.megahex_opacity)

        # Apply preset default fill color (new-map mode only).  ALWAYS
        # reset to a known value — otherwise loading preset B after
        # preset A would keep A's fill color when B has no
        # default_fill_color (empty strings are stripped on serialize).
        if not self._settings_only:
            c = QColor(config.default_fill_color) if config.default_fill_color else QColor()
            if not c.isValid():
                c = QColor("#c3d89b")  # dialog default
            self._fill_color = c
            self._update_color_btn(self._fill_color_btn, c)

        self._update_preview()

    def get_config(self) -> HexGridConfig:
        """Return the configured HexGridConfig."""
        return self._build_config()

    def get_fill_color(self) -> QColor:
        """Return the selected fill color for all hexes."""
        return QColor(self._fill_color)

    def get_resize_anchor(self) -> tuple[str, str]:
        """Return (col_anchor, row_anchor) where each value is one of
        'left'/'right' (cols) or 'top'/'bottom' (rows).

        Only meaningful in settings_only mode when resizing an existing map.
        """
        col = self._col_anchor_combo.currentData() or "right"
        row = self._row_anchor_combo.currentData() or "bottom"
        return col, row

    # --- Preview ---

    def _update_preview(self):
        config = self._build_config()
        self._preview.set_config(config)
        self._preview.set_fill_color(self._fill_color)

        # Update size info using actual effective bounds
        bounds = config.get_effective_bounds()
        w_mm = bounds.width() / MM_TO_PX
        h_mm = bounds.height() / MM_TO_PX
        self._size_info_label.setText(
            f"Map: {config.width} x {config.height} hexes  "
            f"({w_mm:.0f} x {h_mm:.0f} mm)"
        )

        # Warn when map pixel area would exceed the render cache limit (must match
        # MAX_CACHE_PIXELS / max_cache_pixels in canvas_widget.py).
        area = bounds.width() * bounds.height()
        if area > 100_000_000:
            mpx = area / 1_000_000
            self._size_warning_label.setText(
                f"Map area ({mpx:.0f} Mpx, incl. border margin) exceeds the 100 Mpx render limit. "
                "Reduce hex size, grid dimensions, or border margin."
            )
            self._size_warning_label.show()
        else:
            self._size_warning_label.hide()

    def accept(self) -> None:
        """Block dialog acceptance when map area (incl. border margin) exceeds the render limit."""
        config = self._build_config()
        bounds = config.get_effective_bounds()
        if bounds.width() * bounds.height() > 100_000_000:
            QMessageBox.warning(
                self,
                "Map Too Large",
                "The map area (including border margin) exceeds the 100 Mpx render limit.\n"
                "Please reduce the hex size, grid dimensions, or border margin.",
            )
            return
        super().accept()

    # --- Paper format ---

    def _calc_grid_bounds_mm(self, cols: int, rows: int) -> tuple[float, float]:
        """Calculate effective map bounds in mm for given cols/rows with current settings."""
        hex_size_mm = self._hex_size_spin.value()
        hex_size_px = HexGridConfig.mm_to_pixel_size(hex_size_mm)
        config = HexGridConfig(
            hex_size=hex_size_px,
            hex_size_mm=hex_size_mm,
            width=cols,
            height=rows,
            orientation=self._orientation_combo.currentData(),
            first_row_offset=self._first_row_combo.currentData(),
            show_border=self._show_border_cb.isChecked(),
            border_margin=self._border_margin_spin.value(),
            half_hexes=False,
            staggered_edge=self._staggered_edge_cb.isChecked(),
        )
        bounds = config.get_effective_bounds()
        return bounds.width() / MM_TO_PX, bounds.height() / MM_TO_PX

    def _on_apply_paper_format(self) -> None:
        """Calculate and set columns/rows to fill the selected paper format."""
        fmt = self._paper_format_combo.currentText()
        paper_w, paper_h = PAPER_FORMATS[fmt]
        if self._paper_orient_combo.currentIndex() == 1:  # Landscape
            paper_w, paper_h = paper_h, paper_w

        margin = self._paper_margin_spin.value()
        avail_w = paper_w - 2 * margin
        avail_h = paper_h - 2 * margin

        if avail_w <= 0 or avail_h <= 0:
            QMessageBox.warning(
                self, "Invalid Margin",
                "The margin is too large for the selected paper format.",
            )
            return

        # Binary search for max columns (1-100)
        lo, hi = 1, 100
        while lo < hi:
            mid = (lo + hi + 1) // 2
            w, _ = self._calc_grid_bounds_mm(mid, 1)
            if w <= avail_w:
                lo = mid
            else:
                hi = mid - 1
        cols = lo

        # Binary search for max rows (1-100)
        lo, hi = 1, 100
        while lo < hi:
            mid = (lo + hi + 1) // 2
            _, h = self._calc_grid_bounds_mm(cols, mid)
            if h <= avail_h:
                lo = mid
            else:
                hi = mid - 1
        rows = lo

        # Verify the result actually fits (edge case: even 1×1 doesn't fit)
        w, h = self._calc_grid_bounds_mm(cols, rows)
        if w > avail_w or h > avail_h:
            QMessageBox.warning(
                self, "Paper Too Small",
                "Even a 1×1 grid does not fit the selected paper format with the current settings.\n"
                "Try a smaller hex size, reduce the margin, or choose a larger paper format.",
            )
            return

        self._width_spin.setValue(cols)
        self._height_spin.setValue(rows)

    # --- Preset management ---

    def _refresh_presets(self):
        self._preset_combo.clear()
        self._preset_combo.addItem("(None)")
        for name in list_presets():
            self._preset_combo.addItem(name)

    def _on_load_preset(self):
        name = self._preset_combo.currentText()
        if name == "(None)":
            return
        try:
            config = load_preset(name)
            self._apply_config(config)
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Failed to load preset:\n{e}")

    def _on_save_preset(self):
        name, ok = QInputDialog.getText(
            self, "Save Preset", "Preset name:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        try:
            config = self._build_config()
            save_preset(name, config)
            self._refresh_presets()
            # Select the newly saved preset
            idx = self._preset_combo.findText(name)
            if idx >= 0:
                self._preset_combo.setCurrentIndex(idx)
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Failed to save preset:\n{e}")

    def _on_delete_preset(self):
        name = self._preset_combo.currentText()
        if name == "(None)":
            return
        if is_builtin_preset(name):
            QMessageBox.information(
                self, "Built-in Preset",
                f"'{name}' is a built-in preset and cannot be deleted.",
            )
            return
        reply = QMessageBox.question(
            self, "Delete Preset",
            f"Delete preset '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                delete_preset(name)
                self._refresh_presets()
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to delete preset:\n{e}")

    # --- Color pickers ---

    def _pick_color(self, which: str):
        if which == "edge":
            color = QColorDialog.getColor(self._edge_color, self, "Edge Color")
            if color.isValid():
                self._edge_color = color
                self._update_color_btn(self._edge_color_btn, color)
        elif which == "dot":
            color = QColorDialog.getColor(self._dot_color, self, "Dot Color")
            if color.isValid():
                self._dot_color = color
                self._update_color_btn(self._dot_color_btn, color)
        elif which == "border":
            color = QColorDialog.getColor(self._border_color, self, "Border Color")
            if color.isValid():
                self._border_color = color
                self._update_color_btn(self._border_color_btn, color)
        elif which == "dot_outline":
            color = QColorDialog.getColor(self._dot_outline_color, self, "Dot Outline Color")
            if color.isValid():
                self._dot_outline_color = color
                self._update_color_btn(self._dot_outline_color_btn, color)
        elif which == "coord_stroke":
            color = QColorDialog.getColor(self._coord_stroke_color, self, "Coord Stroke Color")
            if color.isValid():
                self._coord_stroke_color = color
                self._update_color_btn(self._coord_stroke_color_btn, color)
        elif which == "border_fill":
            color = QColorDialog.getColor(self._border_fill_color, self, "Border Fill Color")
            if color.isValid():
                self._border_fill_color = color
                self._update_color_btn(self._border_fill_color_btn, color)
        elif which == "megahex":
            color = QColorDialog.getColor(self._megahex_color, self, "Megahex Color")
            if color.isValid():
                self._megahex_color = color
                self._update_color_btn(self._megahex_color_btn, color)
        elif which == "fill":
            color = QColorDialog.getColor(self._fill_color, self, "Fill Color")
            if color.isValid():
                self._fill_color = color
                self._update_color_btn(self._fill_color_btn, color)
        self._update_preview()

    def _on_dots_toggled(self, checked: bool):
        """Enable/disable dot outline controls when dots are toggled."""
        outline_enabled = checked and self._dot_outline_cb.isChecked()
        self._dot_outline_width_spin.setEnabled(outline_enabled)
        self._dot_outline_color_btn.setEnabled(outline_enabled)

    def _on_dot_outline_toggled(self, checked: bool):
        """Enable/disable dot outline width/color when outline is toggled."""
        enabled = checked and self._show_dots_cb.isChecked()
        self._dot_outline_width_spin.setEnabled(enabled)
        self._dot_outline_color_btn.setEnabled(enabled)

    def _on_half_hexes_toggled(self, checked: bool):
        """Half hexes and border are mutually exclusive."""
        if checked:
            self._show_border_cb.setChecked(False)
        self._show_border_cb.setEnabled(not checked)
        # When unchecking half-hexes, restore border controls based on current border state
        self._refresh_border_enables()

    def _on_border_toggled(self, checked: bool):
        """Border and half hexes are mutually exclusive."""
        if checked:
            self._half_hexes_cb.setChecked(False)
        self._half_hexes_cb.setEnabled(not checked)
        self._refresh_border_enables()

    def _on_border_fill_toggled(self, checked: bool):
        self._refresh_border_enables()

    def _on_border_fill_mode_changed(self, _text: str = "") -> None:
        self._refresh_border_enables()
        self._update_preview()

    def _refresh_border_enables(self) -> None:
        """Centralised enable/disable logic for every widget in the
        Border / Edges group — grey-out unreachable rows depending on
        show_border + fill + fill_mode + shadow state.  Prevents us
        from forgetting a widget when a new toggle is added."""
        border_on = self._show_border_cb.isChecked()
        self._border_color_btn.setEnabled(border_on)
        self._border_margin_spin.setEnabled(border_on)
        self._border_fill_cb.setEnabled(border_on)
        fill_on = border_on and self._border_fill_cb.isChecked()
        self._border_fill_mode_combo.setEnabled(fill_on)
        mode = self._border_fill_mode_combo.currentText()
        color_mode = (mode == "Color")
        tex_mode = (mode == "Texture")
        # Grey the inactive fill-mode's widgets even when fill itself is on.
        self._border_fill_color_btn.setEnabled(fill_on and color_mode)
        self._border_fill_texture_btn.setEnabled(fill_on and tex_mode)
        self._border_fill_tex_zoom_slider.setEnabled(fill_on and tex_mode)
        self._border_fill_tex_zoom_spin.setEnabled(fill_on and tex_mode)

    def _on_pick_border_fill_texture(self) -> None:
        """Open the thumbnail-grid texture picker to let the user select
        a texture for the border fill."""
        from app.io.texture_library import load_catalog
        from app.panels.random_map_dialog import TexturePickerDialog
        catalog = load_catalog()
        if not catalog.textures:
            QMessageBox.information(
                self, "No Textures",
                "The texture library is empty.  Add textures via "
                "Edit > Textures… first.",
            )
            return
        dlg = TexturePickerDialog(
            self, selected_id=self._border_fill_texture_id or None,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        tex = dlg.selected_texture
        if tex is None:
            # "Clear (No Texture)" was pressed
            self._border_fill_texture_id = ""
            self._border_fill_texture_label.setText("(none)")
        else:
            self._border_fill_texture_id = tex.id
            self._border_fill_texture_label.setText(tex.display_name)
        self._update_preview()

    def _on_border_fill_tex_zoom_slider(self, raw: int) -> None:
        val = raw / 100.0
        self._border_fill_tex_zoom_spin.blockSignals(True)
        self._border_fill_tex_zoom_spin.setValue(val)
        self._border_fill_tex_zoom_spin.blockSignals(False)
        self._update_preview()

    def _on_border_fill_tex_zoom_spin(self, val: float) -> None:
        self._border_fill_tex_zoom_slider.blockSignals(True)
        self._border_fill_tex_zoom_slider.setValue(int(round(val * 100)))
        self._border_fill_tex_zoom_slider.blockSignals(False)
        self._update_preview()

    def _update_color_btn(self, btn: QPushButton, color: QColor):
        btn.setStyleSheet(
            f"background-color: {color.name()}; border: 1px solid #999;"
        )
