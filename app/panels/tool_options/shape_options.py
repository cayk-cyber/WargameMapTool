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
from app.panels.tool_options.helpers import (
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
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
        # Catalog is loaded lazily in create() — when __init__ runs the user
        # texture folder may not yet be scanned, which previously left the
        # Fill / Outline texture-preview grids empty.
        self._texture_catalog = None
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
        mode_gl.setSpacing(4)
        draw_btn = QPushButton("Draw")
        draw_btn.setCheckable(True)
        draw_btn.setChecked(tool.mode != "select")
        draw_btn.setToolTip("Draw new shapes on the canvas")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setChecked(tool.mode == "select")
        select_btn.setToolTip("Select and edit existing shapes")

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
        layout.addWidget(mode_group)

        # (Smoothness and Opacity groups removed — Smoothness lives inside
        # the Fill group directly below the Opacity slider; the overall
        # per-shape Opacity slider has been dropped in favour of the
        # Fill-Opacity slider which now simply reads "Opacity:".)

        # ===== Fill group =====
        fill_group = QGroupBox("Fill")
        fill_gl = QVBoxLayout(fill_group)
        fill_gl.setContentsMargins(6, 4, 6, 4)
        fill_gl.setSpacing(4)

        # Fill paint mode (Color | Texture)
        is_fill_texture = bool(tool.fill_texture_id)
        fill_pm_group = QGroupBox("Paint Mode")
        fill_pm_gl = QVBoxLayout(fill_pm_group)
        fill_pm_gl.setContentsMargins(6, 4, 6, 4)
        fill_pm_gl.setSpacing(4)
        fill_pm_btn_layout = QHBoxLayout()
        fill_pm_color_btn = QPushButton("Color")
        fill_pm_color_btn.setCheckable(True)
        fill_pm_color_btn.setChecked(not is_fill_texture)
        fill_pm_color_btn.setToolTip("Fill shapes with a solid color")
        fill_pm_texture_btn = QPushButton("Texture")
        fill_pm_texture_btn.setCheckable(True)
        fill_pm_texture_btn.setChecked(is_fill_texture)
        fill_pm_texture_btn.setToolTip("Fill shapes with a tiled texture")
        self._fill_pm_group = QButtonGroup(widget)
        self._fill_pm_group.setExclusive(True)
        self._fill_pm_group.addButton(fill_pm_color_btn, 0)
        self._fill_pm_group.addButton(fill_pm_texture_btn, 1)
        self._fill_pm_group.idToggled.connect(self._on_fill_pm_changed)
        fill_pm_btn_layout.addWidget(fill_pm_color_btn)
        fill_pm_btn_layout.addWidget(fill_pm_texture_btn)
        fill_pm_gl.addLayout(fill_pm_btn_layout)
        fill_gl.addWidget(fill_pm_group)

        # Fill Color section
        self._fill_color_group = QGroupBox("Color")
        fill_color_gl = QVBoxLayout(self._fill_color_group)
        fill_color_gl.setContentsMargins(6, 4, 6, 4)
        fill_color_gl.setSpacing(4)
        fill_color_row = QHBoxLayout()
        fill_color_row.addWidget(QLabel("Color:"))
        self._fill_color_btn = QPushButton()
        self._fill_color_btn.setFixedSize(40, 25)
        self._fill_color_btn.setToolTip("Click to choose the fill color")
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
        self._fill_palette_combo.setToolTip("Select a color palette for the fill swatch grid")
        fill_color_gl.addLayout(make_palette_row(self._fill_palette_combo, self.dock))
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
        fill_tex_gl.setSpacing(4)
        self._build_texture_browser_section(
            fill_tex_gl,
            prefix="fill",
            on_filter=self._on_fill_tex_filter_changed,
            on_expand=self._on_fill_tex_expand,
        )
        # Fill Texture zoom + rotation
        fill_tex_zoom_row = QHBoxLayout()
        fill_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._fill_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_zoom_slider.setRange(1, 100)
        self._fill_tex_zoom_slider.setValue(int(tool.fill_texture_zoom * 10))
        self._fill_tex_zoom_slider.setToolTip("Fill texture zoom level (0.1–10×)")
        self._fill_tex_zoom_slider.valueChanged.connect(self._on_fill_tex_zoom_slider)
        fill_tex_zoom_row.addWidget(self._fill_tex_zoom_slider, stretch=1)
        self._fill_tex_zoom_spin = QDoubleSpinBox()
        self._fill_tex_zoom_spin.setRange(0.1, 10.0)
        self._fill_tex_zoom_spin.setSingleStep(0.1)
        self._fill_tex_zoom_spin.setDecimals(2)
        self._fill_tex_zoom_spin.setSuffix("x")
        self._fill_tex_zoom_spin.setValue(tool.fill_texture_zoom)
        self._fill_tex_zoom_spin.setFixedWidth(70)
        self._fill_tex_zoom_spin.setToolTip("Fill texture zoom level (0.1–10×)")
        self._fill_tex_zoom_spin.valueChanged.connect(self._on_fill_tex_zoom_spin)
        fill_tex_zoom_row.addWidget(self._fill_tex_zoom_spin)
        fill_tex_gl.addLayout(fill_tex_zoom_row)

        fill_tex_rot_row = QHBoxLayout()
        fill_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._fill_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_tex_rot_slider.setRange(0, 359)
        self._fill_tex_rot_slider.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_slider.setToolTip("Fill texture rotation (0–359°)")
        self._fill_tex_rot_slider.valueChanged.connect(self._on_fill_tex_rot_slider)
        fill_tex_rot_row.addWidget(self._fill_tex_rot_slider, stretch=1)
        self._fill_tex_rot_spin = QSpinBox()
        self._fill_tex_rot_spin.setRange(0, 359)
        self._fill_tex_rot_spin.setSuffix("°")
        self._fill_tex_rot_spin.setWrapping(True)
        self._fill_tex_rot_spin.setValue(int(tool.fill_texture_rotation))
        self._fill_tex_rot_spin.setFixedWidth(60)
        self._fill_tex_rot_spin.setToolTip("Fill texture rotation (0–359°)")
        self._fill_tex_rot_spin.valueChanged.connect(self._on_fill_tex_rot_spin)
        fill_tex_rot_row.addWidget(self._fill_tex_rot_spin)
        fill_tex_gl.addLayout(fill_tex_rot_row)
        fill_gl.addWidget(self._fill_texture_group)

        self._fill_color_group.setVisible(not is_fill_texture)
        self._fill_texture_group.setVisible(is_fill_texture)

        # Opacity (per-shape fill opacity — replaces the old separate
        # "Opacity" top-level group and the former "Fill Opacity" label).
        fill_op_row = QHBoxLayout()
        fill_op_row.addWidget(QLabel("Opacity:"))
        self._fill_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_opacity_slider.setRange(0, 100)
        self._fill_opacity_slider.setValue(round(tool.fill_opacity * 100))
        self._fill_opacity_slider.setToolTip("Fill opacity for new and selected shapes (0–100 %)")
        self._fill_opacity_slider.valueChanged.connect(self._on_fill_opacity_slider)
        fill_op_row.addWidget(self._fill_opacity_slider, stretch=1)
        self._fill_opacity_spin = QSpinBox()
        self._fill_opacity_spin.setRange(0, 100)
        self._fill_opacity_spin.setSuffix("%")
        self._fill_opacity_spin.setValue(round(tool.fill_opacity * 100))
        self._fill_opacity_spin.setFixedWidth(60)
        self._fill_opacity_spin.setToolTip("Fill opacity for new and selected shapes (0–100 %)")
        self._fill_opacity_spin.valueChanged.connect(self._on_fill_opacity_spin)
        fill_op_row.addWidget(self._fill_opacity_spin)
        fill_gl.addLayout(fill_op_row)

        # Hardness (outer-edge softness — analogous to Grunge Hardness).
        hard_row = QHBoxLayout()
        hard_row.addWidget(QLabel("Hardness:"))
        self._hardness_slider = QSlider(Qt.Orientation.Horizontal)
        self._hardness_slider.setRange(0, 100)
        self._hardness_slider.setValue(int(round(tool.hardness * 100)))
        self._hardness_slider.setToolTip(
            "Outer-edge hardness (0–100 %).  100 % = crisp edge; lower "
            "values carve a feathered band inward from the shape silhouette."
        )
        self._hardness_slider.valueChanged.connect(self._on_hardness_slider)
        hard_row.addWidget(self._hardness_slider, stretch=1)
        self._hardness_spin = QSpinBox()
        self._hardness_spin.setRange(0, 100)
        self._hardness_spin.setSuffix("%")
        self._hardness_spin.setValue(int(round(tool.hardness * 100)))
        self._hardness_spin.setFixedWidth(65)
        self._hardness_spin.setToolTip("Outer-edge hardness (0 % = soft halo, 100 % = crisp)")
        self._hardness_spin.valueChanged.connect(self._on_hardness_spin)
        hard_row.addWidget(self._hardness_spin)
        fill_gl.addLayout(hard_row)

        # Smoothness (moved into the Fill group below Opacity per user request).
        sm_row = QHBoxLayout()
        sm_row.addWidget(QLabel("Smoothness:"))
        self._sm_slider = QSlider(Qt.Orientation.Horizontal)
        self._sm_slider.setRange(0, 100)
        self._sm_slider.setValue(int(tool.smoothness * 100))
        self._sm_slider.setToolTip("Corner smoothness for polygon / freehand shapes (0 = sharp, 1 = max)")
        self._sm_slider.valueChanged.connect(self._on_smoothness_slider)
        sm_row.addWidget(self._sm_slider, stretch=1)
        self._sm_spin = QDoubleSpinBox()
        self._sm_spin.setRange(0.0, 1.0)
        self._sm_spin.setSingleStep(0.05)
        self._sm_spin.setDecimals(2)
        self._sm_spin.setValue(tool.smoothness)
        self._sm_spin.setFixedWidth(65)
        self._sm_spin.setToolTip("Corner smoothness for polygon / freehand shapes (0.0–1.0)")
        self._sm_spin.valueChanged.connect(self._on_smoothness_spin)
        sm_row.addWidget(self._sm_spin)
        fill_gl.addLayout(sm_row)

        layout.addWidget(fill_group)

        # ===== Outline group =====
        outline_group = QGroupBox("Outline")
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)
        outline_gl.setSpacing(4)

        self._outline_cb = QCheckBox("Enable Outline")
        self._outline_cb.setChecked(tool.outline_enabled)
        self._outline_cb.setToolTip("Draw a stroke around the shape boundary")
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
        outline_pm_gl.setSpacing(4)
        outline_pm_btn_layout = QHBoxLayout()
        outline_pm_color_btn = QPushButton("Color")
        outline_pm_color_btn.setCheckable(True)
        outline_pm_color_btn.setChecked(not is_outline_texture)
        outline_pm_color_btn.setToolTip("Paint the outline with a solid color")
        outline_pm_texture_btn = QPushButton("Texture")
        outline_pm_texture_btn.setCheckable(True)
        outline_pm_texture_btn.setChecked(is_outline_texture)
        outline_pm_texture_btn.setToolTip("Paint the outline with a tiled texture")
        self._outline_pm_group = QButtonGroup(widget)
        self._outline_pm_group.setExclusive(True)
        self._outline_pm_group.addButton(outline_pm_color_btn, 0)
        self._outline_pm_group.addButton(outline_pm_texture_btn, 1)
        self._outline_pm_group.idToggled.connect(self._on_outline_pm_changed)
        outline_pm_btn_layout.addWidget(outline_pm_color_btn)
        outline_pm_btn_layout.addWidget(outline_pm_texture_btn)
        outline_pm_gl.addLayout(outline_pm_btn_layout)
        oc_layout.addWidget(outline_pm_group)

        # Outline Color section
        self._outline_color_group = QGroupBox("Color")
        outline_color_gl = QVBoxLayout(self._outline_color_group)
        outline_color_gl.setContentsMargins(6, 4, 6, 4)
        outline_color_gl.setSpacing(4)
        outline_color_row = QHBoxLayout()
        outline_color_row.addWidget(QLabel("Color:"))
        self._outline_color_btn = QPushButton()
        self._outline_color_btn.setFixedSize(40, 25)
        self._outline_color_btn.setToolTip("Click to choose the outline color")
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
        self._outline_palette_combo.setToolTip("Select a color palette for the outline swatch grid")
        outline_color_gl.addLayout(make_palette_row(self._outline_palette_combo, self.dock))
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
        outline_tex_gl.setSpacing(4)
        self._build_texture_browser_section(
            outline_tex_gl,
            prefix="outline",
            on_filter=self._on_outline_tex_filter_changed,
            on_expand=self._on_outline_tex_expand,
        )
        outline_tex_zoom_row = QHBoxLayout()
        outline_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._outline_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_tex_zoom_slider.setRange(1, 100)
        self._outline_tex_zoom_slider.setValue(int(tool.outline_texture_zoom * 10))
        self._outline_tex_zoom_slider.setToolTip("Outline texture zoom level (0.1–10×)")
        self._outline_tex_zoom_slider.valueChanged.connect(self._on_outline_tex_zoom_slider)
        outline_tex_zoom_row.addWidget(self._outline_tex_zoom_slider, stretch=1)
        self._outline_tex_zoom_spin = QDoubleSpinBox()
        self._outline_tex_zoom_spin.setRange(0.1, 10.0)
        self._outline_tex_zoom_spin.setSingleStep(0.1)
        self._outline_tex_zoom_spin.setDecimals(2)
        self._outline_tex_zoom_spin.setSuffix("x")
        self._outline_tex_zoom_spin.setValue(tool.outline_texture_zoom)
        self._outline_tex_zoom_spin.setFixedWidth(70)
        self._outline_tex_zoom_spin.setToolTip("Outline texture zoom level (0.1–10×)")
        self._outline_tex_zoom_spin.valueChanged.connect(self._on_outline_tex_zoom_spin)
        outline_tex_zoom_row.addWidget(self._outline_tex_zoom_spin)
        outline_tex_gl.addLayout(outline_tex_zoom_row)

        outline_tex_rot_row = QHBoxLayout()
        outline_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._outline_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_tex_rot_slider.setRange(0, 359)
        self._outline_tex_rot_slider.setValue(int(tool.outline_texture_rotation))
        self._outline_tex_rot_slider.setToolTip("Outline texture rotation (0–359°)")
        self._outline_tex_rot_slider.valueChanged.connect(self._on_outline_tex_rot_slider)
        outline_tex_rot_row.addWidget(self._outline_tex_rot_slider, stretch=1)
        self._outline_tex_rot_spin = QSpinBox()
        self._outline_tex_rot_spin.setRange(0, 359)
        self._outline_tex_rot_spin.setSuffix("°")
        self._outline_tex_rot_spin.setWrapping(True)
        self._outline_tex_rot_spin.setValue(int(tool.outline_texture_rotation))
        self._outline_tex_rot_spin.setFixedWidth(60)
        self._outline_tex_rot_spin.setToolTip("Outline texture rotation (0–359°)")
        self._outline_tex_rot_spin.valueChanged.connect(self._on_outline_tex_rot_spin)
        outline_tex_rot_row.addWidget(self._outline_tex_rot_spin)
        outline_tex_gl.addLayout(outline_tex_rot_row)
        oc_layout.addWidget(self._outline_texture_group)

        self._outline_color_group.setVisible(not is_outline_texture)
        self._outline_texture_group.setVisible(is_outline_texture)

        # Outline width
        outline_w_row = QHBoxLayout()
        outline_w_row.addWidget(QLabel("Width:"))
        self._outline_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_width_slider.setRange(1, 200)
        self._outline_width_slider.setValue(int(tool.outline_width * 2))
        self._outline_width_slider.setToolTip("Outline stroke width (0.5–100 world pixels)")
        self._outline_width_slider.valueChanged.connect(self._on_outline_width_slider)
        outline_w_row.addWidget(self._outline_width_slider, stretch=1)
        self._outline_width_spin = QDoubleSpinBox()
        self._outline_width_spin.setRange(0.5, 100.0)
        self._outline_width_spin.setSingleStep(0.5)
        self._outline_width_spin.setValue(tool.outline_width)
        self._outline_width_spin.setFixedWidth(65)
        self._outline_width_spin.setToolTip("Outline stroke width (0.5–100 world pixels)")
        self._outline_width_spin.valueChanged.connect(self._on_outline_width_spin)
        outline_w_row.addWidget(self._outline_width_spin)
        oc_layout.addLayout(outline_w_row)

        self._outline_container.setEnabled(tool.outline_enabled)
        outline_gl.addWidget(self._outline_container)

        # Draw-above-effects toggle (layer-level): keeps the outline crisp
        # on top of the layer's Shadow / Bevel / Structure composite.
        _layer = self._active_shape_layer()
        self._sh_outline_above_cb = QCheckBox("Draw Outline Above Shadow / Bevel")
        self._sh_outline_above_cb.setChecked(
            bool(_layer.outline_above_effects) if _layer else False,
        )
        self._sh_outline_above_cb.setToolTip(
            "When enabled, the shape outline is drawn ON TOP of the "
            "layer's Shadow / Bevel / Structure composite so it stays "
            "crisp and unaffected by the effects.  Saved per layer."
        )
        self._sh_outline_above_cb.toggled.connect(
            self._on_sh_outline_above_toggled,
        )
        outline_gl.addWidget(self._sh_outline_above_cb)

        layout.addWidget(outline_group)

        # Load / refresh the texture catalog now (lazy — __init__ may have
        # run before the user texture folder was scanned) and populate the
        # Fill + Outline texture-preview grids.
        self._texture_catalog = load_texture_catalog()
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

        # Layer-level shadow + bevel groups (applied to the union silhouette
        # of all shapes — mirrors Hexside / Grunge layer effects).
        self._build_shadow_group(layout)
        self._build_bevel_group(layout)

        # Keep Mode buttons in sync when the tool toggles mode via V key.
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._shape_tool:
            return
        btn_id = 1 if self._shape_tool.mode == "select" else 0
        self._mode_group.blockSignals(True)
        btn = self._mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._mode_group.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: Fill + Outline Paint-Mode buttons and their
        Color/Texture groups always match the Shape tool state."""
        if not self._shape_tool or not hasattr(self, "_fill_pm_group"):
            return
        tool = self._shape_tool
        is_fill_tex = bool(getattr(tool, "fill_texture_id", ""))
        self._fill_pm_group.blockSignals(True)
        b = self._fill_pm_group.button(1 if is_fill_tex else 0)
        if b:
            b.setChecked(True)
        self._fill_pm_group.blockSignals(False)
        if hasattr(self, "_fill_color_group"):
            self._fill_color_group.setVisible(not is_fill_tex)
        if hasattr(self, "_fill_texture_group"):
            self._fill_texture_group.setVisible(is_fill_tex)
        if hasattr(self, "_outline_pm_group"):
            is_ol_tex = bool(getattr(tool, "outline_texture_id", ""))
            self._outline_pm_group.blockSignals(True)
            ob = self._outline_pm_group.button(1 if is_ol_tex else 0)
            if ob:
                ob.setChecked(True)
            self._outline_pm_group.blockSignals(False)
            if hasattr(self, "_outline_color_group"):
                self._outline_color_group.setVisible(not is_ol_tex)
            if hasattr(self, "_outline_texture_group"):
                self._outline_texture_group.setVisible(is_ol_tex)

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
        game_combo.setToolTip("Filter textures by game pack")
        game_combo.currentTextChanged.connect(on_filter)
        game_row.addWidget(game_combo, stretch=1)
        parent_layout.addLayout(game_row)
        setattr(self, f"_{prefix}_tex_game_combo", game_combo)

        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Category:"))
        cat_combo = QComboBox()
        cat_combo.setMinimumWidth(80)
        cat_combo.setToolTip("Filter textures by category")
        cat_combo.currentTextChanged.connect(on_filter)
        cat_row.addWidget(cat_combo, stretch=1)
        parent_layout.addLayout(cat_row)
        setattr(self, f"_{prefix}_tex_cat_combo", cat_combo)

        # Scope filter (All / User Only)
        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        scope_combo = make_texture_scope_combo(None, on_filter)
        scope_row.addWidget(scope_combo, stretch=1)
        parent_layout.addLayout(scope_row)
        setattr(self, f"_{prefix}_tex_scope_combo", scope_combo)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        search_edit = QLineEdit()
        search_edit.setPlaceholderText("Filter by name...")
        search_edit.setToolTip("Filter textures by display name")
        search_edit.textChanged.connect(on_filter)
        search_row.addWidget(search_edit, stretch=1)
        parent_layout.addLayout(search_row)
        setattr(self, f"_{prefix}_tex_search_edit", search_edit)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(210)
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
        mgr_btn.setToolTip("Open the Texture Manager to add or remove textures")
        mgr_btn.clicked.connect(self._on_open_texture_manager)
        btn_row.addWidget(mgr_btn)
        expand_btn = QPushButton("Expand")
        expand_btn.setCheckable(True)
        expand_btn.setToolTip("Show textures in an expanded sidebar panel")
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

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh called by the dock on tool-reactivation /
        layer-change."""
        tool = self._shape_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass

    def _sync_widgets_from_object(self, obj) -> None:
        tool = self._shape_tool
        if tool is None:
            return

        # Safety-net: copy every dataclass field from obj → tool.
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(obj, tool)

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
        tool.hardness = float(getattr(obj, "hardness", 1.0))

        # Smoothness
        self._sm_slider.blockSignals(True)
        self._sm_slider.setValue(int(obj.smoothness * 100))
        self._sm_slider.blockSignals(False)
        self._sm_spin.blockSignals(True)
        self._sm_spin.setValue(obj.smoothness)
        self._sm_spin.blockSignals(False)

        # Hardness
        hard = float(getattr(obj, "hardness", 1.0))
        self._hardness_slider.blockSignals(True)
        self._hardness_slider.setValue(int(round(hard * 100)))
        self._hardness_slider.blockSignals(False)
        self._hardness_spin.blockSignals(True)
        self._hardness_spin.setValue(int(round(hard * 100)))
        self._hardness_spin.blockSignals(False)

        # (per-shape Opacity sync removed — the overall Opacity group is
        # gone; obj.opacity is still stored on the shape but no longer has
        # a UI widget.)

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

        # Refresh texture-browser-grid highlights so the picked-up fill
        # and outline textures are visibly selected (user expectation:
        # Select → see which textures/colours the picked object uses).
        try:
            fill_tex = None
            if obj.fill_texture_id:
                for t in self._tex_catalog.textures:
                    if t.id == obj.fill_texture_id:
                        fill_tex = t
                        break
            self._selected_fill_texture = fill_tex
            self._update_fill_tex_selection()
        except Exception:
            pass
        try:
            ol_tex = None
            if obj.outline_texture_id:
                for t in self._tex_catalog.textures:
                    if t.id == obj.outline_texture_id:
                        ol_tex = t
                        break
            self._selected_outline_texture = ol_tex
            self._update_outline_tex_selection()
        except Exception:
            pass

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
            try:
                self.refresh_ui_from_tool()
            except Exception:
                pass
            try:
                self.sync_paint_mode_ui()
            except Exception:
                pass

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

    # (Overall per-shape _on_opacity_slider / _on_opacity_spin removed —
    # the Opacity group is gone; obj.opacity stays as data but is not
    # UI-editable.  Use Fill Opacity instead.)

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

    # --- Hardness ---

    def _on_hardness_slider(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.hardness = real_val
        self._hardness_spin.blockSignals(True)
        self._hardness_spin.setValue(value)
        self._hardness_spin.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

    def _on_hardness_spin(self, value: int) -> None:
        real_val = value / 100.0
        if self._shape_tool:
            self._shape_tool.hardness = real_val
        self._hardness_slider.blockSignals(True)
        self._hardness_slider.setValue(value)
        self._hardness_slider.blockSignals(False)
        self._apply_to_selected(hardness=real_val)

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
        from app.io.texture_library import tex_scope_matches
        if self._texture_catalog is None:
            return []
        game_combo = getattr(self, f"_{prefix}_tex_game_combo", None)
        cat_combo = getattr(self, f"_{prefix}_tex_cat_combo", None)
        search_edit = getattr(self, f"_{prefix}_tex_search_edit", None)
        scope_combo = getattr(self, f"_{prefix}_tex_scope_combo", None)
        game = game_combo.currentText() if game_combo else "All"
        category = cat_combo.currentText() if cat_combo else "All"
        search = search_edit.text().strip().lower() if search_edit else ""
        scope = scope_combo.currentText() if scope_combo else "All"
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

    def _rebuild_fill_texture_browser(self) -> None:
        # Populate the filter combos FIRST so their currentText is "All"
        # (and not an empty string, which would filter out every texture
        # and leave the preview grid empty on first show).
        self._refresh_tex_filter_combos("fill")
        self._rebuild_texture_browser(
            prefix="fill",
            buttons_attr="_fill_texture_browser_buttons",
            on_click=self._on_fill_texture_clicked,
            selected_attr="_selected_fill_texture",
        )

    def _rebuild_outline_texture_browser(self) -> None:
        self._refresh_tex_filter_combos("outline")
        self._rebuild_texture_browser(
            prefix="outline",
            buttons_attr="_outline_texture_browser_buttons",
            on_click=self._on_outline_texture_clicked,
            selected_attr="_selected_outline_texture",
        )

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
        if self._texture_catalog is None:
            return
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
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")
        pixmap = self._get_texture_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))
        btn.setText(tex.display_name[:8])
        btn.setStyleSheet("QToolButton { padding: 1px; }")
        btn.clicked.connect(lambda checked=False, t=tex: on_click(t))
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _get_texture_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        """Return a 48-px thumbnail for the texture, cached per instance.

        Uses the shared persistent disk cache (`app.io.texture_thumb_cache`)
        so textures that failed to load via `QImage(path)` here (e.g. JPGs
        that need the texture_thumb_cache fallback renderer) still produce
        a preview — matches the pattern used by all other tool panels.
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

    def _on_open_texture_manager(self) -> None:
        tool = self._shape_tool
        initial = None
        if tool is not None:
            initial = (
                getattr(tool, "fill_texture_id", "")
                or getattr(tool, "outline_texture_id", "")
                or None
            )
        dialog = TextureManagerDialog(
            self.dock, initial_texture_id=initial,
        )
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
            btn = make_palette_swatch(pc.name, pc.color)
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
            btn = make_palette_swatch(pc.name, pc.color)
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
    def _palette_btn_style(btn, color: str, selected: bool) -> None:
        style_palette_swatch(btn, color, selected)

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

    # ------------------------------------------------------------------
    # Layer-level Shadow / Bevel
    # ------------------------------------------------------------------

    def _active_shape_layer(self):
        """Return the active ShapeLayer (if the active layer is a Shape one)."""
        from app.layers.shape_layer import ShapeLayer
        if self._shape_tool is None:
            return None
        layer = self._shape_tool._project.layer_stack.active_layer
        return layer if isinstance(layer, ShapeLayer) else None

    def _set_shape_layer(self, name: str, value) -> None:
        """Mutate a shape-layer-level attribute + live-repaint the canvas."""
        layer = self._active_shape_layer()
        if layer is None:
            return
        setattr(layer, name, value)
        layer.mark_dirty()
        main_win = self.dock.window()
        canvas = getattr(main_win, "_canvas", None)
        if canvas is not None:
            canvas.update()

    def _sh_slider_spin_row(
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
        slider.setRange(s_min, s_max); slider.setValue(s_val)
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

    def _build_shadow_group(self, parent_layout) -> None:
        layer = self._active_shape_layer()
        box = QGroupBox("Shadow")
        gl = QVBoxLayout(box); gl.setContentsMargins(6, 4, 6, 4); gl.setSpacing(4)

        self._sh_shadow_cb = QCheckBox("Enable Shadow")
        self._sh_shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._sh_shadow_cb.setToolTip("Apply a drop shadow to all shapes on this layer")
        self._sh_shadow_cb.toggled.connect(self._on_sh_shadow_toggled)
        gl.addWidget(self._sh_shadow_cb)

        self._sh_shadow_container = QWidget()
        sc = QVBoxLayout(self._sh_shadow_container); sc.setContentsMargins(0, 0, 0, 0)

        row = QHBoxLayout(); row.addWidget(QLabel("Type:"))
        self._sh_shadow_type_combo = QComboBox()
        self._sh_shadow_type_combo.addItems(["Outer", "Inner"])
        self._sh_shadow_type_combo.setCurrentText(
            "Inner" if (layer and layer.shadow_type == "inner") else "Outer")
        self._sh_shadow_type_combo.setToolTip("Outer: shadow behind shape; Inner: shadow inside shape")
        self._sh_shadow_type_combo.currentTextChanged.connect(self._on_sh_shadow_type)
        row.addWidget(self._sh_shadow_type_combo, 1); sc.addLayout(row)

        row = QHBoxLayout(); row.addWidget(QLabel("Color:"))
        self._sh_shadow_color_btn = QPushButton(); self._sh_shadow_color_btn.setFixedSize(40, 25)
        self._sh_shadow_color_btn.setToolTip("Click to choose the shadow color")
        update_color_btn(
            self._sh_shadow_color_btn,
            QColor(layer.shadow_color if layer else "#000000"),
        )
        self._sh_shadow_color_btn.clicked.connect(self._on_sh_shadow_color)
        row.addWidget(self._sh_shadow_color_btn); row.addStretch(); sc.addLayout(row)

        self._sh_shadow_opacity_slider, self._sh_shadow_opacity_spin = self._sh_slider_spin_row(
            sc, "Opacity:", 0, 100, int((layer.shadow_opacity if layer else 0.5) * 100),
            0, 100, 1, 0, int(round((layer.shadow_opacity if layer else 0.5) * 100)),
            self._on_sh_shadow_opacity_slider, self._on_sh_shadow_opacity_spin, suffix="%")
        self._sh_shadow_angle_slider, self._sh_shadow_angle_spin = self._sh_slider_spin_row(
            sc, "Angle:", 0, 360, int(layer.shadow_angle if layer else 120),
            0, 360, 1, 0, int(layer.shadow_angle if layer else 120),
            self._on_sh_shadow_angle_slider, self._on_sh_shadow_angle_spin, suffix="°")
        self._sh_shadow_dist_slider, self._sh_shadow_dist_spin = self._sh_slider_spin_row(
            sc, "Distance:", 0, 50, int(layer.shadow_distance if layer else 5),
            0.0, 50.0, 1.0, 1, layer.shadow_distance if layer else 5.0,
            self._on_sh_shadow_dist_slider, self._on_sh_shadow_dist_spin)
        self._sh_shadow_spread_slider, self._sh_shadow_spread_spin = self._sh_slider_spin_row(
            sc, "Spread:", 0, 100, int(layer.shadow_spread if layer else 0),
            0, 100, 1, 0, int(layer.shadow_spread if layer else 0),
            self._on_sh_shadow_spread_slider, self._on_sh_shadow_spread_spin, suffix="%")
        self._sh_shadow_size_slider, self._sh_shadow_size_spin = self._sh_slider_spin_row(
            sc, "Size:", 0, 50, int(layer.shadow_size if layer else 5),
            0.0, 50.0, 1.0, 1, layer.shadow_size if layer else 5.0,
            self._on_sh_shadow_size_slider, self._on_sh_shadow_size_spin)

        gl.addWidget(self._sh_shadow_container)
        self._sh_shadow_container.setEnabled(layer.shadow_enabled if layer else False)
        parent_layout.addWidget(box)

    def _build_bevel_group(self, parent_layout) -> None:
        layer = self._active_shape_layer()
        box = QGroupBox("Bevel && Emboss")
        gl = QVBoxLayout(box); gl.setContentsMargins(6, 4, 6, 4); gl.setSpacing(4)

        # Enable sits at the top; the Angle slider + all other bevel widgets
        # live inside _sh_bevel_container so their enabled state follows the
        # checkbox (Angle is shared with Structure further down but is only
        # meaningful when either effect is active).
        self._sh_bevel_cb = QCheckBox("Enable Bevel")
        self._sh_bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._sh_bevel_cb.setToolTip("Add a bevel & emboss effect to all shapes on this layer")
        self._sh_bevel_cb.toggled.connect(self._on_sh_bevel_toggled)
        gl.addWidget(self._sh_bevel_cb)

        self._sh_bevel_container = QWidget()
        bc = QVBoxLayout(self._sh_bevel_container); bc.setContentsMargins(0, 0, 0, 0)

        # Angle (shared with Structure, so it stays enabled whenever Bevel
        # OR Structure is on — see _refresh_sh_bevel_angle_enabled()).
        self._sh_bevel_angle_slider, self._sh_bevel_angle_spin = self._sh_slider_spin_row(
            bc, "Angle:", 0, 360, int(layer.bevel_angle if layer else 120),
            0, 360, 1, 0, int(layer.bevel_angle if layer else 120),
            self._on_sh_bevel_angle_slider, self._on_sh_bevel_angle_spin, suffix="°")

        row = QHBoxLayout(); row.addWidget(QLabel("Type:"))
        self._sh_bevel_type_combo = QComboBox()
        self._sh_bevel_type_combo.addItems(["Inner", "Outer"])
        self._sh_bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner")
        self._sh_bevel_type_combo.setToolTip("Inner: bevel inside the shape edge; Outer: outside")
        self._sh_bevel_type_combo.currentTextChanged.connect(self._on_sh_bevel_type)
        row.addWidget(self._sh_bevel_type_combo, 1); bc.addLayout(row)

        self._sh_bevel_size_slider, self._sh_bevel_size_spin = self._sh_slider_spin_row(
            bc, "Size:", 1, 100, int((layer.bevel_size if layer else 3.0) * 2),
            0.5, 50.0, 0.5, 1, layer.bevel_size if layer else 3.0,
            self._on_sh_bevel_size_slider, self._on_sh_bevel_size_spin)
        self._sh_bevel_depth_slider, self._sh_bevel_depth_spin = self._sh_slider_spin_row(
            bc, "Depth:", 0, 100, int((layer.bevel_depth if layer else 0.5) * 100),
            0.0, 1.0, 0.05, 2, layer.bevel_depth if layer else 0.5,
            self._on_sh_bevel_depth_slider, self._on_sh_bevel_depth_spin)

        row = QHBoxLayout(); row.addWidget(QLabel("Highlight:"))
        self._sh_bevel_hl_btn = QPushButton(); self._sh_bevel_hl_btn.setFixedSize(40, 25)
        self._sh_bevel_hl_btn.setToolTip("Click to choose the bevel highlight color")
        update_color_btn(
            self._sh_bevel_hl_btn,
            QColor(layer.bevel_highlight_color if layer else "#ffffff"),
        )
        self._sh_bevel_hl_btn.clicked.connect(self._on_sh_bevel_hl_color)
        row.addWidget(self._sh_bevel_hl_btn)
        self._sh_bevel_hl_opacity = QSpinBox()
        self._sh_bevel_hl_opacity.setRange(0, 100); self._sh_bevel_hl_opacity.setSuffix("%")
        self._sh_bevel_hl_opacity.setFixedWidth(65)
        self._sh_bevel_hl_opacity.setToolTip("Bevel highlight opacity (0 – 100%)")
        self._sh_bevel_hl_opacity.setValue(int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._sh_bevel_hl_opacity.valueChanged.connect(self._on_sh_bevel_hl_opacity)
        row.addWidget(self._sh_bevel_hl_opacity); row.addStretch(); bc.addLayout(row)

        row = QHBoxLayout(); row.addWidget(QLabel("Shadow:"))
        self._sh_bevel_sh_btn = QPushButton(); self._sh_bevel_sh_btn.setFixedSize(40, 25)
        self._sh_bevel_sh_btn.setToolTip("Click to choose the bevel shadow color")
        update_color_btn(
            self._sh_bevel_sh_btn,
            QColor(layer.bevel_shadow_color if layer else "#000000"),
        )
        self._sh_bevel_sh_btn.clicked.connect(self._on_sh_bevel_sh_color)
        row.addWidget(self._sh_bevel_sh_btn)
        self._sh_bevel_sh_opacity = QSpinBox()
        self._sh_bevel_sh_opacity.setRange(0, 100); self._sh_bevel_sh_opacity.setSuffix("%")
        self._sh_bevel_sh_opacity.setFixedWidth(65)
        self._sh_bevel_sh_opacity.setToolTip("Bevel shadow opacity (0 – 100%)")
        self._sh_bevel_sh_opacity.setValue(int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._sh_bevel_sh_opacity.valueChanged.connect(self._on_sh_bevel_sh_opacity)
        row.addWidget(self._sh_bevel_sh_opacity); row.addStretch(); bc.addLayout(row)

        gl.addWidget(self._sh_bevel_container)
        self._sh_bevel_container.setEnabled(layer.bevel_enabled if layer else False)

        # --- Structure sub-section (bump-map via a tiled texture) ---
        self._sh_struct_cb = QCheckBox("Enable Structure")
        self._sh_struct_cb.setChecked(layer.structure_enabled if layer else False)
        self._sh_struct_cb.setToolTip("Apply a texture-based bump map (structure) to the bevel")
        self._sh_struct_cb.toggled.connect(self._on_sh_struct_toggled)
        gl.addWidget(self._sh_struct_cb)

        self._sh_struct_container = QWidget()
        stc = QVBoxLayout(self._sh_struct_container); stc.setContentsMargins(0, 0, 0, 0)

        tex_row = QHBoxLayout(); tex_row.addWidget(QLabel("Texture:"))
        self._sh_struct_tex_combo = QComboBox()
        self._sh_struct_tex_combo.setMinimumWidth(100)
        self._sh_struct_tex_combo.setToolTip("Texture used as a bump map for the structure effect")
        self._refresh_sh_struct_tex_combo(layer)
        self._sh_struct_tex_combo.currentIndexChanged.connect(self._on_sh_struct_tex_changed)
        tex_row.addWidget(self._sh_struct_tex_combo, 1)
        stc.addLayout(tex_row)

        self._sh_struct_scale_slider, self._sh_struct_scale_spin = self._sh_slider_spin_row(
            stc, "Scale:", 10, 1000, int((layer.structure_scale if layer else 1.0) * 100),
            0.1, 10.0, 0.1, 2, layer.structure_scale if layer else 1.0,
            self._on_sh_struct_scale_slider, self._on_sh_struct_scale_spin)
        self._sh_struct_depth_slider, self._sh_struct_depth_spin = self._sh_slider_spin_row(
            stc, "Depth:", 0, 100, int(layer.structure_depth if layer else 50),
            0, 100, 1, 0, int(layer.structure_depth if layer else 50),
            self._on_sh_struct_depth_slider, self._on_sh_struct_depth_spin)

        self._sh_struct_invert_cb = QCheckBox("Invert")
        self._sh_struct_invert_cb.setChecked(layer.structure_invert if layer else False)
        self._sh_struct_invert_cb.setToolTip("Invert the structure bump map (swap highlight and shadow)")
        self._sh_struct_invert_cb.toggled.connect(self._on_sh_struct_invert)
        stc.addWidget(self._sh_struct_invert_cb)

        gl.addWidget(self._sh_struct_container)
        self._sh_struct_container.setEnabled(layer.structure_enabled if layer else False)

        parent_layout.addWidget(box)

    def _on_sh_outline_above_toggled(self, checked: bool) -> None:
        self._set_shape_layer("outline_above_effects", bool(checked))

    # --- Shadow handlers ---
    def _on_sh_shadow_toggled(self, checked):
        self._sh_shadow_container.setEnabled(checked)
        self._set_shape_layer("shadow_enabled", bool(checked))
    def _on_sh_shadow_type(self, text):
        self._set_shape_layer("shadow_type", "inner" if text == "Inner" else "outer")
    def _on_sh_shadow_color(self):
        layer = self._active_shape_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.shadow_color), self.dock, "Shadow Color")
        if c.isValid():
            update_color_btn(self._sh_shadow_color_btn, c)
            self._set_shape_layer("shadow_color", c.name())
    def _on_sh_shadow_opacity_slider(self, v):
        self._sh_shadow_opacity_spin.blockSignals(True)
        self._sh_shadow_opacity_spin.setValue(v)
        self._sh_shadow_opacity_spin.blockSignals(False)
        self._set_shape_layer("shadow_opacity", v / 100.0)
    def _on_sh_shadow_opacity_spin(self, v):
        self._sh_shadow_opacity_slider.blockSignals(True)
        self._sh_shadow_opacity_slider.setValue(v)
        self._sh_shadow_opacity_slider.blockSignals(False)
        self._set_shape_layer("shadow_opacity", v / 100.0)
    def _on_sh_shadow_angle_slider(self, v):
        self._sh_shadow_angle_spin.blockSignals(True); self._sh_shadow_angle_spin.setValue(int(v))
        self._sh_shadow_angle_spin.blockSignals(False); self._set_shape_layer("shadow_angle", float(v))
    def _on_sh_shadow_angle_spin(self, v):
        self._sh_shadow_angle_slider.blockSignals(True); self._sh_shadow_angle_slider.setValue(int(v))
        self._sh_shadow_angle_slider.blockSignals(False); self._set_shape_layer("shadow_angle", float(v))
    def _on_sh_shadow_dist_slider(self, v):
        self._sh_shadow_dist_spin.blockSignals(True); self._sh_shadow_dist_spin.setValue(float(v))
        self._sh_shadow_dist_spin.blockSignals(False); self._set_shape_layer("shadow_distance", float(v))
    def _on_sh_shadow_dist_spin(self, v):
        self._sh_shadow_dist_slider.blockSignals(True); self._sh_shadow_dist_slider.setValue(int(v))
        self._sh_shadow_dist_slider.blockSignals(False); self._set_shape_layer("shadow_distance", float(v))
    def _on_sh_shadow_spread_slider(self, v):
        self._sh_shadow_spread_spin.blockSignals(True); self._sh_shadow_spread_spin.setValue(int(v))
        self._sh_shadow_spread_spin.blockSignals(False); self._set_shape_layer("shadow_spread", float(v))
    def _on_sh_shadow_spread_spin(self, v):
        self._sh_shadow_spread_slider.blockSignals(True); self._sh_shadow_spread_slider.setValue(int(v))
        self._sh_shadow_spread_slider.blockSignals(False); self._set_shape_layer("shadow_spread", float(v))
    def _on_sh_shadow_size_slider(self, v):
        self._sh_shadow_size_spin.blockSignals(True); self._sh_shadow_size_spin.setValue(float(v))
        self._sh_shadow_size_spin.blockSignals(False); self._set_shape_layer("shadow_size", float(v))
    def _on_sh_shadow_size_spin(self, v):
        self._sh_shadow_size_slider.blockSignals(True); self._sh_shadow_size_slider.setValue(int(v))
        self._sh_shadow_size_slider.blockSignals(False); self._set_shape_layer("shadow_size", float(v))

    # --- Bevel handlers ---
    def _on_sh_bevel_toggled(self, checked):
        self._sh_bevel_container.setEnabled(checked)
        self._set_shape_layer("bevel_enabled", bool(checked))
    def _on_sh_bevel_type(self, text):
        self._set_shape_layer("bevel_type", "outer" if text == "Outer" else "inner")
    def _on_sh_bevel_angle_slider(self, v):
        self._sh_bevel_angle_spin.blockSignals(True); self._sh_bevel_angle_spin.setValue(int(v))
        self._sh_bevel_angle_spin.blockSignals(False); self._set_shape_layer("bevel_angle", float(v))
    def _on_sh_bevel_angle_spin(self, v):
        self._sh_bevel_angle_slider.blockSignals(True); self._sh_bevel_angle_slider.setValue(int(v))
        self._sh_bevel_angle_slider.blockSignals(False); self._set_shape_layer("bevel_angle", float(v))
    def _on_sh_bevel_size_slider(self, v):
        val = v / 2.0
        self._sh_bevel_size_spin.blockSignals(True); self._sh_bevel_size_spin.setValue(val)
        self._sh_bevel_size_spin.blockSignals(False); self._set_shape_layer("bevel_size", val)
    def _on_sh_bevel_size_spin(self, v):
        self._sh_bevel_size_slider.blockSignals(True); self._sh_bevel_size_slider.setValue(int(v * 2))
        self._sh_bevel_size_slider.blockSignals(False); self._set_shape_layer("bevel_size", float(v))
    def _on_sh_bevel_depth_slider(self, v):
        val = v / 100.0
        self._sh_bevel_depth_spin.blockSignals(True); self._sh_bevel_depth_spin.setValue(val)
        self._sh_bevel_depth_spin.blockSignals(False); self._set_shape_layer("bevel_depth", val)
    def _on_sh_bevel_depth_spin(self, v):
        self._sh_bevel_depth_slider.blockSignals(True); self._sh_bevel_depth_slider.setValue(int(v * 100))
        self._sh_bevel_depth_slider.blockSignals(False); self._set_shape_layer("bevel_depth", float(v))
    def _on_sh_bevel_hl_color(self):
        layer = self._active_shape_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.bevel_highlight_color), self.dock, "Highlight")
        if c.isValid():
            update_color_btn(self._sh_bevel_hl_btn, c)
            self._set_shape_layer("bevel_highlight_color", c.name())
    def _on_sh_bevel_hl_opacity(self, v: int):
        self._set_shape_layer("bevel_highlight_opacity", v / 100.0)
    def _on_sh_bevel_sh_color(self):
        layer = self._active_shape_layer()
        if layer is None: return
        c = QColorDialog.getColor(QColor(layer.bevel_shadow_color), self.dock, "Shadow Color")
        if c.isValid():
            update_color_btn(self._sh_bevel_sh_btn, c)
            self._set_shape_layer("bevel_shadow_color", c.name())
    def _on_sh_bevel_sh_opacity(self, v: int):
        self._set_shape_layer("bevel_shadow_opacity", v / 100.0)

    # --- Structure (texture bump-map) ---

    def _refresh_sh_struct_tex_combo(self, layer) -> None:
        """Structure picker — Pattern library (Edit > Edit Patterns…)."""
        from app.io.pattern_library import load_catalog as _load_patterns
        self._sh_struct_tex_combo.blockSignals(True)
        self._sh_struct_tex_combo.clear()
        self._sh_struct_tex_combo.addItem("(None)", "")
        patterns = _load_patterns().patterns
        current_id = (layer.structure_pattern_id if layer else None) or ""
        sel_idx = 0
        for i, pat in enumerate(patterns, start=1):
            self._sh_struct_tex_combo.addItem(pat.display_name, pat.id)
            if pat.id == current_id:
                sel_idx = i
        self._sh_struct_tex_combo.setCurrentIndex(sel_idx)
        self._sh_struct_tex_combo.blockSignals(False)

    def _on_sh_struct_toggled(self, checked):
        self._sh_struct_container.setEnabled(checked)
        self._set_shape_layer("structure_enabled", bool(checked))

    def _on_sh_struct_tex_changed(self, idx: int):
        tex_id = self._sh_struct_tex_combo.itemData(idx) or ""
        self._set_shape_layer("structure_pattern_id", tex_id or None)

    def _on_sh_struct_scale_slider(self, v):
        val = v / 100.0
        self._sh_struct_scale_spin.blockSignals(True)
        self._sh_struct_scale_spin.setValue(val)
        self._sh_struct_scale_spin.blockSignals(False)
        self._set_shape_layer("structure_scale", val)

    def _on_sh_struct_scale_spin(self, v):
        self._sh_struct_scale_slider.blockSignals(True)
        self._sh_struct_scale_slider.setValue(int(v * 100))
        self._sh_struct_scale_slider.blockSignals(False)
        self._set_shape_layer("structure_scale", float(v))

    def _on_sh_struct_depth_slider(self, v):
        self._sh_struct_depth_spin.blockSignals(True)
        self._sh_struct_depth_spin.setValue(int(v))
        self._sh_struct_depth_spin.blockSignals(False)
        self._set_shape_layer("structure_depth", float(v))

    def _on_sh_struct_depth_spin(self, v):
        self._sh_struct_depth_slider.blockSignals(True)
        self._sh_struct_depth_slider.setValue(int(v))
        self._sh_struct_depth_slider.blockSignals(False)
        self._set_shape_layer("structure_depth", float(v))

    def _on_sh_struct_invert(self, checked):
        self._set_shape_layer("structure_invert", bool(checked))
