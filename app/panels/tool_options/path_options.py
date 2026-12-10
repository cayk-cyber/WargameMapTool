"""Path tool options builder."""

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
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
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
from app.io.path_preset_manager import (
    PathPreset,
    delete_path_preset,
    is_builtin_path_preset,
    list_path_presets,
    load_path_preset,
    save_path_preset,
)
from app.io.texture_library import (
    LibraryTexture,
    load_catalog as load_texture_catalog,
)
from app.panels.texture_manager_dialog import TextureManagerDialog
from app.panels.tool_options.helpers import (
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.panels.tool_options.sidebar_widgets import (
    PathPresetSidebar,
    TextureBrowserSidebar,
    render_path_preview,
)
from app.commands.path_commands import EditPathCommand
from app.tools.path_tool import PathTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel

# Maximum columns for the color grid
_PALETTE_GRID_COLS = 4

# Line type options
_LINE_TYPES = ["Solid", "Dashed", "Dotted"]
_LINE_TYPE_MAP = {"Solid": "solid", "Dashed": "dashed", "Dotted": "dotted"}
_LINE_TYPE_REVERSE = {"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"}

# Dash cap options
_CAP_TYPES = ["Flat", "Round", "Square"]
_CAP_MAP = {"Flat": "flat", "Round": "round", "Square": "square"}
_CAP_REVERSE = {"flat": "Flat", "round": "Round", "square": "Square"}


class PathOptions:
    """Builds and manages the path tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._path_tool: PathTool | None = None
        self._pp_preset_sidebar: PathPresetSidebar | None = None
        self._pt_texture_sidebar: TextureBrowserSidebar | None = None
        self._texture_catalog = load_texture_catalog()
        self._texture_thumb_cache: dict[str, QPixmap] = {}
        self._texture_browser_buttons: dict[str, QToolButton] = {}
        self._selected_browser_texture: LibraryTexture | None = None
        self._pt_bg_texture_sidebar: TextureBrowserSidebar | None = None
        self._selected_bg_browser_texture: LibraryTexture | None = None
        self._bg_texture_browser_buttons: dict[str, QToolButton] = {}
        self._pt_bg_palette_color_buttons: list[QPushButton] = []
        self._pt_bg_selected_palette_idx: int = -1
        # BG2 (second background path) browser state — mirror of bg1.
        self._pt_bg2_texture_sidebar: TextureBrowserSidebar | None = None
        self._selected_bg2_browser_texture: LibraryTexture | None = None
        self._bg2_texture_browser_buttons: dict[str, QToolButton] = {}
        self._pt_bg2_palette_color_buttons: list[QPushButton] = []
        self._pt_bg2_selected_palette_idx: int = -1
        # BG3 (third background path) browser state — mirror of bg1 / bg2.
        self._pt_bg3_texture_sidebar: TextureBrowserSidebar | None = None
        self._selected_bg3_browser_texture: LibraryTexture | None = None
        self._bg3_texture_browser_buttons: dict[str, QToolButton] = {}
        self._pt_bg3_palette_color_buttons: list[QPushButton] = []
        self._pt_bg3_selected_palette_idx: int = -1

    def create(self, tool: PathTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._path_tool = tool
        # Reset stale widget references from previous create() call (after invalidate_cache)
        self._texture_browser_buttons = {}
        tool.on_selection_changed = self._on_selection_changed

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        place_btn = QPushButton("Place")
        place_btn.setCheckable(True)
        place_btn.setChecked(tool.mode != "select")  # L07: init from tool state
        place_btn.setToolTip("Click or drag to place new center-to-center paths")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")
        select_btn.setToolTip("Click to select existing paths and drag control points")

        self._pt_mode_group = QButtonGroup(widget)
        self._pt_mode_group.setExclusive(True)
        self._pt_mode_group.addButton(place_btn, 0)
        self._pt_mode_group.addButton(select_btn, 1)
        self._pt_mode_group.idToggled.connect(self._on_mode_changed)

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
        self._pp_preview = QLabel()
        self._pp_preview.setFixedHeight(40)
        self._pp_preview.setScaledContents(False)
        from PySide6.QtWidgets import QSizePolicy
        self._pp_preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed,
        )
        self._pp_preview.setStyleSheet(
            "background-color: #d0d0d0; border: 1px solid #999; padding: 2px;"
        )
        self._pp_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preset_gl.addWidget(self._pp_preview)

        # Combo
        combo_layout = QHBoxLayout()
        self._pp_combo = QComboBox()
        self._pp_combo.setMinimumWidth(60)
        self._pp_combo.setToolTip("Select a saved path preset")
        self._pp_combo.currentTextChanged.connect(self._pp_on_selected)
        combo_layout.addWidget(self._pp_combo, stretch=1)
        preset_gl.addLayout(combo_layout)

        # Expand button
        self._pp_expand_btn = QPushButton("Expand")
        self._pp_expand_btn.setCheckable(True)
        self._pp_expand_btn.setToolTip("Show all presets in expanded sidebar")
        self._pp_expand_btn.clicked.connect(self._pp_on_toggle_sidebar)
        preset_gl.addWidget(self._pp_expand_btn)

        # Buttons
        btn_layout = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.setToolTip("Apply selected preset to current settings")
        load_btn.clicked.connect(self._pp_on_load)
        btn_layout.addWidget(load_btn)

        save_btn = QPushButton("Save")
        save_btn.setToolTip("Save current settings as a new preset")
        save_btn.clicked.connect(self._pp_on_save)
        btn_layout.addWidget(save_btn)

        del_btn = QPushButton("Delete")
        del_btn.setToolTip("Delete selected preset")
        del_btn.clicked.connect(self._pp_on_delete)
        btn_layout.addWidget(del_btn)
        preset_gl.addLayout(btn_layout)

        layout.addWidget(preset_group)

        # Populate preset combo
        self._pp_refresh_combo()
        self._pp_update_preview()

        # ===== Main Path section =====
        main_group = QGroupBox("Main Path")
        main_gl = QVBoxLayout(main_group)
        main_gl.setContentsMargins(6, 4, 6, 4)
        main_gl.setSpacing(4)

        # ===== Paint mode selector =====
        paint_mode_group = QGroupBox("Paint Mode")
        pm_gl = QVBoxLayout(paint_mode_group)
        pm_gl.setContentsMargins(6, 4, 6, 4)
        pm_gl.setSpacing(4)
        pm_btn_layout = QHBoxLayout()

        is_texture = bool(tool.texture_id)
        pm_color_btn = QPushButton("Color")
        pm_color_btn.setCheckable(True)
        pm_color_btn.setChecked(not is_texture)
        pm_color_btn.setToolTip("Paint the path with a solid color")
        pm_texture_btn = QPushButton("Texture")
        pm_texture_btn.setCheckable(True)
        pm_texture_btn.setChecked(is_texture)
        pm_texture_btn.setToolTip("Paint the path with a texture image")

        self._pt_paint_mode_group = QButtonGroup(widget)
        self._pt_paint_mode_group.setExclusive(True)
        self._pt_paint_mode_group.addButton(pm_color_btn, 0)
        self._pt_paint_mode_group.addButton(pm_texture_btn, 1)
        self._pt_paint_mode_group.idToggled.connect(self._on_paint_mode_changed)

        pm_btn_layout.addWidget(pm_color_btn)
        pm_btn_layout.addWidget(pm_texture_btn)
        pm_gl.addLayout(pm_btn_layout)
        main_gl.addWidget(paint_mode_group)

        # ===== Color group (with palette) =====
        self._pt_selected_palette_idx = -1
        self._pt_current_palette: ColorPalette | None = None
        self._pt_palette_color_buttons: list[QPushButton] = []

        self._pt_color_group = QGroupBox("Color")
        color_gl = QVBoxLayout(self._pt_color_group)
        color_gl.setContentsMargins(6, 4, 6, 4)
        color_gl.setSpacing(4)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._pt_color_btn = QPushButton()
        self._pt_color_btn.setFixedSize(40, 25)
        self._pt_color_btn.setToolTip("Click to pick the path color")
        update_color_btn(self._pt_color_btn, QColor(tool.color))
        self._pt_color_btn.clicked.connect(self._on_color_pick)
        color_row.addWidget(self._pt_color_btn)
        color_row.addStretch()
        color_gl.addLayout(color_row)

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        color_gl.addWidget(separator)

        self._pt_palette_combo = QComboBox()
        self._pt_palette_combo.setToolTip("Choose a color palette for quick color selection")
        color_gl.addLayout(make_palette_row(self._pt_palette_combo, self.dock))

        self._pt_color_grid_widget = QWidget()
        self._pt_color_grid_layout = QGridLayout(self._pt_color_grid_widget)
        self._pt_color_grid_layout.setSpacing(3)
        self._pt_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        color_gl.addWidget(self._pt_color_grid_widget)

        main_gl.addWidget(self._pt_color_group)

        # ===== Texture group =====
        self._pt_texture_group = QGroupBox("Texture")
        tex_gl = QVBoxLayout(self._pt_texture_group)
        tex_gl.setContentsMargins(6, 4, 6, 4)
        tex_gl.setSpacing(4)

        # Game filter
        tex_game_row = QHBoxLayout()
        tex_game_row.addWidget(QLabel("Game:"))
        self._pt_tex_game_combo = QComboBox()
        self._pt_tex_game_combo.setMinimumWidth(80)
        self._pt_tex_game_combo.setToolTip("Filter textures by game/source")
        self._pt_tex_game_combo.currentTextChanged.connect(self._on_tex_filter_changed)
        tex_game_row.addWidget(self._pt_tex_game_combo, stretch=1)
        tex_gl.addLayout(tex_game_row)

        # Category filter
        tex_cat_row = QHBoxLayout()
        tex_cat_row.addWidget(QLabel("Category:"))
        self._pt_tex_category_combo = QComboBox()
        self._pt_tex_category_combo.setMinimumWidth(80)
        self._pt_tex_category_combo.setToolTip("Filter textures by category")
        self._pt_tex_category_combo.currentTextChanged.connect(
            self._on_tex_filter_changed
        )
        tex_cat_row.addWidget(self._pt_tex_category_combo, stretch=1)
        tex_gl.addLayout(tex_cat_row)

        # Scope filter (All / User Only)
        tex_scope_row = QHBoxLayout()
        tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._pt_tex_scope_combo = make_texture_scope_combo(
            None, self._on_tex_filter_changed,
        )
        tex_scope_row.addWidget(self._pt_tex_scope_combo, stretch=1)
        tex_gl.addLayout(tex_scope_row)

        # Search
        tex_search_row = QHBoxLayout()
        tex_search_row.addWidget(QLabel("Search:"))
        self._pt_tex_search_edit = QLineEdit()
        self._pt_tex_search_edit.setPlaceholderText("Filter by name...")
        self._pt_tex_search_edit.setToolTip("Type to filter textures by name")
        self._pt_tex_search_edit.textChanged.connect(self._on_tex_filter_changed)
        tex_search_row.addWidget(self._pt_tex_search_edit, stretch=1)
        tex_gl.addLayout(tex_search_row)

        # Thumbnail grid
        self._pt_tex_scroll = QScrollArea()
        self._pt_tex_scroll.setWidgetResizable(True)
        self._pt_tex_scroll.setFixedHeight(210)
        self._pt_tex_grid_container = QWidget()
        self._pt_tex_grid_layout = QGridLayout(self._pt_tex_grid_container)
        self._pt_tex_grid_layout.setSpacing(4)
        self._pt_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._pt_tex_scroll.setWidget(self._pt_tex_grid_container)
        tex_gl.addWidget(self._pt_tex_scroll)

        # Manager + Expand buttons
        tex_btn_row = QHBoxLayout()
        tex_mgr_btn = QPushButton("Manager...")
        tex_mgr_btn.setToolTip("Open the texture library manager")
        tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        tex_btn_row.addWidget(tex_mgr_btn)
        self._pt_tex_expand_btn = QPushButton("Expand")
        self._pt_tex_expand_btn.setCheckable(True)
        self._pt_tex_expand_btn.setToolTip("Show the texture browser in an expanded sidebar")
        self._pt_tex_expand_btn.clicked.connect(self._on_toggle_texture_sidebar)
        tex_btn_row.addWidget(self._pt_tex_expand_btn)
        tex_gl.addLayout(tex_btn_row)

        # Separator before transform controls
        tex_sep = QFrame()
        tex_sep.setFrameShape(QFrame.Shape.HLine)
        tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        tex_gl.addWidget(tex_sep)

        # Zoom
        tex_zoom_row = QHBoxLayout()
        tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._pt_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_tex_zoom_slider.setRange(1, 100)  # 0.1-10.0
        self._pt_tex_zoom_slider.setValue(int(tool.texture_zoom * 10))
        self._pt_tex_zoom_slider.setToolTip("Scale the path texture (0.1x – 10.0x)")
        self._pt_tex_zoom_slider.valueChanged.connect(self._on_pt_tex_zoom_slider)
        tex_zoom_row.addWidget(self._pt_tex_zoom_slider, stretch=1)
        self._pt_tex_zoom_spin = QDoubleSpinBox()
        self._pt_tex_zoom_spin.setRange(0.1, 10.0)
        self._pt_tex_zoom_spin.setSingleStep(0.1)
        self._pt_tex_zoom_spin.setDecimals(2)
        self._pt_tex_zoom_spin.setSuffix("x")
        self._pt_tex_zoom_spin.setValue(tool.texture_zoom)
        self._pt_tex_zoom_spin.setFixedWidth(70)
        self._pt_tex_zoom_spin.setToolTip("Scale the path texture (0.1x – 10.0x)")
        self._pt_tex_zoom_spin.valueChanged.connect(self._on_pt_tex_zoom_spin)
        tex_zoom_row.addWidget(self._pt_tex_zoom_spin)
        tex_gl.addLayout(tex_zoom_row)

        # Rotation
        tex_rot_row = QHBoxLayout()
        tex_rot_row.addWidget(QLabel("Rotation:"))
        self._pt_tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_tex_rotation_slider.setRange(0, 359)
        self._pt_tex_rotation_slider.setValue(int(tool.texture_rotation))
        self._pt_tex_rotation_slider.setToolTip("Rotate the path texture (0\u00b0 \u2013 359\u00b0)")
        self._pt_tex_rotation_slider.valueChanged.connect(self._on_pt_tex_rot_slider)
        tex_rot_row.addWidget(self._pt_tex_rotation_slider, stretch=1)
        self._pt_tex_rotation_spin = QSpinBox()
        self._pt_tex_rotation_spin.setRange(0, 359)
        self._pt_tex_rotation_spin.setSuffix("\u00b0")
        self._pt_tex_rotation_spin.setWrapping(True)
        self._pt_tex_rotation_spin.setValue(int(tool.texture_rotation))
        self._pt_tex_rotation_spin.setFixedWidth(60)
        self._pt_tex_rotation_spin.setToolTip("Rotate the path texture (0\u00b0 \u2013 359\u00b0)")
        self._pt_tex_rotation_spin.valueChanged.connect(self._on_pt_tex_rot_spin)
        tex_rot_row.addWidget(self._pt_tex_rotation_spin)
        tex_gl.addLayout(tex_rot_row)

        # Rotation preset buttons
        self._pt_tex_rot_buttons: list[QPushButton] = []
        tex_rot_btn_row = QHBoxLayout()
        tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.texture_rotation))
            btn.setToolTip(f"Set texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_tex_rot_preset(d))
            tex_rot_btn_row.addWidget(btn)
            self._pt_tex_rot_buttons.append(btn)
        tex_rot_btn_row.addStretch()
        tex_gl.addLayout(tex_rot_btn_row)

        self._pt_texture_group.setVisible(is_texture)
        self._pt_color_group.setVisible(not is_texture)
        main_gl.addWidget(self._pt_texture_group)

        # Width
        width_row = QHBoxLayout()
        width_row.addWidget(QLabel("Width:"))
        self._pt_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_width_slider.setRange(1, 200)  # 0.5-100.0 in 0.5 steps
        self._pt_width_slider.setValue(int(tool.width * 2))
        self._pt_width_slider.setToolTip("Path line width in mm (0.5 – 100.0)")
        self._pt_width_slider.valueChanged.connect(self._on_pt_width_slider)
        width_row.addWidget(self._pt_width_slider, stretch=1)
        self._pt_width_spin = QDoubleSpinBox()
        self._pt_width_spin.setRange(0.5, 100.0)
        self._pt_width_spin.setSingleStep(0.5)
        self._pt_width_spin.setValue(tool.width)
        self._pt_width_spin.setFixedWidth(65)
        self._pt_width_spin.setToolTip("Path line width in mm (0.5 – 100.0)")
        self._pt_width_spin.valueChanged.connect(self._on_pt_width_spin)
        width_row.addWidget(self._pt_width_spin)
        main_gl.addLayout(width_row)

        # Opacity
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Opacity:"))
        self._pt_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_opacity_slider.setRange(0, 100)
        self._pt_opacity_slider.setValue(round(tool.opacity * 100))
        self._pt_opacity_slider.setToolTip("Path opacity (0 – 100%)")
        self._pt_opacity_slider.valueChanged.connect(self._on_opacity_slider)
        opacity_row.addWidget(self._pt_opacity_slider, stretch=1)
        self._pt_opacity_spin = QSpinBox()
        self._pt_opacity_spin.setRange(0, 100)
        self._pt_opacity_spin.setSuffix("%")
        self._pt_opacity_spin.setValue(round(tool.opacity * 100))
        self._pt_opacity_spin.setFixedWidth(60)
        self._pt_opacity_spin.setToolTip("Path opacity (0 – 100%)")
        self._pt_opacity_spin.valueChanged.connect(self._on_opacity_spin)
        opacity_row.addWidget(self._pt_opacity_spin)
        main_gl.addLayout(opacity_row)

        # Hardness (soft outer edge)
        hardness_row = QHBoxLayout()
        hardness_row.addWidget(QLabel("Hardness:"))
        self._pt_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_hardness_slider.setRange(0, 100)
        self._pt_hardness_slider.setValue(round(float(getattr(tool, "hardness", 1.0)) * 100))
        self._pt_hardness_slider.setToolTip(
            "Path outer-edge hardness — 100% = crisp line, lower = feathered "
            "halo fading to transparent."
        )
        self._pt_hardness_slider.valueChanged.connect(self._on_pt_hardness_slider)
        hardness_row.addWidget(self._pt_hardness_slider, stretch=1)
        self._pt_hardness_spin = QSpinBox()
        self._pt_hardness_spin.setRange(0, 100)
        self._pt_hardness_spin.setSuffix("%")
        self._pt_hardness_spin.setValue(round(float(getattr(tool, "hardness", 1.0)) * 100))
        self._pt_hardness_spin.setFixedWidth(60)
        self._pt_hardness_spin.setToolTip("Path outer-edge hardness (0 = soft, 100 = crisp)")
        self._pt_hardness_spin.valueChanged.connect(self._on_pt_hardness_spin)
        hardness_row.addWidget(self._pt_hardness_spin)
        main_gl.addLayout(hardness_row)

        self._pt_draw_bottom_cb = QCheckBox("Draw on Bottom")
        self._pt_draw_bottom_cb.setToolTip(
            "New paths are drawn below existing paths instead of on top"
        )
        self._pt_draw_bottom_cb.setChecked(tool.draw_on_bottom)
        self._pt_draw_bottom_cb.toggled.connect(self._on_draw_bottom_toggled)
        main_gl.addWidget(self._pt_draw_bottom_cb)

        # Type
        lt_row = QHBoxLayout()
        lt_row.addWidget(QLabel("Type:"))
        self._pt_line_type_combo = QComboBox()
        self._pt_line_type_combo.addItems(_LINE_TYPES)
        self._pt_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(tool.line_type, "Solid")
        )
        self._pt_line_type_combo.setToolTip("Choose the line style: Solid, Dashed, or Dotted")
        self._pt_line_type_combo.currentTextChanged.connect(self._on_line_type_changed)
        lt_row.addWidget(self._pt_line_type_combo, stretch=1)
        main_gl.addLayout(lt_row)

        # Dash length / gap / cap controls
        self._pt_dash_container = QWidget()
        dash_c_layout = QVBoxLayout(self._pt_dash_container)
        dash_c_layout.setContentsMargins(0, 0, 0, 0)

        dash_row = QHBoxLayout()
        dash_row.addWidget(QLabel("Dash:"))
        self._pt_dash_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_dash_slider.setRange(1, 300)  # 0.1-30.0 in 0.1 steps
        self._pt_dash_slider.setValue(max(1, round(tool.dash_length * 10)))
        self._pt_dash_slider.setToolTip("Dash element length in mm (0.1 – 30.0)")
        self._pt_dash_slider.valueChanged.connect(self._on_pt_dash_slider)
        dash_row.addWidget(self._pt_dash_slider, stretch=1)
        self._pt_dash_spin = QDoubleSpinBox()
        self._pt_dash_spin.setRange(0.1, 30.0)
        self._pt_dash_spin.setSingleStep(0.1)
        self._pt_dash_spin.setDecimals(1)
        self._pt_dash_spin.setValue(tool.dash_length)
        self._pt_dash_spin.setFixedWidth(60)
        self._pt_dash_spin.setToolTip("Dash element length in mm (0.1 – 30.0)")
        self._pt_dash_spin.valueChanged.connect(self._on_pt_dash_spin)
        dash_row.addWidget(self._pt_dash_spin)
        dash_c_layout.addLayout(dash_row)

        gap_row = QHBoxLayout()
        gap_row.addWidget(QLabel("Gap:"))
        self._pt_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_gap_slider.setRange(1, 300)  # 0.1-30.0 in 0.1 steps
        self._pt_gap_slider.setValue(max(1, round(tool.gap_length * 10)))
        self._pt_gap_slider.setToolTip("Gap between dash elements in mm (0.1 – 30.0)")
        self._pt_gap_slider.valueChanged.connect(self._on_pt_gap_slider)
        gap_row.addWidget(self._pt_gap_slider, stretch=1)
        self._pt_gap_spin = QDoubleSpinBox()
        self._pt_gap_spin.setRange(0.1, 30.0)
        self._pt_gap_spin.setSingleStep(0.1)
        self._pt_gap_spin.setDecimals(1)
        self._pt_gap_spin.setValue(tool.gap_length)
        self._pt_gap_spin.setFixedWidth(60)
        self._pt_gap_spin.setToolTip("Gap between dash elements in mm (0.1 – 30.0)")
        self._pt_gap_spin.valueChanged.connect(self._on_pt_gap_spin)
        gap_row.addWidget(self._pt_gap_spin)
        dash_c_layout.addLayout(gap_row)

        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel("Cap:"))
        self._pt_cap_combo = QComboBox()
        self._pt_cap_combo.addItems(_CAP_TYPES)
        self._pt_cap_combo.setCurrentText(
            _CAP_REVERSE.get(tool.dash_cap, "Flat")
        )
        self._pt_cap_combo.setToolTip("Cap style for dash endpoints: Flat, Round, or Square")
        self._pt_cap_combo.currentTextChanged.connect(self._on_cap_changed)
        cap_row.addWidget(self._pt_cap_combo, stretch=1)
        dash_c_layout.addLayout(cap_row)

        self._pt_dash_container.setEnabled(tool.line_type != "solid")
        main_gl.addWidget(self._pt_dash_container)
        layout.addWidget(main_group)

        # ===== Background Path group =====
        bg_group = QGroupBox("Background Path")
        bg_gl = QVBoxLayout(bg_group)
        bg_gl.setContentsMargins(6, 4, 6, 4)
        bg_gl.setSpacing(4)

        self._pt_bg_cb = QCheckBox("Enable Background Path")
        self._pt_bg_cb.setChecked(tool.bg_enabled)
        self._pt_bg_cb.setToolTip("Draw a wider background stroke beneath the main path for a bordered look")
        self._pt_bg_cb.toggled.connect(self._on_bg_toggled)
        bg_gl.addWidget(self._pt_bg_cb)

        # Number-of-paths dropdown: 1 (only bg1), 2 (bg1+bg2) or 3 (bg1+bg2+bg3).
        # Only selectable when the Enable Background Path checkbox is on.
        num_row = QHBoxLayout()
        num_row.addWidget(QLabel("Number of Paths:"))
        self._pt_num_bg_combo = QComboBox()
        self._pt_num_bg_combo.addItems(["1", "2", "3"])
        if tool.bg3_enabled:
            self._pt_num_bg_combo.setCurrentText("3")
        elif tool.bg2_enabled:
            self._pt_num_bg_combo.setCurrentText("2")
        else:
            self._pt_num_bg_combo.setCurrentText("1")
        self._pt_num_bg_combo.setToolTip(
            "Number of background path layers below the main path.\n"
            "1 = single background. 2 = adds a second background path "
            "underneath the first (bg2). 3 = adds a third (bg3) beneath bg2."
        )
        # Dropdown enabled only when "Enable Background Path" is on
        # (the checkbox is the master gate).  Toggling the checkbox
        # updates .setEnabled() in _on_bg_toggled.
        self._pt_num_bg_combo.setEnabled(bool(tool.bg_enabled))
        self._pt_num_bg_combo.currentTextChanged.connect(
            self._on_pt_num_bg_changed,
        )
        num_row.addWidget(self._pt_num_bg_combo, stretch=1)
        bg_gl.addLayout(num_row)

        # --- BG tab-buttons row ---------------------------------------
        # One checkable button per BG slot.  Exactly one is active at a
        # time; the active button determines which of the three BG
        # containers (bg1 / bg2 / bg3) is shown below.  Enabled state
        # follows the Number-of-Paths dropdown:
        #   num = 1 → only BG 1 clickable
        #   num = 2 → BG 1 + BG 2 clickable
        #   num = 3 → all three clickable
        bg_tab_row = QHBoxLayout()
        bg_tab_row.setSpacing(4)
        self._pt_bg_tab_group = QButtonGroup(widget)
        self._pt_bg_tab_group.setExclusive(True)
        self._pt_bg_tab_btns: list[QPushButton] = []
        for i, lbl in enumerate(("BG 1", "BG 2", "BG 3")):
            btn = QPushButton(lbl)
            btn.setCheckable(True)
            btn.setToolTip(f"Show the Background Path {i + 1} tool options")
            if i == 0:
                btn.setChecked(True)  # Default: BG 1 tab active
            self._pt_bg_tab_group.addButton(btn, i)
            bg_tab_row.addWidget(btn, stretch=1)
            self._pt_bg_tab_btns.append(btn)
        self._pt_bg_tab_group.idToggled.connect(self._on_pt_bg_tab_changed)
        bg_gl.addLayout(bg_tab_row)

        self._pt_bg_container = QWidget()
        bg_c_layout = QVBoxLayout(self._pt_bg_container)
        # Same margins + spacing as the BG2 / BG3 containers so BG 1 lines
        # up visually with the other two tabs.
        bg_c_layout.setContentsMargins(0, 2, 0, 0)
        bg_c_layout.setSpacing(4)

        # BG Paint Mode toggle (Color | Texture)
        is_bg_texture = bool(tool.bg_texture_id)
        bg_pm_group = QGroupBox("Paint Mode")
        bg_pm_gl = QVBoxLayout(bg_pm_group)
        bg_pm_gl.setContentsMargins(6, 4, 6, 4)
        bg_pm_gl.setSpacing(4)
        bg_pm_btn_layout = QHBoxLayout()
        bg_pm_color_btn = QPushButton("Color")
        bg_pm_color_btn.setCheckable(True)
        bg_pm_color_btn.setChecked(not is_bg_texture)
        bg_pm_color_btn.setToolTip("Paint the background path with a solid color")
        bg_pm_texture_btn = QPushButton("Texture")
        bg_pm_texture_btn.setCheckable(True)
        bg_pm_texture_btn.setChecked(is_bg_texture)
        bg_pm_texture_btn.setToolTip("Paint the background path with a texture image")
        self._pt_bg_paint_mode_group = QButtonGroup(widget)
        self._pt_bg_paint_mode_group.setExclusive(True)
        self._pt_bg_paint_mode_group.addButton(bg_pm_color_btn, 0)
        self._pt_bg_paint_mode_group.addButton(bg_pm_texture_btn, 1)
        self._pt_bg_paint_mode_group.idToggled.connect(self._on_bg_paint_mode_changed)
        bg_pm_btn_layout.addWidget(bg_pm_color_btn)
        bg_pm_btn_layout.addWidget(bg_pm_texture_btn)
        bg_pm_gl.addLayout(bg_pm_btn_layout)
        bg_c_layout.addWidget(bg_pm_group)

        # BG Color section
        self._pt_bg_color_section = QGroupBox("Color")
        bg_color_sec_layout = QVBoxLayout(self._pt_bg_color_section)
        bg_color_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg_color_sec_layout.setSpacing(4)

        bg_color_row = QHBoxLayout()
        bg_color_row.addWidget(QLabel("Color:"))
        self._pt_bg_color_btn = QPushButton()
        self._pt_bg_color_btn.setFixedSize(40, 25)
        self._pt_bg_color_btn.setToolTip("Click to pick the background path color")
        update_color_btn(self._pt_bg_color_btn, QColor(tool.bg_color))
        self._pt_bg_color_btn.clicked.connect(self._on_bg_color_pick)
        bg_color_row.addWidget(self._pt_bg_color_btn)
        bg_color_row.addStretch()
        bg_color_sec_layout.addLayout(bg_color_row)

        bg_pal_sep = QFrame()
        bg_pal_sep.setFrameShape(QFrame.Shape.HLine)
        bg_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg_color_sec_layout.addWidget(bg_pal_sep)

        self._pt_bg_color_grid_widget = QWidget()
        self._pt_bg_color_grid_layout = QGridLayout(self._pt_bg_color_grid_widget)
        self._pt_bg_color_grid_layout.setSpacing(3)
        self._pt_bg_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        bg_color_sec_layout.addWidget(self._pt_bg_color_grid_widget)

        bg_c_layout.addWidget(self._pt_bg_color_section)
        self._pt_bg_color_section.setVisible(not is_bg_texture)

        # BG Texture section
        self._pt_bg_texture_section = QGroupBox("Texture")
        bg_tex_sec_layout = QVBoxLayout(self._pt_bg_texture_section)
        bg_tex_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg_tex_sec_layout.setSpacing(4)

        bg_tex_game_row = QHBoxLayout()
        bg_tex_game_row.addWidget(QLabel("Game:"))
        self._pt_bg_tex_game_combo = QComboBox()
        self._pt_bg_tex_game_combo.setMinimumWidth(80)
        self._pt_bg_tex_game_combo.setToolTip("Filter background textures by game/source")
        self._pt_bg_tex_game_combo.currentTextChanged.connect(self._on_bg_tex_filter_changed)
        bg_tex_game_row.addWidget(self._pt_bg_tex_game_combo, stretch=1)
        bg_tex_sec_layout.addLayout(bg_tex_game_row)

        bg_tex_cat_row = QHBoxLayout()
        bg_tex_cat_row.addWidget(QLabel("Category:"))
        self._pt_bg_tex_category_combo = QComboBox()
        self._pt_bg_tex_category_combo.setMinimumWidth(80)
        self._pt_bg_tex_category_combo.setToolTip("Filter background textures by category")
        self._pt_bg_tex_category_combo.currentTextChanged.connect(self._on_bg_tex_filter_changed)
        bg_tex_cat_row.addWidget(self._pt_bg_tex_category_combo, stretch=1)
        bg_tex_sec_layout.addLayout(bg_tex_cat_row)

        bg_tex_scope_row = QHBoxLayout()
        bg_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._pt_bg_tex_scope_combo = make_texture_scope_combo(
            None, self._on_bg_tex_filter_changed,
        )
        bg_tex_scope_row.addWidget(self._pt_bg_tex_scope_combo, stretch=1)
        bg_tex_sec_layout.addLayout(bg_tex_scope_row)

        bg_tex_search_row = QHBoxLayout()
        bg_tex_search_row.addWidget(QLabel("Search:"))
        self._pt_bg_tex_search_edit = QLineEdit()
        self._pt_bg_tex_search_edit.setPlaceholderText("Filter by name...")
        self._pt_bg_tex_search_edit.setToolTip("Type to filter background textures by name")
        self._pt_bg_tex_search_edit.textChanged.connect(self._on_bg_tex_filter_changed)
        bg_tex_search_row.addWidget(self._pt_bg_tex_search_edit, stretch=1)
        bg_tex_sec_layout.addLayout(bg_tex_search_row)

        self._pt_bg_tex_scroll = QScrollArea()
        self._pt_bg_tex_scroll.setWidgetResizable(True)
        self._pt_bg_tex_scroll.setFixedHeight(210)
        bg_tex_grid_container = QWidget()
        self._pt_bg_tex_grid_layout = QGridLayout(bg_tex_grid_container)
        self._pt_bg_tex_grid_layout.setSpacing(4)
        self._pt_bg_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._pt_bg_tex_scroll.setWidget(bg_tex_grid_container)
        bg_tex_sec_layout.addWidget(self._pt_bg_tex_scroll)

        bg_tex_btn_row = QHBoxLayout()
        bg_tex_mgr_btn = QPushButton("Manager...")
        bg_tex_mgr_btn.setToolTip("Open the texture library manager")
        bg_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        bg_tex_btn_row.addWidget(bg_tex_mgr_btn)
        self._pt_bg_tex_expand_btn = QPushButton("Expand")
        self._pt_bg_tex_expand_btn.setCheckable(True)
        self._pt_bg_tex_expand_btn.setToolTip("Show the background texture browser in an expanded sidebar")
        self._pt_bg_tex_expand_btn.clicked.connect(self._on_toggle_bg_texture_sidebar)
        bg_tex_btn_row.addWidget(self._pt_bg_tex_expand_btn)
        bg_tex_sec_layout.addLayout(bg_tex_btn_row)

        bg_tex_sep = QFrame()
        bg_tex_sep.setFrameShape(QFrame.Shape.HLine)
        bg_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg_tex_sec_layout.addWidget(bg_tex_sep)

        bg_tex_zoom_row = QHBoxLayout()
        bg_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._pt_bg_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_tex_zoom_slider.setRange(1, 100)
        self._pt_bg_tex_zoom_slider.setValue(int(tool.bg_texture_zoom * 10))
        self._pt_bg_tex_zoom_slider.setToolTip("Scale the background path texture (0.1x – 10.0x)")
        self._pt_bg_tex_zoom_slider.valueChanged.connect(self._on_pt_bg_tex_zoom_slider)
        bg_tex_zoom_row.addWidget(self._pt_bg_tex_zoom_slider, stretch=1)
        self._pt_bg_tex_zoom_spin = QDoubleSpinBox()
        self._pt_bg_tex_zoom_spin.setRange(0.1, 10.0)
        self._pt_bg_tex_zoom_spin.setSingleStep(0.1)
        self._pt_bg_tex_zoom_spin.setDecimals(2)
        self._pt_bg_tex_zoom_spin.setSuffix("x")
        self._pt_bg_tex_zoom_spin.setValue(tool.bg_texture_zoom)
        self._pt_bg_tex_zoom_spin.setFixedWidth(70)
        self._pt_bg_tex_zoom_spin.setToolTip("Scale the background path texture (0.1x – 10.0x)")
        self._pt_bg_tex_zoom_spin.valueChanged.connect(self._on_pt_bg_tex_zoom_spin)
        bg_tex_zoom_row.addWidget(self._pt_bg_tex_zoom_spin)
        bg_tex_sec_layout.addLayout(bg_tex_zoom_row)

        bg_tex_rot_row = QHBoxLayout()
        bg_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._pt_bg_tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_tex_rotation_slider.setRange(0, 359)
        self._pt_bg_tex_rotation_slider.setValue(int(tool.bg_texture_rotation))
        self._pt_bg_tex_rotation_slider.setToolTip("Rotate the background path texture (0\u00b0 \u2013 359\u00b0)")
        self._pt_bg_tex_rotation_slider.valueChanged.connect(self._on_pt_bg_tex_rot_slider)
        bg_tex_rot_row.addWidget(self._pt_bg_tex_rotation_slider, stretch=1)
        self._pt_bg_tex_rotation_spin = QSpinBox()
        self._pt_bg_tex_rotation_spin.setRange(0, 359)
        self._pt_bg_tex_rotation_spin.setSuffix("\u00b0")
        self._pt_bg_tex_rotation_spin.setWrapping(True)
        self._pt_bg_tex_rotation_spin.setValue(int(tool.bg_texture_rotation))
        self._pt_bg_tex_rotation_spin.setFixedWidth(60)
        self._pt_bg_tex_rotation_spin.setToolTip("Rotate the background path texture (0\u00b0 \u2013 359\u00b0)")
        self._pt_bg_tex_rotation_spin.valueChanged.connect(self._on_pt_bg_tex_rot_spin)
        bg_tex_rot_row.addWidget(self._pt_bg_tex_rotation_spin)
        bg_tex_sec_layout.addLayout(bg_tex_rot_row)

        self._pt_bg_tex_rot_buttons: list[QPushButton] = []
        bg_tex_rot_btn_row = QHBoxLayout()
        bg_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.bg_texture_rotation))
            btn.setToolTip(f"Set background texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_bg_tex_rot_preset(d))
            bg_tex_rot_btn_row.addWidget(btn)
            self._pt_bg_tex_rot_buttons.append(btn)
        bg_tex_rot_btn_row.addStretch()
        bg_tex_sec_layout.addLayout(bg_tex_rot_btn_row)

        bg_c_layout.addWidget(self._pt_bg_texture_section)
        self._pt_bg_texture_section.setVisible(is_bg_texture)

        # BG Width
        self._pt_bg_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_width_slider.setRange(1, 200)  # 0.5-100.0 in 0.5 steps
        self._pt_bg_width_slider.setValue(int(tool.bg_width * 2))
        self._pt_bg_width_slider.setToolTip("Background path width in mm (0.5 – 100.0)")
        self._pt_bg_width_slider.valueChanged.connect(self._on_pt_bg_width_slider)
        bg_w_row = QHBoxLayout()
        bg_w_row.addWidget(QLabel("Width:"))
        bg_w_row.addWidget(self._pt_bg_width_slider, stretch=1)
        self._pt_bg_width_spin = QDoubleSpinBox()
        self._pt_bg_width_spin.setRange(0.5, 100.0)
        self._pt_bg_width_spin.setSingleStep(0.5)
        self._pt_bg_width_spin.setValue(tool.bg_width)
        self._pt_bg_width_spin.setFixedWidth(65)
        self._pt_bg_width_spin.setToolTip("Background path width in mm (0.5 – 100.0)")
        self._pt_bg_width_spin.valueChanged.connect(self._on_pt_bg_width_spin)
        bg_w_row.addWidget(self._pt_bg_width_spin)
        bg_c_layout.addLayout(bg_w_row)

        # BG Line Type
        bg_lt_row = QHBoxLayout()
        bg_lt_row.addWidget(QLabel("Type:"))
        self._pt_bg_line_type_combo = QComboBox()
        self._pt_bg_line_type_combo.addItems(_LINE_TYPES)
        self._pt_bg_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(tool.bg_line_type, "Solid")
        )
        self._pt_bg_line_type_combo.setToolTip("Choose the background line style: Solid, Dashed, or Dotted")
        self._pt_bg_line_type_combo.currentTextChanged.connect(
            self._on_bg_line_type_changed
        )
        bg_lt_row.addWidget(self._pt_bg_line_type_combo, stretch=1)
        bg_c_layout.addLayout(bg_lt_row)

        # BG Dash/Gap
        self._pt_bg_dash_container = QWidget()
        bg_dash_c_layout = QVBoxLayout(self._pt_bg_dash_container)
        bg_dash_c_layout.setContentsMargins(0, 0, 0, 0)

        bg_dash_row = QHBoxLayout()
        bg_dash_row.addWidget(QLabel("Dash:"))
        self._pt_bg_dash_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_dash_slider.setRange(1, 300)  # 0.1-30.0 in 0.1 steps
        self._pt_bg_dash_slider.setValue(max(1, round(tool.bg_dash_length * 10)))
        self._pt_bg_dash_slider.setToolTip("Background dash element length in mm (0.1 – 30.0)")
        self._pt_bg_dash_slider.valueChanged.connect(self._on_pt_bg_dash_slider)
        bg_dash_row.addWidget(self._pt_bg_dash_slider, stretch=1)
        self._pt_bg_dash_spin = QDoubleSpinBox()
        self._pt_bg_dash_spin.setRange(0.1, 30.0)
        self._pt_bg_dash_spin.setSingleStep(0.1)
        self._pt_bg_dash_spin.setDecimals(1)
        self._pt_bg_dash_spin.setValue(tool.bg_dash_length)
        self._pt_bg_dash_spin.setFixedWidth(60)
        self._pt_bg_dash_spin.setToolTip("Background dash element length in mm (0.1 – 30.0)")
        self._pt_bg_dash_spin.valueChanged.connect(self._on_pt_bg_dash_spin)
        bg_dash_row.addWidget(self._pt_bg_dash_spin)
        bg_dash_c_layout.addLayout(bg_dash_row)

        bg_gap_row = QHBoxLayout()
        bg_gap_row.addWidget(QLabel("Gap:"))
        self._pt_bg_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_gap_slider.setRange(1, 300)  # 0.1-30.0 in 0.1 steps
        self._pt_bg_gap_slider.setValue(max(1, round(tool.bg_gap_length * 10)))
        self._pt_bg_gap_slider.setToolTip("Background gap between dash elements in mm (0.1 – 30.0)")
        self._pt_bg_gap_slider.valueChanged.connect(self._on_pt_bg_gap_slider)
        bg_gap_row.addWidget(self._pt_bg_gap_slider, stretch=1)
        self._pt_bg_gap_spin = QDoubleSpinBox()
        self._pt_bg_gap_spin.setRange(0.1, 30.0)
        self._pt_bg_gap_spin.setSingleStep(0.1)
        self._pt_bg_gap_spin.setDecimals(1)
        self._pt_bg_gap_spin.setValue(tool.bg_gap_length)
        self._pt_bg_gap_spin.setFixedWidth(60)
        self._pt_bg_gap_spin.setToolTip("Background gap between dash elements in mm (0.1 – 30.0)")
        self._pt_bg_gap_spin.valueChanged.connect(self._on_pt_bg_gap_spin)
        bg_gap_row.addWidget(self._pt_bg_gap_spin)
        bg_dash_c_layout.addLayout(bg_gap_row)

        bg_cap_row = QHBoxLayout()
        bg_cap_row.addWidget(QLabel("Cap:"))
        self._pt_bg_cap_combo = QComboBox()
        self._pt_bg_cap_combo.addItems(_CAP_TYPES)
        self._pt_bg_cap_combo.setCurrentText(_CAP_REVERSE.get(tool.bg_dash_cap, "Flat"))
        self._pt_bg_cap_combo.setToolTip("Cap style for background dash endpoints: Flat, Round, or Square")
        self._pt_bg_cap_combo.currentTextChanged.connect(self._on_bg_cap_changed)
        bg_cap_row.addWidget(self._pt_bg_cap_combo, stretch=1)
        bg_dash_c_layout.addLayout(bg_cap_row)

        self._pt_bg_dash_container.setEnabled(tool.bg_line_type != "solid")
        bg_c_layout.addWidget(self._pt_bg_dash_container)

        # BG Opacity
        bg_opacity_row = QHBoxLayout()
        bg_opacity_row.addWidget(QLabel("Opacity:"))
        self._pt_bg_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_opacity_slider.setRange(0, 100)
        self._pt_bg_opacity_slider.setValue(round(tool.bg_opacity * 100))
        self._pt_bg_opacity_slider.setToolTip("Background path opacity (0 – 100%)")
        self._pt_bg_opacity_slider.valueChanged.connect(self._on_pt_bg_opacity_slider)
        bg_opacity_row.addWidget(self._pt_bg_opacity_slider, stretch=1)
        self._pt_bg_opacity_spin = QSpinBox()
        self._pt_bg_opacity_spin.setRange(0, 100)
        self._pt_bg_opacity_spin.setSuffix("%")
        self._pt_bg_opacity_spin.setValue(round(tool.bg_opacity * 100))
        self._pt_bg_opacity_spin.setFixedWidth(60)
        self._pt_bg_opacity_spin.setToolTip("Background path opacity (0 – 100%)")
        self._pt_bg_opacity_spin.valueChanged.connect(self._on_pt_bg_opacity_spin)
        bg_opacity_row.addWidget(self._pt_bg_opacity_spin)
        bg_c_layout.addLayout(bg_opacity_row)

        # BG Hardness — directly below Opacity.
        bg_hardness_row = QHBoxLayout()
        bg_hardness_row.addWidget(QLabel("Hardness:"))
        self._pt_bg_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg_hardness_slider.setRange(0, 100)
        self._pt_bg_hardness_slider.setValue(round(float(getattr(tool, "bg_hardness", 1.0)) * 100))
        self._pt_bg_hardness_slider.setToolTip(
            "Background path outer-edge hardness — 100% = crisp, lower = feathered halo."
        )
        self._pt_bg_hardness_slider.valueChanged.connect(self._on_pt_bg_hardness_slider)
        bg_hardness_row.addWidget(self._pt_bg_hardness_slider, stretch=1)
        self._pt_bg_hardness_spin = QSpinBox()
        self._pt_bg_hardness_spin.setRange(0, 100)
        self._pt_bg_hardness_spin.setSuffix("%")
        self._pt_bg_hardness_spin.setValue(round(float(getattr(tool, "bg_hardness", 1.0)) * 100))
        self._pt_bg_hardness_spin.setFixedWidth(60)
        self._pt_bg_hardness_spin.setToolTip("Background path outer-edge hardness (0 = soft, 100 = crisp)")
        self._pt_bg_hardness_spin.valueChanged.connect(self._on_pt_bg_hardness_spin)
        bg_hardness_row.addWidget(self._pt_bg_hardness_spin)
        bg_c_layout.addLayout(bg_hardness_row)

        # Render-as-ring toggle: draws bg as a ring (bg stroke minus fg
        # stroke) so a semi-transparent main line does not reveal the
        # full-opacity bg underneath — only the exposed outer band stays.
        self._pt_bg_as_ring_cb = QCheckBox("Render as Ring")
        self._pt_bg_as_ring_cb.setChecked(bool(getattr(tool, "bg_as_ring", False)))
        self._pt_bg_as_ring_cb.setToolTip(
            "When enabled, the background is drawn as a ring — the main line's\n"
            "footprint is subtracted from the bg stroke so a semi-transparent\n"
            "main line does not reveal the bg color underneath.\n"
            "Solid lines only (no dashes / textures / jitter)."
        )
        self._pt_bg_as_ring_cb.toggled.connect(self._on_pt_bg_as_ring_toggled)
        bg_c_layout.addWidget(self._pt_bg_as_ring_cb)

        self._pt_bg_container.setEnabled(tool.bg_enabled)
        bg_gl.addWidget(self._pt_bg_container)

        # --- BG2 + BG3: full-fledged containers, mutually exclusive with
        # BG1 via the tab buttons above (one tab = one visible container).
        self._pt_bg2_container = self._build_pt_bg2_widgets(widget, tool)
        bg_gl.addWidget(self._pt_bg2_container)

        self._pt_bg3_container = self._build_pt_bg3_widgets(widget, tool)
        bg_gl.addWidget(self._pt_bg3_container)

        # Default tab = BG 1.  The sync helper enables tab buttons based
        # on bg*_enabled and hides the two inactive containers.
        self._pt_sync_bg_tabs()

        layout.addWidget(bg_group)

        # ===== Random group =====
        random_group = QGroupBox("Random")
        random_gl = QVBoxLayout(random_group)
        random_gl.setContentsMargins(6, 4, 6, 4)
        random_gl.setSpacing(4)

        self._pt_random_cb = QCheckBox("Enable Random")
        self._pt_random_cb.setChecked(tool.random)
        self._pt_random_cb.setToolTip("Add organic waviness to the path via random control-point displacement")
        self._pt_random_cb.toggled.connect(self._on_random_toggled)
        random_gl.addWidget(self._pt_random_cb)

        self._pt_random_container = QWidget()
        random_c_layout = QVBoxLayout(self._pt_random_container)
        random_c_layout.setContentsMargins(0, 0, 0, 0)

        # Amplitude: slider + spin inline (0.0 - 50.0, step 0.5)
        amp_row = QHBoxLayout()
        amp_row.addWidget(QLabel("Amplitude:"))
        self._pt_amp_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_amp_slider.setRange(0, 100)  # 0.0 - 50.0 in 0.5 steps
        self._pt_amp_slider.setValue(round(tool.random_amplitude / 0.5))
        self._pt_amp_slider.setToolTip("Maximum perpendicular waviness of the path in mm (0.0 – 50.0)")
        self._pt_amp_slider.valueChanged.connect(self._on_amp_slider)
        amp_row.addWidget(self._pt_amp_slider, stretch=1)
        self._pt_amp_spin = QDoubleSpinBox()
        self._pt_amp_spin.setRange(0.0, 50.0)
        self._pt_amp_spin.setSingleStep(0.5)
        self._pt_amp_spin.setValue(tool.random_amplitude)
        self._pt_amp_spin.setFixedWidth(65)
        self._pt_amp_spin.setToolTip("Maximum perpendicular waviness of the path in mm (0.0 – 50.0)")
        self._pt_amp_spin.valueChanged.connect(self._on_amp_spin)
        amp_row.addWidget(self._pt_amp_spin)
        random_c_layout.addLayout(amp_row)

        # Offset: slider + spin inline (-100.0 - 100.0, step 0.5)
        offset_row = QHBoxLayout()
        offset_row.addWidget(QLabel("Offset:"))
        self._pt_offset_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_offset_slider.setRange(0, 200)  # 0.0 - 100.0 in 0.5 steps
        self._pt_offset_slider.setValue(round(tool.random_offset / 0.5))
        self._pt_offset_slider.setToolTip("Perpendicular offset of the entire path from center-to-center (0.0 – 100.0)")
        self._pt_offset_slider.valueChanged.connect(self._on_offset_slider)
        offset_row.addWidget(self._pt_offset_slider, stretch=1)
        self._pt_offset_spin = QDoubleSpinBox()
        self._pt_offset_spin.setRange(0.0, 100.0)
        self._pt_offset_spin.setSingleStep(0.5)
        self._pt_offset_spin.setValue(tool.random_offset)
        self._pt_offset_spin.setFixedWidth(65)
        self._pt_offset_spin.setToolTip("Perpendicular offset of the entire path from center-to-center (0.0 – 100.0)")
        self._pt_offset_spin.valueChanged.connect(self._on_offset_spin)
        offset_row.addWidget(self._pt_offset_spin)
        random_c_layout.addLayout(offset_row)

        # Distance: slider + spin inline (0.0 - 1.0, step 0.05)
        dist_row = QHBoxLayout()
        dist_row.addWidget(QLabel("Distance:"))
        self._pt_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_dist_slider.setRange(0, 100)  # 0.00 - 1.00 in 0.01 steps
        self._pt_dist_slider.setValue(int(tool.random_distance * 100))
        self._pt_dist_slider.setToolTip("Fraction of the path length used for random control-point placement (0.0 – 1.0)")
        self._pt_dist_slider.valueChanged.connect(self._on_dist_slider)
        dist_row.addWidget(self._pt_dist_slider, stretch=1)
        self._pt_dist_spin = QDoubleSpinBox()
        self._pt_dist_spin.setRange(0.0, 1.0)
        self._pt_dist_spin.setSingleStep(0.05)
        self._pt_dist_spin.setDecimals(2)
        self._pt_dist_spin.setValue(tool.random_distance)
        self._pt_dist_spin.setFixedWidth(65)
        self._pt_dist_spin.setToolTip("Fraction of the path length used for random control-point placement (0.0 – 1.0)")
        self._pt_dist_spin.valueChanged.connect(self._on_dist_spin)
        dist_row.addWidget(self._pt_dist_spin)
        random_c_layout.addLayout(dist_row)

        # Endpoint: slider + spin inline (0.0 - 100.0, step 0.5)
        endpoint_row = QHBoxLayout()
        endpoint_row.addWidget(QLabel("Endpoint:"))
        self._pt_endpoint_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_endpoint_slider.setRange(0, 1000)  # 0.0 - 100.0 in 0.1 steps
        self._pt_endpoint_slider.setValue(int(tool.random_endpoint * 10))
        self._pt_endpoint_slider.setToolTip("Random displacement of path endpoints in mm (0.0 – 100.0)")
        self._pt_endpoint_slider.valueChanged.connect(self._on_endpoint_slider)
        endpoint_row.addWidget(self._pt_endpoint_slider, stretch=1)
        self._pt_endpoint_spin = QDoubleSpinBox()
        self._pt_endpoint_spin.setRange(0.0, 100.0)
        self._pt_endpoint_spin.setSingleStep(0.5)
        self._pt_endpoint_spin.setValue(tool.random_endpoint)
        self._pt_endpoint_spin.setFixedWidth(65)
        self._pt_endpoint_spin.setToolTip("Random displacement of path endpoints in mm (0.0 – 100.0)")
        self._pt_endpoint_spin.valueChanged.connect(self._on_endpoint_spin)
        endpoint_row.addWidget(self._pt_endpoint_spin)
        random_c_layout.addLayout(endpoint_row)

        # Jitter: slider + spin inline (0.0 - 10.0, step 0.1)
        jitter_row = QHBoxLayout()
        jitter_row.addWidget(QLabel("Jitter:"))
        self._pt_jitter_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_jitter_slider.setRange(0, 100)  # 0.0 - 10.0 in 0.1 steps
        self._pt_jitter_slider.setValue(round(tool.random_jitter * 10))
        self._pt_jitter_slider.setToolTip("Random noise added to each control point position (0.0 – 10.0)")
        self._pt_jitter_slider.valueChanged.connect(self._on_jitter_slider)
        jitter_row.addWidget(self._pt_jitter_slider, stretch=1)
        self._pt_jitter_spin = QDoubleSpinBox()
        self._pt_jitter_spin.setRange(0.0, 10.0)
        self._pt_jitter_spin.setSingleStep(0.1)
        self._pt_jitter_spin.setDecimals(1)
        self._pt_jitter_spin.setValue(tool.random_jitter)
        self._pt_jitter_spin.setFixedWidth(65)
        self._pt_jitter_spin.setToolTip("Random noise added to each control point position (0.0 – 10.0)")
        self._pt_jitter_spin.valueChanged.connect(self._on_jitter_spin)
        jitter_row.addWidget(self._pt_jitter_spin)
        random_c_layout.addLayout(jitter_row)

        self._pt_random_container.setEnabled(tool.random)
        random_gl.addWidget(self._pt_random_container)

        layout.addWidget(random_group)

        # Initialize palette
        ensure_default_palette()
        self._pt_refresh_palette_combo()
        self._pt_palette_combo.currentTextChanged.connect(self._pt_on_palette_changed)
        idx = self._pt_palette_combo.findText("Default")
        if idx >= 0:
            self._pt_palette_combo.setCurrentIndex(idx)
        else:
            self._pt_on_palette_changed(self._pt_palette_combo.currentText())

        # Initialize texture browsers
        self._refresh_texture_browser()
        self._refresh_bg_texture_browser()

        # ===== Shadow group =====
        shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        layer = self._get_layer()

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._shadow_cb.setToolTip("Add a drop or inner shadow to the path layer")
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
        self._shadow_type_combo.setToolTip("Outer: drop shadow outside the layer; Inner: shadow inside the edges")
        self._shadow_type_combo.currentTextChanged.connect(self._on_shadow_type)
        st_row.addWidget(self._shadow_type_combo, 1)
        sc_layout.addLayout(st_row)

        # Color
        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Color:"))
        self._shadow_color_btn = QPushButton()
        self._shadow_color_btn.setFixedSize(40, 25)
        self._shadow_color_btn.setToolTip("Click to pick the shadow color")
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
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0.0 – 1.0)")
        self._shadow_opacity_slider.valueChanged.connect(self._on_shadow_opacity_slider)
        so_row.addWidget(self._shadow_opacity_slider, 1)
        self._shadow_opacity_spin = QSpinBox()
        self._shadow_opacity_spin.setRange(0, 100)
        self._shadow_opacity_spin.setSuffix("%")
        self._shadow_opacity_spin.setFixedWidth(65)
        self._shadow_opacity_spin.setValue(int(round((layer.shadow_opacity if layer else 0.5) * 100)))
        self._shadow_opacity_spin.setToolTip("Shadow opacity (0 – 100%)")
        self._shadow_opacity_spin.valueChanged.connect(self._on_shadow_opacity_spin)
        so_row.addWidget(self._shadow_opacity_spin)
        sc_layout.addLayout(so_row)

        # Angle
        sa_row = QHBoxLayout()
        sa_row.addWidget(QLabel("Angle:"))
        self._shadow_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_angle_slider.setRange(0, 360)
        self._shadow_angle_slider.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_slider.setToolTip("Direction the shadow falls (0° – 360°)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("°")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_spin.setToolTip("Direction the shadow falls (0° – 360°)")
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(layer.shadow_distance if layer else 5))
        self._shadow_dist_slider.setToolTip("How far the shadow is offset from the layer (0 – 50)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setFixedWidth(60)
        self._shadow_dist_spin.setValue(layer.shadow_distance if layer else 5.0)
        self._shadow_dist_spin.setToolTip("How far the shadow is offset from the layer (0 – 50)")
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_slider.setToolTip("Expand the shadow before blurring — hardens the edge (0 – 100%)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_spin.setToolTip("Expand the shadow before blurring — hardens the edge (0 – 100%)")
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(layer.shadow_size if layer else 5))
        self._shadow_size_slider.setToolTip("Blur radius of the shadow (0 – 50)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setFixedWidth(60)
        self._shadow_size_spin.setValue(layer.shadow_size if layer else 5.0)
        self._shadow_size_spin.setToolTip("Blur radius of the shadow (0 – 50)")
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(layer.shadow_enabled if layer else False)
        layout.addWidget(shadow_group)

        # ===== Bevel && Emboss group =====
        self._build_p_bevel_group(layout)

        # Keep Mode buttons in sync when tool toggles mode via V key
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._path_tool:
            return
        btn_id = 1 if self._path_tool.mode == "select" else 0
        self._pt_mode_group.blockSignals(True)
        btn = self._pt_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._pt_mode_group.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: force FG + BG Paint-Mode buttons and the
        Color/Texture groups into a state consistent with the tool."""
        if not self._path_tool or not hasattr(self, "_pt_paint_mode_group"):
            return
        tool = self._path_tool
        # FG Paint Mode
        is_tex = bool(getattr(tool, "texture_id", ""))
        self._pt_paint_mode_group.blockSignals(True)
        b = self._pt_paint_mode_group.button(1 if is_tex else 0)
        if b:
            b.setChecked(True)
        self._pt_paint_mode_group.blockSignals(False)
        if hasattr(self, "_pt_color_group"):
            self._pt_color_group.setVisible(not is_tex)
        if hasattr(self, "_pt_texture_group"):
            self._pt_texture_group.setVisible(is_tex)
        # BG Paint Mode
        if hasattr(self, "_pt_bg_paint_mode_group"):
            is_bg_tex = bool(getattr(tool, "bg_texture_id", ""))
            self._pt_bg_paint_mode_group.blockSignals(True)
            bb = self._pt_bg_paint_mode_group.button(1 if is_bg_tex else 0)
            if bb:
                bb.setChecked(True)
            self._pt_bg_paint_mode_group.blockSignals(False)
            if hasattr(self, "_pt_bg_color_section"):
                self._pt_bg_color_section.setVisible(not is_bg_tex)
            if hasattr(self, "_pt_bg_texture_section"):
                self._pt_bg_texture_section.setVisible(is_bg_tex)
        # BG2 Paint Mode
        if hasattr(self, "_pt_bg2_paint_mode_group"):
            is_bg2_tex = bool(getattr(tool, "bg2_texture_id", ""))
            self._pt_bg2_paint_mode_group.blockSignals(True)
            bb2 = self._pt_bg2_paint_mode_group.button(1 if is_bg2_tex else 0)
            if bb2:
                bb2.setChecked(True)
            self._pt_bg2_paint_mode_group.blockSignals(False)
            if hasattr(self, "_pt_bg2_color_section"):
                self._pt_bg2_color_section.setVisible(not is_bg2_tex)
            if hasattr(self, "_pt_bg2_texture_section"):
                self._pt_bg2_texture_section.setVisible(is_bg2_tex)
        # BG3 Paint Mode
        if hasattr(self, "_pt_bg3_paint_mode_group"):
            is_bg3_tex = bool(getattr(tool, "bg3_texture_id", ""))
            self._pt_bg3_paint_mode_group.blockSignals(True)
            bb3 = self._pt_bg3_paint_mode_group.button(1 if is_bg3_tex else 0)
            if bb3:
                bb3.setChecked(True)
            self._pt_bg3_paint_mode_group.blockSignals(False)
            if hasattr(self, "_pt_bg3_color_section"):
                self._pt_bg3_color_section.setVisible(not is_bg3_tex)
            if hasattr(self, "_pt_bg3_texture_section"):
                self._pt_bg3_texture_section.setVisible(is_bg3_tex)

    def close_sidebar(self) -> None:
        """Hide all path sidebars and uncheck their expand buttons."""
        if self._pp_preset_sidebar:
            self._pp_preset_sidebar.hide()
        try:
            if hasattr(self, "_pp_expand_btn"):
                self._pp_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._pt_texture_sidebar:
            self._pt_texture_sidebar.hide()
        try:
            if hasattr(self, "_pt_tex_expand_btn"):
                self._pt_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._pt_bg_texture_sidebar:
            self._pt_bg_texture_sidebar.hide()
        try:
            if hasattr(self, "_pt_bg_tex_expand_btn"):
                self._pt_bg_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._pt_bg2_texture_sidebar:
            self._pt_bg2_texture_sidebar.hide()
        try:
            if hasattr(self, "_pt_bg2_tex_expand_btn"):
                self._pt_bg2_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._pt_bg3_texture_sidebar:
            self._pt_bg3_texture_sidebar.hide()
        try:
            if hasattr(self, "_pt_bg3_tex_expand_btn"):
                self._pt_bg3_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Selection sync ---

    def _on_selection_changed(self, obj) -> None:
        if obj:
            self._sync_widgets_from_object(obj)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh called by the dock on tool-reactivation /
        layer-change.  Resyncs widgets from the currently selected PathObject
        when one exists."""
        tool = self._path_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        """Sync all widgets and tool properties from a selected PathObject."""
        tool = self._path_tool
        if tool is None:
            return

        # Safety-net: copy every dataclass field from obj → tool so no
        # style field is forgotten when a new one is added to the model.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(obj, tool)

        # Update tool properties
        tool.color = obj.color
        tool.width = obj.width
        tool.line_type = obj.line_type
        tool.dash_length = obj.dash_length
        tool.gap_length = obj.gap_length
        tool.dash_cap = obj.dash_cap
        tool.texture_id = obj.texture_id
        tool.texture_zoom = obj.texture_zoom
        tool.texture_rotation = obj.texture_rotation
        tool.bg_enabled = obj.bg_enabled
        tool.bg_color = obj.bg_color
        tool.bg_width = obj.bg_width
        tool.bg_line_type = obj.bg_line_type
        tool.bg_dash_length = obj.bg_dash_length
        tool.bg_gap_length = obj.bg_gap_length
        tool.bg_dash_cap = obj.bg_dash_cap
        tool.bg_texture_id = obj.bg_texture_id
        tool.bg_texture_zoom = obj.bg_texture_zoom
        tool.bg_texture_rotation = obj.bg_texture_rotation
        tool.bg_opacity = obj.bg_opacity
        tool.bg2_opacity = float(getattr(obj, "bg2_opacity", 1.0))
        tool.bg3_opacity = float(getattr(obj, "bg3_opacity", 1.0))
        tool.bg_as_ring = bool(getattr(obj, "bg_as_ring", False))
        tool.bg2_as_ring = bool(getattr(obj, "bg2_as_ring", False))
        tool.bg3_as_ring = bool(getattr(obj, "bg3_as_ring", False))
        tool.random = obj.random
        tool.random_amplitude = obj.random_amplitude
        tool.random_distance = obj.random_distance
        tool.random_endpoint = obj.random_endpoint
        tool.random_jitter = obj.random_jitter
        tool.random_offset = obj.random_offset
        tool.opacity = obj.opacity

        # Paint mode
        is_texture = bool(obj.texture_id)
        self._pt_paint_mode_group.blockSignals(True)
        btn = self._pt_paint_mode_group.button(1 if is_texture else 0)
        if btn:
            btn.setChecked(True)
        self._pt_paint_mode_group.blockSignals(False)
        self._pt_color_group.setVisible(not is_texture)
        self._pt_texture_group.setVisible(is_texture)

        # Color
        update_color_btn(self._pt_color_btn, QColor(obj.color))

        # Width
        self._pt_width_slider.blockSignals(True)
        self._pt_width_slider.setValue(int(obj.width * 2))
        self._pt_width_slider.blockSignals(False)
        self._pt_width_spin.blockSignals(True)
        self._pt_width_spin.setValue(obj.width)
        self._pt_width_spin.blockSignals(False)

        # Line type
        self._pt_line_type_combo.blockSignals(True)
        self._pt_line_type_combo.setCurrentText(_LINE_TYPE_REVERSE.get(obj.line_type, "Solid"))
        self._pt_line_type_combo.blockSignals(False)
        self._pt_dash_container.setEnabled(obj.line_type != "solid")

        self._pt_dash_slider.blockSignals(True)
        self._pt_dash_slider.setValue(max(1, round(obj.dash_length * 10)))
        self._pt_dash_slider.blockSignals(False)
        self._pt_dash_spin.blockSignals(True)
        self._pt_dash_spin.setValue(obj.dash_length)
        self._pt_dash_spin.blockSignals(False)

        self._pt_gap_slider.blockSignals(True)
        self._pt_gap_slider.setValue(max(1, round(obj.gap_length * 10)))
        self._pt_gap_slider.blockSignals(False)
        self._pt_gap_spin.blockSignals(True)
        self._pt_gap_spin.setValue(obj.gap_length)
        self._pt_gap_spin.blockSignals(False)

        self._pt_cap_combo.blockSignals(True)
        self._pt_cap_combo.setCurrentText(_CAP_REVERSE.get(obj.dash_cap, "Flat"))
        self._pt_cap_combo.blockSignals(False)

        # Texture
        if is_texture:
            self._pt_tex_zoom_slider.blockSignals(True)
            self._pt_tex_zoom_slider.setValue(int(obj.texture_zoom * 10))
            self._pt_tex_zoom_slider.blockSignals(False)
            self._pt_tex_zoom_spin.blockSignals(True)
            self._pt_tex_zoom_spin.setValue(obj.texture_zoom)
            self._pt_tex_zoom_spin.blockSignals(False)

            self._pt_tex_rotation_slider.blockSignals(True)
            self._pt_tex_rotation_slider.setValue(int(obj.texture_rotation))
            self._pt_tex_rotation_slider.blockSignals(False)
            self._pt_tex_rotation_spin.blockSignals(True)
            self._pt_tex_rotation_spin.setValue(int(obj.texture_rotation))
            self._pt_tex_rotation_spin.blockSignals(False)
            self._sync_pt_tex_rot_buttons(int(obj.texture_rotation))
            # Update FG texture browser selection
            self._selected_browser_texture = None
            for tex in self._texture_catalog.textures:
                if tex.id == obj.texture_id:
                    self._selected_browser_texture = tex
                    break
            self._update_texture_selection()
        else:
            # Clear FG texture selection when in color mode
            self._selected_browser_texture = None
            self._update_texture_selection()

        # Background path
        self._pt_bg_cb.blockSignals(True)
        self._pt_bg_cb.setChecked(obj.bg_enabled)
        self._pt_bg_cb.blockSignals(False)
        self._pt_bg_container.setEnabled(obj.bg_enabled)

        update_color_btn(self._pt_bg_color_btn, QColor(obj.bg_color))

        self._pt_bg_width_slider.blockSignals(True)
        self._pt_bg_width_slider.setValue(int(obj.bg_width * 2))
        self._pt_bg_width_slider.blockSignals(False)
        self._pt_bg_width_spin.blockSignals(True)
        self._pt_bg_width_spin.setValue(obj.bg_width)
        self._pt_bg_width_spin.blockSignals(False)

        self._pt_bg_line_type_combo.blockSignals(True)
        self._pt_bg_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(obj.bg_line_type, "Solid")
        )
        self._pt_bg_line_type_combo.blockSignals(False)
        self._pt_bg_dash_container.setEnabled(obj.bg_line_type != "solid")

        self._pt_bg_dash_slider.blockSignals(True)
        self._pt_bg_dash_slider.setValue(max(1, round(obj.bg_dash_length * 10)))
        self._pt_bg_dash_slider.blockSignals(False)
        self._pt_bg_dash_spin.blockSignals(True)
        self._pt_bg_dash_spin.setValue(obj.bg_dash_length)
        self._pt_bg_dash_spin.blockSignals(False)

        self._pt_bg_gap_slider.blockSignals(True)
        self._pt_bg_gap_slider.setValue(max(1, round(obj.bg_gap_length * 10)))
        self._pt_bg_gap_slider.blockSignals(False)
        self._pt_bg_gap_spin.blockSignals(True)
        self._pt_bg_gap_spin.setValue(obj.bg_gap_length)
        self._pt_bg_gap_spin.blockSignals(False)

        self._pt_bg_cap_combo.blockSignals(True)
        self._pt_bg_cap_combo.setCurrentText(_CAP_REVERSE.get(obj.bg_dash_cap, "Flat"))
        self._pt_bg_cap_combo.blockSignals(False)

        # BG Texture
        is_bg_texture = bool(obj.bg_texture_id)
        if is_bg_texture:
            self._pt_bg_paint_mode_group.blockSignals(True)
            self._pt_bg_paint_mode_group.button(1).setChecked(True)
            self._pt_bg_paint_mode_group.blockSignals(False)
        else:
            self._pt_bg_paint_mode_group.blockSignals(True)
            self._pt_bg_paint_mode_group.button(0).setChecked(True)
            self._pt_bg_paint_mode_group.blockSignals(False)
        self._pt_bg_color_section.setVisible(not is_bg_texture)
        self._pt_bg_texture_section.setVisible(is_bg_texture)
        if is_bg_texture:
            self._pt_bg_tex_zoom_slider.blockSignals(True)
            self._pt_bg_tex_zoom_slider.setValue(int(obj.bg_texture_zoom * 10))
            self._pt_bg_tex_zoom_slider.blockSignals(False)
            self._pt_bg_tex_zoom_spin.blockSignals(True)
            self._pt_bg_tex_zoom_spin.setValue(obj.bg_texture_zoom)
            self._pt_bg_tex_zoom_spin.blockSignals(False)
            self._pt_bg_tex_rotation_slider.blockSignals(True)
            self._pt_bg_tex_rotation_slider.setValue(int(obj.bg_texture_rotation))
            self._pt_bg_tex_rotation_slider.blockSignals(False)
            self._pt_bg_tex_rotation_spin.blockSignals(True)
            self._pt_bg_tex_rotation_spin.setValue(int(obj.bg_texture_rotation))
            self._pt_bg_tex_rotation_spin.blockSignals(False)
            for btn in self._pt_bg_tex_rot_buttons:
                btn.setChecked(int(btn.text()) == int(obj.bg_texture_rotation))
            # Update BG texture browser selection
            self._selected_bg_browser_texture = None
            for tex in self._texture_catalog.textures:
                if tex.id == obj.bg_texture_id:
                    self._selected_bg_browser_texture = tex
                    break
            self._update_bg_texture_selection()
        else:
            # Clear BG texture selection when in color mode
            self._selected_bg_browser_texture = None
            self._update_bg_texture_selection()

        # Random
        self._pt_random_cb.blockSignals(True)
        self._pt_random_cb.setChecked(obj.random)
        self._pt_random_cb.blockSignals(False)
        self._pt_random_container.setEnabled(obj.random)

        self._pt_amp_slider.blockSignals(True)
        self._pt_amp_slider.setValue(round(obj.random_amplitude / 0.5))
        self._pt_amp_slider.blockSignals(False)
        self._pt_amp_spin.blockSignals(True)
        self._pt_amp_spin.setValue(obj.random_amplitude)
        self._pt_amp_spin.blockSignals(False)

        self._pt_dist_slider.blockSignals(True)
        self._pt_dist_slider.setValue(int(obj.random_distance * 100))
        self._pt_dist_slider.blockSignals(False)
        self._pt_dist_spin.blockSignals(True)
        self._pt_dist_spin.setValue(obj.random_distance)
        self._pt_dist_spin.blockSignals(False)

        self._pt_endpoint_slider.blockSignals(True)
        self._pt_endpoint_slider.setValue(int(obj.random_endpoint * 10))
        self._pt_endpoint_slider.blockSignals(False)
        self._pt_endpoint_spin.blockSignals(True)
        self._pt_endpoint_spin.setValue(obj.random_endpoint)
        self._pt_endpoint_spin.blockSignals(False)

        self._pt_offset_slider.blockSignals(True)
        self._pt_offset_slider.setValue(round(obj.random_offset / 0.5))
        self._pt_offset_slider.blockSignals(False)
        self._pt_offset_spin.blockSignals(True)
        self._pt_offset_spin.setValue(obj.random_offset)
        self._pt_offset_spin.blockSignals(False)

        self._pt_jitter_slider.blockSignals(True)
        self._pt_jitter_slider.setValue(round(obj.random_jitter * 10))
        self._pt_jitter_slider.blockSignals(False)
        self._pt_jitter_spin.blockSignals(True)
        self._pt_jitter_spin.setValue(obj.random_jitter)
        self._pt_jitter_spin.blockSignals(False)

        # Opacity
        self._pt_opacity_slider.blockSignals(True)
        self._pt_opacity_slider.setValue(round(obj.opacity * 100))
        self._pt_opacity_slider.blockSignals(False)
        self._pt_opacity_spin.blockSignals(True)
        self._pt_opacity_spin.setValue(round(obj.opacity * 100))
        self._pt_opacity_spin.blockSignals(False)

        # BG Opacity
        self._pt_bg_opacity_slider.blockSignals(True)
        self._pt_bg_opacity_slider.setValue(round(obj.bg_opacity * 100))
        self._pt_bg_opacity_slider.blockSignals(False)
        self._pt_bg_opacity_spin.blockSignals(True)
        self._pt_bg_opacity_spin.setValue(round(obj.bg_opacity * 100))
        self._pt_bg_opacity_spin.blockSignals(False)

        # BG2 Opacity — was previously missing from the sync, which made
        # the BG2 slider always show the TOOL value instead of the selected
        # object's value.  When the user then dragged it, the EditPathCommand
        # overwrote the per-object bg2_opacity across subsequent selections
        # → gave the impression one slider was affecting "all paths".
        bg2_op = int(round(float(getattr(obj, "bg2_opacity", 1.0)) * 100))
        self._pt_bg2_opacity_slider.blockSignals(True)
        self._pt_bg2_opacity_slider.setValue(bg2_op)
        self._pt_bg2_opacity_slider.blockSignals(False)
        self._pt_bg2_opacity_spin.blockSignals(True)
        self._pt_bg2_opacity_spin.setValue(bg2_op)
        self._pt_bg2_opacity_spin.blockSignals(False)

        # Ring toggles
        if hasattr(self, "_pt_bg_as_ring_cb"):
            self._pt_bg_as_ring_cb.blockSignals(True)
            self._pt_bg_as_ring_cb.setChecked(bool(getattr(obj, "bg_as_ring", False)))
            self._pt_bg_as_ring_cb.blockSignals(False)
        if hasattr(self, "_pt_bg2_as_ring_cb"):
            self._pt_bg2_as_ring_cb.blockSignals(True)
            self._pt_bg2_as_ring_cb.setChecked(bool(getattr(obj, "bg2_as_ring", False)))
            self._pt_bg2_as_ring_cb.blockSignals(False)

        # Hardness (FG + BG)
        if hasattr(self, "_pt_hardness_slider"):
            hv = round(float(getattr(obj, "hardness", 1.0)) * 100)
            self._pt_hardness_slider.blockSignals(True)
            self._pt_hardness_slider.setValue(hv)
            self._pt_hardness_slider.blockSignals(False)
            self._pt_hardness_spin.blockSignals(True)
            self._pt_hardness_spin.setValue(hv)
            self._pt_hardness_spin.blockSignals(False)
        if hasattr(self, "_pt_bg_hardness_slider"):
            bhv = round(float(getattr(obj, "bg_hardness", 1.0)) * 100)
            self._pt_bg_hardness_slider.blockSignals(True)
            self._pt_bg_hardness_slider.setValue(bhv)
            self._pt_bg_hardness_slider.blockSignals(False)
            self._pt_bg_hardness_spin.blockSignals(True)
            self._pt_bg_hardness_spin.setValue(bhv)
            self._pt_bg_hardness_spin.blockSignals(False)

        # BG2 Select-pickup sync — the entire BG2 sub-group was NOT
        # refreshed before, so picking up a two-background path left all
        # BG2 widgets (colour button, width, line-type, dash/gap, cap,
        # texture zoom/rotation, hardness, paint mode) at their
        # previous values and subsequent painting did NOT reproduce the
        # picked style.
        bg2_enabled = bool(getattr(obj, "bg2_enabled", False))
        if hasattr(self, "_pt_num_bg_combo"):
            self._pt_num_bg_combo.blockSignals(True)
            self._pt_num_bg_combo.setCurrentText("2" if bg2_enabled else "1")
            self._pt_num_bg_combo.blockSignals(False)
        # BG container visibility is driven by the BG tab buttons; the
        # sync helper at the end of this method reads the tool-state and
        # applies enable-mask + exclusive visibility in one place.
        # Paint-mode + colour/texture sub-group visibility
        bg2_is_tex = bool(getattr(obj, "bg2_texture_id", ""))
        if hasattr(self, "_pt_bg2_paint_mode_group"):
            self._pt_bg2_paint_mode_group.blockSignals(True)
            bg2_pm_btn = self._pt_bg2_paint_mode_group.button(
                1 if bg2_is_tex else 0,
            )
            if bg2_pm_btn is not None:
                bg2_pm_btn.setChecked(True)
            self._pt_bg2_paint_mode_group.blockSignals(False)
        if hasattr(self, "_pt_bg2_color_section"):
            self._pt_bg2_color_section.setVisible(not bg2_is_tex)
        if hasattr(self, "_pt_bg2_texture_section"):
            self._pt_bg2_texture_section.setVisible(bg2_is_tex)
        if hasattr(self, "_pt_bg2_color_btn"):
            try:
                update_color_btn(
                    self._pt_bg2_color_btn,
                    QColor(getattr(obj, "bg2_color", "#000000")),
                )
            except Exception:
                pass
        # Width / line type / dash length / gap length / cap combo
        if hasattr(self, "_pt_bg2_width_slider"):
            w = float(getattr(obj, "bg2_width", 1.0))
            self._pt_bg2_width_slider.blockSignals(True)
            self._pt_bg2_width_slider.setValue(int(round(w * 2)))
            self._pt_bg2_width_slider.blockSignals(False)
        if hasattr(self, "_pt_bg2_width_spin"):
            self._pt_bg2_width_spin.blockSignals(True)
            self._pt_bg2_width_spin.setValue(float(getattr(obj, "bg2_width", 1.0)))
            self._pt_bg2_width_spin.blockSignals(False)
        if hasattr(self, "_pt_bg2_line_type_combo"):
            self._pt_bg2_line_type_combo.blockSignals(True)
            self._pt_bg2_line_type_combo.setCurrentText(
                str(getattr(obj, "bg2_line_type", "solid")).capitalize(),
            )
            self._pt_bg2_line_type_combo.blockSignals(False)
        for slider_name, spin_name, attr in (
            ("_pt_bg2_dash_slider", "_pt_bg2_dash_spin", "bg2_dash_length"),
            ("_pt_bg2_gap_slider", "_pt_bg2_gap_spin", "bg2_gap_length"),
        ):
            val = float(getattr(obj, attr, 1.0))
            sld = getattr(self, slider_name, None)
            spn = getattr(self, spin_name, None)
            if sld is not None:
                sld.blockSignals(True)
                try:
                    sld.setValue(int(round(val * 2)))
                except Exception:
                    pass
                sld.blockSignals(False)
            if spn is not None:
                spn.blockSignals(True)
                try:
                    spn.setValue(val)
                except Exception:
                    pass
                spn.blockSignals(False)
        if hasattr(self, "_pt_bg2_cap_combo"):
            self._pt_bg2_cap_combo.blockSignals(True)
            self._pt_bg2_cap_combo.setCurrentText(
                _CAP_REVERSE.get(getattr(obj, "bg2_dash_cap", "flat"), "Flat"),
            )
            self._pt_bg2_cap_combo.blockSignals(False)
        # Texture zoom / rotation
        if hasattr(self, "_pt_bg2_tex_zoom_slider"):
            tz = float(getattr(obj, "bg2_texture_zoom", 1.0))
            self._pt_bg2_tex_zoom_slider.blockSignals(True)
            self._pt_bg2_tex_zoom_slider.setValue(int(round(tz * 10)))
            self._pt_bg2_tex_zoom_slider.blockSignals(False)
        if hasattr(self, "_pt_bg2_tex_zoom_spin"):
            self._pt_bg2_tex_zoom_spin.blockSignals(True)
            self._pt_bg2_tex_zoom_spin.setValue(
                float(getattr(obj, "bg2_texture_zoom", 1.0)),
            )
            self._pt_bg2_tex_zoom_spin.blockSignals(False)
        if hasattr(self, "_pt_bg2_tex_rotation_slider"):
            tr = int(getattr(obj, "bg2_texture_rotation", 0))
            self._pt_bg2_tex_rotation_slider.blockSignals(True)
            self._pt_bg2_tex_rotation_slider.setValue(tr)
            self._pt_bg2_tex_rotation_slider.blockSignals(False)
        if hasattr(self, "_pt_bg2_tex_rotation_spin"):
            self._pt_bg2_tex_rotation_spin.blockSignals(True)
            self._pt_bg2_tex_rotation_spin.setValue(
                int(getattr(obj, "bg2_texture_rotation", 0)),
            )
            self._pt_bg2_tex_rotation_spin.blockSignals(False)
        # BG2 hardness
        if hasattr(self, "_pt_bg2_hardness_slider"):
            bhv2 = round(float(getattr(obj, "bg2_hardness", 1.0)) * 100)
            self._pt_bg2_hardness_slider.blockSignals(True)
            self._pt_bg2_hardness_slider.setValue(bhv2)
            self._pt_bg2_hardness_slider.blockSignals(False)
            if hasattr(self, "_pt_bg2_hardness_spin"):
                self._pt_bg2_hardness_spin.blockSignals(True)
                self._pt_bg2_hardness_spin.setValue(bhv2)
                self._pt_bg2_hardness_spin.blockSignals(False)

        # ---- BG3 Select-pickup sync ----
        bg3_enabled = bool(getattr(obj, "bg3_enabled", False))
        if hasattr(self, "_pt_num_bg_combo"):
            self._pt_num_bg_combo.blockSignals(True)
            if bg3_enabled:
                self._pt_num_bg_combo.setCurrentText("3")
            elif bool(getattr(obj, "bg2_enabled", False)):
                self._pt_num_bg_combo.setCurrentText("2")
            else:
                self._pt_num_bg_combo.setCurrentText("1")
            self._pt_num_bg_combo.blockSignals(False)
        # BG3 container visibility is handled by the BG tab-sync helper
        # below (_pt_sync_bg_tabs), not directly here.
        # Paint-mode + colour/texture sub-group visibility
        bg3_is_tex = bool(getattr(obj, "bg3_texture_id", ""))
        if hasattr(self, "_pt_bg3_paint_mode_group"):
            self._pt_bg3_paint_mode_group.blockSignals(True)
            bg3_pm_btn = self._pt_bg3_paint_mode_group.button(
                1 if bg3_is_tex else 0,
            )
            if bg3_pm_btn is not None:
                bg3_pm_btn.setChecked(True)
            self._pt_bg3_paint_mode_group.blockSignals(False)
        if hasattr(self, "_pt_bg3_color_section"):
            self._pt_bg3_color_section.setVisible(not bg3_is_tex)
        if hasattr(self, "_pt_bg3_texture_section"):
            self._pt_bg3_texture_section.setVisible(bg3_is_tex)
        if hasattr(self, "_pt_bg3_color_btn"):
            try:
                update_color_btn(
                    self._pt_bg3_color_btn,
                    QColor(getattr(obj, "bg3_color", "#000000")),
                )
            except Exception:
                pass
        # Width / line type / dash length / gap length / cap combo
        if hasattr(self, "_pt_bg3_width_slider"):
            w3 = float(getattr(obj, "bg3_width", 1.0))
            self._pt_bg3_width_slider.blockSignals(True)
            self._pt_bg3_width_slider.setValue(int(round(w3 * 2)))
            self._pt_bg3_width_slider.blockSignals(False)
        if hasattr(self, "_pt_bg3_width_spin"):
            self._pt_bg3_width_spin.blockSignals(True)
            self._pt_bg3_width_spin.setValue(float(getattr(obj, "bg3_width", 1.0)))
            self._pt_bg3_width_spin.blockSignals(False)
        if hasattr(self, "_pt_bg3_line_type_combo"):
            self._pt_bg3_line_type_combo.blockSignals(True)
            self._pt_bg3_line_type_combo.setCurrentText(
                str(getattr(obj, "bg3_line_type", "solid")).capitalize(),
            )
            self._pt_bg3_line_type_combo.blockSignals(False)
        if hasattr(self, "_pt_bg3_dash_container"):
            self._pt_bg3_dash_container.setEnabled(
                getattr(obj, "bg3_line_type", "solid") != "solid"
            )
        for slider_name, spin_name, attr in (
            ("_pt_bg3_dash_slider", "_pt_bg3_dash_spin", "bg3_dash_length"),
            ("_pt_bg3_gap_slider", "_pt_bg3_gap_spin", "bg3_gap_length"),
        ):
            val = float(getattr(obj, attr, 1.0))
            sld = getattr(self, slider_name, None)
            spn = getattr(self, spin_name, None)
            if sld is not None:
                sld.blockSignals(True)
                try:
                    sld.setValue(int(round(val * 2)))
                except Exception:
                    pass
                sld.blockSignals(False)
            if spn is not None:
                spn.blockSignals(True)
                try:
                    spn.setValue(val)
                except Exception:
                    pass
                spn.blockSignals(False)
        if hasattr(self, "_pt_bg3_cap_combo"):
            self._pt_bg3_cap_combo.blockSignals(True)
            self._pt_bg3_cap_combo.setCurrentText(
                str(getattr(obj, "bg3_dash_cap", "flat")).capitalize(),
            )
            self._pt_bg3_cap_combo.blockSignals(False)
        # Texture zoom / rotation
        if hasattr(self, "_pt_bg3_tex_zoom_slider"):
            tz3 = float(getattr(obj, "bg3_texture_zoom", 1.0))
            self._pt_bg3_tex_zoom_slider.blockSignals(True)
            self._pt_bg3_tex_zoom_slider.setValue(int(round(tz3 * 10)))
            self._pt_bg3_tex_zoom_slider.blockSignals(False)
        if hasattr(self, "_pt_bg3_tex_zoom_spin"):
            self._pt_bg3_tex_zoom_spin.blockSignals(True)
            self._pt_bg3_tex_zoom_spin.setValue(
                float(getattr(obj, "bg3_texture_zoom", 1.0)),
            )
            self._pt_bg3_tex_zoom_spin.blockSignals(False)
        if hasattr(self, "_pt_bg3_tex_rotation_slider"):
            tr3 = int(getattr(obj, "bg3_texture_rotation", 0))
            self._pt_bg3_tex_rotation_slider.blockSignals(True)
            self._pt_bg3_tex_rotation_slider.setValue(tr3)
            self._pt_bg3_tex_rotation_slider.blockSignals(False)
        if hasattr(self, "_pt_bg3_tex_rotation_spin"):
            self._pt_bg3_tex_rotation_spin.blockSignals(True)
            self._pt_bg3_tex_rotation_spin.setValue(
                int(getattr(obj, "bg3_texture_rotation", 0)),
            )
            self._pt_bg3_tex_rotation_spin.blockSignals(False)
        # BG3 opacity
        bg3_op = int(round(float(getattr(obj, "bg3_opacity", 1.0)) * 100))
        if hasattr(self, "_pt_bg3_opacity_slider"):
            self._pt_bg3_opacity_slider.blockSignals(True)
            self._pt_bg3_opacity_slider.setValue(bg3_op)
            self._pt_bg3_opacity_slider.blockSignals(False)
        if hasattr(self, "_pt_bg3_opacity_spin"):
            self._pt_bg3_opacity_spin.blockSignals(True)
            self._pt_bg3_opacity_spin.setValue(bg3_op)
            self._pt_bg3_opacity_spin.blockSignals(False)
        # BG3 hardness
        if hasattr(self, "_pt_bg3_hardness_slider"):
            bhv3 = round(float(getattr(obj, "bg3_hardness", 1.0)) * 100)
            self._pt_bg3_hardness_slider.blockSignals(True)
            self._pt_bg3_hardness_slider.setValue(bhv3)
            self._pt_bg3_hardness_slider.blockSignals(False)
            if hasattr(self, "_pt_bg3_hardness_spin"):
                self._pt_bg3_hardness_spin.blockSignals(True)
                self._pt_bg3_hardness_spin.setValue(bhv3)
                self._pt_bg3_hardness_spin.blockSignals(False)
        # BG3 as-ring toggle
        if hasattr(self, "_pt_bg3_as_ring_cb"):
            self._pt_bg3_as_ring_cb.blockSignals(True)
            self._pt_bg3_as_ring_cb.setChecked(bool(getattr(obj, "bg3_as_ring", False)))
            self._pt_bg3_as_ring_cb.blockSignals(False)
        # Re-apply BG tab enable mask + exclusive visibility.  Also
        # mirrors obj.bg*_enabled onto the tool so the helper reads the
        # right truth: without this a freshly-selected path with bg3
        # off would still leave the BG 3 tab button enabled.
        if self._path_tool is not None:
            self._path_tool.bg_enabled = bool(getattr(obj, "bg_enabled", False))
            self._path_tool.bg2_enabled = bool(getattr(obj, "bg2_enabled", False))
            self._path_tool.bg3_enabled = bool(getattr(obj, "bg3_enabled", False))
        self._pt_sync_bg_tabs()

    def _apply_to_selected(self, **changes) -> None:
        """Apply property changes to the currently selected PathObject via command."""
        if (self._path_tool and self._path_tool.mode == "select"
                and self._path_tool._selected is not None):
            layer = self._path_tool._get_active_path_layer()
            if layer:
                cmd = EditPathCommand(layer, self._path_tool._selected, **changes)
                self._path_tool._command_stack.execute(cmd)

    # --- Mode ---

    def _on_mode_changed(self, button_id: int, checked: bool) -> None:
        if checked and self._path_tool:
            self._path_tool.mode = "place" if button_id == 0 else "select"
            self._path_tool._selected = None
            self._path_tool._interaction = None
            if button_id == 0:
                self._path_tool._notify_selection()
            self.dock._tool_manager.notify_cursor_changed()
            try:
                self.refresh_ui_from_tool()
            except Exception:
                pass
            try:
                self.sync_paint_mode_ui()
            except Exception:
                pass

    def _on_draw_bottom_toggled(self, checked: bool) -> None:
        if self._path_tool:
            self._path_tool.draw_on_bottom = checked

    # --- Color ---

    def _on_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._path_tool.color), self.dock, "Pick Path Color",
        )
        if color.isValid():
            self._path_tool.color = color.name()
            update_color_btn(self._pt_color_btn, color)
            self._apply_to_selected(color=color.name())

    # --- Paint Mode (Color / Texture) ---

    def _on_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not self._path_tool:
            return
        is_texture = button_id == 1
        self._pt_color_group.setVisible(not is_texture)
        self._pt_texture_group.setVisible(is_texture)
        if not is_texture:
            self._path_tool.texture_id = ""
            self._apply_to_selected(texture_id="")

    # --- Texture browser ---

    def _refresh_texture_browser(self) -> None:
        self._texture_catalog = load_texture_catalog()
        self._refresh_texture_filter_combos()
        self._rebuild_texture_browser()
        self._refresh_bg_texture_browser()
        if hasattr(self, "_pt_bg3_tex_game_combo"):
            self._refresh_bg3_texture_browser()

    def _refresh_texture_filter_combos(self) -> None:
        self._pt_tex_game_combo.blockSignals(True)
        current_game = self._pt_tex_game_combo.currentText()
        self._pt_tex_game_combo.clear()
        self._pt_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._pt_tex_game_combo.addItem(g)
        idx = self._pt_tex_game_combo.findText(current_game)
        if idx >= 0:
            self._pt_tex_game_combo.setCurrentIndex(idx)
        self._pt_tex_game_combo.blockSignals(False)

        self._pt_tex_category_combo.blockSignals(True)
        current_cat = self._pt_tex_category_combo.currentText()
        self._pt_tex_category_combo.clear()
        self._pt_tex_category_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._pt_tex_category_combo.addItem(cat)
        idx = self._pt_tex_category_combo.findText(current_cat)
        if idx >= 0:
            self._pt_tex_category_combo.setCurrentIndex(idx)
        self._pt_tex_category_combo.blockSignals(False)

    def _filtered_browser_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._pt_tex_game_combo.currentText()
        category = self._pt_tex_category_combo.currentText()
        search = self._pt_tex_search_edit.text().strip().lower()
        scope = (
            self._pt_tex_scope_combo.currentText()
            if hasattr(self, "_pt_tex_scope_combo") else "All"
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

    def _rebuild_texture_browser(self) -> None:
        for btn in list(self._texture_browser_buttons.values()):
            try:
                self._pt_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._texture_browser_buttons.clear()

        filtered = self._filtered_browser_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_texture_thumb(tex)
            row = i // cols
            col = i % cols
            self._pt_tex_grid_layout.addWidget(btn, row, col)
            self._texture_browser_buttons[tex.id] = btn
        self._update_texture_selection()

    def _make_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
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

    def _on_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_browser_texture = tex
        self._path_tool.texture_id = tex.id
        self._update_texture_selection()
        if self._pt_texture_sidebar and self._pt_texture_sidebar.isVisible():
            self._pt_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(texture_id=tex.id)

    def _update_texture_selection(self) -> None:
        for tex_id, btn in self._texture_browser_buttons.items():
            if self._selected_browser_texture and tex_id == self._selected_browser_texture.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 1px; border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_tex_filter_changed(self) -> None:
        self._rebuild_texture_browser()
        self._sync_texture_sidebar()

    def _on_open_texture_manager(self) -> None:
        initial = getattr(self._path_tool, "texture_id", None) or None
        dialog = TextureManagerDialog(
            self.dock, initial_texture_id=initial,
        )
        dialog.catalog_changed.connect(self._on_texture_manager_changed)
        dialog.exec()

    def _on_texture_manager_changed(self) -> None:
        self._texture_thumb_cache.clear()
        if self._pt_texture_sidebar:
            self._pt_texture_sidebar.invalidate_cache()
        self._refresh_texture_browser()
        self._sync_texture_sidebar()

    def refresh_texture_catalog(self) -> None:
        """Reload texture catalog (called on tool switch to pick up imports from other tools)."""
        if not hasattr(self, "_texture_catalog"):
            return
        self._refresh_texture_browser()
        self._sync_texture_sidebar()

    def refresh_palette_catalog(self) -> None:
        """Reload palette combo (called when the palette editor reports changes)."""
        if not hasattr(self, "_pt_palette_combo"):
            return
        self._pt_refresh_palette_combo()

    def _on_tex_rot_preset(self, degrees: int) -> None:
        self._path_tool.texture_rotation = float(degrees)
        self._pt_tex_rotation_slider.blockSignals(True)
        self._pt_tex_rotation_slider.setValue(degrees)
        self._pt_tex_rotation_slider.blockSignals(False)
        self._pt_tex_rotation_spin.blockSignals(True)
        self._pt_tex_rotation_spin.setValue(degrees)
        self._pt_tex_rotation_spin.blockSignals(False)
        self._sync_pt_tex_rot_buttons(degrees)
        self._apply_to_selected(texture_rotation=float(degrees))

    # --- Texture sidebar ---

    def _on_toggle_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._pt_texture_sidebar:
                self._pt_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._pt_texture_sidebar.texture_clicked.connect(
                    self._on_tex_sidebar_clicked,
                )
                self._pt_texture_sidebar.closed.connect(
                    self._on_tex_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._pt_texture_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._pt_texture_sidebar, Qt.Orientation.Horizontal,
                )
            self._pt_texture_sidebar.show()
            self._sync_texture_sidebar()
        else:
            if self._pt_texture_sidebar:
                self._pt_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_texture_sidebar(self) -> None:
        if not self._pt_texture_sidebar or not self._pt_texture_sidebar.isVisible():
            return
        filtered = self._filtered_browser_textures()
        selected_id = (
            self._selected_browser_texture.id
            if self._selected_browser_texture
            else None
        )
        self._pt_texture_sidebar.set_textures(filtered, selected_id)

    def _on_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_texture_clicked(tex)

    def _on_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_pt_tex_expand_btn"):
                self._pt_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Width slider/spin sync ---

    def _on_pt_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._path_tool.width = real_val
        self._pt_width_spin.blockSignals(True)
        self._pt_width_spin.setValue(real_val)
        self._pt_width_spin.blockSignals(False)
        self._apply_to_selected(width=real_val)

    def _on_pt_width_spin(self, value: float) -> None:
        self._path_tool.width = value
        self._pt_width_slider.blockSignals(True)
        self._pt_width_slider.setValue(int(value * 2))
        self._pt_width_slider.blockSignals(False)
        self._apply_to_selected(width=value)

    def _on_pt_bg_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._path_tool.bg_width = real_val
        self._pt_bg_width_spin.blockSignals(True)
        self._pt_bg_width_spin.setValue(real_val)
        self._pt_bg_width_spin.blockSignals(False)
        self._apply_to_selected(bg_width=real_val)

    def _on_pt_bg_width_spin(self, value: float) -> None:
        self._path_tool.bg_width = value
        self._pt_bg_width_slider.blockSignals(True)
        self._pt_bg_width_slider.setValue(int(value * 2))
        self._pt_bg_width_slider.blockSignals(False)
        self._apply_to_selected(bg_width=value)

    # --- Texture zoom/rotation slider/spin sync ---

    def _on_pt_tex_zoom_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._path_tool.texture_zoom = real_val
        self._pt_tex_zoom_spin.blockSignals(True)
        self._pt_tex_zoom_spin.setValue(real_val)
        self._pt_tex_zoom_spin.blockSignals(False)
        self._apply_to_selected(texture_zoom=real_val)

    def _on_pt_tex_zoom_spin(self, value: float) -> None:
        self._path_tool.texture_zoom = value
        self._pt_tex_zoom_slider.blockSignals(True)
        self._pt_tex_zoom_slider.setValue(int(value * 10))
        self._pt_tex_zoom_slider.blockSignals(False)
        self._apply_to_selected(texture_zoom=value)

    def _on_pt_tex_rot_slider(self, value: int) -> None:
        self._path_tool.texture_rotation = float(value)
        self._pt_tex_rotation_spin.blockSignals(True)
        self._pt_tex_rotation_spin.setValue(value)
        self._pt_tex_rotation_spin.blockSignals(False)
        self._sync_pt_tex_rot_buttons(value)
        self._apply_to_selected(texture_rotation=float(value))

    def _on_pt_tex_rot_spin(self, value: int) -> None:
        self._path_tool.texture_rotation = float(value)
        self._pt_tex_rotation_slider.blockSignals(True)
        self._pt_tex_rotation_slider.setValue(value)
        self._pt_tex_rotation_slider.blockSignals(False)
        self._sync_pt_tex_rot_buttons(value)
        self._apply_to_selected(texture_rotation=float(value))

    def _sync_pt_tex_rot_buttons(self, value: int) -> None:
        """Highlight the preset button matching the current texture rotation value."""
        _PRESETS = (0, 60, 90, 120, 180, 270)
        for i, preset in enumerate(_PRESETS):
            self._pt_tex_rot_buttons[i].setChecked(preset == value)

    # --- Dash/Gap slider/spin sync ---

    def _on_pt_dash_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._path_tool.dash_length = real_val
        self._pt_dash_spin.blockSignals(True)
        self._pt_dash_spin.setValue(real_val)
        self._pt_dash_spin.blockSignals(False)
        self._apply_to_selected(dash_length=real_val)

    def _on_pt_dash_spin(self, value: float) -> None:
        self._path_tool.dash_length = value
        self._pt_dash_slider.blockSignals(True)
        self._pt_dash_slider.setValue(max(1, round(value * 10)))
        self._pt_dash_slider.blockSignals(False)
        self._apply_to_selected(dash_length=value)

    def _on_pt_gap_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._path_tool.gap_length = real_val
        self._pt_gap_spin.blockSignals(True)
        self._pt_gap_spin.setValue(real_val)
        self._pt_gap_spin.blockSignals(False)
        self._apply_to_selected(gap_length=real_val)

    def _on_pt_gap_spin(self, value: float) -> None:
        self._path_tool.gap_length = value
        self._pt_gap_slider.blockSignals(True)
        self._pt_gap_slider.setValue(max(1, round(value * 10)))
        self._pt_gap_slider.blockSignals(False)
        self._apply_to_selected(gap_length=value)

    def _on_pt_bg_dash_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._path_tool.bg_dash_length = real_val
        self._pt_bg_dash_spin.blockSignals(True)
        self._pt_bg_dash_spin.setValue(real_val)
        self._pt_bg_dash_spin.blockSignals(False)
        self._apply_to_selected(bg_dash_length=real_val)

    def _on_pt_bg_dash_spin(self, value: float) -> None:
        self._path_tool.bg_dash_length = value
        self._pt_bg_dash_slider.blockSignals(True)
        self._pt_bg_dash_slider.setValue(max(1, round(value * 10)))
        self._pt_bg_dash_slider.blockSignals(False)
        self._apply_to_selected(bg_dash_length=value)

    def _on_pt_bg_gap_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._path_tool.bg_gap_length = real_val
        self._pt_bg_gap_spin.blockSignals(True)
        self._pt_bg_gap_spin.setValue(real_val)
        self._pt_bg_gap_spin.blockSignals(False)
        self._apply_to_selected(bg_gap_length=real_val)

    def _on_pt_bg_gap_spin(self, value: float) -> None:
        self._path_tool.bg_gap_length = value
        self._pt_bg_gap_slider.blockSignals(True)
        self._pt_bg_gap_slider.setValue(max(1, round(value * 10)))
        self._pt_bg_gap_slider.blockSignals(False)
        self._apply_to_selected(bg_gap_length=value)

    # --- Line Type ---

    def _on_line_type_changed(self, text: str) -> None:
        lt = _LINE_TYPE_MAP.get(text, "solid")
        self._path_tool.line_type = lt
        self._pt_dash_container.setEnabled(lt != "solid")
        self._apply_to_selected(line_type=lt)

    def _on_cap_changed(self, text: str) -> None:
        cap = _CAP_MAP.get(text, "flat")
        self._path_tool.dash_cap = cap
        self._apply_to_selected(dash_cap=cap)

    # --- Background Path 2 (full widget block mirroring BG1) ---

    def _build_pt_bg2_widgets(self, parent, tool) -> QWidget:
        """Build the SECOND background path widget block with the full
        BG1-identical UI: Paint Mode (Color|Texture), Color-section with
        palette grid, Texture-section with filter combos + thumbnail grid
        + Manager/Expand buttons + Zoom/Rotation sliders, Width, Line
        Type, Dash/Gap/Cap, Opacity, Hardness.  Model stores every
        setting independently of BG1."""
        container = QWidget(parent)
        vl = QVBoxLayout(container)
        vl.setContentsMargins(0, 2, 0, 0)
        vl.setSpacing(4)


        # BG2 Paint Mode toggle (Color | Texture)
        is_bg2_texture = bool(tool.bg2_texture_id)
        bg2_pm_group = QGroupBox("Paint Mode")
        bg2_pm_gl = QVBoxLayout(bg2_pm_group)
        bg2_pm_gl.setContentsMargins(6, 4, 6, 4)
        bg2_pm_gl.setSpacing(4)
        bg2_pm_btn_layout = QHBoxLayout()
        bg2_pm_color_btn = QPushButton("Color")
        bg2_pm_color_btn.setCheckable(True)
        bg2_pm_color_btn.setChecked(not is_bg2_texture)
        bg2_pm_color_btn.setToolTip("Paint bg2 with a solid color")
        bg2_pm_texture_btn = QPushButton("Texture")
        bg2_pm_texture_btn.setCheckable(True)
        bg2_pm_texture_btn.setChecked(is_bg2_texture)
        bg2_pm_texture_btn.setToolTip("Paint bg2 with a texture image")
        self._pt_bg2_paint_mode_group = QButtonGroup(parent)
        self._pt_bg2_paint_mode_group.setExclusive(True)
        self._pt_bg2_paint_mode_group.addButton(bg2_pm_color_btn, 0)
        self._pt_bg2_paint_mode_group.addButton(bg2_pm_texture_btn, 1)
        self._pt_bg2_paint_mode_group.idToggled.connect(self._on_bg2_paint_mode_changed)
        bg2_pm_btn_layout.addWidget(bg2_pm_color_btn)
        bg2_pm_btn_layout.addWidget(bg2_pm_texture_btn)
        bg2_pm_gl.addLayout(bg2_pm_btn_layout)
        vl.addWidget(bg2_pm_group)

        # BG2 Color section
        self._pt_bg2_color_section = QGroupBox("Color")
        bg2_color_sec_layout = QVBoxLayout(self._pt_bg2_color_section)
        bg2_color_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg2_color_sec_layout.setSpacing(4)

        bg2_color_row = QHBoxLayout()
        bg2_color_row.addWidget(QLabel("Color:"))
        self._pt_bg2_color_btn = QPushButton()
        self._pt_bg2_color_btn.setFixedSize(40, 25)
        self._pt_bg2_color_btn.setToolTip("Click to pick the bg2 path color")
        update_color_btn(self._pt_bg2_color_btn, QColor(tool.bg2_color))
        self._pt_bg2_color_btn.clicked.connect(self._on_bg2_color_pick)
        bg2_color_row.addWidget(self._pt_bg2_color_btn)
        bg2_color_row.addStretch()
        bg2_color_sec_layout.addLayout(bg2_color_row)

        bg2_pal_sep = QFrame()
        bg2_pal_sep.setFrameShape(QFrame.Shape.HLine)
        bg2_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg2_color_sec_layout.addWidget(bg2_pal_sep)

        self._pt_bg2_color_grid_widget = QWidget()
        self._pt_bg2_color_grid_layout = QGridLayout(self._pt_bg2_color_grid_widget)
        self._pt_bg2_color_grid_layout.setSpacing(3)
        self._pt_bg2_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        bg2_color_sec_layout.addWidget(self._pt_bg2_color_grid_widget)

        vl.addWidget(self._pt_bg2_color_section)
        self._pt_bg2_color_section.setVisible(not is_bg2_texture)

        # BG2 Texture section
        self._pt_bg2_texture_section = QGroupBox("Texture")
        bg2_tex_sec_layout = QVBoxLayout(self._pt_bg2_texture_section)
        bg2_tex_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg2_tex_sec_layout.setSpacing(4)

        bg2_tex_game_row = QHBoxLayout()
        bg2_tex_game_row.addWidget(QLabel("Game:"))
        self._pt_bg2_tex_game_combo = QComboBox()
        self._pt_bg2_tex_game_combo.setMinimumWidth(80)
        self._pt_bg2_tex_game_combo.setToolTip("Filter bg2 textures by game/source")
        self._pt_bg2_tex_game_combo.currentTextChanged.connect(self._on_bg2_tex_filter_changed)
        bg2_tex_game_row.addWidget(self._pt_bg2_tex_game_combo, stretch=1)
        bg2_tex_sec_layout.addLayout(bg2_tex_game_row)

        bg2_tex_cat_row = QHBoxLayout()
        bg2_tex_cat_row.addWidget(QLabel("Category:"))
        self._pt_bg2_tex_category_combo = QComboBox()
        self._pt_bg2_tex_category_combo.setMinimumWidth(80)
        self._pt_bg2_tex_category_combo.setToolTip("Filter bg2 textures by category")
        self._pt_bg2_tex_category_combo.currentTextChanged.connect(self._on_bg2_tex_filter_changed)
        bg2_tex_cat_row.addWidget(self._pt_bg2_tex_category_combo, stretch=1)
        bg2_tex_sec_layout.addLayout(bg2_tex_cat_row)

        bg2_tex_scope_row = QHBoxLayout()
        bg2_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._pt_bg2_tex_scope_combo = make_texture_scope_combo(
            None, self._on_bg2_tex_filter_changed,
        )
        bg2_tex_scope_row.addWidget(self._pt_bg2_tex_scope_combo, stretch=1)
        bg2_tex_sec_layout.addLayout(bg2_tex_scope_row)

        bg2_tex_search_row = QHBoxLayout()
        bg2_tex_search_row.addWidget(QLabel("Search:"))
        self._pt_bg2_tex_search_edit = QLineEdit()
        self._pt_bg2_tex_search_edit.setPlaceholderText("Filter by name...")
        self._pt_bg2_tex_search_edit.setToolTip("Type to filter bg2 textures by name")
        self._pt_bg2_tex_search_edit.textChanged.connect(self._on_bg2_tex_filter_changed)
        bg2_tex_search_row.addWidget(self._pt_bg2_tex_search_edit, stretch=1)
        bg2_tex_sec_layout.addLayout(bg2_tex_search_row)

        self._pt_bg2_tex_scroll = QScrollArea()
        self._pt_bg2_tex_scroll.setWidgetResizable(True)
        self._pt_bg2_tex_scroll.setFixedHeight(210)
        bg2_tex_grid_container = QWidget()
        self._pt_bg2_tex_grid_layout = QGridLayout(bg2_tex_grid_container)
        self._pt_bg2_tex_grid_layout.setSpacing(4)
        self._pt_bg2_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._pt_bg2_tex_scroll.setWidget(bg2_tex_grid_container)
        bg2_tex_sec_layout.addWidget(self._pt_bg2_tex_scroll)

        bg2_tex_btn_row = QHBoxLayout()
        bg2_tex_mgr_btn = QPushButton("Manager...")
        bg2_tex_mgr_btn.setToolTip("Open the texture library manager")
        bg2_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        bg2_tex_btn_row.addWidget(bg2_tex_mgr_btn)
        self._pt_bg2_tex_expand_btn = QPushButton("Expand")
        self._pt_bg2_tex_expand_btn.setCheckable(True)
        self._pt_bg2_tex_expand_btn.setToolTip("Show the bg2 texture browser in an expanded sidebar")
        self._pt_bg2_tex_expand_btn.clicked.connect(self._on_toggle_bg2_texture_sidebar)
        bg2_tex_btn_row.addWidget(self._pt_bg2_tex_expand_btn)
        bg2_tex_sec_layout.addLayout(bg2_tex_btn_row)

        bg2_tex_sep = QFrame()
        bg2_tex_sep.setFrameShape(QFrame.Shape.HLine)
        bg2_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg2_tex_sec_layout.addWidget(bg2_tex_sep)

        bg2_tex_zoom_row = QHBoxLayout()
        bg2_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._pt_bg2_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_tex_zoom_slider.setRange(1, 100)
        self._pt_bg2_tex_zoom_slider.setValue(int(tool.bg2_texture_zoom * 10))
        self._pt_bg2_tex_zoom_slider.setToolTip("Scale the bg2 texture (0.1x – 10.0x)")
        self._pt_bg2_tex_zoom_slider.valueChanged.connect(self._on_pt_bg2_tex_zoom_slider)
        bg2_tex_zoom_row.addWidget(self._pt_bg2_tex_zoom_slider, stretch=1)
        self._pt_bg2_tex_zoom_spin = QDoubleSpinBox()
        self._pt_bg2_tex_zoom_spin.setRange(0.1, 10.0)
        self._pt_bg2_tex_zoom_spin.setSingleStep(0.1)
        self._pt_bg2_tex_zoom_spin.setDecimals(2)
        self._pt_bg2_tex_zoom_spin.setSuffix("x")
        self._pt_bg2_tex_zoom_spin.setValue(tool.bg2_texture_zoom)
        self._pt_bg2_tex_zoom_spin.setFixedWidth(70)
        self._pt_bg2_tex_zoom_spin.setToolTip("Scale the bg2 texture (0.1x – 10.0x)")
        self._pt_bg2_tex_zoom_spin.valueChanged.connect(self._on_pt_bg2_tex_zoom_spin)
        bg2_tex_zoom_row.addWidget(self._pt_bg2_tex_zoom_spin)
        bg2_tex_sec_layout.addLayout(bg2_tex_zoom_row)

        bg2_tex_rot_row = QHBoxLayout()
        bg2_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._pt_bg2_tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_tex_rotation_slider.setRange(0, 359)
        self._pt_bg2_tex_rotation_slider.setValue(int(tool.bg2_texture_rotation))
        self._pt_bg2_tex_rotation_slider.setToolTip("Rotate the bg2 texture (0° – 359°)")
        self._pt_bg2_tex_rotation_slider.valueChanged.connect(self._on_pt_bg2_tex_rot_slider)
        bg2_tex_rot_row.addWidget(self._pt_bg2_tex_rotation_slider, stretch=1)
        self._pt_bg2_tex_rotation_spin = QSpinBox()
        self._pt_bg2_tex_rotation_spin.setRange(0, 359)
        self._pt_bg2_tex_rotation_spin.setSuffix("°")
        self._pt_bg2_tex_rotation_spin.setWrapping(True)
        self._pt_bg2_tex_rotation_spin.setValue(int(tool.bg2_texture_rotation))
        self._pt_bg2_tex_rotation_spin.setFixedWidth(60)
        self._pt_bg2_tex_rotation_spin.setToolTip("Rotate the bg2 texture (0° – 359°)")
        self._pt_bg2_tex_rotation_spin.valueChanged.connect(self._on_pt_bg2_tex_rot_spin)
        bg2_tex_rot_row.addWidget(self._pt_bg2_tex_rotation_spin)
        bg2_tex_sec_layout.addLayout(bg2_tex_rot_row)

        self._pt_bg2_tex_rot_buttons: list[QPushButton] = []
        bg2_tex_rot_btn_row = QHBoxLayout()
        bg2_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.bg2_texture_rotation))
            btn.setToolTip(f"Set bg2 texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_bg2_tex_rot_preset(d))
            bg2_tex_rot_btn_row.addWidget(btn)
            self._pt_bg2_tex_rot_buttons.append(btn)
        bg2_tex_rot_btn_row.addStretch()
        bg2_tex_sec_layout.addLayout(bg2_tex_rot_btn_row)

        vl.addWidget(self._pt_bg2_texture_section)
        self._pt_bg2_texture_section.setVisible(is_bg2_texture)

        # BG2 Width
        self._pt_bg2_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_width_slider.setRange(1, 200)
        self._pt_bg2_width_slider.setValue(int(tool.bg2_width * 2))
        self._pt_bg2_width_slider.setToolTip("bg2 path width in mm (0.5 – 100.0)")
        self._pt_bg2_width_slider.valueChanged.connect(self._on_pt_bg2_width_slider)
        bg2_w_row = QHBoxLayout()
        bg2_w_row.addWidget(QLabel("Width:"))
        bg2_w_row.addWidget(self._pt_bg2_width_slider, stretch=1)
        self._pt_bg2_width_spin = QDoubleSpinBox()
        self._pt_bg2_width_spin.setRange(0.5, 100.0)
        self._pt_bg2_width_spin.setSingleStep(0.5)
        self._pt_bg2_width_spin.setValue(tool.bg2_width)
        self._pt_bg2_width_spin.setFixedWidth(65)
        self._pt_bg2_width_spin.setToolTip("bg2 path width in mm (0.5 – 100.0)")
        self._pt_bg2_width_spin.valueChanged.connect(self._on_pt_bg2_width_spin)
        bg2_w_row.addWidget(self._pt_bg2_width_spin)
        vl.addLayout(bg2_w_row)

        # BG2 Line Type
        bg2_lt_row = QHBoxLayout()
        bg2_lt_row.addWidget(QLabel("Type:"))
        self._pt_bg2_line_type_combo = QComboBox()
        self._pt_bg2_line_type_combo.addItems(_LINE_TYPES)
        self._pt_bg2_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(tool.bg2_line_type, "Solid"),
        )
        self._pt_bg2_line_type_combo.setToolTip("Choose bg2 line style: Solid, Dashed, or Dotted")
        self._pt_bg2_line_type_combo.currentTextChanged.connect(self._on_bg2_line_type_changed)
        bg2_lt_row.addWidget(self._pt_bg2_line_type_combo, stretch=1)
        vl.addLayout(bg2_lt_row)

        # BG2 Dash/Gap/Cap container (hidden when solid)
        self._pt_bg2_dash_container = QWidget()
        bg2_dash_c_layout = QVBoxLayout(self._pt_bg2_dash_container)
        bg2_dash_c_layout.setContentsMargins(0, 0, 0, 0)

        bg2_dash_row = QHBoxLayout()
        bg2_dash_row.addWidget(QLabel("Dash:"))
        self._pt_bg2_dash_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_dash_slider.setRange(1, 300)
        self._pt_bg2_dash_slider.setValue(max(1, round(tool.bg2_dash_length * 10)))
        self._pt_bg2_dash_slider.setToolTip("bg2 dash element length in mm (0.1 – 30.0)")
        self._pt_bg2_dash_slider.valueChanged.connect(self._on_pt_bg2_dash_slider)
        bg2_dash_row.addWidget(self._pt_bg2_dash_slider, stretch=1)
        self._pt_bg2_dash_spin = QDoubleSpinBox()
        self._pt_bg2_dash_spin.setRange(0.1, 30.0)
        self._pt_bg2_dash_spin.setSingleStep(0.1)
        self._pt_bg2_dash_spin.setDecimals(1)
        self._pt_bg2_dash_spin.setValue(tool.bg2_dash_length)
        self._pt_bg2_dash_spin.setFixedWidth(60)
        self._pt_bg2_dash_spin.setToolTip("bg2 dash element length in mm (0.1 – 30.0)")
        self._pt_bg2_dash_spin.valueChanged.connect(self._on_pt_bg2_dash_spin)
        bg2_dash_row.addWidget(self._pt_bg2_dash_spin)
        bg2_dash_c_layout.addLayout(bg2_dash_row)

        bg2_gap_row = QHBoxLayout()
        bg2_gap_row.addWidget(QLabel("Gap:"))
        self._pt_bg2_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_gap_slider.setRange(1, 300)
        self._pt_bg2_gap_slider.setValue(max(1, round(tool.bg2_gap_length * 10)))
        self._pt_bg2_gap_slider.setToolTip("bg2 gap between elements in mm (0.1 – 30.0)")
        self._pt_bg2_gap_slider.valueChanged.connect(self._on_pt_bg2_gap_slider)
        bg2_gap_row.addWidget(self._pt_bg2_gap_slider, stretch=1)
        self._pt_bg2_gap_spin = QDoubleSpinBox()
        self._pt_bg2_gap_spin.setRange(0.1, 30.0)
        self._pt_bg2_gap_spin.setSingleStep(0.1)
        self._pt_bg2_gap_spin.setDecimals(1)
        self._pt_bg2_gap_spin.setValue(tool.bg2_gap_length)
        self._pt_bg2_gap_spin.setFixedWidth(60)
        self._pt_bg2_gap_spin.setToolTip("bg2 gap between elements in mm (0.1 – 30.0)")
        self._pt_bg2_gap_spin.valueChanged.connect(self._on_pt_bg2_gap_spin)
        bg2_gap_row.addWidget(self._pt_bg2_gap_spin)
        bg2_dash_c_layout.addLayout(bg2_gap_row)

        bg2_cap_row = QHBoxLayout()
        bg2_cap_row.addWidget(QLabel("Cap:"))
        self._pt_bg2_cap_combo = QComboBox()
        self._pt_bg2_cap_combo.addItems(_CAP_TYPES)
        self._pt_bg2_cap_combo.setCurrentText(_CAP_REVERSE.get(tool.bg2_dash_cap, "Flat"))
        self._pt_bg2_cap_combo.setToolTip("Cap style for bg2 dash endpoints: Flat, Round, or Square")
        self._pt_bg2_cap_combo.currentTextChanged.connect(self._on_bg2_cap_changed)
        bg2_cap_row.addWidget(self._pt_bg2_cap_combo, stretch=1)
        bg2_dash_c_layout.addLayout(bg2_cap_row)

        self._pt_bg2_dash_container.setEnabled(tool.bg2_line_type != "solid")
        vl.addWidget(self._pt_bg2_dash_container)

        # BG2 Opacity
        bg2_opacity_row = QHBoxLayout()
        bg2_opacity_row.addWidget(QLabel("Opacity:"))
        self._pt_bg2_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_opacity_slider.setRange(0, 100)
        self._pt_bg2_opacity_slider.setValue(round(tool.bg2_opacity * 100))
        self._pt_bg2_opacity_slider.setToolTip("bg2 opacity (0 – 100%)")
        self._pt_bg2_opacity_slider.valueChanged.connect(self._on_pt_bg2_opacity_slider)
        bg2_opacity_row.addWidget(self._pt_bg2_opacity_slider, stretch=1)
        self._pt_bg2_opacity_spin = QSpinBox()
        self._pt_bg2_opacity_spin.setRange(0, 100)
        self._pt_bg2_opacity_spin.setSuffix("%")
        self._pt_bg2_opacity_spin.setValue(round(tool.bg2_opacity * 100))
        self._pt_bg2_opacity_spin.setFixedWidth(60)
        self._pt_bg2_opacity_spin.setToolTip("bg2 opacity (0 – 100%)")
        self._pt_bg2_opacity_spin.valueChanged.connect(self._on_pt_bg2_opacity_spin)
        bg2_opacity_row.addWidget(self._pt_bg2_opacity_spin)
        vl.addLayout(bg2_opacity_row)

        # BG2 Hardness — directly below Opacity.
        bg2_hardness_row = QHBoxLayout()
        bg2_hardness_row.addWidget(QLabel("Hardness:"))
        self._pt_bg2_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg2_hardness_slider.setRange(0, 100)
        self._pt_bg2_hardness_slider.setValue(round(float(getattr(tool, "bg2_hardness", 1.0)) * 100))
        self._pt_bg2_hardness_slider.setToolTip(
            "bg2 outer-edge hardness — 100% = crisp, lower = feathered halo."
        )
        self._pt_bg2_hardness_slider.valueChanged.connect(self._on_pt_bg2_hardness_slider)
        bg2_hardness_row.addWidget(self._pt_bg2_hardness_slider, stretch=1)
        self._pt_bg2_hardness_spin = QSpinBox()
        self._pt_bg2_hardness_spin.setRange(0, 100)
        self._pt_bg2_hardness_spin.setSuffix("%")
        self._pt_bg2_hardness_spin.setValue(round(float(getattr(tool, "bg2_hardness", 1.0)) * 100))
        self._pt_bg2_hardness_spin.setFixedWidth(60)
        self._pt_bg2_hardness_spin.setToolTip("bg2 outer-edge hardness (0 = soft, 100 = crisp)")
        self._pt_bg2_hardness_spin.valueChanged.connect(self._on_pt_bg2_hardness_spin)
        bg2_hardness_row.addWidget(self._pt_bg2_hardness_spin)
        vl.addLayout(bg2_hardness_row)

        # Render-as-ring toggle for bg2 — same idea as bg.
        self._pt_bg2_as_ring_cb = QCheckBox("Render as Ring")
        self._pt_bg2_as_ring_cb.setChecked(bool(getattr(tool, "bg2_as_ring", False)))
        self._pt_bg2_as_ring_cb.setToolTip(
            "When enabled, bg2 is drawn as a ring — the main line's footprint\n"
            "is subtracted from the bg2 stroke so a semi-transparent main line\n"
            "does not reveal the bg2 color underneath.\n"
            "Solid lines only (no dashes / textures / jitter)."
        )
        self._pt_bg2_as_ring_cb.toggled.connect(self._on_pt_bg2_as_ring_toggled)
        vl.addWidget(self._pt_bg2_as_ring_cb)

        # Populate texture filter combos + initial thumbnail grid.
        self._refresh_bg2_texture_browser()

        return container

    def _build_pt_bg3_widgets(self, parent, tool) -> QWidget:
        """Build the THIRD background path widget block with the full
        BG1/BG2-identical UI: Paint Mode (Color|Texture), Color-section with
        palette grid, Texture-section with filter combos + thumbnail grid
        + Manager/Expand buttons + Zoom/Rotation sliders, Width, Line
        Type, Dash/Gap/Cap, Opacity, Hardness.  Model stores every
        setting independently of BG1/BG2."""
        container = QWidget(parent)
        vl = QVBoxLayout(container)
        vl.setContentsMargins(0, 2, 0, 0)
        vl.setSpacing(4)


        # BG3 Paint Mode toggle (Color | Texture)
        is_bg3_texture = bool(tool.bg3_texture_id)
        bg3_pm_group = QGroupBox("Paint Mode")
        bg3_pm_gl = QVBoxLayout(bg3_pm_group)
        bg3_pm_gl.setContentsMargins(6, 4, 6, 4)
        bg3_pm_gl.setSpacing(4)
        bg3_pm_btn_layout = QHBoxLayout()
        bg3_pm_color_btn = QPushButton("Color")
        bg3_pm_color_btn.setCheckable(True)
        bg3_pm_color_btn.setChecked(not is_bg3_texture)
        bg3_pm_color_btn.setToolTip("Paint bg3 with a solid color")
        bg3_pm_texture_btn = QPushButton("Texture")
        bg3_pm_texture_btn.setCheckable(True)
        bg3_pm_texture_btn.setChecked(is_bg3_texture)
        bg3_pm_texture_btn.setToolTip("Paint bg3 with a texture image")
        self._pt_bg3_paint_mode_group = QButtonGroup(parent)
        self._pt_bg3_paint_mode_group.setExclusive(True)
        self._pt_bg3_paint_mode_group.addButton(bg3_pm_color_btn, 0)
        self._pt_bg3_paint_mode_group.addButton(bg3_pm_texture_btn, 1)
        self._pt_bg3_paint_mode_group.idToggled.connect(self._on_bg3_paint_mode_changed)
        bg3_pm_btn_layout.addWidget(bg3_pm_color_btn)
        bg3_pm_btn_layout.addWidget(bg3_pm_texture_btn)
        bg3_pm_gl.addLayout(bg3_pm_btn_layout)
        vl.addWidget(bg3_pm_group)

        # BG3 Color section
        self._pt_bg3_color_section = QGroupBox("Color")
        bg3_color_sec_layout = QVBoxLayout(self._pt_bg3_color_section)
        bg3_color_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg3_color_sec_layout.setSpacing(4)

        bg3_color_row = QHBoxLayout()
        bg3_color_row.addWidget(QLabel("Color:"))
        self._pt_bg3_color_btn = QPushButton()
        self._pt_bg3_color_btn.setFixedSize(40, 25)
        self._pt_bg3_color_btn.setToolTip("Click to pick the bg3 path color")
        update_color_btn(self._pt_bg3_color_btn, QColor(tool.bg3_color))
        self._pt_bg3_color_btn.clicked.connect(self._on_bg3_color_pick)
        bg3_color_row.addWidget(self._pt_bg3_color_btn)
        bg3_color_row.addStretch()
        bg3_color_sec_layout.addLayout(bg3_color_row)

        bg3_pal_sep = QFrame()
        bg3_pal_sep.setFrameShape(QFrame.Shape.HLine)
        bg3_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg3_color_sec_layout.addWidget(bg3_pal_sep)

        self._pt_bg3_color_grid_widget = QWidget()
        self._pt_bg3_color_grid_layout = QGridLayout(self._pt_bg3_color_grid_widget)
        self._pt_bg3_color_grid_layout.setSpacing(3)
        self._pt_bg3_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        bg3_color_sec_layout.addWidget(self._pt_bg3_color_grid_widget)

        vl.addWidget(self._pt_bg3_color_section)
        self._pt_bg3_color_section.setVisible(not is_bg3_texture)

        # BG3 Texture section
        self._pt_bg3_texture_section = QGroupBox("Texture")
        bg3_tex_sec_layout = QVBoxLayout(self._pt_bg3_texture_section)
        bg3_tex_sec_layout.setContentsMargins(6, 4, 6, 4)
        bg3_tex_sec_layout.setSpacing(4)

        bg3_tex_game_row = QHBoxLayout()
        bg3_tex_game_row.addWidget(QLabel("Game:"))
        self._pt_bg3_tex_game_combo = QComboBox()
        self._pt_bg3_tex_game_combo.setMinimumWidth(80)
        self._pt_bg3_tex_game_combo.setToolTip("Filter bg3 textures by game/source")
        self._pt_bg3_tex_game_combo.currentTextChanged.connect(self._on_bg3_tex_filter_changed)
        bg3_tex_game_row.addWidget(self._pt_bg3_tex_game_combo, stretch=1)
        bg3_tex_sec_layout.addLayout(bg3_tex_game_row)

        bg3_tex_cat_row = QHBoxLayout()
        bg3_tex_cat_row.addWidget(QLabel("Category:"))
        self._pt_bg3_tex_category_combo = QComboBox()
        self._pt_bg3_tex_category_combo.setMinimumWidth(80)
        self._pt_bg3_tex_category_combo.setToolTip("Filter bg3 textures by category")
        self._pt_bg3_tex_category_combo.currentTextChanged.connect(self._on_bg3_tex_filter_changed)
        bg3_tex_cat_row.addWidget(self._pt_bg3_tex_category_combo, stretch=1)
        bg3_tex_sec_layout.addLayout(bg3_tex_cat_row)

        bg3_tex_scope_row = QHBoxLayout()
        bg3_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._pt_bg3_tex_scope_combo = make_texture_scope_combo(
            None, self._on_bg3_tex_filter_changed,
        )
        bg3_tex_scope_row.addWidget(self._pt_bg3_tex_scope_combo, stretch=1)
        bg3_tex_sec_layout.addLayout(bg3_tex_scope_row)

        bg3_tex_search_row = QHBoxLayout()
        bg3_tex_search_row.addWidget(QLabel("Search:"))
        self._pt_bg3_tex_search_edit = QLineEdit()
        self._pt_bg3_tex_search_edit.setPlaceholderText("Filter by name...")
        self._pt_bg3_tex_search_edit.setToolTip("Type to filter bg3 textures by name")
        self._pt_bg3_tex_search_edit.textChanged.connect(self._on_bg3_tex_filter_changed)
        bg3_tex_search_row.addWidget(self._pt_bg3_tex_search_edit, stretch=1)
        bg3_tex_sec_layout.addLayout(bg3_tex_search_row)

        self._pt_bg3_tex_scroll = QScrollArea()
        self._pt_bg3_tex_scroll.setWidgetResizable(True)
        self._pt_bg3_tex_scroll.setFixedHeight(210)
        bg3_tex_grid_container = QWidget()
        self._pt_bg3_tex_grid_layout = QGridLayout(bg3_tex_grid_container)
        self._pt_bg3_tex_grid_layout.setSpacing(4)
        self._pt_bg3_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._pt_bg3_tex_scroll.setWidget(bg3_tex_grid_container)
        bg3_tex_sec_layout.addWidget(self._pt_bg3_tex_scroll)

        bg3_tex_btn_row = QHBoxLayout()
        bg3_tex_mgr_btn = QPushButton("Manager...")
        bg3_tex_mgr_btn.setToolTip("Open the texture library manager")
        bg3_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        bg3_tex_btn_row.addWidget(bg3_tex_mgr_btn)
        self._pt_bg3_tex_expand_btn = QPushButton("Expand")
        self._pt_bg3_tex_expand_btn.setCheckable(True)
        self._pt_bg3_tex_expand_btn.setToolTip("Show the bg3 texture browser in an expanded sidebar")
        self._pt_bg3_tex_expand_btn.clicked.connect(self._on_toggle_bg3_texture_sidebar)
        bg3_tex_btn_row.addWidget(self._pt_bg3_tex_expand_btn)
        bg3_tex_sec_layout.addLayout(bg3_tex_btn_row)

        bg3_tex_sep = QFrame()
        bg3_tex_sep.setFrameShape(QFrame.Shape.HLine)
        bg3_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        bg3_tex_sec_layout.addWidget(bg3_tex_sep)

        bg3_tex_zoom_row = QHBoxLayout()
        bg3_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._pt_bg3_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_tex_zoom_slider.setRange(1, 100)
        self._pt_bg3_tex_zoom_slider.setValue(int(tool.bg3_texture_zoom * 10))
        self._pt_bg3_tex_zoom_slider.setToolTip("Scale the bg3 texture (0.1x – 10.0x)")
        self._pt_bg3_tex_zoom_slider.valueChanged.connect(self._on_pt_bg3_tex_zoom_slider)
        bg3_tex_zoom_row.addWidget(self._pt_bg3_tex_zoom_slider, stretch=1)
        self._pt_bg3_tex_zoom_spin = QDoubleSpinBox()
        self._pt_bg3_tex_zoom_spin.setRange(0.1, 10.0)
        self._pt_bg3_tex_zoom_spin.setSingleStep(0.1)
        self._pt_bg3_tex_zoom_spin.setDecimals(2)
        self._pt_bg3_tex_zoom_spin.setSuffix("x")
        self._pt_bg3_tex_zoom_spin.setValue(tool.bg3_texture_zoom)
        self._pt_bg3_tex_zoom_spin.setFixedWidth(70)
        self._pt_bg3_tex_zoom_spin.setToolTip("Scale the bg3 texture (0.1x – 10.0x)")
        self._pt_bg3_tex_zoom_spin.valueChanged.connect(self._on_pt_bg3_tex_zoom_spin)
        bg3_tex_zoom_row.addWidget(self._pt_bg3_tex_zoom_spin)
        bg3_tex_sec_layout.addLayout(bg3_tex_zoom_row)

        bg3_tex_rot_row = QHBoxLayout()
        bg3_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._pt_bg3_tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_tex_rotation_slider.setRange(0, 359)
        self._pt_bg3_tex_rotation_slider.setValue(int(tool.bg3_texture_rotation))
        self._pt_bg3_tex_rotation_slider.setToolTip("Rotate the bg3 texture (0° – 359°)")
        self._pt_bg3_tex_rotation_slider.valueChanged.connect(self._on_pt_bg3_tex_rot_slider)
        bg3_tex_rot_row.addWidget(self._pt_bg3_tex_rotation_slider, stretch=1)
        self._pt_bg3_tex_rotation_spin = QSpinBox()
        self._pt_bg3_tex_rotation_spin.setRange(0, 359)
        self._pt_bg3_tex_rotation_spin.setSuffix("°")
        self._pt_bg3_tex_rotation_spin.setWrapping(True)
        self._pt_bg3_tex_rotation_spin.setValue(int(tool.bg3_texture_rotation))
        self._pt_bg3_tex_rotation_spin.setFixedWidth(60)
        self._pt_bg3_tex_rotation_spin.setToolTip("Rotate the bg3 texture (0° – 359°)")
        self._pt_bg3_tex_rotation_spin.valueChanged.connect(self._on_pt_bg3_tex_rot_spin)
        bg3_tex_rot_row.addWidget(self._pt_bg3_tex_rotation_spin)
        bg3_tex_sec_layout.addLayout(bg3_tex_rot_row)

        self._pt_bg3_tex_rot_buttons: list[QPushButton] = []
        bg3_tex_rot_btn_row = QHBoxLayout()
        bg3_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.bg3_texture_rotation))
            btn.setToolTip(f"Set bg3 texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_bg3_tex_rot_preset(d))
            bg3_tex_rot_btn_row.addWidget(btn)
            self._pt_bg3_tex_rot_buttons.append(btn)
        bg3_tex_rot_btn_row.addStretch()
        bg3_tex_sec_layout.addLayout(bg3_tex_rot_btn_row)

        vl.addWidget(self._pt_bg3_texture_section)
        self._pt_bg3_texture_section.setVisible(is_bg3_texture)

        # BG3 Width
        self._pt_bg3_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_width_slider.setRange(1, 200)
        self._pt_bg3_width_slider.setValue(int(tool.bg3_width * 2))
        self._pt_bg3_width_slider.setToolTip("bg3 path width in mm (0.5 – 100.0)")
        self._pt_bg3_width_slider.valueChanged.connect(self._on_pt_bg3_width_slider)
        bg3_w_row = QHBoxLayout()
        bg3_w_row.addWidget(QLabel("Width:"))
        bg3_w_row.addWidget(self._pt_bg3_width_slider, stretch=1)
        self._pt_bg3_width_spin = QDoubleSpinBox()
        self._pt_bg3_width_spin.setRange(0.5, 100.0)
        self._pt_bg3_width_spin.setSingleStep(0.5)
        self._pt_bg3_width_spin.setValue(tool.bg3_width)
        self._pt_bg3_width_spin.setFixedWidth(65)
        self._pt_bg3_width_spin.setToolTip("bg3 path width in mm (0.5 – 100.0)")
        self._pt_bg3_width_spin.valueChanged.connect(self._on_pt_bg3_width_spin)
        bg3_w_row.addWidget(self._pt_bg3_width_spin)
        vl.addLayout(bg3_w_row)

        # BG3 Line Type
        bg3_lt_row = QHBoxLayout()
        bg3_lt_row.addWidget(QLabel("Type:"))
        self._pt_bg3_line_type_combo = QComboBox()
        self._pt_bg3_line_type_combo.addItems(_LINE_TYPES)
        self._pt_bg3_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(tool.bg3_line_type, "Solid"),
        )
        self._pt_bg3_line_type_combo.setToolTip("Choose bg3 line style: Solid, Dashed, or Dotted")
        self._pt_bg3_line_type_combo.currentTextChanged.connect(self._on_bg3_line_type_changed)
        bg3_lt_row.addWidget(self._pt_bg3_line_type_combo, stretch=1)
        vl.addLayout(bg3_lt_row)

        # BG3 Dash/Gap/Cap container (hidden when solid)
        self._pt_bg3_dash_container = QWidget()
        bg3_dash_c_layout = QVBoxLayout(self._pt_bg3_dash_container)
        bg3_dash_c_layout.setContentsMargins(0, 0, 0, 0)

        bg3_dash_row = QHBoxLayout()
        bg3_dash_row.addWidget(QLabel("Dash:"))
        self._pt_bg3_dash_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_dash_slider.setRange(1, 300)
        self._pt_bg3_dash_slider.setValue(max(1, round(tool.bg3_dash_length * 10)))
        self._pt_bg3_dash_slider.setToolTip("bg3 dash element length in mm (0.1 – 30.0)")
        self._pt_bg3_dash_slider.valueChanged.connect(self._on_pt_bg3_dash_slider)
        bg3_dash_row.addWidget(self._pt_bg3_dash_slider, stretch=1)
        self._pt_bg3_dash_spin = QDoubleSpinBox()
        self._pt_bg3_dash_spin.setRange(0.1, 30.0)
        self._pt_bg3_dash_spin.setSingleStep(0.1)
        self._pt_bg3_dash_spin.setDecimals(1)
        self._pt_bg3_dash_spin.setValue(tool.bg3_dash_length)
        self._pt_bg3_dash_spin.setFixedWidth(60)
        self._pt_bg3_dash_spin.setToolTip("bg3 dash element length in mm (0.1 – 30.0)")
        self._pt_bg3_dash_spin.valueChanged.connect(self._on_pt_bg3_dash_spin)
        bg3_dash_row.addWidget(self._pt_bg3_dash_spin)
        bg3_dash_c_layout.addLayout(bg3_dash_row)

        bg3_gap_row = QHBoxLayout()
        bg3_gap_row.addWidget(QLabel("Gap:"))
        self._pt_bg3_gap_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_gap_slider.setRange(1, 300)
        self._pt_bg3_gap_slider.setValue(max(1, round(tool.bg3_gap_length * 10)))
        self._pt_bg3_gap_slider.setToolTip("bg3 gap between elements in mm (0.1 – 30.0)")
        self._pt_bg3_gap_slider.valueChanged.connect(self._on_pt_bg3_gap_slider)
        bg3_gap_row.addWidget(self._pt_bg3_gap_slider, stretch=1)
        self._pt_bg3_gap_spin = QDoubleSpinBox()
        self._pt_bg3_gap_spin.setRange(0.1, 30.0)
        self._pt_bg3_gap_spin.setSingleStep(0.1)
        self._pt_bg3_gap_spin.setDecimals(1)
        self._pt_bg3_gap_spin.setValue(tool.bg3_gap_length)
        self._pt_bg3_gap_spin.setFixedWidth(60)
        self._pt_bg3_gap_spin.setToolTip("bg3 gap between elements in mm (0.1 – 30.0)")
        self._pt_bg3_gap_spin.valueChanged.connect(self._on_pt_bg3_gap_spin)
        bg3_gap_row.addWidget(self._pt_bg3_gap_spin)
        bg3_dash_c_layout.addLayout(bg3_gap_row)

        bg3_cap_row = QHBoxLayout()
        bg3_cap_row.addWidget(QLabel("Cap:"))
        self._pt_bg3_cap_combo = QComboBox()
        self._pt_bg3_cap_combo.addItems(_CAP_TYPES)
        self._pt_bg3_cap_combo.setCurrentText(_CAP_REVERSE.get(tool.bg3_dash_cap, "Flat"))
        self._pt_bg3_cap_combo.setToolTip("Cap style for bg3 dash endpoints: Flat, Round, or Square")
        self._pt_bg3_cap_combo.currentTextChanged.connect(self._on_bg3_cap_changed)
        bg3_cap_row.addWidget(self._pt_bg3_cap_combo, stretch=1)
        bg3_dash_c_layout.addLayout(bg3_cap_row)

        self._pt_bg3_dash_container.setEnabled(tool.bg3_line_type != "solid")
        vl.addWidget(self._pt_bg3_dash_container)

        # BG3 Opacity
        bg3_opacity_row = QHBoxLayout()
        bg3_opacity_row.addWidget(QLabel("Opacity:"))
        self._pt_bg3_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_opacity_slider.setRange(0, 100)
        self._pt_bg3_opacity_slider.setValue(round(tool.bg3_opacity * 100))
        self._pt_bg3_opacity_slider.setToolTip("bg3 opacity (0 – 100%)")
        self._pt_bg3_opacity_slider.valueChanged.connect(self._on_pt_bg3_opacity_slider)
        bg3_opacity_row.addWidget(self._pt_bg3_opacity_slider, stretch=1)
        self._pt_bg3_opacity_spin = QSpinBox()
        self._pt_bg3_opacity_spin.setRange(0, 100)
        self._pt_bg3_opacity_spin.setSuffix("%")
        self._pt_bg3_opacity_spin.setValue(round(tool.bg3_opacity * 100))
        self._pt_bg3_opacity_spin.setFixedWidth(60)
        self._pt_bg3_opacity_spin.setToolTip("bg3 opacity (0 – 100%)")
        self._pt_bg3_opacity_spin.valueChanged.connect(self._on_pt_bg3_opacity_spin)
        bg3_opacity_row.addWidget(self._pt_bg3_opacity_spin)
        vl.addLayout(bg3_opacity_row)

        # BG3 Hardness — directly below Opacity.
        bg3_hardness_row = QHBoxLayout()
        bg3_hardness_row.addWidget(QLabel("Hardness:"))
        self._pt_bg3_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._pt_bg3_hardness_slider.setRange(0, 100)
        self._pt_bg3_hardness_slider.setValue(round(float(getattr(tool, "bg3_hardness", 1.0)) * 100))
        self._pt_bg3_hardness_slider.setToolTip(
            "bg3 outer-edge hardness — 100% = crisp, lower = feathered halo."
        )
        self._pt_bg3_hardness_slider.valueChanged.connect(self._on_pt_bg3_hardness_slider)
        bg3_hardness_row.addWidget(self._pt_bg3_hardness_slider, stretch=1)
        self._pt_bg3_hardness_spin = QSpinBox()
        self._pt_bg3_hardness_spin.setRange(0, 100)
        self._pt_bg3_hardness_spin.setSuffix("%")
        self._pt_bg3_hardness_spin.setValue(round(float(getattr(tool, "bg3_hardness", 1.0)) * 100))
        self._pt_bg3_hardness_spin.setFixedWidth(60)
        self._pt_bg3_hardness_spin.setToolTip("bg3 outer-edge hardness (0 = soft, 100 = crisp)")
        self._pt_bg3_hardness_spin.valueChanged.connect(self._on_pt_bg3_hardness_spin)
        bg3_hardness_row.addWidget(self._pt_bg3_hardness_spin)
        vl.addLayout(bg3_hardness_row)

        # Render-as-ring toggle for bg3 — same idea as bg/bg2.
        self._pt_bg3_as_ring_cb = QCheckBox("Render as Ring")
        self._pt_bg3_as_ring_cb.setChecked(bool(getattr(tool, "bg3_as_ring", False)))
        self._pt_bg3_as_ring_cb.setToolTip(
            "When enabled, bg3 is drawn as a ring — the main line's footprint\n"
            "is subtracted from the bg3 stroke so a semi-transparent main line\n"
            "does not reveal the bg3 color underneath.\n"
            "Solid lines only (no dashes / textures / jitter)."
        )
        self._pt_bg3_as_ring_cb.toggled.connect(self._on_pt_bg3_as_ring_toggled)
        vl.addWidget(self._pt_bg3_as_ring_cb)

        # Populate texture filter combos + initial thumbnail grid.
        self._refresh_bg3_texture_browser()

        return container

    def _on_pt_num_bg_changed(self, text: str) -> None:
        # The dropdown is only enabled when bg_enabled is True, so we
        # never need to auto-flip bg1 on here.
        bg2_enabled = text in ("2", "3")
        bg3_enabled = (text == "3")
        if self._path_tool:
            self._path_tool.bg2_enabled = bg2_enabled
            self._path_tool.bg3_enabled = bg3_enabled
        self._pt_sync_bg_tabs()
        self._apply_to_selected(bg2_enabled=bg2_enabled, bg3_enabled=bg3_enabled)

    def _pt_sync_bg_tabs(self) -> None:
        """Update the BG tab-button enable mask + which container is
        visible, using the current tool state (bg_enabled / bg2_enabled /
        bg3_enabled) as the source of truth.  If the currently-checked
        tab points at a now-disabled slot, snap back to the first
        enabled tab (BG 1 preferred).

        Enabled mask rules — ALL three tabs follow bg_enabled first:
          bg_enabled off → NONE of the tabs are clickable
          bg_enabled on  → BG 1 always clickable; BG 2 iff bg2_enabled;
                           BG 3 iff bg3_enabled.
        Container setEnabled mirrors the mask so the editable widgets
        inside each container follow the tab availability.
        """
        if not hasattr(self, "_pt_bg_tab_btns") or not self._path_tool:
            return
        bg_master = bool(self._path_tool.bg_enabled)
        bg2_ok = bg_master and bool(self._path_tool.bg2_enabled)
        bg3_ok = bg_master and bool(self._path_tool.bg3_enabled)
        # Dropdown follows the master flag.
        if hasattr(self, "_pt_num_bg_combo"):
            self._pt_num_bg_combo.setEnabled(bg_master)
        self._pt_bg_tab_btns[0].setEnabled(bg_master)
        self._pt_bg_tab_btns[1].setEnabled(bg2_ok)
        self._pt_bg_tab_btns[2].setEnabled(bg3_ok)
        # Every container must be setEnabled according to its own master
        # flag so the widgets inside are editable when the matching tab
        # is clickable.  (BG2/BG3 containers were previously never
        # setEnabled after creation, which left them greyed out.)
        self._pt_bg_container.setEnabled(bg_master)
        if hasattr(self, "_pt_bg2_container"):
            self._pt_bg2_container.setEnabled(bg2_ok)
        if hasattr(self, "_pt_bg3_container"):
            self._pt_bg3_container.setEnabled(bg3_ok)
        # Snap active tab to the first enabled slot if the current one
        # is no longer clickable.
        active = self._pt_bg_tab_group.checkedId()
        enabled_mask = (bg_master, bg2_ok, bg3_ok)
        if active < 0 or not enabled_mask[active]:
            new_active = -1
            for i, en in enumerate(enabled_mask):
                if en:
                    new_active = i
                    break
            self._pt_bg_tab_group.blockSignals(True)
            if new_active >= 0:
                self._pt_bg_tab_btns[new_active].setChecked(True)
            else:
                # bg_enabled off: no tab checked, no container visible.
                checked = self._pt_bg_tab_group.checkedButton()
                if checked is not None:
                    checked.setAutoExclusive(False)
                    checked.setChecked(False)
                    checked.setAutoExclusive(True)
            self._pt_bg_tab_group.blockSignals(False)
            active = new_active
        # Apply exclusive container visibility.
        self._pt_bg_container.setVisible(active == 0)
        if hasattr(self, "_pt_bg2_container"):
            self._pt_bg2_container.setVisible(active == 1)
        if hasattr(self, "_pt_bg3_container"):
            self._pt_bg3_container.setVisible(active == 2)

    def _on_pt_bg_tab_changed(self, btn_id: int, checked: bool) -> None:
        """Called when the user clicks one of the BG tab buttons."""
        if not checked:
            return
        self._pt_bg_container.setVisible(btn_id == 0)
        if hasattr(self, "_pt_bg2_container"):
            self._pt_bg2_container.setVisible(btn_id == 1)
        if hasattr(self, "_pt_bg3_container"):
            self._pt_bg3_container.setVisible(btn_id == 2)

    # ---- BG2 Paint Mode + Color ----

    def _on_bg2_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        use_texture = (button_id == 1)
        if use_texture:
            self._pt_bg2_color_section.setVisible(False)
            self._pt_bg2_texture_section.setVisible(True)
            # Fallback: keep existing texture_id if any, else leave empty.
        else:
            self._pt_bg2_color_section.setVisible(True)
            self._pt_bg2_texture_section.setVisible(False)
            self._path_tool.bg2_texture_id = ""
            self._apply_to_selected(bg2_texture_id="")

    def _on_bg2_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._path_tool.bg2_color), self.dock, "Pick BG2 Color",
        )
        if color.isValid():
            self._path_tool.bg2_color = color.name()
            update_color_btn(self._pt_bg2_color_btn, color)
            self._apply_to_selected(bg2_color=color.name())

    # ---- BG2 Texture browser ----

    def _refresh_bg2_texture_browser(self) -> None:
        self._refresh_bg2_texture_filter_combos()
        self._rebuild_bg2_texture_browser()

    def _refresh_bg2_texture_filter_combos(self) -> None:
        self._pt_bg2_tex_game_combo.blockSignals(True)
        current_game = self._pt_bg2_tex_game_combo.currentText()
        self._pt_bg2_tex_game_combo.clear()
        self._pt_bg2_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._pt_bg2_tex_game_combo.addItem(g)
        idx = self._pt_bg2_tex_game_combo.findText(current_game)
        if idx >= 0:
            self._pt_bg2_tex_game_combo.setCurrentIndex(idx)
        self._pt_bg2_tex_game_combo.blockSignals(False)

        self._pt_bg2_tex_category_combo.blockSignals(True)
        current_cat = self._pt_bg2_tex_category_combo.currentText()
        self._pt_bg2_tex_category_combo.clear()
        self._pt_bg2_tex_category_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._pt_bg2_tex_category_combo.addItem(cat)
        idx = self._pt_bg2_tex_category_combo.findText(current_cat)
        if idx >= 0:
            self._pt_bg2_tex_category_combo.setCurrentIndex(idx)
        self._pt_bg2_tex_category_combo.blockSignals(False)

    def _on_bg2_tex_filter_changed(self) -> None:
        self._rebuild_bg2_texture_browser()
        self._sync_bg2_texture_sidebar()

    def _filtered_bg2_browser_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._pt_bg2_tex_game_combo.currentText()
        category = self._pt_bg2_tex_category_combo.currentText()
        search = self._pt_bg2_tex_search_edit.text().strip().lower()
        scope = (
            self._pt_bg2_tex_scope_combo.currentText()
            if hasattr(self, "_pt_bg2_tex_scope_combo") else "All"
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

    def _rebuild_bg2_texture_browser(self) -> None:
        for btn in list(self._bg2_texture_browser_buttons.values()):
            try:
                self._pt_bg2_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._bg2_texture_browser_buttons.clear()

        filtered = self._filtered_bg2_browser_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_bg2_texture_thumb(tex)
            row = i // cols
            col = i % cols
            self._pt_bg2_tex_grid_layout.addWidget(btn, row, col)
            self._bg2_texture_browser_buttons[tex.id] = btn
        self._update_bg2_texture_selection()

    def _make_bg2_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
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
        btn.clicked.connect(lambda checked=False, t=tex: self._on_bg2_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _on_bg2_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_bg2_browser_texture = tex
        self._path_tool.bg2_texture_id = tex.id
        self._update_bg2_texture_selection()
        if self._pt_bg2_texture_sidebar and self._pt_bg2_texture_sidebar.isVisible():
            self._pt_bg2_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(bg2_texture_id=tex.id)

    def _update_bg2_texture_selection(self) -> None:
        sel_id = self._selected_bg2_browser_texture.id if self._selected_bg2_browser_texture else None
        for tex_id, btn in self._bg2_texture_browser_buttons.items():
            if sel_id and tex_id == sel_id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_toggle_bg2_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._pt_bg2_texture_sidebar:
                self._pt_bg2_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._pt_bg2_texture_sidebar.texture_clicked.connect(self._on_bg2_tex_sidebar_clicked)
                self._pt_bg2_texture_sidebar.closed.connect(self._on_bg2_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._pt_bg2_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._pt_bg2_texture_sidebar, Qt.Orientation.Horizontal)
            self._pt_bg2_texture_sidebar.show()
            self._sync_bg2_texture_sidebar()
        else:
            if self._pt_bg2_texture_sidebar:
                self._pt_bg2_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_bg2_texture_sidebar(self) -> None:
        if not self._pt_bg2_texture_sidebar or not self._pt_bg2_texture_sidebar.isVisible():
            return
        filtered = self._filtered_bg2_browser_textures()
        selected_id = self._selected_bg2_browser_texture.id if self._selected_bg2_browser_texture else None
        self._pt_bg2_texture_sidebar.set_textures(filtered, selected_id)

    def _on_bg2_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_bg2_texture_clicked(tex)

    def _on_bg2_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_pt_bg2_tex_expand_btn"):
                self._pt_bg2_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # ---- BG2 Texture zoom/rotation + rotation presets ----

    def _on_pt_bg2_tex_zoom_slider(self, value: int) -> None:
        zoom = value / 10.0
        self._pt_bg2_tex_zoom_spin.blockSignals(True)
        self._pt_bg2_tex_zoom_spin.setValue(zoom)
        self._pt_bg2_tex_zoom_spin.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg2_texture_zoom = zoom
            self._apply_to_selected(bg2_texture_zoom=zoom)

    def _on_pt_bg2_tex_zoom_spin(self, value: float) -> None:
        self._pt_bg2_tex_zoom_slider.blockSignals(True)
        self._pt_bg2_tex_zoom_slider.setValue(int(value * 10))
        self._pt_bg2_tex_zoom_slider.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg2_texture_zoom = value
            self._apply_to_selected(bg2_texture_zoom=value)

    def _on_pt_bg2_tex_rot_slider(self, value: int) -> None:
        self._pt_bg2_tex_rotation_spin.blockSignals(True)
        self._pt_bg2_tex_rotation_spin.setValue(value)
        self._pt_bg2_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg2_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg2_texture_rotation = float(value)
            self._apply_to_selected(bg2_texture_rotation=float(value))

    def _on_pt_bg2_tex_rot_spin(self, value: int) -> None:
        self._pt_bg2_tex_rotation_slider.blockSignals(True)
        self._pt_bg2_tex_rotation_slider.setValue(value)
        self._pt_bg2_tex_rotation_slider.blockSignals(False)
        for btn in self._pt_bg2_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg2_texture_rotation = float(value)
            self._apply_to_selected(bg2_texture_rotation=float(value))

    def _on_bg2_tex_rot_preset(self, deg: int) -> None:
        self._pt_bg2_tex_rotation_slider.blockSignals(True)
        self._pt_bg2_tex_rotation_slider.setValue(deg)
        self._pt_bg2_tex_rotation_slider.blockSignals(False)
        self._pt_bg2_tex_rotation_spin.blockSignals(True)
        self._pt_bg2_tex_rotation_spin.setValue(deg)
        self._pt_bg2_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg2_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == deg)
        if self._path_tool:
            self._path_tool.bg2_texture_rotation = float(deg)
            self._apply_to_selected(bg2_texture_rotation=float(deg))

    # ---- BG2 Width / Line Type / Dash / Gap / Cap / Opacity / Hardness ----

    def _on_pt_bg2_width_slider(self, value: int) -> None:
        w = value / 2.0
        self._pt_bg2_width_spin.blockSignals(True)
        self._pt_bg2_width_spin.setValue(w)
        self._pt_bg2_width_spin.blockSignals(False)
        self._path_tool.bg2_width = w
        self._apply_to_selected(bg2_width=w)

    def _on_pt_bg2_width_spin(self, value: float) -> None:
        self._pt_bg2_width_slider.blockSignals(True)
        self._pt_bg2_width_slider.setValue(int(value * 2))
        self._pt_bg2_width_slider.blockSignals(False)
        self._path_tool.bg2_width = value
        self._apply_to_selected(bg2_width=value)

    def _on_bg2_line_type_changed(self, text: str) -> None:
        lt = _LINE_TYPE_MAP.get(text, "solid")
        self._path_tool.bg2_line_type = lt
        self._pt_bg2_dash_container.setEnabled(lt != "solid")
        self._apply_to_selected(bg2_line_type=lt)

    def _on_pt_bg2_dash_slider(self, value: int) -> None:
        v = value / 10.0
        self._pt_bg2_dash_spin.blockSignals(True)
        self._pt_bg2_dash_spin.setValue(v)
        self._pt_bg2_dash_spin.blockSignals(False)
        self._path_tool.bg2_dash_length = v
        self._apply_to_selected(bg2_dash_length=v)

    def _on_pt_bg2_dash_spin(self, value: float) -> None:
        self._pt_bg2_dash_slider.blockSignals(True)
        self._pt_bg2_dash_slider.setValue(max(1, round(value * 10)))
        self._pt_bg2_dash_slider.blockSignals(False)
        self._path_tool.bg2_dash_length = value
        self._apply_to_selected(bg2_dash_length=value)

    def _on_pt_bg2_gap_slider(self, value: int) -> None:
        v = value / 10.0
        self._pt_bg2_gap_spin.blockSignals(True)
        self._pt_bg2_gap_spin.setValue(v)
        self._pt_bg2_gap_spin.blockSignals(False)
        self._path_tool.bg2_gap_length = v
        self._apply_to_selected(bg2_gap_length=v)

    def _on_pt_bg2_gap_spin(self, value: float) -> None:
        self._pt_bg2_gap_slider.blockSignals(True)
        self._pt_bg2_gap_slider.setValue(max(1, round(value * 10)))
        self._pt_bg2_gap_slider.blockSignals(False)
        self._path_tool.bg2_gap_length = value
        self._apply_to_selected(bg2_gap_length=value)

    def _on_bg2_cap_changed(self, text: str) -> None:
        cap = _CAP_MAP.get(text, "flat")
        self._path_tool.bg2_dash_cap = cap
        self._apply_to_selected(bg2_dash_cap=cap)

    def _on_pt_bg2_opacity_slider(self, value: int) -> None:
        self._pt_bg2_opacity_spin.blockSignals(True)
        self._pt_bg2_opacity_spin.setValue(value)
        self._pt_bg2_opacity_spin.blockSignals(False)
        self._path_tool.bg2_opacity = value / 100.0
        self._apply_to_selected(bg2_opacity=value / 100.0)

    def _on_pt_bg2_opacity_spin(self, value: int) -> None:
        self._pt_bg2_opacity_slider.blockSignals(True)
        self._pt_bg2_opacity_slider.setValue(value)
        self._pt_bg2_opacity_slider.blockSignals(False)
        self._path_tool.bg2_opacity = value / 100.0
        self._apply_to_selected(bg2_opacity=value / 100.0)

    def _on_pt_bg2_hardness_slider(self, value: int) -> None:
        self._pt_bg2_hardness_spin.blockSignals(True)
        self._pt_bg2_hardness_spin.setValue(value)
        self._pt_bg2_hardness_spin.blockSignals(False)
        self._path_tool.bg2_hardness = value / 100.0
        self._apply_to_selected(bg2_hardness=value / 100.0)

    def _on_pt_bg2_hardness_spin(self, value: int) -> None:
        self._pt_bg2_hardness_slider.blockSignals(True)
        self._pt_bg2_hardness_slider.setValue(value)
        self._pt_bg2_hardness_slider.blockSignals(False)
        self._path_tool.bg2_hardness = value / 100.0
        self._apply_to_selected(bg2_hardness=value / 100.0)

    # --- Background Path ---

    def _on_bg_toggled(self, checked: bool) -> None:
        self._path_tool.bg_enabled = checked
        if checked:
            # Auto-set BG width to match FG width on first enable
            fg_width = self._path_tool.width
            self._path_tool.bg_width = fg_width
            self._pt_bg_width_slider.blockSignals(True)
            self._pt_bg_width_slider.setValue(int(fg_width * 2))
            self._pt_bg_width_slider.blockSignals(False)
            self._pt_bg_width_spin.blockSignals(True)
            self._pt_bg_width_spin.setValue(fg_width)
            self._pt_bg_width_spin.blockSignals(False)
        self._pt_bg_container.setEnabled(checked)
        # Number-of-paths dropdown is gated by bg_enabled — unchecking
        # the master disables the dropdown; re-checking restores it.
        self._pt_num_bg_combo.setEnabled(checked)
        self._pt_sync_bg_tabs()
        self._apply_to_selected(bg_enabled=checked)

    def _on_bg_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._path_tool.bg_color), self.dock, "Pick Background Color",
        )
        if color.isValid():
            self._path_tool.bg_color = color.name()
            update_color_btn(self._pt_bg_color_btn, color)
            self._apply_to_selected(bg_color=color.name())

    def _on_bg_line_type_changed(self, text: str) -> None:
        lt = _LINE_TYPE_MAP.get(text, "solid")
        self._path_tool.bg_line_type = lt
        self._pt_bg_dash_container.setEnabled(lt != "solid")
        self._apply_to_selected(bg_line_type=lt)

    def _on_bg_cap_changed(self, text: str) -> None:
        cap = _CAP_MAP.get(text, "flat")
        self._path_tool.bg_dash_cap = cap
        self._apply_to_selected(bg_dash_cap=cap)

    # --- BG Texture ---

    def _on_bg_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not self._path_tool:
            return
        is_texture = button_id == 1
        self._pt_bg_color_section.setVisible(not is_texture)
        self._pt_bg_texture_section.setVisible(is_texture)
        if not is_texture:
            self._path_tool.bg_texture_id = ""
            self._apply_to_selected(bg_texture_id="")

    def _refresh_bg_texture_browser(self) -> None:
        self._refresh_bg_texture_filter_combos()
        self._rebuild_bg_texture_browser()

    def _refresh_bg_texture_filter_combos(self) -> None:
        self._pt_bg_tex_game_combo.blockSignals(True)
        current_game = self._pt_bg_tex_game_combo.currentText()
        self._pt_bg_tex_game_combo.clear()
        self._pt_bg_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._pt_bg_tex_game_combo.addItem(g)
        idx = self._pt_bg_tex_game_combo.findText(current_game)
        if idx >= 0:
            self._pt_bg_tex_game_combo.setCurrentIndex(idx)
        self._pt_bg_tex_game_combo.blockSignals(False)

        self._pt_bg_tex_category_combo.blockSignals(True)
        current_cat = self._pt_bg_tex_category_combo.currentText()
        self._pt_bg_tex_category_combo.clear()
        self._pt_bg_tex_category_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._pt_bg_tex_category_combo.addItem(cat)
        idx = self._pt_bg_tex_category_combo.findText(current_cat)
        if idx >= 0:
            self._pt_bg_tex_category_combo.setCurrentIndex(idx)
        self._pt_bg_tex_category_combo.blockSignals(False)

    def _on_bg_tex_filter_changed(self) -> None:
        self._rebuild_bg_texture_browser()
        self._sync_bg_texture_sidebar()

    def _filtered_bg_browser_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._pt_bg_tex_game_combo.currentText()
        category = self._pt_bg_tex_category_combo.currentText()
        search = self._pt_bg_tex_search_edit.text().strip().lower()
        scope = (
            self._pt_bg_tex_scope_combo.currentText()
            if hasattr(self, "_pt_bg_tex_scope_combo") else "All"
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

    def _rebuild_bg_texture_browser(self) -> None:
        for btn in list(self._bg_texture_browser_buttons.values()):
            try:
                self._pt_bg_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._bg_texture_browser_buttons.clear()

        filtered = self._filtered_bg_browser_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_bg_texture_thumb(tex)
            row = i // cols
            col = i % cols
            self._pt_bg_tex_grid_layout.addWidget(btn, row, col)
            self._bg_texture_browser_buttons[tex.id] = btn
        self._update_bg_texture_selection()

    def _make_bg_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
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
        btn.clicked.connect(lambda checked=False, t=tex: self._on_bg_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _on_bg_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_bg_browser_texture = tex
        self._path_tool.bg_texture_id = tex.id
        self._update_bg_texture_selection()
        if self._pt_bg_texture_sidebar and self._pt_bg_texture_sidebar.isVisible():
            self._pt_bg_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(bg_texture_id=tex.id)

    def _update_bg_texture_selection(self) -> None:
        sel_id = self._selected_bg_browser_texture.id if self._selected_bg_browser_texture else None
        for tex_id, btn in self._bg_texture_browser_buttons.items():
            if sel_id and tex_id == sel_id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_toggle_bg_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._pt_bg_texture_sidebar:
                self._pt_bg_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._pt_bg_texture_sidebar.texture_clicked.connect(self._on_bg_tex_sidebar_clicked)
                self._pt_bg_texture_sidebar.closed.connect(self._on_bg_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._pt_bg_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._pt_bg_texture_sidebar, Qt.Orientation.Horizontal)
            self._pt_bg_texture_sidebar.show()
            self._sync_bg_texture_sidebar()
        else:
            if self._pt_bg_texture_sidebar:
                self._pt_bg_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_bg_texture_sidebar(self) -> None:
        if not self._pt_bg_texture_sidebar or not self._pt_bg_texture_sidebar.isVisible():
            return
        filtered = self._filtered_bg_browser_textures()
        selected_id = self._selected_bg_browser_texture.id if self._selected_bg_browser_texture else None
        self._pt_bg_texture_sidebar.set_textures(filtered, selected_id)

    def _on_bg_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_bg_texture_clicked(tex)

    def _on_bg_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_pt_bg_tex_expand_btn"):
                self._pt_bg_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_pt_bg_tex_zoom_slider(self, value: int) -> None:
        zoom = value / 10.0
        self._pt_bg_tex_zoom_spin.blockSignals(True)
        self._pt_bg_tex_zoom_spin.setValue(zoom)
        self._pt_bg_tex_zoom_spin.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg_texture_zoom = zoom
            self._apply_to_selected(bg_texture_zoom=zoom)

    def _on_pt_bg_tex_zoom_spin(self, value: float) -> None:
        self._pt_bg_tex_zoom_slider.blockSignals(True)
        self._pt_bg_tex_zoom_slider.setValue(int(value * 10))
        self._pt_bg_tex_zoom_slider.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg_texture_zoom = value
            self._apply_to_selected(bg_texture_zoom=value)

    def _on_pt_bg_tex_rot_slider(self, value: int) -> None:
        self._pt_bg_tex_rotation_spin.blockSignals(True)
        self._pt_bg_tex_rotation_spin.setValue(value)
        self._pt_bg_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg_texture_rotation = float(value)
            self._apply_to_selected(bg_texture_rotation=float(value))

    def _on_pt_bg_tex_rot_spin(self, value: int) -> None:
        self._pt_bg_tex_rotation_slider.blockSignals(True)
        self._pt_bg_tex_rotation_slider.setValue(value)
        self._pt_bg_tex_rotation_slider.blockSignals(False)
        for btn in self._pt_bg_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg_texture_rotation = float(value)
            self._apply_to_selected(bg_texture_rotation=float(value))

    def _on_bg_tex_rot_preset(self, deg: int) -> None:
        self._pt_bg_tex_rotation_slider.blockSignals(True)
        self._pt_bg_tex_rotation_slider.setValue(deg)
        self._pt_bg_tex_rotation_slider.blockSignals(False)
        self._pt_bg_tex_rotation_spin.blockSignals(True)
        self._pt_bg_tex_rotation_spin.setValue(deg)
        self._pt_bg_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == deg)
        if self._path_tool:
            self._path_tool.bg_texture_rotation = float(deg)
            self._apply_to_selected(bg_texture_rotation=float(deg))

    # --- Random ---

    def _on_random_toggled(self, checked: bool) -> None:
        self._path_tool.random = checked
        self._pt_random_container.setEnabled(checked)
        self._apply_to_selected(random=checked)

    def _on_amp_slider(self, value: int) -> None:
        real_val = value * 0.5
        self._path_tool.random_amplitude = real_val
        self._pt_amp_spin.blockSignals(True)
        self._pt_amp_spin.setValue(real_val)
        self._pt_amp_spin.blockSignals(False)
        self._apply_to_selected(random_amplitude=real_val)

    def _on_amp_spin(self, value: float) -> None:
        self._path_tool.random_amplitude = value
        self._pt_amp_slider.blockSignals(True)
        self._pt_amp_slider.setValue(round(value / 0.5))
        self._pt_amp_slider.blockSignals(False)
        self._apply_to_selected(random_amplitude=value)

    def _on_dist_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.random_distance = real_val
        self._pt_dist_spin.blockSignals(True)
        self._pt_dist_spin.setValue(real_val)
        self._pt_dist_spin.blockSignals(False)
        self._apply_to_selected(random_distance=real_val)

    def _on_dist_spin(self, value: float) -> None:
        self._path_tool.random_distance = value
        self._pt_dist_slider.blockSignals(True)
        self._pt_dist_slider.setValue(int(value * 100))
        self._pt_dist_slider.blockSignals(False)
        self._apply_to_selected(random_distance=value)

    def _on_endpoint_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._path_tool.random_endpoint = real_val
        self._pt_endpoint_spin.blockSignals(True)
        self._pt_endpoint_spin.setValue(real_val)
        self._pt_endpoint_spin.blockSignals(False)
        self._apply_to_selected(random_endpoint=real_val)

    def _on_endpoint_spin(self, value: float) -> None:
        self._path_tool.random_endpoint = value
        self._pt_endpoint_slider.blockSignals(True)
        self._pt_endpoint_slider.setValue(int(value * 10))
        self._pt_endpoint_slider.blockSignals(False)
        self._apply_to_selected(random_endpoint=value)

    def _on_offset_slider(self, value: int) -> None:
        real_val = value * 0.5
        self._path_tool.random_offset = real_val
        self._pt_offset_spin.blockSignals(True)
        self._pt_offset_spin.setValue(real_val)
        self._pt_offset_spin.blockSignals(False)
        self._apply_to_selected(random_offset=real_val)

    def _on_offset_spin(self, value: float) -> None:
        self._path_tool.random_offset = value
        self._pt_offset_slider.blockSignals(True)
        self._pt_offset_slider.setValue(round(value / 0.5))
        self._pt_offset_slider.blockSignals(False)
        self._apply_to_selected(random_offset=value)

    def _on_jitter_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._path_tool.random_jitter = real_val
        self._pt_jitter_spin.blockSignals(True)
        self._pt_jitter_spin.setValue(real_val)
        self._pt_jitter_spin.blockSignals(False)
        self._apply_to_selected(random_jitter=real_val)

    def _on_jitter_spin(self, value: float) -> None:
        self._path_tool.random_jitter = value
        self._pt_jitter_slider.blockSignals(True)
        self._pt_jitter_slider.setValue(round(value * 10))
        self._pt_jitter_slider.blockSignals(False)
        self._apply_to_selected(random_jitter=value)

    def _on_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.opacity = real_val
        self._pt_opacity_spin.blockSignals(True)
        self._pt_opacity_spin.setValue(value)
        self._pt_opacity_spin.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    def _on_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.opacity = real_val
        self._pt_opacity_slider.blockSignals(True)
        self._pt_opacity_slider.setValue(value)
        self._pt_opacity_slider.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    def _on_pt_bg_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.bg_opacity = real_val
        self._pt_bg_opacity_spin.blockSignals(True)
        self._pt_bg_opacity_spin.setValue(value)
        self._pt_bg_opacity_spin.blockSignals(False)
        self._apply_to_selected(bg_opacity=real_val)

    def _on_pt_bg_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.bg_opacity = real_val
        self._pt_bg_opacity_slider.blockSignals(True)
        self._pt_bg_opacity_slider.setValue(value)
        self._pt_bg_opacity_slider.blockSignals(False)
        self._apply_to_selected(bg_opacity=real_val)

    def _on_pt_bg_as_ring_toggled(self, checked: bool) -> None:
        self._path_tool.bg_as_ring = bool(checked)
        self._apply_to_selected(bg_as_ring=bool(checked))

    def _on_pt_bg2_as_ring_toggled(self, checked: bool) -> None:
        self._path_tool.bg2_as_ring = bool(checked)
        self._apply_to_selected(bg2_as_ring=bool(checked))

    # ---- BG3 Paint Mode + Color ----

    def _on_bg3_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        use_texture = (button_id == 1)
        if use_texture:
            self._pt_bg3_color_section.setVisible(False)
            self._pt_bg3_texture_section.setVisible(True)
            # Fallback: keep existing texture_id if any, else leave empty.
        else:
            self._pt_bg3_color_section.setVisible(True)
            self._pt_bg3_texture_section.setVisible(False)
            self._path_tool.bg3_texture_id = ""
            self._apply_to_selected(bg3_texture_id="")

    def _on_bg3_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._path_tool.bg3_color), self.dock, "Pick BG3 Color",
        )
        if color.isValid():
            self._path_tool.bg3_color = color.name()
            update_color_btn(self._pt_bg3_color_btn, color)
            self._apply_to_selected(bg3_color=color.name())

    # ---- BG3 Texture browser ----

    def _refresh_bg3_texture_browser(self) -> None:
        self._refresh_bg3_texture_filter_combos()
        self._rebuild_bg3_texture_browser()

    def _refresh_bg3_texture_filter_combos(self) -> None:
        self._pt_bg3_tex_game_combo.blockSignals(True)
        current_game = self._pt_bg3_tex_game_combo.currentText()
        self._pt_bg3_tex_game_combo.clear()
        self._pt_bg3_tex_game_combo.addItem("All")
        for g in self._texture_catalog.games():
            self._pt_bg3_tex_game_combo.addItem(g)
        idx = self._pt_bg3_tex_game_combo.findText(current_game)
        if idx >= 0:
            self._pt_bg3_tex_game_combo.setCurrentIndex(idx)
        self._pt_bg3_tex_game_combo.blockSignals(False)

        self._pt_bg3_tex_category_combo.blockSignals(True)
        current_cat = self._pt_bg3_tex_category_combo.currentText()
        self._pt_bg3_tex_category_combo.clear()
        self._pt_bg3_tex_category_combo.addItem("All")
        for cat in self._texture_catalog.categories():
            self._pt_bg3_tex_category_combo.addItem(cat)
        idx = self._pt_bg3_tex_category_combo.findText(current_cat)
        if idx >= 0:
            self._pt_bg3_tex_category_combo.setCurrentIndex(idx)
        self._pt_bg3_tex_category_combo.blockSignals(False)

    def _on_bg3_tex_filter_changed(self) -> None:
        self._rebuild_bg3_texture_browser()
        self._sync_bg3_texture_sidebar()

    def _filtered_bg3_browser_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._pt_bg3_tex_game_combo.currentText()
        category = self._pt_bg3_tex_category_combo.currentText()
        search = self._pt_bg3_tex_search_edit.text().strip().lower()
        scope = (
            self._pt_bg3_tex_scope_combo.currentText()
            if hasattr(self, "_pt_bg3_tex_scope_combo") else "All"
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

    def _rebuild_bg3_texture_browser(self) -> None:
        for btn in list(self._bg3_texture_browser_buttons.values()):
            try:
                self._pt_bg3_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._bg3_texture_browser_buttons.clear()

        filtered = self._filtered_bg3_browser_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_bg3_texture_thumb(tex)
            row = i // cols
            col = i % cols
            self._pt_bg3_tex_grid_layout.addWidget(btn, row, col)
            self._bg3_texture_browser_buttons[tex.id] = btn
        self._update_bg3_texture_selection()

    def _make_bg3_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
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
        btn.clicked.connect(lambda checked=False, t=tex: self._on_bg3_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _on_bg3_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_bg3_browser_texture = tex
        self._path_tool.bg3_texture_id = tex.id
        self._update_bg3_texture_selection()
        if self._pt_bg3_texture_sidebar and self._pt_bg3_texture_sidebar.isVisible():
            self._pt_bg3_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(bg3_texture_id=tex.id)

    def _update_bg3_texture_selection(self) -> None:
        sel_id = self._selected_bg3_browser_texture.id if self._selected_bg3_browser_texture else None
        for tex_id, btn in self._bg3_texture_browser_buttons.items():
            if sel_id and tex_id == sel_id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _on_toggle_bg3_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._pt_bg3_texture_sidebar:
                self._pt_bg3_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._pt_bg3_texture_sidebar.texture_clicked.connect(self._on_bg3_tex_sidebar_clicked)
                self._pt_bg3_texture_sidebar.closed.connect(self._on_bg3_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._pt_bg3_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._pt_bg3_texture_sidebar, Qt.Orientation.Horizontal)
            self._pt_bg3_texture_sidebar.show()
            self._sync_bg3_texture_sidebar()
        else:
            if self._pt_bg3_texture_sidebar:
                self._pt_bg3_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_bg3_texture_sidebar(self) -> None:
        if not self._pt_bg3_texture_sidebar or not self._pt_bg3_texture_sidebar.isVisible():
            return
        filtered = self._filtered_bg3_browser_textures()
        selected_id = self._selected_bg3_browser_texture.id if self._selected_bg3_browser_texture else None
        self._pt_bg3_texture_sidebar.set_textures(filtered, selected_id)

    def _on_bg3_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_bg3_texture_clicked(tex)

    def _on_bg3_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_pt_bg3_tex_expand_btn"):
                self._pt_bg3_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # ---- BG3 Texture zoom/rotation + rotation presets ----

    def _on_pt_bg3_tex_zoom_slider(self, value: int) -> None:
        zoom = value / 10.0
        self._pt_bg3_tex_zoom_spin.blockSignals(True)
        self._pt_bg3_tex_zoom_spin.setValue(zoom)
        self._pt_bg3_tex_zoom_spin.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg3_texture_zoom = zoom
            self._apply_to_selected(bg3_texture_zoom=zoom)

    def _on_pt_bg3_tex_zoom_spin(self, value: float) -> None:
        self._pt_bg3_tex_zoom_slider.blockSignals(True)
        self._pt_bg3_tex_zoom_slider.setValue(int(value * 10))
        self._pt_bg3_tex_zoom_slider.blockSignals(False)
        if self._path_tool:
            self._path_tool.bg3_texture_zoom = value
            self._apply_to_selected(bg3_texture_zoom=value)

    def _on_pt_bg3_tex_rot_slider(self, value: int) -> None:
        self._pt_bg3_tex_rotation_spin.blockSignals(True)
        self._pt_bg3_tex_rotation_spin.setValue(value)
        self._pt_bg3_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg3_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg3_texture_rotation = float(value)
            self._apply_to_selected(bg3_texture_rotation=float(value))

    def _on_pt_bg3_tex_rot_spin(self, value: int) -> None:
        self._pt_bg3_tex_rotation_slider.blockSignals(True)
        self._pt_bg3_tex_rotation_slider.setValue(value)
        self._pt_bg3_tex_rotation_slider.blockSignals(False)
        for btn in self._pt_bg3_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == value)
        if self._path_tool:
            self._path_tool.bg3_texture_rotation = float(value)
            self._apply_to_selected(bg3_texture_rotation=float(value))

    def _on_bg3_tex_rot_preset(self, deg: int) -> None:
        self._pt_bg3_tex_rotation_slider.blockSignals(True)
        self._pt_bg3_tex_rotation_slider.setValue(deg)
        self._pt_bg3_tex_rotation_slider.blockSignals(False)
        self._pt_bg3_tex_rotation_spin.blockSignals(True)
        self._pt_bg3_tex_rotation_spin.setValue(deg)
        self._pt_bg3_tex_rotation_spin.blockSignals(False)
        for btn in self._pt_bg3_tex_rot_buttons:
            btn.setChecked(int(btn.text()) == deg)
        if self._path_tool:
            self._path_tool.bg3_texture_rotation = float(deg)
            self._apply_to_selected(bg3_texture_rotation=float(deg))

    # ---- BG3 Width / Line Type / Dash / Gap / Cap / Opacity / Hardness ----

    def _on_pt_bg3_width_slider(self, value: int) -> None:
        w = value / 2.0
        self._pt_bg3_width_spin.blockSignals(True)
        self._pt_bg3_width_spin.setValue(w)
        self._pt_bg3_width_spin.blockSignals(False)
        self._path_tool.bg3_width = w
        self._apply_to_selected(bg3_width=w)

    def _on_pt_bg3_width_spin(self, value: float) -> None:
        self._pt_bg3_width_slider.blockSignals(True)
        self._pt_bg3_width_slider.setValue(int(value * 2))
        self._pt_bg3_width_slider.blockSignals(False)
        self._path_tool.bg3_width = value
        self._apply_to_selected(bg3_width=value)

    def _on_bg3_line_type_changed(self, text: str) -> None:
        lt = _LINE_TYPE_MAP.get(text, "solid")
        self._path_tool.bg3_line_type = lt
        self._pt_bg3_dash_container.setEnabled(lt != "solid")
        self._apply_to_selected(bg3_line_type=lt)

    def _on_pt_bg3_dash_slider(self, value: int) -> None:
        v = value / 10.0
        self._pt_bg3_dash_spin.blockSignals(True)
        self._pt_bg3_dash_spin.setValue(v)
        self._pt_bg3_dash_spin.blockSignals(False)
        self._path_tool.bg3_dash_length = v
        self._apply_to_selected(bg3_dash_length=v)

    def _on_pt_bg3_dash_spin(self, value: float) -> None:
        self._pt_bg3_dash_slider.blockSignals(True)
        self._pt_bg3_dash_slider.setValue(max(1, round(value * 10)))
        self._pt_bg3_dash_slider.blockSignals(False)
        self._path_tool.bg3_dash_length = value
        self._apply_to_selected(bg3_dash_length=value)

    def _on_pt_bg3_gap_slider(self, value: int) -> None:
        v = value / 10.0
        self._pt_bg3_gap_spin.blockSignals(True)
        self._pt_bg3_gap_spin.setValue(v)
        self._pt_bg3_gap_spin.blockSignals(False)
        self._path_tool.bg3_gap_length = v
        self._apply_to_selected(bg3_gap_length=v)

    def _on_pt_bg3_gap_spin(self, value: float) -> None:
        self._pt_bg3_gap_slider.blockSignals(True)
        self._pt_bg3_gap_slider.setValue(max(1, round(value * 10)))
        self._pt_bg3_gap_slider.blockSignals(False)
        self._path_tool.bg3_gap_length = value
        self._apply_to_selected(bg3_gap_length=value)

    def _on_bg3_cap_changed(self, text: str) -> None:
        cap = _CAP_MAP.get(text, "flat")
        self._path_tool.bg3_dash_cap = cap
        self._apply_to_selected(bg3_dash_cap=cap)

    def _on_pt_bg3_opacity_slider(self, value: int) -> None:
        self._pt_bg3_opacity_spin.blockSignals(True)
        self._pt_bg3_opacity_spin.setValue(value)
        self._pt_bg3_opacity_spin.blockSignals(False)
        self._path_tool.bg3_opacity = value / 100.0
        self._apply_to_selected(bg3_opacity=value / 100.0)

    def _on_pt_bg3_opacity_spin(self, value: int) -> None:
        self._pt_bg3_opacity_slider.blockSignals(True)
        self._pt_bg3_opacity_slider.setValue(value)
        self._pt_bg3_opacity_slider.blockSignals(False)
        self._path_tool.bg3_opacity = value / 100.0
        self._apply_to_selected(bg3_opacity=value / 100.0)

    def _on_pt_bg3_hardness_slider(self, value: int) -> None:
        self._pt_bg3_hardness_spin.blockSignals(True)
        self._pt_bg3_hardness_spin.setValue(value)
        self._pt_bg3_hardness_spin.blockSignals(False)
        self._path_tool.bg3_hardness = value / 100.0
        self._apply_to_selected(bg3_hardness=value / 100.0)

    def _on_pt_bg3_hardness_spin(self, value: int) -> None:
        self._pt_bg3_hardness_slider.blockSignals(True)
        self._pt_bg3_hardness_slider.setValue(value)
        self._pt_bg3_hardness_slider.blockSignals(False)
        self._path_tool.bg3_hardness = value / 100.0
        self._apply_to_selected(bg3_hardness=value / 100.0)

    def _on_pt_bg3_as_ring_toggled(self, checked: bool) -> None:
        self._path_tool.bg3_as_ring = bool(checked)
        self._apply_to_selected(bg3_as_ring=bool(checked))

    # --- Hardness ---

    def _on_pt_hardness_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.hardness = real_val
        self._pt_hardness_spin.blockSignals(True)
        self._pt_hardness_spin.setValue(value)
        self._pt_hardness_spin.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

    def _on_pt_hardness_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.hardness = real_val
        self._pt_hardness_slider.blockSignals(True)
        self._pt_hardness_slider.setValue(value)
        self._pt_hardness_slider.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

    def _on_pt_bg_hardness_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.bg_hardness = real_val
        self._pt_bg_hardness_spin.blockSignals(True)
        self._pt_bg_hardness_spin.setValue(value)
        self._pt_bg_hardness_spin.blockSignals(False)
        self._apply_to_selected(bg_hardness=real_val)

    def _on_pt_bg_hardness_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._path_tool.bg_hardness = real_val
        self._pt_bg_hardness_slider.blockSignals(True)
        self._pt_bg_hardness_slider.setValue(value)
        self._pt_bg_hardness_slider.blockSignals(False)
        self._apply_to_selected(bg_hardness=real_val)

    # --- Palette ---

    def _pt_refresh_palette_combo(self) -> None:
        self._pt_palette_combo.blockSignals(True)
        current = self._pt_palette_combo.currentText()
        self._pt_palette_combo.clear()
        for name in list_palettes():
            self._pt_palette_combo.addItem(name)
        idx = self._pt_palette_combo.findText(current)
        if idx >= 0:
            self._pt_palette_combo.setCurrentIndex(idx)
        self._pt_palette_combo.blockSignals(False)

    def _pt_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._pt_current_palette = load_palette(name)
        except FileNotFoundError:
            self._pt_current_palette = None
        self._pt_selected_palette_idx = -1
        self._pt_rebuild_color_grid()

    def _pt_rebuild_color_grid(self) -> None:
        for btn in self._pt_palette_color_buttons:
            try:
                self._pt_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._pt_palette_color_buttons.clear()

        # Also clear BG grid
        for btn in self._pt_bg_palette_color_buttons:
            try:
                if hasattr(self, "_pt_bg_color_grid_layout"):
                    self._pt_bg_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._pt_bg_palette_color_buttons.clear()
        self._pt_bg_selected_palette_idx = -1

        # Also clear BG2 grid
        for btn in self._pt_bg2_palette_color_buttons:
            try:
                if hasattr(self, "_pt_bg2_color_grid_layout"):
                    self._pt_bg2_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._pt_bg2_palette_color_buttons.clear()
        self._pt_bg2_selected_palette_idx = -1

        # Also clear BG3 grid
        for btn in self._pt_bg3_palette_color_buttons:
            try:
                if hasattr(self, "_pt_bg3_color_grid_layout"):
                    self._pt_bg3_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._pt_bg3_palette_color_buttons.clear()
        self._pt_bg3_selected_palette_idx = -1

        if not self._pt_current_palette:
            return

        for i, pc in enumerate(self._pt_current_palette.colors):
            # FG grid button
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._pt_on_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._pt_color_grid_layout.addWidget(btn, row, col)
            self._pt_palette_color_buttons.append(btn)

            # BG grid button
            if hasattr(self, "_pt_bg_color_grid_layout"):
                bg_btn = make_palette_swatch(pc.name, pc.color)
                bg_btn.clicked.connect(
                    lambda checked=False, idx=i: self._pt_on_bg_palette_color_clicked(idx)
                )
                self._pt_bg_color_grid_layout.addWidget(bg_btn, row, col)
                self._pt_bg_palette_color_buttons.append(bg_btn)

            # BG2 grid button
            if hasattr(self, "_pt_bg2_color_grid_layout"):
                bg2_btn = make_palette_swatch(pc.name, pc.color)
                bg2_btn.clicked.connect(
                    lambda checked=False, idx=i: self._pt_on_bg2_palette_color_clicked(idx)
                )
                self._pt_bg2_color_grid_layout.addWidget(bg2_btn, row, col)
                self._pt_bg2_palette_color_buttons.append(bg2_btn)

            # BG3 grid button
            if hasattr(self, "_pt_bg3_color_grid_layout"):
                bg3_btn = make_palette_swatch(pc.name, pc.color)
                bg3_btn.clicked.connect(
                    lambda checked=False, idx=i: self._pt_on_bg3_palette_color_clicked(idx)
                )
                self._pt_bg3_color_grid_layout.addWidget(bg3_btn, row, col)
                self._pt_bg3_palette_color_buttons.append(bg3_btn)

    def _pt_on_palette_color_clicked(self, idx: int) -> None:
        if not self._pt_current_palette or idx >= len(self._pt_current_palette.colors):
            return

        # Deselect previous
        if 0 <= self._pt_selected_palette_idx < len(self._pt_palette_color_buttons):
            old_pc = self._pt_current_palette.colors[self._pt_selected_palette_idx]
            self._pt_style_palette_btn(
                self._pt_palette_color_buttons[self._pt_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._pt_selected_palette_idx = idx
        pc = self._pt_current_palette.colors[idx]
        self._pt_style_palette_btn(
            self._pt_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set path color
        color = QColor(pc.color)
        self._path_tool.color = color.name()
        update_color_btn(self._pt_color_btn, color)
        self._apply_to_selected(color=color.name())

    def _pt_on_bg_palette_color_clicked(self, idx: int) -> None:
        if not self._pt_current_palette or idx >= len(self._pt_current_palette.colors):
            return

        # Deselect previous BG selection
        if 0 <= self._pt_bg_selected_palette_idx < len(self._pt_bg_palette_color_buttons):
            old_pc = self._pt_current_palette.colors[self._pt_bg_selected_palette_idx]
            self._pt_style_palette_btn(
                self._pt_bg_palette_color_buttons[self._pt_bg_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._pt_bg_selected_palette_idx = idx
        pc = self._pt_current_palette.colors[idx]
        self._pt_style_palette_btn(
            self._pt_bg_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set background path color
        color = QColor(pc.color)
        self._path_tool.bg_color = color.name()
        update_color_btn(self._pt_bg_color_btn, color)
        self._apply_to_selected(bg_color=color.name())

    def _pt_on_bg2_palette_color_clicked(self, idx: int) -> None:
        if not self._pt_current_palette or idx >= len(self._pt_current_palette.colors):
            return

        # Deselect previous BG2 selection
        if 0 <= self._pt_bg2_selected_palette_idx < len(self._pt_bg2_palette_color_buttons):
            old_pc = self._pt_current_palette.colors[self._pt_bg2_selected_palette_idx]
            self._pt_style_palette_btn(
                self._pt_bg2_palette_color_buttons[self._pt_bg2_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._pt_bg2_selected_palette_idx = idx
        pc = self._pt_current_palette.colors[idx]
        self._pt_style_palette_btn(
            self._pt_bg2_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set bg2 path color
        color = QColor(pc.color)
        self._path_tool.bg2_color = color.name()
        update_color_btn(self._pt_bg2_color_btn, color)
        self._apply_to_selected(bg2_color=color.name())

    def _pt_on_bg3_palette_color_clicked(self, idx: int) -> None:
        if not self._pt_current_palette or idx >= len(self._pt_current_palette.colors):
            return

        # Deselect previous BG3 selection
        if 0 <= self._pt_bg3_selected_palette_idx < len(self._pt_bg3_palette_color_buttons):
            old_pc = self._pt_current_palette.colors[self._pt_bg3_selected_palette_idx]
            self._pt_style_palette_btn(
                self._pt_bg3_palette_color_buttons[self._pt_bg3_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._pt_bg3_selected_palette_idx = idx
        pc = self._pt_current_palette.colors[idx]
        self._pt_style_palette_btn(
            self._pt_bg3_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set bg3 path color
        color = QColor(pc.color)
        self._path_tool.bg3_color = color.name()
        update_color_btn(self._pt_bg3_color_btn, color)
        self._apply_to_selected(bg3_color=color.name())

    def _pt_style_palette_btn(self, btn, color_hex: str, selected: bool) -> None:
        style_palette_swatch(btn, color_hex, selected)

    # --- Preset sidebar ---

    def _pp_on_toggle_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._pp_preset_sidebar:
                self._pp_preset_sidebar = PathPresetSidebar(self.dock.window())
                self._pp_preset_sidebar.preset_clicked.connect(
                    self._pp_on_sidebar_preset_clicked,
                )
                self._pp_preset_sidebar.closed.connect(
                    self._pp_on_preset_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._pp_preset_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._pp_preset_sidebar, Qt.Orientation.Horizontal,
                )
            self._pp_preset_sidebar.show()
            self._pp_sync_sidebar()
        else:
            if self._pp_preset_sidebar:
                self._pp_preset_sidebar.hide()
            self.dock._restore_panel_width()

    def _pp_sync_sidebar(self) -> None:
        if not self._pp_preset_sidebar or not self._pp_preset_sidebar.isVisible():
            return
        names = list_path_presets()
        selected = self._pp_combo.currentText() or None
        self._pp_preset_sidebar.set_presets(names, selected)

    def _pp_on_sidebar_preset_clicked(self, name: str) -> None:
        idx = self._pp_combo.findText(name)
        if idx >= 0:
            self._pp_combo.setCurrentIndex(idx)
        self._pp_on_load()
        if self._pp_preset_sidebar:
            self._pp_preset_sidebar.set_selected(name)

    def _pp_on_preset_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_pp_expand_btn"):
                self._pp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Presets ---

    def _pp_refresh_combo(self) -> None:
        self._pp_combo.blockSignals(True)
        current = self._pp_combo.currentText()
        self._pp_combo.clear()
        names = list_path_presets()
        self._pp_combo.addItems(names)
        idx = self._pp_combo.findText(current)
        if idx >= 0:
            self._pp_combo.setCurrentIndex(idx)
        elif names:
            self._pp_combo.setCurrentIndex(0)
        self._pp_combo.blockSignals(False)

    def _pp_on_selected(self, name: str) -> None:
        self._pp_update_preview()
        if name:
            self._pp_on_load()

    def _pp_update_preview(self) -> None:
        name = self._pp_combo.currentText()
        if name:
            try:
                preset = load_path_preset(name)
            except (FileNotFoundError, Exception):
                preset = self._pp_current_as_preset()
        else:
            preset = self._pp_current_as_preset()
        self._pp_render_preview(preset)

    def _pp_current_as_preset(self) -> PathPreset:
        tool = self._path_tool
        layer = self._get_layer()
        def _lg(name, default):
            return getattr(layer, name, default) if layer is not None else default
        # Path Center has no Smoothness UI — preserve the Freeform-side
        # smoothness value by reading the existing preset-of-same-name (if
        # any) so saving from Path Center does not clobber a Freeform user's
        # smoothness setting.  Falls back to 0.5 (dataclass default).
        preserved_smoothness = 0.5
        try:
            cur_name = self._pp_combo.currentText().strip()
            if cur_name:
                prev = load_path_preset(cur_name)
                preserved_smoothness = float(getattr(prev, "smoothness", 0.5))
        except Exception:
            pass
        return PathPreset(
            name="(current)",
            color=tool.color,
            width=tool.width,
            line_type=tool.line_type,
            dash_length=tool.dash_length,
            gap_length=tool.gap_length,
            dash_cap=tool.dash_cap,
            texture_id=tool.texture_id,
            texture_zoom=tool.texture_zoom,
            texture_rotation=tool.texture_rotation,
            bg_enabled=tool.bg_enabled,
            bg_color=tool.bg_color,
            bg_width=tool.bg_width,
            bg_line_type=tool.bg_line_type,
            bg_dash_length=tool.bg_dash_length,
            bg_gap_length=tool.bg_gap_length,
            bg_dash_cap=tool.bg_dash_cap,
            bg_texture_id=tool.bg_texture_id,
            bg_texture_zoom=tool.bg_texture_zoom,
            bg_texture_rotation=tool.bg_texture_rotation,
            opacity=tool.opacity,
            bg_opacity=tool.bg_opacity,
            hardness=float(getattr(tool, "hardness", 1.0)),
            bg_hardness=float(getattr(tool, "bg_hardness", 1.0)),
            bg_as_ring=bool(getattr(tool, "bg_as_ring", False)),
            bg2_enabled=bool(getattr(tool, "bg2_enabled", False)),
            bg2_color=getattr(tool, "bg2_color", "#000000"),
            bg2_width=float(getattr(tool, "bg2_width", 9.0)),
            bg2_line_type=getattr(tool, "bg2_line_type", "solid"),
            bg2_dash_length=float(getattr(tool, "bg2_dash_length", 6.0)),
            bg2_gap_length=float(getattr(tool, "bg2_gap_length", 4.0)),
            bg2_dash_cap=getattr(tool, "bg2_dash_cap", "flat"),
            bg2_texture_id=getattr(tool, "bg2_texture_id", ""),
            bg2_texture_zoom=float(getattr(tool, "bg2_texture_zoom", 1.0)),
            bg2_texture_rotation=float(getattr(tool, "bg2_texture_rotation", 0.0)),
            bg2_opacity=float(getattr(tool, "bg2_opacity", 1.0)),
            bg2_hardness=float(getattr(tool, "bg2_hardness", 1.0)),
            bg2_as_ring=bool(getattr(tool, "bg2_as_ring", False)),
            bg3_enabled=bool(getattr(tool, "bg3_enabled", False)),
            bg3_color=getattr(tool, "bg3_color", "#000000"),
            bg3_width=float(getattr(tool, "bg3_width", 12.0)),
            bg3_line_type=getattr(tool, "bg3_line_type", "solid"),
            bg3_dash_length=float(getattr(tool, "bg3_dash_length", 6.0)),
            bg3_gap_length=float(getattr(tool, "bg3_gap_length", 4.0)),
            bg3_dash_cap=getattr(tool, "bg3_dash_cap", "flat"),
            bg3_texture_id=getattr(tool, "bg3_texture_id", ""),
            bg3_texture_zoom=float(getattr(tool, "bg3_texture_zoom", 1.0)),
            bg3_texture_rotation=float(getattr(tool, "bg3_texture_rotation", 0.0)),
            bg3_opacity=float(getattr(tool, "bg3_opacity", 1.0)),
            bg3_hardness=float(getattr(tool, "bg3_hardness", 1.0)),
            bg3_as_ring=bool(getattr(tool, "bg3_as_ring", False)),
            draw_on_bottom=bool(getattr(tool, "draw_on_bottom", False)),
            random=tool.random,
            random_amplitude=tool.random_amplitude,
            random_distance=tool.random_distance,
            random_endpoint=tool.random_endpoint,
            random_offset=tool.random_offset,
            random_jitter=tool.random_jitter,
            smoothness=preserved_smoothness,
            shadow_enabled=bool(_lg("shadow_enabled", False)),
            shadow_type=_lg("shadow_type", "outer"),
            shadow_color=_lg("shadow_color", "#000000"),
            shadow_opacity=float(_lg("shadow_opacity", 0.5)),
            shadow_angle=float(_lg("shadow_angle", 120.0)),
            shadow_distance=float(_lg("shadow_distance", 5.0)),
            shadow_spread=float(_lg("shadow_spread", 0.0)),
            shadow_size=float(_lg("shadow_size", 5.0)),
            bevel_enabled=bool(_lg("bevel_enabled", False)),
            bevel_type=_lg("bevel_type", "inner"),
            bevel_angle=float(_lg("bevel_angle", 120.0)),
            bevel_size=float(_lg("bevel_size", 3.0)),
            bevel_depth=float(_lg("bevel_depth", 0.5)),
            bevel_highlight_color=_lg("bevel_highlight_color", "#ffffff"),
            bevel_highlight_opacity=float(_lg("bevel_highlight_opacity", 0.75)),
            bevel_shadow_color=_lg("bevel_shadow_color", "#000000"),
            bevel_shadow_opacity=float(_lg("bevel_shadow_opacity", 0.75)),
            structure_enabled=bool(_lg("structure_enabled", False)),
            structure_pattern_id=_lg("structure_pattern_id", None),
            structure_scale=float(_lg("structure_scale", 1.0)),
            structure_depth=float(_lg("structure_depth", 50.0)),
            structure_invert=bool(_lg("structure_invert", False)),
            outline_above_effects=bool(_lg("outline_above_effects", False)),
        )

    def _pp_render_preview(self, preset: PathPreset) -> None:
        w = max(self._pp_preview.width(), 200)
        h = max(self._pp_preview.height(), 40)
        self._pp_preview.setPixmap(render_path_preview(preset, w, h))

    def _pp_sync_effects_widgets(self, preset: PathPreset) -> None:
        """Mirror the preset's shadow / bevel / structure values into the
        Effects-group widgets so the UI matches what was just applied to
        the layer.  Signals are blocked to prevent re-apply loops."""
        def _sv(w, fn, *args):
            try:
                w.blockSignals(True); fn(*args); w.blockSignals(False)
            except Exception:
                pass
        # Shadow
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
        # Bevel
        if hasattr(self, "_p_bevel_cb"):
            _sv(self._p_bevel_cb, self._p_bevel_cb.setChecked, bool(preset.bevel_enabled))
            self._p_bevel_container.setEnabled(bool(preset.bevel_enabled))
            _sv(self._p_bevel_type_combo, self._p_bevel_type_combo.setCurrentText,
                "Outer" if preset.bevel_type == "outer" else "Inner")
            _sv(self._p_bevel_angle_slider, self._p_bevel_angle_slider.setValue, int(round(preset.bevel_angle)))
            _sv(self._p_bevel_angle_spin, self._p_bevel_angle_spin.setValue, int(round(preset.bevel_angle)))
            _sv(self._p_bevel_size_slider, self._p_bevel_size_slider.setValue, int(round(preset.bevel_size * 2)))
            _sv(self._p_bevel_size_spin, self._p_bevel_size_spin.setValue, float(preset.bevel_size))
            _sv(self._p_bevel_depth_slider, self._p_bevel_depth_slider.setValue, int(round(preset.bevel_depth * 100)))
            _sv(self._p_bevel_depth_spin, self._p_bevel_depth_spin.setValue, float(preset.bevel_depth))
            update_color_btn(self._p_bevel_hl_btn, QColor(preset.bevel_highlight_color))
            _sv(self._p_bevel_hl_opacity, self._p_bevel_hl_opacity.setValue, int(round(float(preset.bevel_highlight_opacity) * 100)))
            update_color_btn(self._p_bevel_sh_btn, QColor(preset.bevel_shadow_color))
            _sv(self._p_bevel_sh_opacity, self._p_bevel_sh_opacity.setValue, int(round(float(preset.bevel_shadow_opacity) * 100)))
        # Structure
        if hasattr(self, "_p_struct_cb"):
            _sv(self._p_struct_cb, self._p_struct_cb.setChecked, bool(preset.structure_enabled))
            self._p_struct_container.setEnabled(bool(preset.structure_enabled))
            if preset.structure_pattern_id is not None:
                idx = self._p_struct_tex_combo.findData(preset.structure_pattern_id)
                if idx >= 0:
                    _sv(self._p_struct_tex_combo, self._p_struct_tex_combo.setCurrentIndex, idx)
            _sv(self._p_struct_scale_slider, self._p_struct_scale_slider.setValue, int(round(preset.structure_scale * 100)))
            _sv(self._p_struct_scale_spin, self._p_struct_scale_spin.setValue, float(preset.structure_scale))
            _sv(self._p_struct_depth_slider, self._p_struct_depth_slider.setValue, int(round(preset.structure_depth)))
            _sv(self._p_struct_depth_spin, self._p_struct_depth_spin.setValue, int(round(preset.structure_depth)))
            _sv(self._p_struct_invert_cb, self._p_struct_invert_cb.setChecked, bool(preset.structure_invert))

    def _pp_on_load(self) -> None:
        name = self._pp_combo.currentText()
        if not name:
            return
        try:
            preset = load_path_preset(name)
        except FileNotFoundError:
            QMessageBox.warning(self.dock, "Preset Not Found", f"Preset '{name}' not found.")
            self._pp_refresh_combo()
            return

        tool = self._path_tool

        # Apply all settings to tool
        tool.color = preset.color
        tool.width = preset.width
        tool.line_type = preset.line_type
        tool.dash_length = preset.dash_length
        tool.gap_length = preset.gap_length
        tool.dash_cap = preset.dash_cap
        tool.texture_id = preset.texture_id
        tool.texture_zoom = preset.texture_zoom
        tool.texture_rotation = preset.texture_rotation
        tool.bg_enabled = preset.bg_enabled
        tool.bg_color = preset.bg_color
        tool.bg_width = preset.bg_width
        tool.bg_line_type = preset.bg_line_type
        tool.bg_dash_length = preset.bg_dash_length
        tool.bg_gap_length = preset.bg_gap_length
        tool.bg_dash_cap = preset.bg_dash_cap
        tool.bg_texture_id = preset.bg_texture_id
        tool.bg_texture_zoom = preset.bg_texture_zoom
        tool.bg_texture_rotation = preset.bg_texture_rotation
        tool.opacity = preset.opacity
        tool.bg_opacity = preset.bg_opacity
        tool.hardness = float(getattr(preset, "hardness", 1.0))
        tool.bg_hardness = float(getattr(preset, "bg_hardness", 1.0))
        tool.bg_as_ring = bool(getattr(preset, "bg_as_ring", False))
        tool.bg2_enabled = bool(getattr(preset, "bg2_enabled", False))
        tool.bg2_color = getattr(preset, "bg2_color", "#000000")
        tool.bg2_width = float(getattr(preset, "bg2_width", 9.0))
        tool.bg2_line_type = getattr(preset, "bg2_line_type", "solid")
        tool.bg2_dash_length = float(getattr(preset, "bg2_dash_length", 6.0))
        tool.bg2_gap_length = float(getattr(preset, "bg2_gap_length", 4.0))
        tool.bg2_dash_cap = getattr(preset, "bg2_dash_cap", "flat")
        tool.bg2_texture_id = getattr(preset, "bg2_texture_id", "")
        tool.bg2_texture_zoom = float(getattr(preset, "bg2_texture_zoom", 1.0))
        tool.bg2_texture_rotation = float(getattr(preset, "bg2_texture_rotation", 0.0))
        tool.bg2_opacity = float(getattr(preset, "bg2_opacity", 1.0))
        tool.bg2_hardness = float(getattr(preset, "bg2_hardness", 1.0))
        tool.bg2_as_ring = bool(getattr(preset, "bg2_as_ring", False))
        tool.bg3_enabled = bool(getattr(preset, "bg3_enabled", False))
        tool.bg3_color = getattr(preset, "bg3_color", "#000000")
        tool.bg3_width = float(getattr(preset, "bg3_width", 12.0))
        tool.bg3_line_type = getattr(preset, "bg3_line_type", "solid")
        tool.bg3_dash_length = float(getattr(preset, "bg3_dash_length", 6.0))
        tool.bg3_gap_length = float(getattr(preset, "bg3_gap_length", 4.0))
        tool.bg3_dash_cap = getattr(preset, "bg3_dash_cap", "flat")
        tool.bg3_texture_id = getattr(preset, "bg3_texture_id", "")
        tool.bg3_texture_zoom = float(getattr(preset, "bg3_texture_zoom", 1.0))
        tool.bg3_texture_rotation = float(getattr(preset, "bg3_texture_rotation", 0.0))
        tool.bg3_opacity = float(getattr(preset, "bg3_opacity", 1.0))
        tool.bg3_hardness = float(getattr(preset, "bg3_hardness", 1.0))
        tool.bg3_as_ring = bool(getattr(preset, "bg3_as_ring", False))
        tool.draw_on_bottom = bool(getattr(preset, "draw_on_bottom", False))
        tool.random = preset.random
        tool.random_amplitude = preset.random_amplitude
        tool.random_distance = preset.random_distance
        tool.random_endpoint = preset.random_endpoint
        tool.random_offset = preset.random_offset
        tool.random_jitter = preset.random_jitter

        # Apply layer-level effects (shadow / bevel / structure) via the
        # undoable layer-effect command so Ctrl+Z reverts the preset load.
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
                bevel_enabled=bool(preset.bevel_enabled),
                bevel_type=preset.bevel_type,
                bevel_angle=float(preset.bevel_angle),
                bevel_size=float(preset.bevel_size),
                bevel_depth=float(preset.bevel_depth),
                bevel_highlight_color=preset.bevel_highlight_color,
                bevel_highlight_opacity=float(preset.bevel_highlight_opacity),
                bevel_shadow_color=preset.bevel_shadow_color,
                bevel_shadow_opacity=float(preset.bevel_shadow_opacity),
                structure_enabled=bool(preset.structure_enabled),
                structure_pattern_id=preset.structure_pattern_id,
                structure_scale=float(preset.structure_scale),
                structure_depth=float(preset.structure_depth),
                structure_invert=bool(preset.structure_invert),
                outline_above_effects=bool(preset.outline_above_effects),
            )
            try:
                self._pp_sync_effects_widgets(preset)
            except Exception:
                pass

        # Sync UI widgets
        update_color_btn(self._pt_color_btn, QColor(preset.color))

        self._pt_width_slider.blockSignals(True)
        self._pt_width_slider.setValue(int(preset.width * 2))
        self._pt_width_slider.blockSignals(False)
        self._pt_width_spin.blockSignals(True)
        self._pt_width_spin.setValue(preset.width)
        self._pt_width_spin.blockSignals(False)

        self._pt_line_type_combo.blockSignals(True)
        self._pt_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(preset.line_type, "Solid")
        )
        self._pt_line_type_combo.blockSignals(False)
        self._pt_dash_container.setEnabled(preset.line_type != "solid")

        self._pt_dash_slider.blockSignals(True)
        self._pt_dash_slider.setValue(max(1, round(preset.dash_length * 10)))
        self._pt_dash_slider.blockSignals(False)
        self._pt_dash_spin.blockSignals(True)
        self._pt_dash_spin.setValue(preset.dash_length)
        self._pt_dash_spin.blockSignals(False)

        self._pt_gap_slider.blockSignals(True)
        self._pt_gap_slider.setValue(max(1, round(preset.gap_length * 10)))
        self._pt_gap_slider.blockSignals(False)
        self._pt_gap_spin.blockSignals(True)
        self._pt_gap_spin.setValue(preset.gap_length)
        self._pt_gap_spin.blockSignals(False)

        self._pt_cap_combo.blockSignals(True)
        self._pt_cap_combo.setCurrentText(
            _CAP_REVERSE.get(preset.dash_cap, "Flat")
        )
        self._pt_cap_combo.blockSignals(False)

        # Texture / Color mode
        is_texture = bool(preset.texture_id)
        pm_id = 1 if is_texture else 0
        self._pt_paint_mode_group.blockSignals(True)
        btn = self._pt_paint_mode_group.button(pm_id)
        if btn:
            btn.setChecked(True)
        self._pt_paint_mode_group.blockSignals(False)
        self._pt_color_group.setVisible(not is_texture)
        self._pt_texture_group.setVisible(is_texture)

        if is_texture:
            self._pt_tex_zoom_slider.blockSignals(True)
            self._pt_tex_zoom_slider.setValue(int(preset.texture_zoom * 10))
            self._pt_tex_zoom_slider.blockSignals(False)
            self._pt_tex_zoom_spin.blockSignals(True)
            self._pt_tex_zoom_spin.setValue(preset.texture_zoom)
            self._pt_tex_zoom_spin.blockSignals(False)

            self._pt_tex_rotation_slider.blockSignals(True)
            self._pt_tex_rotation_slider.setValue(int(preset.texture_rotation))
            self._pt_tex_rotation_slider.blockSignals(False)
            self._pt_tex_rotation_spin.blockSignals(True)
            self._pt_tex_rotation_spin.setValue(int(preset.texture_rotation))
            self._pt_tex_rotation_spin.blockSignals(False)
            self._sync_pt_tex_rot_buttons(int(preset.texture_rotation))

        # Background path
        self._pt_bg_cb.blockSignals(True)
        self._pt_bg_cb.setChecked(preset.bg_enabled)
        self._pt_bg_cb.blockSignals(False)
        self._pt_bg_container.setEnabled(preset.bg_enabled)

        update_color_btn(self._pt_bg_color_btn, QColor(preset.bg_color))

        self._pt_bg_width_slider.blockSignals(True)
        self._pt_bg_width_slider.setValue(int(preset.bg_width * 2))
        self._pt_bg_width_slider.blockSignals(False)
        self._pt_bg_width_spin.blockSignals(True)
        self._pt_bg_width_spin.setValue(preset.bg_width)
        self._pt_bg_width_spin.blockSignals(False)

        self._pt_bg_line_type_combo.blockSignals(True)
        self._pt_bg_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(preset.bg_line_type, "Solid")
        )
        self._pt_bg_line_type_combo.blockSignals(False)
        self._pt_bg_dash_container.setEnabled(preset.bg_line_type != "solid")

        self._pt_bg_dash_slider.blockSignals(True)
        self._pt_bg_dash_slider.setValue(max(1, round(preset.bg_dash_length * 10)))
        self._pt_bg_dash_slider.blockSignals(False)
        self._pt_bg_dash_spin.blockSignals(True)
        self._pt_bg_dash_spin.setValue(preset.bg_dash_length)
        self._pt_bg_dash_spin.blockSignals(False)

        self._pt_bg_gap_slider.blockSignals(True)
        self._pt_bg_gap_slider.setValue(max(1, round(preset.bg_gap_length * 10)))
        self._pt_bg_gap_slider.blockSignals(False)
        self._pt_bg_gap_spin.blockSignals(True)
        self._pt_bg_gap_spin.setValue(preset.bg_gap_length)
        self._pt_bg_gap_spin.blockSignals(False)

        self._pt_bg_cap_combo.blockSignals(True)
        self._pt_bg_cap_combo.setCurrentText(_CAP_REVERSE.get(preset.bg_dash_cap, "Flat"))
        self._pt_bg_cap_combo.blockSignals(False)

        # BG Texture (preset)
        is_bg_tex = bool(preset.bg_texture_id)
        self._pt_bg_paint_mode_group.blockSignals(True)
        self._pt_bg_paint_mode_group.button(1 if is_bg_tex else 0).setChecked(True)
        self._pt_bg_paint_mode_group.blockSignals(False)
        self._pt_bg_color_section.setVisible(not is_bg_tex)
        self._pt_bg_texture_section.setVisible(is_bg_tex)
        if is_bg_tex:
            self._pt_bg_tex_zoom_slider.blockSignals(True)
            self._pt_bg_tex_zoom_slider.setValue(int(preset.bg_texture_zoom * 10))
            self._pt_bg_tex_zoom_slider.blockSignals(False)
            self._pt_bg_tex_zoom_spin.blockSignals(True)
            self._pt_bg_tex_zoom_spin.setValue(preset.bg_texture_zoom)
            self._pt_bg_tex_zoom_spin.blockSignals(False)
            self._pt_bg_tex_rotation_slider.blockSignals(True)
            self._pt_bg_tex_rotation_slider.setValue(int(preset.bg_texture_rotation))
            self._pt_bg_tex_rotation_slider.blockSignals(False)
            self._pt_bg_tex_rotation_spin.blockSignals(True)
            self._pt_bg_tex_rotation_spin.setValue(int(preset.bg_texture_rotation))
            self._pt_bg_tex_rotation_spin.blockSignals(False)
            for btn in self._pt_bg_tex_rot_buttons:
                btn.setChecked(int(btn.text()) == int(preset.bg_texture_rotation))

        # Random
        self._pt_random_cb.blockSignals(True)
        self._pt_random_cb.setChecked(preset.random)
        self._pt_random_cb.blockSignals(False)
        self._pt_random_container.setEnabled(preset.random)

        self._pt_amp_slider.blockSignals(True)
        self._pt_amp_slider.setValue(round(preset.random_amplitude / 0.5))
        self._pt_amp_slider.blockSignals(False)
        self._pt_amp_spin.blockSignals(True)
        self._pt_amp_spin.setValue(preset.random_amplitude)
        self._pt_amp_spin.blockSignals(False)

        self._pt_dist_slider.blockSignals(True)
        self._pt_dist_slider.setValue(int(preset.random_distance * 100))
        self._pt_dist_slider.blockSignals(False)
        self._pt_dist_spin.blockSignals(True)
        self._pt_dist_spin.setValue(preset.random_distance)
        self._pt_dist_spin.blockSignals(False)

        self._pt_endpoint_slider.blockSignals(True)
        self._pt_endpoint_slider.setValue(int(preset.random_endpoint * 10))
        self._pt_endpoint_slider.blockSignals(False)
        self._pt_endpoint_spin.blockSignals(True)
        self._pt_endpoint_spin.setValue(preset.random_endpoint)
        self._pt_endpoint_spin.blockSignals(False)

        self._pt_offset_slider.blockSignals(True)
        self._pt_offset_slider.setValue(round(preset.random_offset / 0.5))
        self._pt_offset_slider.blockSignals(False)
        self._pt_offset_spin.blockSignals(True)
        self._pt_offset_spin.setValue(preset.random_offset)
        self._pt_offset_spin.blockSignals(False)

        self._pt_jitter_slider.blockSignals(True)
        self._pt_jitter_slider.setValue(round(preset.random_jitter * 10))
        self._pt_jitter_slider.blockSignals(False)
        self._pt_jitter_spin.blockSignals(True)
        self._pt_jitter_spin.setValue(preset.random_jitter)
        self._pt_jitter_spin.blockSignals(False)

        self._pt_opacity_slider.blockSignals(True)
        self._pt_opacity_slider.setValue(round(preset.opacity * 100))
        self._pt_opacity_slider.blockSignals(False)
        self._pt_opacity_spin.blockSignals(True)
        self._pt_opacity_spin.setValue(round(preset.opacity * 100))
        self._pt_opacity_spin.blockSignals(False)

        self._pt_bg_opacity_slider.blockSignals(True)
        self._pt_bg_opacity_slider.setValue(round(preset.bg_opacity * 100))
        self._pt_bg_opacity_slider.blockSignals(False)
        self._pt_bg_opacity_spin.blockSignals(True)
        self._pt_bg_opacity_spin.setValue(round(preset.bg_opacity * 100))
        self._pt_bg_opacity_spin.blockSignals(False)

        # Hardness (main + bg)
        hv = int(round(float(getattr(preset, "hardness", 1.0)) * 100))
        self._pt_hardness_slider.blockSignals(True)
        self._pt_hardness_slider.setValue(hv)
        self._pt_hardness_slider.blockSignals(False)
        self._pt_hardness_spin.blockSignals(True)
        self._pt_hardness_spin.setValue(hv)
        self._pt_hardness_spin.blockSignals(False)
        bhv = int(round(float(getattr(preset, "bg_hardness", 1.0)) * 100))
        self._pt_bg_hardness_slider.blockSignals(True)
        self._pt_bg_hardness_slider.setValue(bhv)
        self._pt_bg_hardness_slider.blockSignals(False)
        self._pt_bg_hardness_spin.blockSignals(True)
        self._pt_bg_hardness_spin.setValue(bhv)
        self._pt_bg_hardness_spin.blockSignals(False)

        # bg_as_ring
        self._pt_bg_as_ring_cb.blockSignals(True)
        self._pt_bg_as_ring_cb.setChecked(bool(getattr(preset, "bg_as_ring", False)))
        self._pt_bg_as_ring_cb.blockSignals(False)

        # Draw on bottom
        self._pt_draw_bottom_cb.blockSignals(True)
        self._pt_draw_bottom_cb.setChecked(bool(getattr(preset, "draw_on_bottom", False)))
        self._pt_draw_bottom_cb.blockSignals(False)

        # ========== BG2 (second background path) ==========
        bg2_on = bool(getattr(preset, "bg2_enabled", False))
        self._pt_bg2_container.setEnabled(bg2_on)
        # "Number of BG paths" combo (1 or 2) is the UI gate for bg2_enabled.
        self._pt_num_bg_cb_combo = getattr(self, "_pt_num_bg_combo", None)
        if self._pt_num_bg_cb_combo is not None:
            self._pt_num_bg_cb_combo.blockSignals(True)
            self._pt_num_bg_cb_combo.setCurrentText("2" if bg2_on else "1")
            self._pt_num_bg_cb_combo.blockSignals(False)

        update_color_btn(self._pt_bg2_color_btn,
                         QColor(getattr(preset, "bg2_color", "#000000")))

        self._pt_bg2_width_slider.blockSignals(True)
        self._pt_bg2_width_slider.setValue(int(float(getattr(preset, "bg2_width", 9.0)) * 2))
        self._pt_bg2_width_slider.blockSignals(False)
        self._pt_bg2_width_spin.blockSignals(True)
        self._pt_bg2_width_spin.setValue(float(getattr(preset, "bg2_width", 9.0)))
        self._pt_bg2_width_spin.blockSignals(False)

        self._pt_bg2_line_type_combo.blockSignals(True)
        self._pt_bg2_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(getattr(preset, "bg2_line_type", "solid"), "Solid")
        )
        self._pt_bg2_line_type_combo.blockSignals(False)
        self._pt_bg2_dash_container.setEnabled(
            getattr(preset, "bg2_line_type", "solid") != "solid"
        )

        self._pt_bg2_dash_slider.blockSignals(True)
        self._pt_bg2_dash_slider.setValue(max(1, round(float(getattr(preset, "bg2_dash_length", 6.0)) * 10)))
        self._pt_bg2_dash_slider.blockSignals(False)
        self._pt_bg2_dash_spin.blockSignals(True)
        self._pt_bg2_dash_spin.setValue(float(getattr(preset, "bg2_dash_length", 6.0)))
        self._pt_bg2_dash_spin.blockSignals(False)

        self._pt_bg2_gap_slider.blockSignals(True)
        self._pt_bg2_gap_slider.setValue(max(1, round(float(getattr(preset, "bg2_gap_length", 4.0)) * 10)))
        self._pt_bg2_gap_slider.blockSignals(False)
        self._pt_bg2_gap_spin.blockSignals(True)
        self._pt_bg2_gap_spin.setValue(float(getattr(preset, "bg2_gap_length", 4.0)))
        self._pt_bg2_gap_spin.blockSignals(False)

        self._pt_bg2_cap_combo.blockSignals(True)
        self._pt_bg2_cap_combo.setCurrentText(
            _CAP_REVERSE.get(getattr(preset, "bg2_dash_cap", "flat"), "Flat")
        )
        self._pt_bg2_cap_combo.blockSignals(False)

        # BG2 Paint Mode (Color / Texture)
        is_bg2_tex = bool(getattr(preset, "bg2_texture_id", ""))
        self._pt_bg2_paint_mode_group.blockSignals(True)
        self._pt_bg2_paint_mode_group.button(1 if is_bg2_tex else 0).setChecked(True)
        self._pt_bg2_paint_mode_group.blockSignals(False)
        self._pt_bg2_color_section.setVisible(not is_bg2_tex)
        self._pt_bg2_texture_section.setVisible(is_bg2_tex)
        if is_bg2_tex:
            self._pt_bg2_tex_zoom_slider.blockSignals(True)
            self._pt_bg2_tex_zoom_slider.setValue(int(float(getattr(preset, "bg2_texture_zoom", 1.0)) * 10))
            self._pt_bg2_tex_zoom_slider.blockSignals(False)
            self._pt_bg2_tex_zoom_spin.blockSignals(True)
            self._pt_bg2_tex_zoom_spin.setValue(float(getattr(preset, "bg2_texture_zoom", 1.0)))
            self._pt_bg2_tex_zoom_spin.blockSignals(False)
            self._pt_bg2_tex_rotation_slider.blockSignals(True)
            self._pt_bg2_tex_rotation_slider.setValue(int(float(getattr(preset, "bg2_texture_rotation", 0.0))))
            self._pt_bg2_tex_rotation_slider.blockSignals(False)
            self._pt_bg2_tex_rotation_spin.blockSignals(True)
            self._pt_bg2_tex_rotation_spin.setValue(int(float(getattr(preset, "bg2_texture_rotation", 0.0))))
            self._pt_bg2_tex_rotation_spin.blockSignals(False)
            for btn in self._pt_bg2_tex_rot_buttons:
                btn.setChecked(int(btn.text()) == int(float(getattr(preset, "bg2_texture_rotation", 0.0))))

        bg2_op = int(round(float(getattr(preset, "bg2_opacity", 1.0)) * 100))
        self._pt_bg2_opacity_slider.blockSignals(True)
        self._pt_bg2_opacity_slider.setValue(bg2_op)
        self._pt_bg2_opacity_slider.blockSignals(False)
        self._pt_bg2_opacity_spin.blockSignals(True)
        self._pt_bg2_opacity_spin.setValue(bg2_op)
        self._pt_bg2_opacity_spin.blockSignals(False)

        bg2_hv = int(round(float(getattr(preset, "bg2_hardness", 1.0)) * 100))
        self._pt_bg2_hardness_slider.blockSignals(True)
        self._pt_bg2_hardness_slider.setValue(bg2_hv)
        self._pt_bg2_hardness_slider.blockSignals(False)
        self._pt_bg2_hardness_spin.blockSignals(True)
        self._pt_bg2_hardness_spin.setValue(bg2_hv)
        self._pt_bg2_hardness_spin.blockSignals(False)

        self._pt_bg2_as_ring_cb.blockSignals(True)
        self._pt_bg2_as_ring_cb.setChecked(bool(getattr(preset, "bg2_as_ring", False)))
        self._pt_bg2_as_ring_cb.blockSignals(False)

        # ========== BG3 (third background path) ==========
        bg3_on = bool(getattr(preset, "bg3_enabled", False))
        self._pt_bg3_container.setEnabled(bg3_on)
        if hasattr(self, "_pt_num_bg_combo"):
            self._pt_num_bg_combo.blockSignals(True)
            if bg3_on:
                self._pt_num_bg_combo.setCurrentText("3")
            elif bool(getattr(preset, "bg2_enabled", False)):
                self._pt_num_bg_combo.setCurrentText("2")
            else:
                self._pt_num_bg_combo.setCurrentText("1")
            self._pt_num_bg_combo.blockSignals(False)

        update_color_btn(self._pt_bg3_color_btn,
                         QColor(getattr(preset, "bg3_color", "#000000")))

        self._pt_bg3_width_slider.blockSignals(True)
        self._pt_bg3_width_slider.setValue(int(float(getattr(preset, "bg3_width", 12.0)) * 2))
        self._pt_bg3_width_slider.blockSignals(False)
        self._pt_bg3_width_spin.blockSignals(True)
        self._pt_bg3_width_spin.setValue(float(getattr(preset, "bg3_width", 12.0)))
        self._pt_bg3_width_spin.blockSignals(False)

        self._pt_bg3_line_type_combo.blockSignals(True)
        self._pt_bg3_line_type_combo.setCurrentText(
            _LINE_TYPE_REVERSE.get(getattr(preset, "bg3_line_type", "solid"), "Solid")
        )
        self._pt_bg3_line_type_combo.blockSignals(False)
        self._pt_bg3_dash_container.setEnabled(
            getattr(preset, "bg3_line_type", "solid") != "solid"
        )

        self._pt_bg3_dash_slider.blockSignals(True)
        self._pt_bg3_dash_slider.setValue(max(1, round(float(getattr(preset, "bg3_dash_length", 6.0)) * 10)))
        self._pt_bg3_dash_slider.blockSignals(False)
        self._pt_bg3_dash_spin.blockSignals(True)
        self._pt_bg3_dash_spin.setValue(float(getattr(preset, "bg3_dash_length", 6.0)))
        self._pt_bg3_dash_spin.blockSignals(False)

        self._pt_bg3_gap_slider.blockSignals(True)
        self._pt_bg3_gap_slider.setValue(max(1, round(float(getattr(preset, "bg3_gap_length", 4.0)) * 10)))
        self._pt_bg3_gap_slider.blockSignals(False)
        self._pt_bg3_gap_spin.blockSignals(True)
        self._pt_bg3_gap_spin.setValue(float(getattr(preset, "bg3_gap_length", 4.0)))
        self._pt_bg3_gap_spin.blockSignals(False)

        self._pt_bg3_cap_combo.blockSignals(True)
        self._pt_bg3_cap_combo.setCurrentText(
            _CAP_REVERSE.get(getattr(preset, "bg3_dash_cap", "flat"), "Flat")
        )
        self._pt_bg3_cap_combo.blockSignals(False)

        # BG3 Paint Mode (Color / Texture)
        is_bg3_tex = bool(getattr(preset, "bg3_texture_id", ""))
        self._pt_bg3_paint_mode_group.blockSignals(True)
        self._pt_bg3_paint_mode_group.button(1 if is_bg3_tex else 0).setChecked(True)
        self._pt_bg3_paint_mode_group.blockSignals(False)
        self._pt_bg3_color_section.setVisible(not is_bg3_tex)
        self._pt_bg3_texture_section.setVisible(is_bg3_tex)
        if is_bg3_tex:
            self._pt_bg3_tex_zoom_slider.blockSignals(True)
            self._pt_bg3_tex_zoom_slider.setValue(int(float(getattr(preset, "bg3_texture_zoom", 1.0)) * 10))
            self._pt_bg3_tex_zoom_slider.blockSignals(False)
            self._pt_bg3_tex_zoom_spin.blockSignals(True)
            self._pt_bg3_tex_zoom_spin.setValue(float(getattr(preset, "bg3_texture_zoom", 1.0)))
            self._pt_bg3_tex_zoom_spin.blockSignals(False)
            self._pt_bg3_tex_rotation_slider.blockSignals(True)
            self._pt_bg3_tex_rotation_slider.setValue(int(float(getattr(preset, "bg3_texture_rotation", 0.0))))
            self._pt_bg3_tex_rotation_slider.blockSignals(False)
            self._pt_bg3_tex_rotation_spin.blockSignals(True)
            self._pt_bg3_tex_rotation_spin.setValue(int(float(getattr(preset, "bg3_texture_rotation", 0.0))))
            self._pt_bg3_tex_rotation_spin.blockSignals(False)
            for btn in self._pt_bg3_tex_rot_buttons:
                btn.setChecked(int(btn.text()) == int(float(getattr(preset, "bg3_texture_rotation", 0.0))))

        bg3_op = int(round(float(getattr(preset, "bg3_opacity", 1.0)) * 100))
        self._pt_bg3_opacity_slider.blockSignals(True)
        self._pt_bg3_opacity_slider.setValue(bg3_op)
        self._pt_bg3_opacity_slider.blockSignals(False)
        self._pt_bg3_opacity_spin.blockSignals(True)
        self._pt_bg3_opacity_spin.setValue(bg3_op)
        self._pt_bg3_opacity_spin.blockSignals(False)

        bg3_hv = int(round(float(getattr(preset, "bg3_hardness", 1.0)) * 100))
        self._pt_bg3_hardness_slider.blockSignals(True)
        self._pt_bg3_hardness_slider.setValue(bg3_hv)
        self._pt_bg3_hardness_slider.blockSignals(False)
        self._pt_bg3_hardness_spin.blockSignals(True)
        self._pt_bg3_hardness_spin.setValue(bg3_hv)
        self._pt_bg3_hardness_spin.blockSignals(False)

        self._pt_bg3_as_ring_cb.blockSignals(True)
        self._pt_bg3_as_ring_cb.setChecked(bool(getattr(preset, "bg3_as_ring", False)))
        self._pt_bg3_as_ring_cb.blockSignals(False)

        # Re-apply BG tab enable mask + exclusive container visibility.
        self._pt_sync_bg_tabs()

        self._pp_update_preview()

    def _pp_on_save(self) -> None:
        name, ok = QInputDialog.getText(
            self.dock, "Save Path Preset", "Preset name:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()

        existing = list_path_presets()
        if name in existing:
            reply = QMessageBox.question(
                self.dock, "Overwrite Preset",
                f"Preset '{name}' already exists. Overwrite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        preset = self._pp_current_as_preset()
        preset.name = name
        save_path_preset(preset)
        self._pp_refresh_combo()
        idx = self._pp_combo.findText(name)
        if idx >= 0:
            self._pp_combo.setCurrentIndex(idx)
        self._pp_update_preview()
        self._pp_sync_sidebar()

    def _pp_on_delete(self) -> None:
        name = self._pp_combo.currentText()
        if not name:
            return
        if is_builtin_path_preset(name):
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
        delete_path_preset(name)
        self._pp_refresh_combo()
        self._pp_update_preview()
        self._pp_sync_sidebar()

    # --- Layer-level effects ---

    def _get_layer(self):
        if self._path_tool is None:
            return None
        return self._path_tool._get_active_path_layer()

    def _apply_layer_effect(self, **changes) -> None:
        from app.commands.path_commands import EditPathLayerEffectsCommand
        layer = self._get_layer()
        if layer is None:
            return
        cmd = EditPathLayerEffectsCommand(layer, **changes)
        self._path_tool._command_stack.execute(cmd)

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

    # ------------------------------------------------------------------
    # Layer-level Bevel && Emboss / Structure
    # ------------------------------------------------------------------

    def _p_slider_spin_row(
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

    def _build_p_bevel_group(self, parent_layout) -> None:
        layer = self._get_layer()
        box = QGroupBox("Bevel && Emboss")
        gl = QVBoxLayout(box)
        gl.setContentsMargins(6, 4, 6, 4)
        gl.setSpacing(4)

        self._p_bevel_cb = QCheckBox("Enable Bevel")
        self._p_bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._p_bevel_cb.setToolTip("Add a bevel & emboss lighting effect to the path layer")
        self._p_bevel_cb.toggled.connect(self._on_p_bevel_toggled)
        gl.addWidget(self._p_bevel_cb)

        self._p_bevel_container = QWidget()
        bc = QVBoxLayout(self._p_bevel_container)
        bc.setContentsMargins(0, 0, 0, 0)

        self._p_bevel_angle_slider, self._p_bevel_angle_spin = self._p_slider_spin_row(
            bc, "Angle:", 0, 360, int(layer.bevel_angle if layer else 120),
            0, 360, 1, 0, int(layer.bevel_angle if layer else 120),
            self._on_p_bevel_angle_slider, self._on_p_bevel_angle_spin, suffix="°")
        self._p_bevel_angle_slider.setToolTip("Light source angle for the bevel effect (0° – 360°)")
        self._p_bevel_angle_spin.setToolTip("Light source angle for the bevel effect (0° – 360°)")

        row = QHBoxLayout()
        row.addWidget(QLabel("Type:"))
        self._p_bevel_type_combo = QComboBox()
        self._p_bevel_type_combo.addItems(["Inner", "Outer"])
        self._p_bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner")
        self._p_bevel_type_combo.setToolTip("Inner bevel: highlight inside edges; Outer bevel: highlight outside edges")
        self._p_bevel_type_combo.currentTextChanged.connect(self._on_p_bevel_type)
        row.addWidget(self._p_bevel_type_combo, 1)
        bc.addLayout(row)

        self._p_bevel_size_slider, self._p_bevel_size_spin = self._p_slider_spin_row(
            bc, "Size:", 1, 100, int((layer.bevel_size if layer else 3.0) * 2),
            0.5, 50.0, 0.5, 1, layer.bevel_size if layer else 3.0,
            self._on_p_bevel_size_slider, self._on_p_bevel_size_spin)
        self._p_bevel_size_slider.setToolTip("Width of the bevel ramp in mm (0.5 – 50.0)")
        self._p_bevel_size_spin.setToolTip("Width of the bevel ramp in mm (0.5 – 50.0)")
        self._p_bevel_depth_slider, self._p_bevel_depth_spin = self._p_slider_spin_row(
            bc, "Depth:", 0, 100, int((layer.bevel_depth if layer else 0.5) * 100),
            0.0, 1.0, 0.05, 2, layer.bevel_depth if layer else 0.5,
            self._on_p_bevel_depth_slider, self._on_p_bevel_depth_spin)
        self._p_bevel_depth_slider.setToolTip("Strength of the bevel highlight/shadow (0.0 – 1.0)")
        self._p_bevel_depth_spin.setToolTip("Strength of the bevel highlight/shadow (0.0 – 1.0)")

        row = QHBoxLayout()
        row.addWidget(QLabel("Highlight:"))
        self._p_bevel_hl_btn = QPushButton()
        self._p_bevel_hl_btn.setFixedSize(40, 25)
        self._p_bevel_hl_btn.setToolTip("Click to pick the bevel highlight color")
        update_color_btn(
            self._p_bevel_hl_btn,
            QColor(layer.bevel_highlight_color if layer else "#ffffff"),
        )
        self._p_bevel_hl_btn.clicked.connect(self._on_p_bevel_hl_color)
        row.addWidget(self._p_bevel_hl_btn)
        self._p_bevel_hl_opacity = QSpinBox()
        self._p_bevel_hl_opacity.setRange(0, 100)
        self._p_bevel_hl_opacity.setSuffix("%")
        self._p_bevel_hl_opacity.setFixedWidth(65)
        self._p_bevel_hl_opacity.setValue(int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._p_bevel_hl_opacity.setToolTip("Opacity of the bevel highlight (0 – 100%)")
        self._p_bevel_hl_opacity.valueChanged.connect(self._on_p_bevel_hl_opacity)
        row.addWidget(self._p_bevel_hl_opacity)
        row.addStretch()
        bc.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Shadow:"))
        self._p_bevel_sh_btn = QPushButton()
        self._p_bevel_sh_btn.setFixedSize(40, 25)
        self._p_bevel_sh_btn.setToolTip("Click to pick the bevel shadow color")
        update_color_btn(
            self._p_bevel_sh_btn,
            QColor(layer.bevel_shadow_color if layer else "#000000"),
        )
        self._p_bevel_sh_btn.clicked.connect(self._on_p_bevel_sh_color)
        row.addWidget(self._p_bevel_sh_btn)
        self._p_bevel_sh_opacity = QSpinBox()
        self._p_bevel_sh_opacity.setRange(0, 100)
        self._p_bevel_sh_opacity.setSuffix("%")
        self._p_bevel_sh_opacity.setFixedWidth(65)
        self._p_bevel_sh_opacity.setValue(int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._p_bevel_sh_opacity.setToolTip("Opacity of the bevel shadow (0 – 100%)")
        self._p_bevel_sh_opacity.valueChanged.connect(self._on_p_bevel_sh_opacity)
        row.addWidget(self._p_bevel_sh_opacity)
        row.addStretch()
        bc.addLayout(row)

        gl.addWidget(self._p_bevel_container)
        self._p_bevel_container.setEnabled(layer.bevel_enabled if layer else False)

        # --- Structure sub-section ---
        self._p_struct_cb = QCheckBox("Enable Structure")
        self._p_struct_cb.setChecked(layer.structure_enabled if layer else False)
        self._p_struct_cb.setToolTip("Add an embossed texture structure to the path layer")
        self._p_struct_cb.toggled.connect(self._on_p_struct_toggled)
        gl.addWidget(self._p_struct_cb)

        self._p_struct_container = QWidget()
        stc = QVBoxLayout(self._p_struct_container)
        stc.setContentsMargins(0, 0, 0, 0)

        tex_row = QHBoxLayout()
        tex_row.addWidget(QLabel("Texture:"))
        self._p_struct_tex_combo = QComboBox()
        self._p_struct_tex_combo.setMinimumWidth(100)
        self._p_struct_tex_combo.setToolTip("Choose the texture used as a bump map for the structure effect")
        self._refresh_p_struct_tex_combo(layer)
        self._p_struct_tex_combo.currentIndexChanged.connect(self._on_p_struct_tex_changed)
        tex_row.addWidget(self._p_struct_tex_combo, 1)
        stc.addLayout(tex_row)

        self._p_struct_scale_slider, self._p_struct_scale_spin = self._p_slider_spin_row(
            stc, "Scale:", 10, 1000, int((layer.structure_scale if layer else 1.0) * 100),
            0.1, 10.0, 0.1, 2, layer.structure_scale if layer else 1.0,
            self._on_p_struct_scale_slider, self._on_p_struct_scale_spin)
        self._p_struct_scale_slider.setToolTip("Scale of the structure texture tiling (0.1 – 10.0)")
        self._p_struct_scale_spin.setToolTip("Scale of the structure texture tiling (0.1 – 10.0)")
        self._p_struct_depth_slider, self._p_struct_depth_spin = self._p_slider_spin_row(
            stc, "Depth:", 0, 100, int(layer.structure_depth if layer else 50),
            0, 100, 1, 0, int(layer.structure_depth if layer else 50),
            self._on_p_struct_depth_slider, self._on_p_struct_depth_spin)
        self._p_struct_depth_slider.setToolTip("Strength of the emboss bump effect (0 – 100)")
        self._p_struct_depth_spin.setToolTip("Strength of the emboss bump effect (0 – 100)")

        self._p_struct_invert_cb = QCheckBox("Invert")
        self._p_struct_invert_cb.setChecked(layer.structure_invert if layer else False)
        self._p_struct_invert_cb.setToolTip("Invert the bump map so valleys become ridges and vice versa")
        self._p_struct_invert_cb.toggled.connect(self._on_p_struct_invert)
        stc.addWidget(self._p_struct_invert_cb)

        gl.addWidget(self._p_struct_container)
        self._p_struct_container.setEnabled(layer.structure_enabled if layer else False)

        parent_layout.addWidget(box)

    def _refresh_p_struct_tex_combo(self, layer) -> None:
        """Structure picker — Pattern library (Edit > Edit Patterns…)."""
        from app.io.pattern_library import load_catalog as _load_patterns
        self._p_struct_tex_combo.blockSignals(True)
        self._p_struct_tex_combo.clear()
        self._p_struct_tex_combo.addItem("(None)", "")
        patterns = _load_patterns().patterns
        current_id = (layer.structure_pattern_id if layer else None) or ""
        sel_idx = 0
        for i, pat in enumerate(patterns, start=1):
            self._p_struct_tex_combo.addItem(pat.display_name, pat.id)
            if pat.id == current_id:
                sel_idx = i
        self._p_struct_tex_combo.setCurrentIndex(sel_idx)
        self._p_struct_tex_combo.blockSignals(False)

    # --- Bevel handlers ---
    def _on_p_bevel_toggled(self, checked):
        self._p_bevel_container.setEnabled(checked)
        self._apply_layer_effect(bevel_enabled=bool(checked))

    def _on_p_bevel_type(self, text):
        self._apply_layer_effect(bevel_type="outer" if text == "Outer" else "inner")

    def _on_p_bevel_angle_slider(self, v):
        self._p_bevel_angle_spin.blockSignals(True)
        self._p_bevel_angle_spin.setValue(int(v))
        self._p_bevel_angle_spin.blockSignals(False)
        self._apply_layer_effect(bevel_angle=float(v))

    def _on_p_bevel_angle_spin(self, v):
        self._p_bevel_angle_slider.blockSignals(True)
        self._p_bevel_angle_slider.setValue(int(v))
        self._p_bevel_angle_slider.blockSignals(False)
        self._apply_layer_effect(bevel_angle=float(v))

    def _on_p_bevel_size_slider(self, v):
        val = v / 2.0
        self._p_bevel_size_spin.blockSignals(True)
        self._p_bevel_size_spin.setValue(val)
        self._p_bevel_size_spin.blockSignals(False)
        self._apply_layer_effect(bevel_size=val)

    def _on_p_bevel_size_spin(self, v):
        self._p_bevel_size_slider.blockSignals(True)
        self._p_bevel_size_slider.setValue(int(v * 2))
        self._p_bevel_size_slider.blockSignals(False)
        self._apply_layer_effect(bevel_size=float(v))

    def _on_p_bevel_depth_slider(self, v):
        val = v / 100.0
        self._p_bevel_depth_spin.blockSignals(True)
        self._p_bevel_depth_spin.setValue(val)
        self._p_bevel_depth_spin.blockSignals(False)
        self._apply_layer_effect(bevel_depth=val)

    def _on_p_bevel_depth_spin(self, v):
        self._p_bevel_depth_slider.blockSignals(True)
        self._p_bevel_depth_slider.setValue(int(v * 100))
        self._p_bevel_depth_slider.blockSignals(False)
        self._apply_layer_effect(bevel_depth=float(v))

    def _on_p_bevel_hl_color(self):
        layer = self._get_layer()
        if layer is None:
            return
        c = QColorDialog.getColor(QColor(layer.bevel_highlight_color), self.dock, "Highlight")
        if c.isValid():
            update_color_btn(self._p_bevel_hl_btn, c)
            self._apply_layer_effect(bevel_highlight_color=c.name())

    def _on_p_bevel_hl_opacity(self, v: int):
        self._apply_layer_effect(bevel_highlight_opacity=v / 100.0)

    def _on_p_bevel_sh_color(self):
        layer = self._get_layer()
        if layer is None:
            return
        c = QColorDialog.getColor(QColor(layer.bevel_shadow_color), self.dock, "Shadow Color")
        if c.isValid():
            update_color_btn(self._p_bevel_sh_btn, c)
            self._apply_layer_effect(bevel_shadow_color=c.name())

    def _on_p_bevel_sh_opacity(self, v: int):
        self._apply_layer_effect(bevel_shadow_opacity=v / 100.0)

    # --- Structure handlers ---
    def _on_p_struct_toggled(self, checked):
        self._p_struct_container.setEnabled(checked)
        self._apply_layer_effect(structure_enabled=bool(checked))

    def _on_p_struct_tex_changed(self, idx: int):
        tex_id = self._p_struct_tex_combo.itemData(idx) or ""
        self._apply_layer_effect(structure_pattern_id=tex_id or None)

    def _on_p_struct_scale_slider(self, v):
        val = v / 100.0
        self._p_struct_scale_spin.blockSignals(True)
        self._p_struct_scale_spin.setValue(val)
        self._p_struct_scale_spin.blockSignals(False)
        self._apply_layer_effect(structure_scale=val)

    def _on_p_struct_scale_spin(self, v):
        self._p_struct_scale_slider.blockSignals(True)
        self._p_struct_scale_slider.setValue(int(v * 100))
        self._p_struct_scale_slider.blockSignals(False)
        self._apply_layer_effect(structure_scale=float(v))

    def _on_p_struct_depth_slider(self, v):
        self._p_struct_depth_spin.blockSignals(True)
        self._p_struct_depth_spin.setValue(int(v))
        self._p_struct_depth_spin.blockSignals(False)
        self._apply_layer_effect(structure_depth=float(v))

    def _on_p_struct_depth_spin(self, v):
        self._p_struct_depth_slider.blockSignals(True)
        self._p_struct_depth_slider.setValue(int(v))
        self._p_struct_depth_slider.blockSignals(False)
        self._apply_layer_effect(structure_depth=float(v))

    def _on_p_struct_invert(self, checked):
        self._apply_layer_effect(structure_invert=bool(checked))
