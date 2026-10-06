"""Shape tool options builder."""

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
    load_catalog as load_texture_catalog,
)
from app.panels.texture_manager_dialog import TextureManagerDialog
from app.panels.tool_options.helpers import update_color_btn
from app.panels.tool_options.sidebar_widgets import TextureBrowserSidebar
from app.commands.shape_commands import EditShapeCommand
from app.tools.shape_tool import ShapeTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class ShapeOptions:
    """Builds and manages the shape tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._shape_tool: ShapeTool | None = None
        self._texture_catalog = load_texture_catalog()
        self._texture_thumb_cache: dict[str, QPixmap] = {}

        # Fill palette state
        self._fill_current_palette: ColorPalette | None = None
        self._fill_palette_color_buttons: list[QPushButton] = []
        self._fill_selected_palette_idx: int = -1

        # Outline palette state
        self._outline_current_palette: ColorPalette | None = None
        self._outline_palette_color_buttons: list[QPushButton] = []
        self._outline_selected_palette_idx: int = -1

        # Fill texture browser
        self._fill_texture_sidebar: TextureBrowserSidebar | None = None
        self._fill_texture_browser_buttons: dict[str, QToolButton] = {}
        self._selected_fill_texture: LibraryTexture | None = None

        # Outline texture browser
        self._outline_texture_sidebar: TextureBrowserSidebar | None = None
        self._outline_texture_browser_buttons: dict[str, QToolButton] = {}
        self._selected_outline_texture: LibraryTexture | None = None

    def create(self, tool: ShapeTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._shape_tool = tool
        self._fill_texture_browser_buttons = {}
        self._outline_texture_browser_buttons = {}
        tool.on_selection_changed = self._on_selection_changed

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_btn_layout = QHBoxLayout()

        draw_btn = QPushButton("Draw")
        draw_btn.setCheckable(True)
        draw_btn.setChecked(tool.mode != "select")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")

        self._mode_group = QButtonGroup(widget)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(draw_btn, 0)
        self._mode_group.addButton(select_btn, 1)
        self._mode_group.idToggled.connect(self._on_mode_changed)

        mode_btn_layout.addWidget(draw_btn)
        mode_btn_layout.addWidget(select_btn)
        mode_btn_layout.addStretch()
        mode_gl.addLayout(mode_btn_layout)
        layout.addWidget(mode_group)

        # ===== Smoothness group =====
        sm_group = QGroupBox("Smoothness")
        sm_gl = QVBoxLayout(sm_group)
        sm_gl.setContentsMargins(6, 4, 6, 4)

        sm_row = QHBoxLayout()
        self._sm_slider = QSlider(Qt.Orientation.Horizontal)
        self._sm_slider.setRange(0, 100)
        self._sm_slider.setValue(int(tool.smoothness * 100))
        self._sm_slider.valueChanged.connect(self._on_smoothness_slider)
        sm_row.addWidget(self._sm_slider, stretch=1)
        self._sm_spin = QDoubleSpinBox()
        self._sm_spin.setRange(0.0, 1.0)
        self._sm_spin.setSingleStep(0.05)
        self._sm_spin.setDecimals(2)
        self._sm_spin.setValue(tool.smoothness)
        self._sm_spin.setFixedWidth(65)
        self._sm_spin.valueChanged.connect(self._on_smoothness_spin)
        sm_row.addWidget(self._sm_spin)
        sm_gl.addLayout(sm_row)
        layout.addWidget(sm_group)

        # ===== Opacity group =====
        opacity_group = QGroupBox("Opacity")
        opacity_gl = QVBoxLayout(opacity_group)
        opacity_gl.setContentsMargins(6, 4, 6, 4)

        opacity_row = QHBoxLayout()
        self._opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._opacity_slider.setRange(0, 100)
        self._opacity_slider.setValue(round(tool.opacity * 100))
        self._opacity_slider.valueChanged.connect(self._on_opacity_slider)
        opacity_row.addWidget(self._opacity_slider, stretch=1)
        self._opacity_spin = QSpinBox()
        self._opacity_spin.setRange(0, 100)
        self._opacity_spin.setSuffix("%")
        self._opacity_spin.setValue(round(tool.opacity * 100))
        self._opacity_spin.setFixedWidth(60)
        self._opacity_spin.valueChanged.connect(self._on_opacity_spin)
        opacity_row.addWidget(self._opacity_spin)
        opacity_gl.addLayout(opacity_row)
        layout.addWidget(opacity_group)

        # ===== Fill group =====
        fill_group = QGroupBox("Fill")
        fill_gl = QVBoxLayout(fill_group)
        fill_gl.setContentsMargins(6, 4, 6, 4)

        # Fill paint mode (Color | Texture)
        is_fill_texture = bool(tool.fill_texture_id)
        fill_pm_group = QGroupBox("Paint Mode")
        fill_pm_gl = QVBoxLayout(fill_pm_group)
        fill_pm_gl.setContentsMargins(6, 4, 6, 4)
        fill_pm_btn_layout = QHBoxLayout()
        fill_pm_color_btn = QPushButton("Color")
        fill_pm_color_btn.setCheckable(True)
        fill_pm_color_btn.setChecked(not is_fill_texture)
        fill_pm_texture_btn = QPushButton("Texture")
        fill_pm_texture_btn.setCheckable(True)
        fill_pm_texture_btn.setChecked(is_fill_texture)
        self._fill_pm_group = QButtonGroup(widget)
        self._fill_pm_group.setExclusive(True)
        self._fill_pm_group.addButton(fill_pm_color_btn, 0)
        self._fill_pm_group.addButton(fill_pm_texture_btn, 1)
        self._fill_pm_group.idToggled.connect(self._on_fill_pm_changed)
        fill_pm_btn_layout.addWidget(fill_pm_color_btn)
        fill_pm_btn_layout.addWidget(fill_pm_texture_btn)
        fill_pm_btn_layout.addStretch()
        fill_pm_gl.addLayout(fill_pm_btn_layout)
        fill_gl.addWidget(fill_pm_group)

        # Fill Color section
        self._fill_color_group = QGroupBox("Color")
        fill_color_gl = QVBoxLayout(self._fill_color_group)
        fill_color_gl.setContentsMargins(6, 4, 6, 4)
        fill_color_row = QHBoxLayout()
        fill_color_row.addWidget(QLabel("Color:"))
        self._fill_color_btn = QPushButton()
        self._fill_color_btn.setFixedSize(40, 25)
        update_color_btn(self._fill_color_btn, QColor(tool.fill_color))
        self._fill_color_btn.clicked.connect(self._on_fill_color_pick)
        fill_color_row.addWidget(self._fill_color_btn)
        fill_color_row.addStretch()
        fill_color_gl.addLayout(fill_color_row)
        fill_sep = QFrame()
        fill_sep.setFrameShape(QFrame.Shape.HLine)
        fill_sep.setFrameShadow(QFrame.Shadow.Sunken)
        fill_color_gl.addWidget(fill_sep)
        self._fill_palette_combo = QComboBox()
        fill_color_gl.addWidget(self._fill_palette_combo)
        self._fill_color_grid_widget = QWidget()
        self._fill_color_grid_layout = QGridLayout(self._fill_color_grid_widget)
        self._fill_color_grid_layout.setSpacing(3)
        self._fill_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        fill_color_gl.addWidget(self._fill_color_grid_widget)
        fill_gl.addWidget(self._fill_color_group)

        # Fill Texture section
        self._fill_texture_group = QGroupBox("Texture")
        fill_tex_gl = QVBoxLayout(self._fill_texture_group)
        fill_tex_gl.setContentsMargins(6, 4, 6, 4)
        self._build_texture_browser_section(
            fill_tex_gl,
            prefix="fill",
            on_filter=self._on_fill_tex_filter_changed,
            on_expand=self._on_fill_tex_expand,
        )
        # Fill Texture zoom + rotation
        fill_tex_gl.addWidget(QLabel("Zoom:"))
        fill_tex_zoom_row = QHBoxLayout()
        self._fill_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_zoom_slider.setRange(1, 100)
        self._fill_tex_zoom_slider.setValue(int(tool.fill_texture_zoom * 10))
        self._fill_tex_zoom_slider.valueChanged.connect(self._on_fill_tex_zoom_slider)
        fill_tex_zoom_row.addWidget(self._fill_tex_zoom_slider, stretch=1)
        self._fill_tex_zoom_spin = QDoubleSpinBox()
        self._fill_tex_zoom_spin.setRange(0.1, 10.0)
        self._fill_tex_zoom_spin.setSingleStep(0.1)
        self._fill_tex_zoom_spin.setDecimals(2)
        self._fill_tex_zoom_spin.setSuffix("x")
        self._fill_tex_zoom_spin.setValue(tool.fill_texture_zoom)
        self._fill_tex_zoom_spin.setFixedWidth(70)
        self._fill_tex_zoom_spin.valueChanged.connect(self._on_fill_tex_zoom_spin)
        fill_tex_zoom_row.addWidget(self._fill_tex_zoom_spin)
        fill_tex_gl.addLayout(fill_tex_zoom_row)

        fill_tex_gl.addWidget(QLabel("Rotation:"))
        fill_tex_rot_row = QHBoxLayout()
        self._fill_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_rot_slider.setRange(0, 359)
        self._fill_tex_rot_slider.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_slider.valueChanged.connect(self._on_fill_tex_rot_slider)
        fill_tex_rot_row.addWidget(self._fill_tex_rot_slider, stretch=1)
        self._fill_tex_rot_spin = QSpinBox()
        self._fill_tex_rot_spin.setRange(0, 359)
        self._fill_tex_rot_spin.setSuffix("°")
        self._fill_tex_rot_spin.setWrapping(True)
        self._fill_tex_rot_spin.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_spin.setFixedWidth(60)
        self._fill_tex_rot_spin.valueChanged.connect(self._on_fill_tex_rot_spin)
        fill_tex_rot_row.addWidget(self._fill_tex_rot_spin)
        fill_tex_gl.addLayout(fill_tex_rot_row)
        fill_gl.addWidget(self._fill_texture_group)

        self._fill_color_group.setVisible(not is_fill_texture)
        self._fill_texture_group.setVisible(is_fill_texture)

        # Fill opacity
        fill_gl.addWidget(QLabel("Fill Opacity:"))
        fill_op_row = QHBoxLayout()
        self._fill_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_opacity_slider.setRange(0, 100)
        self._fill_opacity_slider.setValue(round(tool.fill_opacity * 100))
        self._fill_opacity_slider.valueChanged.connect(self._on_fill_opacity_slider)
        fill_op_row.addWidget(self._fill_opacity_slider, stretch=1)
        self._fill_opacity_spin = QSpinBox()
        self._fill_opacity_spin.setRange(0, 100)
        self._fill_opacity_spin.setSuffix("%")
        self._fill_opacity_spin.setValue(round(tool.fill_opacity * 100))
        self._fill_opacity_spin.setFixedWidth(60)
        self._fill_opacity_spin.valueChanged.connect(self._on_fill_opacity_spin)
        fill_op_row.addWidget(self._fill_opacity_spin)
        fill_gl.addLayout(fill_op_row)

        layout.addWidget(fill_group)

        # ===== Outline group =====
        outline_group = QGroupBox("Outline")
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)

        self._outline_cb = QCheckBox("Enable Outline")
        self._outline_cb.setChecked(tool.outline_enabled)
        self._outline_cb.toggled.connect(self._on_outline_toggled)
        outline_gl.addWidget(self._outline_cb)

        self._outline_container = QWidget()
        oc_layout = QVBoxLayout(self._outline_container)
        oc_layout.setContentsMargins(0, 0, 0, 0)

        # Outline paint mode (Color | Texture)
        is_outline_texture = bool(tool.outline_texture_id)
        outline_pm_group = QGroupBox("Paint Mode")
        outline_pm_gl = QVBoxLayout(outline_pm_group)
        outline_pm_gl.setContentsMargins(6, 4, 6, 4)
        outline_pm_btn_layout = QHBoxLayout()
        outline_pm_color_btn = QPushButton("Color")
        outline_pm_color_btn.setCheckable(True)
        outline_pm_color_btn.setChecked(not is_outline_texture)
        outline_pm_texture_btn = QPushButton("Texture")
        outline_pm_texture_btn.setCheckable(True)
        outline_pm_texture_btn.setChecked(is_outline_texture)
        self._outline_pm_group = QButtonGroup(widget)
        self._outline_pm_group.setExclusive(True)
        self._outline_pm_group.addButton(outline_pm_color_btn, 0)
        self._outline_pm_group.addButton(outline_pm_texture_btn, 1)
        self._outline_pm_group.idToggled.connect(self._on_outline_pm_changed)
        outline_pm_btn_layout.addWidget(outline_pm_color_btn)
        outline_pm_btn_layout.addWidget(outline_pm_texture_btn)
        outline_pm_btn_layout.addStretch()
        outline_pm_gl.addLayout(outline_pm_btn_layout)
        oc_layout.addWidget(outline_pm_group)

        # Outline Color section
        self._outline_color_group = QGroupBox("Color")
        outline_color_gl = QVBoxLayout(self._outline_color_group)
        outline_color_gl.setContentsMargins(6, 4, 6, 4)
        outline_color_row = QHBoxLayout()
        outline_color_row.addWidget(QLabel("Color:"))
        self._outline_color_btn = QPushButton()
        self._outline_color_btn.setFixedSize(40, 25)
        update_color_btn(self._outline_color_btn, QColor(tool.outline_color))
        self._outline_color_btn.clicked.connect(self._on_outline_color_pick)
        outline_color_row.addWidget(self._outline_color_btn)
        outline_color_row.addStretch()
        outline_color_gl.addLayout(outline_color_row)
        outline_sep = QFrame()
        outline_sep.setFrameShape(QFrame.Shape.HLine)
        outline_sep.setFrameShadow(QFrame.Shadow.Sunken)
        outline_color_gl.addWidget(outline_sep)
        self._outline_palette_combo = QComboBox()
        outline_color_gl.addWidget(self._outline_palette_combo)
        self._outline_color_grid_widget = QWidget()
        self._outline_color_grid_layout = QGridLayout(self._outline_color_grid_widget)
        self._outline_color_grid_layout.setSpacing(3)
        self._outline_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        outline_color_gl.addWidget(self._outline_color_grid_widget)
        oc_layout.addWidget(self._outline_color_group)

        # Outline Texture section
        self._outline_texture_group = QGroupBox("Texture")
        outline_tex_gl = QVBoxLayout(self._outline_texture_group)
        outline_tex_gl.setContentsMargins(6, 4, 6, 4)
        self._build_texture_browser_section(
            outline_tex_gl,
            prefix="outline",
            on_filter=self._on_outline_tex_filter_changed,
            on_expand=self._on_outline_tex_expand,
        )
        outline_tex_gl.addWidget(QLabel("Zoom:"))
        outline_tex_zoom_row = QHBoxLayout()
        self._outline_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_tex_zoom_slider.setRange(1, 100)
        self._outline_tex_zoom_slider.setValue(int(tool.outline_texture_zoom * 10))
        self._outline_tex_zoom_slider.valueChanged.connect(self._on_outline_tex_zoom_slider)
        outline_tex_zoom_row.addWidget(self._outline_tex_zoom_slider, stretch=1)
        self._outline_tex_zoom_spin = QDoubleSpinBox()
        self._outline_tex_zoom_spin.setRange(0.1, 10.0)
        self._outline_tex_zoom_spin.setSingleStep(0.1)
        self._outline_tex_zoom_spin.setDecimals(2)
        self._outline_tex_zoom_spin.setSuffix("x")
        self._outline_tex_zoom_spin.setValue(tool.outline_texture_zoom)
        self._outline_tex_zoom_spin.setFixedWidth(70)
        self._outline_tex_zoom_spin.valueChanged.connect(self._on_outline_tex_zoom_spin)
        outline_tex_zoom_row.addWidget(self._outline_tex_zoom_spin)
        outline_tex_gl.addLayout(outline_tex_zoom_row)

        outline_tex_gl.addWidget(QLabel("Rotation:"))
        outline_tex_rot_row = QHBoxLayout()
        self._outline_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_tex_rot_slider.setRange(0, 359)
        self._outline_tex_rot_slider.setValue(int(tool.outline_texture_rotation))
        self._outline_tex_rot_slider.valueChanged.connect(self._on_outline_tex_rot_slider)
        outline_tex_rot_row.addWidget(self._outline_tex_rot_slider, stretch=1)
        self._outline_tex_rot_spin = QSpinBox()
        self._outline_tex_rot_spin.setRange(0, 359)
        self._outline_tex_rot_spin.setSuffix("°")
        self._outline_tex_rot_spin.setWrapping(True)
        self._outline_tex_rot_spin.setValue(int(tool.outline_texture_rotation))
        self._outline_tex_rot_spin.setFixedWidth(60)
        self._outline_tex_rot_spin.valueChanged.connect(self._on_outline_tex_rot_spin)
        outline_tex_rot_row.addWidget(self._outline_tex_rot_spin)
        outline_tex_gl.addLayout(outline_tex_rot_row)
        oc_layout.addWidget(self._outline_texture_group)

        self._outline_color_group.setVisible(not is_outline_texture)
        self._outline_texture_group.setVisible(is_outline_texture)

        # Outline width
        oc_layout.addWidget(QLabel("Width:"))
        outline_w_row = QHBoxLayout()
        self._outline_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_width_slider.setRange(1, 200)
        self._outline_width_slider.setValue(int(tool.outline_width * 2))
        self._outline_width_slider.valueChanged.connect(self._on_outline_width_slider)
        outline_w_row.addWidget(self._outline_width_slider, stretch=1)
        self._outline_width_spin = QDoubleSpinBox()
        self._outline_width_spin.setRange(0.5, 100.0)
        self._outline_width_spin.setSingleStep(0.5)
        self._outline_width_spin.setValue(tool.outline_width)
        self._outline_width_spin.setFixedWidth(65)
        self._outline_width_spin.valueChanged.connect(self._on_outline_width_spin)
        outline_w_row.addWidget(self._outline_width_spin)
        oc_layout.addLayout(outline_w_row)

        self._outline_container.setEnabled(tool.outline_enabled)
        outline_gl.addWidget(self._outline_container)
        layout.addWidget(outline_group)

        # Initialize texture browsers
        self._rebuild_fill_texture_browser()
        self._rebuild_outline_texture_browser()

        # Initialize palettes
        ensure_default_palette()
        self._fill_refresh_palette_combo()
        self._fill_palette_combo.currentTextChanged.connect(self._fill_on_palette_changed)
        idx = self._fill_palette_combo.findText("Default")
        if idx >= 0:
            self._fill_palette_combo.setCurrentIndex(idx)
        else:
            self._fill_on_palette_changed(self._fill_palette_combo.currentText())

        self._outline_refresh_palette_combo()
        self._outline_palette_combo.currentTextChanged.connect(self._outline_on_palette_changed)
        idx2 = self._outline_palette_combo.findText("Default")
        if idx2 >= 0:
            self._outline_palette_combo.setCurrentIndex(idx2)
        else:
            self._outline_on_palette_changed(self._outline_palette_combo.currentText())

        return widget

    # --- Texture browser section builder ---

    def _build_texture_browser_section(
        self, parent_layout, prefix: str,
        on_filter, on_expand,
    ) -> None:
        """Add Game/Category/Search + thumbnail grid + Expand button to parent_layout."""
        game_row = QHBoxLayout()
        game_row.addWidget(QLabel("Game:"))
        game_combo = QComboBox()
        game_combo.setMinimumWidth(80)
        game_combo.currentTextChanged.connect(on_filter)
        game_row.addWidget(game_combo, stretch=1)
        parent_layout.addLayout(game_row)
        setattr(self, f"_{prefix}_tex_game_combo", game_combo)

        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Category:"))
        cat_combo = QComboBox()
        cat_combo.setMinimumWidth(80)
        cat_combo.currentTextChanged.connect(on_filter)
        cat_row.addWidget(cat_combo, stretch=1)
        parent_layout.addLayout(cat_row)
        setattr(self, f"_{prefix}_tex_cat_combo", cat_combo)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        search_edit = QLineEdit()
        search_edit.setPlaceholderText("Filter by name...")
        search_edit.textChanged.connect(on_filter)
        search_row.addWidget(search_edit, stretch=1)
        parent_layout.addLayout(search_row)
        setattr(self, f"_{prefix}_tex_search_edit", search_edit)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(80)
        scroll.setMaximumHeight(200)
        grid_container = QWidget()
        grid_layout = QGridLayout(grid_container)
        grid_layout.setSpacing(4)
        grid_layout.setContentsMargins(2, 2, 2, 2)
        scroll.setWidget(grid_container)
        parent_layout.addWidget(scroll)
        setattr(self, f"_{prefix}_tex_scroll", scroll)
        setattr(self, f"_{prefix}_tex_grid_layout", grid_layout)

        btn_row = QHBoxLayout()
        mgr_btn = QPushButton("Manager...")
        mgr_btn.clicked.connect(self._on_open_texture_manager)
        btn_row.addWidget(mgr_btn)
        expand_btn = QPushButton("Expand")
        expand_btn.setCheckable(True)
        expand_btn.clicked.connect(on_expand)
        btn_row.addWidget(expand_btn)
        parent_layout.addLayout(btn_row)
        setattr(self, f"_{prefix}_tex_expand_btn", expand_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        parent_layout.addWidget(sep)

    # --- Selection sync ---

    def _on_selection_changed(self, obj) -> None:
        if obj:
            self._sync_widgets_from_object(obj)

    def _sync_widgets_from_object(self, obj) -> None:
        tool = self._shape_tool
        if tool is None:
            return

        tool.smoothness = obj.smoothness
        tool.fill_color = obj.fill_color
        tool.fill_texture_id = obj.fill_texture_id
        tool.fill_texture_zoom = obj.fill_texture_zoom
        tool.fill_texture_rotation = obj.fill_texture_rotation
        tool.fill_opacity = obj.fill_opacity
        tool.outline_enabled = obj.outline_enabled
        tool.outline_color = obj.outline_color
        tool.outline_width = obj.outline_width
        tool.outline_texture_id = obj.outline_texture_id
        tool.outline_texture_zoom = obj.outline_texture_zoom
        tool.outline_texture_rotation = obj.outline_texture_rotation
        tool.opacity = obj.opacity

        # Smoothness
        self._sm_slider.blockSignals(True)
        self._sm_slider.setValue(int(obj.smoothness * 100))
        self._sm_slider.blockSignals(False)
        self._sm_spin.blockSignals(True)
        self._sm_spin.setValue(obj.smoothness)
        self._sm_spin.blockSignals(False)

        # Opacity
        self._opacity_slider.blockSignals(True)
        self._opacity_slider.setValue(round(obj.opacity * 100))
        self._opacity_slider.blockSignals(False)
        self._opacity_spin.blockSignals(True)
        self._opacity_spin.setValue(round(obj.opacity * 100))
        self._opacity_spin.blockSignals(False)

        # Fill paint mode
        is_fill_tex = bool(obj.fill_texture_id)
        self._fill_pm_group.blockSignals(True)
        btn = self._fill_pm_group.button(1 if is_fill_tex else 0)
        if btn:
            btn.setChecked(True)
        self._fill_pm_group.blockSignals(False)
        self._fill_color_group.setVisible(not is_fill_tex)
        self._fill_texture_group.setVisible(is_fill_tex)
        update_color_btn(self._fill_color_btn, QColor(obj.fill_color))

        # Fill texture zoom/rot
        self._fill_tex_zoom_slider.blockSignals(True)
        self._fill_tex_zoom_slider.setValue(int(obj.fill_texture_zoom * 10))
        self._fill_tex_zoom_slider.blockSignals(False)
        self._fill_tex_zoom_spin.blockSignals(True)
        self._fill_tex_zoom_spin.setValue(obj.fill_texture_zoom)
        self._fill_tex_zoom_spin.blockSignals(False)
        self._fill_tex_rot_slider.blockSignals(True)
        self._fill_tex_rot_slider.setValue(int(obj.fill_texture_rotation))
        self._fill_tex_rot_slider.blockSignals(False)
        self._fill_tex_rot_spin.blockSignals(True)
        self._fill_tex_rot_spin.setValue(int(obj.fill_texture_rotation))
        self._fill_tex_rot_spin.blockSignals(False)

        # Fill opacity
        self._fill_opacity_slider.blockSignals(True)
        self._fill_opacity_slider.setValue(round(obj.fill_opacity * 100))
        self._fill_opacity_slider.blockSignals(False)
        self._fill_opacity_spin.blockSignals(True)
        self._fill_opacity_spin.setValue(round(obj.fill_opacity * 100))
        self._fill_opacity_spin.blockSignals(False)

        # Outline
        self._outline_cb.blockSignals(True)
        self._outline_cb.setChecked(obj.outline_enabled)
        self._outline_cb.blockSignals(False)
        self._outline_container.setEnabled(obj.outline_enabled)

        is_outline_tex = bool(obj.outline_texture_id)
        self._outline_pm_group.blockSignals(True)
        btn2 = self._outline_pm_group.button(1 if is_outline_tex else 0)
        if btn2:
            btn2.setChecked(True)
        self._outline_pm_group.blockSignals(False)
        self._outline_color_group.setVisible(not is_outline_tex)
        self._outline_texture_group.setVisible(is_outline_tex)
        update_color_btn(self._outline_color_btn, QColor(obj.outline_color))

        self._outline_width_slider.blockSignals(True)
        self._outline_width_slider.setValue(int(obj.outline_width * 2))
        self._outline_width_slider.blockSignals(False)
        self._outline_width_spin.blockSignals(True)
        self._outline_width_spin.setValue(obj.outline_width)
        self._outline_width_spin.blockSignals(False)

        self._outline_tex_zoom_slider.blockSignals(True)
        self._outline_tex_zoom_slider.setValue(int(obj.outline_texture_zoom * 10))
        self._outline_tex_zoom_slider.blockSignals(False)
        self._outline_tex_zoom_spin.blockSignals(True)
        self._outline_tex_zoom_spin.setValue(obj.outline_texture_zoom)
        self._outline_tex_zoom_spin.blockSignals(False)
        self._outline_tex_rot_slider.blockSignals(True)
        self._outline_tex_rot_slider.setValue(int(obj.outline_texture_rotation))
        self._outline_tex_rot_slider.blockSignals(False)
        self._outline_tex_rot_spin.blockSignals(True)
        self._outline_tex_rot_spin.setValue(int(obj.outline_texture_rotation))
        self._outline_tex_rot_spin.blockSignals(False)

    def _apply_to_selected(self, **changes) -> None:
        if (self._shape_tool and self._shape_tool.mode == "select"
                and self._shape_tool._selected is not None):
            from app.layers.shape_layer import ShapeLayer
            layer = self._shape_tool._get_active_layer()
            if layer:
                cmd = EditShapeCommand(layer, self._shape_tool._selected, **changes)
                self._shape_tool._command_stack.execute(cmd)

    # --- Mode ---

    def _on_mode_changed(self, button_id: int, checked: bool) -> None:
        if checked and self._shape_tool:
            self._shape_tool.mode = "draw" if button_id == 0 else "select"
            self._shape_tool._selected = None
            self._shape_tool._is_drawing = False
            self._shape_tool._current_points = []
            self._shape_tool._notify_selection()
            self.dock._tool_manager.notify_cursor_changed()

    # --- Smoothness ---

    def _on_smoothness_slider(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.smoothness = real_val
        self._sm_spin.blockSignals(True)
        self._sm_spin.setValue(real_val)
        self._sm_spin.blockSignals(False)
        self._apply_to_selected(smoothness=real_val)

    def _on_smoothness_spin(self, value: float) -> None:
        if self._shape_tool:
            self._shape_tool.smoothness = value
        self._sm_slider.blockSignals(True)
        self._sm_slider.setValue(int(value * 100))
        self._sm_slider.blockSignals(False)
        self._apply_to_selected(smoothness=value)

    # --- Opacity ---

    def _on_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.opacity = real_val
        self._opacity_spin.blockSignals(True)
        self._opacity_spin.setValue(value)
        self._opacity_spin.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    def _on_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.opacity = real_val
        self._opacity_slider.blockSignals(True)
        self._opacity_slider.setValue(value)
        self._opacity_slider.blockSignals(False)
        self._apply_to_selected(opacity=real_val)

    # --- Fill paint mode ---

    def _on_fill_pm_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not self._shape_tool:
            return
        is_texture = button_id == 1
        self._fill_color_group.setVisible(not is_texture)
        self._fill_texture_group.setVisible(is_texture)
        if not is_texture:
            self._shape_tool.fill_texture_id = ""
            self._apply_to_selected(fill_texture_id="")

    # --- Fill color ---

    def _on_fill_color_pick(self) -> None:
        if not self._shape_tool:
            return
        color = QColorDialog.getColor(
            QColor(self._shape_tool.fill_color), self.dock, "Pick Fill Color",
        )
        if color.isValid():
            self._shape_tool.fill_color = color.name()
            update_color_btn(self._fill_color_btn, color)
            self._apply_to_selected(fill_color=color.name())

    # --- Fill opacity ---

    def _on_fill_opacity_slider(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.fill_opacity = real_val
        self._fill_opacity_spin.blockSignals(True)
        self._fill_opacity_spin.setValue(value)
        self._fill_opacity_spin.blockSignals(False)
        self._apply_to_selected(fill_opacity=real_val)

    def _on_fill_opacity_spin(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.fill_opacity = real_val
        self._fill_opacity_slider.blockSignals(True)
        self._fill_opacity_slider.setValue(value)
        self._fill_opacity_slider.blockSignals(False)
        self._apply_to_selected(fill_opacity=real_val)

    # --- Fill texture ---

    def _on_fill_tex_filter_changed(self) -> None:
        self._rebuild_fill_texture_browser()

    def _on_fill_tex_zoom_slider(self, value: int) -> None:
        real_val = value / 10.0
        if self._shape_tool:
            self._shape_tool.fill_texture_zoom = real_val
        self._fill_tex_zoom_spin.blockSignals(True)
        self._fill_tex_zoom_spin.setValue(real_val)
        self._fill_tex_zoom_spin.blockSignals(False)
        self._apply_to_selected(fill_texture_zoom=real_val)

    def _on_fill_tex_zoom_spin(self, value: float) -> None:
        if self._shape_tool:
            self._shape_tool.fill_texture_zoom = value
        self._fill_tex_zoom_slider.blockSignals(True)
        self._fill_tex_zoom_slider.setValue(int(value * 10))
        self._fill_tex_zoom_slider.blockSignals(False)
        self._apply_to_selected(fill_texture_zoom=value)

    def _on_fill_tex_rot_slider(self, value: int) -> None:
        if self._shape_tool:
            self._shape_tool.fill_texture_rotation = float(value)
        self._fill_tex_rot_spin.blockSignals(True)
        self._fill_tex_rot_spin.setValue(value)
        self._fill_tex_rot_spin.blockSignals(False)
        self._apply_to_selected(fill_texture_rotation=float(value))

    def _on_fill_tex_rot_spin(self, value: int) -> None:
        if self._shape_tool:
            self._shape_tool.fill_texture_rotation = float(value)
        self._fill_tex_rot_slider.blockSignals(True)
        self._fill_tex_rot_slider.setValue(value)
        self._fill_tex_rot_slider.blockSignals(False)
        self._apply_to_selected(fill_texture_rotation=float(value))

    def _on_fill_tex_expand(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._fill_texture_sidebar:
                self._fill_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._fill_texture_sidebar.texture_clicked.connect(
                    self._on_fill_tex_sidebar_clicked,
                )
                self._fill_texture_sidebar.closed.connect(self._on_fill_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._fill_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._fill_texture_sidebar, Qt.Orientation.Horizontal)
            filtered = self._filtered_textures("fill")
            selected_id = self._selected_fill_texture.id if self._selected_fill_texture else None
            self._fill_texture_sidebar.set_textures(filtered, selected_id)
            self._fill_texture_sidebar.show()
        else:
            if self._fill_texture_sidebar:
                self._fill_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _on_fill_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_fill_texture_clicked(tex)

    def _on_fill_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_fill_tex_expand_btn"):
                self._fill_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_fill_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_fill_texture = tex
        if self._shape_tool:
            self._shape_tool.fill_texture_id = tex.id
        self._update_fill_texture_selection()
        self._apply_to_selected(fill_texture_id=tex.id)

    def _update_fill_texture_selection(self) -> None:
        for tex_id, btn in self._fill_texture_browser_buttons.items():
            if self._selected_fill_texture and tex_id == self._selected_fill_texture.id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    # --- Outline ---

    def _on_outline_toggled(self, checked: bool) -> None:
        if self._shape_tool:
            self._shape_tool.outline_enabled = checked
        self._outline_container.setEnabled(checked)
        self._apply_to_selected(outline_enabled=checked)

    def _on_outline_pm_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not self._shape_tool:
            return
        is_texture = button_id == 1
        self._outline_color_group.setVisible(not is_texture)
        self._outline_texture_group.setVisible(is_texture)
        if not is_texture:
            self._shape_tool.outline_texture_id = ""
            self._apply_to_selected(outline_texture_id="")

    def _on_outline_color_pick(self) -> None:
        if not self._shape_tool:
            return
        color = QColorDialog.getColor(
            QColor(self._shape_tool.outline_color), self.dock, "Pick Outline Color",
        )
        if color.isValid():
            self._shape_tool.outline_color = color.name()
            update_color_btn(self._outline_color_btn, color)
            self._apply_to_selected(outline_color=color.name())

    def _on_outline_width_slider(self, value: int) -> None:
        real_val = value / 2.0
        if self._shape_tool:
            self._shape_tool.outline_width = real_val
        self._outline_width_spin.blockSignals(True)
        self._outline_width_spin.setValue(real_val)
        self._outline_width_spin.blockSignals(False)
        self._apply_to_selected(outline_width=real_val)

    def _on_outline_width_spin(self, value: float) -> None:
        if self._shape_tool:
            self._shape_tool.outline_width = value
        self._outline_width_slider.blockSignals(True)
        self._outline_width_slider.setValue(int(value * 2))
        self._outline_width_slider.blockSignals(False)
        self._apply_to_selected(outline_width=value)

    # --- Outline texture ---

    def _on_outline_tex_filter_changed(self) -> None:
        self._rebuild_outline_texture_browser()

    def _on_outline_tex_zoom_slider(self, value: int) -> None:
        real_val = value / 10.0
        if self._shape_tool:
            self._shape_tool.outline_texture_zoom = real_val
        self._outline_tex_zoom_spin.blockSignals(True)
        self._outline_tex_zoom_spin.setValue(real_val)
        self._outline_tex_zoom_spin.blockSignals(False)
        self._apply_to_selected(outline_texture_zoom=real_val)

    def _on_outline_tex_zoom_spin(self, value: float) -> None:
        if self._shape_tool:
            self._shape_tool.outline_texture_zoom = value
        self._outline_tex_zoom_slider.blockSignals(True)
        self._outline_tex_zoom_slider.setValue(int(value * 10))
        self._outline_tex_zoom_slider.blockSignals(False)
        self._apply_to_selected(outline_texture_zoom=value)

    def _on_outline_tex_rot_slider(self, value: int) -> None:
        if self._shape_tool:
            self._shape_tool.outline_texture_rotation = float(value)
        self._outline_tex_rot_spin.blockSignals(True)
        self._outline_tex_rot_spin.setValue(value)
        self._outline_tex_rot_spin.blockSignals(False)
        self._apply_to_selected(outline_texture_rotation=float(value))

    def _on_outline_tex_rot_spin(self, value: int) -> None:
        if self._shape_tool:
            self._shape_tool.outline_texture_rotation = float(value)
        self._outline_tex_rot_slider.blockSignals(True)
        self._outline_tex_rot_slider.setValue(value)
        self._outline_tex_rot_slider.blockSignals(False)
        self._apply_to_selected(outline_texture_rotation=float(value))

    def _on_outline_tex_expand(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._outline_texture_sidebar:
                self._outline_texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._outline_texture_sidebar.texture_clicked.connect(
                    self._on_outline_tex_sidebar_clicked,
                )
                self._outline_texture_sidebar.closed.connect(self._on_outline_tex_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._outline_texture_sidebar)
                main_win.splitDockWidget(self.dock, self._outline_texture_sidebar, Qt.Orientation.Horizontal)
            filtered = self._filtered_textures("outline")
            selected_id = self._selected_outline_texture.id if self._selected_outline_texture else None
            self._outline_texture_sidebar.set_textures(filtered, selected_id)
            self._outline_texture_sidebar.show()
        else:
            if self._outline_texture_sidebar:
                self._outline_texture_sidebar.hide()
            self.dock._restore_panel_width()

    def _on_outline_tex_sidebar_clicked(self, tex: LibraryTexture) -> None:
        self._on_outline_texture_clicked(tex)

    def _on_outline_tex_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_outline_tex_expand_btn"):
                self._outline_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_outline_texture_clicked(self, tex: LibraryTexture) -> None:
        self._selected_outline_texture = tex
        if self._shape_tool:
            self._shape_tool.outline_texture_id = tex.id
        self._update_outline_texture_selection()
        self._apply_to_selected(outline_texture_id=tex.id)

    def _update_outline_texture_selection(self) -> None:
        for tex_id, btn in self._outline_texture_browser_buttons.items():
            if self._selected_outline_texture and tex_id == self._selected_outline_texture.id:
                btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
            else:
                btn.setStyleSheet("QToolButton { padding: 1px; }")

    # --- Texture browser helpers ---

    def _filtered_textures(self, prefix: str) -> list[LibraryTexture]:
        game_combo = getattr(self, f"_{prefix}_tex_game_combo", None)
        cat_combo = getattr(self, f"_{prefix}_tex_cat_combo", None)
        search_edit = getattr(self, f"_{prefix}_tex_search_edit", None)
        game = game_combo.currentText() if game_combo else "All"
        category = cat_combo.currentText() if cat_combo else "All"
        search = search_edit.text().strip().lower() if search_edit else ""
        result = []
        for tex in self._texture_catalog.textures:
            if game != "All" and tex.game != game:
                continue
            if category != "All" and tex.category != category:
                continue
            if search and search not in tex.display_name.lower():
                continue
            result.append(tex)
        return result

    def _rebuild_fill_texture_browser(self) -> None:
        self._rebuild_texture_browser(
            prefix="fill",
            buttons_attr="_fill_texture_browser_buttons",
            on_click=self._on_fill_texture_clicked,
            selected_attr="_selected_fill_texture",
        )
        self._refresh_tex_filter_combos("fill")

    def _rebuild_outline_texture_browser(self) -> None:
        self._rebuild_texture_browser(
            prefix="outline",
            buttons_attr="_outline_texture_browser_buttons",
            on_click=self._on_outline_texture_clicked,
            selected_attr="_selected_outline_texture",
        )
        self._refresh_tex_filter_combos("outline")

    def _rebuild_texture_browser(
        self, prefix: str, buttons_attr: str, on_click, selected_attr: str,
    ) -> None:
        grid_layout = getattr(self, f"_{prefix}_tex_grid_layout", None)
        if grid_layout is None:
            return
        old_buttons: dict = getattr(self, buttons_attr)
        for btn in list(old_buttons.values()):
            try:
                grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        old_buttons.clear()

        filtered = self._filtered_textures(prefix)
        cols = 3
        for i, tex in enumerate(filtered):
            btn = self._make_texture_thumb(tex, on_click)
            grid_layout.addWidget(btn, i // cols, i % cols)
            old_buttons[tex.id] = btn

        selected: LibraryTexture | None = getattr(self, selected_attr)
        if selected:
            for tex_id, btn in old_buttons.items():
                if tex_id == selected.id:
                    btn.setStyleSheet("QToolButton { padding: 1px; border: 2px solid #00aaff; }")
                else:
                    btn.setStyleSheet("QToolButton { padding: 1px; }")

    def _refresh_tex_filter_combos(self, prefix: str) -> None:
        game_combo: QComboBox | None = getattr(self, f"_{prefix}_tex_game_combo", None)
        cat_combo: QComboBox | None = getattr(self, f"_{prefix}_tex_cat_combo", None)
        if game_combo:
            cur_game = game_combo.currentText()
            game_combo.blockSignals(True)
            game_combo.clear()
            game_combo.addItem("All")
            for g in self._texture_catalog.games():
                game_combo.addItem(g)
            idx = game_combo.findText(cur_game)
            if idx >= 0:
                game_combo.setCurrentIndex(idx)
            game_combo.blockSignals(False)
        if cat_combo:
            cur_cat = cat_combo.currentText()
            cat_combo.blockSignals(True)
            cat_combo.clear()
            cat_combo.addItem("All")
            for c in self._texture_catalog.categories():
                cat_combo.addItem(c)
            idx = cat_combo.findText(cur_cat)
            if idx >= 0:
                cat_combo.setCurrentIndex(idx)
            cat_combo.blockSignals(False)

    def _make_texture_thumb(self, tex: LibraryTexture, on_click) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}")
        pixmap = self._get_texture_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: on_click(t))
        return btn

    def _get_texture_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        if tex.id in self._texture_thumb_cache:
            return self._texture_thumb_cache[tex.id]
        if not tex.exists():
            return None
        image = QImage(tex.file_path())
        if image.isNull():
            return None
        scaled = image.scaled(
            48, 48,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pixmap = QPixmap.fromImage(scaled)
        self._texture_thumb_cache[tex.id] = pixmap
        return pixmap

    def _on_open_texture_manager(self) -> None:
        dialog = TextureManagerDialog(self.dock)
        dialog.catalog_changed.connect(self._on_texture_manager_changed)
        dialog.exec()

    def _on_texture_manager_changed(self) -> None:
        self._texture_thumb_cache.clear()
        self._texture_catalog = load_texture_catalog()
        self._rebuild_fill_texture_browser()
        self._rebuild_outline_texture_browser()

    def refresh_texture_catalog(self) -> None:
        if not hasattr(self, "_texture_catalog"):
            return
        self._texture_catalog = load_texture_catalog()
        self._rebuild_fill_texture_browser()
        self._rebuild_outline_texture_browser()

    # --- Fill palette ---

    def _fill_refresh_palette_combo(self) -> None:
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
            btn = QPushButton()
            btn.setFixedSize(36, 36)
            btn.setToolTip(pc.name)
            self._palette_btn_style(btn, pc.color, selected=False)
            btn.clicked.connect(lambda checked=False, idx=i: self._fill_on_palette_color_clicked(idx))
            self._fill_color_grid_layout.addWidget(btn, i // 4, i % 4)
            self._fill_palette_color_buttons.append(btn)

    def _fill_on_palette_color_clicked(self, idx: int) -> None:
        if not self._fill_current_palette or idx >= len(self._fill_current_palette.colors):
            return
        if 0 <= self._fill_selected_palette_idx < len(self._fill_palette_color_buttons):
            old_pc = self._fill_current_palette.colors[self._fill_selected_palette_idx]
            self._palette_btn_style(
                self._fill_palette_color_buttons[self._fill_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._fill_selected_palette_idx = idx
        pc = self._fill_current_palette.colors[idx]
        self._palette_btn_style(self._fill_palette_color_buttons[idx], pc.color, selected=True)
        color = QColor(pc.color)
        if self._shape_tool:
            self._shape_tool.fill_color = color.name()
        update_color_btn(self._fill_color_btn, color)
        self._apply_to_selected(fill_color=color.name())

    # --- Outline palette ---

    def _outline_refresh_palette_combo(self) -> None:
        self._outline_palette_combo.blockSignals(True)
        current = self._outline_palette_combo.currentText()
        self._outline_palette_combo.clear()
        for name in list_palettes():
            self._outline_palette_combo.addItem(name)
        idx = self._outline_palette_combo.findText(current)
        if idx >= 0:
            self._outline_palette_combo.setCurrentIndex(idx)
        self._outline_palette_combo.blockSignals(False)

    def _outline_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._outline_current_palette = load_palette(name)
        except Exception:
            self._outline_current_palette = None
        self._outline_selected_palette_idx = -1
        self._outline_rebuild_color_grid()

    def _outline_rebuild_color_grid(self) -> None:
        for btn in self._outline_palette_color_buttons:
            try:
                self._outline_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._outline_palette_color_buttons.clear()
        if not self._outline_current_palette:
            return
        for i, pc in enumerate(self._outline_current_palette.colors):
            btn = QPushButton()
            btn.setFixedSize(36, 36)
            btn.setToolTip(pc.name)
            self._palette_btn_style(btn, pc.color, selected=False)
            btn.clicked.connect(lambda checked=False, idx=i: self._outline_on_palette_color_clicked(idx))
            self._outline_color_grid_layout.addWidget(btn, i // 4, i % 4)
            self._outline_palette_color_buttons.append(btn)

    def _outline_on_palette_color_clicked(self, idx: int) -> None:
        if not self._outline_current_palette or idx >= len(self._outline_current_palette.colors):
            return
        if 0 <= self._outline_selected_palette_idx < len(self._outline_palette_color_buttons):
            old_pc = self._outline_current_palette.colors[self._outline_selected_palette_idx]
            self._palette_btn_style(
                self._outline_palette_color_buttons[self._outline_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._outline_selected_palette_idx = idx
        pc = self._outline_current_palette.colors[idx]
        self._palette_btn_style(self._outline_palette_color_buttons[idx], pc.color, selected=True)
        color = QColor(pc.color)
        if self._shape_tool:
            self._shape_tool.outline_color = color.name()
        update_color_btn(self._outline_color_btn, color)
        self._apply_to_selected(outline_color=color.name())

    @staticmethod
    def _palette_btn_style(btn: QPushButton, color: str, selected: bool) -> None:
        border = "2px solid #00aaff" if selected else "1px solid #555"
        btn.setStyleSheet(f"background-color: {color}; border: {border};")

    def refresh_palette_catalog(self) -> None:
        if not hasattr(self, "_fill_palette_combo"):
            return
        self._fill_refresh_palette_combo()
        self._outline_refresh_palette_combo()

    def close_sidebar(self) -> None:
        if self._fill_texture_sidebar:
            self._fill_texture_sidebar.hide()
        try:
            if hasattr(self, "_fill_tex_expand_btn"):
                self._fill_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        if self._outline_texture_sidebar:
            self._outline_texture_sidebar.hide()
        try:
            if hasattr(self, "_outline_tex_expand_btn"):
                self._outline_tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass
