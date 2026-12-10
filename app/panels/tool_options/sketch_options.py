"""Sketch tool options builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.commands.sketch_commands import EditSketchCommand, EditSketchLayerEffectsCommand
from app.io.palette_manager import list_palettes, load_palette
from app.io.palette_manager import ColorPalette
from app.io.texture_library import (
    LibraryTexture,
    TextureCatalog,
    load_catalog as load_texture_catalog,
)
from app.layers.sketch_layer import SketchLayer
from app.panels.tool_options.helpers import (
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.tools.sketch_tool import SketchTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel

_SHAPE_TYPES = ["Line", "Rectangle", "Polygon", "Ellipse", "Freehand"]
_SHAPE_MAP = {
    "Line": "line", "Rectangle": "rect", "Polygon": "polygon",
    "Ellipse": "ellipse", "Freehand": "freehand",
}
_SHAPE_REVERSE = {v: k for k, v in _SHAPE_MAP.items()}


class SketchOptions:
    """Builds and manages the sketch tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._tool: SketchTool | None = None
        self._texture_catalog: TextureCatalog | None = None
        self._texture_thumb_cache: dict[str, QPixmap] = {}
        self._texture_browser_buttons: dict[str, QToolButton] = {}
        self._selected_fill_texture: LibraryTexture | None = None
        # Fill palette state (shared idiom with Shape / Fill / Hexside)
        self._fill_current_palette: ColorPalette | None = None
        self._fill_selected_palette_idx: int = -1
        self._fill_palette_color_buttons: list = []

    def create(self, tool: SketchTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._tool = tool
        tool.on_selection_changed = self._on_selection_changed

        self._texture_catalog = load_texture_catalog()
        self._texture_thumb_cache = {}
        self._texture_browser_buttons = {}
        self._selected_fill_texture = None

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)
        draw_btn = QPushButton("Draw")
        draw_btn.setCheckable(True)
        draw_btn.setChecked(True)
        draw_btn.setToolTip("Click and drag to draw new sketch shapes")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setToolTip("Click to select, move, resize, or rotate existing shapes")

        self._mode_group = QButtonGroup(widget)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(draw_btn, 0)
        self._mode_group.addButton(select_btn, 1)
        self._mode_group.idToggled.connect(self._on_mode_changed)

        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(draw_btn, 0, 0)
        mode_grid.addWidget(select_btn, 0, 1)
        mode_gl.addLayout(mode_grid)

        # Draw over grid checkbox (per-object: default for new, or toggle selected)
        self._over_grid_cb = QCheckBox("Draw over Grid")
        self._over_grid_cb.setToolTip("Render this shape above the grid overlay instead of below it")
        self._over_grid_cb.setChecked(tool.draw_over_grid)
        self._over_grid_cb.toggled.connect(self._on_over_grid_changed)
        mode_gl.addWidget(self._over_grid_cb)

        layout.addWidget(mode_group)

        # ===== Shape group =====
        shape_group = QGroupBox("Shape")
        shape_gl = QVBoxLayout(shape_group)
        shape_gl.setContentsMargins(6, 4, 6, 4)
        shape_gl.setSpacing(4)

        # Shape type combo
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Type:"))
        self._shape_combo = QComboBox()
        self._shape_combo.addItems(_SHAPE_TYPES)
        self._shape_combo.setCurrentText(_SHAPE_REVERSE.get(tool.shape_type, "Rectangle"))
        self._shape_combo.setToolTip("Choose the shape type to draw: Line, Rectangle, Polygon, Ellipse, or Freehand")
        self._shape_combo.currentTextChanged.connect(self._on_shape_changed)
        type_row.addWidget(self._shape_combo, 1)
        shape_gl.addLayout(type_row)

        # Polygon sides (visible only when polygon)
        self._sides_container = QWidget()
        sides_row = QHBoxLayout(self._sides_container)
        sides_row.setContentsMargins(0, 0, 0, 0)
        sides_row.addWidget(QLabel("Sides:"))
        self._sides_spin = QSpinBox()
        self._sides_spin.setRange(3, 12)
        self._sides_spin.setValue(tool.num_sides)
        self._sides_spin.setToolTip("Number of sides for the regular polygon (3 – 12)")
        self._sides_spin.valueChanged.connect(self._on_sides_changed)
        sides_row.addWidget(self._sides_spin, 1)
        shape_gl.addWidget(self._sides_container)
        self._sides_container.setEnabled(tool.shape_type == "polygon")

        # Freehand close checkbox (visible only when freehand)
        self._close_cb = QCheckBox("Close Path")
        self._close_cb.setToolTip("Connect the last point back to the first to close the freehand shape")
        self._close_cb.setChecked(tool.closed)
        self._close_cb.toggled.connect(self._on_close_changed)
        shape_gl.addWidget(self._close_cb)
        self._close_cb.setEnabled(tool.shape_type == "freehand")

        # Perfect circle (visible only when ellipse)
        self._perfect_circle_cb = QCheckBox("Perfect Circle")
        self._perfect_circle_cb.setToolTip("Constrain the ellipse to a circle by forcing equal width and height")
        self._perfect_circle_cb.setChecked(tool.perfect_circle)
        self._perfect_circle_cb.toggled.connect(self._on_perfect_circle_changed)
        shape_gl.addWidget(self._perfect_circle_cb)
        self._perfect_circle_cb.setEnabled(tool.shape_type == "ellipse")

        # Snap to grid
        self._snap_cb = QCheckBox("Snap to Grid")
        self._snap_cb.setToolTip("Snap shape vertices to the nearest hex center or hex corner")
        self._snap_cb.setChecked(tool.snap_to_grid)
        self._snap_cb.toggled.connect(self._on_snap_changed)
        shape_gl.addWidget(self._snap_cb)

        layout.addWidget(shape_group)

        # ===== Outline group =====
        stroke_group = QGroupBox("Outline")
        stroke_gl = QVBoxLayout(stroke_group)
        stroke_gl.setContentsMargins(6, 4, 6, 4)
        stroke_gl.setSpacing(4)

        # Enable Outline checkbox — gates every outline control below.
        self._stroke_enabled_cb = QCheckBox("Enable Outline")
        self._stroke_enabled_cb.setToolTip("Draw a visible outline around the shape")
        self._stroke_enabled_cb.setChecked(bool(getattr(tool, "stroke_enabled", True)))
        self._stroke_enabled_cb.toggled.connect(self._on_stroke_enabled_toggled)
        stroke_gl.addWidget(self._stroke_enabled_cb)

        self._stroke_container = QWidget()
        stroke_cl = QVBoxLayout(self._stroke_container)
        stroke_cl.setContentsMargins(0, 0, 0, 0)
        stroke_cl.setSpacing(4)

        # Color
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._stroke_color_btn = QPushButton()
        self._stroke_color_btn.setFixedSize(40, 25)
        self._stroke_color_btn.setToolTip("Click to pick the outline color")
        update_color_btn(self._stroke_color_btn, QColor(tool.stroke_color))
        self._stroke_color_btn.clicked.connect(self._on_stroke_color)
        color_row.addWidget(self._stroke_color_btn)
        color_row.addStretch()
        stroke_cl.addLayout(color_row)

        # Width
        width_row = QHBoxLayout()
        width_row.addWidget(QLabel("Width:"))
        self._width_slider = QSlider(Qt.Orientation.Horizontal)
        self._width_slider.setRange(1, 80)
        self._width_slider.setValue(int(tool.stroke_width * 2))
        self._width_slider.setToolTip("Outline width in mm (0.5 – 40.0)")
        self._width_slider.valueChanged.connect(self._on_width_slider)
        width_row.addWidget(self._width_slider, 1)
        self._width_spin = QDoubleSpinBox()
        self._width_spin.setRange(0.5, 40.0)
        self._width_spin.setSingleStep(0.5)
        self._width_spin.setDecimals(1)
        self._width_spin.setValue(tool.stroke_width)
        self._width_spin.setToolTip("Outline width in mm (0.5 – 40.0)")
        self._width_spin.valueChanged.connect(self._on_width_spin)
        width_row.addWidget(self._width_spin)
        stroke_cl.addLayout(width_row)

        # Line type
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Type:"))
        self._stroke_type_combo = QComboBox()
        self._stroke_type_combo.addItems(["Solid", "Dashed", "Dotted"])
        self._stroke_type_combo.setCurrentText(
            {"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"}.get(tool.stroke_type, "Solid")
        )
        self._stroke_type_combo.setToolTip("Choose the outline style: Solid, Dashed, or Dotted")
        self._stroke_type_combo.currentTextChanged.connect(self._on_stroke_type)
        # NB: dock_widget pins every QComboBox to SizePolicy.Ignored
        # horizontally so the panel width stays independent of the
        # longest item text.  That means a trailing addStretch() would
        # starve the combo of width → the combo renders 0-pixel wide
        # and only the "Type:" label is visible.  Give the combo the
        # row stretch instead (no addStretch after it).
        type_row.addWidget(self._stroke_type_combo, stretch=1)
        stroke_cl.addLayout(type_row)

        # Dash / gap / cap container (visible only for Dashed / Dotted)
        self._dash_gap_widget = QWidget()
        dg_vbox = QVBoxLayout(self._dash_gap_widget)
        dg_vbox.setContentsMargins(0, 0, 0, 0)

        dash_row = QHBoxLayout()
        dash_row.addWidget(QLabel("Dash:"))
        self._dash_length_slider = QSlider(Qt.Orientation.Horizontal)
        self._dash_length_slider.setRange(1, 300)   # 0.1 – 30.0
        self._dash_length_slider.setValue(max(1, round(tool.dash_length * 10)))
        self._dash_length_slider.setToolTip("Dash element length in mm (0.1 – 30.0)")
        self._dash_length_slider.valueChanged.connect(self._on_dash_slider)
        dash_row.addWidget(self._dash_length_slider, stretch=1)
        self._dash_length_spin = QDoubleSpinBox()
        self._dash_length_spin.setRange(0.1, 30.0)
        self._dash_length_spin.setSingleStep(0.1)
        self._dash_length_spin.setDecimals(1)
        self._dash_length_spin.setValue(tool.dash_length)
        self._dash_length_spin.setFixedWidth(60)
        self._dash_length_spin.setToolTip("Dash element length in mm (0.1 – 30.0)")
        self._dash_length_spin.valueChanged.connect(self._on_dash_spin)
        dash_row.addWidget(self._dash_length_spin)
        dg_vbox.addLayout(dash_row)

        gap_row = QHBoxLayout()
        gap_row.addWidget(QLabel("Gap:"))
        self._gap_length_slider = QSlider(Qt.Orientation.Horizontal)
        self._gap_length_slider.setRange(1, 300)    # 0.1 – 30.0
        self._gap_length_slider.setValue(max(1, round(tool.gap_length * 10)))
        self._gap_length_slider.setToolTip("Gap between dash elements in mm (0.1 – 30.0)")
        self._gap_length_slider.valueChanged.connect(self._on_gap_slider)
        gap_row.addWidget(self._gap_length_slider, stretch=1)
        self._gap_length_spin = QDoubleSpinBox()
        self._gap_length_spin.setRange(0.1, 30.0)
        self._gap_length_spin.setSingleStep(0.1)
        self._gap_length_spin.setDecimals(1)
        self._gap_length_spin.setValue(tool.gap_length)
        self._gap_length_spin.setFixedWidth(60)
        self._gap_length_spin.setToolTip("Gap between dash elements in mm (0.1 – 30.0)")
        self._gap_length_spin.valueChanged.connect(self._on_gap_spin)
        gap_row.addWidget(self._gap_length_spin)
        dg_vbox.addLayout(gap_row)

        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel("Cap:"))
        self._stroke_cap_combo = QComboBox()
        self._stroke_cap_combo.addItems(["Flat", "Round", "Square"])
        self._stroke_cap_combo.setCurrentText(
            {"flat": "Flat", "round": "Round", "square": "Square"}.get(tool.stroke_cap, "Round")
        )
        self._stroke_cap_combo.setToolTip("Cap style for dash endpoints: Flat, Round, or Square")
        self._stroke_cap_combo.currentTextChanged.connect(self._on_stroke_cap)
        # Same reason as the Type combo above — give the combo the row
        # stretch, don't put an addStretch() behind it.
        cap_row.addWidget(self._stroke_cap_combo, stretch=1)
        dg_vbox.addLayout(cap_row)

        stroke_cl.addWidget(self._dash_gap_widget)
        self._dash_gap_widget.setEnabled(tool.stroke_type != "solid")

        stroke_gl.addWidget(self._stroke_container)
        self._stroke_container.setEnabled(bool(getattr(tool, "stroke_enabled", True)))

        # ===== Fill group =====
        fill_group = QGroupBox("Fill")
        fill_gl = QVBoxLayout(fill_group)
        fill_gl.setContentsMargins(6, 4, 6, 4)
        fill_gl.setSpacing(4)

        self._fill_cb = QCheckBox("Enable Fill")
        self._fill_cb.setToolTip("Fill the interior of the shape with a color or texture")
        self._fill_cb.setChecked(tool.fill_enabled)
        self._fill_cb.toggled.connect(self._on_fill_toggled)
        fill_gl.addWidget(self._fill_cb)

        self._fill_container = QWidget()
        fill_cl = QVBoxLayout(self._fill_container)
        fill_cl.setContentsMargins(0, 0, 0, 0)
        fill_cl.setSpacing(4)

        # Paint Mode sub-group with Color / Texture buttons inside.
        paint_mode_group = QGroupBox("Paint Mode")
        pm_gl = QVBoxLayout(paint_mode_group)
        pm_gl.setContentsMargins(6, 4, 6, 4)
        pm_gl.setSpacing(4)
        fill_type_row = QHBoxLayout()
        fill_type_color_btn = QPushButton("Color")
        fill_type_color_btn.setCheckable(True)
        fill_type_color_btn.setToolTip("Fill the shape with a solid color")
        fill_type_texture_btn = QPushButton("Texture")
        fill_type_texture_btn.setCheckable(True)
        fill_type_texture_btn.setToolTip("Fill the shape with a texture image")
        self._fill_type_group = QButtonGroup(widget)
        self._fill_type_group.setExclusive(True)
        self._fill_type_group.addButton(fill_type_color_btn, 0)
        self._fill_type_group.addButton(fill_type_texture_btn, 1)
        self._fill_type_group.idToggled.connect(self._on_fill_type_changed)
        # Block signals — _fill_color_sub/_fill_texture_sub not yet created
        self._fill_type_group.blockSignals(True)
        if tool.fill_type == "texture":
            fill_type_texture_btn.setChecked(True)
        else:
            fill_type_color_btn.setChecked(True)
        self._fill_type_group.blockSignals(False)
        fill_type_row.addWidget(fill_type_color_btn)
        fill_type_row.addWidget(fill_type_texture_btn)
        pm_gl.addLayout(fill_type_row)
        fill_cl.addWidget(paint_mode_group)

        # --- Color sub-group ---
        self._fill_color_sub = QGroupBox("Color")
        color_sub_layout = QVBoxLayout(self._fill_color_sub)
        color_sub_layout.setContentsMargins(6, 4, 6, 4)
        color_sub_layout.setSpacing(4)

        fc_row = QHBoxLayout()
        fc_row.addWidget(QLabel("Color:"))
        self._fill_color_btn = QPushButton()
        self._fill_color_btn.setFixedSize(40, 25)
        self._fill_color_btn.setToolTip("Click to pick the fill color")
        update_color_btn(self._fill_color_btn, QColor(tool.fill_color))
        self._fill_color_btn.clicked.connect(self._on_fill_color)
        fc_row.addWidget(self._fill_color_btn)
        fc_row.addStretch()
        color_sub_layout.addLayout(fc_row)

        # Palette combo + swatch grid (same idiom as Shape / Fill)
        from PySide6.QtWidgets import QFrame as _QFrame
        pal_sep = _QFrame()
        pal_sep.setFrameShape(_QFrame.Shape.HLine)
        pal_sep.setFrameShadow(_QFrame.Shadow.Sunken)
        color_sub_layout.addWidget(pal_sep)
        self._fill_palette_combo = QComboBox()
        self._fill_palette_combo.setToolTip("Select a color palette for the fill swatch grid")
        color_sub_layout.addLayout(make_palette_row(self._fill_palette_combo, self.dock))
        self._fill_color_grid_widget = QWidget()
        self._fill_color_grid_layout = QGridLayout(self._fill_color_grid_widget)
        self._fill_color_grid_layout.setSpacing(3)
        self._fill_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        color_sub_layout.addWidget(self._fill_color_grid_widget)
        fill_cl.addWidget(self._fill_color_sub)

        # Wire palette combo + initial population
        self._fill_refresh_palette_combo()
        self._fill_palette_combo.currentTextChanged.connect(
            self._fill_on_palette_changed
        )
        idx = self._fill_palette_combo.findText("Default")
        if idx >= 0:
            self._fill_palette_combo.setCurrentIndex(idx)
        else:
            self._fill_on_palette_changed(self._fill_palette_combo.currentText())

        # --- Texture sub-group ---
        self._fill_texture_sub = QGroupBox("Texture")
        tex_sub_layout = QVBoxLayout(self._fill_texture_sub)
        tex_sub_layout.setContentsMargins(6, 4, 6, 4)
        tex_sub_layout.setSpacing(4)

        # Game filter
        tex_game_row = QHBoxLayout()
        tex_game_row.addWidget(QLabel("Game:"))
        self._fill_tex_game_combo = QComboBox()
        self._fill_tex_game_combo.setMinimumWidth(80)
        self._fill_tex_game_combo.setToolTip("Filter fill textures by game")
        self._fill_tex_game_combo.currentTextChanged.connect(self._on_fill_tex_filter_changed)
        tex_game_row.addWidget(self._fill_tex_game_combo, 1)
        tex_sub_layout.addLayout(tex_game_row)

        # Category filter
        tex_cat_row = QHBoxLayout()
        tex_cat_row.addWidget(QLabel("Cat:"))
        self._fill_tex_cat_combo = QComboBox()
        self._fill_tex_cat_combo.setMinimumWidth(80)
        self._fill_tex_cat_combo.setToolTip("Filter fill textures by category")
        self._fill_tex_cat_combo.currentTextChanged.connect(self._on_fill_tex_filter_changed)
        tex_cat_row.addWidget(self._fill_tex_cat_combo, 1)
        tex_sub_layout.addLayout(tex_cat_row)

        # Scope filter (All / User Only)
        tex_scope_row = QHBoxLayout()
        tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._fill_tex_scope_combo = make_texture_scope_combo(
            None, self._on_fill_tex_filter_changed,
        )
        tex_scope_row.addWidget(self._fill_tex_scope_combo, 1)
        tex_sub_layout.addLayout(tex_scope_row)

        # Search
        tex_search_row = QHBoxLayout()
        tex_search_row.addWidget(QLabel("Search:"))
        self._fill_tex_search = QLineEdit()
        self._fill_tex_search.setPlaceholderText("Filter by name...")
        self._fill_tex_search.setToolTip("Search fill textures by display name")
        self._fill_tex_search.textChanged.connect(self._on_fill_tex_filter_changed)
        tex_search_row.addWidget(self._fill_tex_search, 1)
        tex_sub_layout.addLayout(tex_search_row)

        # Thumbnail grid
        self._fill_tex_scroll = QScrollArea()
        self._fill_tex_scroll.setWidgetResizable(True)
        self._fill_tex_scroll.setFixedHeight(210)
        self._fill_tex_grid_container = QWidget()
        self._fill_tex_grid_layout = QGridLayout(self._fill_tex_grid_container)
        self._fill_tex_grid_layout.setSpacing(4)
        self._fill_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._fill_tex_scroll.setWidget(self._fill_tex_grid_container)
        tex_sub_layout.addWidget(self._fill_tex_scroll)

        # Manager button — opens the global Texture Manager (same idiom as
        # Fill, Shape, Hexside etc.).
        tex_mgr_row = QHBoxLayout()
        tex_mgr_btn = QPushButton("Manager...")
        tex_mgr_btn.setToolTip("Open the Texture Manager to import or edit textures")
        tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        tex_mgr_row.addWidget(tex_mgr_btn)
        tex_mgr_row.addStretch()
        tex_sub_layout.addLayout(tex_mgr_row)

        # Zoom
        tex_zoom_row = QHBoxLayout()
        tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._fill_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_zoom_slider.setRange(1, 100)
        self._fill_tex_zoom_slider.setValue(max(1, round(tool.fill_texture_zoom * 20)))
        self._fill_tex_zoom_slider.setToolTip("Scale the fill texture (0.05x – 5.0x)")
        self._fill_tex_zoom_slider.valueChanged.connect(self._on_fill_tex_zoom_slider)
        tex_zoom_row.addWidget(self._fill_tex_zoom_slider, 1)
        self._fill_tex_zoom_spin = QDoubleSpinBox()
        self._fill_tex_zoom_spin.setRange(0.05, 5.0)
        self._fill_tex_zoom_spin.setSingleStep(0.05)
        self._fill_tex_zoom_spin.setDecimals(2)
        self._fill_tex_zoom_spin.setSuffix("x")
        self._fill_tex_zoom_spin.setValue(tool.fill_texture_zoom)
        self._fill_tex_zoom_spin.setFixedWidth(70)
        self._fill_tex_zoom_spin.setToolTip("Scale the fill texture (0.05x – 5.0x)")
        self._fill_tex_zoom_spin.valueChanged.connect(self._on_fill_tex_zoom_spin)
        tex_zoom_row.addWidget(self._fill_tex_zoom_spin)
        tex_sub_layout.addLayout(tex_zoom_row)

        # Rotation
        tex_rot_row = QHBoxLayout()
        tex_rot_row.addWidget(QLabel("Rotation:"))
        self._fill_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_rot_slider.setRange(0, 359)
        self._fill_tex_rot_slider.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_slider.setToolTip("Rotate the fill texture (0\u00b0 \u2013 359\u00b0)")
        self._fill_tex_rot_slider.valueChanged.connect(self._on_fill_tex_rot_slider)
        tex_rot_row.addWidget(self._fill_tex_rot_slider, 1)
        self._fill_tex_rot_spin = QSpinBox()
        self._fill_tex_rot_spin.setRange(0, 359)
        self._fill_tex_rot_spin.setSuffix("\u00b0")
        self._fill_tex_rot_spin.setWrapping(True)
        self._fill_tex_rot_spin.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_spin.setFixedWidth(60)
        self._fill_tex_rot_spin.setToolTip("Rotate the fill texture (0\u00b0 \u2013 359\u00b0)")
        self._fill_tex_rot_spin.valueChanged.connect(self._on_fill_tex_rot_spin)
        tex_rot_row.addWidget(self._fill_tex_rot_spin)
        tex_sub_layout.addLayout(tex_rot_row)

        # Rotation preset buttons
        self._fill_tex_rot_buttons: list[QPushButton] = []
        tex_rot_btn_row = QHBoxLayout()
        tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(40)
            btn.setChecked(deg == int(tool.fill_texture_rotation))
            btn.setToolTip(f"Set fill texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_fill_tex_rot_preset(d))
            tex_rot_btn_row.addWidget(btn)
            self._fill_tex_rot_buttons.append(btn)
        tex_rot_btn_row.addStretch()
        tex_sub_layout.addLayout(tex_rot_btn_row)

        fill_cl.addWidget(self._fill_texture_sub)

        # Show correct sub-container
        is_texture = tool.fill_type == "texture"
        self._fill_color_sub.setVisible(not is_texture)
        self._fill_texture_sub.setVisible(is_texture)

        # Fill opacity (always visible when fill enabled)
        fo_row = QHBoxLayout()
        fo_row.addWidget(QLabel("Opacity:"))
        self._fill_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_opacity_slider.setRange(0, 100)
        self._fill_opacity_slider.setValue(int(tool.fill_opacity * 100))
        self._fill_opacity_slider.setToolTip("Fill opacity (0.0 – 1.0)")
        self._fill_opacity_slider.valueChanged.connect(self._on_fill_opacity_slider)
        fo_row.addWidget(self._fill_opacity_slider, 1)
        self._fill_opacity_spin = QSpinBox()
        self._fill_opacity_spin.setRange(0, 100)
        self._fill_opacity_spin.setSuffix("%")
        self._fill_opacity_spin.setValue(int(round(tool.fill_opacity * 100)))
        self._fill_opacity_spin.setToolTip("Fill opacity (0 – 100%)")
        self._fill_opacity_spin.valueChanged.connect(self._on_fill_opacity_spin)
        fo_row.addWidget(self._fill_opacity_spin)
        fill_cl.addLayout(fo_row)

        fill_gl.addWidget(self._fill_container)
        self._fill_container.setEnabled(tool.fill_enabled)

        # Fill above Outline (user request).
        layout.addWidget(fill_group)
        layout.addWidget(stroke_group)

        # ===== Shadow group (layer-level) =====
        layer = self._get_sketch_layer()
        _se = layer.shadow_enabled if layer else False
        _sc = layer.shadow_color if layer else "#000000"
        _so = layer.shadow_opacity if layer else 0.5
        _sa = layer.shadow_angle if layer else 120.0
        _sd = layer.shadow_distance if layer else 5.0
        _ss = layer.shadow_spread if layer else 0.0
        _sz = layer.shadow_size if layer else 5.0

        shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setToolTip("Add a drop shadow or inner shadow effect to the sketch layer")
        self._shadow_cb.setChecked(_se)
        self._shadow_cb.toggled.connect(self._on_shadow_toggled)
        shadow_gl.addWidget(self._shadow_cb)

        self._shadow_container = QWidget()
        sc_layout = QVBoxLayout(self._shadow_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)

        # Shadow type
        st_row = QHBoxLayout()
        st_row.addWidget(QLabel("Type:"))
        self._shadow_type_combo = QComboBox()
        self._shadow_type_combo.addItems(["Outer", "Inner"])
        self._shadow_type_combo.setCurrentText("Outer")
        self._shadow_type_combo.setToolTip("Outer: shadow falls outside; Inner: shadow falls inside the shapes")
        self._shadow_type_combo.currentTextChanged.connect(self._on_shadow_type)
        st_row.addWidget(self._shadow_type_combo, 1)
        sc_layout.addLayout(st_row)

        # Shadow color
        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Color:"))
        self._shadow_color_btn = QPushButton()
        self._shadow_color_btn.setFixedSize(40, 25)
        self._shadow_color_btn.setToolTip("Click to pick the shadow color")
        update_color_btn(self._shadow_color_btn, QColor(_sc))
        self._shadow_color_btn.clicked.connect(self._on_shadow_color)
        sc_row.addWidget(self._shadow_color_btn)
        sc_row.addStretch()
        sc_layout.addLayout(sc_row)

        # Shadow opacity
        so_row = QHBoxLayout()
        so_row.addWidget(QLabel("Opacity:"))
        self._shadow_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_opacity_slider.setRange(0, 100)
        self._shadow_opacity_slider.setValue(int(_so * 100))
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0.0 – 1.0)")
        self._shadow_opacity_slider.valueChanged.connect(self._on_shadow_opacity_slider)
        so_row.addWidget(self._shadow_opacity_slider, 1)
        self._shadow_opacity_spin = QSpinBox()
        self._shadow_opacity_spin.setRange(0, 100)
        self._shadow_opacity_spin.setSuffix("%")
        self._shadow_opacity_spin.setValue(int(round(_so * 100)))
        self._shadow_opacity_spin.setToolTip("Shadow opacity (0 – 100%)")
        self._shadow_opacity_spin.valueChanged.connect(self._on_shadow_opacity_spin)
        so_row.addWidget(self._shadow_opacity_spin)
        sc_layout.addLayout(so_row)

        # Angle
        sa_row = QHBoxLayout()
        sa_row.addWidget(QLabel("Angle:"))
        self._shadow_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_angle_slider.setRange(0, 360)
        self._shadow_angle_slider.setValue(int(_sa))
        self._shadow_angle_slider.setToolTip("Light source angle for the shadow (0° – 360°)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("°")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setValue(int(_sa))
        self._shadow_angle_spin.setToolTip("Light source angle for the shadow (0° – 360°)")
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(_sd))
        self._shadow_dist_slider.setToolTip("Shadow offset distance in px (0 – 50)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setValue(_sd)
        self._shadow_dist_spin.setToolTip("Shadow offset distance in px (0 – 50)")
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(_ss))
        self._shadow_spread_slider.setToolTip("Shadow spread: expands the shadow area before blur (0 – 100%)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setValue(int(_ss))
        self._shadow_spread_spin.setToolTip("Shadow spread: expands the shadow area before blur (0 – 100%)")
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(_sz))
        self._shadow_size_slider.setToolTip("Shadow blur radius in px (0 – 50)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setValue(_sz)
        self._shadow_size_spin.setToolTip("Shadow blur radius in px (0 – 50)")
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(_se)

        layout.addWidget(shadow_group)

        # ===== Bevel && Emboss group (layer-level) =====
        self._build_sk_bevel_group(layout)

        # ===== Rotation group =====
        rot_group = QGroupBox("Rotation")
        rot_gl = QVBoxLayout(rot_group)
        rot_gl.setContentsMargins(6, 4, 6, 4)
        rot_gl.setSpacing(4)

        rot_row = QHBoxLayout()
        self._rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._rot_slider.setRange(0, 359)
        self._rot_slider.setValue(int(tool.rotation) % 360)
        self._rot_slider.setToolTip("Rotation angle for new shapes (0\u00b0 \u2013 359\u00b0)")
        self._rot_slider.valueChanged.connect(self._on_rot_slider)
        rot_row.addWidget(self._rot_slider, 1)
        self._rot_spin = QSpinBox()
        self._rot_spin.setRange(0, 359)
        self._rot_spin.setSuffix("\u00b0")
        self._rot_spin.setWrapping(True)
        self._rot_spin.setValue(int(tool.rotation) % 360)
        self._rot_spin.setToolTip("Rotation angle for new shapes (0\u00b0 \u2013 359\u00b0)")
        self._rot_spin.valueChanged.connect(self._on_rot_spin)
        rot_row.addWidget(self._rot_spin)
        rot_gl.addLayout(rot_row)

        # Preset buttons
        preset_row = QHBoxLayout()
        for angle in (0, 45, 90, 180, 270):
            btn = QPushButton(f"{angle}\u00b0")
            btn.setFixedWidth(42)
            btn.setToolTip(f"Set rotation to {angle}\u00b0")
            btn.clicked.connect(lambda checked, a=angle: self._set_rotation(a))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        rot_gl.addLayout(preset_row)

        layout.addWidget(rot_group)

        # Initialize texture browser
        self._refresh_fill_texture_browser()

        # Keep Mode buttons in sync when tool toggles mode via V key
        tool._mode_changed_cb = self._sync_mode_from_tool

        layout.addStretch()
        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._tool:
            return
        btn_id = 1 if self._tool.mode == "select" else 0
        self._mode_group.blockSignals(True)
        btn = self._mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._mode_group.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: Fill Type (Color/Texture) button and the
        Color/Texture sub-containers always match the sketch tool's
        ``fill_type`` setting."""
        if not self._tool or not hasattr(self, "_fill_type_group"):
            return
        is_tex = getattr(self._tool, "fill_type", "color") == "texture"
        self._fill_type_group.blockSignals(True)
        b = self._fill_type_group.button(1 if is_tex else 0)
        if b:
            b.setChecked(True)
        self._fill_type_group.blockSignals(False)
        if hasattr(self, "_fill_color_sub"):
            self._fill_color_sub.setVisible(not is_tex)
        if hasattr(self, "_fill_texture_sub"):
            self._fill_texture_sub.setVisible(is_tex)

    def close_sidebar(self) -> None:
        pass  # No sidebars for sketch tool

    # --- Texture browser ---

    def _refresh_fill_texture_browser(self) -> None:
        """Reload catalog and refresh filter combos + grid."""
        self._texture_catalog = load_texture_catalog()
        self._texture_browser_buttons = {}
        self._refresh_fill_tex_filter_combos()
        self._rebuild_fill_tex_browser()

    def refresh_texture_catalog(self) -> None:
        """Reload texture catalog (called on tool switch to pick up imports from other tools)."""
        if not hasattr(self, "_texture_catalog"):
            return
        self._refresh_fill_texture_browser()

    def _on_open_texture_manager(self) -> None:
        """Open the global Texture Manager; refresh our browser on changes."""
        from app.panels.texture_manager_dialog import TextureManagerDialog
        initial = getattr(self._tool, "fill_texture_id", "") or None
        dlg = TextureManagerDialog(
            self.dock.window(), initial_texture_id=initial,
        )
        dlg.catalog_changed.connect(self._refresh_fill_texture_browser)
        dlg.exec()

    def _refresh_fill_tex_filter_combos(self) -> None:
        self._fill_tex_game_combo.blockSignals(True)
        cur_game = self._fill_tex_game_combo.currentText()
        self._fill_tex_game_combo.clear()
        self._fill_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._fill_tex_game_combo.addItem(g)
        idx = self._fill_tex_game_combo.findText(cur_game)
        if idx >= 0:
            self._fill_tex_game_combo.setCurrentIndex(idx)
        self._fill_tex_game_combo.blockSignals(False)

        self._fill_tex_cat_combo.blockSignals(True)
        cur_cat = self._fill_tex_cat_combo.currentText()
        self._fill_tex_cat_combo.clear()
        self._fill_tex_cat_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._fill_tex_cat_combo.addItem(cat)
        idx = self._fill_tex_cat_combo.findText(cur_cat)
        if idx >= 0:
            self._fill_tex_cat_combo.setCurrentIndex(idx)
        self._fill_tex_cat_combo.blockSignals(False)

    def _filtered_fill_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._fill_tex_game_combo.currentText()
        cat = self._fill_tex_cat_combo.currentText()
        search = self._fill_tex_search.text().strip().lower()
        scope = (
            self._fill_tex_scope_combo.currentText()
            if hasattr(self, "_fill_tex_scope_combo") else "All"
        )
        result = []
        for tex in self._texture_catalog.textures:
            if not tex_scope_matches(tex, scope):
                continue
            if game != "All" and tex.game != game:
                continue
            if cat != "All" and tex.category != cat:
                continue
            if search and search not in tex.display_name.lower():
                continue
            result.append(tex)
        return result

    def _rebuild_fill_tex_browser(self) -> None:
        for btn in self._texture_browser_buttons.values():
            self._fill_tex_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._texture_browser_buttons.clear()

        filtered = self._filtered_fill_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_fill_tex_thumb(tex)
            self._fill_tex_grid_layout.addWidget(btn, i // cols, i % cols)
            self._texture_browser_buttons[tex.id] = btn

        self._update_fill_tex_selection()

    def _make_fill_tex_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")
        pixmap = self._get_fill_tex_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: self._on_fill_tex_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _get_fill_tex_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        if tex.id in self._texture_thumb_cache:
            return self._texture_thumb_cache[tex.id]
        if not tex.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pixmap = load_thumb(tex.file_path(), 48)
        if pixmap is None:
            return None
        self._texture_thumb_cache[tex.id] = pixmap
        return pixmap

    def _on_fill_tex_clicked(self, tex: LibraryTexture) -> None:
        self._selected_fill_texture = tex
        if self._tool:
            self._tool.fill_texture_id = tex.id
        self._update_fill_tex_selection()
        self._apply_to_selected(fill_texture_id=tex.id)

    def _update_fill_tex_selection(self) -> None:
        for tex_id, btn in self._texture_browser_buttons.items():
            if self._selected_fill_texture and tex_id == self._selected_fill_texture.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 1px; border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_fill_tex_filter_changed(self) -> None:
        self._rebuild_fill_tex_browser()

    def _on_fill_tex_zoom_slider(self, val: int) -> None:
        real_val = val * 0.05
        if self._tool:
            self._tool.fill_texture_zoom = real_val
        self._fill_tex_zoom_spin.blockSignals(True)
        self._fill_tex_zoom_spin.setValue(real_val)
        self._fill_tex_zoom_spin.blockSignals(False)
        self._apply_to_selected(fill_texture_zoom=real_val)

    def _on_fill_tex_zoom_spin(self, val: float) -> None:
        if self._tool:
            self._tool.fill_texture_zoom = val
        self._fill_tex_zoom_slider.blockSignals(True)
        self._fill_tex_zoom_slider.setValue(max(1, round(val * 20)))
        self._fill_tex_zoom_slider.blockSignals(False)
        self._apply_to_selected(fill_texture_zoom=val)

    def _on_fill_tex_rot_slider(self, val: int) -> None:
        if self._tool:
            self._tool.fill_texture_rotation = float(val)
        self._fill_tex_rot_spin.blockSignals(True)
        self._fill_tex_rot_spin.setValue(val)
        self._fill_tex_rot_spin.blockSignals(False)
        self._sync_fill_tex_rot_buttons(val)
        self._apply_to_selected(fill_texture_rotation=float(val))

    def _on_fill_tex_rot_spin(self, val: int) -> None:
        if self._tool:
            self._tool.fill_texture_rotation = float(val)
        self._fill_tex_rot_slider.blockSignals(True)
        self._fill_tex_rot_slider.setValue(val)
        self._fill_tex_rot_slider.blockSignals(False)
        self._sync_fill_tex_rot_buttons(val)
        self._apply_to_selected(fill_texture_rotation=float(val))

    def _on_fill_tex_rot_preset(self, degrees: int) -> None:
        if self._tool:
            self._tool.fill_texture_rotation = float(degrees)
        self._fill_tex_rot_slider.blockSignals(True)
        self._fill_tex_rot_slider.setValue(degrees)
        self._fill_tex_rot_slider.blockSignals(False)
        self._fill_tex_rot_spin.blockSignals(True)
        self._fill_tex_rot_spin.setValue(degrees)
        self._fill_tex_rot_spin.blockSignals(False)
        self._sync_fill_tex_rot_buttons(degrees)
        self._apply_to_selected(fill_texture_rotation=float(degrees))

    def _sync_fill_tex_rot_buttons(self, val: int) -> None:
        for i, deg in enumerate((0, 60, 90, 120, 180, 270)):
            self._fill_tex_rot_buttons[i].setChecked(deg == val)

    # --- Selection sync ---

    def _get_sketch_layer(self) -> SketchLayer | None:
        if not self._tool:
            return None
        layer = self._tool._project.layer_stack.active_layer
        if isinstance(layer, SketchLayer):
            return layer
        return None

    def _on_selection_changed(self, obj) -> None:
        """Called when the selected sketch object changes."""
        if obj:
            self._sync_widgets_from_object(obj)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh (tool-reactivation / layer-change)."""
        tool = self._tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        """Sync all widget values from a SketchObject."""
        # Safety-net: copy every dataclass field from obj → tool.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        if self._tool is not None:
            copy_object_style_to_tool(obj, self._tool)

        self._over_grid_cb.blockSignals(True)
        self._over_grid_cb.setChecked(obj.draw_over_grid)
        self._over_grid_cb.blockSignals(False)

        self._shape_combo.blockSignals(True)
        self._shape_combo.setCurrentText(_SHAPE_REVERSE.get(obj.shape_type, "Rectangle"))
        self._shape_combo.blockSignals(False)
        self._sides_container.setEnabled(obj.shape_type == "polygon")
        self._close_cb.setEnabled(obj.shape_type == "freehand")
        self._perfect_circle_cb.setEnabled(obj.shape_type == "ellipse")

        self._sides_spin.blockSignals(True)
        self._sides_spin.setValue(obj.num_sides)
        self._sides_spin.blockSignals(False)

        self._close_cb.blockSignals(True)
        self._close_cb.setChecked(obj.closed)
        self._close_cb.blockSignals(False)

        stroke_on = bool(getattr(obj, "stroke_enabled", True))
        self._stroke_enabled_cb.blockSignals(True)
        self._stroke_enabled_cb.setChecked(stroke_on)
        self._stroke_enabled_cb.blockSignals(False)
        self._stroke_container.setEnabled(stroke_on)

        update_color_btn(self._stroke_color_btn, QColor(obj.stroke_color))

        self._width_slider.blockSignals(True)
        self._width_slider.setValue(int(obj.stroke_width * 2))
        self._width_slider.blockSignals(False)
        self._width_spin.blockSignals(True)
        self._width_spin.setValue(obj.stroke_width)
        self._width_spin.blockSignals(False)

        stroke_type = getattr(obj, "stroke_type", "solid")
        self._stroke_type_combo.blockSignals(True)
        self._stroke_type_combo.setCurrentText(
            {"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"}.get(stroke_type, "Solid")
        )
        self._stroke_type_combo.blockSignals(False)
        self._dash_gap_widget.setEnabled(stroke_type != "solid")

        stroke_cap = getattr(obj, "stroke_cap", "round")
        self._stroke_cap_combo.blockSignals(True)
        self._stroke_cap_combo.setCurrentText(
            {"flat": "Flat", "round": "Round", "square": "Square"}.get(stroke_cap, "Round")
        )
        self._stroke_cap_combo.blockSignals(False)

        dash_len = getattr(obj, "dash_length", 8.0)
        self._dash_length_slider.blockSignals(True)
        self._dash_length_slider.setValue(max(1, round(dash_len * 10)))
        self._dash_length_slider.blockSignals(False)
        self._dash_length_spin.blockSignals(True)
        self._dash_length_spin.setValue(dash_len)
        self._dash_length_spin.blockSignals(False)

        gap_len = getattr(obj, "gap_length", 4.0)
        self._gap_length_slider.blockSignals(True)
        self._gap_length_slider.setValue(max(1, round(gap_len * 10)))
        self._gap_length_slider.blockSignals(False)
        self._gap_length_spin.blockSignals(True)
        self._gap_length_spin.setValue(gap_len)
        self._gap_length_spin.blockSignals(False)

        self._fill_cb.blockSignals(True)
        self._fill_cb.setChecked(obj.fill_enabled)
        self._fill_cb.blockSignals(False)
        self._fill_container.setEnabled(obj.fill_enabled)
        update_color_btn(self._fill_color_btn, QColor(obj.fill_color))

        # Fill type (M11: blockSignals to avoid undo pollution on selection)
        fill_type = getattr(obj, "fill_type", "color")
        _fill_btn = self._fill_type_group.button(1 if fill_type == "texture" else 0)
        _fill_btn.blockSignals(True)
        _fill_btn.setChecked(True)
        _fill_btn.blockSignals(False)
        self._fill_color_sub.setVisible(fill_type != "texture")
        self._fill_texture_sub.setVisible(fill_type == "texture")

        self._fill_opacity_slider.blockSignals(True)
        self._fill_opacity_slider.setValue(int(obj.fill_opacity * 100))
        self._fill_opacity_slider.blockSignals(False)
        self._fill_opacity_spin.blockSignals(True)
        self._fill_opacity_spin.setValue(int(round(obj.fill_opacity * 100)))
        self._fill_opacity_spin.blockSignals(False)

        # Texture fill widgets
        fill_tex_zoom = getattr(obj, "fill_texture_zoom", 1.0)
        fill_tex_rot = getattr(obj, "fill_texture_rotation", 0.0)
        self._fill_tex_zoom_slider.blockSignals(True)
        self._fill_tex_zoom_slider.setValue(max(1, round(fill_tex_zoom * 20)))
        self._fill_tex_zoom_slider.blockSignals(False)
        self._fill_tex_zoom_spin.blockSignals(True)
        self._fill_tex_zoom_spin.setValue(fill_tex_zoom)
        self._fill_tex_zoom_spin.blockSignals(False)
        self._fill_tex_rot_slider.blockSignals(True)
        self._fill_tex_rot_slider.setValue(int(fill_tex_rot))
        self._fill_tex_rot_slider.blockSignals(False)
        self._fill_tex_rot_spin.blockSignals(True)
        self._fill_tex_rot_spin.setValue(int(fill_tex_rot))
        self._fill_tex_rot_spin.blockSignals(False)
        self._sync_fill_tex_rot_buttons(int(fill_tex_rot))

        # Update fill texture browser selection
        fill_texture_id = getattr(obj, "fill_texture_id", "")
        if fill_texture_id and self._texture_catalog:
            self._selected_fill_texture = None
            for tex in self._texture_catalog.textures:
                if tex.id == fill_texture_id:
                    self._selected_fill_texture = tex
                    break
            self._update_fill_tex_selection()
        else:
            self._selected_fill_texture = None
            self._update_fill_tex_selection()

        self._rot_slider.blockSignals(True)
        self._rot_slider.setValue(int(obj.rotation) % 360)
        self._rot_slider.blockSignals(False)
        self._rot_spin.blockSignals(True)
        self._rot_spin.setValue(int(obj.rotation) % 360)
        self._rot_spin.blockSignals(False)

        # Update tool properties so new objects use same settings
        self._tool.stroke_color = obj.stroke_color
        self._tool.stroke_width = obj.stroke_width
        self._tool.stroke_type = getattr(obj, "stroke_type", "solid")
        self._tool.dash_length = getattr(obj, "dash_length", 8.0)
        self._tool.gap_length = getattr(obj, "gap_length", 4.0)
        self._tool.stroke_cap = getattr(obj, "stroke_cap", "round")
        self._tool.fill_enabled = obj.fill_enabled
        self._tool.fill_color = obj.fill_color
        self._tool.fill_opacity = obj.fill_opacity
        self._tool.fill_type = getattr(obj, "fill_type", "color")
        self._tool.fill_texture_id = getattr(obj, "fill_texture_id", "")
        self._tool.fill_texture_zoom = getattr(obj, "fill_texture_zoom", 1.0)
        self._tool.fill_texture_rotation = getattr(obj, "fill_texture_rotation", 0.0)
        self._tool.rotation = obj.rotation
        self._tool.draw_over_grid = obj.draw_over_grid
        self._tool.shape_type = obj.shape_type
        self._tool.num_sides = getattr(obj, "num_sides", 6)
        self._tool.closed = getattr(obj, "closed", True)

    def _apply_to_selected(self, **changes) -> None:
        """Apply property changes to the selected object via EditCommand."""
        if self._tool and self._tool.mode == "select" and self._tool.selected:
            layer = self._get_sketch_layer()
            if layer:
                cmd = EditSketchCommand(layer, self._tool.selected, **changes)
                self._tool._command_stack.execute(cmd)

    # --- Mode ---

    def _on_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool:
            return
        self._tool.mode = "draw" if btn_id == 0 else "select"
        self._tool._selected = None
        self._tool._interaction = None
        self._tool._notify_selection()
        self.dock._tool_manager.notify_cursor_changed()
        try:
            self.refresh_ui_from_tool()
        except Exception:
            pass
        try:
            self.sync_paint_mode_ui()
        except Exception:
            pass

    def _on_over_grid_changed(self, checked: bool) -> None:
        if not self._tool:
            return
        self._tool.draw_over_grid = checked
        self._apply_to_selected(draw_over_grid=checked)

    # --- Shape ---

    def _on_shape_changed(self, text: str) -> None:
        if not self._tool:
            return
        self._tool.shape_type = _SHAPE_MAP.get(text, "rect")
        self._sides_container.setEnabled(text == "Polygon")
        self._close_cb.setEnabled(text == "Freehand")
        self._perfect_circle_cb.setEnabled(text == "Ellipse")

    def _on_sides_changed(self, val: int) -> None:
        if self._tool:
            self._tool.num_sides = val
            self._apply_to_selected(num_sides=val)

    def _on_close_changed(self, checked: bool) -> None:
        if self._tool:
            self._tool.closed = checked
            self._apply_to_selected(closed=checked)

    def _on_perfect_circle_changed(self, checked: bool) -> None:
        if self._tool:
            self._tool.perfect_circle = checked

    def _on_snap_changed(self, checked: bool) -> None:
        if self._tool:
            self._tool.snap_to_grid = checked

    # --- Outline ---

    def _on_stroke_enabled_toggled(self, checked: bool) -> None:
        if not self._tool:
            return
        self._tool.stroke_enabled = bool(checked)
        self._stroke_container.setEnabled(bool(checked))
        self._apply_to_selected(stroke_enabled=bool(checked))

    def _on_stroke_color(self) -> None:
        if not self._tool:
            return
        color = QColorDialog.getColor(
            QColor(self._tool.stroke_color),
            self.dock.window(), "Outline Color",
        )
        if color.isValid():
            self._tool.stroke_color = color.name()
            update_color_btn(self._stroke_color_btn, color)
            self._apply_to_selected(stroke_color=color.name())

    def _on_width_slider(self, val: int) -> None:
        if not self._tool:
            return
        w = val / 2.0
        self._tool.stroke_width = w
        self._width_spin.blockSignals(True)
        self._width_spin.setValue(w)
        self._width_spin.blockSignals(False)
        self._apply_to_selected(stroke_width=w)

    def _on_width_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.stroke_width = val
        self._width_slider.blockSignals(True)
        self._width_slider.setValue(int(val * 2))
        self._width_slider.blockSignals(False)
        self._apply_to_selected(stroke_width=val)

    def _on_stroke_type(self, text: str) -> None:
        t = {"Solid": "solid", "Dashed": "dashed", "Dotted": "dotted"}.get(text, "solid")
        if self._tool:
            self._tool.stroke_type = t
            self._apply_to_selected(stroke_type=t)
        self._dash_gap_widget.setEnabled(t != "solid")

    def _on_stroke_cap(self, text: str) -> None:
        c = {"Flat": "flat", "Round": "round", "Square": "square"}.get(text, "round")
        if self._tool:
            self._tool.stroke_cap = c
            self._apply_to_selected(stroke_cap=c)

    def _on_dash_slider(self, val: int) -> None:
        real_val = val * 0.1
        if self._tool:
            self._tool.dash_length = real_val
        self._dash_length_spin.blockSignals(True)
        self._dash_length_spin.setValue(real_val)
        self._dash_length_spin.blockSignals(False)
        self._apply_to_selected(dash_length=real_val)

    def _on_dash_spin(self, val: float) -> None:
        if self._tool:
            self._tool.dash_length = val
        self._dash_length_slider.blockSignals(True)
        self._dash_length_slider.setValue(max(1, round(val * 10)))
        self._dash_length_slider.blockSignals(False)
        self._apply_to_selected(dash_length=val)

    def _on_gap_slider(self, val: int) -> None:
        real_val = val * 0.1
        if self._tool:
            self._tool.gap_length = real_val
        self._gap_length_spin.blockSignals(True)
        self._gap_length_spin.setValue(real_val)
        self._gap_length_spin.blockSignals(False)
        self._apply_to_selected(gap_length=real_val)

    def _on_gap_spin(self, val: float) -> None:
        if self._tool:
            self._tool.gap_length = val
        self._gap_length_slider.blockSignals(True)
        self._gap_length_slider.setValue(max(1, round(val * 10)))
        self._gap_length_slider.blockSignals(False)
        self._apply_to_selected(gap_length=val)

    # --- Fill ---

    def _on_fill_toggled(self, checked: bool) -> None:
        if self._tool:
            self._tool.fill_enabled = checked
            self._apply_to_selected(fill_enabled=checked)
        self._fill_container.setEnabled(checked)

    def _on_fill_type_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool:
            return
        ft = "texture" if btn_id == 1 else "color"
        self._tool.fill_type = ft
        self._fill_color_sub.setVisible(ft == "color")
        self._fill_texture_sub.setVisible(ft == "texture")
        self._apply_to_selected(fill_type=ft)

    def _on_fill_color(self) -> None:
        if not self._tool:
            return
        color = QColorDialog.getColor(
            QColor(self._tool.fill_color),
            self.dock.window(), "Fill Color",
        )
        if color.isValid():
            self._tool.fill_color = color.name()
            update_color_btn(self._fill_color_btn, color)
            self._apply_to_selected(fill_color=color.name())

    # --- Fill palette (palette combo + swatch grid) ---

    def _fill_refresh_palette_combo(self) -> None:
        if not hasattr(self, "_fill_palette_combo"):
            return
        self._fill_palette_combo.blockSignals(True)
        current = self._fill_palette_combo.currentText()
        self._fill_palette_combo.clear()
        for name in list_palettes():
            self._fill_palette_combo.addItem(name)
        idx = self._fill_palette_combo.findText(current)
        if idx >= 0:
            self._fill_palette_combo.setCurrentIndex(idx)
        self._fill_palette_combo.blockSignals(False)

    def _fill_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._fill_current_palette = load_palette(name)
        except Exception:
            self._fill_current_palette = None
        self._fill_selected_palette_idx = -1
        self._fill_rebuild_color_grid()

    def _fill_rebuild_color_grid(self) -> None:
        if not hasattr(self, "_fill_color_grid_layout"):
            return
        for btn in self._fill_palette_color_buttons:
            try:
                self._fill_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._fill_palette_color_buttons.clear()
        if not self._fill_current_palette:
            return
        for i, pc in enumerate(self._fill_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._fill_on_palette_color_clicked(idx)
            )
            self._fill_color_grid_layout.addWidget(btn, i // 4, i % 4)
            self._fill_palette_color_buttons.append(btn)

    def _fill_on_palette_color_clicked(self, idx: int) -> None:
        if (not self._fill_current_palette
                or idx >= len(self._fill_current_palette.colors)):
            return
        if 0 <= self._fill_selected_palette_idx < len(self._fill_palette_color_buttons):
            old_pc = self._fill_current_palette.colors[self._fill_selected_palette_idx]
            style_palette_swatch(
                self._fill_palette_color_buttons[self._fill_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._fill_selected_palette_idx = idx
        pc = self._fill_current_palette.colors[idx]
        style_palette_swatch(
            self._fill_palette_color_buttons[idx], pc.color, selected=True,
        )
        color = QColor(pc.color)
        if self._tool:
            self._tool.fill_color = color.name()
        update_color_btn(self._fill_color_btn, color)
        self._apply_to_selected(fill_color=color.name())

    def refresh_palette_catalog(self) -> None:
        """Called by the dock when the Palette Editor reports catalog changes."""
        self._fill_refresh_palette_combo()
        current = self._fill_palette_combo.currentText() if hasattr(self, "_fill_palette_combo") else ""
        if current:
            self._fill_on_palette_changed(current)

    def _on_fill_opacity_slider(self, val: int) -> None:
        if not self._tool:
            return
        o = val / 100.0
        self._tool.fill_opacity = o
        self._fill_opacity_spin.blockSignals(True)
        self._fill_opacity_spin.setValue(val)
        self._fill_opacity_spin.blockSignals(False)
        self._apply_to_selected(fill_opacity=o)

    def _on_fill_opacity_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.fill_opacity = val / 100.0
        self._fill_opacity_slider.blockSignals(True)
        self._fill_opacity_slider.setValue(val)
        self._fill_opacity_slider.blockSignals(False)
        self._apply_to_selected(fill_opacity=val / 100.0)

    # --- Shadow (layer-level) ---

    def _apply_shadow_to_layer(self, **changes) -> None:
        """Apply shadow property changes to the sketch layer."""
        layer = self._get_sketch_layer()
        if layer and self._tool:
            cmd = EditSketchLayerEffectsCommand(layer, **changes)
            self._tool._command_stack.execute(cmd)

    def sync_shadow_from_layer(self) -> None:
        """Sync shadow widgets from the active sketch layer."""
        layer = self._get_sketch_layer()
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

    def _on_shadow_toggled(self, checked: bool) -> None:
        self._apply_shadow_to_layer(shadow_enabled=checked)
        self._shadow_container.setEnabled(checked)

    def _on_shadow_type(self, text: str) -> None:
        t = "inner" if text == "Inner" else "outer"
        self._apply_shadow_to_layer(shadow_type=t)

    def _on_shadow_color(self) -> None:
        layer = self._get_sketch_layer()
        cur = layer.shadow_color if layer else "#000000"
        color = QColorDialog.getColor(
            QColor(cur), self.dock.window(), "Shadow Color",
        )
        if color.isValid():
            update_color_btn(self._shadow_color_btn, color)
            self._apply_shadow_to_layer(shadow_color=color.name())

    def _on_shadow_opacity_slider(self, val: int) -> None:
        o = val / 100.0
        self._shadow_opacity_spin.blockSignals(True)
        self._shadow_opacity_spin.setValue(val)
        self._shadow_opacity_spin.blockSignals(False)
        self._apply_shadow_to_layer(shadow_opacity=o)

    def _on_shadow_opacity_spin(self, val: int) -> None:
        self._shadow_opacity_slider.blockSignals(True)
        self._shadow_opacity_slider.setValue(val)
        self._shadow_opacity_slider.blockSignals(False)
        self._apply_shadow_to_layer(shadow_opacity=val / 100.0)

    def _on_shadow_angle_slider(self, val: int) -> None:
        self._shadow_angle_spin.blockSignals(True)
        self._shadow_angle_spin.setValue(val)
        self._shadow_angle_spin.blockSignals(False)
        self._apply_shadow_to_layer(shadow_angle=float(val))

    def _on_shadow_angle_spin(self, val: int) -> None:
        self._shadow_angle_slider.blockSignals(True)
        self._shadow_angle_slider.setValue(val)
        self._shadow_angle_slider.blockSignals(False)
        self._apply_shadow_to_layer(shadow_angle=float(val))

    def _on_shadow_dist_slider(self, val: int) -> None:
        self._shadow_dist_spin.blockSignals(True)
        self._shadow_dist_spin.setValue(float(val))
        self._shadow_dist_spin.blockSignals(False)
        self._apply_shadow_to_layer(shadow_distance=float(val))

    def _on_shadow_dist_spin(self, val: float) -> None:
        self._shadow_dist_slider.blockSignals(True)
        self._shadow_dist_slider.setValue(int(val))
        self._shadow_dist_slider.blockSignals(False)
        self._apply_shadow_to_layer(shadow_distance=val)

    def _on_shadow_spread_slider(self, val: int) -> None:
        self._shadow_spread_spin.blockSignals(True)
        self._shadow_spread_spin.setValue(val)
        self._shadow_spread_spin.blockSignals(False)
        self._apply_shadow_to_layer(shadow_spread=float(val))

    def _on_shadow_spread_spin(self, val: int) -> None:
        self._shadow_spread_slider.blockSignals(True)
        self._shadow_spread_slider.setValue(val)
        self._shadow_spread_slider.blockSignals(False)
        self._apply_shadow_to_layer(shadow_spread=float(val))

    def _on_shadow_size_slider(self, val: int) -> None:
        self._shadow_size_spin.blockSignals(True)
        self._shadow_size_spin.setValue(float(val))
        self._shadow_size_spin.blockSignals(False)
        self._apply_shadow_to_layer(shadow_size=float(val))

    def _on_shadow_size_spin(self, val: float) -> None:
        self._shadow_size_slider.blockSignals(True)
        self._shadow_size_slider.setValue(int(val))
        self._shadow_size_slider.blockSignals(False)
        self._apply_shadow_to_layer(shadow_size=val)

    # --- Rotation ---

    def _on_rot_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.rotation = float(val)
        self._rot_spin.blockSignals(True)
        self._rot_spin.setValue(val)
        self._rot_spin.blockSignals(False)
        self._apply_to_selected(rotation=float(val))

    def _on_rot_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.rotation = float(val)
        self._rot_slider.blockSignals(True)
        self._rot_slider.setValue(val)
        self._rot_slider.blockSignals(False)
        self._apply_to_selected(rotation=float(val))

    def _set_rotation(self, angle: int) -> None:
        if not self._tool:
            return
        self._tool.rotation = float(angle)
        self._rot_slider.blockSignals(True)
        self._rot_slider.setValue(angle)
        self._rot_slider.blockSignals(False)
        self._rot_spin.blockSignals(True)
        self._rot_spin.setValue(angle)
        self._rot_spin.blockSignals(False)
        self._apply_to_selected(rotation=float(angle))

    # ------------------------------------------------------------------
    # Layer-level Bevel && Emboss / Structure
    # ------------------------------------------------------------------

    def _set_sk_layer(self, name: str, value) -> None:
        """Mutate a sketch-layer-level attribute and live-repaint the canvas."""
        layer = self._get_sketch_layer()
        if layer is None:
            return
        setattr(layer, name, value)
        layer.mark_dirty()
        main_win = self.dock.window()
        canvas = getattr(main_win, "_canvas", None)
        if canvas is not None:
            canvas.update()

    def _sk_slider_spin_row(
        self, parent_layout, label, s_min, s_max, s_val,
        sp_min, sp_max, sp_step, sp_decimals, sp_val,
        on_slider, on_spin, suffix: str = "",
    ):
        """Add a labelled slider + spin row — label inline with slider/spin
        (same compact layout as the Draw layer's Bevel group).  Returns
        (slider, spin)."""
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(s_min, s_max)
        slider.setValue(s_val)
        slider.valueChanged.connect(on_slider)
        row.addWidget(slider, 1)
        if sp_decimals == 0:
            spin = QSpinBox()
            spin.setRange(int(sp_min), int(sp_max))
            spin.setValue(int(sp_val))
        else:
            spin = QDoubleSpinBox()
            spin.setRange(float(sp_min), float(sp_max))
            spin.setSingleStep(float(sp_step))
            spin.setDecimals(int(sp_decimals))
            spin.setValue(float(sp_val))
        if suffix:
            spin.setSuffix(suffix)
        spin.setFixedWidth(65)
        spin.valueChanged.connect(on_spin)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    def _build_sk_bevel_group(self, parent_layout) -> None:
        layer = self._get_sketch_layer()
        box = QGroupBox("Bevel && Emboss")
        gl = QVBoxLayout(box)
        gl.setContentsMargins(6, 4, 6, 4)
        gl.setSpacing(4)

        self._sk_bevel_cb = QCheckBox("Enable Bevel")
        self._sk_bevel_cb.setToolTip("Add a bevel & emboss lighting effect to the sketch layer")
        self._sk_bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._sk_bevel_cb.toggled.connect(self._on_sk_bevel_toggled)
        gl.addWidget(self._sk_bevel_cb)

        self._sk_bevel_container = QWidget()
        bc = QVBoxLayout(self._sk_bevel_container)
        bc.setContentsMargins(0, 0, 0, 0)

        self._sk_bevel_angle_slider, self._sk_bevel_angle_spin = self._sk_slider_spin_row(
            bc, "Angle:", 0, 360, int(layer.bevel_angle if layer else 120),
            0, 360, 1, 0, int(layer.bevel_angle if layer else 120),
            self._on_sk_bevel_angle_slider, self._on_sk_bevel_angle_spin, suffix="°")
        self._sk_bevel_angle_slider.setToolTip("Light source angle for the bevel effect (0° – 360°)")
        self._sk_bevel_angle_spin.setToolTip("Light source angle for the bevel effect (0° – 360°)")

        row = QHBoxLayout()
        row.addWidget(QLabel("Type:"))
        self._sk_bevel_type_combo = QComboBox()
        self._sk_bevel_type_combo.addItems(["Inner", "Outer"])
        self._sk_bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner")
        self._sk_bevel_type_combo.setToolTip("Inner: highlights inside the shape edges; Outer: highlights outside")
        self._sk_bevel_type_combo.currentTextChanged.connect(self._on_sk_bevel_type)
        row.addWidget(self._sk_bevel_type_combo, 1)
        bc.addLayout(row)

        self._sk_bevel_size_slider, self._sk_bevel_size_spin = self._sk_slider_spin_row(
            bc, "Size:", 1, 100, int((layer.bevel_size if layer else 3.0) * 2),
            0.5, 50.0, 0.5, 1, layer.bevel_size if layer else 3.0,
            self._on_sk_bevel_size_slider, self._on_sk_bevel_size_spin)
        self._sk_bevel_size_slider.setToolTip("Bevel highlight/shadow band width in px (0.5 – 50.0)")
        self._sk_bevel_size_spin.setToolTip("Bevel highlight/shadow band width in px (0.5 – 50.0)")
        self._sk_bevel_depth_slider, self._sk_bevel_depth_spin = self._sk_slider_spin_row(
            bc, "Depth:", 0, 100, int((layer.bevel_depth if layer else 0.5) * 100),
            0.0, 1.0, 0.05, 2, layer.bevel_depth if layer else 0.5,
            self._on_sk_bevel_depth_slider, self._on_sk_bevel_depth_spin)
        self._sk_bevel_depth_slider.setToolTip("Bevel effect intensity (0.0 – 1.0)")
        self._sk_bevel_depth_spin.setToolTip("Bevel effect intensity (0.0 – 1.0)")

        row = QHBoxLayout()
        row.addWidget(QLabel("Highlight:"))
        self._sk_bevel_hl_btn = QPushButton()
        self._sk_bevel_hl_btn.setFixedSize(40, 25)
        self._sk_bevel_hl_btn.setToolTip("Click to pick the bevel highlight color")
        update_color_btn(
            self._sk_bevel_hl_btn,
            QColor(layer.bevel_highlight_color if layer else "#ffffff"),
        )
        self._sk_bevel_hl_btn.clicked.connect(self._on_sk_bevel_hl_color)
        row.addWidget(self._sk_bevel_hl_btn)
        self._sk_bevel_hl_opacity = QSpinBox()
        self._sk_bevel_hl_opacity.setRange(0, 100)
        self._sk_bevel_hl_opacity.setSuffix("%")
        self._sk_bevel_hl_opacity.setFixedWidth(65)
        self._sk_bevel_hl_opacity.setValue(int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._sk_bevel_hl_opacity.setToolTip("Bevel highlight opacity (0 – 100%)")
        self._sk_bevel_hl_opacity.valueChanged.connect(self._on_sk_bevel_hl_opacity)
        row.addWidget(self._sk_bevel_hl_opacity)
        row.addStretch()
        bc.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Shadow:"))
        self._sk_bevel_sh_btn = QPushButton()
        self._sk_bevel_sh_btn.setFixedSize(40, 25)
        self._sk_bevel_sh_btn.setToolTip("Click to pick the bevel shadow color")
        update_color_btn(
            self._sk_bevel_sh_btn,
            QColor(layer.bevel_shadow_color if layer else "#000000"),
        )
        self._sk_bevel_sh_btn.clicked.connect(self._on_sk_bevel_sh_color)
        row.addWidget(self._sk_bevel_sh_btn)
        self._sk_bevel_sh_opacity = QSpinBox()
        self._sk_bevel_sh_opacity.setRange(0, 100)
        self._sk_bevel_sh_opacity.setSuffix("%")
        self._sk_bevel_sh_opacity.setFixedWidth(65)
        self._sk_bevel_sh_opacity.setValue(int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._sk_bevel_sh_opacity.setToolTip("Bevel shadow opacity (0 – 100%)")
        self._sk_bevel_sh_opacity.valueChanged.connect(self._on_sk_bevel_sh_opacity)
        row.addWidget(self._sk_bevel_sh_opacity)
        row.addStretch()
        bc.addLayout(row)

        gl.addWidget(self._sk_bevel_container)
        self._sk_bevel_container.setEnabled(layer.bevel_enabled if layer else False)

        # --- Structure sub-section ---
        self._sk_struct_cb = QCheckBox("Enable Structure")
        self._sk_struct_cb.setToolTip("Overlay a texture as a surface structure on the bevel effect")
        self._sk_struct_cb.setChecked(layer.structure_enabled if layer else False)
        self._sk_struct_cb.toggled.connect(self._on_sk_struct_toggled)
        gl.addWidget(self._sk_struct_cb)

        self._sk_struct_container = QWidget()
        stc = QVBoxLayout(self._sk_struct_container)
        stc.setContentsMargins(0, 0, 0, 0)

        tex_row = QHBoxLayout()
        tex_row.addWidget(QLabel("Texture:"))
        self._sk_struct_tex_combo = QComboBox()
        self._sk_struct_tex_combo.setMinimumWidth(100)
        self._sk_struct_tex_combo.setToolTip("Choose a texture to use as the surface structure pattern")
        self._refresh_sk_struct_tex_combo(layer)
        self._sk_struct_tex_combo.currentIndexChanged.connect(self._on_sk_struct_tex_changed)
        tex_row.addWidget(self._sk_struct_tex_combo, 1)
        stc.addLayout(tex_row)

        self._sk_struct_scale_slider, self._sk_struct_scale_spin = self._sk_slider_spin_row(
            stc, "Scale:", 10, 1000, int((layer.structure_scale if layer else 1.0) * 100),
            0.1, 10.0, 0.1, 2, layer.structure_scale if layer else 1.0,
            self._on_sk_struct_scale_slider, self._on_sk_struct_scale_spin)
        self._sk_struct_scale_slider.setToolTip("Scale of the structure texture (0.1x – 10.0x)")
        self._sk_struct_scale_spin.setToolTip("Scale of the structure texture (0.1x – 10.0x)")
        self._sk_struct_depth_slider, self._sk_struct_depth_spin = self._sk_slider_spin_row(
            stc, "Depth:", 0, 100, int(layer.structure_depth if layer else 50),
            0, 100, 1, 0, int(layer.structure_depth if layer else 50),
            self._on_sk_struct_depth_slider, self._on_sk_struct_depth_spin)
        self._sk_struct_depth_slider.setToolTip("How strongly the structure texture modulates the bevel (0 – 100)")
        self._sk_struct_depth_spin.setToolTip("How strongly the structure texture modulates the bevel (0 – 100)")

        self._sk_struct_invert_cb = QCheckBox("Invert")
        self._sk_struct_invert_cb.setToolTip("Invert the structure texture (swap light and dark regions)")
        self._sk_struct_invert_cb.setChecked(layer.structure_invert if layer else False)
        self._sk_struct_invert_cb.toggled.connect(self._on_sk_struct_invert)
        stc.addWidget(self._sk_struct_invert_cb)

        gl.addWidget(self._sk_struct_container)
        self._sk_struct_container.setEnabled(layer.structure_enabled if layer else False)

        parent_layout.addWidget(box)

    def _refresh_sk_struct_tex_combo(self, layer) -> None:
        """Structure picker — Pattern library (Edit > Edit Patterns…)."""
        from app.io.pattern_library import load_catalog as _load_patterns
        self._sk_struct_tex_combo.blockSignals(True)
        self._sk_struct_tex_combo.clear()
        self._sk_struct_tex_combo.addItem("(None)", "")
        patterns = _load_patterns().patterns
        current_id = (layer.structure_pattern_id if layer else None) or ""
        sel_idx = 0
        for i, pat in enumerate(patterns, start=1):
            self._sk_struct_tex_combo.addItem(pat.display_name, pat.id)
            if pat.id == current_id:
                sel_idx = i
        self._sk_struct_tex_combo.setCurrentIndex(sel_idx)
        self._sk_struct_tex_combo.blockSignals(False)

    # --- Bevel handlers ---
    def _on_sk_bevel_toggled(self, checked):
        self._sk_bevel_container.setEnabled(checked)
        self._set_sk_layer("bevel_enabled", bool(checked))

    def _on_sk_bevel_type(self, text):
        self._set_sk_layer("bevel_type", "outer" if text == "Outer" else "inner")

    def _on_sk_bevel_angle_slider(self, v):
        self._sk_bevel_angle_spin.blockSignals(True)
        self._sk_bevel_angle_spin.setValue(int(v))
        self._sk_bevel_angle_spin.blockSignals(False)
        self._set_sk_layer("bevel_angle", float(v))

    def _on_sk_bevel_angle_spin(self, v):
        self._sk_bevel_angle_slider.blockSignals(True)
        self._sk_bevel_angle_slider.setValue(int(v))
        self._sk_bevel_angle_slider.blockSignals(False)
        self._set_sk_layer("bevel_angle", float(v))

    def _on_sk_bevel_size_slider(self, v):
        val = v / 2.0
        self._sk_bevel_size_spin.blockSignals(True)
        self._sk_bevel_size_spin.setValue(val)
        self._sk_bevel_size_spin.blockSignals(False)
        self._set_sk_layer("bevel_size", val)

    def _on_sk_bevel_size_spin(self, v):
        self._sk_bevel_size_slider.blockSignals(True)
        self._sk_bevel_size_slider.setValue(int(v * 2))
        self._sk_bevel_size_slider.blockSignals(False)
        self._set_sk_layer("bevel_size", float(v))

    def _on_sk_bevel_depth_slider(self, v):
        val = v / 100.0
        self._sk_bevel_depth_spin.blockSignals(True)
        self._sk_bevel_depth_spin.setValue(val)
        self._sk_bevel_depth_spin.blockSignals(False)
        self._set_sk_layer("bevel_depth", val)

    def _on_sk_bevel_depth_spin(self, v):
        self._sk_bevel_depth_slider.blockSignals(True)
        self._sk_bevel_depth_slider.setValue(int(v * 100))
        self._sk_bevel_depth_slider.blockSignals(False)
        self._set_sk_layer("bevel_depth", float(v))

    def _on_sk_bevel_hl_color(self):
        layer = self._get_sketch_layer()
        if layer is None:
            return
        c = QColorDialog.getColor(QColor(layer.bevel_highlight_color), self.dock.window(), "Highlight")
        if c.isValid():
            update_color_btn(self._sk_bevel_hl_btn, c)
            self._set_sk_layer("bevel_highlight_color", c.name())

    def _on_sk_bevel_hl_opacity(self, v: int):
        self._set_sk_layer("bevel_highlight_opacity", v / 100.0)

    def _on_sk_bevel_sh_color(self):
        layer = self._get_sketch_layer()
        if layer is None:
            return
        c = QColorDialog.getColor(QColor(layer.bevel_shadow_color), self.dock.window(), "Shadow Color")
        if c.isValid():
            update_color_btn(self._sk_bevel_sh_btn, c)
            self._set_sk_layer("bevel_shadow_color", c.name())

    def _on_sk_bevel_sh_opacity(self, v: int):
        self._set_sk_layer("bevel_shadow_opacity", v / 100.0)

    # --- Structure handlers ---
    def _on_sk_struct_toggled(self, checked):
        self._sk_struct_container.setEnabled(checked)
        self._set_sk_layer("structure_enabled", bool(checked))

    def _on_sk_struct_tex_changed(self, idx: int):
        tex_id = self._sk_struct_tex_combo.itemData(idx) or ""
        self._set_sk_layer("structure_pattern_id", tex_id or None)

    def _on_sk_struct_scale_slider(self, v):
        val = v / 100.0
        self._sk_struct_scale_spin.blockSignals(True)
        self._sk_struct_scale_spin.setValue(val)
        self._sk_struct_scale_spin.blockSignals(False)
        self._set_sk_layer("structure_scale", val)

    def _on_sk_struct_scale_spin(self, v):
        self._sk_struct_scale_slider.blockSignals(True)
        self._sk_struct_scale_slider.setValue(int(v * 100))
        self._sk_struct_scale_slider.blockSignals(False)
        self._set_sk_layer("structure_scale", float(v))

    def _on_sk_struct_depth_slider(self, v):
        self._sk_struct_depth_spin.blockSignals(True)
        self._sk_struct_depth_spin.setValue(int(v))
        self._sk_struct_depth_spin.blockSignals(False)
        self._set_sk_layer("structure_depth", float(v))

    def _on_sk_struct_depth_spin(self, v):
        self._sk_struct_depth_slider.blockSignals(True)
        self._sk_struct_depth_slider.setValue(int(v))
        self._sk_struct_depth_slider.blockSignals(False)
        self._set_sk_layer("structure_depth", float(v))

    def _on_sk_struct_invert(self, checked):
        self._set_sk_layer("structure_invert", bool(checked))
