"""Hexside tool options builder."""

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

from app.commands.hexside_commands import EditHexsideCommand, EditHexsideLayerEffectsCommand
from app.io.hexside_preset_manager import (
    HexsidePreset,
    delete_hexside_preset,
    is_builtin_hexside_preset,
    list_hexside_presets,
    load_hexside_preset,
    save_hexside_preset,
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
from app.panels.tool_options.helpers import (
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.panels.tool_options.sidebar_widgets import (
    HexsidePresetSidebar,
    TextureBrowserSidebar,
    render_hexside_preview,
)
from app.panels.texture_manager_dialog import TextureManagerDialog
from app.tools.hexside_tool import HexsideTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel

# Maximum columns for the color grid
_PALETTE_GRID_COLS = 4


class HexsideOptions:
    """Builds and manages the hexside tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._hexside_tool: HexsideTool | None = None
        self._hst_texture_sidebar: TextureBrowserSidebar | None = None
        self._hsp_preset_sidebar: HexsidePresetSidebar | None = None
        self._hs_ol_texture_sidebar: TextureBrowserSidebar | None = None
        self._selected_ol_browser_texture: LibraryTexture | None = None
        self._ol_texture_browser_buttons: dict[str, QToolButton] = {}

    def create(self, tool: HexsideTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._hexside_tool = tool
        tool.on_selection_changed = self._on_selection_changed

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        place_btn = QPushButton("Place")
        place_btn.setCheckable(True)
        place_btn.setChecked(tool.mode == "place")
        place_btn.setToolTip("Draw new hexside markings on edges")
        falloff_btn = QPushButton("Falloff")
        falloff_btn.setCheckable(True)
        falloff_btn.setChecked(tool.mode == "falloff")
        falloff_btn.setToolTip("Paint a gradient blend band along hex edges")
        teeth_btn = QPushButton("Gradient")
        teeth_btn.setCheckable(True)
        teeth_btn.setChecked(tool.mode == "teeth")
        teeth_btn.setToolTip("Paint teeth or lines gradient along hex edges")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")
        select_btn.setToolTip("Select and edit existing hexside objects")

        self._hs_mode_group = QButtonGroup(widget)
        self._hs_mode_group.setExclusive(True)
        self._hs_mode_group.addButton(place_btn, 0)
        self._hs_mode_group.addButton(falloff_btn, 1)
        self._hs_mode_group.addButton(teeth_btn, 2)
        self._hs_mode_group.addButton(select_btn, 3)
        self._hs_mode_group.idToggled.connect(self._on_hs_mode_changed)

        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(place_btn, 0, 0)
        mode_grid.addWidget(falloff_btn, 0, 1)
        mode_grid.addWidget(teeth_btn, 1, 0)
        mode_grid.addWidget(select_btn, 1, 1)
        mode_gl.addLayout(mode_grid)

        layout.addWidget(mode_group)

        # ===== Presets group =====
        self._preset_group = QGroupBox("Presets")
        preset_group = self._preset_group
        preset_gl = QVBoxLayout(preset_group)
        preset_gl.setContentsMargins(6, 4, 6, 4)
        preset_gl.setSpacing(4)

        # Preview label
        self._hsp_preview = QLabel()
        self._hsp_preview.setFixedHeight(40)
        self._hsp_preview.setScaledContents(False)
        from PySide6.QtWidgets import QSizePolicy
        self._hsp_preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed,
        )
        self._hsp_preview.setStyleSheet(
            "background-color: #d0d0d0; border: 1px solid #999; padding: 2px;"
        )
        self._hsp_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preset_gl.addWidget(self._hsp_preview)

        # Combo
        combo_layout = QHBoxLayout()
        self._hsp_combo = QComboBox()
        self._hsp_combo.setMinimumWidth(60)
        self._hsp_combo.setToolTip("Select a saved hexside preset")
        self._hsp_combo.currentTextChanged.connect(self._hsp_on_selected)
        combo_layout.addWidget(self._hsp_combo, stretch=1)
        preset_gl.addLayout(combo_layout)

        # Expand button (own row, above action buttons)
        self._hsp_expand_btn = QPushButton("Expand")
        self._hsp_expand_btn.setCheckable(True)
        self._hsp_expand_btn.setToolTip("Show all presets in expanded sidebar")
        self._hsp_expand_btn.clicked.connect(self._hsp_on_toggle_sidebar)
        preset_gl.addWidget(self._hsp_expand_btn)

        # Buttons
        btn_layout = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.setToolTip("Apply selected preset to current settings")
        load_btn.clicked.connect(self._hsp_on_load)
        btn_layout.addWidget(load_btn)

        save_btn = QPushButton("Save")
        save_btn.setToolTip("Save current settings as a new preset")
        save_btn.clicked.connect(self._hsp_on_save)
        btn_layout.addWidget(save_btn)

        del_btn = QPushButton("Delete")
        del_btn.setToolTip("Delete selected preset")
        del_btn.clicked.connect(self._hsp_on_delete)
        btn_layout.addWidget(del_btn)
        preset_gl.addLayout(btn_layout)

        layout.addWidget(preset_group)

        # Populate preset combo
        self._hsp_refresh_combo()
        self._hsp_update_preview()

        # ===== Hexside section =====
        self._main_group = QGroupBox("Hexside")
        main_group = self._main_group
        main_gl = QVBoxLayout(main_group)
        main_gl.setContentsMargins(6, 4, 6, 4)
        main_gl.setSpacing(4)

        # ===== Paint mode selector =====
        paint_mode_group = QGroupBox("Paint Mode")
        pm_gl = QVBoxLayout(paint_mode_group)
        pm_gl.setContentsMargins(6, 4, 6, 4)
        pm_gl.setSpacing(4)
        pm_btn_layout = QHBoxLayout()

        pm_color_btn = QPushButton("Color")
        pm_color_btn.setCheckable(True)
        pm_color_btn.setChecked(True)
        pm_color_btn.setToolTip("Paint hexsides with a solid color")
        pm_texture_btn = QPushButton("Texture")
        pm_texture_btn.setCheckable(True)
        pm_texture_btn.setToolTip("Paint hexsides with a texture image")

        self._hs_paint_mode_group = QButtonGroup(widget)
        self._hs_paint_mode_group.setExclusive(True)
        self._hs_paint_mode_group.addButton(pm_color_btn, 0)
        self._hs_paint_mode_group.addButton(pm_texture_btn, 1)
        self._hs_paint_mode_group.idToggled.connect(self._on_hs_paint_mode_changed)

        pm_btn_layout.addWidget(pm_color_btn)
        pm_btn_layout.addWidget(pm_texture_btn)
        pm_gl.addLayout(pm_btn_layout)
        main_gl.addWidget(paint_mode_group)

        # ===== Color group (with palette) =====
        self._hs_selected_palette_idx = -1
        self._hs_current_palette: ColorPalette | None = None
        self._hs_palette_color_buttons: list[QPushButton] = []

        self._hs_color_group = QGroupBox("Color")
        color_gl = QVBoxLayout(self._hs_color_group)
        color_gl.setContentsMargins(6, 4, 6, 4)
        color_gl.setSpacing(4)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._hs_color_btn = QPushButton()
        self._hs_color_btn.setFixedSize(40, 25)
        self._hs_color_btn.setToolTip("Click to pick the hexside color")
        update_color_btn(self._hs_color_btn, QColor(tool.color))
        self._hs_color_btn.clicked.connect(self._on_hs_color_pick)
        color_row.addWidget(self._hs_color_btn)
        color_row.addStretch()
        color_gl.addLayout(color_row)

        # --- Palette section ---
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        color_gl.addWidget(separator)

        self._hs_palette_combo = QComboBox()
        self._hs_palette_combo.setToolTip("Choose a color palette for quick color selection")
        color_gl.addLayout(make_palette_row(self._hs_palette_combo, self.dock))

        self._hs_color_grid_widget = QWidget()
        self._hs_color_grid_layout = QGridLayout(self._hs_color_grid_widget)
        self._hs_color_grid_layout.setSpacing(3)
        self._hs_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        color_gl.addWidget(self._hs_color_grid_widget)

        main_gl.addWidget(self._hs_color_group)

        # ===== Texture group =====
        self._hst_texture_catalog: TextureCatalog = load_texture_catalog()
        self._hst_thumb_cache: dict[str, QPixmap] = {}
        self._hst_browser_buttons: dict[str, QToolButton] = {}
        self._hst_selected_texture: LibraryTexture | None = None

        self._hs_texture_group = QGroupBox("Texture")
        tex_gl = QVBoxLayout(self._hs_texture_group)
        tex_gl.setContentsMargins(6, 4, 6, 4)
        tex_gl.setSpacing(4)

        # Game filter
        hst_game_layout = QHBoxLayout()
        hst_game_layout.addWidget(QLabel("Game:"))
        self._hst_game_combo = QComboBox()
        self._hst_game_combo.setMinimumWidth(80)
        self._hst_game_combo.setToolTip("Filter textures by game/source")
        self._hst_game_combo.currentTextChanged.connect(self._hst_on_filter_changed)
        hst_game_layout.addWidget(self._hst_game_combo, stretch=1)
        tex_gl.addLayout(hst_game_layout)

        # Category filter
        hst_cat_layout = QHBoxLayout()
        hst_cat_layout.addWidget(QLabel("Category:"))
        self._hst_category_combo = QComboBox()
        self._hst_category_combo.setMinimumWidth(80)
        self._hst_category_combo.setToolTip("Filter textures by category")
        self._hst_category_combo.currentTextChanged.connect(self._hst_on_filter_changed)
        hst_cat_layout.addWidget(self._hst_category_combo, stretch=1)
        tex_gl.addLayout(hst_cat_layout)

        # Scope filter (All / User Only)
        hst_scope_layout = QHBoxLayout()
        hst_scope_layout.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._hst_scope_combo = make_texture_scope_combo(
            None, self._hst_on_filter_changed,
        )
        hst_scope_layout.addWidget(self._hst_scope_combo, stretch=1)
        tex_gl.addLayout(hst_scope_layout)

        # Search
        hst_search_layout = QHBoxLayout()
        hst_search_layout.addWidget(QLabel("Search:"))
        self._hst_search_edit = QLineEdit()
        self._hst_search_edit.setPlaceholderText("Filter by name...")
        self._hst_search_edit.setToolTip("Type to filter textures by name")
        self._hst_search_edit.textChanged.connect(self._hst_on_filter_changed)
        hst_search_layout.addWidget(self._hst_search_edit, stretch=1)
        tex_gl.addLayout(hst_search_layout)

        # Thumbnail grid
        hst_scroll = QScrollArea()
        hst_scroll.setWidgetResizable(True)
        hst_scroll.setFixedHeight(210)
        self._hst_grid_container = QWidget()
        self._hst_grid_layout = QGridLayout(self._hst_grid_container)
        self._hst_grid_layout.setSpacing(4)
        self._hst_grid_layout.setContentsMargins(2, 2, 2, 2)
        hst_scroll.setWidget(self._hst_grid_container)
        tex_gl.addWidget(hst_scroll)

        # Manager + Expand buttons
        hst_btn_layout = QHBoxLayout()
        hst_manager_btn = QPushButton("Manager...")
        hst_manager_btn.setToolTip("Open the texture library manager")
        hst_manager_btn.clicked.connect(self._hst_on_open_manager)
        hst_btn_layout.addWidget(hst_manager_btn)
        self._hst_expand_btn = QPushButton("Expand")
        self._hst_expand_btn.setCheckable(True)
        self._hst_expand_btn.setToolTip("Show the texture browser in an expanded sidebar")
        self._hst_expand_btn.clicked.connect(self._hst_on_toggle_sidebar)
        hst_btn_layout.addWidget(self._hst_expand_btn)
        tex_gl.addLayout(hst_btn_layout)

        # Separator before transform controls
        hst_sep = QFrame()
        hst_sep.setFrameShape(QFrame.Shape.HLine)
        hst_sep.setFrameShadow(QFrame.Shadow.Sunken)
        tex_gl.addWidget(hst_sep)

        # Zoom
        hst_zoom_row = QHBoxLayout()
        hst_zoom_row.addWidget(QLabel("Zoom:"))
        self._hst_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._hst_zoom_slider.setRange(1, 100)  # 0.1-10.0
        self._hst_zoom_slider.setValue(int(tool.texture_zoom * 10))
        self._hst_zoom_slider.setToolTip("Scale the hexside texture (0.1x – 10.0x)")
        self._hst_zoom_slider.valueChanged.connect(self._on_hst_zoom_slider)
        hst_zoom_row.addWidget(self._hst_zoom_slider, stretch=1)
        self._hst_zoom_spin = QDoubleSpinBox()
        self._hst_zoom_spin.setRange(0.1, 10.0)
        self._hst_zoom_spin.setSingleStep(0.1)
        self._hst_zoom_spin.setDecimals(2)
        self._hst_zoom_spin.setSuffix("x")
        self._hst_zoom_spin.setValue(tool.texture_zoom)
        self._hst_zoom_spin.setFixedWidth(70)
        self._hst_zoom_spin.setToolTip("Scale the hexside texture (0.1x – 10.0x)")
        self._hst_zoom_spin.valueChanged.connect(self._on_hst_zoom_spin)
        hst_zoom_row.addWidget(self._hst_zoom_spin)
        tex_gl.addLayout(hst_zoom_row)

        # Rotation
        hst_rot_row = QHBoxLayout()
        hst_rot_row.addWidget(QLabel("Rotation:"))
        self._hst_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._hst_rotation_slider.setRange(0, 359)
        self._hst_rotation_slider.setValue(int(tool.texture_rotation))
        self._hst_rotation_slider.setToolTip("Rotate the hexside texture (0\u00b0 \u2013 359\u00b0)")
        self._hst_rotation_slider.valueChanged.connect(self._on_hst_rot_slider)
        hst_rot_row.addWidget(self._hst_rotation_slider, stretch=1)
        self._hst_rotation_spin = QSpinBox()
        self._hst_rotation_spin.setRange(0, 359)
        self._hst_rotation_spin.setSuffix("\u00b0")
        self._hst_rotation_spin.setWrapping(True)
        self._hst_rotation_spin.setValue(int(tool.texture_rotation))
        self._hst_rotation_spin.setFixedWidth(60)
        self._hst_rotation_spin.setToolTip("Rotate the hexside texture (0\u00b0 \u2013 359\u00b0)")
        self._hst_rotation_spin.valueChanged.connect(self._on_hst_rot_spin)
        hst_rot_row.addWidget(self._hst_rotation_spin)
        tex_gl.addLayout(hst_rot_row)

        # Rotation preset buttons
        self._hst_rot_buttons: list[QPushButton] = []
        hst_rot_btn_layout = QHBoxLayout()
        hst_rot_btn_layout.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.texture_rotation))
            btn.setToolTip(f"Set texture rotation to {deg}°")
            btn.clicked.connect(
                lambda _, d=deg: self._on_hst_rot_preset(d)
            )
            hst_rot_btn_layout.addWidget(btn)
            self._hst_rot_buttons.append(btn)
        hst_rot_btn_layout.addStretch()
        tex_gl.addLayout(hst_rot_btn_layout)

        # Set initial visibility based on tool paint mode
        _hs_init_texture = getattr(tool, 'paint_mode', 'color') == 'texture'
        self._hs_color_group.setVisible(not _hs_init_texture)
        self._hs_texture_group.setVisible(_hs_init_texture)
        main_gl.addWidget(self._hs_texture_group)

        # Width
        width_row = QHBoxLayout()
        width_row.addWidget(QLabel("Width:"))
        self._hs_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_width_slider.setRange(1, 80)  # 0.5-40.0 in 0.5 steps
        self._hs_width_slider.setValue(int(tool.width * 2))
        self._hs_width_slider.setToolTip("Hexside line width in mm (0.5 – 40.0)")
        self._hs_width_slider.valueChanged.connect(self._on_hs_width_slider)
        width_row.addWidget(self._hs_width_slider, stretch=1)
        self._hs_width_spin = QDoubleSpinBox()
        self._hs_width_spin.setRange(0.5, 40.0)
        self._hs_width_spin.setSingleStep(0.5)
        self._hs_width_spin.setValue(tool.width)
        self._hs_width_spin.setFixedWidth(65)
        self._hs_width_spin.setToolTip("Hexside line width in mm (0.5 – 40.0)")
        self._hs_width_spin.valueChanged.connect(self._on_hs_width_spin)
        width_row.addWidget(self._hs_width_spin)
        main_gl.addLayout(width_row)

        # Cap style: Round vs Flat endpoint shape.  Applied to both
        # the main line stroke AND the outline so the entire bar
        # terminates with the same shape.
        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel("Cap:"))
        self._hs_cap_combo = QComboBox()
        self._hs_cap_combo.addItem("Round", "round")
        self._hs_cap_combo.addItem("Flat", "flat")
        self._hs_cap_combo.addItem("Square", "square")
        idx_cap = self._hs_cap_combo.findData(getattr(tool, "cap", "round"))
        if idx_cap >= 0:
            self._hs_cap_combo.setCurrentIndex(idx_cap)
        self._hs_cap_combo.setToolTip(
            "End-cap style for the hexside line endpoints — Round "
            "(classic rounded), Flat (square-flush, terminates exactly "
            "at the endpoint) or Square (same perpendicular face as "
            "Flat but extended by half the line width, producing a "
            "short stub past the endpoint)."
        )
        self._hs_cap_combo.currentIndexChanged.connect(self._on_hs_cap_changed)
        cap_row.addWidget(self._hs_cap_combo, stretch=1)
        main_gl.addLayout(cap_row)

        # Opacity
        hs_opacity_row = QHBoxLayout()
        hs_opacity_row.addWidget(QLabel("Opacity:"))
        self._hs_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_opacity_slider.setRange(0, 100)
        self._hs_opacity_slider.setValue(round(tool.opacity * 100))
        self._hs_opacity_slider.setToolTip("Hexside opacity (0 – 100%)")
        self._hs_opacity_slider.valueChanged.connect(self._on_hs_opacity_slider)
        hs_opacity_row.addWidget(self._hs_opacity_slider, stretch=1)
        self._hs_opacity_spin = QSpinBox()
        self._hs_opacity_spin.setRange(0, 100)
        self._hs_opacity_spin.setSuffix("%")
        self._hs_opacity_spin.setValue(round(tool.opacity * 100))
        self._hs_opacity_spin.setFixedWidth(60)
        self._hs_opacity_spin.setToolTip("Hexside opacity (0 – 100%)")
        self._hs_opacity_spin.valueChanged.connect(self._on_hs_opacity_spin)
        hs_opacity_row.addWidget(self._hs_opacity_spin)
        main_gl.addLayout(hs_opacity_row)

        # Hardness (soft outer edge)
        hs_hardness_row = QHBoxLayout()
        hs_hardness_row.addWidget(QLabel("Hardness:"))
        self._hs_hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_hardness_slider.setRange(0, 100)
        self._hs_hardness_slider.setValue(round(float(getattr(tool, "hardness", 1.0)) * 100))
        self._hs_hardness_slider.setToolTip(
            "Hexside outer-edge hardness — 100% = crisp line, lower values "
            "add a soft halo that fades to transparent."
        )
        self._hs_hardness_slider.valueChanged.connect(self._on_hs_hardness_slider)
        hs_hardness_row.addWidget(self._hs_hardness_slider, stretch=1)
        self._hs_hardness_spin = QSpinBox()
        self._hs_hardness_spin.setRange(0, 100)
        self._hs_hardness_spin.setSuffix("%")
        self._hs_hardness_spin.setValue(round(float(getattr(tool, "hardness", 1.0)) * 100))
        self._hs_hardness_spin.setFixedWidth(60)
        self._hs_hardness_spin.setToolTip("Hexside outer-edge hardness (0 = soft, 100 = crisp)")
        self._hs_hardness_spin.valueChanged.connect(self._on_hs_hardness_spin)
        hs_hardness_row.addWidget(self._hs_hardness_spin)
        main_gl.addLayout(hs_hardness_row)
        layout.addWidget(main_group)

        # ===== Outline group =====
        self._hs_ol_selected_palette_idx = -1
        self._hs_ol_current_palette: ColorPalette | None = None
        self._hs_ol_palette_color_buttons: list[QPushButton] = []

        self._outline_group = QGroupBox("Outline")
        outline_group = self._outline_group
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)
        outline_gl.setSpacing(4)

        self._hs_outline_cb = QCheckBox("Enable Outline")
        self._hs_outline_cb.setChecked(tool.outline)
        self._hs_outline_cb.setToolTip("Draw a contrasting outline around the hexside line")
        self._hs_outline_cb.toggled.connect(self._on_hs_outline_toggled)
        outline_gl.addWidget(self._hs_outline_cb)

        self._hs_ol_container = QWidget()
        ol_c_layout = QVBoxLayout(self._hs_ol_container)
        ol_c_layout.setContentsMargins(0, 0, 0, 0)

        # --- Outline Paint Mode (Color | Texture) ---
        is_ol_texture = bool(tool.outline_texture_id)
        ol_pm_group = QGroupBox("Paint Mode")
        ol_pm_gl = QVBoxLayout(ol_pm_group)
        ol_pm_gl.setContentsMargins(6, 4, 6, 4)
        ol_pm_gl.setSpacing(4)
        ol_pm_btn_layout = QHBoxLayout()
        ol_pm_color_btn = QPushButton("Color")
        ol_pm_color_btn.setCheckable(True)
        ol_pm_color_btn.setChecked(not is_ol_texture)
        ol_pm_color_btn.setToolTip("Paint the outline with a solid color")
        ol_pm_texture_btn = QPushButton("Texture")
        ol_pm_texture_btn.setCheckable(True)
        ol_pm_texture_btn.setChecked(is_ol_texture)
        ol_pm_texture_btn.setToolTip("Paint the outline with a texture image")
        self._hs_ol_paint_mode_group = QButtonGroup(widget)
        self._hs_ol_paint_mode_group.setExclusive(True)
        self._hs_ol_paint_mode_group.addButton(ol_pm_color_btn, 0)
        self._hs_ol_paint_mode_group.addButton(ol_pm_texture_btn, 1)
        self._hs_ol_paint_mode_group.idToggled.connect(self._on_ol_paint_mode_changed)
        ol_pm_btn_layout.addWidget(ol_pm_color_btn)
        ol_pm_btn_layout.addWidget(ol_pm_texture_btn)
        ol_pm_gl.addLayout(ol_pm_btn_layout)
        ol_c_layout.addWidget(ol_pm_group)

        # --- Outline Color section ---
        self._hs_ol_color_section = QGroupBox("Color")
        ol_color_sec_layout = QVBoxLayout(self._hs_ol_color_section)
        ol_color_sec_layout.setContentsMargins(6, 4, 6, 4)
        ol_color_sec_layout.setSpacing(4)

        ol_row = QHBoxLayout()
        ol_row.addWidget(QLabel("Color:"))
        self._hs_ol_color_btn = QPushButton()
        self._hs_ol_color_btn.setFixedSize(40, 25)
        self._hs_ol_color_btn.setToolTip("Click to pick the outline color")
        update_color_btn(self._hs_ol_color_btn, QColor(tool.outline_color))
        self._hs_ol_color_btn.clicked.connect(self._on_hs_outline_color_pick)
        ol_row.addWidget(self._hs_ol_color_btn)
        ol_row.addStretch()
        ol_color_sec_layout.addLayout(ol_row)

        ol_pal_sep = QFrame()
        ol_pal_sep.setFrameShape(QFrame.Shape.HLine)
        ol_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        ol_color_sec_layout.addWidget(ol_pal_sep)

        self._hs_ol_palette_combo = QComboBox()
        self._hs_ol_palette_combo.setToolTip("Choose a color palette for the outline")
        ol_color_sec_layout.addLayout(make_palette_row(self._hs_ol_palette_combo, self.dock))

        self._hs_ol_color_grid_widget = QWidget()
        self._hs_ol_color_grid_layout = QGridLayout(self._hs_ol_color_grid_widget)
        self._hs_ol_color_grid_layout.setSpacing(3)
        self._hs_ol_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        ol_color_sec_layout.addWidget(self._hs_ol_color_grid_widget)

        ol_c_layout.addWidget(self._hs_ol_color_section)
        self._hs_ol_color_section.setVisible(not is_ol_texture)

        # --- Outline Texture section ---
        self._hs_ol_texture_section = QGroupBox("Texture")
        ol_tex_sec_layout = QVBoxLayout(self._hs_ol_texture_section)
        ol_tex_sec_layout.setContentsMargins(6, 4, 6, 4)
        ol_tex_sec_layout.setSpacing(4)

        ol_tex_game_row = QHBoxLayout()
        ol_tex_game_row.addWidget(QLabel("Game:"))
        self._hs_ol_tex_game_combo = QComboBox()
        self._hs_ol_tex_game_combo.setMinimumWidth(80)
        self._hs_ol_tex_game_combo.setToolTip("Filter outline textures by game/source")
        self._hs_ol_tex_game_combo.currentTextChanged.connect(self._on_ol_tex_filter_changed)
        ol_tex_game_row.addWidget(self._hs_ol_tex_game_combo, stretch=1)
        ol_tex_sec_layout.addLayout(ol_tex_game_row)

        ol_tex_cat_row = QHBoxLayout()
        ol_tex_cat_row.addWidget(QLabel("Category:"))
        self._hs_ol_tex_category_combo = QComboBox()
        self._hs_ol_tex_category_combo.setMinimumWidth(80)
        self._hs_ol_tex_category_combo.setToolTip("Filter outline textures by category")
        self._hs_ol_tex_category_combo.currentTextChanged.connect(self._on_ol_tex_filter_changed)
        ol_tex_cat_row.addWidget(self._hs_ol_tex_category_combo, stretch=1)
        ol_tex_sec_layout.addLayout(ol_tex_cat_row)

        ol_tex_scope_row = QHBoxLayout()
        ol_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._hs_ol_tex_scope_combo = make_texture_scope_combo(
            None, self._on_ol_tex_filter_changed,
        )
        ol_tex_scope_row.addWidget(self._hs_ol_tex_scope_combo, stretch=1)
        ol_tex_sec_layout.addLayout(ol_tex_scope_row)

        ol_tex_search_row = QHBoxLayout()
        ol_tex_search_row.addWidget(QLabel("Search:"))
        self._hs_ol_tex_search_edit = QLineEdit()
        self._hs_ol_tex_search_edit.setPlaceholderText("Filter by name...")
        self._hs_ol_tex_search_edit.setToolTip("Type to filter outline textures by name")
        self._hs_ol_tex_search_edit.textChanged.connect(self._on_ol_tex_filter_changed)
        ol_tex_search_row.addWidget(self._hs_ol_tex_search_edit, stretch=1)
        ol_tex_sec_layout.addLayout(ol_tex_search_row)

        self._hs_ol_tex_scroll = QScrollArea()
        self._hs_ol_tex_scroll.setWidgetResizable(True)
        self._hs_ol_tex_scroll.setFixedHeight(210)
        ol_tex_grid_container = QWidget()
        self._hs_ol_tex_grid_layout = QGridLayout(ol_tex_grid_container)
        self._hs_ol_tex_grid_layout.setSpacing(4)
        self._hs_ol_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._hs_ol_tex_scroll.setWidget(ol_tex_grid_container)
        ol_tex_sec_layout.addWidget(self._hs_ol_tex_scroll)

        ol_tex_btn_row = QHBoxLayout()
        ol_tex_mgr_btn = QPushButton("Manager...")
        ol_tex_mgr_btn.setToolTip("Open the texture library manager")
        ol_tex_mgr_btn.clicked.connect(self._hst_on_open_manager)
        ol_tex_btn_row.addWidget(ol_tex_mgr_btn)
        self._hs_ol_tex_expand_btn = QPushButton("Expand")
        self._hs_ol_tex_expand_btn.setCheckable(True)
        self._hs_ol_tex_expand_btn.setToolTip("Show the outline texture browser in an expanded sidebar")
        self._hs_ol_tex_expand_btn.clicked.connect(self._on_toggle_ol_texture_sidebar)
        ol_tex_btn_row.addWidget(self._hs_ol_tex_expand_btn)
        ol_tex_sec_layout.addLayout(ol_tex_btn_row)

        ol_tex_sep = QFrame()
        ol_tex_sep.setFrameShape(QFrame.Shape.HLine)
        ol_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        ol_tex_sec_layout.addWidget(ol_tex_sep)

        ol_tex_zoom_row = QHBoxLayout()
        ol_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._hs_ol_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_ol_tex_zoom_slider.setRange(1, 100)
        self._hs_ol_tex_zoom_slider.setValue(int(tool.outline_texture_zoom * 10))
        self._hs_ol_tex_zoom_slider.setToolTip("Scale the outline texture (0.1x – 10.0x)")
        self._hs_ol_tex_zoom_slider.valueChanged.connect(self._on_hs_ol_tex_zoom_slider)
        ol_tex_zoom_row.addWidget(self._hs_ol_tex_zoom_slider, stretch=1)
        self._hs_ol_tex_zoom_spin = QDoubleSpinBox()
        self._hs_ol_tex_zoom_spin.setRange(0.1, 10.0)
        self._hs_ol_tex_zoom_spin.setSingleStep(0.1)
        self._hs_ol_tex_zoom_spin.setDecimals(2)
        self._hs_ol_tex_zoom_spin.setSuffix("x")
        self._hs_ol_tex_zoom_spin.setValue(tool.outline_texture_zoom)
        self._hs_ol_tex_zoom_spin.setFixedWidth(70)
        self._hs_ol_tex_zoom_spin.setToolTip("Scale the outline texture (0.1x – 10.0x)")
        self._hs_ol_tex_zoom_spin.valueChanged.connect(self._on_hs_ol_tex_zoom_spin)
        ol_tex_zoom_row.addWidget(self._hs_ol_tex_zoom_spin)
        ol_tex_sec_layout.addLayout(ol_tex_zoom_row)

        ol_tex_rot_row = QHBoxLayout()
        ol_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._hs_ol_tex_rotation_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_ol_tex_rotation_slider.setRange(0, 359)
        self._hs_ol_tex_rotation_slider.setValue(int(tool.outline_texture_rotation))
        self._hs_ol_tex_rotation_slider.setToolTip("Rotate the outline texture (0\u00b0 \u2013 359\u00b0)")
        self._hs_ol_tex_rotation_slider.valueChanged.connect(self._on_hs_ol_tex_rot_slider)
        ol_tex_rot_row.addWidget(self._hs_ol_tex_rotation_slider, stretch=1)
        self._hs_ol_tex_rotation_spin = QSpinBox()
        self._hs_ol_tex_rotation_spin.setRange(0, 359)
        self._hs_ol_tex_rotation_spin.setSuffix("\u00b0")
        self._hs_ol_tex_rotation_spin.setWrapping(True)
        self._hs_ol_tex_rotation_spin.setValue(int(tool.outline_texture_rotation))
        self._hs_ol_tex_rotation_spin.setFixedWidth(60)
        self._hs_ol_tex_rotation_spin.setToolTip("Rotate the outline texture (0\u00b0 \u2013 359\u00b0)")
        self._hs_ol_tex_rotation_spin.valueChanged.connect(self._on_hs_ol_tex_rot_spin)
        ol_tex_rot_row.addWidget(self._hs_ol_tex_rotation_spin)
        ol_tex_sec_layout.addLayout(ol_tex_rot_row)

        self._hs_ol_tex_rot_buttons: list[QPushButton] = []
        ol_tex_rot_btn_row = QHBoxLayout()
        ol_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(tool.outline_texture_rotation))
            btn.setToolTip(f"Set outline texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_ol_tex_rot_preset(d))
            ol_tex_rot_btn_row.addWidget(btn)
            self._hs_ol_tex_rot_buttons.append(btn)
        ol_tex_rot_btn_row.addStretch()
        ol_tex_sec_layout.addLayout(ol_tex_rot_btn_row)

        ol_c_layout.addWidget(self._hs_ol_texture_section)
        self._hs_ol_texture_section.setVisible(is_ol_texture)

        # --- Outline Width ---
        self._hs_ol_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_ol_width_slider.setRange(1, 40)  # 0.5-20.0 in 0.5 steps
        self._hs_ol_width_slider.setValue(int(tool.outline_width * 2))
        self._hs_ol_width_slider.setToolTip("Outline width in mm (0.5 – 20.0)")
        self._hs_ol_width_slider.valueChanged.connect(self._on_hs_ol_width_slider)
        ol_w_row = QHBoxLayout()
        ol_w_row.addWidget(QLabel("Width:"))
        ol_w_row.addWidget(self._hs_ol_width_slider, stretch=1)
        self._hs_ol_width_spin = QDoubleSpinBox()
        self._hs_ol_width_spin.setRange(0.5, 20.0)
        self._hs_ol_width_spin.setSingleStep(0.5)
        self._hs_ol_width_spin.setValue(tool.outline_width)
        self._hs_ol_width_spin.setFixedWidth(65)
        self._hs_ol_width_spin.setToolTip("Outline width in mm (0.5 – 20.0)")
        self._hs_ol_width_spin.valueChanged.connect(self._on_hs_ol_width_spin)
        ol_w_row.addWidget(self._hs_ol_width_spin)
        ol_c_layout.addLayout(ol_w_row)

        # Outline Opacity
        ol_opacity_row = QHBoxLayout()
        ol_opacity_row.addWidget(QLabel("Opacity:"))
        self._hs_ol_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_ol_opacity_slider.setRange(0, 100)
        self._hs_ol_opacity_slider.setValue(round(tool.outline_opacity * 100))
        self._hs_ol_opacity_slider.setToolTip("Outline opacity (0 – 100%)")
        self._hs_ol_opacity_slider.valueChanged.connect(self._on_hs_ol_opacity_slider)
        ol_opacity_row.addWidget(self._hs_ol_opacity_slider, stretch=1)
        self._hs_ol_opacity_spin = QSpinBox()
        self._hs_ol_opacity_spin.setRange(0, 100)
        self._hs_ol_opacity_spin.setSuffix("%")
        self._hs_ol_opacity_spin.setValue(round(tool.outline_opacity * 100))
        self._hs_ol_opacity_spin.setFixedWidth(60)
        self._hs_ol_opacity_spin.setToolTip("Outline opacity (0 – 100%)")
        self._hs_ol_opacity_spin.valueChanged.connect(self._on_hs_ol_opacity_spin)
        ol_opacity_row.addWidget(self._hs_ol_opacity_spin)
        ol_c_layout.addLayout(ol_opacity_row)

        self._hs_ol_container.setEnabled(tool.outline)
        outline_gl.addWidget(self._hs_ol_container)

        # Draw-above-effects toggle (layer-level).  When on, the outline is
        # rendered ON TOP of the Shadow / Bevel / Structure composite so it
        # stays crisp and is NOT darkened / embossed by the effects.
        _layer = self._get_layer()
        self._hs_outline_above_cb = QCheckBox("Draw Outline Above Shadow / Bevel")
        self._hs_outline_above_cb.setChecked(
            bool(_layer.outline_above_effects) if _layer else False,
        )
        self._hs_outline_above_cb.setToolTip(
            "When enabled, the Outline pass is drawn ON TOP of the layer's "
            "Shadow / Bevel / Structure effects — so the outline stays crisp "
            "and unaffected by them."
        )
        self._hs_outline_above_cb.toggled.connect(self._on_hs_outline_above_toggled)
        outline_gl.addWidget(self._hs_outline_above_cb)

        layout.addWidget(outline_group)


        # ===== Random group =====
        self._random_group = QGroupBox("Random")
        random_group = self._random_group
        random_gl = QVBoxLayout(random_group)
        random_gl.setContentsMargins(6, 4, 6, 4)
        random_gl.setSpacing(4)

        self._hs_random_cb = QCheckBox("Enable Random")
        self._hs_random_cb.setChecked(tool.random)
        self._hs_random_cb.setToolTip("Add organic waviness to hexside lines via Catmull-Rom splines")
        self._hs_random_cb.toggled.connect(self._on_hs_random_toggled)
        random_gl.addWidget(self._hs_random_cb)

        self._hs_random_container = QWidget()
        random_c_layout = QVBoxLayout(self._hs_random_container)
        random_c_layout.setContentsMargins(0, 0, 0, 0)

        # Amplitude: slider + spin inline (0.0 - 20.0, step 0.5)
        amp_row = QHBoxLayout()
        amp_row.addWidget(QLabel("Amplitude:"))
        self._hs_amp_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_amp_slider.setRange(0, 200)  # 0.0 - 20.0 in 0.1 steps
        self._hs_amp_slider.setValue(int(tool.random_amplitude * 10))
        self._hs_amp_slider.setToolTip("Maximum perpendicular waviness of the line in mm (0.0 – 20.0)")
        self._hs_amp_slider.valueChanged.connect(self._on_hs_amp_slider)
        amp_row.addWidget(self._hs_amp_slider, stretch=1)
        self._hs_amp_spin = QDoubleSpinBox()
        self._hs_amp_spin.setRange(0.0, 20.0)
        self._hs_amp_spin.setSingleStep(0.5)
        self._hs_amp_spin.setValue(tool.random_amplitude)
        self._hs_amp_spin.setFixedWidth(65)
        self._hs_amp_spin.setToolTip("Maximum perpendicular waviness of the line in mm (0.0 – 20.0)")
        self._hs_amp_spin.valueChanged.connect(self._on_hs_amp_spin)
        amp_row.addWidget(self._hs_amp_spin)
        random_c_layout.addLayout(amp_row)

        # Offset: slider + spin inline (0.0 - 100.0, step 0.5)
        hs_offset_row = QHBoxLayout()
        hs_offset_row.addWidget(QLabel("Offset:"))
        self._hs_offset_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_offset_slider.setRange(0, 200)  # 0.0 - 100.0 in 0.5 steps
        self._hs_offset_slider.setValue(round(tool.random_offset / 0.5))
        self._hs_offset_slider.setToolTip("Perpendicular offset of the entire line from the edge (0.0 – 100.0)")
        self._hs_offset_slider.valueChanged.connect(self._on_hs_offset_slider)
        hs_offset_row.addWidget(self._hs_offset_slider, stretch=1)
        self._hs_offset_spin = QDoubleSpinBox()
        self._hs_offset_spin.setRange(0.0, 100.0)
        self._hs_offset_spin.setSingleStep(0.5)
        self._hs_offset_spin.setValue(tool.random_offset)
        self._hs_offset_spin.setFixedWidth(65)
        self._hs_offset_spin.setToolTip("Perpendicular offset of the entire line from the edge (0.0 – 100.0)")
        self._hs_offset_spin.valueChanged.connect(self._on_hs_offset_spin)
        hs_offset_row.addWidget(self._hs_offset_spin)
        random_c_layout.addLayout(hs_offset_row)

        # Distance: slider + spin inline (0.0 - 1.0, step 0.05)
        dist_row = QHBoxLayout()
        dist_row.addWidget(QLabel("Distance:"))
        self._hs_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_dist_slider.setRange(0, 100)  # 0.00 - 1.00 in 0.01 steps
        self._hs_dist_slider.setValue(int(tool.random_distance * 100))
        self._hs_dist_slider.setToolTip("Fraction of the edge length used for random control-point placement (0.0 – 1.0)")
        self._hs_dist_slider.valueChanged.connect(self._on_hs_dist_slider)
        dist_row.addWidget(self._hs_dist_slider, stretch=1)
        self._hs_dist_spin = QDoubleSpinBox()
        self._hs_dist_spin.setRange(0.0, 1.0)
        self._hs_dist_spin.setSingleStep(0.05)
        self._hs_dist_spin.setDecimals(2)
        self._hs_dist_spin.setValue(tool.random_distance)
        self._hs_dist_spin.setFixedWidth(65)
        self._hs_dist_spin.setToolTip("Fraction of the edge length used for random control-point placement (0.0 – 1.0)")
        self._hs_dist_spin.valueChanged.connect(self._on_hs_dist_spin)
        dist_row.addWidget(self._hs_dist_spin)
        random_c_layout.addLayout(dist_row)

        # Endpoint Disp.: slider + spin inline (0.0 - 50.0, step 0.5)
        ep_disp_row = QHBoxLayout()
        ep_disp_row.addWidget(QLabel("Endpoints:"))
        self._hs_ep_disp_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_ep_disp_slider.setRange(0, 500)  # 0.0 - 50.0 in 0.1 steps
        self._hs_ep_disp_slider.setValue(int(tool.random_endpoint * 10))
        self._hs_ep_disp_slider.setToolTip("Random displacement of line endpoints in mm (0.0 – 50.0)")
        self._hs_ep_disp_slider.valueChanged.connect(self._on_hs_ep_disp_slider)
        ep_disp_row.addWidget(self._hs_ep_disp_slider, stretch=1)
        self._hs_ep_disp_spin = QDoubleSpinBox()
        self._hs_ep_disp_spin.setRange(0.0, 50.0)
        self._hs_ep_disp_spin.setSingleStep(0.5)
        self._hs_ep_disp_spin.setValue(tool.random_endpoint)
        self._hs_ep_disp_spin.setFixedWidth(65)
        self._hs_ep_disp_spin.setToolTip("Random displacement of line endpoints in mm (0.0 – 50.0)")
        self._hs_ep_disp_spin.valueChanged.connect(self._on_hs_ep_disp_spin)
        ep_disp_row.addWidget(self._hs_ep_disp_spin)
        random_c_layout.addLayout(ep_disp_row)

        # Jitter: slider + spin inline (0.0 - 10.0, step 0.5)
        jitter_row = QHBoxLayout()
        jitter_row.addWidget(QLabel("Jitter:"))
        self._hs_jitter_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_jitter_slider.setRange(0, 100)  # 0.0 - 10.0 in 0.1 steps
        self._hs_jitter_slider.setValue(int(tool.random_jitter * 10))
        self._hs_jitter_slider.setToolTip("Random noise added to each control point position (0.0 – 10.0)")
        self._hs_jitter_slider.valueChanged.connect(self._on_hs_jitter_slider)
        jitter_row.addWidget(self._hs_jitter_slider, stretch=1)
        self._hs_jitter_spin = QDoubleSpinBox()
        self._hs_jitter_spin.setRange(0.0, 10.0)
        self._hs_jitter_spin.setSingleStep(0.5)
        self._hs_jitter_spin.setValue(tool.random_jitter)
        self._hs_jitter_spin.setFixedWidth(65)
        self._hs_jitter_spin.setToolTip("Random noise added to each control point position (0.0 – 10.0)")
        self._hs_jitter_spin.valueChanged.connect(self._on_hs_jitter_spin)
        jitter_row.addWidget(self._hs_jitter_spin)
        random_c_layout.addLayout(jitter_row)

        self._hs_random_container.setEnabled(tool.random)
        random_gl.addWidget(self._hs_random_container)

        layout.addWidget(random_group)

        # ===== Options group (Taper + Shift) =====
        self._options_group = QGroupBox("Options")
        options_group = self._options_group
        options_gl = QVBoxLayout(options_group)
        options_gl.setContentsMargins(6, 4, 6, 4)
        options_gl.setSpacing(4)

        self._hs_taper_cb = QCheckBox("Taper Free Ends")
        self._hs_taper_cb.setChecked(tool.taper)
        self._hs_taper_cb.setToolTip("Narrow the line width toward the free (unconnected) endpoints")
        self._hs_taper_cb.toggled.connect(self._on_hs_taper_toggled)
        options_gl.addWidget(self._hs_taper_cb)

        self._hs_taper_container = QWidget()
        taper_c_layout = QVBoxLayout(self._hs_taper_container)
        taper_c_layout.setContentsMargins(0, 0, 0, 0)

        tl_row = QHBoxLayout()
        tl_row.addWidget(QLabel("Length:"))
        self._hs_taper_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_taper_slider.setRange(1, 10)  # 0.1 - 1.0 in 0.1 steps
        self._hs_taper_slider.setValue(int(tool.taper_length * 10))
        self._hs_taper_slider.setToolTip("Fraction of the edge length over which tapering occurs (0.1 – 1.0)")
        self._hs_taper_slider.valueChanged.connect(self._on_hs_taper_slider)
        tl_row.addWidget(self._hs_taper_slider, stretch=1)
        self._hs_taper_spin = QDoubleSpinBox()
        self._hs_taper_spin.setRange(0.1, 1.0)
        self._hs_taper_spin.setSingleStep(0.1)
        self._hs_taper_spin.setDecimals(1)
        self._hs_taper_spin.setValue(tool.taper_length)
        self._hs_taper_spin.setFixedWidth(65)
        self._hs_taper_spin.setToolTip("Fraction of the edge length over which tapering occurs (0.1 – 1.0)")
        self._hs_taper_spin.valueChanged.connect(self._on_hs_taper_spin)
        tl_row.addWidget(self._hs_taper_spin)
        taper_c_layout.addLayout(tl_row)

        self._hs_taper_container.setEnabled(tool.taper)
        options_gl.addWidget(self._hs_taper_container)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        options_gl.addWidget(sep)

        # Shift slider
        shift_row = QHBoxLayout()
        shift_row.addWidget(QLabel("Shift:"))
        self._hs_shift_slider = QSlider(Qt.Orientation.Horizontal)
        self._hs_shift_slider.setRange(0, 150)
        self._hs_shift_slider.setValue(int(tool.shift * 10))
        self._hs_shift_slider.setToolTip("Perpendicular shift of the hexside line from its edge in mm (0.0 – 15.0)")
        self._hs_shift_slider.valueChanged.connect(self._on_hs_shift_slider)
        shift_row.addWidget(self._hs_shift_slider, stretch=1)
        self._hs_shift_spin = QDoubleSpinBox()
        self._hs_shift_spin.setRange(0.0, 15.0)
        self._hs_shift_spin.setSingleStep(0.5)
        self._hs_shift_spin.setValue(tool.shift)
        self._hs_shift_spin.setFixedWidth(65)
        self._hs_shift_spin.setToolTip("Perpendicular shift of the hexside line from its edge in mm (0.0 – 15.0)")
        self._hs_shift_spin.valueChanged.connect(self._on_hs_shift_spin)
        shift_row.addWidget(self._hs_shift_spin)
        options_gl.addLayout(shift_row)

        layout.addWidget(options_group)

        # ===== Falloff group (visible only in Falloff mode) =====
        self._fo_group = QGroupBox("Falloff")
        fo_gl = QVBoxLayout(self._fo_group)
        fo_gl.setContentsMargins(6, 4, 6, 4)
        fo_gl.setSpacing(4)

        # Width: slider + spin (1.0 - 100.0, step 0.5)
        fo_width_row = QHBoxLayout()
        fo_width_row.addWidget(QLabel("Width:"))
        self._fo_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._fo_width_slider.setRange(2, 200)  # 1.0 - 100.0 in 0.5 steps
        self._fo_width_slider.setValue(int(tool.falloff_width * 2))
        self._fo_width_slider.setToolTip("Width of the falloff gradient band in mm (1.0 – 100.0)")
        self._fo_width_slider.valueChanged.connect(self._on_fo_width_slider)
        fo_width_row.addWidget(self._fo_width_slider, stretch=1)
        self._fo_width_spin = QDoubleSpinBox()
        self._fo_width_spin.setRange(1.0, 100.0)
        self._fo_width_spin.setSingleStep(0.5)
        self._fo_width_spin.setValue(tool.falloff_width)
        self._fo_width_spin.setFixedWidth(65)
        self._fo_width_spin.setToolTip("Width of the falloff gradient band in mm (1.0 – 100.0)")
        self._fo_width_spin.valueChanged.connect(self._on_fo_width_spin)
        fo_width_row.addWidget(self._fo_width_spin)
        fo_gl.addLayout(fo_width_row)

        # Falloff amount: slider + spin (0 - 100 %, maps to 0.0 - 1.0)
        fo_amount_row = QHBoxLayout()
        fo_amount_row.addWidget(QLabel("Falloff:"))
        self._fo_amount_slider = QSlider(Qt.Orientation.Horizontal)
        self._fo_amount_slider.setRange(0, 100)
        self._fo_amount_slider.setValue(round(tool.falloff_amount * 100))
        self._fo_amount_slider.setToolTip("Strength of the terrain-blend falloff (0 – 100%)")
        self._fo_amount_slider.valueChanged.connect(self._on_fo_amount_slider)
        fo_amount_row.addWidget(self._fo_amount_slider, stretch=1)
        self._fo_amount_spin = QSpinBox()
        self._fo_amount_spin.setRange(0, 100)
        self._fo_amount_spin.setSuffix(" %")
        self._fo_amount_spin.setValue(round(tool.falloff_amount * 100))
        self._fo_amount_spin.setFixedWidth(65)
        self._fo_amount_spin.setToolTip("Strength of the terrain-blend falloff (0 – 100%)")
        self._fo_amount_spin.valueChanged.connect(self._on_fo_amount_spin)
        fo_amount_row.addWidget(self._fo_amount_spin)
        fo_gl.addLayout(fo_amount_row)

        # Random (organic edge variation, 0.0 - 20.0)
        fo_random_row = QHBoxLayout()
        fo_random_row.addWidget(QLabel("Random:"))
        self._fo_random_slider = QSlider(Qt.Orientation.Horizontal)
        self._fo_random_slider.setRange(0, 200)
        self._fo_random_slider.setValue(int(tool.falloff_random * 10))
        self._fo_random_slider.setToolTip("Organic edge variation for the falloff boundary (0.0 – 20.0)")
        self._fo_random_slider.valueChanged.connect(self._on_fo_random_slider)
        fo_random_row.addWidget(self._fo_random_slider, stretch=1)
        self._fo_random_spin = QDoubleSpinBox()
        self._fo_random_spin.setRange(0.0, 20.0)
        self._fo_random_spin.setSingleStep(0.5)
        self._fo_random_spin.setValue(tool.falloff_random)
        self._fo_random_spin.setFixedWidth(65)
        self._fo_random_spin.setToolTip("Organic edge variation for the falloff boundary (0.0 – 20.0)")
        self._fo_random_spin.valueChanged.connect(self._on_fo_random_spin)
        fo_random_row.addWidget(self._fo_random_spin)
        fo_gl.addLayout(fo_random_row)

        self._fo_group.setVisible(tool.mode == "falloff")
        layout.addWidget(self._fo_group)

        # ===== Gradient group (visible only in Gradient mode) =====
        self._teeth_group = QGroupBox("Gradient")
        teeth_gl = QVBoxLayout(self._teeth_group)
        teeth_gl.setContentsMargins(6, 4, 6, 4)
        teeth_gl.setSpacing(4)

        # Type selector (Teeth = current rendering, Lines = WIP placeholder)
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Type:"))
        self._gradient_type_teeth_btn = QPushButton("Teeth")
        self._gradient_type_teeth_btn.setCheckable(True)
        self._gradient_type_teeth_btn.setChecked(True)
        self._gradient_type_teeth_btn.setToolTip("Render the gradient as triangular teeth along the edge")
        self._gradient_type_lines_btn = QPushButton("Lines")
        self._gradient_type_lines_btn.setCheckable(True)
        self._gradient_type_lines_btn.setToolTip(
            "Lines: work-in-progress placeholder — no options yet."
        )
        self._gradient_type_group = QButtonGroup(self._teeth_group)
        self._gradient_type_group.setExclusive(True)
        self._gradient_type_group.addButton(self._gradient_type_teeth_btn, 0)
        self._gradient_type_group.addButton(self._gradient_type_lines_btn, 1)
        self._gradient_type_group.idToggled.connect(
            self._on_gradient_type_changed
        )
        type_row.addWidget(self._gradient_type_teeth_btn)
        type_row.addWidget(self._gradient_type_lines_btn)
        teeth_gl.addLayout(type_row)

        # Container for the Teeth-specific widgets so we can show/hide them
        # as a block when the Type selector flips.
        self._teeth_type_container = QWidget()
        teeth_inner = QVBoxLayout(self._teeth_type_container)
        teeth_inner.setContentsMargins(0, 0, 0, 0)
        teeth_gl.addWidget(self._teeth_type_container)

        # Container for the Lines-specific widgets (hidden unless Lines is selected).
        self._lines_type_container = QWidget()
        lines_inner = QVBoxLayout(self._lines_type_container)
        lines_inner.setContentsMargins(0, 0, 0, 0)

        # Color
        ln_color_row = QHBoxLayout()
        ln_color_row.addWidget(QLabel("Color:"))
        self._lines_color_btn = QPushButton()
        self._lines_color_btn.setFixedSize(40, 25)
        self._lines_color_btn.setToolTip("Click to pick the lines color")
        update_color_btn(self._lines_color_btn, QColor(tool.lines_color))
        self._lines_color_btn.clicked.connect(self._on_lines_color_pick)
        ln_color_row.addWidget(self._lines_color_btn)
        ln_color_row.addStretch()
        lines_inner.addLayout(ln_color_row)

        # Palette picker — mirrors the main Hexside colour section
        ln_pal_sep = QFrame()
        ln_pal_sep.setFrameShape(QFrame.Shape.HLine)
        ln_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        lines_inner.addWidget(ln_pal_sep)
        self._lines_palette_combo = QComboBox()
        self._lines_palette_combo.setToolTip("Choose a color palette for the lines")
        lines_inner.addLayout(make_palette_row(self._lines_palette_combo, self.dock))
        self._lines_color_grid_widget = QWidget()
        self._lines_color_grid_layout = QGridLayout(self._lines_color_grid_widget)
        self._lines_color_grid_layout.setSpacing(3)
        self._lines_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        lines_inner.addWidget(self._lines_color_grid_widget)
        self._lines_palette_color_buttons: list[QPushButton] = []
        self._lines_current_palette = None
        self._lines_selected_palette_idx = -1

        # Count: slider + spin (1..40)
        ln_count_row = QHBoxLayout()
        ln_count_row.addWidget(QLabel("Count:"))
        self._lines_count_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_count_slider.setRange(1, 40)
        self._lines_count_slider.setValue(int(tool.lines_count))
        self._lines_count_slider.setToolTip("Number of lines drawn across the hex edge (1 – 40)")
        self._lines_count_slider.valueChanged.connect(self._on_lines_count_slider)
        ln_count_row.addWidget(self._lines_count_slider, stretch=1)
        self._lines_count_spin = QSpinBox()
        self._lines_count_spin.setRange(1, 40)
        self._lines_count_spin.setValue(int(tool.lines_count))
        self._lines_count_spin.setFixedWidth(60)
        self._lines_count_spin.setToolTip("Number of lines drawn across the hex edge (1 – 40)")
        self._lines_count_spin.valueChanged.connect(self._on_lines_count_spin)
        ln_count_row.addWidget(self._lines_count_spin)
        lines_inner.addLayout(ln_count_row)

        # Length (mm): slider + spin
        ln_len_row = QHBoxLayout()
        ln_len_row.addWidget(QLabel("Length:"))
        self._lines_length_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_length_slider.setRange(2, 80)  # 1.0..40.0 mm, step 0.5
        self._lines_length_slider.setValue(int(tool.lines_length * 2))
        self._lines_length_slider.setToolTip("Length of each line perpendicular to the edge in mm (1.0 – 40.0)")
        self._lines_length_slider.valueChanged.connect(self._on_lines_length_slider)
        ln_len_row.addWidget(self._lines_length_slider, stretch=1)
        self._lines_length_spin = QDoubleSpinBox()
        self._lines_length_spin.setRange(1.0, 40.0)
        self._lines_length_spin.setSingleStep(0.5)
        self._lines_length_spin.setValue(tool.lines_length)
        self._lines_length_spin.setFixedWidth(65)
        self._lines_length_spin.setToolTip("Length of each line perpendicular to the edge in mm (1.0 – 40.0)")
        self._lines_length_spin.valueChanged.connect(self._on_lines_length_spin)
        ln_len_row.addWidget(self._lines_length_spin)
        lines_inner.addLayout(ln_len_row)

        # Width (mm): slider + spin
        ln_w_row = QHBoxLayout()
        ln_w_row.addWidget(QLabel("Width:"))
        self._lines_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_width_slider.setRange(1, 40)  # 0.1..4.0 mm, step 0.1
        self._lines_width_slider.setValue(int(round(tool.lines_width * 10)))
        self._lines_width_slider.setToolTip("Stroke width of each line in mm (0.1 – 4.0)")
        self._lines_width_slider.valueChanged.connect(self._on_lines_width_slider)
        ln_w_row.addWidget(self._lines_width_slider, stretch=1)
        self._lines_width_spin = QDoubleSpinBox()
        self._lines_width_spin.setRange(0.1, 4.0)
        self._lines_width_spin.setSingleStep(0.1)
        self._lines_width_spin.setDecimals(1)
        self._lines_width_spin.setValue(tool.lines_width)
        self._lines_width_spin.setFixedWidth(65)
        self._lines_width_spin.setToolTip("Stroke width of each line in mm (0.1 – 4.0)")
        self._lines_width_spin.valueChanged.connect(self._on_lines_width_spin)
        ln_w_row.addWidget(self._lines_width_spin)
        lines_inner.addLayout(ln_w_row)

        # Curve: slider (−100..100 → −1.0..+1.0)
        ln_curve_row = QHBoxLayout()
        ln_curve_row.addWidget(QLabel("Curve:"))
        self._lines_curve_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_curve_slider.setRange(-100, 100)
        self._lines_curve_slider.setValue(int(round(tool.lines_curve * 100)))
        self._lines_curve_slider.setToolTip("Curve each line: negative = curve left, positive = curve right (−1.0 – +1.0)")
        self._lines_curve_slider.valueChanged.connect(self._on_lines_curve_slider)
        ln_curve_row.addWidget(self._lines_curve_slider, stretch=1)
        self._lines_curve_spin = QDoubleSpinBox()
        self._lines_curve_spin.setRange(-1.0, 1.0)
        self._lines_curve_spin.setSingleStep(0.05)
        self._lines_curve_spin.setDecimals(2)
        self._lines_curve_spin.setValue(tool.lines_curve)
        self._lines_curve_spin.setFixedWidth(65)
        self._lines_curve_spin.setToolTip("Curve each line: negative = curve left, positive = curve right (−1.0 – +1.0)")
        self._lines_curve_spin.valueChanged.connect(self._on_lines_curve_spin)
        ln_curve_row.addWidget(self._lines_curve_spin)
        lines_inner.addLayout(ln_curve_row)

        # Bend: slider 0..100 → 0.0..1.0. Middle line shifts inward most,
        # outer lines barely move — like a fan bulging into the hex.
        ln_bend_row = QHBoxLayout()
        ln_bend_row.addWidget(QLabel("Bend:"))
        self._lines_bend_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_bend_slider.setRange(0, 100)
        self._lines_bend_slider.setValue(int(round(tool.lines_bend * 100)))
        self._lines_bend_slider.setToolTip("Fan-bend: middle lines bow inward more than outer lines (0.0 – 1.0)")
        self._lines_bend_slider.valueChanged.connect(self._on_lines_bend_slider)
        ln_bend_row.addWidget(self._lines_bend_slider, stretch=1)
        self._lines_bend_spin = QDoubleSpinBox()
        self._lines_bend_spin.setRange(0.0, 1.0)
        self._lines_bend_spin.setSingleStep(0.05)
        self._lines_bend_spin.setDecimals(2)
        self._lines_bend_spin.setValue(tool.lines_bend)
        self._lines_bend_spin.setFixedWidth(65)
        self._lines_bend_spin.setToolTip("Fan-bend: middle lines bow inward more than outer lines (0.0 – 1.0)")
        self._lines_bend_spin.valueChanged.connect(self._on_lines_bend_spin)
        ln_bend_row.addWidget(self._lines_bend_spin)
        lines_inner.addLayout(ln_bend_row)

        # Opacity: slider + spin (0..100 %)
        ln_op_row = QHBoxLayout()
        ln_op_row.addWidget(QLabel("Opacity:"))
        self._lines_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._lines_opacity_slider.setRange(0, 100)
        self._lines_opacity_slider.setValue(round(tool.lines_opacity * 100))
        self._lines_opacity_slider.setToolTip("Opacity of the lines (0 – 100%)")
        self._lines_opacity_slider.valueChanged.connect(self._on_lines_opacity_slider)
        ln_op_row.addWidget(self._lines_opacity_slider, stretch=1)
        self._lines_opacity_spin = QSpinBox()
        self._lines_opacity_spin.setRange(0, 100)
        self._lines_opacity_spin.setSuffix(" %")
        self._lines_opacity_spin.setValue(round(tool.lines_opacity * 100))
        self._lines_opacity_spin.setFixedWidth(65)
        self._lines_opacity_spin.setToolTip("Opacity of the lines (0 – 100%)")
        self._lines_opacity_spin.valueChanged.connect(self._on_lines_opacity_spin)
        ln_op_row.addWidget(self._lines_opacity_spin)
        lines_inner.addLayout(ln_op_row)

        self._lines_type_container.setVisible(False)
        teeth_gl.addWidget(self._lines_type_container)

        # Color
        teeth_color_row = QHBoxLayout()
        teeth_color_row.addWidget(QLabel("Color:"))
        self._teeth_color_btn = QPushButton()
        self._teeth_color_btn.setFixedSize(40, 25)
        self._teeth_color_btn.setToolTip("Click to pick the teeth color")
        update_color_btn(self._teeth_color_btn, QColor(tool.teeth_color))
        self._teeth_color_btn.clicked.connect(self._on_teeth_color_pick)
        teeth_color_row.addWidget(self._teeth_color_btn)
        teeth_color_row.addStretch()
        teeth_inner.addLayout(teeth_color_row)

        # Palette picker for Teeth colour (same pattern as main Hexside colour)
        teeth_pal_sep = QFrame()
        teeth_pal_sep.setFrameShape(QFrame.Shape.HLine)
        teeth_pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        teeth_inner.addWidget(teeth_pal_sep)
        self._teeth_palette_combo = QComboBox()
        self._teeth_palette_combo.setToolTip("Choose a color palette for the teeth")
        teeth_inner.addLayout(make_palette_row(self._teeth_palette_combo, self.dock))
        self._teeth_color_grid_widget = QWidget()
        self._teeth_color_grid_layout = QGridLayout(self._teeth_color_grid_widget)
        self._teeth_color_grid_layout.setSpacing(3)
        self._teeth_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        teeth_inner.addWidget(self._teeth_color_grid_widget)
        self._teeth_palette_color_buttons: list[QPushButton] = []
        self._teeth_current_palette = None
        self._teeth_selected_palette_idx = -1

        # Count: slider + spin (integer 3..6)
        count_row = QHBoxLayout()
        count_row.addWidget(QLabel("Count:"))
        self._teeth_count_slider = QSlider(Qt.Orientation.Horizontal)
        self._teeth_count_slider.setRange(3, 6)
        self._teeth_count_slider.setValue(int(tool.teeth_count))
        self._teeth_count_slider.setToolTip("Number of triangular teeth along the edge (3 – 6)")
        self._teeth_count_slider.valueChanged.connect(self._on_teeth_count_slider)
        count_row.addWidget(self._teeth_count_slider, stretch=1)
        self._teeth_count_spin = QSpinBox()
        self._teeth_count_spin.setRange(3, 6)
        self._teeth_count_spin.setValue(int(tool.teeth_count))
        self._teeth_count_spin.setFixedWidth(65)
        self._teeth_count_spin.setToolTip("Number of triangular teeth along the edge (3 – 6)")
        self._teeth_count_spin.valueChanged.connect(self._on_teeth_count_changed)
        count_row.addWidget(self._teeth_count_spin)
        teeth_inner.addLayout(count_row)

        # Size: slider + spin (1.0 - 40.0, step 0.5)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Size:"))
        self._teeth_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._teeth_size_slider.setRange(2, 80)  # 1.0-40.0 in 0.5 steps
        self._teeth_size_slider.setValue(int(tool.teeth_size * 2))
        self._teeth_size_slider.setToolTip("Base width of each tooth in mm (1.0 – 40.0)")
        self._teeth_size_slider.valueChanged.connect(self._on_teeth_size_slider)
        size_row.addWidget(self._teeth_size_slider, stretch=1)
        self._teeth_size_spin = QDoubleSpinBox()
        self._teeth_size_spin.setRange(1.0, 40.0)
        self._teeth_size_spin.setSingleStep(0.5)
        self._teeth_size_spin.setValue(tool.teeth_size)
        self._teeth_size_spin.setFixedWidth(65)
        self._teeth_size_spin.setToolTip("Base width of each tooth in mm (1.0 – 40.0)")
        self._teeth_size_spin.valueChanged.connect(self._on_teeth_size_spin)
        size_row.addWidget(self._teeth_size_spin)
        teeth_inner.addLayout(size_row)

        # Length: tip extension (0 = auto / equilateral, else explicit height)
        len_row = QHBoxLayout()
        len_row.addWidget(QLabel("Length:"))
        self._teeth_length_slider = QSlider(Qt.Orientation.Horizontal)
        self._teeth_length_slider.setRange(0, 80)   # 0.0..40.0, step 0.5
        self._teeth_length_slider.setValue(int(round(tool.teeth_length * 2)))
        self._teeth_length_slider.setToolTip(
            "Triangle tip extension perpendicular to the edge. "
            "0 = auto (equilateral: size × √3/2)."
        )
        self._teeth_length_slider.valueChanged.connect(self._on_teeth_length_slider)
        len_row.addWidget(self._teeth_length_slider, stretch=1)
        self._teeth_length_spin = QDoubleSpinBox()
        self._teeth_length_spin.setRange(0.0, 40.0)
        self._teeth_length_spin.setSingleStep(0.5)
        self._teeth_length_spin.setDecimals(1)
        self._teeth_length_spin.setValue(tool.teeth_length)
        self._teeth_length_spin.setFixedWidth(65)
        self._teeth_length_spin.setToolTip(
            "Triangle tip extension perpendicular to the edge. "
            "0 = auto (equilateral: size × √3/2)."
        )
        self._teeth_length_spin.valueChanged.connect(self._on_teeth_length_spin)
        len_row.addWidget(self._teeth_length_spin)
        teeth_inner.addLayout(len_row)

        # Opacity: slider + spin (0-100 %)
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Opacity:"))
        self._teeth_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._teeth_opacity_slider.setRange(0, 100)
        self._teeth_opacity_slider.setValue(round(tool.teeth_opacity * 100))
        self._teeth_opacity_slider.setToolTip("Opacity of the teeth (0 – 100%)")
        self._teeth_opacity_slider.valueChanged.connect(self._on_teeth_opacity_slider)
        opacity_row.addWidget(self._teeth_opacity_slider, stretch=1)
        self._teeth_opacity_spin = QSpinBox()
        self._teeth_opacity_spin.setRange(0, 100)
        self._teeth_opacity_spin.setSuffix(" %")
        self._teeth_opacity_spin.setValue(round(tool.teeth_opacity * 100))
        self._teeth_opacity_spin.setFixedWidth(65)
        self._teeth_opacity_spin.setToolTip("Opacity of the teeth (0 – 100%)")
        self._teeth_opacity_spin.valueChanged.connect(self._on_teeth_opacity_spin)
        opacity_row.addWidget(self._teeth_opacity_spin)
        teeth_inner.addLayout(opacity_row)

        self._teeth_group.setVisible(tool.mode == "teeth")
        layout.addWidget(self._teeth_group)

        # Initialize main palette
        ensure_default_palette()
        self._hs_refresh_palette_combo()
        self._hs_palette_combo.currentTextChanged.connect(self._hs_on_palette_changed)
        idx = self._hs_palette_combo.findText("Default")
        if idx >= 0:
            self._hs_palette_combo.setCurrentIndex(idx)
        else:
            self._hs_on_palette_changed(self._hs_palette_combo.currentText())

        # Initialize outline palette
        self._hs_ol_refresh_palette_combo()
        self._hs_ol_palette_combo.currentTextChanged.connect(self._hs_ol_on_palette_changed)
        idx = self._hs_ol_palette_combo.findText("Default")
        if idx >= 0:
            self._hs_ol_palette_combo.setCurrentIndex(idx)
        else:
            self._hs_ol_on_palette_changed(self._hs_ol_palette_combo.currentText())

        # Initialize Teeth + Lines palettes (Gradient mode)
        self._refresh_teeth_palette_combo()
        self._teeth_palette_combo.currentTextChanged.connect(
            self._on_teeth_palette_changed
        )
        idx = self._teeth_palette_combo.findText("Default")
        if idx >= 0:
            self._teeth_palette_combo.setCurrentIndex(idx)
        else:
            self._on_teeth_palette_changed(self._teeth_palette_combo.currentText())

        self._refresh_lines_palette_combo()
        self._lines_palette_combo.currentTextChanged.connect(
            self._on_lines_palette_changed
        )
        idx = self._lines_palette_combo.findText("Default")
        if idx >= 0:
            self._lines_palette_combo.setCurrentIndex(idx)
        else:
            self._on_lines_palette_changed(self._lines_palette_combo.currentText())

        # Initialize texture browsers
        self._hst_refresh_filter_combos()
        self._hst_rebuild_browser()
        self._refresh_ol_texture_browser()

        # ===== Shadow group =====
        layer = self._get_layer()
        self._shadow_group = QGroupBox("Shadow")
        shadow_group = self._shadow_group
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._shadow_cb.setToolTip("Add a drop or inner shadow to the hexside layer")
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

        # ===== Bevel & Emboss group (includes Structure sub-section) =====
        self._bevel_group = QGroupBox("Bevel && Emboss")
        bevel_group = self._bevel_group
        bevel_gl = QVBoxLayout(bevel_group)
        bevel_gl.setContentsMargins(6, 4, 6, 4)
        bevel_gl.setSpacing(4)

        # Enable checkbox at the top; Angle lives inside _bevel_container so
        # its enabled state follows the checkbox (per user request).
        self._bevel_cb = QCheckBox("Enable Bevel")
        self._bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._bevel_cb.setToolTip("Add a bevel & emboss lighting effect to the hexside layer")
        self._bevel_cb.toggled.connect(self._on_bevel_toggled)
        bevel_gl.addWidget(self._bevel_cb)

        self._bevel_container = QWidget()
        bc_layout = QVBoxLayout(self._bevel_container)
        bc_layout.setContentsMargins(0, 0, 0, 0)

        # Angle (gated by the Bevel checkbox; also used by Structure emboss
        # lighting — enable Bevel briefly to change it if you're using
        # Structure alone).
        ba_row = QHBoxLayout()
        ba_row.addWidget(QLabel("Angle:"))
        self._bevel_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_angle_slider.setRange(0, 360)
        self._bevel_angle_slider.setValue(int(layer.bevel_angle if layer else 120))
        self._bevel_angle_slider.setToolTip("Light source angle for the bevel effect (0° – 360°)")
        self._bevel_angle_slider.valueChanged.connect(self._on_bevel_angle_slider)
        ba_row.addWidget(self._bevel_angle_slider, 1)
        self._bevel_angle_spin = QSpinBox()
        self._bevel_angle_spin.setRange(0, 360)
        self._bevel_angle_spin.setSuffix("°")
        self._bevel_angle_spin.setFixedWidth(60)
        self._bevel_angle_spin.setValue(int(layer.bevel_angle if layer else 120))
        self._bevel_angle_spin.setToolTip("Light source angle for the bevel effect (0° – 360°)")
        self._bevel_angle_spin.valueChanged.connect(self._on_bevel_angle_spin)
        ba_row.addWidget(self._bevel_angle_spin)
        bc_layout.addLayout(ba_row)

        bt_row = QHBoxLayout()
        bt_row.addWidget(QLabel("Type:"))
        self._bevel_type_combo = QComboBox()
        self._bevel_type_combo.addItems(["Inner", "Outer"])
        self._bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner"
        )
        self._bevel_type_combo.setToolTip("Inner bevel: highlight inside edges; Outer bevel: highlight outside edges")
        self._bevel_type_combo.currentTextChanged.connect(self._on_bevel_type)
        bt_row.addWidget(self._bevel_type_combo, 1)
        bc_layout.addLayout(bt_row)

        bs_row = QHBoxLayout()
        bs_row.addWidget(QLabel("Size:"))
        self._bevel_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_size_slider.setRange(1, 100)
        self._bevel_size_slider.setValue(int((layer.bevel_size if layer else 3.0) * 2))
        self._bevel_size_slider.setToolTip("Width of the bevel ramp in mm (0.5 – 50.0)")
        self._bevel_size_slider.valueChanged.connect(self._on_bevel_size_slider)
        bs_row.addWidget(self._bevel_size_slider, 1)
        self._bevel_size_spin = QDoubleSpinBox()
        self._bevel_size_spin.setRange(0.5, 50.0)
        self._bevel_size_spin.setSingleStep(0.5)
        self._bevel_size_spin.setDecimals(1)
        self._bevel_size_spin.setFixedWidth(60)
        self._bevel_size_spin.setValue(layer.bevel_size if layer else 3.0)
        self._bevel_size_spin.setToolTip("Width of the bevel ramp in mm (0.5 – 50.0)")
        self._bevel_size_spin.valueChanged.connect(self._on_bevel_size_spin)
        bs_row.addWidget(self._bevel_size_spin)
        bc_layout.addLayout(bs_row)

        bd_row = QHBoxLayout()
        bd_row.addWidget(QLabel("Depth:"))
        self._bevel_depth_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_depth_slider.setRange(0, 100)
        self._bevel_depth_slider.setValue(int((layer.bevel_depth if layer else 0.5) * 100))
        self._bevel_depth_slider.setToolTip("Strength of the bevel highlight/shadow (0.0 – 1.0)")
        self._bevel_depth_slider.valueChanged.connect(self._on_bevel_depth_slider)
        bd_row.addWidget(self._bevel_depth_slider, 1)
        self._bevel_depth_spin = QDoubleSpinBox()
        self._bevel_depth_spin.setRange(0.0, 1.0)
        self._bevel_depth_spin.setSingleStep(0.05)
        self._bevel_depth_spin.setDecimals(2)
        self._bevel_depth_spin.setFixedWidth(60)
        self._bevel_depth_spin.setValue(layer.bevel_depth if layer else 0.5)
        self._bevel_depth_spin.setToolTip("Strength of the bevel highlight/shadow (0.0 – 1.0)")
        self._bevel_depth_spin.valueChanged.connect(self._on_bevel_depth_spin)
        bd_row.addWidget(self._bevel_depth_spin)
        bc_layout.addLayout(bd_row)

        bh_row = QHBoxLayout()
        bh_row.addWidget(QLabel("Highlight:"))
        self._bevel_hl_color_btn = QPushButton()
        self._bevel_hl_color_btn.setFixedSize(40, 25)
        self._bevel_hl_color_btn.setToolTip("Click to pick the bevel highlight color")
        update_color_btn(self._bevel_hl_color_btn, QColor(
            layer.bevel_highlight_color if layer else "#ffffff"))
        self._bevel_hl_color_btn.clicked.connect(self._on_bevel_hl_color)
        bh_row.addWidget(self._bevel_hl_color_btn)
        self._bevel_hl_opacity_spin = QSpinBox()
        self._bevel_hl_opacity_spin.setRange(0, 100)
        self._bevel_hl_opacity_spin.setSuffix("%")
        self._bevel_hl_opacity_spin.setFixedWidth(65)
        self._bevel_hl_opacity_spin.setValue(
            int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._bevel_hl_opacity_spin.setToolTip("Opacity of the bevel highlight (0 – 100%)")
        self._bevel_hl_opacity_spin.valueChanged.connect(self._on_bevel_hl_opacity)
        bh_row.addWidget(self._bevel_hl_opacity_spin)
        bh_row.addStretch()
        bc_layout.addLayout(bh_row)

        bsh_row = QHBoxLayout()
        bsh_row.addWidget(QLabel("Shadow:"))
        self._bevel_sh_color_btn = QPushButton()
        self._bevel_sh_color_btn.setFixedSize(40, 25)
        self._bevel_sh_color_btn.setToolTip("Click to pick the bevel shadow color")
        update_color_btn(self._bevel_sh_color_btn, QColor(
            layer.bevel_shadow_color if layer else "#000000"))
        self._bevel_sh_color_btn.clicked.connect(self._on_bevel_sh_color)
        bsh_row.addWidget(self._bevel_sh_color_btn)
        self._bevel_sh_opacity_spin = QSpinBox()
        self._bevel_sh_opacity_spin.setRange(0, 100)
        self._bevel_sh_opacity_spin.setSuffix("%")
        self._bevel_sh_opacity_spin.setFixedWidth(65)
        self._bevel_sh_opacity_spin.setValue(
            int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._bevel_sh_opacity_spin.setToolTip("Opacity of the bevel shadow (0 – 100%)")
        self._bevel_sh_opacity_spin.valueChanged.connect(self._on_bevel_sh_opacity)
        bsh_row.addWidget(self._bevel_sh_opacity_spin)
        bsh_row.addStretch()
        bc_layout.addLayout(bsh_row)

        bevel_gl.addWidget(self._bevel_container)
        self._bevel_container.setEnabled(layer.bevel_enabled if layer else False)

        # --- Structure sub-section ---
        self._struct_cb = QCheckBox("Enable Structure")
        self._struct_cb.setChecked(layer.structure_enabled if layer else False)
        self._struct_cb.setToolTip("Add an embossed texture structure to the hexside layer")
        self._struct_cb.toggled.connect(self._on_struct_toggled)
        bevel_gl.addWidget(self._struct_cb)

        self._struct_container = QWidget()
        stc_layout = QVBoxLayout(self._struct_container)
        stc_layout.setContentsMargins(0, 0, 0, 0)

        stx_row = QHBoxLayout()
        stx_row.addWidget(QLabel("Texture:"))
        self._struct_tex_combo = QComboBox()
        self._struct_tex_combo.setMinimumWidth(100)
        self._struct_tex_combo.setToolTip("Choose the texture used as a bump map for the structure effect")
        self._refresh_struct_tex_combo(layer)
        self._struct_tex_combo.currentIndexChanged.connect(self._on_struct_tex_changed)
        stx_row.addWidget(self._struct_tex_combo, 1)
        stc_layout.addLayout(stx_row)

        sts_row = QHBoxLayout()
        sts_row.addWidget(QLabel("Scale:"))
        self._struct_scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._struct_scale_slider.setRange(10, 1000)
        self._struct_scale_slider.setValue(int((layer.structure_scale if layer else 1.0) * 100))
        self._struct_scale_slider.setToolTip("Scale of the structure texture tiling (0.1 – 10.0)")
        self._struct_scale_slider.valueChanged.connect(self._on_struct_scale_slider)
        sts_row.addWidget(self._struct_scale_slider, 1)
        self._struct_scale_spin = QDoubleSpinBox()
        self._struct_scale_spin.setRange(0.1, 10.0)
        self._struct_scale_spin.setSingleStep(0.1)
        self._struct_scale_spin.setDecimals(2)
        self._struct_scale_spin.setFixedWidth(60)
        self._struct_scale_spin.setValue(layer.structure_scale if layer else 1.0)
        self._struct_scale_spin.setToolTip("Scale of the structure texture tiling (0.1 – 10.0)")
        self._struct_scale_spin.valueChanged.connect(self._on_struct_scale_spin)
        sts_row.addWidget(self._struct_scale_spin)
        stc_layout.addLayout(sts_row)

        std_row = QHBoxLayout()
        std_row.addWidget(QLabel("Depth:"))
        self._struct_depth_slider = QSlider(Qt.Orientation.Horizontal)
        self._struct_depth_slider.setRange(0, 100)
        self._struct_depth_slider.setValue(int(layer.structure_depth if layer else 50))
        self._struct_depth_slider.setToolTip("Strength of the emboss bump effect (0 – 100)")
        self._struct_depth_slider.valueChanged.connect(self._on_struct_depth_slider)
        std_row.addWidget(self._struct_depth_slider, 1)
        self._struct_depth_spin = QSpinBox()
        self._struct_depth_spin.setRange(0, 100)
        self._struct_depth_spin.setFixedWidth(60)
        self._struct_depth_spin.setValue(int(layer.structure_depth if layer else 50))
        self._struct_depth_spin.setToolTip("Strength of the emboss bump effect (0 – 100)")
        self._struct_depth_spin.valueChanged.connect(self._on_struct_depth_spin)
        std_row.addWidget(self._struct_depth_spin)
        stc_layout.addLayout(std_row)

        self._struct_invert_cb = QCheckBox("Invert")
        self._struct_invert_cb.setChecked(
            layer.structure_invert if layer else False)
        self._struct_invert_cb.setToolTip("Invert the bump map so valleys become ridges and vice versa")
        self._struct_invert_cb.toggled.connect(self._on_struct_invert)
        stc_layout.addWidget(self._struct_invert_cb)

        bevel_gl.addWidget(self._struct_container)
        self._struct_container.setEnabled(layer.structure_enabled if layer else False)
        layout.addWidget(bevel_group)

        # ===== Map Frame group =====
        # One-shot action: place a hexside on every outer map boundary
        # edge using the CURRENT tool settings.  Existing hexsides on
        # outer-boundary edges are replaced.  Single undoable step.
        self._map_frame_group = QGroupBox("Map Frame")
        map_frame_gl = QVBoxLayout(self._map_frame_group)
        map_frame_gl.setContentsMargins(6, 4, 6, 4)
        map_frame_gl.setSpacing(4)

        self._hs_frame_btn = QPushButton("Create Map Frame")
        self._hs_frame_btn.setToolTip(
            "Place a hexside on every outer boundary edge of the map using "
            "the current tool settings (color, width, outline, texture, …).\n"
            "Existing hexsides on outer-boundary edges are deleted and "
            "replaced with the current settings.\n"
            "The whole operation is a single undoable step."
        )
        self._hs_frame_btn.clicked.connect(self._on_create_map_frame)
        map_frame_gl.addWidget(self._hs_frame_btn)
        layout.addWidget(self._map_frame_group)

        # Set initial visibility based on mode
        init_mode_id = {
            "place": 0, "falloff": 1, "teeth": 2, "select": 3,
        }.get(tool.mode, 0)
        self._update_mode_visibility(init_mode_id)

        # Keep Mode buttons in sync when tool toggles mode via V key
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._hexside_tool:
            return
        btn_id = {
            "place": 0, "falloff": 1, "teeth": 2, "select": 3,
        }.get(self._hexside_tool.mode, 0)
        self._hs_mode_group.blockSignals(True)
        btn = self._hs_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._hs_mode_group.blockSignals(False)
        self._update_mode_visibility(btn_id)
        self.dock._tool_manager.notify_cursor_changed()

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: ensure the Paint-Mode buttons + Color/Texture
        group visibility always match the current tool state."""
        if not self._hexside_tool or not hasattr(self, "_hs_paint_mode_group"):
            return
        tool = self._hexside_tool
        # Main Paint Mode
        is_tex = getattr(tool, "paint_mode", "color") == "texture"
        self._hs_paint_mode_group.blockSignals(True)
        b = self._hs_paint_mode_group.button(1 if is_tex else 0)
        if b:
            b.setChecked(True)
        self._hs_paint_mode_group.blockSignals(False)
        self._hs_color_group.setVisible(not is_tex)
        self._hs_texture_group.setVisible(is_tex)
        # Outline Paint Mode
        if hasattr(self, "_hs_ol_paint_mode_group"):
            is_ol_tex = bool(getattr(tool, "outline_texture_id", ""))
            self._hs_ol_paint_mode_group.blockSignals(True)
            ob = self._hs_ol_paint_mode_group.button(1 if is_ol_tex else 0)
            if ob:
                ob.setChecked(True)
            self._hs_ol_paint_mode_group.blockSignals(False)
            if hasattr(self, "_hs_ol_color_section"):
                self._hs_ol_color_section.setVisible(not is_ol_tex)
            if hasattr(self, "_hs_ol_texture_section"):
                self._hs_ol_texture_section.setVisible(is_ol_tex)

    def close_sidebar(self) -> None:
        """Hide all hexside sidebars and uncheck their expand buttons."""
        if self._hst_texture_sidebar:
            self._hst_texture_sidebar.hide()
        try:
            if hasattr(self, "_hst_expand_btn"):
                self._hst_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._hsp_preset_sidebar:
            self._hsp_preset_sidebar.hide()
        try:
            if hasattr(self, "_hsp_expand_btn"):
                self._hsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._hs_ol_texture_sidebar:
            self._hs_ol_texture_sidebar.hide()
        try:
            if hasattr(self, "_hs_ol_tex_expand_btn"):
                self._hs_ol_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_hs_mode_changed(self, button_id: int, checked: bool) -> None:
        if checked and hasattr(self, "_hexside_tool"):
            mode_map = {0: "place", 1: "falloff", 2: "teeth", 3: "select"}
            self._hexside_tool.mode = mode_map.get(button_id, "place")
            self._hexside_tool._selected = None
            self._hexside_tool._interaction = None
            self._hexside_tool._notify_selection()
            self._update_mode_visibility(button_id)
            self.dock._tool_manager.notify_cursor_changed()
            # Mode switch may leave Paint-Mode sub-buttons / widgets in a
            # stale state — force a full resync from tool state.
            try:
                self.sync_paint_mode_ui()
            except Exception:
                pass

    def _on_create_map_frame(self) -> None:
        """Place a hexside on every outer boundary edge of the map using
        the current tool settings.  Delegates to the tool's
        ``create_map_frame()`` helper (single undoable CompoundCommand).
        """
        if not self._hexside_tool:
            return
        self._hexside_tool.create_map_frame()

    def _update_mode_visibility(self, button_id: int) -> None:
        """Show/hide UI groups based on mode: 0=place, 1=falloff, 2=teeth, 3=select."""
        is_falloff = button_id == 1
        is_teeth = button_id == 2
        is_place_or_select = button_id in (0, 3)
        # Place/Select groups
        for attr in (
            "_preset_group", "_main_group", "_outline_group",
            "_random_group", "_options_group", "_shadow_group", "_bevel_group",
            "_map_frame_group",
        ):
            w = getattr(self, attr, None)
            if w is not None:
                w.setVisible(is_place_or_select)
        # Falloff group
        if hasattr(self, "_fo_group"):
            self._fo_group.setVisible(is_falloff)
        # Teeth group
        if hasattr(self, "_teeth_group"):
            self._teeth_group.setVisible(is_teeth)

    # --- Selection sync ---

    def _on_selection_changed(self, obj) -> None:
        """Called when the selected hexside object changes."""
        if obj:
            self._sync_widgets_from_object(obj)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh called by the dock on tool-reactivation and
        layer-change.  If a hexside is currently selected, sync every
        widget from that object; otherwise leave tool-default values in
        place.  Paint-mode consistency is handled separately via
        ``sync_paint_mode_ui`` (also called by the dock)."""
        tool = self._hexside_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        """Sync all hexside widgets from a selected HexsideObject."""
        tool = self._hexside_tool
        if tool is None:
            return

        # Safety-net: copy every dataclass field from obj → tool.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(obj, tool)

        # Determine paint mode from texture_id
        paint_mode = "texture" if obj.texture_id else "color"

        # Update tool properties
        tool.color = obj.color
        tool.width = obj.width
        tool.cap = getattr(obj, "cap", "round")
        tool.outline = obj.outline
        tool.outline_color = obj.outline_color
        tool.outline_width = obj.outline_width
        tool.outline_texture_id = obj.outline_texture_id
        tool.outline_texture_zoom = obj.outline_texture_zoom
        tool.outline_texture_rotation = obj.outline_texture_rotation
        tool.shift = obj.shift
        tool.random = obj.random
        tool.random_amplitude = obj.random_amplitude
        tool.random_distance = obj.random_distance
        tool.random_jitter = obj.random_jitter
        tool.random_endpoint = obj.random_endpoint
        tool.random_offset = obj.random_offset
        tool.taper = obj.taper
        tool.taper_length = obj.taper_length
        tool.paint_mode = paint_mode
        if obj.texture_id:
            tool.current_texture_id = obj.texture_id
            tool.texture_zoom = obj.texture_zoom
            tool.texture_rotation = obj.texture_rotation
        tool.opacity = obj.opacity
        tool.outline_opacity = obj.outline_opacity

        # Color
        update_color_btn(self._hs_color_btn, QColor(obj.color))

        # Width
        self._hs_width_slider.blockSignals(True)
        self._hs_width_slider.setValue(int(obj.width * 2))
        self._hs_width_slider.blockSignals(False)
        self._hs_width_spin.blockSignals(True)
        self._hs_width_spin.setValue(obj.width)
        self._hs_width_spin.blockSignals(False)

        # Cap
        if hasattr(self, "_hs_cap_combo"):
            self._hs_cap_combo.blockSignals(True)
            idx_cap = self._hs_cap_combo.findData(
                getattr(obj, "cap", "round"),
            )
            if idx_cap >= 0:
                self._hs_cap_combo.setCurrentIndex(idx_cap)
            self._hs_cap_combo.blockSignals(False)

        # Opacity
        self._hs_opacity_slider.blockSignals(True)
        self._hs_opacity_slider.setValue(round(obj.opacity * 100))
        self._hs_opacity_slider.blockSignals(False)
        self._hs_opacity_spin.blockSignals(True)
        self._hs_opacity_spin.setValue(round(obj.opacity * 100))
        self._hs_opacity_spin.blockSignals(False)

        # Hardness
        if hasattr(self, "_hs_hardness_slider"):
            hv = round(float(getattr(obj, "hardness", 1.0)) * 100)
            self._hs_hardness_slider.blockSignals(True)
            self._hs_hardness_slider.setValue(hv)
            self._hs_hardness_slider.blockSignals(False)
            self._hs_hardness_spin.blockSignals(True)
            self._hs_hardness_spin.setValue(hv)
            self._hs_hardness_spin.blockSignals(False)

        # Outline
        self._hs_outline_cb.blockSignals(True)
        self._hs_outline_cb.setChecked(obj.outline)
        self._hs_outline_cb.blockSignals(False)
        update_color_btn(self._hs_ol_color_btn, QColor(obj.outline_color))
        self._hs_ol_width_slider.blockSignals(True)
        self._hs_ol_width_slider.setValue(int(obj.outline_width * 2))
        self._hs_ol_width_slider.blockSignals(False)
        self._hs_ol_width_spin.blockSignals(True)
        self._hs_ol_width_spin.setValue(obj.outline_width)
        self._hs_ol_width_spin.blockSignals(False)

        # Outline Opacity
        self._hs_ol_opacity_slider.blockSignals(True)
        self._hs_ol_opacity_slider.setValue(round(obj.outline_opacity * 100))
        self._hs_ol_opacity_slider.blockSignals(False)
        self._hs_ol_opacity_spin.blockSignals(True)
        self._hs_ol_opacity_spin.setValue(round(obj.outline_opacity * 100))
        self._hs_ol_opacity_spin.blockSignals(False)

        self._hs_ol_container.setEnabled(obj.outline)

        # Outline Paint Mode (Color | Texture)
        is_ol_texture = bool(obj.outline_texture_id)
        self._hs_ol_paint_mode_group.blockSignals(True)
        ol_pm_btn = self._hs_ol_paint_mode_group.button(1 if is_ol_texture else 0)
        if ol_pm_btn:
            ol_pm_btn.setChecked(True)
        self._hs_ol_paint_mode_group.blockSignals(False)
        self._hs_ol_color_section.setVisible(not is_ol_texture)
        self._hs_ol_texture_section.setVisible(is_ol_texture)
        if is_ol_texture:
            self._hs_ol_tex_zoom_slider.blockSignals(True)
            self._hs_ol_tex_zoom_slider.setValue(int(obj.outline_texture_zoom * 10))
            self._hs_ol_tex_zoom_slider.blockSignals(False)
            self._hs_ol_tex_zoom_spin.blockSignals(True)
            self._hs_ol_tex_zoom_spin.setValue(obj.outline_texture_zoom)
            self._hs_ol_tex_zoom_spin.blockSignals(False)
            self._hs_ol_tex_rotation_slider.blockSignals(True)
            self._hs_ol_tex_rotation_slider.setValue(int(obj.outline_texture_rotation))
            self._hs_ol_tex_rotation_slider.blockSignals(False)
            self._hs_ol_tex_rotation_spin.blockSignals(True)
            self._hs_ol_tex_rotation_spin.setValue(int(obj.outline_texture_rotation))
            self._hs_ol_tex_rotation_spin.blockSignals(False)
            self._sync_hs_ol_tex_rot_buttons(int(obj.outline_texture_rotation))
            # Update outline texture browser selection
            self._selected_ol_browser_texture = None
            for tex in self._hst_texture_catalog.textures:
                if tex.id == obj.outline_texture_id:
                    self._selected_ol_browser_texture = tex
                    break
            self._update_ol_texture_selection()
        else:
            # Clear outline texture selection when in color mode
            self._selected_ol_browser_texture = None
            self._update_ol_texture_selection()

        # Shift
        self._hs_shift_slider.blockSignals(True)
        self._hs_shift_slider.setValue(int(obj.shift * 10))
        self._hs_shift_slider.blockSignals(False)
        self._hs_shift_spin.blockSignals(True)
        self._hs_shift_spin.setValue(obj.shift)
        self._hs_shift_spin.blockSignals(False)

        # Random
        self._hs_random_cb.blockSignals(True)
        self._hs_random_cb.setChecked(obj.random)
        self._hs_random_cb.blockSignals(False)
        self._hs_amp_slider.blockSignals(True)
        self._hs_amp_slider.setValue(int(obj.random_amplitude * 10))
        self._hs_amp_slider.blockSignals(False)
        self._hs_amp_spin.blockSignals(True)
        self._hs_amp_spin.setValue(obj.random_amplitude)
        self._hs_amp_spin.blockSignals(False)
        self._hs_dist_slider.blockSignals(True)
        self._hs_dist_slider.setValue(int(obj.random_distance * 100))
        self._hs_dist_slider.blockSignals(False)
        self._hs_dist_spin.blockSignals(True)
        self._hs_dist_spin.setValue(obj.random_distance)
        self._hs_dist_spin.blockSignals(False)
        self._hs_jitter_slider.blockSignals(True)
        self._hs_jitter_slider.setValue(int(obj.random_jitter * 10))
        self._hs_jitter_slider.blockSignals(False)
        self._hs_jitter_spin.blockSignals(True)
        self._hs_jitter_spin.setValue(obj.random_jitter)
        self._hs_jitter_spin.blockSignals(False)
        self._hs_ep_disp_slider.blockSignals(True)
        self._hs_ep_disp_slider.setValue(int(obj.random_endpoint * 10))
        self._hs_ep_disp_slider.blockSignals(False)
        self._hs_ep_disp_spin.blockSignals(True)
        self._hs_ep_disp_spin.setValue(obj.random_endpoint)
        self._hs_ep_disp_spin.blockSignals(False)
        self._hs_offset_slider.blockSignals(True)
        self._hs_offset_slider.setValue(round(obj.random_offset / 0.5))
        self._hs_offset_slider.blockSignals(False)
        self._hs_offset_spin.blockSignals(True)
        self._hs_offset_spin.setValue(obj.random_offset)
        self._hs_offset_spin.blockSignals(False)
        self._hs_random_container.setEnabled(obj.random)

        # Taper
        self._hs_taper_cb.blockSignals(True)
        self._hs_taper_cb.setChecked(obj.taper)
        self._hs_taper_cb.blockSignals(False)
        self._hs_taper_slider.blockSignals(True)
        self._hs_taper_slider.setValue(int(obj.taper_length * 10))
        self._hs_taper_slider.blockSignals(False)
        self._hs_taper_spin.blockSignals(True)
        self._hs_taper_spin.setValue(obj.taper_length)
        self._hs_taper_spin.blockSignals(False)
        self._hs_taper_container.setEnabled(obj.taper)

        # Falloff
        tool.falloff_width = obj.falloff_width
        tool.falloff_amount = obj.falloff_amount
        tool.falloff_random = obj.falloff_random
        self._fo_width_slider.blockSignals(True)
        self._fo_width_slider.setValue(int(obj.falloff_width * 2))
        self._fo_width_slider.blockSignals(False)
        self._fo_width_spin.blockSignals(True)
        self._fo_width_spin.setValue(obj.falloff_width)
        self._fo_width_spin.blockSignals(False)
        self._fo_amount_slider.blockSignals(True)
        self._fo_amount_slider.setValue(round(obj.falloff_amount * 100))
        self._fo_amount_slider.blockSignals(False)
        self._fo_amount_spin.blockSignals(True)
        self._fo_amount_spin.setValue(round(obj.falloff_amount * 100))
        self._fo_amount_spin.blockSignals(False)
        self._fo_random_slider.blockSignals(True)
        self._fo_random_slider.setValue(int(obj.falloff_random * 10))
        self._fo_random_slider.blockSignals(False)
        self._fo_random_spin.blockSignals(True)
        self._fo_random_spin.setValue(obj.falloff_random)
        self._fo_random_spin.blockSignals(False)

        # Teeth
        tool.teeth_count = obj.teeth_count
        tool.teeth_size = obj.teeth_size
        tool.teeth_color = obj.teeth_color
        tool.teeth_opacity = obj.teeth_opacity
        update_color_btn(self._teeth_color_btn, QColor(obj.teeth_color))
        self._teeth_count_spin.blockSignals(True)
        self._teeth_count_spin.setValue(obj.teeth_count)
        self._teeth_count_spin.blockSignals(False)
        self._teeth_count_slider.blockSignals(True)
        self._teeth_count_slider.setValue(int(obj.teeth_count))
        self._teeth_count_slider.blockSignals(False)
        self._teeth_size_slider.blockSignals(True)
        self._teeth_size_slider.setValue(int(obj.teeth_size * 2))
        self._teeth_size_slider.blockSignals(False)
        self._teeth_size_spin.blockSignals(True)
        self._teeth_size_spin.setValue(obj.teeth_size)
        self._teeth_size_spin.blockSignals(False)
        self._teeth_length_slider.blockSignals(True)
        self._teeth_length_slider.setValue(int(round(obj.teeth_length * 2)))
        self._teeth_length_slider.blockSignals(False)
        self._teeth_length_spin.blockSignals(True)
        self._teeth_length_spin.setValue(obj.teeth_length)
        self._teeth_length_spin.blockSignals(False)
        self._teeth_opacity_slider.blockSignals(True)
        self._teeth_opacity_slider.setValue(round(obj.teeth_opacity * 100))
        self._teeth_opacity_slider.blockSignals(False)
        self._teeth_opacity_spin.blockSignals(True)
        self._teeth_opacity_spin.setValue(round(obj.teeth_opacity * 100))
        self._teeth_opacity_spin.blockSignals(False)

        # Lines (alternate Gradient type) — Select-pickup of a hexside
        # with lines_enabled was previously leaving the entire Lines
        # sub-group stale; add the full sync here so the user sees the
        # picked-up style on every widget.
        if hasattr(self, "_gradient_type_group"):
            self._gradient_type_group.blockSignals(True)
            gt_btn = self._gradient_type_group.button(
                1 if getattr(obj, "lines_enabled", False) else 0,
            )
            if gt_btn is not None:
                gt_btn.setChecked(True)
            self._gradient_type_group.blockSignals(False)
        if hasattr(self, "_lines_type_container"):
            self._lines_type_container.setVisible(
                bool(getattr(obj, "lines_enabled", False)),
            )
        if hasattr(self, "_teeth_type_container"):
            self._teeth_type_container.setVisible(
                not bool(getattr(obj, "lines_enabled", False)),
            )
        if hasattr(self, "_lines_color_btn"):
            try:
                update_color_btn(
                    self._lines_color_btn,
                    QColor(getattr(obj, "lines_color", "#000000")),
                )
            except Exception:
                pass
        for slider_name, spin_name, value in (
            ("_lines_count_slider", "_lines_count_spin",
             int(getattr(obj, "lines_count", 1))),
            ("_lines_length_slider", "_lines_length_spin",
             float(getattr(obj, "lines_length", 1.0))),
            ("_lines_width_slider", "_lines_width_spin",
             float(getattr(obj, "lines_width", 1.0))),
            ("_lines_curve_slider", "_lines_curve_spin",
             float(getattr(obj, "lines_curve", 0.0))),
            ("_lines_bend_slider", "_lines_bend_spin",
             float(getattr(obj, "lines_bend", 0.0))),
            ("_lines_opacity_slider", "_lines_opacity_spin",
             float(getattr(obj, "lines_opacity", 1.0))),
        ):
            sld = getattr(self, slider_name, None)
            spn = getattr(self, spin_name, None)
            if sld is not None:
                sld.blockSignals(True)
                try:
                    # Opacity sliders use 0-100 scale, length/width/curve
                    # use ×2, bend uses signed scale — safest just to
                    # pass the raw numeric value and let the slider clamp.
                    if "opacity" in slider_name:
                        sld.setValue(int(round(float(value) * 100)))
                    elif "count" in slider_name:
                        sld.setValue(int(value))
                    else:
                        sld.setValue(int(round(float(value) * 2)))
                except Exception:
                    pass
                sld.blockSignals(False)
            if spn is not None:
                spn.blockSignals(True)
                try:
                    if "opacity" in spin_name:
                        spn.setValue(int(round(float(value) * 100)))
                    else:
                        spn.setValue(value)
                except Exception:
                    pass
                spn.blockSignals(False)

        # Paint mode
        pm_id = 1 if paint_mode == "texture" else 0
        self._hs_paint_mode_group.blockSignals(True)
        btn = self._hs_paint_mode_group.button(pm_id)
        if btn:
            btn.setChecked(True)
        self._hs_paint_mode_group.blockSignals(False)
        self._hs_color_group.setVisible(paint_mode == "color")
        self._hs_texture_group.setVisible(paint_mode == "texture")

        # Texture controls
        if obj.texture_id:
            self._hst_zoom_slider.blockSignals(True)
            self._hst_zoom_slider.setValue(int(obj.texture_zoom * 10))
            self._hst_zoom_slider.blockSignals(False)
            self._hst_zoom_spin.blockSignals(True)
            self._hst_zoom_spin.setValue(obj.texture_zoom)
            self._hst_zoom_spin.blockSignals(False)
            self._hst_rotation_slider.blockSignals(True)
            self._hst_rotation_slider.setValue(int(obj.texture_rotation))
            self._hst_rotation_slider.blockSignals(False)
            self._hst_rotation_spin.blockSignals(True)
            self._hst_rotation_spin.setValue(int(obj.texture_rotation))
            self._hst_rotation_spin.blockSignals(False)
            self._sync_hst_rot_buttons(int(obj.texture_rotation))
            # Update browser selection
            self._hst_selected_texture = None
            for tex in self._hst_texture_catalog.textures:
                if tex.id == obj.texture_id:
                    self._hst_selected_texture = tex
                    break
            self._hst_update_selection()

    def _apply_to_selected(self, **changes) -> None:
        """Apply property changes to the selected hexside via an undoable command."""
        if (
            self._hexside_tool
            and self._hexside_tool.mode == "select"
            and self._hexside_tool._selected is not None
        ):
            layer = self._hexside_tool._get_active_hexside_layer()
            if layer:
                cmd = EditHexsideCommand(
                    layer, self._hexside_tool._selected, **changes
                )
                self._hexside_tool._command_stack.execute(cmd)

    def _on_hs_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._hexside_tool.color), self.dock, "Pick Hexside Color",
        )
        if color.isValid():
            self._hexside_tool.color = color.name()
            update_color_btn(self._hs_color_btn, color)
            self._apply_to_selected(color=color.name())

    # --- Width slider/spin sync ---

    def _on_hs_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._hexside_tool.width = real_val
        self._hs_width_spin.blockSignals(True)
        self._hs_width_spin.setValue(real_val)
        self._hs_width_spin.blockSignals(False)
        self._apply_to_selected(width=real_val)

    def _on_hs_width_spin(self, value: float) -> None:
        self._hexside_tool.width = value
        self._hs_width_slider.blockSignals(True)
        self._hs_width_slider.setValue(int(value * 2))
        self._hs_width_slider.blockSignals(False)
        self._apply_to_selected(width=value)

    def _on_hs_cap_changed(self, _idx: int) -> None:
        cap = self._hs_cap_combo.currentData() or "round"
        if self._hexside_tool is not None:
            self._hexside_tool.cap = cap
        self._apply_to_selected(cap=cap)

    def _on_hs_ol_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._hexside_tool.outline_width = real_val
        self._hs_ol_width_spin.blockSignals(True)
        self._hs_ol_width_spin.setValue(real_val)
        self._hs_ol_width_spin.blockSignals(False)
        self._apply_to_selected(outline_width=real_val)

    def _on_hs_ol_width_spin(self, value: float) -> None:
        self._hexside_tool.outline_width = value
        self._hs_ol_width_slider.blockSignals(True)
        self._hs_ol_width_slider.setValue(int(value * 2))
        self._hs_ol_width_slider.blockSignals(False)
        self._apply_to_selected(outline_width=value)

    def _on_hs_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.opacity = real_val
        self._hs_opacity_spin.blockSignals(True)
        self._hs_opacity_spin.setValue(value)
        self._hs_opacity_spin.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    def _on_hs_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.opacity = real_val
        self._hs_opacity_slider.blockSignals(True)
        self._hs_opacity_slider.setValue(value)
        self._hs_opacity_slider.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    def _on_hs_hardness_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.hardness = real_val
        self._hs_hardness_spin.blockSignals(True)
        self._hs_hardness_spin.setValue(value)
        self._hs_hardness_spin.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

    def _on_hs_hardness_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.hardness = real_val
        self._hs_hardness_slider.blockSignals(True)
        self._hs_hardness_slider.setValue(value)
        self._hs_hardness_slider.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

    def _on_hs_ol_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.outline_opacity = real_val
        self._hs_ol_opacity_spin.blockSignals(True)
        self._hs_ol_opacity_spin.setValue(value)
        self._hs_ol_opacity_spin.blockSignals(False)
        self._apply_to_selected(outline_opacity=real_val)

    def _on_hs_ol_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.outline_opacity = real_val
        self._hs_ol_opacity_slider.blockSignals(True)
        self._hs_ol_opacity_slider.setValue(value)
        self._hs_ol_opacity_slider.blockSignals(False)
        self._apply_to_selected(outline_opacity=real_val)

    def _on_hs_outline_toggled(self, checked: bool) -> None:
        self._hexside_tool.outline = checked
        self._hs_ol_container.setEnabled(checked)
        if checked:
            # Auto-set outline width only if it hasn't been customized yet
            if self._hexside_tool.outline_width <= 0:
                main_width = self._hexside_tool.width
                self._hexside_tool.outline_width = main_width
                self._hs_ol_width_slider.blockSignals(True)
                self._hs_ol_width_slider.setValue(int(main_width * 2))
                self._hs_ol_width_slider.blockSignals(False)
                self._hs_ol_width_spin.blockSignals(True)
                self._hs_ol_width_spin.setValue(main_width)
                self._hs_ol_width_spin.blockSignals(False)
        if checked:
            # M19: include outline_width in the same command so undo restores both atomically
            self._apply_to_selected(outline=True, outline_width=self._hexside_tool.outline_width)
        else:
            self._apply_to_selected(outline=False)

    def _on_hs_outline_color_pick(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._hexside_tool.outline_color), self.dock, "Pick Outline Color",
        )
        if color.isValid():
            self._hexside_tool.outline_color = color.name()
            update_color_btn(self._hs_ol_color_btn, color)
            self._apply_to_selected(outline_color=color.name())

    def _on_hs_shift_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.shift = real_val
        self._hs_shift_spin.blockSignals(True)
        self._hs_shift_spin.setValue(real_val)
        self._hs_shift_spin.blockSignals(False)
        self._apply_to_selected(shift=real_val)

    def _on_hs_shift_spin(self, value: float) -> None:
        self._hexside_tool.shift = value
        self._hs_shift_slider.blockSignals(True)
        self._hs_shift_slider.setValue(int(value * 10))
        self._hs_shift_slider.blockSignals(False)
        self._apply_to_selected(shift=value)

    # --- Falloff handlers ---

    def _on_fo_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        self._hexside_tool.falloff_width = real_val
        self._fo_width_spin.blockSignals(True)
        self._fo_width_spin.setValue(real_val)
        self._fo_width_spin.blockSignals(False)

    def _on_fo_width_spin(self, value: float) -> None:
        self._hexside_tool.falloff_width = value
        self._fo_width_slider.blockSignals(True)
        self._fo_width_slider.setValue(int(value * 2))
        self._fo_width_slider.blockSignals(False)

    def _on_fo_amount_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.falloff_amount = real_val
        self._fo_amount_spin.blockSignals(True)
        self._fo_amount_spin.setValue(value)
        self._fo_amount_spin.blockSignals(False)

    def _on_fo_amount_spin(self, value: int) -> None:
        self._hexside_tool.falloff_amount = value / 100.0
        self._fo_amount_slider.blockSignals(True)
        self._fo_amount_slider.setValue(value)
        self._fo_amount_slider.blockSignals(False)

    def _on_fo_random_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.falloff_random = real_val
        self._fo_random_spin.blockSignals(True)
        self._fo_random_spin.setValue(real_val)
        self._fo_random_spin.blockSignals(False)

    def _on_fo_random_spin(self, value: float) -> None:
        self._hexside_tool.falloff_random = value
        self._fo_random_slider.blockSignals(True)
        self._fo_random_slider.setValue(int(value * 10))
        self._fo_random_slider.blockSignals(False)

    # --- Gradient Type (Teeth / Lines) handler ---

    def _on_gradient_type_changed(self, button_id: int, checked: bool) -> None:
        """Flip between Teeth (triangular) and Lines (parallel/fanned)."""
        if not checked:
            return
        is_teeth = button_id == 0
        self._teeth_type_container.setVisible(is_teeth)
        self._lines_type_container.setVisible(not is_teeth)
        self._hexside_tool.gradient_type = "teeth" if is_teeth else "lines"

    # --- Lines mode handlers ---

    def _on_lines_color_pick(self) -> None:
        from PySide6.QtWidgets import QColorDialog
        color = QColorDialog.getColor(
            QColor(self._hexside_tool.lines_color),
            self.dock.window(), "Lines Color",
        )
        if color.isValid():
            self._hexside_tool.lines_color = color.name()
            update_color_btn(self._lines_color_btn, color)

    def _on_lines_count_slider(self, value: int) -> None:
        self._hexside_tool.lines_count = int(value)
        self._lines_count_spin.blockSignals(True)
        self._lines_count_spin.setValue(int(value))
        self._lines_count_spin.blockSignals(False)

    def _on_lines_count_spin(self, value: int) -> None:
        self._hexside_tool.lines_count = int(value)
        self._lines_count_slider.blockSignals(True)
        self._lines_count_slider.setValue(int(value))
        self._lines_count_slider.blockSignals(False)

    def _on_lines_length_slider(self, value: int) -> None:
        v = value / 2.0
        self._hexside_tool.lines_length = v
        self._lines_length_spin.blockSignals(True)
        self._lines_length_spin.setValue(v)
        self._lines_length_spin.blockSignals(False)

    def _on_lines_length_spin(self, value: float) -> None:
        self._hexside_tool.lines_length = float(value)
        self._lines_length_slider.blockSignals(True)
        self._lines_length_slider.setValue(int(value * 2))
        self._lines_length_slider.blockSignals(False)

    def _on_lines_width_slider(self, value: int) -> None:
        v = value / 10.0
        self._hexside_tool.lines_width = v
        self._lines_width_spin.blockSignals(True)
        self._lines_width_spin.setValue(v)
        self._lines_width_spin.blockSignals(False)

    def _on_lines_width_spin(self, value: float) -> None:
        self._hexside_tool.lines_width = float(value)
        self._lines_width_slider.blockSignals(True)
        self._lines_width_slider.setValue(int(round(value * 10)))
        self._lines_width_slider.blockSignals(False)

    def _on_lines_curve_slider(self, value: int) -> None:
        v = value / 100.0
        self._hexside_tool.lines_curve = v
        self._lines_curve_spin.blockSignals(True)
        self._lines_curve_spin.setValue(v)
        self._lines_curve_spin.blockSignals(False)

    def _on_lines_curve_spin(self, value: float) -> None:
        self._hexside_tool.lines_curve = float(value)
        self._lines_curve_slider.blockSignals(True)
        self._lines_curve_slider.setValue(int(round(value * 100)))
        self._lines_curve_slider.blockSignals(False)

    def _on_lines_bend_slider(self, value: int) -> None:
        v = value / 100.0
        self._hexside_tool.lines_bend = v
        self._lines_bend_spin.blockSignals(True)
        self._lines_bend_spin.setValue(v)
        self._lines_bend_spin.blockSignals(False)

    def _on_lines_bend_spin(self, value: float) -> None:
        self._hexside_tool.lines_bend = float(value)
        self._lines_bend_slider.blockSignals(True)
        self._lines_bend_slider.setValue(int(round(value * 100)))
        self._lines_bend_slider.blockSignals(False)

    def _on_lines_opacity_slider(self, value: int) -> None:
        v = value / 100.0
        self._hexside_tool.lines_opacity = v
        self._lines_opacity_spin.blockSignals(True)
        self._lines_opacity_spin.setValue(value)
        self._lines_opacity_spin.blockSignals(False)

    def _on_lines_opacity_spin(self, value: int) -> None:
        v = value / 100.0
        self._hexside_tool.lines_opacity = v
        self._lines_opacity_slider.blockSignals(True)
        self._lines_opacity_slider.setValue(value)
        self._lines_opacity_slider.blockSignals(False)

    # --- Teeth mode handlers ---

    def _on_teeth_color_pick(self) -> None:
        if self._hexside_tool is None:
            return
        color = QColorDialog.getColor(
            QColor(self._hexside_tool.teeth_color),
            self.dock.window(), "Teeth Color",
        )
        if color.isValid():
            self._hexside_tool.teeth_color = color.name()
            update_color_btn(self._teeth_color_btn, color)

    def _on_teeth_count_changed(self, value: int) -> None:
        if self._hexside_tool:
            self._hexside_tool.teeth_count = int(value)
        self._teeth_count_slider.blockSignals(True)
        self._teeth_count_slider.setValue(int(value))
        self._teeth_count_slider.blockSignals(False)

    def _on_teeth_count_slider(self, value: int) -> None:
        if self._hexside_tool:
            self._hexside_tool.teeth_count = int(value)
        self._teeth_count_spin.blockSignals(True)
        self._teeth_count_spin.setValue(int(value))
        self._teeth_count_spin.blockSignals(False)

    def _on_teeth_size_slider(self, value: int) -> None:
        v = value * 0.5
        if self._hexside_tool:
            self._hexside_tool.teeth_size = v
        self._teeth_size_spin.blockSignals(True)
        self._teeth_size_spin.setValue(v)
        self._teeth_size_spin.blockSignals(False)

    def _on_teeth_size_spin(self, value: float) -> None:
        if self._hexside_tool:
            self._hexside_tool.teeth_size = value
        self._teeth_size_slider.blockSignals(True)
        self._teeth_size_slider.setValue(int(value * 2))
        self._teeth_size_slider.blockSignals(False)

    def _on_teeth_length_slider(self, value: int) -> None:
        v = value / 2.0
        if self._hexside_tool:
            self._hexside_tool.teeth_length = v
        self._teeth_length_spin.blockSignals(True)
        self._teeth_length_spin.setValue(v)
        self._teeth_length_spin.blockSignals(False)

    def _on_teeth_length_spin(self, value: float) -> None:
        if self._hexside_tool:
            self._hexside_tool.teeth_length = float(value)
        self._teeth_length_slider.blockSignals(True)
        self._teeth_length_slider.setValue(int(round(value * 2)))
        self._teeth_length_slider.blockSignals(False)

    def _on_teeth_opacity_slider(self, value: int) -> None:
        v = value / 100.0
        if self._hexside_tool:
            self._hexside_tool.teeth_opacity = v
        self._teeth_opacity_spin.blockSignals(True)
        self._teeth_opacity_spin.setValue(value)
        self._teeth_opacity_spin.blockSignals(False)

    def _on_teeth_opacity_spin(self, value: int) -> None:
        v = value / 100.0
        if self._hexside_tool:
            self._hexside_tool.teeth_opacity = v
        self._teeth_opacity_slider.blockSignals(True)
        self._teeth_opacity_slider.setValue(value)
        self._teeth_opacity_slider.blockSignals(False)

    def _on_hs_random_toggled(self, checked: bool) -> None:
        self._hexside_tool.random = checked
        self._hs_random_container.setEnabled(checked)
        self._apply_to_selected(random=checked)

    def _on_hs_amp_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.random_amplitude = real_val
        self._hs_amp_spin.blockSignals(True)
        self._hs_amp_spin.setValue(real_val)
        self._hs_amp_spin.blockSignals(False)
        self._apply_to_selected(random_amplitude=real_val)

    def _on_hs_amp_spin(self, value: float) -> None:
        self._hexside_tool.random_amplitude = value
        self._hs_amp_slider.blockSignals(True)
        self._hs_amp_slider.setValue(int(value * 10))
        self._hs_amp_slider.blockSignals(False)
        self._apply_to_selected(random_amplitude=value)

    def _on_hs_dist_slider(self, value: int) -> None:
        real_val = value / 100.0
        self._hexside_tool.random_distance = real_val
        self._hs_dist_spin.blockSignals(True)
        self._hs_dist_spin.setValue(real_val)
        self._hs_dist_spin.blockSignals(False)
        self._apply_to_selected(random_distance=real_val)

    def _on_hs_dist_spin(self, value: float) -> None:
        self._hexside_tool.random_distance = value
        self._hs_dist_slider.blockSignals(True)
        self._hs_dist_slider.setValue(int(value * 100))
        self._hs_dist_slider.blockSignals(False)
        self._apply_to_selected(random_distance=value)

    def _on_hs_jitter_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.random_jitter = real_val
        self._hs_jitter_spin.blockSignals(True)
        self._hs_jitter_spin.setValue(real_val)
        self._hs_jitter_spin.blockSignals(False)
        self._apply_to_selected(random_jitter=real_val)

    def _on_hs_jitter_spin(self, value: float) -> None:
        self._hexside_tool.random_jitter = value
        self._hs_jitter_slider.blockSignals(True)
        self._hs_jitter_slider.setValue(int(value * 10))
        self._hs_jitter_slider.blockSignals(False)
        self._apply_to_selected(random_jitter=value)

    def _on_hs_ep_disp_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.random_endpoint = real_val
        self._hs_ep_disp_spin.blockSignals(True)
        self._hs_ep_disp_spin.setValue(real_val)
        self._hs_ep_disp_spin.blockSignals(False)
        # Propagate to all hexsides sharing either vertex (select mode only)
        self._hexside_tool.apply_random_endpoint_with_sync(real_val)

    def _on_hs_ep_disp_spin(self, value: float) -> None:
        self._hexside_tool.random_endpoint = value
        self._hs_ep_disp_slider.blockSignals(True)
        self._hs_ep_disp_slider.setValue(int(value * 10))
        self._hs_ep_disp_slider.blockSignals(False)
        # Propagate to all hexsides sharing either vertex (select mode only)
        self._hexside_tool.apply_random_endpoint_with_sync(value)

    def _on_hs_offset_slider(self, value: int) -> None:
        real_val = value * 0.5
        self._hexside_tool.random_offset = real_val
        self._hs_offset_spin.blockSignals(True)
        self._hs_offset_spin.setValue(real_val)
        self._hs_offset_spin.blockSignals(False)
        self._apply_to_selected(random_offset=real_val)

    def _on_hs_offset_spin(self, value: float) -> None:
        self._hexside_tool.random_offset = value
        self._hs_offset_slider.blockSignals(True)
        self._hs_offset_slider.setValue(round(value / 0.5))
        self._hs_offset_slider.blockSignals(False)
        self._apply_to_selected(random_offset=value)

    # --- Taper handlers ---

    def _on_hs_taper_toggled(self, checked: bool) -> None:
        self._hexside_tool.taper = checked
        self._hs_taper_container.setEnabled(checked)
        self._apply_to_selected(taper=checked)

    def _on_hs_taper_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.taper_length = real_val
        self._hs_taper_spin.blockSignals(True)
        self._hs_taper_spin.setValue(real_val)
        self._hs_taper_spin.blockSignals(False)
        self._apply_to_selected(taper_length=real_val)

    def _on_hs_taper_spin(self, value: float) -> None:
        self._hexside_tool.taper_length = value
        self._hs_taper_slider.blockSignals(True)
        self._hs_taper_slider.setValue(int(value * 10))
        self._hs_taper_slider.blockSignals(False)
        self._apply_to_selected(taper_length=value)

    # --- Texture zoom/rotation slider/spin sync ---

    def _on_hst_zoom_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._hexside_tool.texture_zoom = real_val
        self._hst_zoom_spin.blockSignals(True)
        self._hst_zoom_spin.setValue(real_val)
        self._hst_zoom_spin.blockSignals(False)
        self._apply_to_selected(texture_zoom=real_val)

    def _on_hst_zoom_spin(self, value: float) -> None:
        self._hexside_tool.texture_zoom = value
        self._hst_zoom_slider.blockSignals(True)
        self._hst_zoom_slider.setValue(int(value * 10))
        self._hst_zoom_slider.blockSignals(False)
        self._apply_to_selected(texture_zoom=value)

    def _on_hst_rot_slider(self, value: int) -> None:
        self._hexside_tool.texture_rotation = float(value)
        self._hst_rotation_spin.blockSignals(True)
        self._hst_rotation_spin.setValue(value)
        self._hst_rotation_spin.blockSignals(False)
        self._sync_hst_rot_buttons(value)
        self._apply_to_selected(texture_rotation=float(value))

    def _on_hst_rot_spin(self, value: int) -> None:
        self._hexside_tool.texture_rotation = float(value)
        self._hst_rotation_slider.blockSignals(True)
        self._hst_rotation_slider.setValue(value)
        self._hst_rotation_slider.blockSignals(False)
        self._sync_hst_rot_buttons(value)
        self._apply_to_selected(texture_rotation=float(value))

    def _on_hst_rot_preset(self, degrees: int) -> None:
        self._hexside_tool.texture_rotation = float(degrees)
        self._hst_rotation_slider.blockSignals(True)
        self._hst_rotation_slider.setValue(degrees)
        self._hst_rotation_slider.blockSignals(False)
        self._hst_rotation_spin.blockSignals(True)
        self._hst_rotation_spin.setValue(degrees)
        self._hst_rotation_spin.blockSignals(False)
        self._sync_hst_rot_buttons(degrees)
        self._apply_to_selected(texture_rotation=float(degrees))

    def _sync_hst_rot_buttons(self, value: int) -> None:
        """Highlight the preset button matching the current texture rotation value."""
        _PRESETS = (0, 60, 90, 120, 180, 270)
        for i, preset in enumerate(_PRESETS):
            self._hst_rot_buttons[i].setChecked(preset == value)

    # --- Hexside palette ---

    # --- Teeth / Lines palette pickers (Gradient mode) ---

    def _refresh_teeth_palette_combo(self) -> None:
        self._teeth_palette_combo.blockSignals(True)
        current = self._teeth_palette_combo.currentText()
        self._teeth_palette_combo.clear()
        for name in list_palettes():
            self._teeth_palette_combo.addItem(name)
        idx = self._teeth_palette_combo.findText(current)
        if idx >= 0:
            self._teeth_palette_combo.setCurrentIndex(idx)
        self._teeth_palette_combo.blockSignals(False)

    def _on_teeth_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._teeth_current_palette = load_palette(name)
        except FileNotFoundError:
            self._teeth_current_palette = None
        self._teeth_selected_palette_idx = -1
        self._rebuild_teeth_color_grid()

    def _rebuild_teeth_color_grid(self) -> None:
        for btn in self._teeth_palette_color_buttons:
            self._teeth_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._teeth_palette_color_buttons.clear()
        if not self._teeth_current_palette:
            return
        for i, pc in enumerate(self._teeth_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._on_teeth_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._teeth_color_grid_layout.addWidget(btn, row, col)
            self._teeth_palette_color_buttons.append(btn)

    def _on_teeth_palette_color_clicked(self, idx: int) -> None:
        if (not self._teeth_current_palette
                or idx >= len(self._teeth_current_palette.colors)):
            return
        if 0 <= self._teeth_selected_palette_idx < len(self._teeth_palette_color_buttons):
            old_pc = self._teeth_current_palette.colors[self._teeth_selected_palette_idx]
            self._style_palette_btn(
                self._teeth_palette_color_buttons[self._teeth_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._teeth_selected_palette_idx = idx
        pc = self._teeth_current_palette.colors[idx]
        self._style_palette_btn(
            self._teeth_palette_color_buttons[idx], pc.color, selected=True,
        )
        color = QColor(pc.color)
        self._hexside_tool.teeth_color = color.name()
        update_color_btn(self._teeth_color_btn, color)

    def _refresh_lines_palette_combo(self) -> None:
        self._lines_palette_combo.blockSignals(True)
        current = self._lines_palette_combo.currentText()
        self._lines_palette_combo.clear()
        for name in list_palettes():
            self._lines_palette_combo.addItem(name)
        idx = self._lines_palette_combo.findText(current)
        if idx >= 0:
            self._lines_palette_combo.setCurrentIndex(idx)
        self._lines_palette_combo.blockSignals(False)

    def _on_lines_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._lines_current_palette = load_palette(name)
        except FileNotFoundError:
            self._lines_current_palette = None
        self._lines_selected_palette_idx = -1
        self._rebuild_lines_color_grid()

    def _rebuild_lines_color_grid(self) -> None:
        for btn in self._lines_palette_color_buttons:
            self._lines_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._lines_palette_color_buttons.clear()
        if not self._lines_current_palette:
            return
        for i, pc in enumerate(self._lines_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._on_lines_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._lines_color_grid_layout.addWidget(btn, row, col)
            self._lines_palette_color_buttons.append(btn)

    def _on_lines_palette_color_clicked(self, idx: int) -> None:
        if (not self._lines_current_palette
                or idx >= len(self._lines_current_palette.colors)):
            return
        if 0 <= self._lines_selected_palette_idx < len(self._lines_palette_color_buttons):
            old_pc = self._lines_current_palette.colors[self._lines_selected_palette_idx]
            self._style_palette_btn(
                self._lines_palette_color_buttons[self._lines_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._lines_selected_palette_idx = idx
        pc = self._lines_current_palette.colors[idx]
        self._style_palette_btn(
            self._lines_palette_color_buttons[idx], pc.color, selected=True,
        )
        color = QColor(pc.color)
        self._hexside_tool.lines_color = color.name()
        update_color_btn(self._lines_color_btn, color)

    def _hs_refresh_palette_combo(self) -> None:
        self._hs_palette_combo.blockSignals(True)
        current = self._hs_palette_combo.currentText()
        self._hs_palette_combo.clear()
        for name in list_palettes():
            self._hs_palette_combo.addItem(name)
        idx = self._hs_palette_combo.findText(current)
        if idx >= 0:
            self._hs_palette_combo.setCurrentIndex(idx)
        self._hs_palette_combo.blockSignals(False)

    def _hs_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._hs_current_palette = load_palette(name)
        except FileNotFoundError:
            self._hs_current_palette = None
        self._hs_selected_palette_idx = -1
        self._hs_rebuild_color_grid()

    def _hs_rebuild_color_grid(self) -> None:
        for btn in self._hs_palette_color_buttons:
            self._hs_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._hs_palette_color_buttons.clear()

        if not self._hs_current_palette:
            return

        for i, pc in enumerate(self._hs_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._hs_on_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._hs_color_grid_layout.addWidget(btn, row, col)
            self._hs_palette_color_buttons.append(btn)

    def _hs_on_palette_color_clicked(self, idx: int) -> None:
        if not self._hs_current_palette or idx >= len(self._hs_current_palette.colors):
            return

        # Deselect previous
        if 0 <= self._hs_selected_palette_idx < len(self._hs_palette_color_buttons):
            old_pc = self._hs_current_palette.colors[self._hs_selected_palette_idx]
            self._style_palette_btn(
                self._hs_palette_color_buttons[self._hs_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._hs_selected_palette_idx = idx
        pc = self._hs_current_palette.colors[idx]
        self._style_palette_btn(
            self._hs_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set hexside color
        color = QColor(pc.color)
        self._hexside_tool.color = color.name()
        update_color_btn(self._hs_color_btn, color)
        self._apply_to_selected(color=color.name())

    def _style_palette_btn(self, btn, color_hex: str, selected: bool) -> None:
        """Style a palette color button."""
        style_palette_swatch(btn, color_hex, selected)

    # --- Outline palette ---

    def _hs_ol_refresh_palette_combo(self) -> None:
        self._hs_ol_palette_combo.blockSignals(True)
        current = self._hs_ol_palette_combo.currentText()
        self._hs_ol_palette_combo.clear()
        for name in list_palettes():
            self._hs_ol_palette_combo.addItem(name)
        idx = self._hs_ol_palette_combo.findText(current)
        if idx >= 0:
            self._hs_ol_palette_combo.setCurrentIndex(idx)
        self._hs_ol_palette_combo.blockSignals(False)

    def _hs_ol_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._hs_ol_current_palette = load_palette(name)
        except FileNotFoundError:
            self._hs_ol_current_palette = None
        self._hs_ol_selected_palette_idx = -1
        self._hs_ol_rebuild_color_grid()

    def _hs_ol_rebuild_color_grid(self) -> None:
        for btn in self._hs_ol_palette_color_buttons:
            self._hs_ol_color_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._hs_ol_palette_color_buttons.clear()

        if not self._hs_ol_current_palette:
            return

        for i, pc in enumerate(self._hs_ol_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._hs_ol_on_palette_color_clicked(idx)
            )
            row = i // _PALETTE_GRID_COLS
            col = i % _PALETTE_GRID_COLS
            self._hs_ol_color_grid_layout.addWidget(btn, row, col)
            self._hs_ol_palette_color_buttons.append(btn)

    def _hs_ol_on_palette_color_clicked(self, idx: int) -> None:
        if not self._hs_ol_current_palette or idx >= len(self._hs_ol_current_palette.colors):
            return

        # Deselect previous
        if 0 <= self._hs_ol_selected_palette_idx < len(self._hs_ol_palette_color_buttons):
            old_pc = self._hs_ol_current_palette.colors[self._hs_ol_selected_palette_idx]
            self._style_palette_btn(
                self._hs_ol_palette_color_buttons[self._hs_ol_selected_palette_idx],
                old_pc.color, selected=False,
            )

        # Select new
        self._hs_ol_selected_palette_idx = idx
        pc = self._hs_ol_current_palette.colors[idx]
        self._style_palette_btn(
            self._hs_ol_palette_color_buttons[idx], pc.color, selected=True,
        )

        # Set outline color
        color = QColor(pc.color)
        self._hexside_tool.outline_color = color.name()
        update_color_btn(self._hs_ol_color_btn, color)
        self._apply_to_selected(outline_color=color.name())

    # --- Outline texture handlers ---

    def _on_ol_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not hasattr(self, "_hexside_tool"):
            return
        is_texture = button_id == 1
        self._hs_ol_color_section.setVisible(not is_texture)
        self._hs_ol_texture_section.setVisible(is_texture)
        if not is_texture:
            self._hexside_tool.outline_texture_id = ""
            self._apply_to_selected(outline_texture_id="")

    def _refresh_ol_texture_browser(self) -> None:
        self._refresh_ol_texture_filter_combos()
        self._rebuild_ol_texture_browser()

    def _refresh_ol_texture_filter_combos(self) -> None:
        catalog = self._hst_texture_catalog
        for combo, fill_fn in (
            (self._hs_ol_tex_game_combo, catalog.games),
            (self._hs_ol_tex_category_combo, catalog.categories),
        ):
            combo.blockSignals(True)
            current = combo.currentText()
            combo.clear()
            combo.addItem("All")
            for item in fill_fn():
                combo.addItem(item)
            idx = combo.findText(current)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

    def _on_ol_tex_filter_changed(self) -> None:
        self._rebuild_ol_texture_browser()
        self._sync_ol_texture_sidebar()

    def _filtered_ol_browser_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._hs_ol_tex_game_combo.currentText()
        cat = self._hs_ol_tex_category_combo.currentText()
        search = self._hs_ol_tex_search_edit.text().strip().lower()
        scope = (
            self._hs_ol_tex_scope_combo.currentText()
            if hasattr(self, "_hs_ol_tex_scope_combo") else "All"
        )
        result = []
        for tex in self._hst_texture_catalog.textures:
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

    def _rebuild_ol_texture_browser(self) -> None:
        for btn in list(self._ol_texture_browser_buttons.values()):
            try:
                self._hs_ol_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass  # C++ object already deleted
        self._ol_texture_browser_buttons.clear()

        textures = self._filtered_ol_browser_textures()
        cols = 4
        for i, tex in enumerate(textures):
            btn = self._make_ol_texture_thumb(tex)
            self._hs_ol_tex_grid_layout.addWidget(btn, i // cols, i % cols)
            self._ol_texture_browser_buttons[tex.id] = btn
        self._update_ol_texture_selection()

    def _make_ol_texture_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(
            f"{tex.display_name}{game_info}\n{tex.category}\n"
            "(Double-click for full preview)"
        )
        pm = self._hst_thumb_cache.get(tex.id)
        if pm is None:
            from app.io.texture_thumb_cache import load_thumb
            pm = load_thumb(tex.file_path(), 48) if tex.exists() else None
            if pm is not None:
                self._hst_thumb_cache[tex.id] = pm
        if pm:
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: self._on_ol_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _on_ol_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_ol_browser_texture = tex
        self._hexside_tool.outline_texture_id = tex.id
        self._update_ol_texture_selection()
        if self._hs_ol_texture_sidebar and self._hs_ol_texture_sidebar.isVisible():
            self._hs_ol_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(outline_texture_id=tex.id)

    def _update_ol_texture_selection(self) -> None:
        selected_id = self._selected_ol_browser_texture.id if self._selected_ol_browser_texture else None
        for tid, btn in self._ol_texture_browser_buttons.items():
            btn.setChecked(tid == selected_id)

    def _on_toggle_ol_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._hs_ol_texture_sidebar:
                self._hs_ol_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._hs_ol_texture_sidebar.texture_clicked.connect(self._on_ol_tex_sidebar_clicked)
                self._hs_ol_texture_sidebar.closed.connect(self._on_ol_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._hs_ol_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._hs_ol_texture_sidebar, Qt.Orientation.Horizontal)
            self._hs_ol_texture_sidebar.show()
            self._sync_ol_texture_sidebar()
        else:
            if self._hs_ol_texture_sidebar:
                self._hs_ol_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_ol_texture_sidebar(self) -> None:
        if not self._hs_ol_texture_sidebar or not self._hs_ol_texture_sidebar.isVisible():
            return
        filtered = self._filtered_ol_browser_textures()
        selected_id = self._selected_ol_browser_texture.id if self._selected_ol_browser_texture else None
        self._hs_ol_texture_sidebar.set_textures(filtered, selected_id)

    def _on_ol_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_ol_texture_clicked(tex)

    def _on_ol_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_hs_ol_tex_expand_btn"):
                self._hs_ol_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_hs_ol_tex_zoom_slider(self, value: int) -> None:
        real_val = value * 0.1
        self._hexside_tool.outline_texture_zoom = real_val
        self._hs_ol_tex_zoom_spin.blockSignals(True)
        self._hs_ol_tex_zoom_spin.setValue(real_val)
        self._hs_ol_tex_zoom_spin.blockSignals(False)
        self._apply_to_selected(outline_texture_zoom=real_val)

    def _on_hs_ol_tex_zoom_spin(self, value: float) -> None:
        self._hexside_tool.outline_texture_zoom = value
        self._hs_ol_tex_zoom_slider.blockSignals(True)
        self._hs_ol_tex_zoom_slider.setValue(max(1, round(value * 10)))
        self._hs_ol_tex_zoom_slider.blockSignals(False)
        self._apply_to_selected(outline_texture_zoom=value)

    def _on_hs_ol_tex_rot_slider(self, value: int) -> None:
        self._hexside_tool.outline_texture_rotation = float(value)
        self._hs_ol_tex_rotation_spin.blockSignals(True)
        self._hs_ol_tex_rotation_spin.setValue(value)
        self._hs_ol_tex_rotation_spin.blockSignals(False)
        self._sync_hs_ol_tex_rot_buttons(value)
        self._apply_to_selected(outline_texture_rotation=float(value))

    def _on_hs_ol_tex_rot_spin(self, value: int) -> None:
        self._hexside_tool.outline_texture_rotation = float(value)
        self._hs_ol_tex_rotation_slider.blockSignals(True)
        self._hs_ol_tex_rotation_slider.setValue(value)
        self._hs_ol_tex_rotation_slider.blockSignals(False)
        self._sync_hs_ol_tex_rot_buttons(value)
        self._apply_to_selected(outline_texture_rotation=float(value))

    def _on_ol_tex_rot_preset(self, deg: int) -> None:
        self._hexside_tool.outline_texture_rotation = float(deg)
        self._hs_ol_tex_rotation_slider.blockSignals(True)
        self._hs_ol_tex_rotation_slider.setValue(deg)
        self._hs_ol_tex_rotation_slider.blockSignals(False)
        self._hs_ol_tex_rotation_spin.blockSignals(True)
        self._hs_ol_tex_rotation_spin.setValue(deg)
        self._hs_ol_tex_rotation_spin.blockSignals(False)
        self._sync_hs_ol_tex_rot_buttons(deg)
        self._apply_to_selected(outline_texture_rotation=float(deg))

    def _sync_hs_ol_tex_rot_buttons(self, value: int) -> None:
        _PRESETS = (0, 60, 90, 120, 180, 270)
        for i, preset in enumerate(_PRESETS):
            self._hs_ol_tex_rot_buttons[i].setChecked(preset == value)

    # --- Hexside paint mode ---

    def _on_hs_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not hasattr(self, "_hexside_tool"):
            return
        mode = "color" if button_id == 0 else "texture"
        self._hexside_tool.paint_mode = mode
        self._hs_color_group.setVisible(mode == "color")
        self._hs_texture_group.setVisible(mode == "texture")
        if mode == "color":
            self._apply_to_selected(texture_id=None)
        else:
            tex_id = self._hexside_tool.current_texture_id
            if tex_id:
                self._apply_to_selected(texture_id=tex_id)

    # --- Hexside texture browser ---

    def _hst_refresh_filter_combos(self) -> None:
        self._hst_game_combo.blockSignals(True)
        current_game = self._hst_game_combo.currentText()
        self._hst_game_combo.clear()
        self._hst_game_combo.addItem("All")
        for g in self._hst_texture_catalog.games():
            self._hst_game_combo.addItem(g)
        idx = self._hst_game_combo.findText(current_game)
        if idx >= 0:
            self._hst_game_combo.setCurrentIndex(idx)
        self._hst_game_combo.blockSignals(False)

        self._hst_category_combo.blockSignals(True)
        current_cat = self._hst_category_combo.currentText()
        self._hst_category_combo.clear()
        self._hst_category_combo.addItem("All")
        for cat in self._hst_texture_catalog.categories():
            self._hst_category_combo.addItem(cat)
        idx = self._hst_category_combo.findText(current_cat)
        if idx >= 0:
            self._hst_category_combo.setCurrentIndex(idx)
        self._hst_category_combo.blockSignals(False)

    def _hst_filtered_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        game = self._hst_game_combo.currentText()
        category = self._hst_category_combo.currentText()
        search = self._hst_search_edit.text().strip().lower()
        scope = (
            self._hst_scope_combo.currentText()
            if hasattr(self, "_hst_scope_combo") else "All"
        )
        result = []
        for tex in self._hst_texture_catalog.textures:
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

    def _hst_rebuild_browser(self) -> None:
        for btn in self._hst_browser_buttons.values():
            self._hst_grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._hst_browser_buttons.clear()

        filtered = self._hst_filtered_textures()
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._hst_make_thumb(tex)
            self._hst_grid_layout.addWidget(btn, i // cols, i % cols)
            self._hst_browser_buttons[tex.id] = btn
        self._hst_update_selection()

    def _hst_make_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")

        if tex.id in self._hst_thumb_cache:
            pixmap = self._hst_thumb_cache[tex.id]
        elif tex.exists():
            from app.io.texture_thumb_cache import load_thumb
            pixmap = load_thumb(tex.file_path(), 48)
            if pixmap is not None:
                self._hst_thumb_cache[tex.id] = pixmap
        else:
            pixmap = None

        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: self._hst_on_texture_clicked(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _hst_on_texture_clicked(self, tex: LibraryTexture) -> None:
        self._hst_selected_texture = tex
        self._hexside_tool.current_texture_id = tex.id
        self._hst_update_selection()
        if self._hst_texture_sidebar and self._hst_texture_sidebar.isVisible():
            self._hst_texture_sidebar.set_selected(tex.id)
        self._apply_to_selected(texture_id=tex.id)

    def _hst_update_selection(self) -> None:
        for tex_id, btn in self._hst_browser_buttons.items():
            if self._hst_selected_texture and tex_id == self._hst_selected_texture.id:
                btn.setStyleSheet(
                    "QToolButton { padding: 1px; border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _hst_on_filter_changed(self) -> None:
        self._hst_rebuild_browser()
        self._hst_sync_sidebar()

    def _hst_on_open_manager(self) -> None:
        tool = self._hexside_tool
        initial = None
        if tool is not None:
            initial = (
                tool.current_texture_id
                or tool.outline_texture_id
                or None
            )
        dialog = TextureManagerDialog(
            self.dock, initial_texture_id=initial,
        )
        dialog.catalog_changed.connect(self._hst_on_manager_changed)
        dialog.exec()

    def _hst_on_manager_changed(self) -> None:
        self._hst_thumb_cache.clear()
        if self._hst_texture_sidebar:
            self._hst_texture_sidebar.invalidate_cache()
        if self._hs_ol_texture_sidebar:
            self._hs_ol_texture_sidebar.invalidate_cache()
        self._hst_texture_catalog = load_texture_catalog()
        self._hst_refresh_filter_combos()
        self._hst_rebuild_browser()
        self._hst_sync_sidebar()
        if hasattr(self, "_hs_ol_tex_game_combo"):
            self._refresh_ol_texture_browser()
            self._sync_ol_texture_sidebar()

    def refresh_texture_catalog(self) -> None:
        """Reload texture catalog (called on tool switch to pick up imports from other tools)."""
        if not hasattr(self, "_hst_texture_catalog"):
            return
        self._hst_texture_catalog = load_texture_catalog()
        self._hst_refresh_filter_combos()
        self._hst_rebuild_browser()
        self._hst_sync_sidebar()

    def refresh_palette_catalog(self) -> None:
        """Reload palette combos (called when the palette editor reports changes)."""
        if not hasattr(self, "_hs_palette_combo"):
            return
        self._hs_refresh_palette_combo()
        self._hs_ol_refresh_palette_combo()

    def _hst_on_toggle_sidebar(self, checked: bool) -> None:
        """Toggle the expanded texture browser sidebar for hexside textures."""
        if checked:
            self.dock._save_panel_width()
            if not self._hst_texture_sidebar:
                self._hst_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._hst_texture_sidebar.texture_clicked.connect(
                    self._hst_on_sidebar_clicked,
                )
                self._hst_texture_sidebar.closed.connect(
                    self._hst_on_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._hst_texture_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._hst_texture_sidebar, Qt.Orientation.Horizontal,
                )
            self._hst_texture_sidebar.show()
            self._hst_sync_sidebar()
        else:
            if self._hst_texture_sidebar:
                self._hst_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _hst_sync_sidebar(self) -> None:
        """Update hexside texture sidebar contents from current filter state."""
        if not self._hst_texture_sidebar or not self._hst_texture_sidebar.isVisible():
            return
        filtered = self._hst_filtered_textures()
        selected_id = (
            self._hst_selected_texture.id
            if self._hst_selected_texture
            else None
        )
        self._hst_texture_sidebar.set_textures(filtered, selected_id)

    def _hst_on_sidebar_clicked(self, tex: LibraryTexture) -> None:
        """Handle texture selection from the hexside sidebar."""
        self._hst_on_texture_clicked(tex)

    def _hst_on_sidebar_closed(self) -> None:
        """Handle hexside texture sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_hst_expand_btn"):
                self._hst_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Hexside preset sidebar ---

    def _hsp_on_toggle_sidebar(self, checked: bool) -> None:
        """Toggle the expanded preset browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._hsp_preset_sidebar:
                self._hsp_preset_sidebar = HexsidePresetSidebar(self.dock.window())
                self._hsp_preset_sidebar.preset_clicked.connect(
                    self._hsp_on_sidebar_preset_clicked,
                )
                self._hsp_preset_sidebar.closed.connect(
                    self._hsp_on_preset_sidebar_closed,
                )
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self._hsp_preset_sidebar,
                )
                main_win.splitDockWidget(
                    self.dock, self._hsp_preset_sidebar, Qt.Orientation.Horizontal,
                )
            self._hsp_preset_sidebar.show()
            self._hsp_sync_sidebar()
        else:
            if self._hsp_preset_sidebar:
                self._hsp_preset_sidebar.hide()
            self.dock._restore_panel_width()

    def _hsp_sync_sidebar(self) -> None:
        """Update preset sidebar contents from disk."""
        if not self._hsp_preset_sidebar or not self._hsp_preset_sidebar.isVisible():
            return
        names = list_hexside_presets()
        selected = self._hsp_combo.currentText() or None
        self._hsp_preset_sidebar.set_presets(names, selected)

    def _hsp_on_sidebar_preset_clicked(self, name: str) -> None:
        """Handle preset selection from the sidebar — load it."""
        # Sync combo selection
        idx = self._hsp_combo.findText(name)
        if idx >= 0:
            self._hsp_combo.setCurrentIndex(idx)
        self._hsp_on_load()
        # Update sidebar selection
        if self._hsp_preset_sidebar:
            self._hsp_preset_sidebar.set_selected(name)

    def _hsp_on_preset_sidebar_closed(self) -> None:
        """Handle preset sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_hsp_expand_btn"):
                self._hsp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # --- Hexside presets ---

    def _hsp_refresh_combo(self) -> None:
        """Reload hexside preset combo from disk."""
        self._hsp_combo.blockSignals(True)
        current = self._hsp_combo.currentText()
        self._hsp_combo.clear()
        names = list_hexside_presets()
        self._hsp_combo.addItems(names)
        idx = self._hsp_combo.findText(current)
        if idx >= 0:
            self._hsp_combo.setCurrentIndex(idx)
        elif names:
            self._hsp_combo.setCurrentIndex(0)
        self._hsp_combo.blockSignals(False)

    def _hsp_on_selected(self, name: str) -> None:
        """Update preview and auto-load when preset selection changes."""
        self._hsp_update_preview()
        if name:
            self._hsp_on_load()

    def _hsp_update_preview(self) -> None:
        """Render the preview for the currently selected preset."""
        name = self._hsp_combo.currentText()
        if name:
            try:
                preset = load_hexside_preset(name)
            except (FileNotFoundError, Exception):
                preset = self._hsp_current_as_preset()
        else:
            preset = self._hsp_current_as_preset()
        self._hsp_render_preview(preset)

    def _hsp_current_as_preset(self) -> HexsidePreset:
        """Capture current hexside tool settings as a preset."""
        tool = self._hexside_tool
        layer = self._get_layer()
        def _lg(name, default):
            return getattr(layer, name, default) if layer is not None else default
        return HexsidePreset(
            name="(current)",
            paint_mode=tool.paint_mode,
            color=tool.color,
            width=tool.width,
            cap=getattr(tool, "cap", "round"),
            outline=tool.outline,
            outline_color=tool.outline_color,
            outline_width=tool.outline_width,
            outline_texture_id=tool.outline_texture_id,
            outline_texture_zoom=tool.outline_texture_zoom,
            outline_texture_rotation=tool.outline_texture_rotation,
            shift=tool.shift,
            random=tool.random,
            random_amplitude=tool.random_amplitude,
            random_distance=tool.random_distance,
            random_endpoint=tool.random_endpoint,
            random_jitter=tool.random_jitter,
            random_offset=tool.random_offset,
            taper=tool.taper,
            taper_length=tool.taper_length,
            texture_id=tool.current_texture_id,
            texture_zoom=tool.texture_zoom,
            texture_rotation=tool.texture_rotation,
            opacity=tool.opacity,
            outline_opacity=tool.outline_opacity,
            hardness=float(getattr(tool, "hardness", 1.0)),
            falloff_width=tool.falloff_width,
            falloff_amount=tool.falloff_amount,
            falloff_random=tool.falloff_random,
            teeth_count=tool.teeth_count,
            teeth_size=tool.teeth_size,
            teeth_length=float(getattr(tool, "teeth_length", 0.0)),
            teeth_color=tool.teeth_color,
            teeth_opacity=tool.teeth_opacity,
            gradient_type=getattr(tool, "gradient_type", "teeth"),
            lines_color=getattr(tool, "lines_color", "#000000"),
            lines_count=int(getattr(tool, "lines_count", 10)),
            lines_length=float(getattr(tool, "lines_length", 6.0)),
            lines_width=float(getattr(tool, "lines_width", 1.0)),
            lines_curve=float(getattr(tool, "lines_curve", 0.0)),
            lines_bend=float(getattr(tool, "lines_bend", 0.0)),
            lines_opacity=float(getattr(tool, "lines_opacity", 1.0)),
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

    def _hsp_render_preview(self, preset: HexsidePreset) -> None:
        """Render a small preview pixmap for a hexside preset."""
        w = max(self._hsp_preview.width(), 200)
        h = max(self._hsp_preview.height(), 40)
        self._hsp_preview.setPixmap(render_hexside_preview(preset, w, h))

    def _hsp_sync_effects_widgets(self, preset: HexsidePreset) -> None:
        """Mirror the preset's shadow / bevel / structure values into the
        Effects-group widgets so the UI matches what was just applied to
        the layer.  Signals are blocked to prevent re-apply loops."""
        def _sv(w, fn, *args):
            try:
                w.blockSignals(True); fn(*args); w.blockSignals(False)
            except Exception:
                pass
        # Outline-above-effects
        if hasattr(self, "_hs_outline_above_cb"):
            _sv(self._hs_outline_above_cb,
                self._hs_outline_above_cb.setChecked, bool(preset.outline_above_effects))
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
        _sv(self._bevel_cb, self._bevel_cb.setChecked, bool(preset.bevel_enabled))
        self._bevel_container.setEnabled(bool(preset.bevel_enabled))
        _sv(self._bevel_type_combo, self._bevel_type_combo.setCurrentText,
            "Outer" if preset.bevel_type == "outer" else "Inner")
        _sv(self._bevel_angle_slider, self._bevel_angle_slider.setValue, int(round(preset.bevel_angle)))
        _sv(self._bevel_angle_spin, self._bevel_angle_spin.setValue, int(round(preset.bevel_angle)))
        _sv(self._bevel_size_slider, self._bevel_size_slider.setValue, int(round(preset.bevel_size * 2)))
        _sv(self._bevel_size_spin, self._bevel_size_spin.setValue, float(preset.bevel_size))
        _sv(self._bevel_depth_slider, self._bevel_depth_slider.setValue, int(round(preset.bevel_depth * 100)))
        _sv(self._bevel_depth_spin, self._bevel_depth_spin.setValue, float(preset.bevel_depth))
        update_color_btn(self._bevel_hl_color_btn, QColor(preset.bevel_highlight_color))
        _sv(self._bevel_hl_opacity_spin, self._bevel_hl_opacity_spin.setValue, int(round(float(preset.bevel_highlight_opacity) * 100)))
        update_color_btn(self._bevel_sh_color_btn, QColor(preset.bevel_shadow_color))
        _sv(self._bevel_sh_opacity_spin, self._bevel_sh_opacity_spin.setValue, int(round(float(preset.bevel_shadow_opacity) * 100)))
        # Structure
        _sv(self._struct_cb, self._struct_cb.setChecked, bool(preset.structure_enabled))
        self._struct_container.setEnabled(bool(preset.structure_enabled))
        if preset.structure_pattern_id is not None:
            idx = self._struct_tex_combo.findData(preset.structure_pattern_id)
            if idx >= 0:
                _sv(self._struct_tex_combo, self._struct_tex_combo.setCurrentIndex, idx)
        _sv(self._struct_scale_slider, self._struct_scale_slider.setValue, int(round(preset.structure_scale * 100)))
        _sv(self._struct_scale_spin, self._struct_scale_spin.setValue, float(preset.structure_scale))
        _sv(self._struct_depth_slider, self._struct_depth_slider.setValue, int(round(preset.structure_depth)))
        _sv(self._struct_depth_spin, self._struct_depth_spin.setValue, int(round(preset.structure_depth)))
        _sv(self._struct_invert_cb, self._struct_invert_cb.setChecked, bool(preset.structure_invert))

    def _hsp_on_load(self) -> None:
        """Apply selected preset to hexside tool and sync UI."""
        name = self._hsp_combo.currentText()
        if not name:
            return
        try:
            preset = load_hexside_preset(name)
        except FileNotFoundError:
            QMessageBox.warning(self.dock, "Preset Not Found", f"Preset '{name}' not found.")
            self._hsp_refresh_combo()
            return

        tool = self._hexside_tool

        # Apply all settings to tool
        tool.paint_mode = preset.paint_mode
        tool.color = preset.color
        tool.width = preset.width
        tool.cap = getattr(preset, "cap", "round")
        tool.outline = preset.outline
        tool.outline_color = preset.outline_color
        tool.outline_width = preset.outline_width
        tool.outline_texture_id = preset.outline_texture_id
        tool.outline_texture_zoom = preset.outline_texture_zoom
        tool.outline_texture_rotation = preset.outline_texture_rotation
        tool.shift = preset.shift
        tool.random = preset.random
        tool.random_amplitude = preset.random_amplitude
        tool.random_distance = preset.random_distance
        tool.random_endpoint = preset.random_endpoint
        tool.random_jitter = preset.random_jitter
        tool.random_offset = preset.random_offset
        tool.taper = preset.taper
        tool.taper_length = preset.taper_length
        tool.current_texture_id = preset.texture_id
        tool.texture_zoom = preset.texture_zoom
        tool.texture_rotation = preset.texture_rotation
        tool.opacity = preset.opacity
        tool.outline_opacity = preset.outline_opacity
        tool.falloff_width = preset.falloff_width
        tool.falloff_amount = preset.falloff_amount
        tool.falloff_random = preset.falloff_random
        tool.teeth_count = preset.teeth_count
        tool.teeth_size = preset.teeth_size
        tool.teeth_length = float(getattr(preset, "teeth_length", 0.0))
        tool.teeth_color = preset.teeth_color
        tool.teeth_opacity = preset.teeth_opacity
        tool.hardness = float(getattr(preset, "hardness", 1.0))
        tool.gradient_type = getattr(preset, "gradient_type", "teeth")
        tool.lines_color = getattr(preset, "lines_color", "#000000")
        tool.lines_count = int(getattr(preset, "lines_count", 10))
        tool.lines_length = float(getattr(preset, "lines_length", 6.0))
        tool.lines_width = float(getattr(preset, "lines_width", 1.0))
        tool.lines_curve = float(getattr(preset, "lines_curve", 0.0))
        tool.lines_bend = float(getattr(preset, "lines_bend", 0.0))
        tool.lines_opacity = float(getattr(preset, "lines_opacity", 1.0))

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
            # Also sync the Effects-group widgets so the UI mirrors the
            # just-applied layer state.
            try:
                self._hsp_sync_effects_widgets(preset)
            except Exception:
                pass

        # Sync UI widgets (block signals to avoid cascading updates)

        # Color
        update_color_btn(self._hs_color_btn, QColor(preset.color))

        # Width
        self._hs_width_slider.blockSignals(True)
        self._hs_width_slider.setValue(int(preset.width * 2))
        self._hs_width_slider.blockSignals(False)
        self._hs_width_spin.blockSignals(True)
        self._hs_width_spin.setValue(preset.width)
        # (Width spin block closed below; the explicit setValue above
        #  is intentional — leave as-is.)
        # Cap
        if hasattr(self, "_hs_cap_combo"):
            self._hs_cap_combo.blockSignals(True)
            _cap_idx = self._hs_cap_combo.findData(
                getattr(preset, "cap", "round"),
            )
            if _cap_idx >= 0:
                self._hs_cap_combo.setCurrentIndex(_cap_idx)
            self._hs_cap_combo.blockSignals(False)
        self._hs_width_spin.blockSignals(False)

        # Outline
        self._hs_outline_cb.blockSignals(True)
        self._hs_outline_cb.setChecked(preset.outline)
        self._hs_outline_cb.blockSignals(False)
        update_color_btn(self._hs_ol_color_btn, QColor(preset.outline_color))
        self._hs_ol_width_slider.blockSignals(True)
        self._hs_ol_width_slider.setValue(int(preset.outline_width * 2))
        self._hs_ol_width_slider.blockSignals(False)
        self._hs_ol_width_spin.blockSignals(True)
        self._hs_ol_width_spin.setValue(preset.outline_width)
        self._hs_ol_width_spin.blockSignals(False)
        self._hs_ol_container.setEnabled(preset.outline)

        # Outline Paint Mode (Color | Texture)
        is_ol_texture = bool(preset.outline_texture_id)
        self._hs_ol_paint_mode_group.blockSignals(True)
        ol_pm_btn = self._hs_ol_paint_mode_group.button(1 if is_ol_texture else 0)
        if ol_pm_btn:
            ol_pm_btn.setChecked(True)
        self._hs_ol_paint_mode_group.blockSignals(False)
        self._hs_ol_color_section.setVisible(not is_ol_texture)
        self._hs_ol_texture_section.setVisible(is_ol_texture)
        if is_ol_texture:
            self._hs_ol_tex_zoom_slider.blockSignals(True)
            self._hs_ol_tex_zoom_slider.setValue(int(preset.outline_texture_zoom * 10))
            self._hs_ol_tex_zoom_slider.blockSignals(False)
            self._hs_ol_tex_zoom_spin.blockSignals(True)
            self._hs_ol_tex_zoom_spin.setValue(preset.outline_texture_zoom)
            self._hs_ol_tex_zoom_spin.blockSignals(False)
            self._hs_ol_tex_rotation_slider.blockSignals(True)
            self._hs_ol_tex_rotation_slider.setValue(int(preset.outline_texture_rotation))
            self._hs_ol_tex_rotation_slider.blockSignals(False)
            self._hs_ol_tex_rotation_spin.blockSignals(True)
            self._hs_ol_tex_rotation_spin.setValue(int(preset.outline_texture_rotation))
            self._hs_ol_tex_rotation_spin.blockSignals(False)
            self._sync_hs_ol_tex_rot_buttons(int(preset.outline_texture_rotation))

        # Shift
        self._hs_shift_slider.blockSignals(True)
        self._hs_shift_slider.setValue(int(preset.shift * 10))
        self._hs_shift_slider.blockSignals(False)
        self._hs_shift_spin.blockSignals(True)
        self._hs_shift_spin.setValue(preset.shift)
        self._hs_shift_spin.blockSignals(False)

        # Random
        self._hs_random_cb.blockSignals(True)
        self._hs_random_cb.setChecked(preset.random)
        self._hs_random_cb.blockSignals(False)
        self._hs_amp_slider.blockSignals(True)
        self._hs_amp_slider.setValue(int(preset.random_amplitude * 10))
        self._hs_amp_slider.blockSignals(False)
        self._hs_amp_spin.blockSignals(True)
        self._hs_amp_spin.setValue(preset.random_amplitude)
        self._hs_amp_spin.blockSignals(False)
        self._hs_dist_slider.blockSignals(True)
        self._hs_dist_slider.setValue(int(preset.random_distance * 100))
        self._hs_dist_slider.blockSignals(False)
        self._hs_dist_spin.blockSignals(True)
        self._hs_dist_spin.setValue(preset.random_distance)
        self._hs_dist_spin.blockSignals(False)
        self._hs_jitter_slider.blockSignals(True)
        self._hs_jitter_slider.setValue(int(preset.random_jitter * 10))
        self._hs_jitter_slider.blockSignals(False)
        self._hs_jitter_spin.blockSignals(True)
        self._hs_jitter_spin.setValue(preset.random_jitter)
        self._hs_jitter_spin.blockSignals(False)
        self._hs_ep_disp_slider.blockSignals(True)
        self._hs_ep_disp_slider.setValue(int(preset.random_endpoint * 10))
        self._hs_ep_disp_slider.blockSignals(False)
        self._hs_ep_disp_spin.blockSignals(True)
        self._hs_ep_disp_spin.setValue(preset.random_endpoint)
        self._hs_ep_disp_spin.blockSignals(False)
        self._hs_offset_slider.blockSignals(True)
        self._hs_offset_slider.setValue(round(preset.random_offset / 0.5))
        self._hs_offset_slider.blockSignals(False)
        self._hs_offset_spin.blockSignals(True)
        self._hs_offset_spin.setValue(preset.random_offset)
        self._hs_offset_spin.blockSignals(False)
        self._hs_random_container.setEnabled(preset.random)

        # Taper
        self._hs_taper_cb.blockSignals(True)
        self._hs_taper_cb.setChecked(preset.taper)
        self._hs_taper_cb.blockSignals(False)
        self._hs_taper_slider.blockSignals(True)
        self._hs_taper_slider.setValue(int(preset.taper_length * 10))
        self._hs_taper_slider.blockSignals(False)
        self._hs_taper_spin.blockSignals(True)
        self._hs_taper_spin.setValue(preset.taper_length)
        self._hs_taper_spin.blockSignals(False)
        self._hs_taper_container.setEnabled(preset.taper)

        # Falloff
        self._fo_width_slider.blockSignals(True)
        self._fo_width_slider.setValue(int(preset.falloff_width * 2))
        self._fo_width_slider.blockSignals(False)
        self._fo_width_spin.blockSignals(True)
        self._fo_width_spin.setValue(preset.falloff_width)
        self._fo_width_spin.blockSignals(False)
        self._fo_amount_slider.blockSignals(True)
        self._fo_amount_slider.setValue(round(preset.falloff_amount * 100))
        self._fo_amount_slider.blockSignals(False)
        self._fo_amount_spin.blockSignals(True)
        self._fo_amount_spin.setValue(round(preset.falloff_amount * 100))
        self._fo_amount_spin.blockSignals(False)
        self._fo_random_slider.blockSignals(True)
        self._fo_random_slider.setValue(int(preset.falloff_random * 10))
        self._fo_random_slider.blockSignals(False)
        self._fo_random_spin.blockSignals(True)
        self._fo_random_spin.setValue(preset.falloff_random)
        self._fo_random_spin.blockSignals(False)

        # Teeth
        update_color_btn(self._teeth_color_btn, QColor(preset.teeth_color))
        self._teeth_count_spin.blockSignals(True)
        self._teeth_count_spin.setValue(preset.teeth_count)
        self._teeth_count_spin.blockSignals(False)
        self._teeth_count_slider.blockSignals(True)
        self._teeth_count_slider.setValue(int(preset.teeth_count))
        self._teeth_count_slider.blockSignals(False)
        self._teeth_size_slider.blockSignals(True)
        self._teeth_size_slider.setValue(int(preset.teeth_size * 2))
        self._teeth_size_slider.blockSignals(False)
        self._teeth_size_spin.blockSignals(True)
        self._teeth_size_spin.setValue(preset.teeth_size)
        self._teeth_size_spin.blockSignals(False)
        preset_len = getattr(preset, "teeth_length", 0.0)
        self._teeth_length_slider.blockSignals(True)
        self._teeth_length_slider.setValue(int(round(preset_len * 2)))
        self._teeth_length_slider.blockSignals(False)
        self._teeth_length_spin.blockSignals(True)
        self._teeth_length_spin.setValue(preset_len)
        self._teeth_length_spin.blockSignals(False)
        self._teeth_opacity_slider.blockSignals(True)
        self._teeth_opacity_slider.setValue(round(preset.teeth_opacity * 100))
        self._teeth_opacity_slider.blockSignals(False)
        self._teeth_opacity_spin.blockSignals(True)
        self._teeth_opacity_spin.setValue(round(preset.teeth_opacity * 100))
        self._teeth_opacity_spin.blockSignals(False)

        # Paint mode toggle
        pm_id = 0 if preset.paint_mode == "color" else 1
        self._hs_paint_mode_group.blockSignals(True)
        btn = self._hs_paint_mode_group.button(pm_id)
        if btn:
            btn.setChecked(True)
        self._hs_paint_mode_group.blockSignals(False)
        self._hs_color_group.setVisible(preset.paint_mode == "color")
        self._hs_texture_group.setVisible(preset.paint_mode == "texture")

        # Texture controls
        if preset.texture_id:
            self._hst_zoom_slider.blockSignals(True)
            self._hst_zoom_slider.setValue(int(preset.texture_zoom * 10))
            self._hst_zoom_slider.blockSignals(False)
            self._hst_zoom_spin.blockSignals(True)
            self._hst_zoom_spin.setValue(preset.texture_zoom)
            self._hst_zoom_spin.blockSignals(False)
            self._hst_rotation_slider.blockSignals(True)
            self._hst_rotation_slider.setValue(int(preset.texture_rotation))
            self._hst_rotation_slider.blockSignals(False)
            self._hst_rotation_spin.blockSignals(True)
            self._hst_rotation_spin.setValue(int(preset.texture_rotation))
            self._hst_rotation_spin.blockSignals(False)
            self._sync_hst_rot_buttons(int(preset.texture_rotation))
            # Update texture selection in browser
            self._hst_selected_texture = None
            for tex in self._hst_texture_catalog.textures:
                if tex.id == preset.texture_id:
                    self._hst_selected_texture = tex
                    break
            self._hst_update_selection()

        # Opacity
        self._hs_opacity_slider.blockSignals(True)
        self._hs_opacity_slider.setValue(round(preset.opacity * 100))
        self._hs_opacity_slider.blockSignals(False)
        self._hs_opacity_spin.blockSignals(True)
        self._hs_opacity_spin.setValue(round(preset.opacity * 100))
        self._hs_opacity_spin.blockSignals(False)

        # Outline Opacity
        self._hs_ol_opacity_slider.blockSignals(True)
        self._hs_ol_opacity_slider.setValue(round(preset.outline_opacity * 100))
        self._hs_ol_opacity_slider.blockSignals(False)
        self._hs_ol_opacity_spin.blockSignals(True)
        self._hs_ol_opacity_spin.setValue(round(preset.outline_opacity * 100))
        self._hs_ol_opacity_spin.blockSignals(False)

        # Hardness (soft outer edges)
        hrd_pct = int(round(float(getattr(preset, "hardness", 1.0)) * 100))
        self._hs_hardness_slider.blockSignals(True)
        self._hs_hardness_slider.setValue(hrd_pct)
        self._hs_hardness_slider.blockSignals(False)
        self._hs_hardness_spin.blockSignals(True)
        self._hs_hardness_spin.setValue(hrd_pct)
        self._hs_hardness_spin.blockSignals(False)

        # Gradient Type (Teeth / Lines) + sub-container visibility
        gt = getattr(preset, "gradient_type", "teeth")
        gt_id = 1 if gt == "lines" else 0
        self._gradient_type_group.blockSignals(True)
        gt_btn = self._gradient_type_group.button(gt_id)
        if gt_btn:
            gt_btn.setChecked(True)
        self._gradient_type_group.blockSignals(False)
        self._teeth_type_container.setVisible(gt == "teeth")
        self._lines_type_container.setVisible(gt == "lines")

        # Lines widgets
        update_color_btn(self._lines_color_btn, QColor(
            getattr(preset, "lines_color", "#000000")))
        self._lines_count_slider.blockSignals(True)
        self._lines_count_slider.setValue(int(getattr(preset, "lines_count", 10)))
        self._lines_count_slider.blockSignals(False)
        self._lines_count_spin.blockSignals(True)
        self._lines_count_spin.setValue(int(getattr(preset, "lines_count", 10)))
        self._lines_count_spin.blockSignals(False)
        self._lines_length_slider.blockSignals(True)
        self._lines_length_slider.setValue(int(round(float(getattr(preset, "lines_length", 6.0)) * 2)))
        self._lines_length_slider.blockSignals(False)
        self._lines_length_spin.blockSignals(True)
        self._lines_length_spin.setValue(float(getattr(preset, "lines_length", 6.0)))
        self._lines_length_spin.blockSignals(False)
        self._lines_width_slider.blockSignals(True)
        self._lines_width_slider.setValue(int(round(float(getattr(preset, "lines_width", 1.0)) * 10)))
        self._lines_width_slider.blockSignals(False)
        self._lines_width_spin.blockSignals(True)
        self._lines_width_spin.setValue(float(getattr(preset, "lines_width", 1.0)))
        self._lines_width_spin.blockSignals(False)
        self._lines_curve_slider.blockSignals(True)
        self._lines_curve_slider.setValue(int(round(float(getattr(preset, "lines_curve", 0.0)) * 100)))
        self._lines_curve_slider.blockSignals(False)
        self._lines_curve_spin.blockSignals(True)
        self._lines_curve_spin.setValue(float(getattr(preset, "lines_curve", 0.0)))
        self._lines_curve_spin.blockSignals(False)
        self._lines_bend_slider.blockSignals(True)
        self._lines_bend_slider.setValue(int(round(float(getattr(preset, "lines_bend", 0.0)) * 100)))
        self._lines_bend_slider.blockSignals(False)
        self._lines_bend_spin.blockSignals(True)
        self._lines_bend_spin.setValue(float(getattr(preset, "lines_bend", 0.0)))
        self._lines_bend_spin.blockSignals(False)
        self._lines_opacity_slider.blockSignals(True)
        self._lines_opacity_slider.setValue(int(round(float(getattr(preset, "lines_opacity", 1.0)) * 100)))
        self._lines_opacity_slider.blockSignals(False)
        self._lines_opacity_spin.blockSignals(True)
        self._lines_opacity_spin.setValue(int(round(float(getattr(preset, "lines_opacity", 1.0)) * 100)))
        self._lines_opacity_spin.blockSignals(False)

        self._hsp_update_preview()

    def _hsp_on_save(self) -> None:
        """Save current hexside tool settings as a named preset."""
        name, ok = QInputDialog.getText(
            self.dock, "Save Hexside Preset", "Preset name:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()

        # Check for overwrite
        existing = list_hexside_presets()
        if name in existing:
            reply = QMessageBox.question(
                self.dock, "Overwrite Preset",
                f"Preset '{name}' already exists. Overwrite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        preset = self._hsp_current_as_preset()
        preset.name = name
        save_hexside_preset(preset)
        self._hsp_refresh_combo()
        idx = self._hsp_combo.findText(name)
        if idx >= 0:
            self._hsp_combo.setCurrentIndex(idx)
        self._hsp_update_preview()
        self._hsp_sync_sidebar()

    def _hsp_on_delete(self) -> None:
        """Delete the selected hexside preset."""
        name = self._hsp_combo.currentText()
        if not name:
            return
        if is_builtin_hexside_preset(name):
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
        delete_hexside_preset(name)
        self._hsp_refresh_combo()
        self._hsp_update_preview()
        self._hsp_sync_sidebar()

    # --- Layer helper ---

    def _get_layer(self):
        if self._hexside_tool is None:
            return None
        return self._hexside_tool._get_active_hexside_layer()

    def _apply_layer_effect(self, **changes) -> None:
        layer = self._get_layer()
        if layer is None:
            return
        cmd = EditHexsideLayerEffectsCommand(layer, **changes)
        self._hexside_tool._command_stack.execute(cmd)

    # --- Shadow handlers ---

    def _on_hs_outline_above_toggled(self, checked: bool) -> None:
        self._apply_layer_effect(outline_above_effects=bool(checked))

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

    # --- Bevel & Emboss handlers ---

    def _on_bevel_toggled(self, checked: bool) -> None:
        self._bevel_container.setEnabled(checked)
        self._apply_layer_effect(bevel_enabled=checked)

    def _on_bevel_type(self, text: str) -> None:
        self._apply_layer_effect(bevel_type="inner" if text == "Inner" else "outer")

    def _on_bevel_angle_slider(self, val: int) -> None:
        self._bevel_angle_spin.blockSignals(True)
        self._bevel_angle_spin.setValue(val)
        self._bevel_angle_spin.blockSignals(False)
        self._apply_layer_effect(bevel_angle=float(val))

    def _on_bevel_angle_spin(self, val: int) -> None:
        self._bevel_angle_slider.blockSignals(True)
        self._bevel_angle_slider.setValue(val)
        self._bevel_angle_slider.blockSignals(False)
        self._apply_layer_effect(bevel_angle=float(val))

    def _on_bevel_size_slider(self, val: int) -> None:
        w = val / 2.0
        self._bevel_size_spin.blockSignals(True)
        self._bevel_size_spin.setValue(w)
        self._bevel_size_spin.blockSignals(False)
        self._apply_layer_effect(bevel_size=w)

    def _on_bevel_size_spin(self, val: float) -> None:
        self._bevel_size_slider.blockSignals(True)
        self._bevel_size_slider.setValue(int(val * 2))
        self._bevel_size_slider.blockSignals(False)
        self._apply_layer_effect(bevel_size=val)

    def _on_bevel_depth_slider(self, val: int) -> None:
        d = val / 100.0
        self._bevel_depth_spin.blockSignals(True)
        self._bevel_depth_spin.setValue(d)
        self._bevel_depth_spin.blockSignals(False)
        self._apply_layer_effect(bevel_depth=d)

    def _on_bevel_depth_spin(self, val: float) -> None:
        self._bevel_depth_slider.blockSignals(True)
        self._bevel_depth_slider.setValue(int(val * 100))
        self._bevel_depth_slider.blockSignals(False)
        self._apply_layer_effect(bevel_depth=val)

    def _on_bevel_hl_color(self) -> None:
        layer = self._get_layer()
        if layer is None:
            return
        old = QColor(layer.bevel_highlight_color)
        dlg = QColorDialog(old, self.dock.widget())
        if dlg.exec():
            update_color_btn(self._bevel_hl_color_btn, dlg.selectedColor())
            self._apply_layer_effect(
                bevel_highlight_color=dlg.selectedColor().name())

    def _on_bevel_hl_opacity(self, val: int) -> None:
        self._apply_layer_effect(bevel_highlight_opacity=val / 100.0)

    def _on_bevel_sh_color(self) -> None:
        layer = self._get_layer()
        if layer is None:
            return
        old = QColor(layer.bevel_shadow_color)
        dlg = QColorDialog(old, self.dock.widget())
        if dlg.exec():
            update_color_btn(self._bevel_sh_color_btn, dlg.selectedColor())
            self._apply_layer_effect(
                bevel_shadow_color=dlg.selectedColor().name())

    def _on_bevel_sh_opacity(self, val: int) -> None:
        self._apply_layer_effect(bevel_shadow_opacity=val / 100.0)

    # --- Structure handlers ---

    def _on_struct_toggled(self, checked: bool) -> None:
        self._struct_container.setEnabled(checked)
        self._apply_layer_effect(structure_enabled=checked)

    def _refresh_struct_tex_combo(self, layer=None) -> None:
        """Structure picker — sourced from the dedicated Pattern library
        (Edit > Edit Patterns…), NOT the Texture catalog."""
        from app.io.pattern_library import load_catalog as _load_patterns
        self._struct_tex_combo.blockSignals(True)
        self._struct_tex_combo.clear()
        self._struct_tex_combo.addItem("(None)", "")
        patterns = _load_patterns().patterns
        current_id = (layer.structure_pattern_id if layer else None) or ""
        idx = 0
        for i, pat in enumerate(patterns):
            self._struct_tex_combo.addItem(pat.display_name, pat.id)
            if pat.id == current_id:
                idx = i + 1
        self._struct_tex_combo.setCurrentIndex(idx)
        self._struct_tex_combo.blockSignals(False)

    def _on_struct_tex_changed(self, index: int) -> None:
        tex_id = self._struct_tex_combo.itemData(index) or None
        self._apply_layer_effect(structure_pattern_id=tex_id)

    def _on_struct_scale_slider(self, val: int) -> None:
        s = val / 100.0
        self._struct_scale_spin.blockSignals(True)
        self._struct_scale_spin.setValue(s)
        self._struct_scale_spin.blockSignals(False)
        self._apply_layer_effect(structure_scale=s)

    def _on_struct_scale_spin(self, val: float) -> None:
        self._struct_scale_slider.blockSignals(True)
        self._struct_scale_slider.setValue(int(val * 100))
        self._struct_scale_slider.blockSignals(False)
        self._apply_layer_effect(structure_scale=val)

    def _on_struct_depth_slider(self, val: int) -> None:
        self._struct_depth_spin.blockSignals(True)
        self._struct_depth_spin.setValue(val)
        self._struct_depth_spin.blockSignals(False)
        self._apply_layer_effect(structure_depth=float(val))

    def _on_struct_depth_spin(self, val: int) -> None:
        self._struct_depth_slider.blockSignals(True)
        self._struct_depth_slider.setValue(val)
        self._struct_depth_slider.blockSignals(False)
        self._apply_layer_effect(structure_depth=float(val))

    def _on_struct_invert(self, checked: bool) -> None:
        self._apply_layer_effect(structure_invert=checked)
