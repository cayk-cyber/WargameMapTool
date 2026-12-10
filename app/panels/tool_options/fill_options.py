"""Fill tool options builder."""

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
    QFormLayout,
    QFrame,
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

from app.io.palette_manager import (
    ColorPalette,
    ensure_default_palette,
    list_palettes,
    load_palette,
)
from app.io.texture_library import (
    LibraryTexture,
    TextureCatalog,
    load_catalog as load_texture_catalog,
)
from app.commands.fill_commands import FillAllCommand
from app.panels.texture_manager_dialog import TextureManagerDialog
from app.panels.tool_options.helpers import (
    PALETTE_GRID_COLS,
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.panels.tool_options.sidebar_widgets import TextureBrowserSidebar
from app.tools.fill_tool import FillTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class FillOptions:
    """Builds and manages the fill tool options UI."""

    _RADIUS_PRESETS = (0, 1, 2, 3, 5, 10)

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._fill_tool: FillTool | None = None
        self._selected_palette_idx: int = -1
        self._current_palette: ColorPalette | None = None
        self._palette_color_buttons: list[QPushButton] = []
        self._texture_catalog: TextureCatalog | None = None
        self._texture_thumb_cache: dict[str, QPixmap] = {}
        self._texture_browser_buttons: dict[str, QToolButton] = {}
        self._selected_browser_texture: LibraryTexture | None = None
        self._texture_sidebar: TextureBrowserSidebar | None = None
        self._radius_buttons: list[QPushButton] = []
        # Stipple texture browser state
        self._stip_tex_buttons: dict[str, QToolButton] = {}
        self._stip_selected_texture: LibraryTexture | None = None
        self._stip_tex_sidebar: TextureBrowserSidebar | None = None

    def create(self, tool: FillTool) -> QWidget:
        """Build fill options widget."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        # Store references for palette and texture interaction
        self._fill_tool = tool
        # Keep Radius slider + spin box synced when the tool mutates fill_radius
        # via the [ / ] keyboard shortcuts.
        tool._radius_changed_cb = self._sync_radius_from_tool
        # After a Select-mode pickup, do a deep UI refresh so every
        # widget shows the picked-up style.
        tool._selection_pickup_cb = self.refresh_ui_from_tool
        self._selected_palette_idx = -1
        self._current_palette = None
        self._palette_color_buttons = []
        self._texture_catalog = load_texture_catalog()
        self._texture_thumb_cache = {}
        self._texture_browser_buttons = {}
        self._selected_browser_texture = None

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        # Top-level mode: Hex / Dot Color / Coord Color / Hex Edge
        hex_btn = QPushButton("Hex")
        hex_btn.setCheckable(True)
        hex_btn.setToolTip("Fill hexes with a solid color or texture")
        dot_color_btn = QPushButton("Dot Color")
        dot_color_btn.setCheckable(True)
        dot_color_btn.setToolTip("Change the center-dot color of clicked hexes")
        coord_color_btn = QPushButton("Coord Color")
        coord_color_btn.setCheckable(True)
        coord_color_btn.setToolTip("Change the coordinate label color of clicked hexes")
        hex_edge_btn = QPushButton("Hex Edge")
        hex_edge_btn.setCheckable(True)
        hex_edge_btn.setToolTip("Paint a colored band along individual hex edges")
        stipple_btn = QPushButton("Stipple")
        stipple_btn.setCheckable(True)
        stipple_btn.setToolTip("Fill hexes with a stipple (dot-spread) pattern")
        grunge_btn = QPushButton("Grunge")
        grunge_btn.setCheckable(True)
        grunge_btn.setToolTip("Fill hexes with organic-boundary grunge contours")
        hide_hex_btn = QPushButton("Hide Hex")
        hide_hex_btn.setCheckable(True)
        hide_hex_btn.setToolTip(
            "Hide Hex: click to suppress the center dot, coordinate and any "
            "hexsides touching that hex. Right-click to restore it."
        )
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setToolTip(
            "Select Mode: left-click a hex to PICK UP its Hex fill "
            "(colour/texture + opacity/hardness/extend) OR its Grunge "
            "— controlled by the Selection group — and copy every "
            "setting onto the tool so the next paint stroke matches."
        )

        self._fill_mode_group = QButtonGroup(widget)
        self._fill_mode_group.setExclusive(True)
        self._fill_mode_group.addButton(hex_btn, 0)
        self._fill_mode_group.addButton(dot_color_btn, 1)
        self._fill_mode_group.addButton(coord_color_btn, 3)
        self._fill_mode_group.addButton(hex_edge_btn, 2)
        self._fill_mode_group.addButton(stipple_btn, 4)
        self._fill_mode_group.addButton(grunge_btn, 5)
        self._fill_mode_group.addButton(hide_hex_btn, 6)
        self._fill_mode_group.addButton(select_btn, 7)
        self._fill_mode_group.idToggled.connect(self._on_fill_mode_changed)

        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(hex_btn, 0, 0)
        mode_grid.addWidget(dot_color_btn, 0, 1)
        mode_grid.addWidget(coord_color_btn, 1, 0)
        mode_grid.addWidget(hex_edge_btn, 1, 1)
        mode_grid.addWidget(stipple_btn, 2, 0)
        mode_grid.addWidget(grunge_btn, 2, 1)
        mode_grid.addWidget(hide_hex_btn, 3, 0)
        mode_grid.addWidget(select_btn, 3, 1)
        mode_gl.addLayout(mode_grid)

        # Restore top-level mode (block signals — dependent widgets not yet created)
        self._fill_mode_group.blockSignals(True)
        if tool.paint_mode in ("hex_fill", "texture"):
            self._fill_mode_group.button(0).setChecked(True)  # Hex
        elif tool.paint_mode == "dot_color":
            self._fill_mode_group.button(1).setChecked(True)
        elif tool.paint_mode == "coord_color":
            self._fill_mode_group.button(3).setChecked(True)
        elif tool.paint_mode == "stipple":
            self._fill_mode_group.button(4).setChecked(True)
        elif tool.paint_mode == "grunge":
            self._fill_mode_group.button(5).setChecked(True)
        elif tool.paint_mode == "hide_hex":
            self._fill_mode_group.button(6).setChecked(True)
        elif tool.paint_mode == "select":
            self._fill_mode_group.button(7).setChecked(True)
        else:
            self._fill_mode_group.button(2).setChecked(True)  # hex_edge
        self._fill_mode_group.blockSignals(False)

        layout.addWidget(mode_group)

        # ===== Selection group (visible only in Select mode) =====
        # Two radio buttons: Hex / Grunge — controls whether a left-click
        # in Select mode picks up the hex's Color/Texture fill OR its
        # Grunge body.  After pickup, every setting is copied onto the
        # tool and the mode flips back to the matching paint-mode so the
        # user can keep drawing with identical style.
        self._fill_selection_group = QGroupBox("Selection")
        sel_gl = QVBoxLayout(self._fill_selection_group)
        sel_gl.setContentsMargins(6, 4, 6, 4)
        sel_gl.setSpacing(4)
        sel_hex_btn = QPushButton("Hex")
        sel_hex_btn.setCheckable(True)
        sel_hex_btn.setToolTip(
            "Pick up the Hex Color or Texture fill of the clicked hex "
            "(including Opacity / Hardness / Extend-past-map-edge)."
        )
        sel_grunge_btn = QPushButton("Grunge")
        sel_grunge_btn.setCheckable(True)
        sel_grunge_btn.setToolTip(
            "Pick up the Grunge body of the clicked hex — every Shape, "
            "Outline, Opacity, Hardness, Erode and Extend setting."
        )
        self._fill_select_target_group = QButtonGroup(widget)
        self._fill_select_target_group.setExclusive(True)
        self._fill_select_target_group.addButton(sel_hex_btn, 0)
        self._fill_select_target_group.addButton(sel_grunge_btn, 1)
        self._fill_select_target_group.idToggled.connect(
            self._on_fill_select_target_changed,
        )
        sel_grid = QGridLayout()
        sel_grid.setSpacing(4)
        sel_grid.addWidget(sel_hex_btn, 0, 0)
        sel_grid.addWidget(sel_grunge_btn, 0, 1)
        sel_gl.addLayout(sel_grid)
        self._fill_select_target_group.blockSignals(True)
        if tool.select_target == "grunge":
            sel_grunge_btn.setChecked(True)
        else:
            sel_hex_btn.setChecked(True)
        self._fill_select_target_group.blockSignals(False)
        self._fill_selection_group.setVisible(tool.paint_mode == "select")
        layout.addWidget(self._fill_selection_group)

        # ===== Hide group (visible only in Hide Hex mode) =====
        # Two radio buttons: Full Hex / Coordinates only — controls
        # whether a left-click in Hide mode suppresses the entire hex
        # (dot + coord + hexsides) or JUST the coordinate label.
        self._fill_hide_group = QGroupBox("Hide Target")
        hide_gl = QVBoxLayout(self._fill_hide_group)
        hide_gl.setContentsMargins(6, 4, 6, 4)
        hide_gl.setSpacing(4)
        hide_full_btn = QPushButton("Full Hex")
        hide_full_btn.setCheckable(True)
        hide_full_btn.setToolTip(
            "Suppress the center dot, coordinate label AND every hexside "
            "touching the clicked hex."
        )
        hide_coord_btn = QPushButton("Coordinates")
        hide_coord_btn.setCheckable(True)
        hide_coord_btn.setToolTip(
            "Suppress ONLY the coordinate label of the clicked hex.  "
            "Center dot and hexsides remain visible."
        )
        self._fill_hide_target_group = QButtonGroup(widget)
        self._fill_hide_target_group.setExclusive(True)
        self._fill_hide_target_group.addButton(hide_full_btn, 0)
        self._fill_hide_target_group.addButton(hide_coord_btn, 1)
        self._fill_hide_target_group.idToggled.connect(
            self._on_fill_hide_target_changed,
        )
        hide_grid = QGridLayout()
        hide_grid.setSpacing(4)
        hide_grid.addWidget(hide_full_btn, 0, 0)
        hide_grid.addWidget(hide_coord_btn, 0, 1)
        hide_gl.addLayout(hide_grid)
        self._fill_hide_target_group.blockSignals(True)
        if getattr(tool, "hide_target", "full") == "coord":
            hide_coord_btn.setChecked(True)
        else:
            hide_full_btn.setChecked(True)
        self._fill_hide_target_group.blockSignals(False)
        self._fill_hide_group.setVisible(tool.paint_mode == "hide_hex")
        layout.addWidget(self._fill_hide_group)

        # ===== Paint Mode group (visible only when Hex is selected) =====
        self._fill_paint_mode_container = QGroupBox("Paint Mode")
        pm_layout = QHBoxLayout(self._fill_paint_mode_container)
        pm_layout.setContentsMargins(6, 4, 6, 4)
        color_pm_btn = QPushButton("Color")
        color_pm_btn.setCheckable(True)
        color_pm_btn.setToolTip("Fill hexes with a solid color")
        texture_pm_btn = QPushButton("Texture")
        texture_pm_btn.setCheckable(True)
        texture_pm_btn.setToolTip("Fill hexes with a tiled texture")
        self._fill_paint_mode_group = QButtonGroup(widget)
        self._fill_paint_mode_group.setExclusive(True)
        self._fill_paint_mode_group.addButton(color_pm_btn, 0)
        self._fill_paint_mode_group.addButton(texture_pm_btn, 1)
        self._fill_paint_mode_group.idToggled.connect(self._on_fill_paint_mode_changed)
        pm_layout.addWidget(color_pm_btn)
        pm_layout.addWidget(texture_pm_btn)

        # Restore paint mode (block signals — dependent widgets not yet created)
        # Texture toggle applies to both Hex and Stipple modes
        self._fill_paint_mode_group.blockSignals(True)
        if tool.paint_mode == "texture" or tool.stipple_texture_id is not None:
            self._fill_paint_mode_group.button(1).setChecked(True)  # Texture
        else:
            self._fill_paint_mode_group.button(0).setChecked(True)  # Color
        self._fill_paint_mode_group.blockSignals(False)

        layout.addWidget(self._fill_paint_mode_container)

        # ===== Color group (with palette merged inside) =====
        self._fill_color_group = QGroupBox("Color")
        color_gl = QVBoxLayout(self._fill_color_group)
        color_gl.setContentsMargins(6, 4, 6, 4)
        color_gl.setSpacing(4)

        color_layout = QHBoxLayout()
        color_layout.addWidget(QLabel("Color:"))
        self._fill_color_btn = QPushButton()
        self._fill_color_btn.setFixedSize(40, 25)
        self._fill_color_btn.setToolTip("Click to choose the fill color")
        update_color_btn(self._fill_color_btn, tool.current_color)

        def pick_color():
            color = QColorDialog.getColor(tool.current_color, self.dock, "Pick Fill Color")
            if color.isValid():
                tool.current_color = color
                update_color_btn(self._fill_color_btn, color)

        self._fill_color_btn.clicked.connect(pick_color)
        color_layout.addWidget(self._fill_color_btn)
        color_layout.addStretch()
        color_gl.addLayout(color_layout)

        # --- Palette section (merged into color group) ---
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        color_gl.addWidget(separator)

        self._palette_combo = QComboBox()
        self._palette_combo.setToolTip("Select a color palette for the swatch grid")
        color_gl.addLayout(make_palette_row(self._palette_combo, self.dock))

        self._color_grid_widget = QWidget()
        self._color_grid_layout = QGridLayout(self._color_grid_widget)
        self._color_grid_layout.setSpacing(3)
        self._color_grid_layout.setContentsMargins(0, 0, 0, 0)
        color_gl.addWidget(self._color_grid_widget)

        layout.addWidget(self._fill_color_group)

        # ===== Texture group =====
        self._fill_texture_group = QGroupBox("Texture")
        texture_gl = QVBoxLayout(self._fill_texture_group)
        texture_gl.setContentsMargins(6, 4, 6, 4)
        texture_gl.setSpacing(4)

        # Game filter
        tex_game_layout = QHBoxLayout()
        tex_game_layout.addWidget(QLabel("Game:"))
        self._tex_game_combo = QComboBox()
        self._tex_game_combo.setMinimumWidth(80)
        self._tex_game_combo.setToolTip("Filter textures by game pack")
        self._tex_game_combo.currentTextChanged.connect(self._on_texture_filter_changed)
        tex_game_layout.addWidget(self._tex_game_combo, stretch=1)
        texture_gl.addLayout(tex_game_layout)

        # Category filter
        tex_cat_layout = QHBoxLayout()
        tex_cat_layout.addWidget(QLabel("Category:"))
        self._tex_category_combo = QComboBox()
        self._tex_category_combo.setMinimumWidth(80)
        self._tex_category_combo.setToolTip("Filter textures by category")
        self._tex_category_combo.currentTextChanged.connect(self._on_texture_filter_changed)
        tex_cat_layout.addWidget(self._tex_category_combo, stretch=1)
        texture_gl.addLayout(tex_cat_layout)

        # Scope filter (All / User Only)
        tex_scope_layout = QHBoxLayout()
        tex_scope_layout.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._tex_scope_combo = make_texture_scope_combo(
            self._fill_texture_group, self._on_texture_filter_changed,
        )
        tex_scope_layout.addWidget(self._tex_scope_combo, stretch=1)
        texture_gl.addLayout(tex_scope_layout)

        # Search
        tex_search_layout = QHBoxLayout()
        tex_search_layout.addWidget(QLabel("Search:"))
        self._tex_search_edit = QLineEdit()
        self._tex_search_edit.setPlaceholderText("Filter by name...")
        self._tex_search_edit.setToolTip("Filter textures by display name")
        self._tex_search_edit.textChanged.connect(self._on_texture_filter_changed)
        tex_search_layout.addWidget(self._tex_search_edit, stretch=1)
        texture_gl.addLayout(tex_search_layout)

        # Thumbnail grid
        self._tex_scroll = QScrollArea()
        self._tex_scroll.setWidgetResizable(True)
        self._tex_scroll.setFixedHeight(210)
        self._tex_grid_container = QWidget()
        self._tex_grid_layout = QGridLayout(self._tex_grid_container)
        self._tex_grid_layout.setSpacing(4)
        self._tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._tex_scroll.setWidget(self._tex_grid_container)
        texture_gl.addWidget(self._tex_scroll)

        # Manager + Expand buttons
        tex_btn_layout = QHBoxLayout()
        tex_manager_btn = QPushButton("Manager...")
        tex_manager_btn.setToolTip("Open the Texture Manager to add or remove textures")
        tex_manager_btn.clicked.connect(self._on_open_texture_manager)
        tex_btn_layout.addWidget(tex_manager_btn)
        self._tex_expand_btn = QPushButton("Expand")
        self._tex_expand_btn.setCheckable(True)
        self._tex_expand_btn.setToolTip("Show textures in an expanded sidebar panel")
        self._tex_expand_btn.clicked.connect(self._on_toggle_texture_sidebar)
        tex_btn_layout.addWidget(self._tex_expand_btn)
        texture_gl.addLayout(tex_btn_layout)

        # Separator before transform controls
        tex_sep = QFrame()
        tex_sep.setFrameShape(QFrame.Shape.HLine)
        tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        texture_gl.addWidget(tex_sep)

        # Zoom (single-row label + slider + spin — matches Draw / Path layers)
        tex_zoom_row = QHBoxLayout()
        tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_zoom_slider.setRange(1, 100)
        self._tex_zoom_slider.setValue(max(1, round(tool.texture_zoom * 20)))
        self._tex_zoom_slider.setToolTip("Texture zoom level (0.05–5.0×)")
        self._tex_zoom_slider.valueChanged.connect(self._on_tex_zoom_slider)
        tex_zoom_row.addWidget(self._tex_zoom_slider, stretch=1)
        self._tex_zoom_spin = QDoubleSpinBox()
        self._tex_zoom_spin.setRange(0.05, 5.0)
        self._tex_zoom_spin.setSingleStep(0.05)
        self._tex_zoom_spin.setDecimals(2)
        self._tex_zoom_spin.setSuffix("x")
        self._tex_zoom_spin.setValue(tool.texture_zoom)
        self._tex_zoom_spin.setFixedWidth(70)
        self._tex_zoom_spin.setToolTip("Texture zoom level (0.05–5.0×)")
        self._tex_zoom_spin.valueChanged.connect(self._on_tex_zoom_spin)
        tex_zoom_row.addWidget(self._tex_zoom_spin)
        texture_gl.addLayout(tex_zoom_row)

        # Offset X
        tex_ox_row = QHBoxLayout()
        tex_ox_row.addWidget(QLabel("Offset X:"))
        self._tex_offset_x_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_offset_x_slider.setRange(-500, 500)
        self._tex_offset_x_slider.setValue(int(tool.texture_offset_x))
        self._tex_offset_x_slider.setToolTip("Horizontal texture offset in world pixels (−500 … +500 px)")
        self._tex_offset_x_slider.valueChanged.connect(self._on_tex_ox_slider)
        tex_ox_row.addWidget(self._tex_offset_x_slider, stretch=1)
        self._tex_offset_x_spin = QDoubleSpinBox()
        self._tex_offset_x_spin.setRange(-500.0, 500.0)
        self._tex_offset_x_spin.setSingleStep(1.0)
        self._tex_offset_x_spin.setDecimals(1)
        self._tex_offset_x_spin.setSuffix(" px")
        self._tex_offset_x_spin.setValue(tool.texture_offset_x)
        self._tex_offset_x_spin.setFixedWidth(80)
        self._tex_offset_x_spin.setToolTip("Horizontal texture offset in world pixels (−500 … +500 px)")
        self._tex_offset_x_spin.valueChanged.connect(self._on_tex_ox_spin)
        tex_ox_row.addWidget(self._tex_offset_x_spin)
        texture_gl.addLayout(tex_ox_row)

        # Offset Y
        tex_oy_row = QHBoxLayout()
        tex_oy_row.addWidget(QLabel("Offset Y:"))
        self._tex_offset_y_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_offset_y_slider.setRange(-500, 500)
        self._tex_offset_y_slider.setValue(int(tool.texture_offset_y))
        self._tex_offset_y_slider.setToolTip("Vertical texture offset in world pixels (−500 … +500 px)")
        self._tex_offset_y_slider.valueChanged.connect(self._on_tex_oy_slider)
        tex_oy_row.addWidget(self._tex_offset_y_slider, stretch=1)
        self._tex_offset_y_spin = QDoubleSpinBox()
        self._tex_offset_y_spin.setRange(-500.0, 500.0)
        self._tex_offset_y_spin.setSingleStep(1.0)
        self._tex_offset_y_spin.setDecimals(1)
        self._tex_offset_y_spin.setSuffix(" px")
        self._tex_offset_y_spin.setValue(tool.texture_offset_y)
        self._tex_offset_y_spin.setFixedWidth(80)
        self._tex_offset_y_spin.setToolTip("Vertical texture offset in world pixels (−500 … +500 px)")
        self._tex_offset_y_spin.valueChanged.connect(self._on_tex_oy_spin)
        tex_oy_row.addWidget(self._tex_offset_y_spin)
        texture_gl.addLayout(tex_oy_row)

        # Rotation
        tex_rot_row = QHBoxLayout()
        tex_rot_row.addWidget(QLabel("Rotation:"))
        self._tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_rotation_slider.setRange(0, 359)
        self._tex_rotation_slider.setValue(int(tool.texture_rotation))
        self._tex_rotation_slider.setToolTip("Texture rotation angle (0\u2013359\u00b0)")
        self._tex_rotation_slider.valueChanged.connect(self._on_tex_rot_slider)
        tex_rot_row.addWidget(self._tex_rotation_slider, stretch=1)
        self._tex_rotation_spin = QSpinBox()
        self._tex_rotation_spin.setRange(0, 359)
        self._tex_rotation_spin.setSuffix("\u00b0")
        self._tex_rotation_spin.setWrapping(True)
        self._tex_rotation_spin.setValue(int(tool.texture_rotation))
        self._tex_rotation_spin.setFixedWidth(60)
        self._tex_rotation_spin.setToolTip("Texture rotation angle (0\u2013359\u00b0)")
        self._tex_rotation_spin.valueChanged.connect(self._on_tex_rot_spin)
        tex_rot_row.addWidget(self._tex_rotation_spin)
        texture_gl.addLayout(tex_rot_row)

        # Rotation preset buttons
        self._tex_rot_buttons: list[QPushButton] = []
        tex_rot_btn_layout = QHBoxLayout()
        tex_rot_btn_layout.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(40)
            btn.setChecked(deg == int(tool.texture_rotation))
            btn.setToolTip(f"Set texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_tex_rot_preset(d))
            tex_rot_btn_layout.addWidget(btn)
            self._tex_rot_buttons.append(btn)
        tex_rot_btn_layout.addStretch()
        texture_gl.addLayout(tex_rot_btn_layout)

        layout.addWidget(self._fill_texture_group)

        # ===== Hex outer group =====
        # In Hex-fill/Texture modes the Paint Mode + Color + Texture groups
        # are nested inside this "Hex" wrapper (mirrors the Hexside layer's
        # "Hexside" group in Place mode).  For Stipple / Grunge modes the
        # same shared widgets get re-parented into the Stipple / Grunge
        # group layouts at the top — see _apply_fill_mode_visibility().
        self._fill_hex_group = QGroupBox("Hex")
        self._fill_hex_group_layout = QVBoxLayout(self._fill_hex_group)
        self._fill_hex_group_layout.setContentsMargins(6, 4, 6, 4)
        self._fill_hex_group_layout.setSpacing(4)
        self._fill_hex_group.setVisible(False)
        layout.addWidget(self._fill_hex_group)

        # ---- Per-hex Opacity + Hardness (bottom of the Hex group) ----
        # Opacity: 0..1 scaling applied to the hex fill at paint time.
        # Hardness: 1.0 = crisp edges; < 1.0 feathers the edges that face
        # a neighbour with a different (or no) fill.  Same-fill
        # neighbours always stay hard so matching-colour regions
        # merge into one visual blob.

        fh_op_row = QHBoxLayout()
        fh_op_row.addWidget(QLabel("Opacity:"))
        self._fill_hex_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_hex_opacity_slider.setRange(0, 100)
        self._fill_hex_opacity_slider.setValue(int(round(tool.fill_opacity * 100)))
        self._fill_hex_opacity_slider.setToolTip(
            "Opacity for new Hex fills (0 – 100 %).  Only applied to hexes "
            "painted while this slider is set."
        )
        self._fill_hex_opacity_slider.valueChanged.connect(
            self._on_fill_hex_opacity_slider,
        )
        fh_op_row.addWidget(self._fill_hex_opacity_slider, stretch=1)
        self._fill_hex_opacity_spin = QSpinBox()
        self._fill_hex_opacity_spin.setRange(0, 100)
        self._fill_hex_opacity_spin.setSuffix(" %")
        self._fill_hex_opacity_spin.setFixedWidth(70)
        self._fill_hex_opacity_spin.setValue(int(round(tool.fill_opacity * 100)))
        self._fill_hex_opacity_spin.valueChanged.connect(
            self._on_fill_hex_opacity_spin,
        )
        fh_op_row.addWidget(self._fill_hex_opacity_spin)

        fh_hd_row = QHBoxLayout()
        fh_hd_row.addWidget(QLabel("Hardness:"))
        self._fill_hex_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_hex_hardness_slider.setRange(0, 100)
        self._fill_hex_hardness_slider.setValue(int(round(tool.fill_hardness * 100)))
        self._fill_hex_hardness_slider.setToolTip(
            "Edge hardness for new Hex fills (0 – 100 %).  100 % = crisp "
            "polygon edge.  Lower values feather the edges that face a "
            "neighbour with a DIFFERENT fill or none; neighbours with the "
            "same fill always stay hard."
        )
        self._fill_hex_hardness_slider.valueChanged.connect(
            self._on_fill_hex_hardness_slider,
        )
        fh_hd_row.addWidget(self._fill_hex_hardness_slider, stretch=1)
        self._fill_hex_hardness_spin = QSpinBox()
        self._fill_hex_hardness_spin.setRange(0, 100)
        self._fill_hex_hardness_spin.setSuffix(" %")
        self._fill_hex_hardness_spin.setFixedWidth(70)
        self._fill_hex_hardness_spin.setValue(int(round(tool.fill_hardness * 100)))
        self._fill_hex_hardness_spin.valueChanged.connect(
            self._on_fill_hex_hardness_spin,
        )
        fh_hd_row.addWidget(self._fill_hex_hardness_spin)

        self._fill_hex_group_layout.addLayout(fh_op_row)
        self._fill_hex_group_layout.addLayout(fh_hd_row)

        self._fill_hex_extend_cb = QCheckBox("Extend past map edge")
        self._fill_hex_extend_cb.setChecked(bool(tool.fill_extend_at_edge))
        self._fill_hex_extend_cb.setToolTip(
            "When Hardness < 100 % and a hex sits at the outer map "
            "boundary, keep the edges that face OUT of the map hard "
            "(no inward fade).  The grid clip then cuts the hex flush "
            "with the map boundary — same mechanism as the Grunge "
            "mode option of the same name."
        )
        self._fill_hex_extend_cb.toggled.connect(
            self._on_fill_hex_extend_toggled,
        )
        self._fill_hex_group_layout.addWidget(self._fill_hex_extend_cb)

        # Default "home" for the shared widgets so we always know where to
        # restore them (used for Dot Color / Coord Color / Hex Edge modes).
        self._fill_shared_home_layout = layout

        # ===== Edge group (visible only in hex_edge mode) =====
        self._fill_edge_group = QGroupBox("Edge")
        edge_gl = QVBoxLayout(self._fill_edge_group)
        edge_gl.setContentsMargins(6, 4, 6, 4)
        edge_gl.setSpacing(4)

        # Type: Solid / Dashed / Dotted.  Dashed + Dotted expose a
        # Dash / Gap row below for per-edge pattern tuning.
        edge_type_row = QHBoxLayout()
        edge_type_row.addWidget(QLabel("Type:"))
        self._edge_type_combo = QComboBox()
        for label, key in (
            ("Solid", "solid"),
            ("Dashed", "dashed"),
            ("Dotted", "dotted"),
        ):
            self._edge_type_combo.addItem(label, key)
        idx = self._edge_type_combo.findData(
            getattr(tool, "edge_line_type", "solid"),
        )
        if idx >= 0:
            self._edge_type_combo.setCurrentIndex(idx)
        self._edge_type_combo.setToolTip(
            "Solid = continuous band; Dashed = evenly-spaced strokes "
            "along the edge; Dotted = round dots.  Dash / Gap lengths "
            "below only apply when Type ≠ Solid."
        )
        self._edge_type_combo.currentIndexChanged.connect(
            self._on_edge_type_changed,
        )
        edge_type_row.addWidget(self._edge_type_combo, 1)
        edge_gl.addLayout(edge_type_row)

        # Dash + Gap length row (only meaningful when Type != solid).
        # Kept in a dedicated container so visibility can be toggled.
        self._edge_dash_container = QWidget()
        _dash_vl = QVBoxLayout(self._edge_dash_container)
        _dash_vl.setContentsMargins(0, 0, 0, 0)
        _dash_vl.setSpacing(4)

        dash_row = QHBoxLayout()
        dash_row.addWidget(QLabel("Dash:"))
        self._edge_dash_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_dash_slider.setRange(1, 100)  # 0.1 .. 10.0 mm
        self._edge_dash_slider.setValue(
            max(1, int(round(float(tool.edge_dash_length) * 10))),
        )
        self._edge_dash_slider.setToolTip(
            "Length of ONE dash segment in world units (mm)."
        )
        self._edge_dash_slider.valueChanged.connect(
            self._on_edge_dash_slider,
        )
        dash_row.addWidget(self._edge_dash_slider, stretch=1)
        self._edge_dash_spin = QDoubleSpinBox()
        self._edge_dash_spin.setRange(0.1, 10.0)
        self._edge_dash_spin.setSingleStep(0.1)
        self._edge_dash_spin.setDecimals(1)
        self._edge_dash_spin.setValue(float(tool.edge_dash_length))
        self._edge_dash_spin.setFixedWidth(65)
        self._edge_dash_spin.valueChanged.connect(self._on_edge_dash_spin)
        dash_row.addWidget(self._edge_dash_spin)
        _dash_vl.addLayout(dash_row)

        gap_row = QHBoxLayout()
        gap_row.addWidget(QLabel("Gap:"))
        self._edge_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_gap_slider.setRange(1, 100)
        self._edge_gap_slider.setValue(
            max(1, int(round(float(tool.edge_gap_length) * 10))),
        )
        self._edge_gap_slider.setToolTip(
            "Length of ONE gap between dashes/dots (mm)."
        )
        self._edge_gap_slider.valueChanged.connect(
            self._on_edge_gap_slider,
        )
        gap_row.addWidget(self._edge_gap_slider, stretch=1)
        self._edge_gap_spin = QDoubleSpinBox()
        self._edge_gap_spin.setRange(0.1, 10.0)
        self._edge_gap_spin.setSingleStep(0.1)
        self._edge_gap_spin.setDecimals(1)
        self._edge_gap_spin.setValue(float(tool.edge_gap_length))
        self._edge_gap_spin.setFixedWidth(65)
        self._edge_gap_spin.valueChanged.connect(self._on_edge_gap_spin)
        gap_row.addWidget(self._edge_gap_spin)
        _dash_vl.addLayout(gap_row)

        # --- Fixed count ---------------------------------------------
        # Same idiom as BorderLayer: when enabled, draw exactly N
        # evenly-distributed elements per hex edge (overrides the
        # dash/gap derivation).  include_corners controls whether the
        # first/last element sits ON the hex corner or inside the edge.
        fc_row = QHBoxLayout()
        self._edge_fc_cb = QCheckBox("Fixed count")
        self._edge_fc_cb.setChecked(
            int(getattr(tool, "edge_element_count", 0)) > 0,
        )
        self._edge_fc_cb.setToolTip(
            "Enable to place exactly N evenly-distributed elements per "
            "hex edge (6 edges × N total).  Keeps the look consistent "
            "regardless of hex size — the Dash + Gap sliders above are "
            "ignored for spacing in this mode."
        )
        self._edge_fc_cb.toggled.connect(self._on_edge_fc_toggled)
        fc_row.addWidget(self._edge_fc_cb)
        fc_row.addWidget(QLabel("Count:"))
        self._edge_fc_spin = QSpinBox()
        self._edge_fc_spin.setRange(1, 20)
        self._edge_fc_spin.setValue(
            max(1, int(getattr(tool, "edge_element_count", 3) or 3)),
        )
        self._edge_fc_spin.setFixedWidth(55)
        self._edge_fc_spin.valueChanged.connect(self._on_edge_fc_count_changed)
        fc_row.addWidget(self._edge_fc_spin)
        fc_row.addStretch(1)
        _dash_vl.addLayout(fc_row)

        self._edge_fc_corners_cb = QCheckBox("Include hex corners")
        self._edge_fc_corners_cb.setChecked(
            bool(getattr(tool, "edge_include_corners", True)),
        )
        self._edge_fc_corners_cb.setToolTip(
            "When ON, the first + last element on each edge sit ON the "
            "hex corners (adjacent edges share the corner — drawn once).  "
            "When OFF, the elements fit INSIDE each edge with equal "
            "visible gaps at both ends (corners stay empty)."
        )
        self._edge_fc_corners_cb.toggled.connect(
            self._on_edge_fc_corners_toggled,
        )
        _dash_vl.addWidget(self._edge_fc_corners_cb)

        # Fixed-count sub-widgets only enabled when Fixed count is ON.
        fc_on = int(getattr(tool, "edge_element_count", 0)) > 0
        self._edge_fc_spin.setEnabled(fc_on)
        self._edge_fc_corners_cb.setEnabled(fc_on)

        edge_gl.addWidget(self._edge_dash_container)
        self._edge_dash_container.setVisible(
            getattr(tool, "edge_line_type", "solid") != "solid",
        )

        edge_w_row = QHBoxLayout()
        edge_w_row.addWidget(QLabel("Width:"))
        self._edge_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_width_slider.setRange(1, 40)  # 0.5-20.0 in 0.5 steps
        self._edge_width_slider.setValue(int(tool.edge_width * 2))
        self._edge_width_slider.setToolTip("Width of the hex-edge color band (0.5–20.0 px)")
        self._edge_width_slider.valueChanged.connect(self._on_edge_width_slider)
        edge_w_row.addWidget(self._edge_width_slider, stretch=1)
        self._edge_width_spin = QDoubleSpinBox()
        self._edge_width_spin.setRange(0.5, 20.0)
        self._edge_width_spin.setSingleStep(0.5)
        self._edge_width_spin.setDecimals(1)
        self._edge_width_spin.setValue(tool.edge_width)
        self._edge_width_spin.setFixedWidth(65)
        self._edge_width_spin.setToolTip("Width of the hex-edge color band (0.5–20.0 px)")
        self._edge_width_spin.valueChanged.connect(self._on_edge_width_spin)
        edge_w_row.addWidget(self._edge_width_spin)
        edge_gl.addLayout(edge_w_row)

        # Quick width preset buttons
        self._edge_width_buttons: list[QPushButton] = []
        edge_btn_layout = QHBoxLayout()
        edge_btn_layout.setSpacing(3)
        for val in (0.5, 1.0, 2.0, 3.0, 5.0):
            btn = QPushButton(f"{val:g}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(val == tool.edge_width)
            btn.setToolTip(f"Set edge width to {val:g} px")
            btn.clicked.connect(
                lambda checked, v=val: self._set_edge_width(v)
            )
            edge_btn_layout.addWidget(btn)
            self._edge_width_buttons.append(btn)
        edge_btn_layout.addStretch()
        edge_gl.addLayout(edge_btn_layout)

        # --- Outline section ---
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        edge_gl.addWidget(sep)

        self._edge_outline_cb = QCheckBox("Outline")
        self._edge_outline_cb.setChecked(tool.edge_outline)
        self._edge_outline_cb.setToolTip("Draw an outline border around the hex-edge band")
        self._edge_outline_cb.toggled.connect(self._on_edge_outline_toggled)
        edge_gl.addWidget(self._edge_outline_cb)

        # Outline color + width
        self._edge_outline_row = QWidget()
        ol_vl = QVBoxLayout(self._edge_outline_row)
        ol_vl.setContentsMargins(0, 0, 0, 0)

        ol_color_row = QHBoxLayout()
        ol_color_row.addWidget(QLabel("Color:"))
        self._edge_ol_color_btn = QPushButton()
        self._edge_ol_color_btn.setFixedSize(40, 25)
        self._edge_ol_color_btn.setToolTip("Click to choose the edge-outline color")
        update_color_btn(self._edge_ol_color_btn, tool.edge_outline_color)

        def pick_ol_color():
            color = QColorDialog.getColor(
                tool.edge_outline_color, self.dock, "Pick Outline Color"
            )
            if color.isValid():
                tool.edge_outline_color = color
                update_color_btn(self._edge_ol_color_btn, color)

        self._edge_ol_color_btn.clicked.connect(pick_ol_color)
        ol_color_row.addWidget(self._edge_ol_color_btn)
        ol_color_row.addStretch()
        ol_vl.addLayout(ol_color_row)

        ol_w_row = QHBoxLayout()
        ol_w_row.addWidget(QLabel("Width:"))
        self._edge_ol_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_ol_width_slider.setRange(1, 50)  # 0.1-5.0 in 0.1 steps
        self._edge_ol_width_slider.setValue(int(tool.edge_outline_width * 10))
        self._edge_ol_width_slider.setToolTip("Edge-outline stroke width (0.1–5.0 px)")
        self._edge_ol_width_slider.valueChanged.connect(self._on_edge_ol_width_slider)
        ol_w_row.addWidget(self._edge_ol_width_slider, stretch=1)
        self._edge_ol_width_spin = QDoubleSpinBox()
        self._edge_ol_width_spin.setRange(0.1, 5.0)
        self._edge_ol_width_spin.setSingleStep(0.1)
        self._edge_ol_width_spin.setDecimals(1)
        self._edge_ol_width_spin.setValue(tool.edge_outline_width)
        self._edge_ol_width_spin.setFixedWidth(60)
        self._edge_ol_width_spin.setToolTip("Edge-outline stroke width (0.1–5.0 px)")
        self._edge_ol_width_spin.valueChanged.connect(self._on_edge_ol_width_spin)
        ol_w_row.addWidget(self._edge_ol_width_spin)
        ol_vl.addLayout(ol_w_row)

        edge_gl.addWidget(self._edge_outline_row)
        self._edge_outline_row.setEnabled(tool.edge_outline)

        # --- Overall opacity (main band + outline) ---
        sep_op = QFrame()
        sep_op.setFrameShape(QFrame.Shape.HLine)
        sep_op.setFrameShadow(QFrame.Shadow.Sunken)
        edge_gl.addWidget(sep_op)

        edge_op_row = QHBoxLayout()
        edge_op_row.addWidget(QLabel("Opacity:"))
        self._edge_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_opacity_slider.setRange(0, 100)
        self._edge_opacity_slider.setValue(
            int(round(float(getattr(tool, "edge_opacity", 1.0)) * 100))
        )
        self._edge_opacity_slider.setToolTip(
            "Overall opacity of the hex-edge band (main + outline)."
        )
        self._edge_opacity_slider.valueChanged.connect(
            self._on_edge_opacity_slider,
        )
        edge_op_row.addWidget(self._edge_opacity_slider, stretch=1)
        self._edge_opacity_spin = QSpinBox()
        self._edge_opacity_spin.setRange(0, 100)
        self._edge_opacity_spin.setSuffix(" %")
        self._edge_opacity_spin.setValue(
            int(round(float(getattr(tool, "edge_opacity", 1.0)) * 100))
        )
        self._edge_opacity_spin.setFixedWidth(65)
        self._edge_opacity_spin.valueChanged.connect(self._on_edge_opacity_spin)
        edge_op_row.addWidget(self._edge_opacity_spin)
        edge_gl.addLayout(edge_op_row)

        layout.addWidget(self._fill_edge_group)

        # ===== Stipple group (visible only in stipple mode) =====
        self._fill_stipple_group = QGroupBox("Stipple")
        stipple_gl = QVBoxLayout(self._fill_stipple_group)
        stipple_gl.setContentsMargins(6, 4, 6, 4)
        stipple_gl.setSpacing(4)

        # --- Color sub-group ---
        # QGroupBox (titled frame) so the Stipple mode presents its
        # Color/Texture sub-sections the same way Grunge does — a labelled
        # bordered box rather than an unlabelled naked container.
        self._stip_color_container = QGroupBox("Color")
        stip_color_vl = QVBoxLayout(self._stip_color_container)
        stip_color_vl.setContentsMargins(6, 4, 6, 4)
        stipple_color_row = QHBoxLayout()
        stipple_color_row.addWidget(QLabel("Color:"))
        self._stipple_color_btn = QPushButton()
        self._stipple_color_btn.setFixedSize(40, 25)
        self._stipple_color_btn.setToolTip("Click to choose the stipple dot color")
        update_color_btn(self._stipple_color_btn, tool.stipple_color)

        def pick_stipple_color():
            color = QColorDialog.getColor(
                tool.stipple_color, self.dock, "Pick Stipple Color"
            )
            if color.isValid():
                tool.stipple_color = color
                update_color_btn(self._stipple_color_btn, color)

        self._stipple_color_btn.clicked.connect(pick_stipple_color)
        stipple_color_row.addWidget(self._stipple_color_btn)
        stipple_color_row.addStretch()
        stip_color_vl.addLayout(stipple_color_row)

        # --- Palette picker (same layout as other tools' colour groups) ---
        stip_pal_sep = QFrame()
        stip_pal_sep.setFrameShape(QFrame.Shape.HLine)
        stip_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        stip_color_vl.addWidget(stip_pal_sep)

        self._stip_palette_combo = QComboBox()
        self._stip_palette_combo.setToolTip("Select a color palette for the stipple swatch grid")
        stip_color_vl.addLayout(make_palette_row(self._stip_palette_combo, self.dock))

        self._stip_color_grid_widget = QWidget()
        self._stip_color_grid_layout = QGridLayout(self._stip_color_grid_widget)
        self._stip_color_grid_layout.setSpacing(3)
        self._stip_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        stip_color_vl.addWidget(self._stip_color_grid_widget)

        self._stip_palette_color_buttons: list[QPushButton] = []
        self._stip_current_palette = None
        self._stip_selected_palette_idx = -1
        self._refresh_stip_palette_combo()
        self._stip_palette_combo.currentTextChanged.connect(
            self._on_stip_palette_changed
        )
        idx = self._stip_palette_combo.findText("Default")
        if idx >= 0:
            self._stip_palette_combo.setCurrentIndex(idx)
        else:
            self._on_stip_palette_changed(
                self._stip_palette_combo.currentText()
            )

        stipple_gl.addWidget(self._stip_color_container)

        # --- Texture sub-group ---
        # Same titled-frame treatment as the Color sub-group above so both
        # Stipple sub-sections match Grunge's visual layout.
        self._stip_tex_container = QGroupBox("Texture")
        stip_tex_vl = QVBoxLayout(self._stip_tex_container)
        stip_tex_vl.setContentsMargins(6, 4, 6, 4)

        # Game filter
        stg_row = QHBoxLayout()
        stg_row.addWidget(QLabel("Game:"))
        self._stip_tex_game_combo = QComboBox()
        self._stip_tex_game_combo.setMinimumWidth(80)
        self._stip_tex_game_combo.setToolTip("Filter stipple textures by game pack")
        self._stip_tex_game_combo.currentTextChanged.connect(self._on_stip_tex_filter_changed)
        stg_row.addWidget(self._stip_tex_game_combo, stretch=1)
        stip_tex_vl.addLayout(stg_row)

        # Category filter
        stc_row = QHBoxLayout()
        stc_row.addWidget(QLabel("Category:"))
        self._stip_tex_cat_combo = QComboBox()
        self._stip_tex_cat_combo.setMinimumWidth(80)
        self._stip_tex_cat_combo.setToolTip("Filter stipple textures by category")
        self._stip_tex_cat_combo.currentTextChanged.connect(self._on_stip_tex_filter_changed)
        stc_row.addWidget(self._stip_tex_cat_combo, stretch=1)
        stip_tex_vl.addLayout(stc_row)

        # Scope filter (All / User Only)
        stscope_row = QHBoxLayout()
        stscope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._stip_tex_scope_combo = make_texture_scope_combo(
            None, self._on_stip_tex_filter_changed,
        )
        stscope_row.addWidget(self._stip_tex_scope_combo, stretch=1)
        stip_tex_vl.addLayout(stscope_row)

        # Search
        sts_row = QHBoxLayout()
        sts_row.addWidget(QLabel("Search:"))
        self._stip_tex_search = QLineEdit()
        self._stip_tex_search.setPlaceholderText("Filter by name...")
        self._stip_tex_search.setToolTip("Filter stipple textures by display name")
        self._stip_tex_search.textChanged.connect(self._on_stip_tex_filter_changed)
        sts_row.addWidget(self._stip_tex_search, stretch=1)
        stip_tex_vl.addLayout(sts_row)

        # Thumbnail grid
        self._stip_tex_scroll = QScrollArea()
        self._stip_tex_scroll.setWidgetResizable(True)
        self._stip_tex_scroll.setFixedHeight(210)
        self._stip_tex_grid_container = QWidget()
        self._stip_tex_grid_layout = QGridLayout(self._stip_tex_grid_container)
        self._stip_tex_grid_layout.setSpacing(4)
        self._stip_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._stip_tex_scroll.setWidget(self._stip_tex_grid_container)
        stip_tex_vl.addWidget(self._stip_tex_scroll)

        # Manager + Expand buttons
        stip_btn_row = QHBoxLayout()
        stip_mgr_btn = QPushButton("Manager...")
        stip_mgr_btn.setToolTip("Open the Texture Manager to add or remove textures")
        stip_mgr_btn.clicked.connect(self._on_open_texture_manager)
        stip_btn_row.addWidget(stip_mgr_btn)
        self._stip_tex_expand_btn = QPushButton("Expand")
        self._stip_tex_expand_btn.setCheckable(True)
        self._stip_tex_expand_btn.setToolTip("Show stipple textures in an expanded sidebar panel")
        self._stip_tex_expand_btn.clicked.connect(self._on_toggle_stip_tex_sidebar)
        stip_btn_row.addWidget(self._stip_tex_expand_btn)
        stip_tex_vl.addLayout(stip_btn_row)

        # Separator
        stip_sep = QFrame()
        stip_sep.setFrameShape(QFrame.Shape.HLine)
        stip_sep.setFrameShadow(QFrame.Shadow.Sunken)
        stip_tex_vl.addWidget(stip_sep)

        # Zoom
        stz_row = QHBoxLayout()
        stz_row.addWidget(QLabel("Zoom:"))
        self._stip_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._stip_tex_zoom_slider.setRange(1, 100)
        self._stip_tex_zoom_slider.setValue(max(1, round(tool.stipple_texture_zoom * 20)))
        self._stip_tex_zoom_slider.setToolTip("Stipple texture zoom level (0.05–5.0×)")
        self._stip_tex_zoom_slider.valueChanged.connect(self._on_stip_tex_zoom_slider)
        stz_row.addWidget(self._stip_tex_zoom_slider, stretch=1)
        self._stip_tex_zoom_spin = QDoubleSpinBox()
        self._stip_tex_zoom_spin.setRange(0.05, 5.0)
        self._stip_tex_zoom_spin.setSingleStep(0.05)
        self._stip_tex_zoom_spin.setDecimals(2)
        self._stip_tex_zoom_spin.setSuffix("x")
        self._stip_tex_zoom_spin.setValue(tool.stipple_texture_zoom)
        self._stip_tex_zoom_spin.setFixedWidth(70)
        self._stip_tex_zoom_spin.setToolTip("Stipple texture zoom level (0.05–5.0×)")
        self._stip_tex_zoom_spin.valueChanged.connect(self._on_stip_tex_zoom_spin)
        stz_row.addWidget(self._stip_tex_zoom_spin)
        stip_tex_vl.addLayout(stz_row)

        # Rotation
        str_row = QHBoxLayout()
        str_row.addWidget(QLabel("Rotation:"))
        self._stip_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._stip_tex_rot_slider.setRange(0, 359)
        self._stip_tex_rot_slider.setValue(int(tool.stipple_texture_rotation))
        self._stip_tex_rot_slider.setToolTip("Stipple texture rotation angle (0\u2013359\u00b0)")
        self._stip_tex_rot_slider.valueChanged.connect(self._on_stip_tex_rot_slider)
        str_row.addWidget(self._stip_tex_rot_slider, stretch=1)
        self._stip_tex_rot_spin = QSpinBox()
        self._stip_tex_rot_spin.setRange(0, 359)
        self._stip_tex_rot_spin.setSuffix("\u00b0")
        self._stip_tex_rot_spin.setWrapping(True)
        self._stip_tex_rot_spin.setValue(int(tool.stipple_texture_rotation))
        self._stip_tex_rot_spin.setFixedWidth(60)
        self._stip_tex_rot_spin.setToolTip("Stipple texture rotation angle (0\u2013359\u00b0)")
        self._stip_tex_rot_spin.valueChanged.connect(self._on_stip_tex_rot_spin)
        str_row.addWidget(self._stip_tex_rot_spin)
        stip_tex_vl.addLayout(str_row)

        # Separator between texture controls and shared stipple controls
        stip_tex_sep2 = QFrame()
        stip_tex_sep2.setFrameShape(QFrame.Shape.HLine)
        stip_tex_sep2.setFrameShadow(QFrame.Shadow.Sunken)
        stip_tex_vl.addWidget(stip_tex_sep2)

        stipple_gl.addWidget(self._stip_tex_container)

        # Initial visibility driven by Paint Mode toggle
        stip_is_tex = tool.stipple_texture_id is not None
        self._stip_color_container.setVisible(not stip_is_tex)
        self._stip_tex_container.setVisible(stip_is_tex)

        # --- Shape sub-group (Spread / Falloff / Inset / Inset Falloff / Jitter) ---
        stip_shape_box = QGroupBox("Shape")
        shape_gl = QVBoxLayout(stip_shape_box)
        shape_gl.setContentsMargins(6, 4, 6, 4)
        shape_gl.setSpacing(4)

        # Spread
        spread_row = QHBoxLayout()
        spread_row.addWidget(QLabel("Spread (mm):"))
        self._stipple_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._stipple_spread_slider.setRange(1, 80)  # 0.5-40.0 in 0.5 steps
        self._stipple_spread_slider.setValue(int(tool.stipple_spread * 2))
        self._stipple_spread_slider.setToolTip("Stipple dot spread radius in mm (0.5–40.0 mm)")
        self._stipple_spread_slider.valueChanged.connect(self._on_stipple_spread_slider)
        spread_row.addWidget(self._stipple_spread_slider, stretch=1)
        self._stipple_spread_spin = QDoubleSpinBox()
        self._stipple_spread_spin.setRange(0.5, 40.0)
        self._stipple_spread_spin.setSingleStep(0.5)
        self._stipple_spread_spin.setDecimals(1)
        self._stipple_spread_spin.setSuffix(" mm")
        self._stipple_spread_spin.setValue(tool.stipple_spread)
        self._stipple_spread_spin.setFixedWidth(75)
        self._stipple_spread_spin.setToolTip("Stipple dot spread radius in mm (0.5–40.0 mm)")
        self._stipple_spread_spin.valueChanged.connect(self._on_stipple_spread_spin)
        spread_row.addWidget(self._stipple_spread_spin)
        shape_gl.addLayout(spread_row)

        # Falloff (% of spread with alpha transition)
        falloff_row = QHBoxLayout()
        falloff_row.addWidget(QLabel("Falloff:"))
        self._stipple_falloff_slider = QSlider(Qt.Orientation.Horizontal)
        self._stipple_falloff_slider.setRange(0, 100)
        self._stipple_falloff_slider.setValue(int(tool.stipple_falloff * 100))
        self._stipple_falloff_slider.setToolTip("Alpha-falloff width as a fraction of the spread (0–100%)")
        self._stipple_falloff_slider.valueChanged.connect(self._on_stipple_falloff_slider)
        falloff_row.addWidget(self._stipple_falloff_slider, stretch=1)
        self._stipple_falloff_spin = QSpinBox()
        self._stipple_falloff_spin.setRange(0, 100)
        self._stipple_falloff_spin.setSingleStep(5)
        self._stipple_falloff_spin.setSuffix(" %")
        self._stipple_falloff_spin.setValue(int(tool.stipple_falloff * 100))
        self._stipple_falloff_spin.setFixedWidth(65)
        self._stipple_falloff_spin.setToolTip("Alpha-falloff width as a fraction of the spread (0–100%)")
        self._stipple_falloff_spin.valueChanged.connect(self._on_stipple_falloff_spin)
        falloff_row.addWidget(self._stipple_falloff_spin)
        shape_gl.addLayout(falloff_row)

        # Inset
        inset_row = QHBoxLayout()
        inset_row.addWidget(QLabel("Inset (mm):"))
        self._stipple_inset_slider = QSlider(Qt.Orientation.Horizontal)
        self._stipple_inset_slider.setRange(0, 80)  # 0.0-40.0 in 0.5 steps
        self._stipple_inset_slider.setValue(int(tool.stipple_inset * 2))
        self._stipple_inset_slider.setToolTip("Inset from hex edge — blank rim where dots are suppressed (0–40 mm)")
        self._stipple_inset_slider.valueChanged.connect(self._on_stipple_inset_slider)
        inset_row.addWidget(self._stipple_inset_slider, stretch=1)
        self._stipple_inset_spin = QDoubleSpinBox()
        self._stipple_inset_spin.setRange(0.0, 40.0)
        self._stipple_inset_spin.setSingleStep(0.5)
        self._stipple_inset_spin.setDecimals(1)
        self._stipple_inset_spin.setSuffix(" mm")
        self._stipple_inset_spin.setValue(tool.stipple_inset)
        self._stipple_inset_spin.setFixedWidth(75)
        self._stipple_inset_spin.setToolTip("Inset from hex edge — blank rim where dots are suppressed (0–40 mm)")
        self._stipple_inset_spin.valueChanged.connect(self._on_stipple_inset_spin)
        inset_row.addWidget(self._stipple_inset_spin)
        shape_gl.addLayout(inset_row)

        # Inset Falloff (% of inset with alpha transition)
        inset_falloff_row = QHBoxLayout()
        self._stip_inset_falloff_label = QLabel("Inset Falloff:")
        inset_falloff_row.addWidget(self._stip_inset_falloff_label)
        self._stipple_inset_falloff_slider = QSlider(Qt.Orientation.Horizontal)
        self._stipple_inset_falloff_slider.setRange(0, 100)
        self._stipple_inset_falloff_slider.setValue(
            int(tool.stipple_inset_falloff * 100)
        )
        self._stipple_inset_falloff_slider.setToolTip("Alpha-falloff width across the inset rim (0–100%)")
        self._stipple_inset_falloff_slider.valueChanged.connect(
            self._on_stipple_inset_falloff_slider
        )
        inset_falloff_row.addWidget(
            self._stipple_inset_falloff_slider, stretch=1
        )
        self._stipple_inset_falloff_spin = QSpinBox()
        self._stipple_inset_falloff_spin.setRange(0, 100)
        self._stipple_inset_falloff_spin.setSingleStep(5)
        self._stipple_inset_falloff_spin.setSuffix(" %")
        self._stipple_inset_falloff_spin.setValue(
            int(tool.stipple_inset_falloff * 100)
        )
        self._stipple_inset_falloff_spin.setFixedWidth(65)
        self._stipple_inset_falloff_spin.setToolTip("Alpha-falloff width across the inset rim (0–100%)")
        self._stipple_inset_falloff_spin.valueChanged.connect(
            self._on_stipple_inset_falloff_spin
        )
        inset_falloff_row.addWidget(self._stipple_inset_falloff_spin)
        shape_gl.addLayout(inset_falloff_row)

        # Jitter
        jitter_row = QHBoxLayout()
        jitter_row.addWidget(QLabel("Jitter:"))
        self._stipple_jitter_slider = QSlider(Qt.Orientation.Horizontal)
        self._stipple_jitter_slider.setRange(0, 100)  # 0.0-1.0 in 0.01 steps
        self._stipple_jitter_slider.setValue(int(tool.stipple_jitter * 100))
        self._stipple_jitter_slider.setToolTip("Random position jitter applied to each dot (0.0–1.0)")
        self._stipple_jitter_slider.valueChanged.connect(self._on_stipple_jitter_slider)
        jitter_row.addWidget(self._stipple_jitter_slider, stretch=1)
        self._stipple_jitter_spin = QDoubleSpinBox()
        self._stipple_jitter_spin.setRange(0.0, 1.0)
        self._stipple_jitter_spin.setSingleStep(0.05)
        self._stipple_jitter_spin.setDecimals(2)
        self._stipple_jitter_spin.setValue(tool.stipple_jitter)
        self._stipple_jitter_spin.setFixedWidth(60)
        self._stipple_jitter_spin.setToolTip("Random position jitter applied to each dot (0.0–1.0)")
        self._stipple_jitter_spin.valueChanged.connect(self._on_stipple_jitter_spin)
        jitter_row.addWidget(self._stipple_jitter_spin)
        shape_gl.addLayout(jitter_row)

        stipple_gl.addWidget(stip_shape_box)

        # Priority (nesting level)
        priority_row = QHBoxLayout()
        priority_row.addWidget(QLabel("Priority:"))
        self._stipple_priority_spin = QSpinBox()
        self._stipple_priority_spin.setRange(0, 10)
        self._stipple_priority_spin.setValue(tool.stipple_priority)
        self._stipple_priority_spin.setFixedWidth(55)
        self._stipple_priority_spin.setToolTip(
            "Nesting level: higher priority zones extend\n"
            "their gradient into lower priority zones"
        )
        self._stipple_priority_spin.valueChanged.connect(self._on_stipple_priority_changed)
        priority_row.addWidget(self._stipple_priority_spin)

        prio_up_btn = QPushButton("\u25B2")
        prio_up_btn.setFixedSize(24, 24)
        prio_up_btn.setToolTip("Increase priority")
        prio_up_btn.clicked.connect(self._on_stipple_priority_up)
        priority_row.addWidget(prio_up_btn)

        prio_dn_btn = QPushButton("\u25BC")
        prio_dn_btn.setFixedSize(24, 24)
        prio_dn_btn.setToolTip("Decrease priority")
        prio_dn_btn.clicked.connect(self._on_stipple_priority_down)
        priority_row.addWidget(prio_dn_btn)

        priority_row.addStretch()
        stipple_gl.addLayout(priority_row)

        layout.addWidget(self._fill_stipple_group)

        # Populate stipple texture browser
        self._refresh_stip_tex_browser()

        # ===== Grunge group (HexDraw-style Automatic Boundaries) =====
        self._build_grunge_group(layout, tool)

        # ===== Radius group =====
        self._fill_radius_group = QGroupBox("Radius")
        radius_gl = QVBoxLayout(self._fill_radius_group)
        radius_gl.setContentsMargins(6, 4, 6, 4)
        radius_gl.setSpacing(4)

        radius_slider_row = QHBoxLayout()
        radius_slider_row.addWidget(QLabel("Radius:"))
        self._radius_slider = QSlider(Qt.Orientation.Horizontal)
        self._radius_slider.setRange(0, 10)
        self._radius_slider.setValue(tool.fill_radius)
        self._radius_slider.setToolTip("Fill radius — number of additional hex rings to paint (0–10)")
        self._radius_slider.valueChanged.connect(self._on_radius_slider)
        radius_slider_row.addWidget(self._radius_slider, stretch=1)
        self._radius_spin = QSpinBox()
        self._radius_spin.setRange(0, 10)
        self._radius_spin.setValue(tool.fill_radius)
        self._radius_spin.setFixedWidth(55)
        self._radius_spin.setToolTip("Fill radius — number of additional hex rings to paint (0–10)")
        self._radius_spin.valueChanged.connect(self._on_radius_value_changed)
        radius_slider_row.addWidget(self._radius_spin)
        radius_gl.addLayout(radius_slider_row)

        self._radius_buttons = []
        radius_btn_layout = QHBoxLayout()
        radius_btn_layout.setSpacing(3)
        for val in (0, 1, 2, 3, 5, 10):
            btn = QPushButton(str(val))
            btn.setCheckable(True)
            btn.setFixedWidth(28)
            btn.setChecked(val == tool.fill_radius)
            btn.setToolTip(f"Set fill radius to {val}")
            btn.clicked.connect(lambda checked, v=val: self._on_radius_btn_clicked(v))
            radius_btn_layout.addWidget(btn)
            self._radius_buttons.append(btn)
        radius_btn_layout.addStretch()
        radius_gl.addLayout(radius_btn_layout)

        layout.addWidget(self._fill_radius_group)

        # ===== Fill All group (Hex mode only) =====
        self._fill_all_group = QGroupBox("Fill All")
        fill_all_gl = QVBoxLayout(self._fill_all_group)
        fill_all_gl.setContentsMargins(6, 4, 6, 4)
        fill_all_gl.setSpacing(4)
        fill_all_btn = QPushButton("Fill Everything")
        fill_all_btn.setToolTip(
            "Fill every hex on the map with the current color or texture"
        )
        fill_all_btn.clicked.connect(self._on_fill_all)
        fill_all_gl.addWidget(fill_all_btn)
        layout.addWidget(self._fill_all_group)

        layout.addStretch()

        # Initialize palette system
        ensure_default_palette()
        self._refresh_palette_combo()
        self._palette_combo.currentTextChanged.connect(self._on_palette_changed)

        # Auto-select "Default" palette
        idx = self._palette_combo.findText("Default")
        if idx >= 0:
            self._palette_combo.setCurrentIndex(idx)
        else:
            self._on_palette_changed(self._palette_combo.currentText())

        # Initialize texture browser
        self._refresh_texture_browser()

        # Apply initial mode visibility
        self._apply_fill_mode_visibility(tool.paint_mode)

        return widget

    # --- Fill mode visibility ---

    def _on_fill_mode_changed(self, button_id: int, checked: bool) -> None:
        """Handle top-level fill mode button toggle."""
        if not checked:
            return
        if button_id == 0:  # Hex — delegate to paint-mode subgroup
            paint_id = self._fill_paint_mode_group.checkedId()
            mode = "texture" if paint_id == 1 else "hex_fill"
        elif button_id == 1:
            mode = "dot_color"
        elif button_id == 3:
            mode = "coord_color"
        elif button_id == 4:
            mode = "stipple"
        elif button_id == 5:
            mode = "grunge"
        elif button_id == 6:
            mode = "hide_hex"
        elif button_id == 7:
            mode = "select"
        else:
            mode = "hex_edge"
        self._fill_tool.paint_mode = mode
        self._apply_fill_mode_visibility(mode)
        # When the TOP-level mode changes the Paint Mode sub-button
        # (Color / Texture) may now be out of sync — each top-level
        # mode has its own Color/Texture source (hex_fill vs texture,
        # stipple_texture_id, grunge_paint_mode).  Force a resync.
        self.sync_paint_mode_ui()

    def _on_fill_select_target_changed(
        self, button_id: int, checked: bool,
    ) -> None:
        """Select-mode pickup target: 0 = Hex, 1 = Grunge."""
        if not checked or self._fill_tool is None:
            return
        self._fill_tool.select_target = "grunge" if button_id == 1 else "hex"

    def _on_fill_hide_target_changed(
        self, button_id: int, checked: bool,
    ) -> None:
        """Hide-mode target: 0 = Full Hex, 1 = Coordinates only."""
        if not checked or self._fill_tool is None:
            return
        self._fill_tool.hide_target = "coord" if button_id == 1 else "full"

    def _on_fill_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        """Handle Color/Texture paint-mode toggle (applies to Hex, Stipple, Grunge)."""
        if not checked:
            return
        top_id = self._fill_mode_group.checkedId()
        is_tex = button_id == 1
        if top_id == 4:
            # Stipple mode: toggle stipple texture on/off, keep paint_mode "stipple"
            if is_tex:
                if self._stip_selected_texture:
                    self._fill_tool.stipple_texture_id = self._stip_selected_texture.id
            else:
                self._fill_tool.stipple_texture_id = None
            self._apply_fill_mode_visibility("stipple")
        elif top_id == 5:
            # Grunge mode: color/texture controls the body paint of the grunge
            self._fill_tool.grunge_paint_mode = "texture" if is_tex else "color"
            self._apply_fill_mode_visibility("grunge")
        else:
            # Hex mode: switch between hex_fill and texture
            mode = "texture" if is_tex else "hex_fill"
            self._fill_tool.paint_mode = mode
            self._apply_fill_mode_visibility(mode)

    def _build_grunge_group(self, parent_layout, tool) -> None:
        """Build the Grunge-mode options: Shape sliders + Outline sub-group."""
        self._fill_grunge_group = QGroupBox("Grunge (Automatic Boundaries)")
        gl = QVBoxLayout(self._fill_grunge_group)
        gl.setContentsMargins(6, 4, 6, 4)
        gl.setSpacing(4)

        # Shape sub-group
        shape_box = QGroupBox("Shape")
        shape_gl = QVBoxLayout(shape_box)
        shape_gl.setContentsMargins(6, 4, 6, 4)
        shape_gl.setSpacing(4)

        # -- Distance (-0.30 .. 0.50) --
        # Negative values bleed the grunge contour OUT past the hex edge
        # into the neighbouring hexes; positive values inset it inward.
        dist_row = QHBoxLayout()
        dist_row.addWidget(QLabel("Distance:"))
        self._grunge_distance_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_distance_slider.setRange(-30, 50)
        self._grunge_distance_slider.setValue(int(round(tool.grunge_distance * 100)))
        _dist_tooltip = (
            "Signed inset of the grunge contour as a fraction of hex size "
            "(-0.30 – 0.50).\n"
            "Positive = contour sits inside the hex (classic HexDraw inset).\n"
            "Negative = contour bleeds OUT past the hex edge into neighbours."
        )
        self._grunge_distance_slider.setToolTip(_dist_tooltip)
        self._grunge_distance_slider.valueChanged.connect(self._on_grunge_distance_slider)
        dist_row.addWidget(self._grunge_distance_slider, stretch=1)
        self._grunge_distance_spin = QDoubleSpinBox()
        self._grunge_distance_spin.setRange(-0.30, 0.50)
        self._grunge_distance_spin.setSingleStep(0.01)
        self._grunge_distance_spin.setDecimals(2)
        self._grunge_distance_spin.setValue(tool.grunge_distance)
        self._grunge_distance_spin.setFixedWidth(65)
        self._grunge_distance_spin.setToolTip(_dist_tooltip)
        self._grunge_distance_spin.valueChanged.connect(self._on_grunge_distance_spin)
        dist_row.addWidget(self._grunge_distance_spin)
        shape_gl.addLayout(dist_row)

        # -- In Shift (0.00× .. 2.00×, default 1.00×) --
        in_row = QHBoxLayout()
        in_row.addWidget(QLabel("In Shift:"))
        self._grunge_in_shift_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_in_shift_slider.setRange(0, 200)
        self._grunge_in_shift_slider.setValue(int(round(tool.grunge_in_shift * 100)))
        self._grunge_in_shift_slider.setToolTip(
            "In Shift: corner at a 2-of-3 junction. 1.00× keeps it on the hex "
            "vertex; <1.00× pulls it inward toward the junction spine."
        )
        self._grunge_in_shift_slider.valueChanged.connect(self._on_grunge_in_shift_slider)
        in_row.addWidget(self._grunge_in_shift_slider, stretch=1)
        self._grunge_in_shift_spin = QDoubleSpinBox()
        self._grunge_in_shift_spin.setRange(0.0, 2.0)
        self._grunge_in_shift_spin.setSingleStep(0.05)
        self._grunge_in_shift_spin.setDecimals(2)
        self._grunge_in_shift_spin.setSuffix("×")
        self._grunge_in_shift_spin.setValue(tool.grunge_in_shift)
        self._grunge_in_shift_spin.setFixedWidth(65)
        self._grunge_in_shift_spin.valueChanged.connect(self._on_grunge_in_shift_spin)
        in_row.addWidget(self._grunge_in_shift_spin)
        shape_gl.addLayout(in_row)

        # -- Out Shift (0.00× .. 2.00×, default 1.00×) --
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Out Shift:"))
        self._grunge_out_shift_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_out_shift_slider.setRange(0, 200)
        self._grunge_out_shift_slider.setValue(int(round(tool.grunge_out_shift * 100)))
        self._grunge_out_shift_slider.setToolTip(
            "Out Shift: corner at a 1-of-3 exposed vertex. 1.00× = standard "
            "inset; >1.00× pushes the corner further outward."
        )
        self._grunge_out_shift_slider.valueChanged.connect(self._on_grunge_out_shift_slider)
        out_row.addWidget(self._grunge_out_shift_slider, stretch=1)
        self._grunge_out_shift_spin = QDoubleSpinBox()
        self._grunge_out_shift_spin.setRange(0.0, 2.0)
        self._grunge_out_shift_spin.setSingleStep(0.05)
        self._grunge_out_shift_spin.setDecimals(2)
        self._grunge_out_shift_spin.setSuffix("×")
        self._grunge_out_shift_spin.setValue(tool.grunge_out_shift)
        self._grunge_out_shift_spin.setFixedWidth(65)
        self._grunge_out_shift_spin.valueChanged.connect(self._on_grunge_out_shift_spin)
        out_row.addWidget(self._grunge_out_shift_spin)
        shape_gl.addLayout(out_row)

        # -- Points (0..10, int) --
        pts_row = QHBoxLayout()
        pts_row.addWidget(QLabel("Points:"))
        self._grunge_points_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_points_slider.setRange(0, 10)
        self._grunge_points_slider.setValue(int(tool.grunge_points))
        self._grunge_points_slider.setToolTip("Number of extra control points on each grunge edge (0–10)")
        self._grunge_points_slider.valueChanged.connect(self._on_grunge_points_slider)
        pts_row.addWidget(self._grunge_points_slider, stretch=1)
        self._grunge_points_spin = QSpinBox()
        self._grunge_points_spin.setRange(0, 10)
        self._grunge_points_spin.setValue(int(tool.grunge_points))
        self._grunge_points_spin.setFixedWidth(65)
        self._grunge_points_spin.setToolTip("Number of extra control points on each grunge edge (0–10)")
        self._grunge_points_spin.valueChanged.connect(self._on_grunge_points_spin)
        pts_row.addWidget(self._grunge_points_spin)
        shape_gl.addLayout(pts_row)

        # -- Jitter (0.00..1.00) --
        jit_row = QHBoxLayout()
        jit_row.addWidget(QLabel("Jitter:"))
        self._grunge_jitter_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_jitter_slider.setRange(0, 100)
        self._grunge_jitter_slider.setValue(int(round(tool.grunge_jitter * 100)))
        self._grunge_jitter_slider.setToolTip(
            "Stable seeded perturbation of contour points — same seed → same "
            "shape across saves."
        )
        self._grunge_jitter_slider.valueChanged.connect(self._on_grunge_jitter_slider)
        jit_row.addWidget(self._grunge_jitter_slider, stretch=1)
        self._grunge_jitter_spin = QDoubleSpinBox()
        self._grunge_jitter_spin.setRange(0.0, 1.0)
        self._grunge_jitter_spin.setSingleStep(0.05)
        self._grunge_jitter_spin.setDecimals(2)
        self._grunge_jitter_spin.setValue(tool.grunge_jitter)
        self._grunge_jitter_spin.setFixedWidth(65)
        self._grunge_jitter_spin.setToolTip("Stable seeded perturbation of contour points (0.0–1.0)")
        self._grunge_jitter_spin.valueChanged.connect(self._on_grunge_jitter_spin)
        jit_row.addWidget(self._grunge_jitter_spin)
        shape_gl.addLayout(jit_row)

        # -- Erode (0..100 %): punches irregular holes in the grunge
        # body — stronger near the silhouette boundary but with some
        # baseline holes inside the blob too.  Seeded from the grunge's
        # per-hex seed so the pattern is reproducible per group.
        erode_row = QHBoxLayout()
        erode_row.addWidget(QLabel("Erode:"))
        self._grunge_erode_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_erode_slider.setRange(0, 100)
        self._grunge_erode_slider.setValue(
            int(round(float(getattr(tool, "grunge_erode", 0.0)) * 100))
        )
        self._grunge_erode_slider.setToolTip(
            "Erode the grunge body with irregular holes.\n"
            "0 % = pristine blob, 100 % = heavy erosion.\n"
            "Holes are stronger near the silhouette edge but also\n"
            "appear inside the blob."
        )
        self._grunge_erode_slider.valueChanged.connect(self._on_grunge_erode_slider)
        erode_row.addWidget(self._grunge_erode_slider, stretch=1)
        self._grunge_erode_spin = QSpinBox()
        self._grunge_erode_spin.setRange(0, 100)
        self._grunge_erode_spin.setSuffix("%")
        self._grunge_erode_spin.setValue(
            int(round(float(getattr(tool, "grunge_erode", 0.0)) * 100))
        )
        self._grunge_erode_spin.setFixedWidth(65)
        self._grunge_erode_spin.setToolTip(
            "Erode (0 % = no holes, 100 % = maximum erosion)."
        )
        self._grunge_erode_spin.valueChanged.connect(self._on_grunge_erode_spin)
        erode_row.addWidget(self._grunge_erode_spin)
        shape_gl.addLayout(erode_row)

        # NOTE: The Hardness row is built further down and placed OUTSIDE
        # the Shape sub-group, alongside the new Opacity slider and the
        # "Extend past map edge" checkbox — see end of this method.

        # -- Preset buttons --
        preset_row = QHBoxLayout()
        preset_row.setContentsMargins(0, 2, 0, 0)
        self._grunge_preset_smooth_btn = QPushButton("Smooth")
        self._grunge_preset_smooth_btn.setToolTip(
            "Apply the Smooth preset (gentle, flowing contour)."
        )
        self._grunge_preset_smooth_btn.clicked.connect(self._on_grunge_preset_smooth)
        preset_row.addWidget(self._grunge_preset_smooth_btn, stretch=1)
        self._grunge_preset_irregular_btn = QPushButton("Irregular")
        self._grunge_preset_irregular_btn.setToolTip(
            "Apply the Irregular preset (rougher, wilder contour)."
        )
        self._grunge_preset_irregular_btn.clicked.connect(self._on_grunge_preset_irregular)
        preset_row.addWidget(self._grunge_preset_irregular_btn, stretch=1)
        shape_gl.addLayout(preset_row)

        gl.addWidget(shape_box)

        # ---- Body Opacity + Hardness (ABOVE the "Extend past map edge"
        # checkbox, OUTSIDE the Shape sub-group as the user requested) ----
        g_op_row = QHBoxLayout()
        g_op_row.addWidget(QLabel("Opacity:"))
        self._grunge_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_opacity_slider.setRange(0, 100)
        self._grunge_opacity_slider.setValue(
            int(round(float(getattr(tool, "grunge_opacity", 1.0)) * 100))
        )
        self._grunge_opacity_slider.setToolTip(
            "Body opacity of the grunge blob (0 – 100 %).  Independent of "
            "the outline opacity slider.  Applied to NEW grunge strokes."
        )
        self._grunge_opacity_slider.valueChanged.connect(
            self._on_grunge_opacity_slider,
        )
        g_op_row.addWidget(self._grunge_opacity_slider, stretch=1)
        self._grunge_opacity_spin = QSpinBox()
        self._grunge_opacity_spin.setRange(0, 100)
        self._grunge_opacity_spin.setSuffix("%")
        self._grunge_opacity_spin.setFixedWidth(72)
        self._grunge_opacity_spin.setValue(
            int(round(float(getattr(tool, "grunge_opacity", 1.0)) * 100))
        )
        self._grunge_opacity_spin.valueChanged.connect(
            self._on_grunge_opacity_spin,
        )
        g_op_row.addWidget(self._grunge_opacity_spin)
        gl.addLayout(g_op_row)

        # -- Hardness (0.00..1.00) --
        hard_row = QHBoxLayout()
        hard_row.addWidget(QLabel("Hardness:"))
        self._grunge_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_hardness_slider.setRange(0, 100)
        self._grunge_hardness_slider.setValue(int(round(tool.grunge_hardness * 100)))
        self._grunge_hardness_slider.setToolTip(
            "Hardness of the blob outer edge — 1.0 (100%) = crisp edge, "
            "lower = feathered halo that fades into transparency.  When "
            "'Extend past map edge' is enabled, hex edges that sit at the "
            "map boundary stay HARD regardless of this slider so the "
            "grid clip produces a clean cut there."
        )
        self._grunge_hardness_slider.valueChanged.connect(self._on_grunge_hardness_slider)
        hard_row.addWidget(self._grunge_hardness_slider, stretch=1)
        self._grunge_hardness_spin = QSpinBox()
        self._grunge_hardness_spin.setRange(0, 100)
        self._grunge_hardness_spin.setSuffix("%")
        self._grunge_hardness_spin.setValue(int(round(tool.grunge_hardness * 100)))
        self._grunge_hardness_spin.setFixedWidth(72)
        self._grunge_hardness_spin.setToolTip("Outer-edge hardness (0 % = soft halo, 100 % = crisp)")
        self._grunge_hardness_spin.valueChanged.connect(self._on_grunge_hardness_spin)
        hard_row.addWidget(self._grunge_hardness_spin)
        gl.addLayout(hard_row)

        # Extend at map edge
        self._grunge_extend_edge_cb = QCheckBox("Extend past map edge")
        self._grunge_extend_edge_cb.setToolTip(
            "When enabled, hexes at the map border let their grunge bleed "
            "flush against the outside edge instead of rounding inward — "
            "once the grid clip crops it, the pattern reads as if it "
            "continued into the fictional hexes beyond the map.  Also "
            "forces the Hardness slider to leave those map-edge hex "
            "sides HARD so the grid clip produces a crisp cut there."
        )
        self._grunge_extend_edge_cb.setChecked(bool(tool.grunge_extend_at_edge))
        self._grunge_extend_edge_cb.toggled.connect(
            self._on_grunge_extend_edge_toggled
        )
        gl.addWidget(self._grunge_extend_edge_cb)

        # ===== Outline sub-group — matches the hexside/path outline layout:
        #    Enable  →  Paint Mode (Color|Texture)  →  Color/Texture sub-group  →  Width
        outline_box = QGroupBox("Outline")
        ol = QVBoxLayout(outline_box)
        ol.setContentsMargins(6, 4, 6, 4)
        ol.setSpacing(4)

        self._grunge_outline_cb = QCheckBox("Enable Outline")
        self._grunge_outline_cb.setChecked(bool(tool.grunge_outline))
        self._grunge_outline_cb.setToolTip("Draw an outline stroke along the grunge contour")
        self._grunge_outline_cb.toggled.connect(self._on_grunge_outline_toggled)
        ol.addWidget(self._grunge_outline_cb)

        # Paint Mode sub-groupbox (same visual pattern as other tools)
        self._grunge_ol_pm_box = QGroupBox("Paint Mode")
        pm_v = QVBoxLayout(self._grunge_ol_pm_box)
        pm_v.setContentsMargins(6, 4, 6, 4)
        pm_v.setSpacing(4)
        pm_row = QHBoxLayout()
        ol_color_btn = QPushButton("Color"); ol_color_btn.setCheckable(True)
        ol_color_btn.setToolTip("Paint grunge outline with a solid color")
        ol_tex_btn = QPushButton("Texture"); ol_tex_btn.setCheckable(True)
        ol_tex_btn.setToolTip("Paint grunge outline with a tiled texture")
        self._grunge_ol_pm_group = QButtonGroup(self._fill_grunge_group)
        self._grunge_ol_pm_group.setExclusive(True)
        self._grunge_ol_pm_group.addButton(ol_color_btn, 0)
        self._grunge_ol_pm_group.addButton(ol_tex_btn, 1)
        if tool.grunge_outline_paint_mode == "texture":
            ol_tex_btn.setChecked(True)
        else:
            ol_color_btn.setChecked(True)
        self._grunge_ol_pm_group.idToggled.connect(self._on_grunge_outline_pm_changed)
        pm_row.addWidget(ol_color_btn); pm_row.addWidget(ol_tex_btn)
        pm_v.addLayout(pm_row)
        ol.addWidget(self._grunge_ol_pm_box)

        # Color sub-groupbox — custom color + palette preset picker (same
        # layout as the Hexside outline color section).
        self._grunge_ol_color_container = QGroupBox("Color")
        cc_v = QVBoxLayout(self._grunge_ol_color_container)
        cc_v.setContentsMargins(6, 4, 6, 4)
        cc_v.setSpacing(4)
        cc_row = QHBoxLayout()
        cc_row.addWidget(QLabel("Color:"))
        self._grunge_ol_color_btn = QPushButton()
        self._grunge_ol_color_btn.setFixedSize(40, 25)
        self._grunge_ol_color_btn.setToolTip("Click to choose the grunge-outline color")
        update_color_btn(self._grunge_ol_color_btn, tool.grunge_outline_color)
        self._grunge_ol_color_btn.clicked.connect(self._on_pick_grunge_outline_color)
        cc_row.addWidget(self._grunge_ol_color_btn)
        cc_row.addStretch()
        cc_v.addLayout(cc_row)

        cc_sep = QFrame()
        cc_sep.setFrameShape(QFrame.Shape.HLine)
        cc_sep.setFrameShadow(QFrame.Shadow.Sunken)
        cc_v.addWidget(cc_sep)

        self._grunge_ol_palette_combo = QComboBox()
        self._grunge_ol_palette_combo.setToolTip("Select a color palette for the grunge-outline swatch grid")
        cc_v.addLayout(make_palette_row(self._grunge_ol_palette_combo, self.dock))

        self._grunge_ol_color_grid_widget = QWidget()
        self._grunge_ol_color_grid_layout = QGridLayout(self._grunge_ol_color_grid_widget)
        self._grunge_ol_color_grid_layout.setSpacing(3)
        self._grunge_ol_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        cc_v.addWidget(self._grunge_ol_color_grid_widget)

        self._grunge_ol_palette_color_buttons: list[QPushButton] = []
        self._grunge_ol_current_palette = None
        self._grunge_ol_selected_palette_idx = -1
        self._refresh_grunge_ol_palette_combo()
        self._grunge_ol_palette_combo.currentTextChanged.connect(
            self._on_grunge_ol_palette_changed
        )
        idx = self._grunge_ol_palette_combo.findText("Default")
        if idx >= 0:
            self._grunge_ol_palette_combo.setCurrentIndex(idx)
        else:
            self._on_grunge_ol_palette_changed(
                self._grunge_ol_palette_combo.currentText()
            )
        ol.addWidget(self._grunge_ol_color_container)

        # Texture sub-groupbox — same layout as Body Texture group
        self._grunge_ol_tex_container = QGroupBox("Texture")
        tc_v = QVBoxLayout(self._grunge_ol_tex_container)
        tc_v.setContentsMargins(6, 4, 6, 4)
        tc_v.setSpacing(4)

        # Game / Category / Search filters
        ol_tex_game_row = QHBoxLayout()
        ol_tex_game_row.addWidget(QLabel("Game:"))
        self._grunge_ol_tex_game_combo = QComboBox()
        self._grunge_ol_tex_game_combo.setMinimumWidth(80)
        self._grunge_ol_tex_game_combo.setToolTip("Filter outline textures by game pack")
        self._grunge_ol_tex_game_combo.currentTextChanged.connect(self._on_grunge_ol_tex_filter_changed)
        ol_tex_game_row.addWidget(self._grunge_ol_tex_game_combo, stretch=1)
        tc_v.addLayout(ol_tex_game_row)

        ol_tex_cat_row = QHBoxLayout()
        ol_tex_cat_row.addWidget(QLabel("Category:"))
        self._grunge_ol_tex_cat_combo = QComboBox()
        self._grunge_ol_tex_cat_combo.setMinimumWidth(80)
        self._grunge_ol_tex_cat_combo.setToolTip("Filter outline textures by category")
        self._grunge_ol_tex_cat_combo.currentTextChanged.connect(self._on_grunge_ol_tex_filter_changed)
        ol_tex_cat_row.addWidget(self._grunge_ol_tex_cat_combo, stretch=1)
        tc_v.addLayout(ol_tex_cat_row)

        ol_tex_scope_row = QHBoxLayout()
        ol_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._grunge_ol_tex_scope_combo = make_texture_scope_combo(
            None, self._on_grunge_ol_tex_filter_changed,
        )
        ol_tex_scope_row.addWidget(self._grunge_ol_tex_scope_combo, stretch=1)
        tc_v.addLayout(ol_tex_scope_row)

        ol_tex_search_row = QHBoxLayout()
        ol_tex_search_row.addWidget(QLabel("Search:"))
        self._grunge_ol_tex_search_edit = QLineEdit()
        self._grunge_ol_tex_search_edit.setPlaceholderText("Filter by name...")
        self._grunge_ol_tex_search_edit.setToolTip("Filter outline textures by display name")
        self._grunge_ol_tex_search_edit.textChanged.connect(self._on_grunge_ol_tex_filter_changed)
        ol_tex_search_row.addWidget(self._grunge_ol_tex_search_edit, stretch=1)
        tc_v.addLayout(ol_tex_search_row)

        # Thumbnail grid
        self._grunge_ol_tex_scroll = QScrollArea()
        self._grunge_ol_tex_scroll.setWidgetResizable(True)
        self._grunge_ol_tex_scroll.setFixedHeight(210)
        self._grunge_ol_tex_grid_container = QWidget()
        self._grunge_ol_tex_grid_layout = QGridLayout(self._grunge_ol_tex_grid_container)
        self._grunge_ol_tex_grid_layout.setSpacing(4)
        self._grunge_ol_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._grunge_ol_tex_scroll.setWidget(self._grunge_ol_tex_grid_container)
        tc_v.addWidget(self._grunge_ol_tex_scroll)
        self._grunge_ol_tex_buttons: dict[str, QToolButton] = {}

        # Manager + Expand buttons (Expand reuses body's TextureBrowserSidebar)
        ol_tex_btn_row = QHBoxLayout()
        ol_tex_mgr_btn = QPushButton("Manager...")
        ol_tex_mgr_btn.setToolTip("Open the Texture Manager to add or remove textures")
        ol_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        ol_tex_btn_row.addWidget(ol_tex_mgr_btn)
        tc_v.addLayout(ol_tex_btn_row)

        # Separator before transform controls
        ol_tex_sep = QFrame()
        ol_tex_sep.setFrameShape(QFrame.Shape.HLine)
        ol_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        tc_v.addWidget(ol_tex_sep)

        # Scale slider + spin (named "Zoom" to match body)
        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Zoom:"))
        self._grunge_ol_tex_scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_ol_tex_scale_slider.setRange(1, 50)
        self._grunge_ol_tex_scale_slider.setValue(int(round(tool.grunge_outline_tex_scale * 10)))
        self._grunge_ol_tex_scale_slider.setToolTip("Grunge-outline texture zoom level (0.1–5.0×)")
        self._grunge_ol_tex_scale_slider.valueChanged.connect(self._on_grunge_ol_scale_slider)
        sc_row.addWidget(self._grunge_ol_tex_scale_slider, stretch=1)
        self._grunge_ol_tex_scale_spin = QDoubleSpinBox()
        self._grunge_ol_tex_scale_spin.setRange(0.1, 5.0)
        self._grunge_ol_tex_scale_spin.setSingleStep(0.1)
        self._grunge_ol_tex_scale_spin.setDecimals(2)
        self._grunge_ol_tex_scale_spin.setSuffix("x")
        self._grunge_ol_tex_scale_spin.setValue(tool.grunge_outline_tex_scale)
        self._grunge_ol_tex_scale_spin.setFixedWidth(65)
        self._grunge_ol_tex_scale_spin.setToolTip("Grunge-outline texture zoom level (0.1–5.0×)")
        self._grunge_ol_tex_scale_spin.valueChanged.connect(self._on_grunge_ol_scale_spin)
        sc_row.addWidget(self._grunge_ol_tex_scale_spin)
        tc_v.addLayout(sc_row)

        # Rotation slider + spin
        rt_row = QHBoxLayout()
        rt_row.addWidget(QLabel("Rotation:"))
        self._grunge_ol_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_ol_tex_rot_slider.setRange(-180, 180)
        self._grunge_ol_tex_rot_slider.setValue(int(round(tool.grunge_outline_tex_rotation)))
        self._grunge_ol_tex_rot_slider.setToolTip("Grunge-outline texture rotation (−180°–+180°)")
        self._grunge_ol_tex_rot_slider.valueChanged.connect(self._on_grunge_ol_rot_slider)
        rt_row.addWidget(self._grunge_ol_tex_rot_slider, stretch=1)
        self._grunge_ol_tex_rot_spin = QDoubleSpinBox()
        self._grunge_ol_tex_rot_spin.setRange(-180.0, 180.0)
        self._grunge_ol_tex_rot_spin.setSingleStep(5.0)
        self._grunge_ol_tex_rot_spin.setDecimals(1)
        self._grunge_ol_tex_rot_spin.setSuffix("°")
        self._grunge_ol_tex_rot_spin.setValue(tool.grunge_outline_tex_rotation)
        self._grunge_ol_tex_rot_spin.setFixedWidth(65)
        self._grunge_ol_tex_rot_spin.setToolTip("Grunge-outline texture rotation (−180°–+180°)")
        self._grunge_ol_tex_rot_spin.valueChanged.connect(self._on_grunge_ol_rot_spin)
        rt_row.addWidget(self._grunge_ol_tex_rot_spin)
        tc_v.addLayout(rt_row)
        ol.addWidget(self._grunge_ol_tex_container)

        # Populate outline texture filters + grid initially
        self._refresh_grunge_ol_tex_filters()
        self._rebuild_grunge_ol_tex_grid()

        # Width + Opacity rows live directly under the Color/Texture
        # sub-groups (no enclosing Width group box) so they read as
        # straightforward outline parameters, matching the user's
        # preferred flat layout.
        wd_row = QHBoxLayout()
        wd_row.addWidget(QLabel("Width:"))
        self._grunge_ol_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_ol_width_slider.setRange(1, 100)
        self._grunge_ol_width_slider.setValue(int(round(tool.grunge_outline_width * 10)))
        self._grunge_ol_width_slider.setToolTip("Grunge-outline stroke width (0.1–10.0 px)")
        self._grunge_ol_width_slider.valueChanged.connect(self._on_grunge_ol_width_slider)
        wd_row.addWidget(self._grunge_ol_width_slider, stretch=1)
        self._grunge_ol_width_spin = QDoubleSpinBox()
        self._grunge_ol_width_spin.setRange(0.1, 10.0)
        self._grunge_ol_width_spin.setSingleStep(0.1)
        self._grunge_ol_width_spin.setDecimals(2)
        self._grunge_ol_width_spin.setValue(tool.grunge_outline_width)
        self._grunge_ol_width_spin.setFixedWidth(65)
        self._grunge_ol_width_spin.setToolTip("Grunge-outline stroke width (0.1–10.0 px)")
        self._grunge_ol_width_spin.valueChanged.connect(self._on_grunge_ol_width_spin)
        wd_row.addWidget(self._grunge_ol_width_spin)
        ol.addLayout(wd_row)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Opacity:"))
        self._grunge_ol_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._grunge_ol_opacity_slider.setRange(0, 100)
        self._grunge_ol_opacity_slider.setValue(
            int(round(getattr(tool, "grunge_outline_opacity", 1.0) * 100))
        )
        self._grunge_ol_opacity_slider.setToolTip(
            "Grunge outline opacity (0–100 %). Independent of body opacity."
        )
        self._grunge_ol_opacity_slider.valueChanged.connect(
            self._on_grunge_ol_opacity_slider
        )
        op_row.addWidget(self._grunge_ol_opacity_slider, stretch=1)
        self._grunge_ol_opacity_spin = QSpinBox()
        self._grunge_ol_opacity_spin.setRange(0, 100)
        self._grunge_ol_opacity_spin.setSuffix("%")
        self._grunge_ol_opacity_spin.setValue(
            int(round(getattr(tool, "grunge_outline_opacity", 1.0) * 100))
        )
        self._grunge_ol_opacity_spin.setFixedWidth(65)
        self._grunge_ol_opacity_spin.setToolTip(
            "Grunge outline opacity (0–100 %). Independent of body opacity."
        )
        self._grunge_ol_opacity_spin.valueChanged.connect(
            self._on_grunge_ol_opacity_spin
        )
        op_row.addWidget(self._grunge_ol_opacity_spin)
        ol.addLayout(op_row)

        # Draw-above-effects toggle (layer-level): when on, the grunge
        # outline is drawn ON TOP of the Shadow / Bevel / Structure
        # composite so it stays crisp and is not darkened by the effects.
        _active_layer = self._active_fill_layer()
        self._grunge_outline_above_cb = QCheckBox(
            "Draw Outline Above Shadow / Bevel",
        )
        self._grunge_outline_above_cb.setChecked(
            bool(_active_layer.grunge_outline_above_effects)
            if _active_layer else False,
        )
        self._grunge_outline_above_cb.setToolTip(
            "When enabled, the grunge outline is rendered ON TOP of the "
            "layer's Shadow / Bevel / Structure composite so it stays "
            "crisp and unaffected by the effects.  Saved per layer."
        )
        self._grunge_outline_above_cb.toggled.connect(
            self._on_grunge_outline_above_toggled,
        )
        ol.addWidget(self._grunge_outline_above_cb)

        # Outline / Shadow / Bevel used to live INSIDE the Grunge group;
        # the user prefers them as SIBLING top-level groups directly under
        # the Grunge body group so each effect reads as its own section.
        # They are still Grunge-only (visibility is tied to grunge mode
        # in _update_fill_sub_group_visibility).  Store references so the
        # mode-switch logic can hide/show them together with the Grunge
        # body group.
        self._fill_grunge_outline_box = outline_box

        parent_layout.addWidget(self._fill_grunge_group)
        parent_layout.addWidget(self._fill_grunge_outline_box)
        # Shadow + Bevel builders also add their box to the given parent.
        self._fill_grunge_shadow_box = self._build_grunge_shadow_group(parent_layout, tool)
        self._fill_grunge_bevel_box = self._build_grunge_bevel_group(parent_layout, tool)

        self._apply_grunge_outline_visibility()

    # --- Grunge Shadow + Bevel UI (layer-level effects, same semantics
    #     and widgets as Hexside's shadow/bevel groups) ------------------

    def _active_fill_layer(self):
        tool = self._fill_tool
        if tool is None:
            return None
        return tool._get_active_fill_layer()

    def _build_grunge_shadow_group(self, parent_layout, tool) -> None:
        layer = self._active_fill_layer()
        box = QGroupBox("Shadow")
        gl = QVBoxLayout(box); gl.setContentsMargins(6, 4, 6, 4); gl.setSpacing(4)

        self._g_shadow_cb = QCheckBox("Enable Shadow")
        self._g_shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._g_shadow_cb.setToolTip("Enable a drop/inner shadow on the entire grunge fill layer")
        self._g_shadow_cb.toggled.connect(self._on_g_shadow_toggled)
        gl.addWidget(self._g_shadow_cb)

        self._g_shadow_container = QWidget()
        sc = QVBoxLayout(self._g_shadow_container); sc.setContentsMargins(0, 0, 0, 0)

        # Type
        row = QHBoxLayout(); row.addWidget(QLabel("Type:"))
        self._g_shadow_type_combo = QComboBox()
        self._g_shadow_type_combo.addItems(["Outer", "Inner"])
        self._g_shadow_type_combo.setCurrentText(
            "Inner" if (layer and layer.shadow_type == "inner") else "Outer")
        self._g_shadow_type_combo.setToolTip("Shadow type: Outer = drop shadow, Inner = inner shadow")
        self._g_shadow_type_combo.currentTextChanged.connect(self._on_g_shadow_type)
        row.addWidget(self._g_shadow_type_combo, 1); sc.addLayout(row)

        # Color
        row = QHBoxLayout(); row.addWidget(QLabel("Color:"))
        self._g_shadow_color_btn = QPushButton(); self._g_shadow_color_btn.setFixedSize(40, 25)
        self._g_shadow_color_btn.setToolTip("Click to choose the shadow color")
        update_color_btn(self._g_shadow_color_btn, QColor(layer.shadow_color if layer else "#000000"))
        self._g_shadow_color_btn.clicked.connect(self._on_g_shadow_color)
        row.addWidget(self._g_shadow_color_btn); row.addStretch(); sc.addLayout(row)

        self._g_shadow_opacity_slider, self._g_shadow_opacity_spin = self._slider_spin_row(
            sc, "Opacity:", 0, 100, int((layer.shadow_opacity if layer else 0.5) * 100),
            0, 100, 1, 0, int(round((layer.shadow_opacity if layer else 0.5) * 100)),
            self._on_g_shadow_opacity_slider, self._on_g_shadow_opacity_spin, suffix="%")
        self._g_shadow_opacity_slider.setToolTip("Shadow opacity (0 – 100%)")
        self._g_shadow_opacity_spin.setToolTip("Shadow opacity (0 – 100%)")
        self._g_shadow_angle_slider, self._g_shadow_angle_spin = self._slider_spin_row(
            sc, "Angle:", 0, 360, int(layer.shadow_angle if layer else 120),
            0, 360, 1, 0, int(layer.shadow_angle if layer else 120),
            self._on_g_shadow_angle_slider, self._on_g_shadow_angle_spin, suffix="°")
        self._g_shadow_angle_slider.setToolTip("Shadow cast angle (0–360°)")
        self._g_shadow_angle_spin.setToolTip("Shadow cast angle (0–360°)")
        self._g_shadow_dist_slider, self._g_shadow_dist_spin = self._slider_spin_row(
            sc, "Distance:", 0, 50, int(layer.shadow_distance if layer else 5),
            0.0, 50.0, 1.0, 1, layer.shadow_distance if layer else 5.0,
            self._on_g_shadow_dist_slider, self._on_g_shadow_dist_spin)
        self._g_shadow_dist_slider.setToolTip("Shadow offset distance (0–50 px)")
        self._g_shadow_dist_spin.setToolTip("Shadow offset distance (0–50 px)")
        self._g_shadow_spread_slider, self._g_shadow_spread_spin = self._slider_spin_row(
            sc, "Spread:", 0, 100, int(layer.shadow_spread if layer else 0),
            0, 100, 1, 0, int(layer.shadow_spread if layer else 0),
            self._on_g_shadow_spread_slider, self._on_g_shadow_spread_spin, suffix="%")
        self._g_shadow_spread_slider.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._g_shadow_spread_spin.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._g_shadow_size_slider, self._g_shadow_size_spin = self._slider_spin_row(
            sc, "Size:", 0, 50, int(layer.shadow_size if layer else 5),
            0.0, 50.0, 1.0, 1, layer.shadow_size if layer else 5.0,
            self._on_g_shadow_size_slider, self._on_g_shadow_size_spin)
        self._g_shadow_size_slider.setToolTip("Shadow blur radius (0–50 px)")
        self._g_shadow_size_spin.setToolTip("Shadow blur radius (0–50 px)")

        gl.addWidget(self._g_shadow_container)
        self._g_shadow_container.setEnabled(layer.shadow_enabled if layer else False)
        parent_layout.addWidget(box)
        self._g_shadow_group = box
        return box

    def _build_grunge_bevel_group(self, parent_layout, tool) -> None:
        layer = self._active_fill_layer()
        box = QGroupBox("Bevel && Emboss")
        gl = QVBoxLayout(box); gl.setContentsMargins(6, 4, 6, 4); gl.setSpacing(4)

        # Enable at the top; Angle moves inside the container so it is only
        # active when the checkbox is checked (per user request).
        self._g_bevel_cb = QCheckBox("Enable Bevel")
        self._g_bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._g_bevel_cb.setToolTip("Enable a bevel & emboss lighting effect on the grunge fill layer")
        self._g_bevel_cb.toggled.connect(self._on_g_bevel_toggled)
        gl.addWidget(self._g_bevel_cb)

        self._g_bevel_container = QWidget()
        bc = QVBoxLayout(self._g_bevel_container); bc.setContentsMargins(0, 0, 0, 0)

        self._g_bevel_angle_slider, self._g_bevel_angle_spin = self._slider_spin_row(
            bc, "Angle:", 0, 360, int(layer.bevel_angle if layer else 120),
            0, 360, 1, 0, int(layer.bevel_angle if layer else 120),
            self._on_g_bevel_angle_slider, self._on_g_bevel_angle_spin, suffix="°")
        self._g_bevel_angle_slider.setToolTip("Light source angle for the bevel effect (0–360°)")
        self._g_bevel_angle_spin.setToolTip("Light source angle for the bevel effect (0–360°)")

        row = QHBoxLayout(); row.addWidget(QLabel("Type:"))
        self._g_bevel_type_combo = QComboBox()
        self._g_bevel_type_combo.addItems(["Inner", "Outer"])
        self._g_bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner")
        self._g_bevel_type_combo.setToolTip("Bevel type: Inner = inset bevel, Outer = raised bevel")
        self._g_bevel_type_combo.currentTextChanged.connect(self._on_g_bevel_type)
        row.addWidget(self._g_bevel_type_combo, 1); bc.addLayout(row)

        self._g_bevel_size_slider, self._g_bevel_size_spin = self._slider_spin_row(
            bc, "Size:", 1, 100, int((layer.bevel_size if layer else 3.0) * 2),
            0.5, 50.0, 0.5, 1, layer.bevel_size if layer else 3.0,
            self._on_g_bevel_size_slider, self._on_g_bevel_size_spin)
        self._g_bevel_size_slider.setToolTip("Bevel width in pixels (0.5–50.0 px)")
        self._g_bevel_size_spin.setToolTip("Bevel width in pixels (0.5–50.0 px)")
        self._g_bevel_depth_slider, self._g_bevel_depth_spin = self._slider_spin_row(
            bc, "Depth:", 0, 100, int((layer.bevel_depth if layer else 0.5) * 100),
            0.0, 1.0, 0.05, 2, layer.bevel_depth if layer else 0.5,
            self._on_g_bevel_depth_slider, self._on_g_bevel_depth_spin)
        self._g_bevel_depth_slider.setToolTip("Bevel depth / contrast intensity (0.0–1.0)")
        self._g_bevel_depth_spin.setToolTip("Bevel depth / contrast intensity (0.0–1.0)")

        # Highlight + shadow colours
        row = QHBoxLayout(); row.addWidget(QLabel("Highlight:"))
        self._g_bevel_hl_btn = QPushButton(); self._g_bevel_hl_btn.setFixedSize(40, 25)
        self._g_bevel_hl_btn.setToolTip("Click to choose the bevel highlight color")
        update_color_btn(self._g_bevel_hl_btn, QColor(layer.bevel_highlight_color if layer else "#ffffff"))
        self._g_bevel_hl_btn.clicked.connect(self._on_g_bevel_hl_color)
        row.addWidget(self._g_bevel_hl_btn)
        self._g_bevel_hl_opacity = QSpinBox()
        self._g_bevel_hl_opacity.setRange(0, 100); self._g_bevel_hl_opacity.setSuffix("%")
        self._g_bevel_hl_opacity.setFixedWidth(65)
        self._g_bevel_hl_opacity.setToolTip("Bevel highlight opacity (0 – 100%)")
        self._g_bevel_hl_opacity.setValue(int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._g_bevel_hl_opacity.valueChanged.connect(self._on_g_bevel_hl_opacity)
        row.addWidget(self._g_bevel_hl_opacity); row.addStretch(); bc.addLayout(row)

        row = QHBoxLayout(); row.addWidget(QLabel("Shadow:"))
        self._g_bevel_sh_btn = QPushButton(); self._g_bevel_sh_btn.setFixedSize(40, 25)
        self._g_bevel_sh_btn.setToolTip("Click to choose the bevel shadow color")
        update_color_btn(self._g_bevel_sh_btn, QColor(layer.bevel_shadow_color if layer else "#000000"))
        self._g_bevel_sh_btn.clicked.connect(self._on_g_bevel_sh_color)
        row.addWidget(self._g_bevel_sh_btn)
        self._g_bevel_sh_opacity = QSpinBox()
        self._g_bevel_sh_opacity.setRange(0, 100); self._g_bevel_sh_opacity.setSuffix("%")
        self._g_bevel_sh_opacity.setFixedWidth(65)
        self._g_bevel_sh_opacity.setToolTip("Bevel shadow opacity (0 – 100%)")
        self._g_bevel_sh_opacity.setValue(int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._g_bevel_sh_opacity.valueChanged.connect(self._on_g_bevel_sh_opacity)
        row.addWidget(self._g_bevel_sh_opacity); row.addStretch(); bc.addLayout(row)

        gl.addWidget(self._g_bevel_container)
        self._g_bevel_container.setEnabled(layer.bevel_enabled if layer else False)

        # --- Structure sub-section (bump-map via a tiled texture) ---
        self._g_struct_cb = QCheckBox("Enable Structure")
        self._g_struct_cb.setChecked(layer.structure_enabled if layer else False)
        self._g_struct_cb.setToolTip("Apply a bump-mapped texture structure overlay to the bevel")
        self._g_struct_cb.toggled.connect(self._on_g_struct_toggled)
        gl.addWidget(self._g_struct_cb)

        self._g_struct_container = QWidget()
        stc = QVBoxLayout(self._g_struct_container); stc.setContentsMargins(0, 0, 0, 0)

        tex_row = QHBoxLayout(); tex_row.addWidget(QLabel("Texture:"))
        self._g_struct_tex_combo = QComboBox()
        self._g_struct_tex_combo.setMinimumWidth(100)
        self._g_struct_tex_combo.setToolTip("Select the bump-map texture used for the structure effect")
        self._refresh_g_struct_tex_combo(layer)
        self._g_struct_tex_combo.currentIndexChanged.connect(self._on_g_struct_tex_changed)
        tex_row.addWidget(self._g_struct_tex_combo, 1)
        stc.addLayout(tex_row)

        self._g_struct_scale_slider, self._g_struct_scale_spin = self._slider_spin_row(
            stc, "Scale:", 10, 1000, int((layer.structure_scale if layer else 1.0) * 100),
            0.1, 10.0, 0.1, 2, layer.structure_scale if layer else 1.0,
            self._on_g_struct_scale_slider, self._on_g_struct_scale_spin)
        self._g_struct_scale_slider.setToolTip("Structure texture scale (0.1–10.0×)")
        self._g_struct_scale_spin.setToolTip("Structure texture scale (0.1–10.0×)")
        self._g_struct_depth_slider, self._g_struct_depth_spin = self._slider_spin_row(
            stc, "Depth:", 0, 100, int(layer.structure_depth if layer else 50),
            0, 100, 1, 0, int(layer.structure_depth if layer else 50),
            self._on_g_struct_depth_slider, self._on_g_struct_depth_spin)
        self._g_struct_depth_slider.setToolTip("Structure bump-map depth / intensity (0–100)")
        self._g_struct_depth_spin.setToolTip("Structure bump-map depth / intensity (0–100)")

        self._g_struct_invert_cb = QCheckBox("Invert")
        self._g_struct_invert_cb.setChecked(layer.structure_invert if layer else False)
        self._g_struct_invert_cb.setToolTip("Invert the structure bump-map (swap light/dark ridges)")
        self._g_struct_invert_cb.toggled.connect(self._on_g_struct_invert)
        stc.addWidget(self._g_struct_invert_cb)

        gl.addWidget(self._g_struct_container)
        self._g_struct_container.setEnabled(layer.structure_enabled if layer else False)

        parent_layout.addWidget(box)
        self._g_bevel_group = box
        return box

    def _slider_spin_row(self, parent_layout, label, s_min, s_max, s_val,
                          sp_min, sp_max, sp_step, sp_decimals, sp_val,
                          on_slider, on_spin, suffix=""):
        """Add a labelled slider + spin row — label inline with slider/spin
        (same compact layout as the Draw layer's Bevel group).  Returns
        (slider, spin)."""
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(s_min, s_max); slider.setValue(s_val)
        slider.valueChanged.connect(on_slider)
        row.addWidget(slider, 1)
        if sp_decimals == 0:
            spin = QSpinBox()
            spin.setRange(int(sp_min), int(sp_max))
            spin.setValue(int(sp_val))
        else:
            spin = QDoubleSpinBox()
            spin.setRange(sp_min, sp_max); spin.setSingleStep(sp_step)
            spin.setDecimals(sp_decimals); spin.setValue(sp_val)
        if suffix:
            spin.setSuffix(suffix)
        spin.setFixedWidth(60)
        spin.valueChanged.connect(on_spin)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    # --- Grunge shadow handlers ---
    def _set_g_layer(self, name, value):
        layer = self._active_fill_layer()
        if layer is not None:
            setattr(layer, name, value)
            layer.mark_dirty()
            # Live repaint: slider motion must show instantly on the canvas,
            # not only after the next mouse-enter (mark_dirty() alone just
            # invalidates caches without requesting a paintEvent).
            main_win = self.dock.window()
            canvas = getattr(main_win, "_canvas", None)
            if canvas is not None:
                canvas.update()

    def _on_grunge_outline_above_toggled(self, checked: bool) -> None:
        self._set_g_layer("grunge_outline_above_effects", bool(checked))

    def _on_g_shadow_toggled(self, checked):
        self._g_shadow_container.setEnabled(checked); self._set_g_layer("shadow_enabled", checked)

    def _on_g_shadow_type(self, text):
        self._set_g_layer("shadow_type", "inner" if text == "Inner" else "outer")

    def _on_g_shadow_color(self):
        layer = self._active_fill_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.shadow_color), self.dock, "Shadow Color")
        if c.isValid():
            self._set_g_layer("shadow_color", c.name())
            update_color_btn(self._g_shadow_color_btn, c)

    def _sync_pair(self, slider, spin, scale=1.0):
        return None

    def _on_g_shadow_opacity_slider(self, v):
        self._g_shadow_opacity_spin.blockSignals(True)
        self._g_shadow_opacity_spin.setValue(v); self._g_shadow_opacity_spin.blockSignals(False)
        self._set_g_layer("shadow_opacity", v / 100.0)
    def _on_g_shadow_opacity_spin(self, v):
        self._g_shadow_opacity_slider.blockSignals(True)
        self._g_shadow_opacity_slider.setValue(v)
        self._g_shadow_opacity_slider.blockSignals(False)
        self._set_g_layer("shadow_opacity", v / 100.0)
    def _on_g_shadow_angle_slider(self, v):
        self._g_shadow_angle_spin.blockSignals(True); self._g_shadow_angle_spin.setValue(int(v))
        self._g_shadow_angle_spin.blockSignals(False); self._set_g_layer("shadow_angle", float(v))
    def _on_g_shadow_angle_spin(self, v):
        self._g_shadow_angle_slider.blockSignals(True); self._g_shadow_angle_slider.setValue(int(v))
        self._g_shadow_angle_slider.blockSignals(False); self._set_g_layer("shadow_angle", float(v))
    def _on_g_shadow_dist_slider(self, v):
        self._g_shadow_dist_spin.blockSignals(True); self._g_shadow_dist_spin.setValue(float(v))
        self._g_shadow_dist_spin.blockSignals(False); self._set_g_layer("shadow_distance", float(v))
    def _on_g_shadow_dist_spin(self, v):
        self._g_shadow_dist_slider.blockSignals(True); self._g_shadow_dist_slider.setValue(int(round(v)))
        self._g_shadow_dist_slider.blockSignals(False); self._set_g_layer("shadow_distance", float(v))
    def _on_g_shadow_spread_slider(self, v):
        self._g_shadow_spread_spin.blockSignals(True); self._g_shadow_spread_spin.setValue(int(v))
        self._g_shadow_spread_spin.blockSignals(False); self._set_g_layer("shadow_spread", float(v))
    def _on_g_shadow_spread_spin(self, v):
        self._g_shadow_spread_slider.blockSignals(True); self._g_shadow_spread_slider.setValue(int(v))
        self._g_shadow_spread_slider.blockSignals(False); self._set_g_layer("shadow_spread", float(v))
    def _on_g_shadow_size_slider(self, v):
        self._g_shadow_size_spin.blockSignals(True); self._g_shadow_size_spin.setValue(float(v))
        self._g_shadow_size_spin.blockSignals(False); self._set_g_layer("shadow_size", float(v))
    def _on_g_shadow_size_spin(self, v):
        self._g_shadow_size_slider.blockSignals(True); self._g_shadow_size_slider.setValue(int(round(v)))
        self._g_shadow_size_slider.blockSignals(False); self._set_g_layer("shadow_size", float(v))

    # --- Grunge bevel handlers ---
    def _on_g_bevel_toggled(self, checked):
        self._g_bevel_container.setEnabled(checked); self._set_g_layer("bevel_enabled", checked)
    def _on_g_bevel_type(self, text):
        self._set_g_layer("bevel_type", "outer" if text == "Outer" else "inner")
    def _on_g_bevel_angle_slider(self, v):
        self._g_bevel_angle_spin.blockSignals(True); self._g_bevel_angle_spin.setValue(int(v))
        self._g_bevel_angle_spin.blockSignals(False); self._set_g_layer("bevel_angle", float(v))
    def _on_g_bevel_angle_spin(self, v):
        self._g_bevel_angle_slider.blockSignals(True); self._g_bevel_angle_slider.setValue(int(v))
        self._g_bevel_angle_slider.blockSignals(False); self._set_g_layer("bevel_angle", float(v))
    def _on_g_bevel_size_slider(self, v):
        val = v / 2.0; self._g_bevel_size_spin.blockSignals(True)
        self._g_bevel_size_spin.setValue(val); self._g_bevel_size_spin.blockSignals(False)
        self._set_g_layer("bevel_size", val)
    def _on_g_bevel_size_spin(self, v):
        self._g_bevel_size_slider.blockSignals(True)
        self._g_bevel_size_slider.setValue(int(round(v * 2)))
        self._g_bevel_size_slider.blockSignals(False); self._set_g_layer("bevel_size", float(v))
    def _on_g_bevel_depth_slider(self, v):
        val = v / 100.0; self._g_bevel_depth_spin.blockSignals(True)
        self._g_bevel_depth_spin.setValue(val); self._g_bevel_depth_spin.blockSignals(False)
        self._set_g_layer("bevel_depth", val)
    def _on_g_bevel_depth_spin(self, v):
        self._g_bevel_depth_slider.blockSignals(True)
        self._g_bevel_depth_slider.setValue(int(round(v * 100)))
        self._g_bevel_depth_slider.blockSignals(False); self._set_g_layer("bevel_depth", float(v))
    def _on_g_bevel_hl_color(self):
        layer = self._active_fill_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.bevel_highlight_color), self.dock, "Highlight")
        if c.isValid():
            self._set_g_layer("bevel_highlight_color", c.name())
            update_color_btn(self._g_bevel_hl_btn, c)
    def _on_g_bevel_hl_opacity(self, v: int):
        self._set_g_layer("bevel_highlight_opacity", v / 100.0)
    def _on_g_bevel_sh_color(self):
        layer = self._active_fill_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.bevel_shadow_color), self.dock, "Shadow Color")
        if c.isValid():
            self._set_g_layer("bevel_shadow_color", c.name())
            update_color_btn(self._g_bevel_sh_btn, c)
    def _on_g_bevel_sh_opacity(self, v: int):
        self._set_g_layer("bevel_shadow_opacity", v / 100.0)

    # --- Grunge Structure (texture bump-map) ---

    def _refresh_g_struct_tex_combo(self, layer) -> None:
        """Grunge Structure picker — sourced from the dedicated Pattern
        library (Edit > Edit Patterns…), NOT the Texture catalog."""
        from app.io.pattern_library import load_catalog as _load_patterns
        self._g_struct_tex_combo.blockSignals(True)
        self._g_struct_tex_combo.clear()
        self._g_struct_tex_combo.addItem("(None)", "")
        patterns = _load_patterns().patterns
        current_id = (layer.structure_pattern_id if layer else None) or ""
        sel_idx = 0
        for i, pat in enumerate(patterns, start=1):
            self._g_struct_tex_combo.addItem(pat.display_name, pat.id)
            if pat.id == current_id:
                sel_idx = i
        self._g_struct_tex_combo.setCurrentIndex(sel_idx)
        self._g_struct_tex_combo.blockSignals(False)

    def _on_g_struct_toggled(self, checked):
        self._g_struct_container.setEnabled(checked)
        self._set_g_layer("structure_enabled", bool(checked))

    def _on_g_struct_tex_changed(self, idx: int):
        tex_id = self._g_struct_tex_combo.itemData(idx) or ""
        self._set_g_layer("structure_pattern_id", tex_id or None)

    def _on_g_struct_scale_slider(self, v):
        val = v / 100.0
        self._g_struct_scale_spin.blockSignals(True)
        self._g_struct_scale_spin.setValue(val)
        self._g_struct_scale_spin.blockSignals(False)
        self._set_g_layer("structure_scale", val)

    def _on_g_struct_scale_spin(self, v):
        self._g_struct_scale_slider.blockSignals(True)
        self._g_struct_scale_slider.setValue(int(v * 100))
        self._g_struct_scale_slider.blockSignals(False)
        self._set_g_layer("structure_scale", float(v))

    def _on_g_struct_depth_slider(self, v):
        self._g_struct_depth_spin.blockSignals(True)
        self._g_struct_depth_spin.setValue(int(v))
        self._g_struct_depth_spin.blockSignals(False)
        self._set_g_layer("structure_depth", float(v))

    def _on_g_struct_depth_spin(self, v):
        self._g_struct_depth_slider.blockSignals(True)
        self._g_struct_depth_slider.setValue(int(v))
        self._g_struct_depth_slider.blockSignals(False)
        self._set_g_layer("structure_depth", float(v))

    def _on_g_struct_invert(self, checked):
        self._set_g_layer("structure_invert", bool(checked))

    # ---- Grunge slider/spin two-way handlers ----

    # ---- Grunge body opacity -----------------------------------------

    def _sync_grunge_opacity_hardness_from_tool(self) -> None:
        """Push ``tool.grunge_opacity`` / ``tool.grunge_hardness`` into
        the Grunge Opacity + Hardness widgets.  Blocks signals so no
        handler side-effects fire.  Called whenever the Grunge group
        becomes visible so Qt's layout quirks can't leave the sliders
        stuck at the wrong handle position after init."""
        if self._fill_tool is None:
            return
        op_pct = int(round(float(self._fill_tool.grunge_opacity) * 100))
        hd_pct = int(round(float(self._fill_tool.grunge_hardness) * 100))
        if hasattr(self, "_grunge_opacity_slider"):
            self._grunge_opacity_slider.blockSignals(True)
            self._grunge_opacity_slider.setValue(op_pct)
            self._grunge_opacity_slider.blockSignals(False)
        if hasattr(self, "_grunge_opacity_spin"):
            self._grunge_opacity_spin.blockSignals(True)
            self._grunge_opacity_spin.setValue(op_pct)
            self._grunge_opacity_spin.blockSignals(False)
        if hasattr(self, "_grunge_hardness_slider"):
            self._grunge_hardness_slider.blockSignals(True)
            self._grunge_hardness_slider.setValue(hd_pct)
            self._grunge_hardness_slider.blockSignals(False)
        if hasattr(self, "_grunge_hardness_spin"):
            self._grunge_hardness_spin.blockSignals(True)
            self._grunge_hardness_spin.setValue(hd_pct)
            self._grunge_hardness_spin.blockSignals(False)

    def _on_grunge_opacity_slider(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.grunge_opacity = val
        self._grunge_opacity_spin.blockSignals(True)
        self._grunge_opacity_spin.setValue(v)
        self._grunge_opacity_spin.blockSignals(False)

    def _on_grunge_opacity_spin(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.grunge_opacity = val
        self._grunge_opacity_slider.blockSignals(True)
        self._grunge_opacity_slider.setValue(v)
        self._grunge_opacity_slider.blockSignals(False)

    # ---- Hex-mode Opacity / Hardness ---------------------------------

    def _on_fill_hex_opacity_slider(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.fill_opacity = val
        self._fill_hex_opacity_spin.blockSignals(True)
        self._fill_hex_opacity_spin.setValue(v)
        self._fill_hex_opacity_spin.blockSignals(False)

    def _on_fill_hex_opacity_spin(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.fill_opacity = val
        self._fill_hex_opacity_slider.blockSignals(True)
        self._fill_hex_opacity_slider.setValue(v)
        self._fill_hex_opacity_slider.blockSignals(False)

    def _on_fill_hex_hardness_slider(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.fill_hardness = val
        self._fill_hex_hardness_spin.blockSignals(True)
        self._fill_hex_hardness_spin.setValue(v)
        self._fill_hex_hardness_spin.blockSignals(False)

    def _on_fill_hex_hardness_spin(self, v: int) -> None:
        val = v / 100.0
        if self._fill_tool is not None:
            self._fill_tool.fill_hardness = val
        self._fill_hex_hardness_slider.blockSignals(True)
        self._fill_hex_hardness_slider.setValue(v)
        self._fill_hex_hardness_slider.blockSignals(False)

    def _on_fill_hex_extend_toggled(self, checked: bool) -> None:
        if self._fill_tool is not None:
            self._fill_tool.fill_extend_at_edge = bool(checked)

    def _on_grunge_distance_slider(self, v: int) -> None:
        val = v / 100.0
        self._fill_tool.grunge_distance = val
        self._grunge_distance_spin.blockSignals(True)
        self._grunge_distance_spin.setValue(val)
        self._grunge_distance_spin.blockSignals(False)

    def _on_grunge_distance_spin(self, v: float) -> None:
        self._fill_tool.grunge_distance = float(v)
        self._grunge_distance_slider.blockSignals(True)
        self._grunge_distance_slider.setValue(int(round(v * 100)))
        self._grunge_distance_slider.blockSignals(False)

    def _on_grunge_in_shift_slider(self, v: int) -> None:
        val = v / 100.0
        self._fill_tool.grunge_in_shift = val
        self._grunge_in_shift_spin.blockSignals(True)
        self._grunge_in_shift_spin.setValue(val)
        self._grunge_in_shift_spin.blockSignals(False)

    def _on_grunge_in_shift_spin(self, v: float) -> None:
        self._fill_tool.grunge_in_shift = float(v)
        self._grunge_in_shift_slider.blockSignals(True)
        self._grunge_in_shift_slider.setValue(int(round(v * 100)))
        self._grunge_in_shift_slider.blockSignals(False)

    def _on_grunge_out_shift_slider(self, v: int) -> None:
        val = v / 100.0
        self._fill_tool.grunge_out_shift = val
        self._grunge_out_shift_spin.blockSignals(True)
        self._grunge_out_shift_spin.setValue(val)
        self._grunge_out_shift_spin.blockSignals(False)

    def _on_grunge_out_shift_spin(self, v: float) -> None:
        self._fill_tool.grunge_out_shift = float(v)
        self._grunge_out_shift_slider.blockSignals(True)
        self._grunge_out_shift_slider.setValue(int(round(v * 100)))
        self._grunge_out_shift_slider.blockSignals(False)

    def _on_grunge_points_slider(self, v: int) -> None:
        self._fill_tool.grunge_points = int(v)
        self._grunge_points_spin.blockSignals(True)
        self._grunge_points_spin.setValue(int(v))
        self._grunge_points_spin.blockSignals(False)

    def _on_grunge_points_spin(self, v: int) -> None:
        self._fill_tool.grunge_points = int(v)
        self._grunge_points_slider.blockSignals(True)
        self._grunge_points_slider.setValue(int(v))
        self._grunge_points_slider.blockSignals(False)

    def _on_grunge_hardness_slider(self, v: int) -> None:
        val = v / 100.0
        self._fill_tool.grunge_hardness = val
        self._grunge_hardness_spin.blockSignals(True)
        self._grunge_hardness_spin.setValue(v)
        self._grunge_hardness_spin.blockSignals(False)

    def _on_grunge_hardness_spin(self, v: int) -> None:
        self._fill_tool.grunge_hardness = v / 100.0
        self._grunge_hardness_slider.blockSignals(True)
        self._grunge_hardness_slider.setValue(v)
        self._grunge_hardness_slider.blockSignals(False)

    def _on_grunge_jitter_slider(self, v: int) -> None:
        val = v / 100.0
        self._fill_tool.grunge_jitter = val
        self._grunge_jitter_spin.blockSignals(True)
        self._grunge_jitter_spin.setValue(val)
        self._grunge_jitter_spin.blockSignals(False)

    def _on_grunge_jitter_spin(self, v: float) -> None:
        self._fill_tool.grunge_jitter = float(v)
        self._grunge_jitter_slider.blockSignals(True)
        self._grunge_jitter_slider.setValue(int(round(v * 100)))
        self._grunge_jitter_slider.blockSignals(False)

    def _on_grunge_erode_slider(self, v: int) -> None:
        self._fill_tool.grunge_erode = float(v) / 100.0
        self._grunge_erode_spin.blockSignals(True)
        self._grunge_erode_spin.setValue(int(v))
        self._grunge_erode_spin.blockSignals(False)

    def _on_grunge_erode_spin(self, v: int) -> None:
        self._fill_tool.grunge_erode = float(v) / 100.0
        self._grunge_erode_slider.blockSignals(True)
        self._grunge_erode_slider.setValue(int(v))
        self._grunge_erode_slider.blockSignals(False)

    # --- Grunge Shape presets ---

    def _apply_grunge_shape_preset(
        self, distance: float, in_shift: float, out_shift: float,
        points: int, jitter: float,
    ) -> None:
        """Push preset values into the tool + sync all Shape widgets."""
        self._fill_tool.grunge_distance = distance
        self._fill_tool.grunge_in_shift = in_shift
        self._fill_tool.grunge_out_shift = out_shift
        self._fill_tool.grunge_points = int(points)
        self._fill_tool.grunge_jitter = jitter
        pairs = [
            (self._grunge_distance_slider, self._grunge_distance_spin,
             distance, 100.0),
            (self._grunge_in_shift_slider, self._grunge_in_shift_spin,
             in_shift, 100.0),
            (self._grunge_out_shift_slider, self._grunge_out_shift_spin,
             out_shift, 100.0),
            (self._grunge_jitter_slider, self._grunge_jitter_spin,
             jitter, 100.0),
        ]
        for sld, spn, val, scale in pairs:
            sld.blockSignals(True); spn.blockSignals(True)
            sld.setValue(int(round(val * scale)))
            spn.setValue(val)
            sld.blockSignals(False); spn.blockSignals(False)
        self._grunge_points_slider.blockSignals(True)
        self._grunge_points_spin.blockSignals(True)
        self._grunge_points_slider.setValue(int(points))
        self._grunge_points_spin.setValue(int(points))
        self._grunge_points_slider.blockSignals(False)
        self._grunge_points_spin.blockSignals(False)

    def _on_grunge_extend_edge_toggled(self, checked: bool) -> None:
        """Toggle Extend-past-map-edge.  Per-hex: only the Tool default
        changes, so newly placed grunges pick up the new value.  Existing
        grunges keep whatever flag they were placed with — repaint a hex
        to change its individual setting."""
        self._fill_tool.grunge_extend_at_edge = bool(checked)

    def _on_grunge_preset_smooth(self) -> None:
        self._apply_grunge_shape_preset(
            distance=0.1, in_shift=1.1, out_shift=1.5, points=2, jitter=0.3,
        )

    def _on_grunge_preset_irregular(self) -> None:
        self._apply_grunge_shape_preset(
            distance=0.15, in_shift=1.0, out_shift=1.0, points=9, jitter=0.8,
        )

    def _on_grunge_ol_scale_slider(self, v: int) -> None:
        val = v / 10.0
        self._fill_tool.grunge_outline_tex_scale = val
        self._grunge_ol_tex_scale_spin.blockSignals(True)
        self._grunge_ol_tex_scale_spin.setValue(val)
        self._grunge_ol_tex_scale_spin.blockSignals(False)

    def _on_grunge_ol_scale_spin(self, v: float) -> None:
        self._fill_tool.grunge_outline_tex_scale = float(v)
        self._grunge_ol_tex_scale_slider.blockSignals(True)
        self._grunge_ol_tex_scale_slider.setValue(int(round(v * 10)))
        self._grunge_ol_tex_scale_slider.blockSignals(False)

    def _on_grunge_ol_rot_slider(self, v: int) -> None:
        val = float(v)
        self._fill_tool.grunge_outline_tex_rotation = val
        self._grunge_ol_tex_rot_spin.blockSignals(True)
        self._grunge_ol_tex_rot_spin.setValue(val)
        self._grunge_ol_tex_rot_spin.blockSignals(False)

    def _on_grunge_ol_rot_spin(self, v: float) -> None:
        self._fill_tool.grunge_outline_tex_rotation = float(v)
        self._grunge_ol_tex_rot_slider.blockSignals(True)
        self._grunge_ol_tex_rot_slider.setValue(int(round(v)))
        self._grunge_ol_tex_rot_slider.blockSignals(False)

    def _on_grunge_ol_width_slider(self, v: int) -> None:
        val = v / 10.0
        self._fill_tool.grunge_outline_width = val
        self._grunge_ol_width_spin.blockSignals(True)
        self._grunge_ol_width_spin.setValue(val)
        self._grunge_ol_width_spin.blockSignals(False)

    def _on_grunge_ol_width_spin(self, v: float) -> None:
        self._fill_tool.grunge_outline_width = float(v)
        self._grunge_ol_width_slider.blockSignals(True)
        self._grunge_ol_width_slider.setValue(int(round(v * 10)))
        self._grunge_ol_width_slider.blockSignals(False)

    def _on_grunge_ol_opacity_slider(self, v: int) -> None:
        self._fill_tool.grunge_outline_opacity = v / 100.0
        self._grunge_ol_opacity_spin.blockSignals(True)
        self._grunge_ol_opacity_spin.setValue(v)
        self._grunge_ol_opacity_spin.blockSignals(False)

    def _on_grunge_ol_opacity_spin(self, v: int) -> None:
        self._fill_tool.grunge_outline_opacity = v / 100.0
        self._grunge_ol_opacity_slider.blockSignals(True)
        self._grunge_ol_opacity_slider.setValue(v)
        self._grunge_ol_opacity_slider.blockSignals(False)

    def _apply_grunge_outline_visibility(self) -> None:
        """Enable/disable outline sub-widgets based on checkbox + paint-mode."""
        enabled = self._grunge_outline_cb.isChecked()
        is_tex = self._grunge_ol_pm_group.checkedId() == 1
        # Enable/disable all outline sub-widgets (except the Enable checkbox).
        # Width + Opacity sliders live directly in the Outline group now
        # (no enclosing Width group box), so they are disabled individually.
        for w in [
            self._grunge_ol_pm_box,
            self._grunge_ol_color_container,
            self._grunge_ol_tex_container,
            self._grunge_ol_width_slider,
            self._grunge_ol_width_spin,
            self._grunge_ol_opacity_slider,
            self._grunge_ol_opacity_spin,
        ]:
            w.setEnabled(enabled)
        # Show only the active picker container
        self._grunge_ol_color_container.setVisible(not is_tex)
        self._grunge_ol_tex_container.setVisible(is_tex)
        # Sync outline texture grid selection highlight
        if hasattr(self, "_grunge_ol_tex_buttons"):
            self._update_grunge_ol_tex_selection()

    def _on_grunge_outline_toggled(self, checked: bool) -> None:
        self._fill_tool.grunge_outline = bool(checked)
        self._apply_grunge_outline_visibility()

    def _on_grunge_outline_pm_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        self._fill_tool.grunge_outline_paint_mode = "texture" if button_id == 1 else "color"
        self._apply_grunge_outline_visibility()

    def _on_pick_grunge_outline_color(self) -> None:
        from PySide6.QtWidgets import QColorDialog
        color = QColorDialog.getColor(self._fill_tool.grunge_outline_color, self.dock,
                                       "Grunge outline color")
        if color.isValid():
            self._fill_tool.grunge_outline_color = color
            update_color_btn(self._grunge_ol_color_btn, color)

    def _on_pick_grunge_outline_texture(self) -> None:
        from app.panels.texture_manager_dialog import TextureManagerDialog
        dlg = TextureManagerDialog(
            self.dock,
            initial_texture_id=self._fill_tool.grunge_outline_texture_id,
        )
        if dlg.exec() and dlg._selected_texture is not None:
            self._fill_tool.grunge_outline_texture_id = dlg._selected_texture.id
            self._apply_grunge_outline_visibility()
            self._refresh_grunge_ol_tex_filters()
            self._rebuild_grunge_ol_tex_grid()

    # ---- Grunge outline texture grid (same structure as body texture) ----

    def _refresh_grunge_ol_tex_filters(self) -> None:
        """Populate Game/Category combos for the outline texture picker."""
        self._texture_catalog = load_texture_catalog()
        self._grunge_ol_tex_game_combo.blockSignals(True)
        cur_g = self._grunge_ol_tex_game_combo.currentText()
        self._grunge_ol_tex_game_combo.clear()
        self._grunge_ol_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._grunge_ol_tex_game_combo.addItem(g)
        idx = self._grunge_ol_tex_game_combo.findText(cur_g)
        if idx >= 0:
            self._grunge_ol_tex_game_combo.setCurrentIndex(idx)
        self._grunge_ol_tex_game_combo.blockSignals(False)
        self._grunge_ol_tex_cat_combo.blockSignals(True)
        cur_c = self._grunge_ol_tex_cat_combo.currentText()
        self._grunge_ol_tex_cat_combo.clear()
        self._grunge_ol_tex_cat_combo.addItem("All")
        for c in self._texture_catalog.categories():
            self._grunge_ol_tex_cat_combo.addItem(c)
        idx = self._grunge_ol_tex_cat_combo.findText(cur_c)
        if idx >= 0:
            self._grunge_ol_tex_cat_combo.setCurrentIndex(idx)
        self._grunge_ol_tex_cat_combo.blockSignals(False)

    def _filtered_grunge_ol_textures(self):
        from app.io.texture_library import tex_scope_matches
        game = self._grunge_ol_tex_game_combo.currentText()
        cat = self._grunge_ol_tex_cat_combo.currentText()
        search = self._grunge_ol_tex_search_edit.text().strip().lower()
        scope = (
            self._grunge_ol_tex_scope_combo.currentText()
            if hasattr(self, "_grunge_ol_tex_scope_combo") else "All"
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

    def _on_grunge_ol_tex_filter_changed(self):
        self._rebuild_grunge_ol_tex_grid()

    def _rebuild_grunge_ol_tex_grid(self):
        """Rebuild the outline texture thumbnail grid."""
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QIcon
        for btn in self._grunge_ol_tex_buttons.values():
            self._grunge_ol_tex_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._grunge_ol_tex_buttons.clear()
        filtered = self._filtered_grunge_ol_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = QToolButton()
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setFixedSize(56, 70)
            game_info = f"  ({tex.game})" if tex.game else ""
            btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")
            pm = self._get_texture_thumb(tex)
            if pm:
                btn.setIcon(QIcon(pm))
                btn.setIconSize(QSize(48, 48))
            btn.setText(tex.display_name[:8])
            btn.setStyleSheet("QToolButton { padding: 1px; }")
            btn.clicked.connect(lambda checked=False, t=tex: self._on_grunge_ol_tex_clicked(t))
            install_texture_doubleclick(
                btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
            )
            r, c = divmod(i, cols)
            self._grunge_ol_tex_grid_layout.addWidget(btn, r, c)
            self._grunge_ol_tex_buttons[tex.id] = btn
        self._update_grunge_ol_tex_selection()

    def _update_grunge_ol_tex_selection(self):
        sel_id = self._fill_tool.grunge_outline_texture_id if self._fill_tool else ""
        for tid, btn in self._grunge_ol_tex_buttons.items():
            if sel_id and tid == sel_id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_grunge_ol_tex_clicked(self, tex):
        self._fill_tool.grunge_outline_texture_id = tex.id
        self._update_grunge_ol_tex_selection()

    def _reparent_fill_shared_for_mode(self, mode: str) -> None:
        """Move Paint Mode + Color + Texture (and the Hex wrapper itself)
        into the layout of the active mode's outer group.

        - hex_fill / texture → inside ``_fill_hex_group`` (its wrapper).
        - stipple            → inside ``_fill_stipple_group``.
        - grunge             → inside ``_fill_grunge_group``.
        - any other mode     → back to the panel's top level
          (``_fill_shared_home_layout``).

        The three shared widgets travel together so every mode presents a
        single nested hierarchy (same visual idiom as Hexside's "Hexside"
        group in Place mode).
        """
        if not hasattr(self, "_fill_hex_group"):
            return  # UI not fully built yet

        shared = (
            self._fill_paint_mode_container,
            self._fill_color_group,
            self._fill_texture_group,
        )
        home = mode not in ("hex_fill", "texture", "stipple", "grunge")
        if mode in ("hex_fill", "texture"):
            target = self._fill_hex_group.layout()
            self._fill_hex_group.setVisible(True)
        elif mode == "stipple":
            target = self._fill_stipple_group.layout()
            self._fill_hex_group.setVisible(False)
        elif mode == "grunge" and hasattr(self, "_fill_grunge_group"):
            target = self._fill_grunge_group.layout()
            self._fill_hex_group.setVisible(False)
        else:
            target = self._fill_shared_home_layout
            self._fill_hex_group.setVisible(False)

        # For the outer-group targets we insert at the TOP (0, 1, 2) so
        # Paint Mode appears above the mode-specific content.  For the
        # HOME (top-level) target we anchor at the position of
        # _fill_hex_group so the shared widgets land right BEFORE it —
        # never at index 0, which would displace the "Mode" group at the
        # very top of the panel.
        if home:
            anchor_idx = target.indexOf(self._fill_hex_group)
            if anchor_idx < 0:
                anchor_idx = target.count()
            for w in shared:
                cur_layout = w.parentWidget().layout() if w.parentWidget() else None
                if cur_layout is not target:
                    if cur_layout is not None:
                        cur_layout.removeWidget(w)
                    target.insertWidget(anchor_idx, w)
                    anchor_idx += 1  # keep the three in their original order
        else:
            for pos, w in enumerate(shared):
                cur_layout = w.parentWidget().layout() if w.parentWidget() else None
                if cur_layout is not None and cur_layout is not target:
                    cur_layout.removeWidget(w)
                    target.insertWidget(pos, w)
                elif cur_layout is None:
                    target.insertWidget(pos, w)
                # else: already parented to target — no-op

    def refresh_ui_from_tool(self) -> None:
        """Defensive deep resync: re-read every widget from the tool's
        current state so the panel always matches the tool after a layer
        or mode switch (even when something external set `paint_mode`)."""
        if not self._fill_tool or not hasattr(self, "_fill_mode_group"):
            return
        tool = self._fill_tool
        # Top-level mode button
        self._fill_mode_group.blockSignals(True)
        mode = tool.paint_mode
        if mode in ("hex_fill", "texture"):
            self._fill_mode_group.button(0).setChecked(True)
        elif mode == "dot_color":
            self._fill_mode_group.button(1).setChecked(True)
        elif mode == "coord_color":
            self._fill_mode_group.button(3).setChecked(True)
        elif mode == "stipple":
            self._fill_mode_group.button(4).setChecked(True)
        elif mode == "grunge":
            self._fill_mode_group.button(5).setChecked(True)
        elif mode == "hide_hex":
            self._fill_mode_group.button(6).setChecked(True)
        elif mode == "select":
            self._fill_mode_group.button(7).setChecked(True)
        else:
            self._fill_mode_group.button(2).setChecked(True)  # hex_edge
        self._fill_mode_group.blockSignals(False)
        # Sync the Selection-target radios + their visibility.
        if hasattr(self, "_fill_select_target_group"):
            self._fill_select_target_group.blockSignals(True)
            tgt_btn = self._fill_select_target_group.button(
                1 if tool.select_target == "grunge" else 0,
            )
            if tgt_btn is not None:
                tgt_btn.setChecked(True)
            self._fill_select_target_group.blockSignals(False)
        # Sync the Hide-target radios.
        if hasattr(self, "_fill_hide_target_group"):
            self._fill_hide_target_group.blockSignals(True)
            hide_btn = self._fill_hide_target_group.button(
                1 if getattr(tool, "hide_target", "full") == "coord" else 0,
            )
            if hide_btn is not None:
                hide_btn.setChecked(True)
            self._fill_hide_target_group.blockSignals(False)
        # Sync the per-hex overlay sliders (Opacity + Hardness in the Hex
        # group).  Essential after a Select-mode pickup — the user picks
        # up a hex drawn with hardness < 1 and expects the slider to
        # jump to that value so subsequent painting re-uses it.
        if hasattr(self, "_fill_hex_opacity_slider"):
            op_pct = int(round(tool.fill_opacity * 100))
            self._fill_hex_opacity_slider.blockSignals(True)
            self._fill_hex_opacity_slider.setValue(op_pct)
            self._fill_hex_opacity_slider.blockSignals(False)
        if hasattr(self, "_fill_hex_opacity_spin"):
            self._fill_hex_opacity_spin.blockSignals(True)
            self._fill_hex_opacity_spin.setValue(
                int(round(tool.fill_opacity * 100)),
            )
            self._fill_hex_opacity_spin.blockSignals(False)
        if hasattr(self, "_fill_hex_hardness_slider"):
            hd_pct = int(round(tool.fill_hardness * 100))
            self._fill_hex_hardness_slider.blockSignals(True)
            self._fill_hex_hardness_slider.setValue(hd_pct)
            self._fill_hex_hardness_slider.blockSignals(False)
        if hasattr(self, "_fill_hex_hardness_spin"):
            self._fill_hex_hardness_spin.blockSignals(True)
            self._fill_hex_hardness_spin.setValue(
                int(round(tool.fill_hardness * 100)),
            )
            self._fill_hex_hardness_spin.blockSignals(False)
        # Current colour swatch (Select-pickup of a coloured hex must
        # refresh the little colour button next to the picker).
        if hasattr(self, "_fill_color_btn"):
            try:
                update_color_btn(self._fill_color_btn, tool.current_color)
            except Exception:
                pass
        # Texture sliders — Select-pickup of a textured hex copies zoom /
        # offset_x / offset_y / rotation onto the tool; without the
        # resync the sliders keep their old values and the next stamp
        # would NOT reproduce the picked-up texture transform.
        if hasattr(self, "_tex_zoom_slider"):
            self._tex_zoom_slider.blockSignals(True)
            self._tex_zoom_slider.setValue(
                max(1, round(float(tool.texture_zoom) * 20)),
            )
            self._tex_zoom_slider.blockSignals(False)
        if hasattr(self, "_tex_zoom_spin"):
            self._tex_zoom_spin.blockSignals(True)
            self._tex_zoom_spin.setValue(float(tool.texture_zoom))
            self._tex_zoom_spin.blockSignals(False)
        if hasattr(self, "_tex_offset_x_slider"):
            self._tex_offset_x_slider.blockSignals(True)
            self._tex_offset_x_slider.setValue(int(tool.texture_offset_x))
            self._tex_offset_x_slider.blockSignals(False)
        if hasattr(self, "_tex_offset_x_spin"):
            self._tex_offset_x_spin.blockSignals(True)
            self._tex_offset_x_spin.setValue(float(tool.texture_offset_x))
            self._tex_offset_x_spin.blockSignals(False)
        if hasattr(self, "_tex_offset_y_slider"):
            self._tex_offset_y_slider.blockSignals(True)
            self._tex_offset_y_slider.setValue(int(tool.texture_offset_y))
            self._tex_offset_y_slider.blockSignals(False)
        if hasattr(self, "_tex_offset_y_spin"):
            self._tex_offset_y_spin.blockSignals(True)
            self._tex_offset_y_spin.setValue(float(tool.texture_offset_y))
            self._tex_offset_y_spin.blockSignals(False)
        if hasattr(self, "_tex_rotation_slider"):
            self._tex_rotation_slider.blockSignals(True)
            self._tex_rotation_slider.setValue(int(tool.texture_rotation))
            self._tex_rotation_slider.blockSignals(False)
        if hasattr(self, "_tex_rotation_spin"):
            self._tex_rotation_spin.blockSignals(True)
            self._tex_rotation_spin.setValue(int(tool.texture_rotation))
            self._tex_rotation_spin.blockSignals(False)
        # Extend-past-map-edge checkbox.
        if hasattr(self, "_fill_hex_extend_cb"):
            self._fill_hex_extend_cb.blockSignals(True)
            self._fill_hex_extend_cb.setChecked(
                bool(tool.fill_extend_at_edge),
            )
            self._fill_hex_extend_cb.blockSignals(False)
        # Grunge pickup: refresh every widget in the Grunge group.
        self._sync_grunge_widgets_from_tool()
        # Delegate paint-mode sub-button + group visibility to the lighter
        # sync.  Explicitly call _apply_fill_mode_visibility so the whole
        # panel is coherent (sync_paint_mode_ui does that too).
        self.sync_paint_mode_ui()

    def _sync_grunge_widgets_from_tool(self) -> None:
        """Refresh every Grunge-group widget from the current tool state.
        Called after a Select-mode pickup of a Grunge hex so the UI
        reflects the picked-up style before the user continues
        painting."""
        if not self._fill_tool:
            return
        tool = self._fill_tool
        pairs: list[tuple[str, str, object]] = [
            ("_grunge_distance_slider", "_grunge_distance_spin",
             float(getattr(tool, "grunge_distance", 0.0))),
            ("_grunge_in_shift_slider", "_grunge_in_shift_spin",
             float(getattr(tool, "grunge_in_shift", 0.0))),
            ("_grunge_out_shift_slider", "_grunge_out_shift_spin",
             float(getattr(tool, "grunge_out_shift", 0.0))),
            ("_grunge_points_slider", "_grunge_points_spin",
             int(getattr(tool, "grunge_points", 0))),
            ("_grunge_jitter_slider", "_grunge_jitter_spin",
             float(getattr(tool, "grunge_jitter", 0.0))),
            ("_grunge_erode_slider", "_grunge_erode_spin",
             float(getattr(tool, "grunge_erode", 0.0))),
            ("_grunge_opacity_slider", "_grunge_opacity_spin",
             float(getattr(tool, "grunge_opacity", 1.0))),
            ("_grunge_hardness_slider", "_grunge_hardness_spin",
             float(getattr(tool, "grunge_hardness", 1.0))),
            ("_grunge_outline_width_slider", "_grunge_outline_width_spin",
             float(getattr(tool, "grunge_outline_width", 0.0))),
            ("_grunge_outline_opacity_slider", "_grunge_outline_opacity_spin",
             float(getattr(tool, "grunge_outline_opacity", 1.0))),
        ]
        for slider_name, spin_name, value in pairs:
            sld = getattr(self, slider_name, None)
            spn = getattr(self, spin_name, None)
            if sld is not None:
                sld.blockSignals(True)
                try:
                    sld.setValue(int(round(float(value))))
                except Exception:
                    pass
                sld.blockSignals(False)
            if spn is not None:
                spn.blockSignals(True)
                try:
                    spn.setValue(value)
                except Exception:
                    pass
                spn.blockSignals(False)
        # Checkboxes
        for cb_name, val in (
            ("_grunge_extend_edge_cb",
             bool(getattr(tool, "grunge_extend_at_edge", False))),
            ("_grunge_outline_cb",
             bool(getattr(tool, "grunge_outline", False))),
        ):
            cb = getattr(self, cb_name, None)
            if cb is not None:
                cb.blockSignals(True)
                cb.setChecked(val)
                cb.blockSignals(False)
        # Grunge main colour button
        gcb = getattr(self, "_grunge_color_btn", None)
        if gcb is not None:
            try:
                from PySide6.QtGui import QColor as _QC
                update_color_btn(gcb, _QC(getattr(tool, "current_color")))
            except Exception:
                pass
        # Grunge outline colour button
        gocb = getattr(self, "_grunge_outline_color_btn", None)
        if gocb is not None:
            try:
                from PySide6.QtGui import QColor as _QC
                update_color_btn(
                    gocb, _QC(getattr(tool, "grunge_outline_color")),
                )
            except Exception:
                pass

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: force Paint-Mode buttons + Color/Texture group
        visibility to match the Fill tool's current state.

        Called whenever the options panel is re-activated so a cached layout
        can't fall out of sync (e.g. button says Color but texture previews
        are showing).  Every path that already keeps them paired runs this
        as a no-op; broken paths are self-healed.
        """
        if not self._fill_tool or not hasattr(self, "_fill_paint_mode_group"):
            return
        tool = self._fill_tool
        mode = tool.paint_mode
        # 1) Main Paint-Mode subgroup (Hex/Texture + Stipple + Grunge body)
        if mode == "stipple":
            is_tex = tool.stipple_texture_id is not None
        elif mode == "grunge":
            is_tex = tool.grunge_paint_mode == "texture"
        else:  # hex_fill / texture
            is_tex = mode == "texture"
        self._fill_paint_mode_group.blockSignals(True)
        btn = self._fill_paint_mode_group.button(1 if is_tex else 0)
        if btn:
            btn.setChecked(True)
        self._fill_paint_mode_group.blockSignals(False)
        # 2) Group visibility — delegate to the central helper which already
        #    derives everything else (radius, fill-all, stipple containers).
        self._apply_fill_mode_visibility(mode)
        # 3) Grunge-outline Paint Mode
        if hasattr(self, "_grunge_ol_pm_group"):
            is_ol_tex = tool.grunge_outline_paint_mode == "texture"
            self._grunge_ol_pm_group.blockSignals(True)
            olb = self._grunge_ol_pm_group.button(1 if is_ol_tex else 0)
            if olb:
                olb.setChecked(True)
            self._grunge_ol_pm_group.blockSignals(False)
            if hasattr(self, "_grunge_ol_color_container"):
                self._grunge_ol_color_container.setVisible(not is_ol_tex)
            if hasattr(self, "_grunge_ol_tex_container"):
                self._grunge_ol_tex_container.setVisible(is_ol_tex)

    def _apply_fill_mode_visibility(self, mode: str) -> None:
        """Show/hide Color and Texture groups based on current mode."""
        is_stip_tex = (
            mode == "stipple"
            and self._fill_paint_mode_group.checkedId() == 1
        )
        is_grunge_tex = (
            mode == "grunge"
            and self._fill_paint_mode_group.checkedId() == 1
        )
        # Color / Texture pickers are shared with Grunge mode (user spec)
        self._fill_color_group.setVisible(
            mode in ("hex_fill", "dot_color", "coord_color", "hex_edge")
            or (mode == "grunge" and not is_grunge_tex)
        )
        self._fill_texture_group.setVisible(
            mode == "texture" or (mode == "grunge" and is_grunge_tex)
        )
        self._fill_edge_group.setVisible(mode == "hex_edge")
        self._fill_stipple_group.setVisible(mode == "stipple")
        if hasattr(self, "_fill_grunge_group"):
            self._fill_grunge_group.setVisible(mode == "grunge")
            # Defensive re-sync: the initial setValue() inside create()
            # happens while this group might still be hidden, so the
            # QSlider's handle can end up visually at the min position
            # even though the internal value is correct.  Re-pushing the
            # tool value when the group becomes visible forces the
            # handle to settle at the right position on every mode
            # switch into Grunge.  Safe to re-run (no feedback loop —
            # blockSignals avoids the handler side-effects).
            if mode == "grunge" and self._fill_tool is not None:
                self._sync_grunge_opacity_hardness_from_tool()
        # Outline / Shadow / Bevel are top-level sibling groups now but
        # still Grunge-only — keep their visibility tied to grunge mode.
        if hasattr(self, "_fill_grunge_outline_box"):
            self._fill_grunge_outline_box.setVisible(mode == "grunge")
        if hasattr(self, "_fill_grunge_shadow_box"):
            self._fill_grunge_shadow_box.setVisible(mode == "grunge")
        if hasattr(self, "_fill_grunge_bevel_box"):
            self._fill_grunge_bevel_box.setVisible(mode == "grunge")

        # Nest the shared Paint Mode + Color + Texture groups under a
        # per-mode outer group for Hex / Stipple / Grunge (mirrors the
        # Hexside layer's "Hexside" group in Place mode).
        self._reparent_fill_shared_for_mode(mode)
        # Radius: Hex Edge targets a specific edge of ONE hex, so radius
        # makes no sense there.  Select mode is single-hex pick-up, so no
        # radius either.  All other modes (including Hide Hex) honour it.
        self._fill_radius_group.setVisible(mode not in ("hex_edge", "select"))
        self._fill_radius_group.setEnabled(
            mode in ("hex_fill", "texture", "dot_color", "coord_color",
                     "stipple", "grunge", "hide_hex")
        )
        # Paint Mode subgroup: only Hex, Stipple and Grunge actually pick
        # colour vs. texture.  Dot Color, Coord Color and Hex Edge are
        # colour-only, Hide Hex has no paint subject at all → hide for all
        # of these so the UI stays uncluttered.
        self._fill_paint_mode_container.setVisible(
            mode in ("hex_fill", "texture", "stipple", "grunge")
        )
        self._fill_paint_mode_container.setEnabled(
            mode in ("hex_fill", "texture", "stipple", "grunge")
        )
        # Fill All only available in Hex mode (color or texture)
        self._fill_all_group.setVisible(mode in ("hex_fill", "texture"))
        # Selection group only in Select mode.
        if hasattr(self, "_fill_selection_group"):
            self._fill_selection_group.setVisible(mode == "select")
        # Hide group only in Hide Hex mode.
        if hasattr(self, "_fill_hide_group"):
            self._fill_hide_group.setVisible(mode == "hide_hex")
        # Sync the Paint Mode sub-group button to the active mode
        if mode == "grunge":
            self._fill_paint_mode_group.blockSignals(True)
            self._fill_paint_mode_group.button(
                1 if self._fill_tool.grunge_paint_mode == "texture" else 0
            ).setChecked(True)
            self._fill_paint_mode_group.blockSignals(False)
        # Stipple sub-containers: color vs texture
        if mode == "stipple":
            self._stip_color_container.setVisible(not is_stip_tex)
            self._stip_tex_container.setVisible(is_stip_tex)

    # --- Radius slider/spin sync ---

    def _on_radius_slider(self, value: int) -> None:
        self._fill_tool.fill_radius = value
        self._radius_spin.blockSignals(True)
        self._radius_spin.setValue(value)
        self._radius_spin.blockSignals(False)
        self._sync_radius_buttons(value)

    def _sync_radius_from_tool(self, value: int) -> None:
        """Called from the Fill tool when [ / ] changes the radius."""
        if not hasattr(self, "_radius_slider"):
            return
        self._radius_slider.blockSignals(True)
        self._radius_slider.setValue(value)
        self._radius_slider.blockSignals(False)
        self._radius_spin.blockSignals(True)
        self._radius_spin.setValue(value)
        self._radius_spin.blockSignals(False)
        try:
            self._sync_radius_buttons(value)
        except Exception:
            pass

    # --- Texture slider/spin sync ---

    def _on_tex_zoom_slider(self, value: int) -> None:
        real_val = value * 0.05
        self._fill_tool.texture_zoom = real_val
        self._tex_zoom_spin.blockSignals(True)
        self._tex_zoom_spin.setValue(real_val)
        self._tex_zoom_spin.blockSignals(False)

    def _on_tex_zoom_spin(self, value: float) -> None:
        self._fill_tool.texture_zoom = value
        self._tex_zoom_slider.blockSignals(True)
        self._tex_zoom_slider.setValue(max(1, round(value * 20)))
        self._tex_zoom_slider.blockSignals(False)

    def _on_tex_ox_slider(self, value: int) -> None:
        self._fill_tool.texture_offset_x = float(value)
        self._tex_offset_x_spin.blockSignals(True)
        self._tex_offset_x_spin.setValue(float(value))
        self._tex_offset_x_spin.blockSignals(False)

    def _on_tex_ox_spin(self, value: float) -> None:
        self._fill_tool.texture_offset_x = value
        self._tex_offset_x_slider.blockSignals(True)
        self._tex_offset_x_slider.setValue(int(value))
        self._tex_offset_x_slider.blockSignals(False)

    def _on_tex_oy_slider(self, value: int) -> None:
        self._fill_tool.texture_offset_y = float(value)
        self._tex_offset_y_spin.blockSignals(True)
        self._tex_offset_y_spin.setValue(float(value))
        self._tex_offset_y_spin.blockSignals(False)

    def _on_tex_oy_spin(self, value: float) -> None:
        self._fill_tool.texture_offset_y = value
        self._tex_offset_y_slider.blockSignals(True)
        self._tex_offset_y_slider.setValue(int(value))
        self._tex_offset_y_slider.blockSignals(False)

    def _on_tex_rot_slider(self, value: int) -> None:
        self._fill_tool.texture_rotation = float(value)
        self._tex_rotation_spin.blockSignals(True)
        self._tex_rotation_spin.setValue(value)
        self._tex_rotation_spin.blockSignals(False)
        self._sync_tex_rot_buttons(value)

    def _on_tex_rot_spin(self, value: int) -> None:
        self._fill_tool.texture_rotation = float(value)
        self._tex_rotation_slider.blockSignals(True)
        self._tex_rotation_slider.setValue(value)
        self._tex_rotation_slider.blockSignals(False)
        self._sync_tex_rot_buttons(value)

    # --- Edge width slider/spin sync ---

    def _on_edge_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._fill_tool.edge_width = real_val
        self._edge_width_spin.blockSignals(True)
        self._edge_width_spin.setValue(real_val)
        self._edge_width_spin.blockSignals(False)
        self._sync_edge_width_buttons(real_val)

    def _on_edge_width_spin(self, value: float) -> None:
        self._fill_tool.edge_width = value
        self._edge_width_slider.blockSignals(True)
        self._edge_width_slider.setValue(int(value * 2))
        self._edge_width_slider.blockSignals(False)
        self._sync_edge_width_buttons(value)

    def _set_edge_width(self, value: float) -> None:
        """Set edge width from preset button (syncs slider + spin)."""
        self._fill_tool.edge_width = value
        self._edge_width_slider.blockSignals(True)
        self._edge_width_slider.setValue(int(value * 2))
        self._edge_width_slider.blockSignals(False)
        self._edge_width_spin.blockSignals(True)
        self._edge_width_spin.setValue(value)
        self._edge_width_spin.blockSignals(False)
        self._sync_edge_width_buttons(value)

    def _sync_edge_width_buttons(self, value: float) -> None:
        """Highlight the preset button matching the current edge width value."""
        _PRESETS = (0.5, 1.0, 2.0, 3.0, 5.0)
        for i, preset in enumerate(_PRESETS):
            self._edge_width_buttons[i].setChecked(preset == value)

    def _on_edge_ol_width_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._fill_tool.edge_outline_width = real_val
        self._edge_ol_width_spin.blockSignals(True)
        self._edge_ol_width_spin.setValue(real_val)
        self._edge_ol_width_spin.blockSignals(False)

    def _on_edge_ol_width_spin(self, value: float) -> None:
        self._fill_tool.edge_outline_width = value
        self._edge_ol_width_slider.blockSignals(True)
        self._edge_ol_width_slider.setValue(int(value * 10))
        self._edge_ol_width_slider.blockSignals(False)

    # ---- Hex Edge Type / Dash / Gap handlers ----

    def _on_edge_type_changed(self, _idx: int) -> None:
        if self._fill_tool is None:
            return
        data = self._edge_type_combo.currentData()
        lt = str(data if data is not None else "solid")
        self._fill_tool.edge_line_type = lt
        self._edge_dash_container.setVisible(lt != "solid")
        self._canvas_update_if_possible()

    def _on_edge_dash_slider(self, value: int) -> None:
        if self._fill_tool is None:
            return
        v = float(value) / 10.0
        self._fill_tool.edge_dash_length = v
        self._edge_dash_spin.blockSignals(True)
        self._edge_dash_spin.setValue(v)
        self._edge_dash_spin.blockSignals(False)
        self._canvas_update_if_possible()

    def _on_edge_dash_spin(self, value: float) -> None:
        if self._fill_tool is None:
            return
        self._fill_tool.edge_dash_length = float(value)
        self._edge_dash_slider.blockSignals(True)
        self._edge_dash_slider.setValue(
            max(1, int(round(float(value) * 10))),
        )
        self._edge_dash_slider.blockSignals(False)
        self._canvas_update_if_possible()

    def _on_edge_gap_slider(self, value: int) -> None:
        if self._fill_tool is None:
            return
        v = float(value) / 10.0
        self._fill_tool.edge_gap_length = v
        self._edge_gap_spin.blockSignals(True)
        self._edge_gap_spin.setValue(v)
        self._edge_gap_spin.blockSignals(False)
        self._canvas_update_if_possible()

    def _on_edge_gap_spin(self, value: float) -> None:
        if self._fill_tool is None:
            return
        self._fill_tool.edge_gap_length = float(value)
        self._edge_gap_slider.blockSignals(True)
        self._edge_gap_slider.setValue(
            max(1, int(round(float(value) * 10))),
        )
        self._edge_gap_slider.blockSignals(False)
        self._canvas_update_if_possible()

    # ---- Hex Edge fixed-count handlers ----

    def _on_edge_fc_toggled(self, checked: bool) -> None:
        if self._fill_tool is None:
            return
        # Checkbox state → element_count (0 when OFF, current spinbox
        # value when ON).
        if checked:
            self._fill_tool.edge_element_count = int(self._edge_fc_spin.value())
        else:
            self._fill_tool.edge_element_count = 0
        self._edge_fc_spin.setEnabled(checked)
        self._edge_fc_corners_cb.setEnabled(checked)
        self._canvas_update_if_possible()

    def _on_edge_fc_count_changed(self, value: int) -> None:
        if self._fill_tool is None:
            return
        # Only write back when Fixed count is actually enabled so
        # toggling off doesn't lose the user's N.
        if self._edge_fc_cb.isChecked():
            self._fill_tool.edge_element_count = int(value)
            self._canvas_update_if_possible()

    def _on_edge_fc_corners_toggled(self, checked: bool) -> None:
        if self._fill_tool is None:
            return
        self._fill_tool.edge_include_corners = bool(checked)
        self._canvas_update_if_possible()

    def _canvas_update_if_possible(self) -> None:
        try:
            win = self.dock.window()
            if hasattr(win, "_canvas"):
                win._canvas.update()
        except Exception:
            pass

    def _on_edge_outline_toggled(self, checked: bool) -> None:
        """Handle edge outline checkbox toggle."""
        self._fill_tool.edge_outline = checked
        self._edge_outline_row.setEnabled(checked)

    def _on_edge_opacity_slider(self, value: int) -> None:
        self._fill_tool.edge_opacity = max(0.0, min(1.0, value / 100.0))
        self._edge_opacity_spin.blockSignals(True)
        self._edge_opacity_spin.setValue(int(value))
        self._edge_opacity_spin.blockSignals(False)

    def _on_edge_opacity_spin(self, value: int) -> None:
        self._fill_tool.edge_opacity = max(0.0, min(1.0, value / 100.0))
        self._edge_opacity_slider.blockSignals(True)
        self._edge_opacity_slider.setValue(int(value))
        self._edge_opacity_slider.blockSignals(False)

    # --- Stipple slider/spin sync ---

    def _on_stipple_inset_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._fill_tool.stipple_inset = real_val
        self._stipple_inset_spin.blockSignals(True)
        self._stipple_inset_spin.setValue(real_val)
        self._stipple_inset_spin.blockSignals(False)

    def _on_stipple_inset_spin(self, value: float) -> None:
        self._fill_tool.stipple_inset = value
        self._stipple_inset_slider.blockSignals(True)
        self._stipple_inset_slider.setValue(int(value * 2))
        self._stipple_inset_slider.blockSignals(False)

    def _on_stipple_inset_falloff_slider(self, value: int) -> None:
        self._fill_tool.stipple_inset_falloff = value / 100.0
        self._stipple_inset_falloff_spin.blockSignals(True)
        self._stipple_inset_falloff_spin.setValue(value)
        self._stipple_inset_falloff_spin.blockSignals(False)

    def _on_stipple_inset_falloff_spin(self, value: int) -> None:
        self._fill_tool.stipple_inset_falloff = value / 100.0
        self._stipple_inset_falloff_slider.blockSignals(True)
        self._stipple_inset_falloff_slider.setValue(value)
        self._stipple_inset_falloff_slider.blockSignals(False)

    def _on_stipple_spread_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._fill_tool.stipple_spread = real_val
        self._stipple_spread_spin.blockSignals(True)
        self._stipple_spread_spin.setValue(real_val)
        self._stipple_spread_spin.blockSignals(False)

    def _on_stipple_spread_spin(self, value: float) -> None:
        self._fill_tool.stipple_spread = value
        self._stipple_spread_slider.blockSignals(True)
        self._stipple_spread_slider.setValue(int(value * 2))
        self._stipple_spread_slider.blockSignals(False)

    def _on_stipple_falloff_slider(self, value: int) -> None:
        self._fill_tool.stipple_falloff = value / 100.0
        self._stipple_falloff_spin.blockSignals(True)
        self._stipple_falloff_spin.setValue(value)
        self._stipple_falloff_spin.blockSignals(False)

    def _on_stipple_falloff_spin(self, value: int) -> None:
        self._fill_tool.stipple_falloff = value / 100.0
        self._stipple_falloff_slider.blockSignals(True)
        self._stipple_falloff_slider.setValue(value)
        self._stipple_falloff_slider.blockSignals(False)

    def _on_stipple_jitter_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._fill_tool.stipple_jitter = real_val
        self._stipple_jitter_spin.blockSignals(True)
        self._stipple_jitter_spin.setValue(real_val)
        self._stipple_jitter_spin.blockSignals(False)

    def _on_stipple_jitter_spin(self, value: float) -> None:
        self._fill_tool.stipple_jitter = value
        self._stipple_jitter_slider.blockSignals(True)
        self._stipple_jitter_slider.setValue(int(value * 100))
        self._stipple_jitter_slider.blockSignals(False)

    def _on_stipple_priority_changed(self, value: int) -> None:
        self._fill_tool.stipple_priority = value

    def _on_stipple_priority_up(self) -> None:
        cur = self._stipple_priority_spin.value()
        if cur < self._stipple_priority_spin.maximum():
            self._stipple_priority_spin.setValue(cur + 1)

    def _on_stipple_priority_down(self) -> None:
        cur = self._stipple_priority_spin.value()
        if cur > self._stipple_priority_spin.minimum():
            self._stipple_priority_spin.setValue(cur - 1)

    # --- Stipple texture browser ---

    def _refresh_stip_tex_browser(self) -> None:
        """Reload texture catalog and refresh stipple texture filter combos + grid."""
        if self._texture_catalog is None:
            self._texture_catalog = load_texture_catalog()
        self._refresh_stip_tex_filter_combos()
        self._rebuild_stip_tex_browser()

    def _refresh_stip_tex_filter_combos(self) -> None:
        """Update game and category filter combos for stipple textures."""
        self._stip_tex_game_combo.blockSignals(True)
        current_game = self._stip_tex_game_combo.currentText()
        self._stip_tex_game_combo.clear()
        self._stip_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._stip_tex_game_combo.addItem(g)
        idx = self._stip_tex_game_combo.findText(current_game)
        if idx >= 0:
            self._stip_tex_game_combo.setCurrentIndex(idx)
        self._stip_tex_game_combo.blockSignals(False)

        self._stip_tex_cat_combo.blockSignals(True)
        current_cat = self._stip_tex_cat_combo.currentText()
        self._stip_tex_cat_combo.clear()
        self._stip_tex_cat_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._stip_tex_cat_combo.addItem(cat)
        idx = self._stip_tex_cat_combo.findText(current_cat)
        if idx >= 0:
            self._stip_tex_cat_combo.setCurrentIndex(idx)
        self._stip_tex_cat_combo.blockSignals(False)

    def _filtered_stip_tex(self) -> list[LibraryTexture]:
        """Return textures matching stipple texture browser filter."""
        from app.io.texture_library import tex_scope_matches
        if not self._texture_catalog:
            return []
        game = self._stip_tex_game_combo.currentText()
        category = self._stip_tex_cat_combo.currentText()
        search = self._stip_tex_search.text().strip().lower()
        scope = (
            self._stip_tex_scope_combo.currentText()
            if hasattr(self, "_stip_tex_scope_combo") else "All"
        )
        result = []
        for tex in self._texture_catalog.textures:
            if not tex_scope_matches(tex, scope):
                continue
            if game != "All" and tex.game != game:
                continue
            if category != "All" and tex.category != category:
                continue
            if search and search not in tex.display_name.lower():
                continue
            result.append(tex)
        return result

    def _rebuild_stip_tex_browser(self) -> None:
        """Rebuild stipple texture thumbnail grid from filtered results."""
        for btn in self._stip_tex_buttons.values():
            try:
                self._stip_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass  # C++ object already deleted (parent widget destroyed)
        self._stip_tex_buttons.clear()

        filtered = self._filtered_stip_tex()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_stip_tex_thumb(tex)
            row = i // cols
            col = i % cols
            self._stip_tex_grid_layout.addWidget(btn, row, col)
            self._stip_tex_buttons[tex.id] = btn
        self._update_stip_tex_selection()

    def _make_stip_tex_thumb(self, tex: LibraryTexture) -> QToolButton:
        """Create a thumbnail button for the stipple texture browser."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")
        pixmap = self._get_texture_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: self._on_stip_tex_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _on_stip_tex_clicked(self, tex: LibraryTexture) -> None:
        """Select a texture from the stipple texture browser."""
        self._stip_selected_texture = tex
        self._fill_tool.stipple_texture_id = tex.id
        self._update_stip_tex_selection()
        if self._stip_tex_sidebar and self._stip_tex_sidebar.isVisible():
            self._stip_tex_sidebar.set_selected(tex.id)

    def _update_stip_tex_selection(self) -> None:
        """Update button borders to show selected stipple texture."""
        for tex_id, btn in self._stip_tex_buttons.items():
            if self._stip_selected_texture and tex_id == self._stip_selected_texture.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 1px; border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_stip_tex_filter_changed(self) -> None:
        """Rebuild stipple texture browser when filter changes."""
        self._rebuild_stip_tex_browser()
        self._sync_stip_tex_sidebar()

    # --- Stipple texture zoom/rotation ---

    def _on_stip_tex_zoom_slider(self, value: int) -> None:
        real_val = value * 0.05
        self._fill_tool.stipple_texture_zoom = real_val
        self._stip_tex_zoom_spin.blockSignals(True)
        self._stip_tex_zoom_spin.setValue(real_val)
        self._stip_tex_zoom_spin.blockSignals(False)

    def _on_stip_tex_zoom_spin(self, value: float) -> None:
        self._fill_tool.stipple_texture_zoom = value
        self._stip_tex_zoom_slider.blockSignals(True)
        self._stip_tex_zoom_slider.setValue(max(1, round(value * 20)))
        self._stip_tex_zoom_slider.blockSignals(False)

    def _on_stip_tex_rot_slider(self, value: int) -> None:
        self._fill_tool.stipple_texture_rotation = float(value)
        self._stip_tex_rot_spin.blockSignals(True)
        self._stip_tex_rot_spin.setValue(value)
        self._stip_tex_rot_spin.blockSignals(False)

    def _on_stip_tex_rot_spin(self, value: int) -> None:
        self._fill_tool.stipple_texture_rotation = float(value)
        self._stip_tex_rot_slider.blockSignals(True)
        self._stip_tex_rot_slider.setValue(value)
        self._stip_tex_rot_slider.blockSignals(False)

    # --- Stipple texture sidebar ---

    def _on_toggle_stip_tex_sidebar(self, checked: bool) -> None:
        """Toggle the expanded stipple texture browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._stip_tex_sidebar:
                self._stip_tex_sidebar = TextureBrowserSidebar(self.dock.window())
                self._stip_tex_sidebar.texture_clicked.connect(self._on_stip_tex_sidebar_clicked)
                self._stip_tex_sidebar.closed.connect(self._on_stip_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, self._stip_tex_sidebar
                )
                main_win.splitDockWidget(
                    self.dock, self._stip_tex_sidebar, Qt.Orientation.Horizontal
                )
            self._stip_tex_sidebar.show()
            self._sync_stip_tex_sidebar()
        else:
            if self._stip_tex_sidebar:
                self._stip_tex_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_stip_tex_sidebar(self) -> None:
        """Update stipple texture sidebar contents from current filter state."""
        if not self._stip_tex_sidebar or not self._stip_tex_sidebar.isVisible():
            return
        filtered = self._filtered_stip_tex()
        selected_id = (
            self._stip_selected_texture.id if self._stip_selected_texture else None
        )
        self._stip_tex_sidebar.set_textures(filtered, selected_id)

    def _on_stip_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        """Handle texture selection from the stipple texture sidebar."""
        self._on_stip_tex_clicked(tex)

    def _on_stip_tex_sidebar_closed(self) -> None:
        """Handle stipple texture sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_stip_tex_expand_btn"):
                self._stip_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Texture browser ---

    def _refresh_texture_browser(self):
        """Reload texture catalog and refresh filter combos + grid."""
        self._texture_catalog = load_texture_catalog()
        self._refresh_texture_filter_combos()
        self._rebuild_texture_browser()

    def _refresh_texture_filter_combos(self):
        """Update the game and category filter combos for textures."""
        self._tex_game_combo.blockSignals(True)
        current_game = self._tex_game_combo.currentText()
        self._tex_game_combo.clear()
        self._tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._tex_game_combo.addItem(g)
        idx = self._tex_game_combo.findText(current_game)
        if idx >= 0:
            self._tex_game_combo.setCurrentIndex(idx)
        self._tex_game_combo.blockSignals(False)

        self._tex_category_combo.blockSignals(True)
        current_cat = self._tex_category_combo.currentText()
        self._tex_category_combo.clear()
        self._tex_category_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._tex_category_combo.addItem(cat)
        idx = self._tex_category_combo.findText(current_cat)
        if idx >= 0:
            self._tex_category_combo.setCurrentIndex(idx)
        self._tex_category_combo.blockSignals(False)

    def _filtered_browser_textures(self) -> list[LibraryTexture]:
        """Return textures matching current browser filter."""
        from app.io.texture_library import tex_scope_matches
        game = self._tex_game_combo.currentText()
        category = self._tex_category_combo.currentText()
        search = self._tex_search_edit.text().strip().lower()
        scope = (
            self._tex_scope_combo.currentText()
            if hasattr(self, "_tex_scope_combo") else "All"
        )

        result = []
        for tex in self._texture_catalog.textures:
            if game != "All" and tex.game != game:
                continue
            if category != "All" and tex.category != category:
                continue
            if search and search not in tex.display_name.lower():
                continue
            if not tex_scope_matches(tex, scope):
                continue
            result.append(tex)
        return result

    def _rebuild_texture_browser(self):
        """Rebuild texture thumbnail grid from filtered results."""
        for btn in self._texture_browser_buttons.values():
            self._tex_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._texture_browser_buttons.clear()

        filtered = self._filtered_browser_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_texture_thumb(tex)
            row = i // cols
            col = i % cols
            self._tex_grid_layout.addWidget(btn, row, col)
            self._texture_browser_buttons[tex.id] = btn

        self._update_texture_selection()

    def _make_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
        """Create a 48x48 thumbnail button for the texture browser."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")

        pixmap = self._get_texture_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))

        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: self._on_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _get_texture_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        """Get or create a cached 48x48 thumbnail for a texture.

        Uses the persistent on-disk thumb cache (fast decode-at-size + PNG
        cache under %APPDATA%) so large libraries do not slow app startup.
        """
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

    def _on_texture_clicked(self, tex: LibraryTexture):
        """Select a texture from the browser."""
        self._selected_browser_texture = tex
        self._fill_tool.current_texture_id = tex.id
        self._update_texture_selection()
        # Sync sidebar selection
        if self._texture_sidebar and self._texture_sidebar.isVisible():
            self._texture_sidebar.set_selected(tex.id)

    def _update_texture_selection(self):
        """Update button borders to show selected texture."""
        for tex_id, btn in self._texture_browser_buttons.items():
            if self._selected_browser_texture and tex_id == self._selected_browser_texture.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 1px; border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_texture_filter_changed(self):
        """Rebuild texture browser when filter changes."""
        self._rebuild_texture_browser()
        self._sync_texture_sidebar()

    def _on_open_texture_manager(self):
        """Open the Texture Manager dialog with the current tool's
        texture pre-selected (if any)."""
        current_id = getattr(self._fill_tool, "current_texture_id", None)
        dialog = TextureManagerDialog(
            self.dock, initial_texture_id=current_id,
        )
        dialog.catalog_changed.connect(self._on_texture_manager_changed)
        dialog.exec()

    def _on_texture_manager_changed(self):
        """Refresh texture browser when the manager changes the catalog."""
        self._texture_thumb_cache.clear()
        if self._texture_sidebar:
            self._texture_sidebar.invalidate_cache()
        if self._stip_tex_sidebar:
            self._stip_tex_sidebar.invalidate_cache()
        self._refresh_texture_browser()
        self._sync_texture_sidebar()
        self._refresh_stip_tex_browser()
        self._sync_stip_tex_sidebar()

    def refresh_texture_catalog(self) -> None:
        """Reload texture catalog (called on tool switch to pick up imports from other tools)."""
        if not hasattr(self, "_texture_catalog"):
            return
        self._refresh_texture_browser()
        self._sync_texture_sidebar()
        self._refresh_stip_tex_browser()
        self._sync_stip_tex_sidebar()

    def refresh_palette_catalog(self) -> None:
        """Reload palette combo (called when the palette editor reports changes)."""
        if not hasattr(self, "_palette_combo"):
            return
        self._refresh_palette_combo()

    def _on_tex_rot_preset(self, degrees: int):
        """Apply a rotation preset to texture rotation slider + spin."""
        self._fill_tool.texture_rotation = float(degrees)
        self._tex_rotation_slider.blockSignals(True)
        self._tex_rotation_slider.setValue(degrees)
        self._tex_rotation_slider.blockSignals(False)
        self._tex_rotation_spin.blockSignals(True)
        self._tex_rotation_spin.setValue(degrees)
        self._tex_rotation_spin.blockSignals(False)
        self._sync_tex_rot_buttons(degrees)

    def _sync_tex_rot_buttons(self, value: int) -> None:
        """Highlight the preset button matching the current texture rotation value."""
        _PRESETS = (0, 60, 90, 120, 180, 270)
        for i, preset in enumerate(_PRESETS):
            self._tex_rot_buttons[i].setChecked(preset == value)

    # --- Texture sidebar ---

    def _on_toggle_texture_sidebar(self, checked: bool):
        """Toggle the expanded texture browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._texture_sidebar:
                self._texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._texture_sidebar.texture_clicked.connect(self._on_tex_sidebar_clicked)
                self._texture_sidebar.closed.connect(self._on_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, self._texture_sidebar
                )
                main_win.splitDockWidget(
                    self.dock, self._texture_sidebar, Qt.Orientation.Horizontal
                )
            self._texture_sidebar.show()
            self._sync_texture_sidebar()
        else:
            if self._texture_sidebar:
                self._texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_texture_sidebar(self):
        """Update texture sidebar contents from current filter state."""
        if not self._texture_sidebar or not self._texture_sidebar.isVisible():
            return
        filtered = self._filtered_browser_textures()
        selected_id = (
            self._selected_browser_texture.id
            if self._selected_browser_texture
            else None
        )
        self._texture_sidebar.set_textures(filtered, selected_id)

    def _on_tex_sidebar_clicked(self, tex: LibraryTexture):
        """Handle texture selection from the sidebar."""
        self._on_texture_clicked(tex)

    def _on_tex_sidebar_closed(self):
        """Handle texture sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_tex_expand_btn"):
                self._tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass  # C++ object already deleted

    def close_sidebar(self):
        """Hide all texture sidebars and uncheck expand buttons."""
        if self._texture_sidebar:
            self._texture_sidebar.hide()
        if self._stip_tex_sidebar:
            self._stip_tex_sidebar.hide()
        try:
            if hasattr(self, "_tex_expand_btn"):
                self._tex_expand_btn.setChecked(False)
            if hasattr(self, "_stip_tex_expand_btn"):
                self._stip_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass  # C++ object already deleted

    # --- Palette management ---

    def _refresh_palette_combo(self):
        """Refresh the palette combo box from disk."""
        self._palette_combo.blockSignals(True)
        current = self._palette_combo.currentText()
        self._palette_combo.clear()
        for name in list_palettes():
            self._palette_combo.addItem(name)
        # Restore selection
        idx = self._palette_combo.findText(current)
        if idx >= 0:
            self._palette_combo.setCurrentIndex(idx)
        self._palette_combo.blockSignals(False)

    def _on_palette_changed(self, name: str):
        """Load a palette and rebuild the color grid."""
        if not name:
            return
        try:
            self._current_palette = load_palette(name)
        except FileNotFoundError:
            self._current_palette = None
        self._selected_palette_idx = -1
        self._rebuild_color_grid()

    def _rebuild_color_grid(self):
        """Rebuild the color button grid from current palette."""
        # Clear existing buttons
        for btn in self._palette_color_buttons:
            self._color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._palette_color_buttons.clear()

        if not self._current_palette:
            return

        for i, pc in enumerate(self._current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._on_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._color_grid_layout.addWidget(btn, row, col)
            self._palette_color_buttons.append(btn)

    def _style_palette_btn(self, btn, color_hex: str, selected: bool):
        """Style a palette color button."""
        style_palette_swatch(btn, color_hex, selected)

    def _on_palette_color_clicked(self, idx: int):
        """Select a palette color and set it as fill color."""
        if not self._current_palette or idx >= len(self._current_palette.colors):
            return

        # Deselect previous
        if 0 <= self._selected_palette_idx < len(self._palette_color_buttons):
            old_pc = self._current_palette.colors[self._selected_palette_idx]
            self._style_palette_btn(
                self._palette_color_buttons[self._selected_palette_idx],
                old_pc.color,
                selected=False,
            )

        # Select new
        self._selected_palette_idx = idx
        pc = self._current_palette.colors[idx]
        self._style_palette_btn(self._palette_color_buttons[idx], pc.color, selected=True)

        # Set fill color
        color = QColor(pc.color)
        self._fill_tool.current_color = color
        update_color_btn(self._fill_color_btn, color)

    # --- Grunge outline palette picker (mirrors Hexside outline palette) ---

    # --- Stipple color palette picker (mirrors Grunge outline palette) ---

    def _refresh_stip_palette_combo(self) -> None:
        self._stip_palette_combo.blockSignals(True)
        current = self._stip_palette_combo.currentText()
        self._stip_palette_combo.clear()
        for name in list_palettes():
            self._stip_palette_combo.addItem(name)
        idx = self._stip_palette_combo.findText(current)
        if idx >= 0:
            self._stip_palette_combo.setCurrentIndex(idx)
        self._stip_palette_combo.blockSignals(False)

    def _on_stip_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._stip_current_palette = load_palette(name)
        except FileNotFoundError:
            self._stip_current_palette = None
        self._stip_selected_palette_idx = -1
        self._rebuild_stip_color_grid()

    def _rebuild_stip_color_grid(self) -> None:
        for btn in self._stip_palette_color_buttons:
            self._stip_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._stip_palette_color_buttons.clear()
        if not self._stip_current_palette:
            return
        for i, pc in enumerate(self._stip_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._on_stip_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._stip_color_grid_layout.addWidget(btn, row, col)
            self._stip_palette_color_buttons.append(btn)

    def _on_stip_palette_color_clicked(self, idx: int) -> None:
        if (not self._stip_current_palette
                or idx >= len(self._stip_current_palette.colors)):
            return
        if 0 <= self._stip_selected_palette_idx < len(
                self._stip_palette_color_buttons):
            old_pc = self._stip_current_palette.colors[
                self._stip_selected_palette_idx]
            self._style_palette_btn(
                self._stip_palette_color_buttons[
                    self._stip_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._stip_selected_palette_idx = idx
        pc = self._stip_current_palette.colors[idx]
        self._style_palette_btn(
            self._stip_palette_color_buttons[idx], pc.color, selected=True,
        )
        color = QColor(pc.color)
        self._fill_tool.stipple_color = color
        update_color_btn(self._stipple_color_btn, color)

    def _refresh_grunge_ol_palette_combo(self) -> None:
        self._grunge_ol_palette_combo.blockSignals(True)
        current = self._grunge_ol_palette_combo.currentText()
        self._grunge_ol_palette_combo.clear()
        for name in list_palettes():
            self._grunge_ol_palette_combo.addItem(name)
        idx = self._grunge_ol_palette_combo.findText(current)
        if idx >= 0:
            self._grunge_ol_palette_combo.setCurrentIndex(idx)
        self._grunge_ol_palette_combo.blockSignals(False)

    def _on_grunge_ol_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._grunge_ol_current_palette = load_palette(name)
        except FileNotFoundError:
            self._grunge_ol_current_palette = None
        self._grunge_ol_selected_palette_idx = -1
        self._rebuild_grunge_ol_color_grid()

    def _rebuild_grunge_ol_color_grid(self) -> None:
        for btn in self._grunge_ol_palette_color_buttons:
            self._grunge_ol_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._grunge_ol_palette_color_buttons.clear()
        if not self._grunge_ol_current_palette:
            return
        for i, pc in enumerate(self._grunge_ol_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._on_grunge_ol_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._grunge_ol_color_grid_layout.addWidget(btn, row, col)
            self._grunge_ol_palette_color_buttons.append(btn)

    def _on_grunge_ol_palette_color_clicked(self, idx: int) -> None:
        if (not self._grunge_ol_current_palette
                or idx >= len(self._grunge_ol_current_palette.colors)):
            return
        # Deselect previous
        if 0 <= self._grunge_ol_selected_palette_idx < len(
                self._grunge_ol_palette_color_buttons):
            old_pc = self._grunge_ol_current_palette.colors[
                self._grunge_ol_selected_palette_idx]
            self._style_palette_btn(
                self._grunge_ol_palette_color_buttons[
                    self._grunge_ol_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._grunge_ol_selected_palette_idx = idx
        pc = self._grunge_ol_current_palette.colors[idx]
        self._style_palette_btn(
            self._grunge_ol_palette_color_buttons[idx], pc.color, selected=True,
        )
        color = QColor(pc.color)
        self._fill_tool.grunge_outline_color = color
        update_color_btn(self._grunge_ol_color_btn, color)

    # --- Radius helpers ---

    def _on_radius_btn_clicked(self, value: int) -> None:
        self._fill_tool.fill_radius = value
        self._radius_slider.blockSignals(True)
        self._radius_slider.setValue(value)
        self._radius_slider.blockSignals(False)
        self._radius_spin.blockSignals(True)
        self._radius_spin.setValue(value)
        self._radius_spin.blockSignals(False)
        self._sync_radius_buttons(value)

    def _on_radius_value_changed(self, value: int) -> None:
        self._fill_tool.fill_radius = value
        self._radius_slider.blockSignals(True)
        self._radius_slider.setValue(value)
        self._radius_slider.blockSignals(False)
        self._sync_radius_buttons(value)

    def _sync_radius_buttons(self, value: int) -> None:
        for i, preset in enumerate(self._RADIUS_PRESETS):
            self._radius_buttons[i].setChecked(preset == value)

    # --- Fill All ---

    def _on_fill_all(self) -> None:
        """Fill every hex on the map with the current color or texture."""
        from app.layers.fill_layer import FillLayer, HexTexture
        tool = self._fill_tool
        if tool is None:
            return
        main_win = self.dock.window()
        layer = main_win._project.layer_stack.active_layer
        if not isinstance(layer, FillLayer):
            return
        all_hexes = main_win._project.grid_config.get_all_hexes()
        if tool.paint_mode == "texture" and tool.current_texture_id:
            texture = HexTexture(
                texture_id=tool.current_texture_id,
                zoom=tool.texture_zoom,
                offset_x=tool.texture_offset_x,
                offset_y=tool.texture_offset_y,
                rotation=tool.texture_rotation,
            )
            cmd = FillAllCommand(layer, all_hexes, color=None, texture=texture)
        else:
            cmd = FillAllCommand(layer, all_hexes, color=tool.current_color, texture=None)
        main_win._command_stack.execute(cmd)
