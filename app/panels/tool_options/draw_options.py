"""Draw tool options builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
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
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.commands.draw_commands import (
    DrawAddChannelCommand,
    DrawEditChannelCommand,
    DrawMoveChannelCommand,
    DrawRemoveChannelCommand,
    EditDrawLayerEffectsCommand,
)
from app.io.brush_library import (
    BrushCatalog,
    LibraryBrush,
    load_catalog as load_brush_catalog,
)
from app.io.draw_preset_manager import (
    DrawPreset,
    delete_draw_preset,
    is_builtin_draw_preset,
    list_draw_presets,
    load_draw_preset,
    save_draw_preset,
)
from app.panels.brush_manager_dialog import BrushManagerDialog
from app.panels.texture_manager_dialog import TextureManagerDialog
from app.panels.tool_options.sidebar_widgets import (
    BrushBrowserSidebar,
    ChannelBrowserSidebar,
    DrawPresetSidebar,
    TextureBrowserSidebar,
    render_draw_preview,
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
from app.layers.draw_layer import DrawLayer
from app.models.draw_object import DrawChannel
from app.panels.tool_options.helpers import (
    PALETTE_GRID_COLS,
    install_texture_doubleclick,
    make_palette_row,
    make_palette_swatch,
    style_palette_swatch,
    update_color_btn,
)
from app.tools.draw_tool import DrawTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel

_BRUSH_THUMB = 48
_BRUSH_COLS = 3
_TEX_THUMB = 48
_TEX_COLS = 3


class DrawOptions:
    """Builds and manages the draw tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._tool: DrawTool | None = None
        self._brush_catalog: BrushCatalog | None = None
        self._brush_buttons: dict[str, QToolButton] = {}
        self._brush_thumb_cache: dict[str, QPixmap] = {}
        self._texture_catalog: TextureCatalog | None = None
        self._texture_buttons: dict[str, QToolButton] = {}
        self._texture_thumb_cache: dict[str, QPixmap] = {}
        self._brush_sidebar = None
        self._texture_sidebar: TextureBrowserSidebar | None = None
        self._channel_sidebar: ChannelBrowserSidebar | None = None
        self._d_selected_palette_idx: int = -1
        self._d_current_palette: ColorPalette | None = None
        self._d_palette_color_buttons: list[QPushButton] = []
        self._channel_list: QListWidget | None = None
        self._ch_mode_group: QButtonGroup | None = None
        self._updating_ui: bool = False
        # Edge bleeding controls
        self._edge_group: QGroupBox | None = None
        self._edge_enable_cb: QCheckBox | None = None
        self._edge_container: QWidget | None = None
        self._edge_color_btn: QPushButton | None = None
        self._edge_color_hex: str = "#aaccee"
        self._edge_dist_slider: QSlider | None = None
        self._edge_dist_spin: QDoubleSpinBox | None = None
        self._edge_noise_slider: QSlider | None = None
        self._edge_noise_spin: QDoubleSpinBox | None = None
        # Paint-mode (Color/Texture) controls for Edge Bleeding — same
        # idiom as the Outline group below.
        self._eb_pm_color_btn: QPushButton | None = None
        self._eb_pm_tex_btn: QPushButton | None = None
        self._eb_pm_group: QButtonGroup | None = None
        self._eb_color_container: QGroupBox | None = None
        self._eb_tex_container: QGroupBox | None = None
        self._eb_selected_palette_idx: int = -1
        self._eb_current_palette: ColorPalette | None = None
        self._eb_palette_color_buttons: list[QPushButton] = []
        self._eb_palette_combo: QComboBox | None = None
        self._eb_color_grid_widget: QWidget | None = None
        self._eb_color_grid_layout: QGridLayout | None = None
        self._eb_tex_game_combo: QComboBox | None = None
        self._eb_tex_category_combo: QComboBox | None = None
        self._eb_tex_search_edit: QLineEdit | None = None
        self._eb_tex_scroll: QScrollArea | None = None
        self._eb_tex_grid_layout: QGridLayout | None = None
        self._eb_tex_buttons: dict[str, QToolButton] = {}
        self._eb_tex_thumb_cache: dict[str, QPixmap] = {}
        self._eb_tex_zoom_slider: QSlider | None = None
        self._eb_tex_zoom_spin: QDoubleSpinBox | None = None
        self._eb_tex_rot_slider: QSlider | None = None
        self._eb_tex_rot_spin: QSpinBox | None = None
        self._eb_tex_rot_buttons: list[QPushButton] = []

        # Debounce timer for edge bleeding sliders (300ms delay)
        self._edge_debounce = QTimer()
        self._edge_debounce.setSingleShot(True)
        self._edge_debounce.setInterval(300)
        self._edge_debounce.timeout.connect(self._edge_debounce_fire)
        self._edge_pending_changes: dict[str, object] = {}

    def create(self, tool: DrawTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)
        self._tool = tool
        self._brush_buttons = {}
        self._texture_buttons = {}
        self._updating_ui = False

        self._brush_catalog = load_brush_catalog()
        self._texture_catalog = load_texture_catalog()

        # ===== Mode group (Draw / Erase) =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        draw_btn = QPushButton("Draw")
        draw_btn.setCheckable(True)
        draw_btn.setChecked(tool.mode == "draw")
        draw_btn.setToolTip("Paint on the active channel mask using the selected brush")
        fill_btn = QPushButton("Fill")
        fill_btn.setCheckable(True)
        fill_btn.setChecked(tool.mode == "fill")
        fill_btn.setToolTip(
            "Click to flood-fill the enclosed area in the active channel mask"
        )
        erase_btn = QPushButton("Erase")
        erase_btn.setCheckable(True)
        erase_btn.setChecked(tool.mode == "erase")
        erase_btn.setToolTip("Erase from the active channel mask using a hard-edged brush")
        scatter_btn = QPushButton("Scatter")
        scatter_btn.setCheckable(True)
        scatter_btn.setChecked(tool.mode == "scatter")
        scatter_btn.setToolTip(
            "Scatter many brush stamps at once over a lasso region or "
            "hex selection — single undoable batch"
        )
        self._de_group = QButtonGroup(widget)
        self._de_group.setExclusive(True)
        self._de_group.addButton(draw_btn, 0)
        self._de_group.addButton(fill_btn, 1)
        self._de_group.addButton(erase_btn, 2)
        self._de_group.addButton(scatter_btn, 3)
        self._de_group.idToggled.connect(self._on_de_mode_changed)
        # 2×2 grid: Draw / Scatter on row 0, Fill / Erase on row 1.
        de_grid = QGridLayout()
        de_grid.setSpacing(4)
        de_grid.addWidget(draw_btn, 0, 0)
        de_grid.addWidget(scatter_btn, 0, 1)
        de_grid.addWidget(fill_btn, 1, 0)
        de_grid.addWidget(erase_btn, 1, 1)
        mode_gl.addLayout(de_grid)

        # (Fill-mode Expand slider moved into its own group below the Mode group.)

        layout.addWidget(mode_group)

        # ===== Eraser group (visible only in Erase mode) =====
        # Unified across Image / Asset / Draw layers: Size, Hardness,
        # Restore Erase Mask button.
        self._eraser_group = QGroupBox("Eraser")
        eraser_gl = QVBoxLayout(self._eraser_group)
        eraser_gl.setContentsMargins(6, 4, 6, 4)
        eraser_gl.setSpacing(4)

        # Size — maps 0.1 – 500.0 px (10× slider step for fine control).
        erase_size_row = QHBoxLayout()
        erase_size_row.addWidget(QLabel("Size:"))
        self._erase_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_size_slider.setRange(1, 5000)
        self._erase_size_slider.setValue(max(1, round(tool.brush_size * 10)))
        self._erase_size_slider.setToolTip(
            "Erase brush diameter in px (0.1 – 500.0); "
            "Ctrl+drag on canvas to resize"
        )
        self._erase_size_slider.valueChanged.connect(self._on_erase_size_slider)
        erase_size_row.addWidget(self._erase_size_slider, stretch=1)
        self._erase_size_spin = QDoubleSpinBox()
        self._erase_size_spin.setRange(0.1, 500.0)
        self._erase_size_spin.setSingleStep(0.1)
        self._erase_size_spin.setDecimals(1)
        self._erase_size_spin.setValue(tool.brush_size)
        self._erase_size_spin.setSuffix(" px")
        self._erase_size_spin.setFixedWidth(80)
        self._erase_size_spin.setToolTip("Erase brush diameter in px (0.1 – 500.0)")
        self._erase_size_spin.valueChanged.connect(self._on_erase_size_spin)
        erase_size_row.addWidget(self._erase_size_spin)
        eraser_gl.addLayout(erase_size_row)

        # Hardness — separate from the Draw-brush Hardness so adjusting
        # here doesn't change the draw hardness the user set earlier.
        erase_hard_row = QHBoxLayout()
        erase_hard_row.addWidget(QLabel("Hardness:"))
        self._erase_hard_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_hard_slider.setRange(0, 100)
        self._erase_hard_slider.setValue(
            int(round(float(getattr(tool, "erase_hardness", 1.0)) * 100))
        )
        self._erase_hard_slider.setToolTip(
            "Eraser hardness (0 – 100 %).  100 % = sharp circular edge.  "
            "Lower values soften the eraser so the boundary fades into "
            "the painted mask."
        )
        self._erase_hard_slider.valueChanged.connect(self._on_erase_hard_slider)
        erase_hard_row.addWidget(self._erase_hard_slider, stretch=1)
        self._erase_hard_spin = QSpinBox()
        self._erase_hard_spin.setRange(0, 100)
        self._erase_hard_spin.setSuffix(" %")
        self._erase_hard_spin.setFixedWidth(70)
        self._erase_hard_spin.setValue(
            int(round(float(getattr(tool, "erase_hardness", 1.0)) * 100))
        )
        self._erase_hard_spin.setToolTip("Eraser hardness (0 – 100 %)")
        self._erase_hard_spin.valueChanged.connect(self._on_erase_hard_spin)
        erase_hard_row.addWidget(self._erase_hard_spin)
        eraser_gl.addLayout(erase_hard_row)

        # Restore button — clears the ACTIVE channel's mask entirely so
        # every painted pixel on that channel is gone in one click.
        # Destructive, uses an undoable command so the user can revert.
        self._erase_restore_btn = QPushButton("Restore Erase Mask")
        self._erase_restore_btn.setToolTip(
            "Clear the ACTIVE channel's mask — every painted pixel on "
            "this channel is removed in one step.  Undoable."
        )
        self._erase_restore_btn.clicked.connect(self._on_erase_restore)
        eraser_gl.addWidget(self._erase_restore_btn)

        self._eraser_group.setVisible(tool.mode == "erase")
        layout.addWidget(self._eraser_group)

        # ===== Fill group (visible only in Fill mode; top of panel) =====
        self._fill_mode_group = QGroupBox("Fill")
        _fill_gl = QVBoxLayout(self._fill_mode_group)
        _fill_gl.setContentsMargins(6, 4, 6, 4)
        _fill_gl.setSpacing(4)
        self._expand_row_widget = QWidget()
        expand_row = QHBoxLayout(self._expand_row_widget)
        expand_row.setContentsMargins(0, 0, 0, 0)
        expand_row.addWidget(QLabel("Expand:"))
        self._fill_expand_slider = QSlider(Qt.Orientation.Horizontal)
        self._fill_expand_slider.setRange(0, 10)
        self._fill_expand_slider.setValue(tool.fill_expand_px)
        self._fill_expand_slider.setToolTip(
            "Expand the filled area into the surrounding walls by this many pixels "
            "to close hairline gaps at the boundary"
        )
        self._fill_expand_slider.valueChanged.connect(self._on_fill_expand_changed)
        expand_row.addWidget(self._fill_expand_slider, stretch=1)
        self._fill_expand_lbl = QLabel(f"{tool.fill_expand_px} px")
        self._fill_expand_lbl.setFixedWidth(32)
        expand_row.addWidget(self._fill_expand_lbl)
        _fill_gl.addWidget(self._expand_row_widget)
        self._fill_mode_group.setVisible(tool.mode == "fill")
        layout.addWidget(self._fill_mode_group)

        # ===== Scatter group (visible only in Scatter mode) =====
        self._scatter_group = QGroupBox("Scatter")
        _sc_gl = QVBoxLayout(self._scatter_group)
        _sc_gl.setContentsMargins(6, 4, 6, 4)
        _sc_gl.setSpacing(4)

        # Region sub-mode: Lasso | Hex Select
        _sc_region_row = QHBoxLayout()
        _sc_region_row.addWidget(QLabel("Region:"))
        self._sc_region_lasso_btn = QPushButton("Lasso")
        self._sc_region_lasso_btn.setCheckable(True)
        self._sc_region_lasso_btn.setChecked(tool.scatter_region_mode == "lasso")
        self._sc_region_lasso_btn.setToolTip(
            "Freehand-drag with the left mouse button to enclose a region"
        )
        self._sc_region_hex_btn = QPushButton("Hex Select")
        self._sc_region_hex_btn.setCheckable(True)
        self._sc_region_hex_btn.setChecked(tool.scatter_region_mode == "hex")
        self._sc_region_hex_btn.setToolTip(
            "Click (or drag) hexes to select them; right-click to remove"
        )
        self._sc_region_path_btn = QPushButton("Path")
        self._sc_region_path_btn.setCheckable(True)
        self._sc_region_path_btn.setChecked(tool.scatter_region_mode == "path")
        self._sc_region_path_btn.setToolTip(
            "Freehand-draw a line with the left mouse button; stamps are "
            "distributed along it with optional perpendicular jitter"
        )
        self._sc_region_group = QButtonGroup(widget)
        self._sc_region_group.setExclusive(True)
        self._sc_region_group.addButton(self._sc_region_lasso_btn, 0)
        self._sc_region_group.addButton(self._sc_region_hex_btn, 1)
        self._sc_region_group.addButton(self._sc_region_path_btn, 2)
        self._sc_region_group.idToggled.connect(self._on_sc_region_changed)
        _sc_region_row.addWidget(self._sc_region_lasso_btn)
        _sc_region_row.addWidget(self._sc_region_hex_btn)
        _sc_region_row.addWidget(self._sc_region_path_btn)
        _sc_gl.addLayout(_sc_region_row)

        # Count vs Density toggle
        _sc_amount_row = QHBoxLayout()
        _sc_amount_row.addWidget(QLabel("Amount:"))
        self._sc_amount_count_btn = QPushButton("Count")
        self._sc_amount_count_btn.setCheckable(True)
        self._sc_amount_count_btn.setChecked(tool.scatter_count_mode == "count")
        self._sc_amount_count_btn.setToolTip(
            "Absolute number of stamps placed in the region"
        )
        self._sc_amount_dens_btn = QPushButton("Density")
        self._sc_amount_dens_btn.setCheckable(True)
        self._sc_amount_dens_btn.setChecked(tool.scatter_count_mode == "density")
        self._sc_amount_dens_btn.setToolTip(
            "Stamps per 1000 world²; total scales with region area"
        )
        self._sc_amount_group = QButtonGroup(widget)
        self._sc_amount_group.setExclusive(True)
        self._sc_amount_group.addButton(self._sc_amount_count_btn, 0)
        self._sc_amount_group.addButton(self._sc_amount_dens_btn, 1)
        self._sc_amount_group.idToggled.connect(self._on_sc_amount_mode_changed)
        _sc_amount_row.addWidget(self._sc_amount_count_btn)
        _sc_amount_row.addWidget(self._sc_amount_dens_btn)
        _sc_gl.addLayout(_sc_amount_row)

        # Count slider (visible in count mode)
        self._sc_count_container = QWidget()
        _sc_count_vl = QVBoxLayout(self._sc_count_container)
        _sc_count_vl.setContentsMargins(0, 0, 0, 0)
        _sc_count_row = QHBoxLayout()
        _sc_count_row.addWidget(QLabel("Count:"))
        self._sc_count_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_count_slider.setRange(1, 500)
        self._sc_count_slider.setValue(int(tool.scatter_count))
        self._sc_count_slider.valueChanged.connect(self._on_sc_count_slider)
        _sc_count_row.addWidget(self._sc_count_slider, 1)
        self._sc_count_spin = QSpinBox()
        self._sc_count_spin.setRange(1, 5000)
        self._sc_count_spin.setValue(int(tool.scatter_count))
        self._sc_count_spin.valueChanged.connect(self._on_sc_count_spin)
        _sc_count_row.addWidget(self._sc_count_spin)
        _sc_count_vl.addLayout(_sc_count_row)
        _sc_gl.addWidget(self._sc_count_container)

        # Density slider (visible in density mode)
        self._sc_density_container = QWidget()
        _sc_dens_vl = QVBoxLayout(self._sc_density_container)
        _sc_dens_vl.setContentsMargins(0, 0, 0, 0)
        _sc_dens_row = QHBoxLayout()
        _sc_dens_row.addWidget(QLabel("Density:"))
        self._sc_density_slider = QSlider(Qt.Orientation.Horizontal)
        # Slider stores density × 10 (1..200 = 0.1..20.0 per 1000 world²)
        self._sc_density_slider.setRange(1, 200)
        self._sc_density_slider.setValue(max(1, int(tool.scatter_density * 10)))
        self._sc_density_slider.setToolTip(
            "Stamps per 1000 world² (map area) — the actual count scales "
            "with the region's area"
        )
        self._sc_density_slider.valueChanged.connect(self._on_sc_density_slider)
        _sc_dens_row.addWidget(self._sc_density_slider, 1)
        self._sc_density_spin = QDoubleSpinBox()
        self._sc_density_spin.setRange(0.1, 20.0)
        self._sc_density_spin.setSingleStep(0.1)
        self._sc_density_spin.setDecimals(1)
        self._sc_density_spin.setValue(float(tool.scatter_density))
        self._sc_density_spin.valueChanged.connect(self._on_sc_density_spin)
        _sc_dens_row.addWidget(self._sc_density_spin)
        _sc_dens_vl.addLayout(_sc_dens_row)
        _sc_gl.addWidget(self._sc_density_container)

        # Path-region-only controls: Per-Length density + Width +
        # Smoothness.  Visible only when scatter_region_mode == "path";
        # hides the generic Count / Density / Distribution rows because
        # area-based counting doesn't apply to a linear region.
        self._sc_path_container = QWidget()
        _sc_path_vl = QVBoxLayout(self._sc_path_container)
        _sc_path_vl.setContentsMargins(0, 0, 0, 0)
        _sc_path_vl.setSpacing(4)

        # Per-Length density
        _sc_pl_row = QHBoxLayout()
        _sc_pl_row.addWidget(QLabel("Per 100 wu:"))
        self._sc_pl_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pl_slider.setRange(1, 200)  # 0.1 .. 20.0 per 100 wu
        self._sc_pl_slider.setValue(max(1, int(tool.scatter_path_density * 10)))
        self._sc_pl_slider.setToolTip(
            "Stamps per 100 world-unit path length (total count scales "
            "with the drawn path's arc length)"
        )
        self._sc_pl_slider.valueChanged.connect(self._on_sc_pl_slider)
        _sc_pl_row.addWidget(self._sc_pl_slider, 1)
        self._sc_pl_spin = QDoubleSpinBox()
        self._sc_pl_spin.setRange(0.1, 20.0)
        self._sc_pl_spin.setSingleStep(0.1)
        self._sc_pl_spin.setDecimals(1)
        self._sc_pl_spin.setValue(float(tool.scatter_path_density))
        self._sc_pl_spin.valueChanged.connect(self._on_sc_pl_spin)
        _sc_pl_row.addWidget(self._sc_pl_spin)
        _sc_path_vl.addLayout(_sc_pl_row)

        # Width (perpendicular jitter range)
        _sc_pw_row = QHBoxLayout()
        _sc_pw_row.addWidget(QLabel("Width:"))
        self._sc_pw_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pw_slider.setRange(0, 200)
        self._sc_pw_slider.setValue(int(tool.scatter_path_width))
        self._sc_pw_slider.setToolTip(
            "Perpendicular jitter range in world units "
            "(0 = all stamps sit exactly on the centreline)"
        )
        self._sc_pw_slider.valueChanged.connect(self._on_sc_pw_slider)
        _sc_pw_row.addWidget(self._sc_pw_slider, 1)
        self._sc_pw_spin = QDoubleSpinBox()
        self._sc_pw_spin.setRange(0.0, 500.0)
        self._sc_pw_spin.setSingleStep(1.0)
        self._sc_pw_spin.setDecimals(1)
        self._sc_pw_spin.setValue(float(tool.scatter_path_width))
        self._sc_pw_spin.valueChanged.connect(self._on_sc_pw_spin)
        _sc_pw_row.addWidget(self._sc_pw_spin)
        _sc_path_vl.addLayout(_sc_pw_row)

        # Smoothness (Douglas-Peucker + Catmull-Rom)
        _sc_ps_row = QHBoxLayout()
        _sc_ps_row.addWidget(QLabel("Smoothness:"))
        self._sc_ps_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_ps_slider.setRange(0, 100)
        self._sc_ps_slider.setValue(int(tool.scatter_path_smoothness * 100))
        self._sc_ps_slider.setToolTip(
            "0 % = raw freehand polyline, higher = more simplification "
            "and smoother Catmull-Rom curvature"
        )
        self._sc_ps_slider.valueChanged.connect(self._on_sc_ps_slider)
        _sc_ps_row.addWidget(self._sc_ps_slider, 1)
        self._sc_ps_spin = QSpinBox()
        self._sc_ps_spin.setRange(0, 100)
        self._sc_ps_spin.setSuffix(" %")
        self._sc_ps_spin.setValue(int(tool.scatter_path_smoothness * 100))
        self._sc_ps_spin.valueChanged.connect(self._on_sc_ps_spin)
        _sc_ps_row.addWidget(self._sc_ps_spin)
        _sc_path_vl.addLayout(_sc_ps_row)

        # Along-jitter (shift stamps forward/backward along the centreline).
        _sc_pa_row = QHBoxLayout()
        _sc_pa_row.addWidget(QLabel("Along Jitter:"))
        self._sc_pa_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pa_slider.setRange(0, 100)
        self._sc_pa_slider.setValue(int(tool.scatter_path_along_jitter * 100))
        self._sc_pa_slider.setToolTip(
            "Randomly shift each stamp forward/backward along the "
            "centreline.  0 % = exact arc-length steps, 100 % = each "
            "stamp may move up to half a slice in either direction "
            "(breaks up the regular spacing)"
        )
        self._sc_pa_slider.valueChanged.connect(self._on_sc_pa_slider)
        _sc_pa_row.addWidget(self._sc_pa_slider, 1)
        self._sc_pa_spin = QSpinBox()
        self._sc_pa_spin.setRange(0, 100)
        self._sc_pa_spin.setSuffix(" %")
        self._sc_pa_spin.setValue(int(tool.scatter_path_along_jitter * 100))
        self._sc_pa_spin.valueChanged.connect(self._on_sc_pa_spin)
        _sc_pa_row.addWidget(self._sc_pa_spin)
        _sc_path_vl.addLayout(_sc_pa_row)

        _sc_gl.addWidget(self._sc_path_container)

        # Regularity slider (always visible)
        _sc_reg_row = QHBoxLayout()
        _sc_reg_row.addWidget(QLabel("Regularity:"))
        self._sc_reg_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_reg_slider.setRange(0, 100)
        self._sc_reg_slider.setValue(int(tool.scatter_regularity * 100))
        self._sc_reg_slider.setToolTip(
            "0 % = fully random overlap allowed, 100 % = Poisson-disk "
            "spacing (stamps keep a minimum distance from each other)"
        )
        self._sc_reg_slider.valueChanged.connect(self._on_sc_reg_slider)
        _sc_reg_row.addWidget(self._sc_reg_slider, 1)
        self._sc_reg_spin = QSpinBox()
        self._sc_reg_spin.setRange(0, 100)
        self._sc_reg_spin.setSuffix(" %")
        self._sc_reg_spin.setValue(int(tool.scatter_regularity * 100))
        self._sc_reg_spin.valueChanged.connect(self._on_sc_reg_spin)
        _sc_reg_row.addWidget(self._sc_reg_spin)
        _sc_gl.addLayout(_sc_reg_row)

        # Distribution slider — radial density gradient (0 % = uniform,
        # 100 % = stamps concentrate at the region's centre).  Wrapped in
        # a container so Path region can hide it (doesn't apply to a
        # linear region).
        self._sc_dist_container = QWidget()
        _sc_dist_row = QHBoxLayout(self._sc_dist_container)
        _sc_dist_row.setContentsMargins(0, 0, 0, 0)
        _sc_dist_row.addWidget(QLabel("Distribution:"))
        self._sc_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_dist_slider.setRange(0, 100)
        self._sc_dist_slider.setValue(int(tool.scatter_distribution * 100))
        self._sc_dist_slider.setToolTip(
            "0 % = uniform (no effect); higher = stamps concentrate at "
            "the region's centre and thin out toward the boundary"
        )
        self._sc_dist_slider.valueChanged.connect(self._on_sc_dist_slider)
        _sc_dist_row.addWidget(self._sc_dist_slider, 1)
        self._sc_dist_spin = QSpinBox()
        self._sc_dist_spin.setRange(0, 100)
        self._sc_dist_spin.setSuffix(" %")
        self._sc_dist_spin.setValue(int(tool.scatter_distribution * 100))
        self._sc_dist_spin.valueChanged.connect(self._on_sc_dist_spin)
        _sc_dist_row.addWidget(self._sc_dist_spin)
        _sc_gl.addWidget(self._sc_dist_container)

        # Apply + Clear buttons
        _sc_btn_row = QHBoxLayout()
        self._sc_apply_btn = QPushButton("Apply")
        self._sc_apply_btn.setToolTip(
            "Paint all preview stamps into the active channel mask "
            "(single undo step).  Keyboard shortcut: Enter"
        )
        self._sc_apply_btn.clicked.connect(self._on_sc_apply)
        self._sc_apply_btn.setEnabled(False)
        _sc_btn_row.addWidget(self._sc_apply_btn)
        self._sc_clear_btn = QPushButton("Clear")
        self._sc_clear_btn.setToolTip(
            "Discard the current region and preview.  "
            "Keyboard shortcut: Esc"
        )
        self._sc_clear_btn.clicked.connect(self._on_sc_clear)
        _sc_btn_row.addWidget(self._sc_clear_btn)
        _sc_gl.addLayout(_sc_btn_row)

        self._scatter_group.setVisible(tool.mode == "scatter")
        layout.addWidget(self._scatter_group)

        # Sync the sub-containers to the initial mode.
        is_path = (tool.scatter_region_mode == "path")
        # Count/Density/amount-toggle and Distribution are only relevant
        # for area-based regions (lasso / hex); the path region has its
        # own Per-Length / Width / Smoothness group instead.
        self._sc_count_container.setVisible(
            not is_path and tool.scatter_count_mode == "count"
        )
        self._sc_density_container.setVisible(
            not is_path and tool.scatter_count_mode == "density"
        )
        self._sc_path_container.setVisible(is_path)
        self._sc_dist_container.setVisible(not is_path)
        self._sc_amount_count_btn.setEnabled(not is_path)
        self._sc_amount_dens_btn.setEnabled(not is_path)

        # Wire the Scatter stage callback so the Apply button + status label
        # reflect the live preview count.
        tool._scatter_changed_cb = self._on_scatter_changed

        # ===== Channels group =====
        self._channels_group = channels_group = QGroupBox("Channels")
        ch_gl = QVBoxLayout(channels_group)
        ch_gl.setContentsMargins(6, 4, 6, 4)
        ch_gl.setSpacing(4)

        self._channel_list = QListWidget()
        self._channel_list.setMaximumHeight(260)
        self._channel_list.setMinimumHeight(170)
        self._channel_list.currentRowChanged.connect(self._on_channel_row_changed)
        self._channel_list.itemDoubleClicked.connect(self._on_channel_item_double_clicked)
        ch_gl.addWidget(self._channel_list)

        self._ch_visible_cb = QCheckBox("Visible")
        self._ch_visible_cb.setToolTip("Toggle visibility of the active channel in the viewport")
        self._ch_visible_cb.setChecked(True)
        self._ch_visible_cb.toggled.connect(self._on_channel_visible_changed)
        ch_gl.addWidget(self._ch_visible_cb)

        # Button order (per user request): Add / Delete on top, Up / Down below.
        ch_addrm_row = QHBoxLayout()
        ch_addrm_row.setSpacing(4)
        add_ch_btn = QPushButton("Add")
        add_ch_btn.setToolTip("Add channel")
        add_ch_btn.clicked.connect(self._on_add_channel)
        rm_ch_btn = QPushButton("Delete")
        rm_ch_btn.setToolTip("Remove active channel")
        rm_ch_btn.clicked.connect(self._on_remove_channel)
        ch_addrm_row.addWidget(add_ch_btn, 1)
        ch_addrm_row.addWidget(rm_ch_btn, 1)
        ch_gl.addLayout(ch_addrm_row)

        ch_move_row = QHBoxLayout()
        ch_move_row.setSpacing(4)
        up_ch_btn = QPushButton("Up")
        up_ch_btn.setToolTip("Move channel up")
        up_ch_btn.clicked.connect(self._on_move_channel_up)
        dn_ch_btn = QPushButton("Down")
        dn_ch_btn.setToolTip("Move channel down")
        dn_ch_btn.clicked.connect(self._on_move_channel_down)
        ch_move_row.addWidget(up_ch_btn, 1)
        ch_move_row.addWidget(dn_ch_btn, 1)
        ch_gl.addLayout(ch_move_row)

        layout.addWidget(channels_group)

        # ===== Presets group =====
        # Applies to the ACTIVE channel: load pushes a saved preset's
        # channel-level fields into the current channel AND its
        # layer-level fields into the owning DrawLayer.  Save captures
        # the mirrored state of the active channel + layer.  Mirrors the
        # Path / Hexside preset UI pattern (combo + preview + expand-to-
        # sidebar + Load / Save / Del row).
        self._dp_preset_group = preset_group = QGroupBox("Presets")
        preset_gl = QVBoxLayout(preset_group)
        preset_gl.setContentsMargins(6, 4, 6, 4)
        preset_gl.setSpacing(4)

        self._dp_preview = QLabel()
        self._dp_preview.setFixedHeight(40)
        self._dp_preview.setScaledContents(False)
        from PySide6.QtWidgets import QSizePolicy as _QSizePolicy
        self._dp_preview.setSizePolicy(
            _QSizePolicy.Policy.Ignored, _QSizePolicy.Policy.Fixed,
        )
        self._dp_preview.setStyleSheet(
            "background-color: #d0d0d0; border: 1px solid #999; padding: 2px;"
        )
        self._dp_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preset_gl.addWidget(self._dp_preview)

        dp_combo_row = QHBoxLayout()
        self._dp_combo = QComboBox()
        self._dp_combo.setMinimumWidth(60)
        self._dp_combo.setToolTip("Select a saved draw preset")
        self._dp_combo.currentTextChanged.connect(self._dp_on_selected)
        dp_combo_row.addWidget(self._dp_combo, stretch=1)
        preset_gl.addLayout(dp_combo_row)

        self._dp_expand_btn = QPushButton("Expand")
        self._dp_expand_btn.setCheckable(True)
        self._dp_expand_btn.setToolTip("Show all draw presets in expanded sidebar")
        self._dp_expand_btn.clicked.connect(self._dp_on_toggle_sidebar)
        preset_gl.addWidget(self._dp_expand_btn)

        dp_btn_row = QHBoxLayout()
        dp_load_btn = QPushButton("Load")
        dp_load_btn.setToolTip(
            "Apply the selected preset to the active channel + layer "
            "(requires a channel to be selected)"
        )
        dp_load_btn.clicked.connect(self._dp_on_load)
        dp_btn_row.addWidget(dp_load_btn)
        dp_save_btn = QPushButton("Save")
        dp_save_btn.setToolTip(
            "Save the active channel + layer settings as a new preset"
        )
        dp_save_btn.clicked.connect(self._dp_on_save)
        dp_btn_row.addWidget(dp_save_btn)
        dp_del_btn = QPushButton("Delete")
        dp_del_btn.setToolTip("Delete the selected preset (user presets only)")
        dp_del_btn.clicked.connect(self._dp_on_delete)
        dp_btn_row.addWidget(dp_del_btn)
        preset_gl.addLayout(dp_btn_row)

        layout.addWidget(preset_group)

        # Preset sidebar handle (lazy-created on first expand).
        self._dp_preset_sidebar = None

        self._dp_refresh_combo()
        self._dp_update_preview()

        # ===== Brush group =====
        self._brush_group = brush_group = QGroupBox("Brush")
        brush_gl = QVBoxLayout(brush_group)
        brush_gl.setContentsMargins(6, 4, 6, 4)
        brush_gl.setSpacing(4)

        self._brush_scroll = QScrollArea()
        self._brush_scroll.setWidgetResizable(True)
        self._brush_scroll.setFixedHeight(210)
        self._brush_grid_container = QWidget()
        self._brush_grid = QGridLayout(self._brush_grid_container)
        self._brush_grid.setSpacing(4)
        self._brush_grid.setContentsMargins(2, 2, 2, 2)
        self._brush_scroll.setWidget(self._brush_grid_container)
        brush_gl.addWidget(self._brush_scroll)

        mgr_row = QHBoxLayout()
        manager_btn = QPushButton("Manager...")
        manager_btn.setToolTip("Open the brush manager to import or remove brushes")
        manager_btn.clicked.connect(self._on_open_brush_manager)
        mgr_row.addWidget(manager_btn)
        self._expand_btn = QPushButton("Expand")
        self._expand_btn.setToolTip("Show all brushes in expanded sidebar")
        self._expand_btn.setCheckable(True)
        self._expand_btn.clicked.connect(self._on_toggle_sidebar)
        mgr_row.addWidget(self._expand_btn)
        brush_gl.addLayout(mgr_row)

        # Size
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Size:"))
        self._size_slider = QSlider(Qt.Orientation.Horizontal)
        # Slider stores brush_size * 10  (range 1..5000 = 0.1..500.0 px)
        self._size_slider.setRange(1, 5000)
        self._size_slider.setValue(max(1, round(tool.brush_size * 10)))
        self._size_slider.setToolTip("Brush diameter in px (0.1 – 500.0)")
        self._size_slider.valueChanged.connect(self._on_size_slider)
        size_row.addWidget(self._size_slider, 1)
        self._size_spin = QDoubleSpinBox()
        self._size_spin.setRange(0.1, 500.0)
        self._size_spin.setSingleStep(0.1)
        self._size_spin.setDecimals(1)
        self._size_spin.setValue(tool.brush_size)
        self._size_spin.setToolTip("Brush diameter in px (0.1 – 500.0)")
        self._size_spin.valueChanged.connect(self._on_size_spin)
        size_row.addWidget(self._size_spin)
        brush_gl.addLayout(size_row)

        # --- Opacity / Hardness / Flow (moved from Channel Content) ---
        # These slider rows used to live inside the Channel Content group
        # (Color + Texture sub-variants for Opacity).  They are per-stamp
        # paint-behaviour knobs (not per-channel content), so they fit
        # more naturally right under Size inside the Brush group.
        #
        # Opacity has TWO containers because the Channel Content mode
        # toggles between Color and Texture, and the slider feedback
        # labels differ slightly.  Only one is visible at a time —
        # ``_update_channel_content`` flips the visibility.
        self._color_op_container = QWidget()
        col_op_row = QHBoxLayout(self._color_op_container)
        col_op_row.setContentsMargins(0, 0, 0, 0)
        col_op_row.addWidget(QLabel("Opacity:"))
        self._opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._opacity_slider.setRange(0, 100)
        self._opacity_slider.setValue(100)
        self._opacity_slider.setToolTip("Channel color opacity (0 – 100%)")
        self._opacity_slider.valueChanged.connect(self._on_opacity_slider)
        col_op_row.addWidget(self._opacity_slider, 1)
        self._opacity_spin = QSpinBox()
        self._opacity_spin.setRange(0, 100)
        self._opacity_spin.setSuffix("%")
        self._opacity_spin.setValue(100)
        self._opacity_spin.setToolTip("Channel color opacity (0 – 100%)")
        self._opacity_spin.valueChanged.connect(self._on_opacity_spin)
        col_op_row.addWidget(self._opacity_spin)
        brush_gl.addWidget(self._color_op_container)

        self._tex_op_container = QWidget()
        tex_op_row = QHBoxLayout(self._tex_op_container)
        tex_op_row.setContentsMargins(0, 0, 0, 0)
        tex_op_row.addWidget(QLabel("Opacity:"))
        self._tex_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_opacity_slider.setRange(0, 100)
        self._tex_opacity_slider.setValue(100)
        self._tex_opacity_slider.setToolTip("Channel texture opacity (0 – 100%)")
        self._tex_opacity_slider.valueChanged.connect(self._on_tex_opacity_slider)
        tex_op_row.addWidget(self._tex_opacity_slider, 1)
        self._tex_opacity_spin = QSpinBox()
        self._tex_opacity_spin.setRange(0, 100)
        self._tex_opacity_spin.setSuffix("%")
        self._tex_opacity_spin.setValue(100)
        self._tex_opacity_spin.setToolTip("Channel texture opacity (0 – 100%)")
        self._tex_opacity_spin.valueChanged.connect(self._on_tex_opacity_spin)
        tex_op_row.addWidget(self._tex_opacity_spin)
        brush_gl.addWidget(self._tex_op_container)

        hard_row = QHBoxLayout()
        hard_row.addWidget(QLabel("Hardness:"))
        self._hard_slider = QSlider(Qt.Orientation.Horizontal)
        self._hard_slider.setRange(0, 100)
        self._hard_slider.setValue(int(tool.hardness * 100))
        self._hard_slider.setToolTip("Edge hardness: 0.0 = soft feathered edge, 1.0 = hard crisp edge")
        self._hard_slider.valueChanged.connect(self._on_hard_slider)
        hard_row.addWidget(self._hard_slider, 1)
        self._hard_spin = QSpinBox()
        self._hard_spin.setRange(0, 100)
        self._hard_spin.setSuffix("%")
        self._hard_spin.setValue(int(round(tool.hardness * 100)))
        self._hard_spin.setToolTip("Edge hardness: 0 % = soft feathered edge, 100 % = hard crisp edge")
        self._hard_spin.valueChanged.connect(self._on_hard_spin)
        hard_row.addWidget(self._hard_spin)
        brush_gl.addLayout(hard_row)

        flow_row = QHBoxLayout()
        flow_row.addWidget(QLabel("Flow:"))
        self._flow_slider = QSlider(Qt.Orientation.Horizontal)
        self._flow_slider.setRange(1, 100)
        self._flow_slider.setValue(max(1, int(tool.flow * 100)))
        self._flow_slider.setToolTip("Accumulation rate per brush stamp (0.01 – 1.0); lower = more transparent per stroke")
        self._flow_slider.valueChanged.connect(self._on_flow_slider)
        flow_row.addWidget(self._flow_slider, 1)
        self._flow_spin = QSpinBox()
        self._flow_spin.setRange(1, 100)
        self._flow_spin.setSuffix("%")
        self._flow_spin.setValue(max(1, int(round(tool.flow * 100))))
        self._flow_spin.setToolTip("Accumulation rate per brush stamp (1 – 100 %); lower = more transparent per stroke")
        self._flow_spin.valueChanged.connect(self._on_flow_spin)
        flow_row.addWidget(self._flow_spin)
        brush_gl.addLayout(flow_row)

        # Random brush size
        self._random_size_cb = QCheckBox("Random Size")
        self._random_size_cb.setToolTip("Randomize brush size per stroke between Min and Max")
        self._random_size_cb.setChecked(tool.random_brush_size)
        self._random_size_cb.toggled.connect(self._on_random_size_toggled)
        brush_gl.addWidget(self._random_size_cb)

        self._random_size_details = QWidget()
        rsd_layout = QVBoxLayout(self._random_size_details)
        rsd_layout.setContentsMargins(12, 0, 0, 0)
        rsd_layout.setSpacing(2)

        min_row = QHBoxLayout()
        min_row.addWidget(QLabel("Min:"))
        self._rnd_min_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_min_slider.setRange(1, 5000)
        self._rnd_min_slider.setValue(max(1, round(tool.random_brush_min * 10)))
        self._rnd_min_slider.setToolTip("Minimum brush size for random mode (0.1 – 500.0 px)")
        self._rnd_min_slider.valueChanged.connect(self._on_rnd_min_slider)
        min_row.addWidget(self._rnd_min_slider, 1)
        self._rnd_min_spin = QDoubleSpinBox()
        self._rnd_min_spin.setRange(0.1, 500.0)
        self._rnd_min_spin.setSingleStep(0.1)
        self._rnd_min_spin.setDecimals(1)
        self._rnd_min_spin.setValue(tool.random_brush_min)
        self._rnd_min_spin.setToolTip("Minimum brush size for random mode (0.1 – 500.0 px)")
        self._rnd_min_spin.valueChanged.connect(self._on_rnd_min_spin)
        min_row.addWidget(self._rnd_min_spin)
        rsd_layout.addLayout(min_row)

        max_row = QHBoxLayout()
        max_row.addWidget(QLabel("Max:"))
        self._rnd_max_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_max_slider.setRange(1, 5000)
        self._rnd_max_slider.setValue(max(1, round(tool.random_brush_max * 10)))
        self._rnd_max_slider.setToolTip("Maximum brush size for random mode (0.1 – 500.0 px)")
        self._rnd_max_slider.valueChanged.connect(self._on_rnd_max_slider)
        max_row.addWidget(self._rnd_max_slider, 1)
        self._rnd_max_spin = QDoubleSpinBox()
        self._rnd_max_spin.setRange(0.1, 500.0)
        self._rnd_max_spin.setSingleStep(0.1)
        self._rnd_max_spin.setDecimals(1)
        self._rnd_max_spin.setValue(tool.random_brush_max)
        self._rnd_max_spin.setToolTip("Maximum brush size for random mode (0.1 – 500.0 px)")
        self._rnd_max_spin.valueChanged.connect(self._on_rnd_max_spin)
        max_row.addWidget(self._rnd_max_spin)
        rsd_layout.addLayout(max_row)

        # Always visible — enabled state follows the Random Size checkbox.
        self._random_size_details.setEnabled(tool.random_brush_size)
        brush_gl.addWidget(self._random_size_details)
        self._size_slider.setEnabled(not tool.random_brush_size)
        self._size_spin.setEnabled(not tool.random_brush_size)

        # Random brush rotation: every STAMP along a stroke is rotated
        # by a fresh random angle so scratch/grunge brushes don't line
        # up identically.  Independent of Random Size / Random Shape —
        # all three can be combined for maximum organic variation.
        self._random_rotation_cb = QCheckBox("Random Rotation")
        self._random_rotation_cb.setToolTip(
            "Rotate each stamp along the stroke by a fresh random angle "
            "(0–360°).  Great for grunge / scratch brushes so successive "
            "dabs don't look identically oriented.  Ignored in Erase mode."
        )
        self._random_rotation_cb.setChecked(
            bool(getattr(tool, "random_brush_rotation", False)),
        )
        self._random_rotation_cb.toggled.connect(
            self._on_random_rotation_toggled,
        )
        brush_gl.addWidget(self._random_rotation_cb)

        # Random brush shape: procedural irregular silhouette, fresh shape
        # per stroke.  Great for vegetation (trees, shrubs).  Independent
        # of the Random Size option — they can be combined.
        self._random_shape_cb = QCheckBox("Random Shape")
        self._random_shape_cb.setToolTip(
            "Generate a fresh irregular blob shape for every stroke.\n"
            "The selected brush image is ignored while this is on — "
            "an organic blob is produced procedurally instead.\n"
            "Combine with Random Size for a tree-cluster look."
        )
        self._random_shape_cb.setChecked(tool.random_brush_shape)
        self._random_shape_cb.toggled.connect(self._on_random_shape_toggled)
        brush_gl.addWidget(self._random_shape_cb)

        # Random Shape — Points slider (number of harmonics = jaggedness).
        self._random_shape_details = QWidget()
        rsh_layout = QVBoxLayout(self._random_shape_details)
        rsh_layout.setContentsMargins(12, 0, 0, 0)
        rsh_layout.setSpacing(2)
        pts_row = QHBoxLayout()
        pts_row.addWidget(QLabel("Points:"))
        self._rnd_shape_points_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_shape_points_slider.setRange(2, 25)
        self._rnd_shape_points_slider.setValue(
            int(getattr(tool, "random_brush_shape_points", 5))
        )
        self._rnd_shape_points_slider.setToolTip(
            "Number of radial harmonics (2–25).\n"
            "Low = smooth, nearly round.  High = jagged / spiky."
        )
        self._rnd_shape_points_slider.valueChanged.connect(
            self._on_rnd_shape_points_slider
        )
        pts_row.addWidget(self._rnd_shape_points_slider, 1)
        self._rnd_shape_points_spin = QSpinBox()
        self._rnd_shape_points_spin.setRange(2, 25)
        self._rnd_shape_points_spin.setValue(
            int(getattr(tool, "random_brush_shape_points", 5))
        )
        self._rnd_shape_points_spin.setFixedWidth(55)
        self._rnd_shape_points_spin.setToolTip(
            "Number of radial harmonics (2 = round, 25 = jagged)"
        )
        self._rnd_shape_points_spin.valueChanged.connect(
            self._on_rnd_shape_points_spin
        )
        pts_row.addWidget(self._rnd_shape_points_spin)
        rsh_layout.addLayout(pts_row)

        # Shape slider (0 = round, 1 = axis-aligned square).
        sq_row = QHBoxLayout()
        sq_row.addWidget(QLabel("Shape:"))
        self._rnd_shape_sq_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_shape_sq_slider.setRange(0, 100)
        self._rnd_shape_sq_slider.setValue(
            int(round(float(getattr(tool, "random_brush_shape_squareness", 0.0)) * 100))
        )
        self._rnd_shape_sq_slider.setToolTip(
            "Base silhouette: 0 % = round, 100 % = axis-aligned square.\n"
            "The radial noise is still applied on top of the base shape."
        )
        self._rnd_shape_sq_slider.valueChanged.connect(
            self._on_rnd_shape_sq_slider
        )
        sq_row.addWidget(self._rnd_shape_sq_slider, 1)
        self._rnd_shape_sq_spin = QSpinBox()
        self._rnd_shape_sq_spin.setRange(0, 100)
        self._rnd_shape_sq_spin.setSuffix("%")
        self._rnd_shape_sq_spin.setValue(
            int(round(float(getattr(tool, "random_brush_shape_squareness", 0.0)) * 100))
        )
        self._rnd_shape_sq_spin.setFixedWidth(55)
        self._rnd_shape_sq_spin.setToolTip(
            "Base silhouette: 0 % = round, 100 % = axis-aligned square."
        )
        self._rnd_shape_sq_spin.valueChanged.connect(
            self._on_rnd_shape_sq_spin
        )
        sq_row.addWidget(self._rnd_shape_sq_spin)
        rsh_layout.addLayout(sq_row)

        # Aspect slider (0 = always 1:1, 100 = random up to 2:1).
        asp_row = QHBoxLayout()
        asp_row.addWidget(QLabel("Aspect:"))
        self._rnd_shape_asp_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_shape_asp_slider.setRange(0, 100)
        self._rnd_shape_asp_slider.setValue(
            int(round(float(getattr(tool, "random_brush_shape_aspect", 0.0)) * 100))
        )
        self._rnd_shape_asp_slider.setToolTip(
            "Per-stroke aspect-ratio randomness.\n"
            "0 % = always 1:1, 100 % = random up to 2:1 in either axis."
        )
        self._rnd_shape_asp_slider.valueChanged.connect(
            self._on_rnd_shape_asp_slider
        )
        asp_row.addWidget(self._rnd_shape_asp_slider, 1)
        self._rnd_shape_asp_spin = QSpinBox()
        self._rnd_shape_asp_spin.setRange(0, 100)
        self._rnd_shape_asp_spin.setSuffix("%")
        self._rnd_shape_asp_spin.setValue(
            int(round(float(getattr(tool, "random_brush_shape_aspect", 0.0)) * 100))
        )
        self._rnd_shape_asp_spin.setFixedWidth(55)
        self._rnd_shape_asp_spin.setToolTip(
            "Per-stroke aspect-ratio randomness (0 = 1:1, 100 = up to 2:1)."
        )
        self._rnd_shape_asp_spin.valueChanged.connect(
            self._on_rnd_shape_asp_spin
        )
        asp_row.addWidget(self._rnd_shape_asp_spin)
        rsh_layout.addLayout(asp_row)

        # Depth slider (0 – 100 % → 0.0 – 0.8 internally).
        dep_row = QHBoxLayout()
        dep_row.addWidget(QLabel("Depth:"))
        self._rnd_shape_dep_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_shape_dep_slider.setRange(0, 100)
        self._rnd_shape_dep_slider.setValue(
            int(round(float(getattr(tool, "random_brush_shape_depth", 0.35)) / 0.8 * 100))
        )
        self._rnd_shape_dep_slider.setToolTip(
            "How deeply the Points bite into the blob.\n"
            "0 % = perfect base shape, 100 % = deep concave valleys."
        )
        self._rnd_shape_dep_slider.valueChanged.connect(
            self._on_rnd_shape_dep_slider
        )
        dep_row.addWidget(self._rnd_shape_dep_slider, 1)
        self._rnd_shape_dep_spin = QSpinBox()
        self._rnd_shape_dep_spin.setRange(0, 100)
        self._rnd_shape_dep_spin.setSuffix("%")
        self._rnd_shape_dep_spin.setValue(
            int(round(float(getattr(tool, "random_brush_shape_depth", 0.35)) / 0.8 * 100))
        )
        self._rnd_shape_dep_spin.setFixedWidth(55)
        self._rnd_shape_dep_spin.setToolTip(
            "Point depth (0 % = round, 100 % = deep valleys)."
        )
        self._rnd_shape_dep_spin.valueChanged.connect(
            self._on_rnd_shape_dep_spin
        )
        dep_row.addWidget(self._rnd_shape_dep_spin)
        rsh_layout.addLayout(dep_row)

        # Erode slider (0 – 100 %): punches irregular holes out of the
        # brush mask.  Stronger near the silhouette boundary but with
        # baseline holes inside the blob too.
        ero_row = QHBoxLayout()
        ero_row.addWidget(QLabel("Erode:"))
        self._rnd_shape_ero_slider = QSlider(Qt.Orientation.Horizontal)
        self._rnd_shape_ero_slider.setRange(0, 100)
        self._rnd_shape_ero_slider.setValue(
            int(round(float(getattr(tool, "random_brush_shape_erode", 0.0)) * 100))
        )
        self._rnd_shape_ero_slider.setToolTip(
            "Erode the brush with irregular holes.\n"
            "0 % = pristine blob, 100 % = heavy erosion.\n"
            "Holes are stronger near the silhouette edge but also\n"
            "appear inside the blob."
        )
        self._rnd_shape_ero_slider.valueChanged.connect(
            self._on_rnd_shape_ero_slider
        )
        ero_row.addWidget(self._rnd_shape_ero_slider, 1)
        self._rnd_shape_ero_spin = QSpinBox()
        self._rnd_shape_ero_spin.setRange(0, 100)
        self._rnd_shape_ero_spin.setSuffix("%")
        self._rnd_shape_ero_spin.setValue(
            int(round(float(getattr(tool, "random_brush_shape_erode", 0.0)) * 100))
        )
        self._rnd_shape_ero_spin.setFixedWidth(55)
        self._rnd_shape_ero_spin.setToolTip(
            "Erode (0 % = no holes, 100 % = maximum erosion)."
        )
        self._rnd_shape_ero_spin.valueChanged.connect(
            self._on_rnd_shape_ero_spin
        )
        ero_row.addWidget(self._rnd_shape_ero_spin)
        rsh_layout.addLayout(ero_row)

        # Always visible — enabled state follows the Random Shape checkbox.
        self._random_shape_details.setEnabled(tool.random_brush_shape)
        brush_gl.addWidget(self._random_shape_details)

        layout.addWidget(brush_group)

        # ===== Channel Content group (Color / Texture toggle) =====
        self._ch_content_group = ch_content_group = QGroupBox("Channel Content")
        ch_content_gl = QVBoxLayout(ch_content_group)
        ch_content_gl.setContentsMargins(6, 4, 6, 4)
        ch_content_gl.setSpacing(4)

        ct_row = QHBoxLayout()
        ch_color_btn = QPushButton("Color")
        ch_color_btn.setCheckable(True)
        ch_color_btn.setToolTip("Fill the active channel with a solid color")
        ch_tex_btn = QPushButton("Texture")
        ch_tex_btn.setCheckable(True)
        ch_tex_btn.setToolTip("Fill the active channel with a texture image")
        self._ch_mode_group = QButtonGroup(widget)
        self._ch_mode_group.setExclusive(True)
        self._ch_mode_group.addButton(ch_color_btn, 0)
        self._ch_mode_group.addButton(ch_tex_btn, 1)
        self._ch_mode_group.idToggled.connect(self._on_ch_mode_changed)
        ct_row.addWidget(ch_color_btn)
        ct_row.addWidget(ch_tex_btn)
        ch_content_gl.addLayout(ct_row)

        # Remember the Channel-Content group layout so the Color and Texture
        # sub-groups below are nested inside it (same idiom as Hexside: all
        # paint-mode-dependent widgets live inside the top-level group).
        self._ch_content_gl = ch_content_gl
        layout.addWidget(ch_content_group)

        # ===== Color group =====
        # Always shown; contains color picker (hidden in texture mode) + opacity.
        self._color_group = QGroupBox("Color")
        color_gl = QVBoxLayout(self._color_group)
        color_gl.setContentsMargins(6, 4, 6, 4)
        color_gl.setSpacing(4)

        # Color picker + palette — hidden when channel is in texture mode.
        self._color_content_widget = QWidget()
        ccw_layout = QVBoxLayout(self._color_content_widget)
        ccw_layout.setContentsMargins(0, 0, 0, 0)
        ccw_layout.setSpacing(4)

        cc_row = QHBoxLayout()
        cc_row.addWidget(QLabel("Color:"))
        self._color_btn = QPushButton()
        self._color_btn.setFixedSize(40, 25)
        self._color_btn.setToolTip("Click to pick the channel fill color")
        update_color_btn(self._color_btn, QColor("#000000"))
        self._color_btn.clicked.connect(self._on_color_pick)
        cc_row.addWidget(self._color_btn)
        cc_row.addStretch()
        ccw_layout.addLayout(cc_row)

        pal_sep = QFrame()
        pal_sep.setFrameShape(QFrame.Shape.HLine)
        pal_sep.setFrameShadow(QFrame.Shadow.Sunken)
        ccw_layout.addWidget(pal_sep)

        self._d_palette_combo = QComboBox()
        self._d_palette_combo.setToolTip("Choose a color palette for quick color selection")
        ccw_layout.addLayout(make_palette_row(self._d_palette_combo, self.dock))

        self._d_color_grid_widget = QWidget()
        self._d_color_grid_layout = QGridLayout(self._d_color_grid_widget)
        self._d_color_grid_layout.setSpacing(3)
        self._d_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        ccw_layout.addWidget(self._d_color_grid_widget)

        color_gl.addWidget(self._color_content_widget)

        self._ch_content_gl.addWidget(self._color_group)

        # Initialize palette system
        self._d_selected_palette_idx = -1
        self._d_current_palette = None
        self._d_palette_color_buttons = []
        ensure_default_palette()
        self._d_refresh_palette_combo()
        self._d_palette_combo.currentTextChanged.connect(self._d_on_palette_changed)
        idx = self._d_palette_combo.findText("Default")
        if idx >= 0:
            self._d_palette_combo.setCurrentIndex(idx)
        else:
            self._d_on_palette_changed(self._d_palette_combo.currentText())

        # ===== Texture group =====
        self._texture_group = QGroupBox("Texture")
        tex_gl = QVBoxLayout(self._texture_group)
        tex_gl.setContentsMargins(6, 4, 6, 4)
        tex_gl.setSpacing(4)

        # Game filter
        tex_game_row = QHBoxLayout()
        tex_game_row.addWidget(QLabel("Game:"))
        self._tex_game_combo = QComboBox()
        self._tex_game_combo.setMinimumWidth(80)
        self._tex_game_combo.setToolTip("Filter textures by game")
        self._tex_game_combo.currentTextChanged.connect(self._on_texture_filter_changed)
        tex_game_row.addWidget(self._tex_game_combo, stretch=1)
        tex_gl.addLayout(tex_game_row)

        # Category filter
        tex_cat_row = QHBoxLayout()
        tex_cat_row.addWidget(QLabel("Category:"))
        self._tex_category_combo = QComboBox()
        self._tex_category_combo.setMinimumWidth(80)
        self._tex_category_combo.setToolTip("Filter textures by category")
        self._tex_category_combo.currentTextChanged.connect(self._on_texture_filter_changed)
        tex_cat_row.addWidget(self._tex_category_combo, stretch=1)
        tex_gl.addLayout(tex_cat_row)

        # Scope filter (All / User Only)
        tex_scope_row = QHBoxLayout()
        tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._tex_scope_combo = make_texture_scope_combo(
            None, self._on_texture_filter_changed,
        )
        tex_scope_row.addWidget(self._tex_scope_combo, stretch=1)
        tex_gl.addLayout(tex_scope_row)

        # Search filter
        tex_search_row = QHBoxLayout()
        tex_search_row.addWidget(QLabel("Search:"))
        self._tex_search_edit = QLineEdit()
        self._tex_search_edit.setPlaceholderText("Filter by name...")
        self._tex_search_edit.setToolTip("Search textures by display name")
        self._tex_search_edit.textChanged.connect(self._on_texture_filter_changed)
        tex_search_row.addWidget(self._tex_search_edit, stretch=1)
        tex_gl.addLayout(tex_search_row)

        self._tex_scroll = QScrollArea()
        self._tex_scroll.setWidgetResizable(True)
        self._tex_scroll.setFixedHeight(210)
        self._tex_grid_container = QWidget()
        self._tex_grid = QGridLayout(self._tex_grid_container)
        self._tex_grid.setSpacing(4)
        self._tex_grid.setContentsMargins(2, 2, 2, 2)
        self._tex_scroll.setWidget(self._tex_grid_container)
        tex_gl.addWidget(self._tex_scroll)

        tex_mgr_row = QHBoxLayout()
        tex_manager_btn = QPushButton("Manager...")
        tex_manager_btn.setToolTip("Open the texture manager to import or remove textures")
        tex_manager_btn.clicked.connect(self._on_open_texture_manager)
        tex_mgr_row.addWidget(tex_manager_btn)
        self._tex_expand_btn = QPushButton("Expand")
        self._tex_expand_btn.setToolTip("Show all textures in expanded sidebar")
        self._tex_expand_btn.setCheckable(True)
        self._tex_expand_btn.clicked.connect(self._on_toggle_texture_sidebar)
        tex_mgr_row.addWidget(self._tex_expand_btn)
        tex_gl.addLayout(tex_mgr_row)

        tz_row = QHBoxLayout()
        tz_row.addWidget(QLabel("Zoom:"))
        self._tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        # Range 1..500 (/100 → 0.01x..5.00x). Minimum is 0.01 so extremely
        # fine textures stay visible at very high map zoom.
        self._tex_zoom_slider.setRange(1, 500)
        self._tex_zoom_slider.setValue(100)
        self._tex_zoom_slider.setToolTip("Scale the channel texture (0.01x – 5.00x)")
        self._tex_zoom_slider.valueChanged.connect(self._on_tex_zoom_slider)
        tz_row.addWidget(self._tex_zoom_slider, 1)
        self._tex_zoom_spin = QDoubleSpinBox()
        self._tex_zoom_spin.setRange(0.01, 5.0)
        self._tex_zoom_spin.setSingleStep(0.05)
        self._tex_zoom_spin.setDecimals(2)
        self._tex_zoom_spin.setValue(1.0)
        self._tex_zoom_spin.setToolTip("Scale the channel texture (0.01x – 5.00x)")
        self._tex_zoom_spin.valueChanged.connect(self._on_tex_zoom_spin)
        tz_row.addWidget(self._tex_zoom_spin)
        tex_gl.addLayout(tz_row)

        tr_row = QHBoxLayout()
        tr_row.addWidget(QLabel("Rotation:"))
        self._tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._tex_rot_slider.setRange(0, 359)
        self._tex_rot_slider.setValue(0)
        self._tex_rot_slider.setToolTip("Rotate the channel texture (0\u00b0 \u2013 359\u00b0)")
        self._tex_rot_slider.valueChanged.connect(self._on_tex_rot_slider)
        tr_row.addWidget(self._tex_rot_slider, 1)
        self._tex_rot_spin = QDoubleSpinBox()
        self._tex_rot_spin.setRange(0.0, 359.0)
        self._tex_rot_spin.setSingleStep(1.0)
        self._tex_rot_spin.setDecimals(0)
        self._tex_rot_spin.setSuffix("\u00b0")
        self._tex_rot_spin.setValue(0.0)
        self._tex_rot_spin.setToolTip("Rotate the channel texture (0\u00b0 \u2013 359\u00b0)")
        self._tex_rot_spin.valueChanged.connect(self._on_tex_rot_spin)
        tr_row.addWidget(self._tex_rot_spin)
        tex_gl.addLayout(tr_row)

        self._ch_content_gl.addWidget(self._texture_group)

        # Initial visibility: Color is the default Channel-Content mode, so
        # the Texture group starts hidden.  `_update_channel_content()` flips
        # these (plus the matching Opacity container inside the Brush group)
        # whenever the user switches modes or selects a channel.
        self._color_group.setVisible(True)
        self._texture_group.setVisible(False)
        self._color_op_container.setVisible(True)
        self._tex_op_container.setVisible(False)

        # ===== Edge Bleeding group (per-channel, color mode only) =====
        # Added to the layout AFTER the Bevel group further down so the
        # group appears at the bottom of the Draw options panel.
        self._edge_group = QGroupBox("Edge Bleeding")
        edge_gl = QVBoxLayout(self._edge_group)
        edge_gl.setContentsMargins(6, 4, 6, 4)
        edge_gl.setSpacing(4)

        self._edge_enable_cb = QCheckBox("Enable")
        self._edge_enable_cb.setToolTip(
            "Blend an edge color (or texture) into the border of this channel "
            "— only available when the Channel Content is in Color mode."
        )
        self._edge_enable_cb.setChecked(False)
        self._edge_enable_cb.toggled.connect(self._on_edge_enable_toggled)
        edge_gl.addWidget(self._edge_enable_cb)

        self._edge_container = QWidget()
        ec_layout = QVBoxLayout(self._edge_container)
        ec_layout.setContentsMargins(0, 0, 0, 0)
        ec_layout.setSpacing(4)

        # --- Paint Mode (Color | Texture) toggle buttons ---------------
        pm_box = QGroupBox("Paint Mode")
        pm_v = QVBoxLayout(pm_box)
        pm_v.setContentsMargins(6, 4, 6, 4)
        pm_v.setSpacing(4)
        pm_row = QHBoxLayout()
        self._eb_pm_color_btn = QPushButton("Color")
        self._eb_pm_color_btn.setCheckable(True)
        self._eb_pm_color_btn.setChecked(True)
        self._eb_pm_color_btn.setToolTip("Paint the edge bleed with a solid color")
        self._eb_pm_tex_btn = QPushButton("Texture")
        self._eb_pm_tex_btn.setCheckable(True)
        self._eb_pm_tex_btn.setToolTip("Paint the edge bleed with a tiled texture")
        self._eb_pm_group = QButtonGroup(self._edge_container)
        self._eb_pm_group.setExclusive(True)
        self._eb_pm_group.addButton(self._eb_pm_color_btn, 0)
        self._eb_pm_group.addButton(self._eb_pm_tex_btn, 1)
        self._eb_pm_group.idToggled.connect(self._on_eb_paint_mode_changed)
        pm_row.addWidget(self._eb_pm_color_btn)
        pm_row.addWidget(self._eb_pm_tex_btn)
        pm_v.addLayout(pm_row)
        ec_layout.addWidget(pm_box)

        # --- Color sub-group (visible when Paint Mode = Color) ----------
        self._eb_color_container = QGroupBox("Color")
        ebcc_v = QVBoxLayout(self._eb_color_container)
        ebcc_v.setContentsMargins(6, 4, 6, 4)
        ebcc_v.setSpacing(4)
        ec_row = QHBoxLayout()
        ec_row.addWidget(QLabel("Color:"))
        self._edge_color_btn = QPushButton()
        self._edge_color_btn.setFixedSize(40, 25)
        self._edge_color_btn.setToolTip("Click to pick the edge bleeding color")
        update_color_btn(self._edge_color_btn, QColor(self._edge_color_hex))
        self._edge_color_btn.clicked.connect(self._on_edge_color_pick)
        ec_row.addWidget(self._edge_color_btn)
        ec_row.addStretch()
        ebcc_v.addLayout(ec_row)

        _eb_sep = QFrame()
        _eb_sep.setFrameShape(QFrame.Shape.HLine)
        _eb_sep.setFrameShadow(QFrame.Shadow.Sunken)
        ebcc_v.addWidget(_eb_sep)

        self._eb_palette_combo = QComboBox()
        self._eb_palette_combo.setToolTip("Choose a color palette for the edge bleed")
        ebcc_v.addLayout(make_palette_row(self._eb_palette_combo, self.dock))

        self._eb_color_grid_widget = QWidget()
        self._eb_color_grid_layout = QGridLayout(self._eb_color_grid_widget)
        self._eb_color_grid_layout.setSpacing(3)
        self._eb_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        ebcc_v.addWidget(self._eb_color_grid_widget)
        ec_layout.addWidget(self._eb_color_container)

        self._dr_eb_refresh_palette_combo()
        self._eb_palette_combo.currentTextChanged.connect(
            self._dr_eb_on_palette_changed,
        )
        _ebp_idx = self._eb_palette_combo.findText("Default")
        if _ebp_idx >= 0:
            self._eb_palette_combo.setCurrentIndex(_ebp_idx)
        if self._eb_palette_combo.currentText():
            self._dr_eb_on_palette_changed(self._eb_palette_combo.currentText())

        # --- Texture sub-group (visible when Paint Mode = Texture) -----
        self._eb_tex_container = QGroupBox("Texture")
        ebtc_v = QVBoxLayout(self._eb_tex_container)
        ebtc_v.setContentsMargins(6, 4, 6, 4)
        ebtc_v.setSpacing(4)

        eb_tex_game_row = QHBoxLayout()
        eb_tex_game_row.addWidget(QLabel("Game:"))
        self._eb_tex_game_combo = QComboBox()
        self._eb_tex_game_combo.setMinimumWidth(80)
        self._eb_tex_game_combo.setToolTip("Filter edge-bleed textures by game/source")
        self._eb_tex_game_combo.currentTextChanged.connect(
            self._dr_eb_on_tex_filter_changed,
        )
        eb_tex_game_row.addWidget(self._eb_tex_game_combo, stretch=1)
        ebtc_v.addLayout(eb_tex_game_row)

        eb_tex_cat_row = QHBoxLayout()
        eb_tex_cat_row.addWidget(QLabel("Category:"))
        self._eb_tex_category_combo = QComboBox()
        self._eb_tex_category_combo.setMinimumWidth(80)
        self._eb_tex_category_combo.setToolTip("Filter edge-bleed textures by category")
        self._eb_tex_category_combo.currentTextChanged.connect(
            self._dr_eb_on_tex_filter_changed,
        )
        eb_tex_cat_row.addWidget(self._eb_tex_category_combo, stretch=1)
        ebtc_v.addLayout(eb_tex_cat_row)

        eb_tex_scope_row = QHBoxLayout()
        eb_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._eb_tex_scope_combo = make_texture_scope_combo(
            None, self._dr_eb_on_tex_filter_changed,
        )
        eb_tex_scope_row.addWidget(self._eb_tex_scope_combo, stretch=1)
        ebtc_v.addLayout(eb_tex_scope_row)

        eb_tex_search_row = QHBoxLayout()
        eb_tex_search_row.addWidget(QLabel("Search:"))
        self._eb_tex_search_edit = QLineEdit()
        self._eb_tex_search_edit.setPlaceholderText("Filter by name...")
        self._eb_tex_search_edit.setToolTip("Type to filter edge-bleed textures by name")
        self._eb_tex_search_edit.textChanged.connect(self._dr_eb_on_tex_filter_changed)
        eb_tex_search_row.addWidget(self._eb_tex_search_edit, stretch=1)
        ebtc_v.addLayout(eb_tex_search_row)

        self._eb_tex_scroll = QScrollArea()
        self._eb_tex_scroll.setWidgetResizable(True)
        self._eb_tex_scroll.setFixedHeight(210)
        eb_tex_grid_container = QWidget()
        self._eb_tex_grid_layout = QGridLayout(eb_tex_grid_container)
        self._eb_tex_grid_layout.setSpacing(4)
        self._eb_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._eb_tex_scroll.setWidget(eb_tex_grid_container)
        ebtc_v.addWidget(self._eb_tex_scroll)

        eb_tex_btn_row = QHBoxLayout()
        eb_tex_mgr_btn = QPushButton("Manager…")
        eb_tex_mgr_btn.setToolTip("Open the texture library manager")
        eb_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        eb_tex_btn_row.addWidget(eb_tex_mgr_btn)
        eb_tex_btn_row.addStretch()
        ebtc_v.addLayout(eb_tex_btn_row)

        _eb_tex_sep = QFrame()
        _eb_tex_sep.setFrameShape(QFrame.Shape.HLine)
        _eb_tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        ebtc_v.addWidget(_eb_tex_sep)

        eb_tex_zoom_row = QHBoxLayout()
        eb_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._eb_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._eb_tex_zoom_slider.setRange(1, 100)
        self._eb_tex_zoom_slider.setValue(10)
        self._eb_tex_zoom_slider.setToolTip("Scale the edge-bleed texture (0.1x – 10.0x)")
        self._eb_tex_zoom_slider.valueChanged.connect(self._on_eb_tex_zoom_slider)
        eb_tex_zoom_row.addWidget(self._eb_tex_zoom_slider, stretch=1)
        self._eb_tex_zoom_spin = QDoubleSpinBox()
        self._eb_tex_zoom_spin.setRange(0.1, 10.0)
        self._eb_tex_zoom_spin.setSingleStep(0.1)
        self._eb_tex_zoom_spin.setDecimals(2)
        self._eb_tex_zoom_spin.setSuffix("x")
        self._eb_tex_zoom_spin.setValue(1.0)
        self._eb_tex_zoom_spin.setFixedWidth(70)
        self._eb_tex_zoom_spin.setToolTip("Scale the edge-bleed texture (0.1x – 10.0x)")
        self._eb_tex_zoom_spin.valueChanged.connect(self._on_eb_tex_zoom_spin)
        eb_tex_zoom_row.addWidget(self._eb_tex_zoom_spin)
        ebtc_v.addLayout(eb_tex_zoom_row)

        eb_tex_rot_row = QHBoxLayout()
        eb_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._eb_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._eb_tex_rot_slider.setRange(0, 359)
        self._eb_tex_rot_slider.setValue(0)
        self._eb_tex_rot_slider.setToolTip("Rotate the edge-bleed texture (0° – 359°)")
        self._eb_tex_rot_slider.valueChanged.connect(self._on_eb_tex_rot_slider)
        eb_tex_rot_row.addWidget(self._eb_tex_rot_slider, stretch=1)
        self._eb_tex_rot_spin = QSpinBox()
        self._eb_tex_rot_spin.setRange(0, 359)
        self._eb_tex_rot_spin.setSuffix("°")
        self._eb_tex_rot_spin.setWrapping(True)
        self._eb_tex_rot_spin.setValue(0)
        self._eb_tex_rot_spin.setFixedWidth(60)
        self._eb_tex_rot_spin.setToolTip("Rotate the edge-bleed texture (0° – 359°)")
        self._eb_tex_rot_spin.valueChanged.connect(self._on_eb_tex_rot_spin)
        eb_tex_rot_row.addWidget(self._eb_tex_rot_spin)
        ebtc_v.addLayout(eb_tex_rot_row)

        eb_tex_rot_btn_row = QHBoxLayout()
        eb_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == 0)
            btn.setToolTip(f"Set edge-bleed texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_eb_tex_rot_preset(d))
            eb_tex_rot_btn_row.addWidget(btn)
            self._eb_tex_rot_buttons.append(btn)
        eb_tex_rot_btn_row.addStretch()
        ebtc_v.addLayout(eb_tex_rot_btn_row)

        ec_layout.addWidget(self._eb_tex_container)
        self._eb_tex_container.setVisible(False)
        # Populate texture filters + grid
        self._dr_eb_refresh_tex_filters()
        self._dr_eb_rebuild_tex_grid()

        # --- Distance / Organic sliders (common to both paint modes) ---
        ed_row = QHBoxLayout()
        ed_row.addWidget(QLabel("Distance:"))
        self._edge_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_dist_slider.setRange(1, 100)
        self._edge_dist_slider.setValue(20)
        self._edge_dist_slider.setToolTip("How far the edge gradient extends inward in px (1 – 100)")
        self._edge_dist_slider.valueChanged.connect(self._on_edge_dist_slider)
        ed_row.addWidget(self._edge_dist_slider, 1)
        self._edge_dist_spin = QDoubleSpinBox()
        self._edge_dist_spin.setRange(1.0, 100.0)
        self._edge_dist_spin.setSingleStep(1.0)
        self._edge_dist_spin.setDecimals(0)
        self._edge_dist_spin.setValue(20.0)
        self._edge_dist_spin.setToolTip("How far the edge gradient extends inward in px (1 – 100)")
        self._edge_dist_spin.valueChanged.connect(self._on_edge_dist_spin)
        ed_row.addWidget(self._edge_dist_spin)
        ec_layout.addLayout(ed_row)

        en_row = QHBoxLayout()
        en_row.addWidget(QLabel("Organic:"))
        self._edge_noise_slider = QSlider(Qt.Orientation.Horizontal)
        self._edge_noise_slider.setRange(0, 100)
        self._edge_noise_slider.setValue(30)
        self._edge_noise_slider.setToolTip("Value noise amplitude for organic edge variation (0.0 – 1.0)")
        self._edge_noise_slider.valueChanged.connect(self._on_edge_noise_slider)
        en_row.addWidget(self._edge_noise_slider, 1)
        self._edge_noise_spin = QDoubleSpinBox()
        self._edge_noise_spin.setRange(0.0, 1.0)
        self._edge_noise_spin.setSingleStep(0.05)
        self._edge_noise_spin.setDecimals(2)
        self._edge_noise_spin.setValue(0.30)
        self._edge_noise_spin.setToolTip("Value noise amplitude for organic edge variation (0.0 – 1.0)")
        self._edge_noise_spin.valueChanged.connect(self._on_edge_noise_spin)
        en_row.addWidget(self._edge_noise_spin)
        ec_layout.addLayout(en_row)

        edge_gl.addWidget(self._edge_container)
        self._edge_container.setEnabled(False)

        # NOTE: layout.addWidget(self._edge_group) is called further down
        # — the group is placed BELOW the Bevel & Emboss group so it sits
        # at the bottom of the Draw options panel.

        # ===== Outline group (layer-level) =====
        self._outline_group = outline_group = QGroupBox("Outline")
        outline_gl = QVBoxLayout(outline_group)
        outline_gl.setContentsMargins(6, 4, 6, 4)
        outline_gl.setSpacing(4)

        layer = self._get_draw_layer()

        self._outline_cb = QCheckBox("Enable Outline")
        self._outline_cb.setToolTip("Draw a solid outline around the painted area of this draw layer")
        self._outline_cb.setChecked(layer.outline_enabled if layer else False)
        self._outline_cb.toggled.connect(self._on_outline_toggled)
        outline_gl.addWidget(self._outline_cb)

        self._outline_container = QWidget()
        oc_layout = QVBoxLayout(self._outline_container)
        oc_layout.setContentsMargins(0, 0, 0, 0)
        oc_layout.setSpacing(4)

        # --- Paint Mode (Color | Texture) toggle buttons, same idiom as
        #     the Hexside outline group ----------------------------------
        is_ol_tex = bool(layer and layer.outline_paint_mode == "texture")
        pm_box = QGroupBox("Paint Mode")
        pm_v = QVBoxLayout(pm_box)
        pm_v.setContentsMargins(6, 4, 6, 4)
        pm_v.setSpacing(4)
        pm_row = QHBoxLayout()
        self._ol_pm_color_btn = QPushButton("Color")
        self._ol_pm_color_btn.setCheckable(True)
        self._ol_pm_color_btn.setChecked(not is_ol_tex)
        self._ol_pm_color_btn.setToolTip("Paint the outline with a solid color")
        self._ol_pm_tex_btn = QPushButton("Texture")
        self._ol_pm_tex_btn.setCheckable(True)
        self._ol_pm_tex_btn.setChecked(is_ol_tex)
        self._ol_pm_tex_btn.setToolTip("Paint the outline with a tiled texture")
        self._ol_pm_group = QButtonGroup(self._outline_container)
        self._ol_pm_group.setExclusive(True)
        self._ol_pm_group.addButton(self._ol_pm_color_btn, 0)
        self._ol_pm_group.addButton(self._ol_pm_tex_btn, 1)
        self._ol_pm_group.idToggled.connect(self._on_ol_paint_mode_changed)
        pm_row.addWidget(self._ol_pm_color_btn)
        pm_row.addWidget(self._ol_pm_tex_btn)
        pm_v.addLayout(pm_row)
        oc_layout.addWidget(pm_box)

        # --- Outline Color section (visible when Paint Mode = Color) ----
        self._ol_selected_palette_idx: int = -1
        self._ol_current_palette: ColorPalette | None = None
        self._ol_palette_color_buttons: list[QPushButton] = []

        self._ol_color_container = QGroupBox("Color")
        cc_v = QVBoxLayout(self._ol_color_container)
        cc_v.setContentsMargins(6, 4, 6, 4)
        cc_v.setSpacing(4)
        oc_row = QHBoxLayout()
        oc_row.addWidget(QLabel("Color:"))
        self._outline_color_btn = QPushButton()
        self._outline_color_btn.setFixedSize(40, 25)
        self._outline_color_btn.setToolTip("Click to pick the outline color")
        update_color_btn(
            self._outline_color_btn,
            QColor(layer.outline_color if layer else "#000000"),
        )
        self._outline_color_btn.clicked.connect(self._on_outline_color)
        oc_row.addWidget(self._outline_color_btn)
        oc_row.addStretch()
        cc_v.addLayout(oc_row)

        _sep = QFrame()
        _sep.setFrameShape(QFrame.Shape.HLine)
        _sep.setFrameShadow(QFrame.Shadow.Sunken)
        cc_v.addWidget(_sep)

        self._ol_palette_combo = QComboBox()
        self._ol_palette_combo.setToolTip("Choose a color palette for the outline")
        cc_v.addLayout(make_palette_row(self._ol_palette_combo, self.dock))

        self._ol_color_grid_widget = QWidget()
        self._ol_color_grid_layout = QGridLayout(self._ol_color_grid_widget)
        self._ol_color_grid_layout.setSpacing(3)
        self._ol_color_grid_layout.setContentsMargins(0, 0, 0, 0)
        cc_v.addWidget(self._ol_color_grid_widget)
        oc_layout.addWidget(self._ol_color_container)
        self._ol_color_container.setVisible(not is_ol_tex)

        # Populate the palette combo now that all widgets exist.
        self._dr_ol_refresh_palette_combo()
        self._ol_palette_combo.currentTextChanged.connect(self._dr_ol_on_palette_changed)
        _idx = self._ol_palette_combo.findText("Default")
        if _idx >= 0:
            self._ol_palette_combo.setCurrentIndex(_idx)
        if self._ol_palette_combo.currentText():
            self._dr_ol_on_palette_changed(self._ol_palette_combo.currentText())

        # --- Outline Texture section (visible when Paint Mode = Texture) -
        self._ol_tex_container = QGroupBox("Texture")
        tc_v = QVBoxLayout(self._ol_tex_container)
        tc_v.setContentsMargins(6, 4, 6, 4)
        tc_v.setSpacing(4)

        ol_tex_game_row = QHBoxLayout()
        ol_tex_game_row.addWidget(QLabel("Game:"))
        self._ol_tex_game_combo = QComboBox()
        self._ol_tex_game_combo.setMinimumWidth(80)
        self._ol_tex_game_combo.setToolTip("Filter outline textures by game/source")
        self._ol_tex_game_combo.currentTextChanged.connect(self._dr_ol_on_tex_filter_changed)
        ol_tex_game_row.addWidget(self._ol_tex_game_combo, stretch=1)
        tc_v.addLayout(ol_tex_game_row)

        ol_tex_cat_row = QHBoxLayout()
        ol_tex_cat_row.addWidget(QLabel("Category:"))
        self._ol_tex_category_combo = QComboBox()
        self._ol_tex_category_combo.setMinimumWidth(80)
        self._ol_tex_category_combo.setToolTip("Filter outline textures by category")
        self._ol_tex_category_combo.currentTextChanged.connect(self._dr_ol_on_tex_filter_changed)
        ol_tex_cat_row.addWidget(self._ol_tex_category_combo, stretch=1)
        tc_v.addLayout(ol_tex_cat_row)

        ol_tex_scope_row = QHBoxLayout()
        ol_tex_scope_row.addWidget(QLabel("Scope:"))
        from app.panels.tool_options.helpers import make_texture_scope_combo
        self._ol_tex_scope_combo = make_texture_scope_combo(
            None, self._dr_ol_on_tex_filter_changed,
        )
        ol_tex_scope_row.addWidget(self._ol_tex_scope_combo, stretch=1)
        tc_v.addLayout(ol_tex_scope_row)

        ol_tex_search_row = QHBoxLayout()
        ol_tex_search_row.addWidget(QLabel("Search:"))
        self._ol_tex_search_edit = QLineEdit()
        self._ol_tex_search_edit.setPlaceholderText("Filter by name...")
        self._ol_tex_search_edit.setToolTip("Type to filter outline textures by name")
        self._ol_tex_search_edit.textChanged.connect(self._dr_ol_on_tex_filter_changed)
        ol_tex_search_row.addWidget(self._ol_tex_search_edit, stretch=1)
        tc_v.addLayout(ol_tex_search_row)

        self._ol_tex_scroll = QScrollArea()
        self._ol_tex_scroll.setWidgetResizable(True)
        self._ol_tex_scroll.setFixedHeight(210)
        ol_tex_grid_container = QWidget()
        self._ol_tex_grid_layout = QGridLayout(ol_tex_grid_container)
        self._ol_tex_grid_layout.setSpacing(4)
        self._ol_tex_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._ol_tex_scroll.setWidget(ol_tex_grid_container)
        tc_v.addWidget(self._ol_tex_scroll)

        self._ol_tex_buttons: dict[str, QToolButton] = {}
        self._ol_tex_thumb_cache: dict[str, QPixmap] = {}

        ol_tex_btn_row = QHBoxLayout()
        ol_tex_mgr_btn = QPushButton("Manager…")
        ol_tex_mgr_btn.setToolTip("Open the texture library manager")
        ol_tex_mgr_btn.clicked.connect(self._on_open_texture_manager)
        ol_tex_btn_row.addWidget(ol_tex_mgr_btn)
        ol_tex_btn_row.addStretch()
        tc_v.addLayout(ol_tex_btn_row)

        _tex_sep = QFrame()
        _tex_sep.setFrameShape(QFrame.Shape.HLine)
        _tex_sep.setFrameShadow(QFrame.Shadow.Sunken)
        tc_v.addWidget(_tex_sep)

        ol_tex_zoom_row = QHBoxLayout()
        ol_tex_zoom_row.addWidget(QLabel("Zoom:"))
        self._ol_tex_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._ol_tex_zoom_slider.setRange(1, 100)
        self._ol_tex_zoom_slider.setValue(int((layer.outline_texture_zoom if layer else 1.0) * 10))
        self._ol_tex_zoom_slider.setToolTip("Scale the outline texture (0.1x – 10.0x)")
        self._ol_tex_zoom_slider.valueChanged.connect(self._on_ol_tex_zoom_slider)
        ol_tex_zoom_row.addWidget(self._ol_tex_zoom_slider, stretch=1)
        self._ol_tex_zoom_spin = QDoubleSpinBox()
        self._ol_tex_zoom_spin.setRange(0.1, 10.0)
        self._ol_tex_zoom_spin.setSingleStep(0.1)
        self._ol_tex_zoom_spin.setDecimals(2)
        self._ol_tex_zoom_spin.setSuffix("x")
        self._ol_tex_zoom_spin.setValue(layer.outline_texture_zoom if layer else 1.0)
        self._ol_tex_zoom_spin.setFixedWidth(70)
        self._ol_tex_zoom_spin.setToolTip("Scale the outline texture (0.1x – 10.0x)")
        self._ol_tex_zoom_spin.valueChanged.connect(self._on_ol_tex_zoom_spin)
        ol_tex_zoom_row.addWidget(self._ol_tex_zoom_spin)
        tc_v.addLayout(ol_tex_zoom_row)

        ol_tex_rot_row = QHBoxLayout()
        ol_tex_rot_row.addWidget(QLabel("Rotation:"))
        self._ol_tex_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._ol_tex_rot_slider.setRange(0, 359)
        self._ol_tex_rot_slider.setValue(int(layer.outline_texture_rotation if layer else 0))
        self._ol_tex_rot_slider.setToolTip("Rotate the outline texture (0° – 359°)")
        self._ol_tex_rot_slider.valueChanged.connect(self._on_ol_tex_rot_slider)
        ol_tex_rot_row.addWidget(self._ol_tex_rot_slider, stretch=1)
        self._ol_tex_rot_spin = QSpinBox()
        self._ol_tex_rot_spin.setRange(0, 359)
        self._ol_tex_rot_spin.setSuffix("°")
        self._ol_tex_rot_spin.setWrapping(True)
        self._ol_tex_rot_spin.setValue(int(layer.outline_texture_rotation if layer else 0))
        self._ol_tex_rot_spin.setFixedWidth(60)
        self._ol_tex_rot_spin.setToolTip("Rotate the outline texture (0° – 359°)")
        self._ol_tex_rot_spin.valueChanged.connect(self._on_ol_tex_rot_spin)
        ol_tex_rot_row.addWidget(self._ol_tex_rot_spin)
        tc_v.addLayout(ol_tex_rot_row)

        self._ol_tex_rot_buttons: list[QPushButton] = []
        ol_tex_rot_btn_row = QHBoxLayout()
        ol_tex_rot_btn_row.setSpacing(2)
        for deg in (0, 60, 90, 120, 180, 270):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(32)
            btn.setChecked(deg == int(layer.outline_texture_rotation if layer else 0))
            btn.setToolTip(f"Set outline texture rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_ol_tex_rot_preset(d))
            ol_tex_rot_btn_row.addWidget(btn)
            self._ol_tex_rot_buttons.append(btn)
        ol_tex_rot_btn_row.addStretch()
        tc_v.addLayout(ol_tex_rot_btn_row)

        oc_layout.addWidget(self._ol_tex_container)
        self._ol_tex_container.setVisible(is_ol_tex)
        # Populate texture filters + grid.
        self._dr_ol_refresh_tex_filters()
        self._dr_ol_rebuild_tex_grid()

        ow_row = QHBoxLayout()
        ow_row.addWidget(QLabel("Width:"))
        self._outline_width_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_width_slider.setRange(1, 40)
        self._outline_width_slider.setValue(
            int((layer.outline_width if layer else 2.0) * 2)
        )
        self._outline_width_slider.setToolTip("Outline stroke width in mm (0.5 – 20.0)")
        self._outline_width_slider.valueChanged.connect(self._on_outline_width_slider)
        ow_row.addWidget(self._outline_width_slider, 1)
        self._outline_width_spin = QDoubleSpinBox()
        self._outline_width_spin.setRange(0.5, 20.0)
        self._outline_width_spin.setSingleStep(0.5)
        self._outline_width_spin.setDecimals(1)
        self._outline_width_spin.setValue(layer.outline_width if layer else 2.0)
        self._outline_width_spin.setToolTip("Outline stroke width in mm (0.5 – 20.0)")
        self._outline_width_spin.valueChanged.connect(self._on_outline_width_spin)
        ow_row.addWidget(self._outline_width_spin)
        oc_layout.addLayout(ow_row)

        # Outline opacity (independent of channel content opacity)
        oo_row = QHBoxLayout()
        oo_row.addWidget(QLabel("Opacity:"))
        self._outline_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._outline_opacity_slider.setRange(0, 100)
        self._outline_opacity_slider.setValue(
            int((layer.outline_opacity if layer else 1.0) * 100)
        )
        self._outline_opacity_slider.setToolTip(
            "Outline opacity (0–100 %). Independent of channel content "
            "opacity — fades only the outline."
        )
        self._outline_opacity_slider.valueChanged.connect(
            self._on_outline_opacity_slider
        )
        oo_row.addWidget(self._outline_opacity_slider, 1)
        self._outline_opacity_spin = QSpinBox()
        self._outline_opacity_spin.setRange(0, 100)
        self._outline_opacity_spin.setSuffix("%")
        self._outline_opacity_spin.setValue(
            int((layer.outline_opacity if layer else 1.0) * 100)
        )
        self._outline_opacity_spin.setToolTip(
            "Outline opacity (0–100 %). Independent of channel content "
            "opacity — fades only the outline."
        )
        self._outline_opacity_spin.valueChanged.connect(
            self._on_outline_opacity_spin
        )
        oo_row.addWidget(self._outline_opacity_spin)
        oc_layout.addLayout(oo_row)

        outline_gl.addWidget(self._outline_container)
        self._outline_container.setEnabled(
            layer.outline_enabled if layer else False
        )

        # Draw-above-effects toggle (layer-level): when on, the layer
        # outline is drawn ON TOP of the Shadow / Bevel / Structure
        # composite so it stays crisp and is unaffected by those
        # effects.  Default is off (outline sits under the bevel,
        # above the shadow — classic).
        self._dr_outline_above_cb = QCheckBox("Draw Outline Above Shadow / Bevel")
        self._dr_outline_above_cb.setChecked(
            bool(layer.outline_above_effects) if layer else False,
        )
        self._dr_outline_above_cb.setToolTip(
            "When enabled, the layer outline is drawn ON TOP of the "
            "Shadow / Bevel / Structure composite so it stays crisp "
            "and unaffected by the effects.  Saved per layer."
        )
        self._dr_outline_above_cb.toggled.connect(
            self._on_dr_outline_above_toggled,
        )
        outline_gl.addWidget(self._dr_outline_above_cb)

        layout.addWidget(outline_group)

        # ===== Shadow group (layer-level) =====
        self._shadow_group = shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        self._shadow_cb.setToolTip("Add a drop shadow or inner shadow effect to the draw layer")
        self._shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._shadow_cb.toggled.connect(self._on_shadow_toggled)
        shadow_gl.addWidget(self._shadow_cb)

        self._shadow_container = QWidget()
        sc_layout = QVBoxLayout(self._shadow_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)

        st_row = QHBoxLayout()
        st_row.addWidget(QLabel("Type:"))
        self._shadow_type_combo = QComboBox()
        self._shadow_type_combo.addItems(["Outer", "Inner"])
        self._shadow_type_combo.setCurrentText(
            "Inner" if (layer and layer.shadow_type == "inner") else "Outer"
        )
        self._shadow_type_combo.setToolTip("Outer: shadow falls outside; Inner: shadow falls inside the painted area")
        self._shadow_type_combo.currentTextChanged.connect(self._on_shadow_type)
        st_row.addWidget(self._shadow_type_combo, 1)
        sc_layout.addLayout(st_row)

        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Color:"))
        self._shadow_color_btn = QPushButton()
        self._shadow_color_btn.setFixedSize(40, 25)
        self._shadow_color_btn.setToolTip("Click to pick the shadow color")
        update_color_btn(
            self._shadow_color_btn,
            QColor(layer.shadow_color if layer else "#000000"),
        )
        self._shadow_color_btn.clicked.connect(self._on_shadow_color)
        sc_row.addWidget(self._shadow_color_btn)
        sc_row.addStretch()
        sc_layout.addLayout(sc_row)

        so_row = QHBoxLayout()
        so_row.addWidget(QLabel("Opacity:"))
        self._shadow_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_opacity_slider.setRange(0, 100)
        self._shadow_opacity_slider.setValue(
            int((layer.shadow_opacity if layer else 0.5) * 100)
        )
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0.0 – 1.0)")
        self._shadow_opacity_slider.valueChanged.connect(
            self._on_shadow_opacity_slider
        )
        so_row.addWidget(self._shadow_opacity_slider, 1)
        self._shadow_opacity_spin = QSpinBox()
        self._shadow_opacity_spin.setRange(0, 100)
        self._shadow_opacity_spin.setSuffix("%")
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
        self._shadow_angle_slider.setToolTip("Light source angle for the shadow (0\u00b0 \u2013 360\u00b0)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("\u00b0")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_spin.setToolTip("Light source angle for the shadow (0\u00b0 \u2013 360\u00b0)")
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(layer.shadow_distance if layer else 5))
        self._shadow_dist_slider.setToolTip("Shadow offset distance in px (0 – 50)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setFixedWidth(60)
        self._shadow_dist_spin.setValue(layer.shadow_distance if layer else 5.0)
        self._shadow_dist_spin.setToolTip("Shadow offset distance in px (0 – 50)")
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_slider.setToolTip("Shadow spread: expands the shadow area before blur (0 – 100%)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_spin.setToolTip("Shadow spread: expands the shadow area before blur (0 – 100%)")
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(layer.shadow_size if layer else 5))
        self._shadow_size_slider.setToolTip("Shadow blur radius in px (0 – 50)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setFixedWidth(60)
        self._shadow_size_spin.setValue(layer.shadow_size if layer else 5.0)
        self._shadow_size_spin.setToolTip("Shadow blur radius in px (0 – 50)")
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(
            layer.shadow_enabled if layer else False
        )

        layout.addWidget(shadow_group)

        # ===== Bevel & Emboss group (includes Structure sub-section) =====
        self._bevel_group = bevel_group = QGroupBox("Bevel && Emboss")
        bevel_gl = QVBoxLayout(bevel_group)
        bevel_gl.setContentsMargins(6, 4, 6, 4)
        bevel_gl.setSpacing(4)

        # Enable checkbox on top; Angle + all other bevel widgets live inside
        # _bevel_container so their enabled state follows the checkbox.
        self._bevel_cb = QCheckBox("Enable Bevel")
        self._bevel_cb.setChecked(layer.bevel_enabled if layer else False)
        self._bevel_cb.setToolTip("Add a bevel highlight and shadow effect to the draw layer edges")
        self._bevel_cb.toggled.connect(self._on_bevel_toggled)
        bevel_gl.addWidget(self._bevel_cb)

        self._bevel_container = QWidget()
        bc_layout = QVBoxLayout(self._bevel_container)
        bc_layout.setContentsMargins(0, 0, 0, 0)

        # Angle (gated by Bevel checkbox; shared with Structure emboss light)
        ba_row = QHBoxLayout()
        ba_row.addWidget(QLabel("Angle:"))
        self._bevel_angle_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_angle_slider.setRange(0, 360)
        self._bevel_angle_slider.setValue(
            int(layer.bevel_angle if layer else 120))
        self._bevel_angle_slider.setToolTip("Light source angle for the bevel effect (0\u00b0 \u2013 360\u00b0)")
        self._bevel_angle_slider.valueChanged.connect(
            self._on_bevel_angle_slider)
        ba_row.addWidget(self._bevel_angle_slider, 1)
        self._bevel_angle_spin = QSpinBox()
        self._bevel_angle_spin.setRange(0, 360)
        self._bevel_angle_spin.setSuffix("\u00b0")
        self._bevel_angle_spin.setFixedWidth(60)
        self._bevel_angle_spin.setValue(
            int(layer.bevel_angle if layer else 120))
        self._bevel_angle_spin.setToolTip("Light source angle for the bevel effect (0\u00b0 \u2013 360\u00b0)")
        self._bevel_angle_spin.valueChanged.connect(self._on_bevel_angle_spin)
        ba_row.addWidget(self._bevel_angle_spin)
        bc_layout.addLayout(ba_row)

        bt_row = QHBoxLayout()
        bt_row.addWidget(QLabel("Type:"))
        self._bevel_type_combo = QComboBox()
        self._bevel_type_combo.addItems(["Inner", "Outer"])
        self._bevel_type_combo.setCurrentText(
            "Outer" if (layer and layer.bevel_type == "outer") else "Inner")
        self._bevel_type_combo.setToolTip("Inner: bevel inside the edge; Outer: bevel outside the edge")
        self._bevel_type_combo.currentTextChanged.connect(
            self._on_bevel_type)
        bt_row.addWidget(self._bevel_type_combo, 1)
        bc_layout.addLayout(bt_row)

        bs_row = QHBoxLayout()
        bs_row.addWidget(QLabel("Size:"))
        self._bevel_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_size_slider.setRange(1, 100)
        self._bevel_size_slider.setValue(
            int((layer.bevel_size if layer else 3.0) * 2))
        self._bevel_size_slider.setToolTip("Bevel highlight/shadow band width in px (0.5 – 50.0)")
        self._bevel_size_slider.valueChanged.connect(
            self._on_bevel_size_slider)
        bs_row.addWidget(self._bevel_size_slider, 1)
        self._bevel_size_spin = QDoubleSpinBox()
        self._bevel_size_spin.setRange(0.5, 50.0)
        self._bevel_size_spin.setSingleStep(0.5)
        self._bevel_size_spin.setDecimals(1)
        self._bevel_size_spin.setFixedWidth(60)
        self._bevel_size_spin.setValue(layer.bevel_size if layer else 3.0)
        self._bevel_size_spin.setToolTip("Bevel highlight/shadow band width in px (0.5 – 50.0)")
        self._bevel_size_spin.valueChanged.connect(self._on_bevel_size_spin)
        bs_row.addWidget(self._bevel_size_spin)
        bc_layout.addLayout(bs_row)

        bd_row = QHBoxLayout()
        bd_row.addWidget(QLabel("Depth:"))
        self._bevel_depth_slider = QSlider(Qt.Orientation.Horizontal)
        self._bevel_depth_slider.setRange(0, 100)
        self._bevel_depth_slider.setValue(
            int((layer.bevel_depth if layer else 0.5) * 100))
        self._bevel_depth_slider.setToolTip("Bevel effect intensity: 0.0 = none, 1.0 = full (0.0 – 1.0)")
        self._bevel_depth_slider.valueChanged.connect(
            self._on_bevel_depth_slider)
        bd_row.addWidget(self._bevel_depth_slider, 1)
        self._bevel_depth_spin = QDoubleSpinBox()
        self._bevel_depth_spin.setRange(0.0, 1.0)
        self._bevel_depth_spin.setSingleStep(0.05)
        self._bevel_depth_spin.setDecimals(2)
        self._bevel_depth_spin.setFixedWidth(60)
        self._bevel_depth_spin.setValue(
            layer.bevel_depth if layer else 0.5)
        self._bevel_depth_spin.setToolTip("Bevel effect intensity: 0.0 = none, 1.0 = full (0.0 – 1.0)")
        self._bevel_depth_spin.valueChanged.connect(
            self._on_bevel_depth_spin)
        bd_row.addWidget(self._bevel_depth_spin)
        bc_layout.addLayout(bd_row)

        bh_row = QHBoxLayout()
        bh_row.addWidget(QLabel("Highlight:"))
        self._bevel_hl_color_btn = QPushButton()
        self._bevel_hl_color_btn.setFixedSize(40, 25)
        update_color_btn(self._bevel_hl_color_btn, QColor(
            layer.bevel_highlight_color if layer else "#ffffff"))
        self._bevel_hl_color_btn.setToolTip("Click to pick the bevel highlight color")
        self._bevel_hl_color_btn.clicked.connect(self._on_bevel_hl_color)
        bh_row.addWidget(self._bevel_hl_color_btn)
        self._bevel_hl_opacity_spin = QSpinBox()
        self._bevel_hl_opacity_spin.setRange(0, 100)
        self._bevel_hl_opacity_spin.setSuffix("%")
        self._bevel_hl_opacity_spin.setFixedWidth(65)
        self._bevel_hl_opacity_spin.setValue(
            int(round((layer.bevel_highlight_opacity if layer else 0.75) * 100)))
        self._bevel_hl_opacity_spin.setToolTip("Bevel highlight opacity (0 – 100%)")
        self._bevel_hl_opacity_spin.valueChanged.connect(
            self._on_bevel_hl_opacity)
        bh_row.addWidget(self._bevel_hl_opacity_spin)
        bh_row.addStretch()
        bc_layout.addLayout(bh_row)

        bsh_row = QHBoxLayout()
        bsh_row.addWidget(QLabel("Shadow:"))
        self._bevel_sh_color_btn = QPushButton()
        self._bevel_sh_color_btn.setFixedSize(40, 25)
        update_color_btn(self._bevel_sh_color_btn, QColor(
            layer.bevel_shadow_color if layer else "#000000"))
        self._bevel_sh_color_btn.setToolTip("Click to pick the bevel shadow color")
        self._bevel_sh_color_btn.clicked.connect(self._on_bevel_sh_color)
        bsh_row.addWidget(self._bevel_sh_color_btn)
        self._bevel_sh_opacity_spin = QSpinBox()
        self._bevel_sh_opacity_spin.setRange(0, 100)
        self._bevel_sh_opacity_spin.setSuffix("%")
        self._bevel_sh_opacity_spin.setFixedWidth(65)
        self._bevel_sh_opacity_spin.setValue(
            int(round((layer.bevel_shadow_opacity if layer else 0.75) * 100)))
        self._bevel_sh_opacity_spin.setToolTip("Bevel shadow opacity (0 – 100%)")
        self._bevel_sh_opacity_spin.valueChanged.connect(
            self._on_bevel_sh_opacity)
        bsh_row.addWidget(self._bevel_sh_opacity_spin)
        bsh_row.addStretch()
        bc_layout.addLayout(bsh_row)

        bevel_gl.addWidget(self._bevel_container)
        self._bevel_container.setEnabled(
            layer.bevel_enabled if layer else False)

        # --- Structure sub-section ---
        self._struct_cb = QCheckBox("Enable Structure")
        self._struct_cb.setChecked(
            layer.structure_enabled if layer else False)
        self._struct_cb.setToolTip("Apply a texture-based emboss structure overlay to the draw layer")
        self._struct_cb.toggled.connect(self._on_struct_toggled)
        bevel_gl.addWidget(self._struct_cb)

        self._struct_container = QWidget()
        stc_layout = QVBoxLayout(self._struct_container)
        stc_layout.setContentsMargins(0, 0, 0, 0)

        stx_row = QHBoxLayout()
        stx_row.addWidget(QLabel("Texture:"))
        self._struct_tex_combo = QComboBox()
        self._struct_tex_combo.setMinimumWidth(100)
        self._struct_tex_combo.setToolTip("Select the texture used as emboss structure source")
        self._refresh_struct_tex_combo(layer)
        self._struct_tex_combo.currentIndexChanged.connect(
            self._on_struct_tex_changed)
        stx_row.addWidget(self._struct_tex_combo, 1)
        stc_layout.addLayout(stx_row)

        sts_row = QHBoxLayout()
        sts_row.addWidget(QLabel("Scale:"))
        self._struct_scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._struct_scale_slider.setRange(10, 1000)
        self._struct_scale_slider.setValue(
            int((layer.structure_scale if layer else 1.0) * 100))
        self._struct_scale_slider.setToolTip("Scale factor for the structure texture (0.1x – 10.0x)")
        self._struct_scale_slider.valueChanged.connect(
            self._on_struct_scale_slider)
        sts_row.addWidget(self._struct_scale_slider, 1)
        self._struct_scale_spin = QDoubleSpinBox()
        self._struct_scale_spin.setRange(0.1, 10.0)
        self._struct_scale_spin.setSingleStep(0.1)
        self._struct_scale_spin.setDecimals(2)
        self._struct_scale_spin.setFixedWidth(60)
        self._struct_scale_spin.setValue(
            layer.structure_scale if layer else 1.0)
        self._struct_scale_spin.setToolTip("Scale factor for the structure texture (0.1x – 10.0x)")
        self._struct_scale_spin.valueChanged.connect(
            self._on_struct_scale_spin)
        sts_row.addWidget(self._struct_scale_spin)
        stc_layout.addLayout(sts_row)

        std_row = QHBoxLayout()
        std_row.addWidget(QLabel("Depth:"))
        self._struct_depth_slider = QSlider(Qt.Orientation.Horizontal)
        self._struct_depth_slider.setRange(0, 100)
        self._struct_depth_slider.setValue(
            int(layer.structure_depth if layer else 50))
        self._struct_depth_slider.setToolTip("Structure emboss intensity (0 = none, 100 = maximum)")
        self._struct_depth_slider.valueChanged.connect(
            self._on_struct_depth_slider)
        std_row.addWidget(self._struct_depth_slider, 1)
        self._struct_depth_spin = QSpinBox()
        self._struct_depth_spin.setRange(0, 100)
        self._struct_depth_spin.setFixedWidth(60)
        self._struct_depth_spin.setValue(
            int(layer.structure_depth if layer else 50))
        self._struct_depth_spin.setToolTip("Structure emboss intensity (0 = none, 100 = maximum)")
        self._struct_depth_spin.valueChanged.connect(
            self._on_struct_depth_spin)
        std_row.addWidget(self._struct_depth_spin)
        stc_layout.addLayout(std_row)

        self._struct_invert_cb = QCheckBox("Invert")
        self._struct_invert_cb.setChecked(
            layer.structure_invert if layer else False)
        self._struct_invert_cb.setToolTip("Invert the structure texture so peaks become valleys and vice versa")
        self._struct_invert_cb.toggled.connect(self._on_struct_invert)
        stc_layout.addWidget(self._struct_invert_cb)

        bevel_gl.addWidget(self._struct_container)
        self._struct_container.setEnabled(
            layer.structure_enabled if layer else False)
        layout.addWidget(bevel_group)

        # Edge Bleeding group goes at the bottom (user preference: below
        # Bevel & Emboss).  The group itself is built further up.
        layout.addWidget(self._edge_group)

        layout.addStretch()

        # Populate grids
        self._rebuild_brush_grid()
        self._refresh_texture_filter_combos()
        self._rebuild_texture_grid()

        # Populate channel list and sync content widgets
        self._rebuild_channel_list()
        self._update_channel_content()

        # Brush slider block (size / hardness / flow / random size family /
        # random shape family / fill-expand) is NOT covered by
        # _update_channel_content — it lives on the tool and is persisted
        # per channel.  Without this initial restore the sliders show stale
        # tool defaults after a project load until the user clicks a
        # different channel (which triggers _restore_brush_from_channel).
        initial_ch = self._get_active_channel()
        if initial_ch is not None:
            try:
                self._restore_brush_from_channel(initial_ch)
            except Exception:
                pass

        # Register callback so the panel stays in sync when channels are
        # added/removed silently (e.g. auto-create on first paint).
        layer = self._get_draw_layer()
        if layer:
            layer._channels_changed_cb = self._rebuild_channel_list

        # Register callback so sliders stay in sync during drag-to-adjust.
        tool._params_changed_cb = self._sync_brush_params_from_tool

        # Register callback so UI syncs when mode changes via E key.
        tool._mode_changed_cb = self._on_erase_mode_from_tool

        # Connect command stack signal so channel UI refreshes after Ctrl+Z
        # of a DrawEditChannelCommand (e.g. rename, color change).
        tool._command_stack.stack_changed.connect(self._on_stack_changed)
        self._stack_connected = True

        # Apply initial erase-mode visibility
        self._apply_erase_visibility(tool.mode)

        return widget

    def close_sidebar(self) -> None:
        """Hide all sidebars and reset toggle buttons."""
        if self._brush_sidebar:
            self._brush_sidebar.hide()
        if self._texture_sidebar:
            self._texture_sidebar.hide()
        if self._channel_sidebar:
            self._channel_sidebar.hide()
        if getattr(self, "_dp_preset_sidebar", None):
            self._dp_preset_sidebar.hide()
        try:
            if hasattr(self, "_expand_btn"):
                self._expand_btn.setChecked(False)
            if hasattr(self, "_tex_expand_btn"):
                self._tex_expand_btn.setChecked(False)
            if hasattr(self, "_ch_expand_btn"):
                self._ch_expand_btn.setChecked(False)
            if hasattr(self, "_dp_expand_btn"):
                self._dp_expand_btn.setChecked(False)
        except RuntimeError:
            pass
        # L11: clear layer/tool callbacks so stale widgets don't receive events after switch
        layer = self._get_draw_layer()
        if layer is not None:
            layer._channels_changed_cb = None
        if self._tool is not None:
            self._tool._params_changed_cb = None
            if getattr(self, "_stack_connected", False):
                self._tool._command_stack.stack_changed.disconnect(self._on_stack_changed)
                self._stack_connected = False

    def _on_stack_changed(self) -> None:
        """Refresh channel UI after an undo/redo that affects channel data."""
        if not self._tool:
            return
        # Only refresh if the draw tool is still the active tool context
        # (i.e. the options panel still holds a reference to this tool).
        layer = self._get_draw_layer()
        if layer is None:
            return
        self._rebuild_channel_list()
        self._update_channel_content()

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_draw_layer(self) -> DrawLayer | None:
        if not self._tool:
            return None
        layer = self._tool._project.layer_stack.active_layer
        if isinstance(layer, DrawLayer):
            return layer
        return None

    def _get_active_channel(self) -> DrawChannel | None:
        if not self._tool:
            return None
        layer = self._get_draw_layer()
        if not layer:
            return None
        if self._tool.active_channel_id:
            ch = layer.find_channel(self._tool.active_channel_id)
            if ch is not None:
                return ch
        if layer.channels:
            self._tool.active_channel_id = layer.channels[0].id
            return layer.channels[0]
        return None

    def _apply_channel_edit(self, **changes: object) -> None:
        """Apply a channel property change via undoable command."""
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if not ch or not layer or not self._tool:
            return
        cmd = DrawEditChannelCommand(layer, ch, **changes)
        self._tool._command_stack.execute(cmd)
        self._rebuild_channel_list()
        self._update_channel_content()

    def _apply_channel_edit_light(self, **changes: object) -> None:
        """Lightweight variant of :meth:`_apply_channel_edit` that skips
        the ``_rebuild_channel_list`` and ``_update_channel_content``
        post-steps.

        Used for property changes that visibly only affect rendering —
        e.g. ``texture_zoom`` and ``texture_rotation`` — and MUST NOT
        trigger the mode-button sync inside ``_update_channel_content``
        (which would flip the Color/Texture toggle back to Color when the
        active channel's ``texture_id`` is empty, kicking the user out of
        Texture mode while they are still interacting with its sliders).
        """
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if not ch or not layer or not self._tool:
            return
        cmd = DrawEditChannelCommand(layer, ch, **changes)
        self._tool._command_stack.execute(cmd)

    def _apply_layer_effect(self, **changes: object) -> None:
        """Apply a layer-level effect change via undoable command."""
        layer = self._get_draw_layer()
        if not layer or not self._tool:
            return
        cmd = EditDrawLayerEffectsCommand(layer, **changes)
        self._tool._command_stack.execute(cmd)
        # Per-channel effect persistence: snapshot the layer's effect
        # fields onto the active channel so switching channels swaps the
        # full outline / shadow / bevel configuration.
        self._persist_effects_to_channel()

    def _persist_effects_to_channel(self) -> None:
        """Copy the DrawLayer's outline/shadow/bevel state onto the
        currently-active channel.  Pairs with
        ``_restore_effects_from_channel`` for channel swapping."""
        layer = self._get_draw_layer()
        ch = self._get_active_channel()
        if layer is None or ch is None:
            return
        ch.capture_effects_from_layer(layer)

    def _restore_effects_from_channel(self, ch) -> None:
        """Copy a channel's stored outline/shadow/bevel snapshot onto the
        active DrawLayer and refresh every effect widget.  Does NOT push
        a command — this is a UI-level sync, not a user edit."""
        layer = self._get_draw_layer()
        if layer is None or ch is None:
            return
        ch.restore_effects_to_layer(layer)
        # Effect fields changed → effect caches are stale.
        try:
            layer._outline_cache = None
            layer._shadow_cache = None
            layer._effects_cache_pixmap = None
        except Exception:
            pass
        # Mirror the new state into every slider/spin/checkbox.
        self.sync_effects_from_layer()

    def sync_paint_mode_ui(self) -> None:
        """Defensive sync: ensure the Channel-Content Color/Texture toggle
        and group visibility match the active channel's actual state.

        Backed by the full channel-content sync which is already paired —
        this is just a public entry point for the dock to call on tool
        re-activation / layer switch.
        """
        try:
            self._update_channel_content()
        except Exception:
            pass

    def on_active_draw_layer_changed(self) -> None:
        """Called by the dock when the active DrawLayer changes.  Repoints
        the tool at the new layer's active channel (or channels[0]), then
        restores per-channel brush + effects + UI widgets so nothing leaks
        from the previously active layer."""
        if not self._tool:
            return
        layer = self._get_draw_layer()
        if layer is None:
            self.sync_effects_from_layer()
            return
        # Resolve the right channel in the NEW layer.  If the current
        # active_channel_id doesn't exist in this layer, fall back to
        # channels[0].  Empty-channel layers leave active_channel_id as
        # None.
        ch = None
        if self._tool.active_channel_id:
            ch = layer.find_channel(self._tool.active_channel_id)
        if ch is None and layer.channels:
            ch = layer.channels[0]
            self._tool.active_channel_id = ch.id
        if ch is None:
            self._tool.active_channel_id = None
            self.sync_effects_from_layer()
            return
        # Pull the channel's stored effect snapshot into the layer BEFORE
        # syncing widgets, so the sliders show the channel's values rather
        # than whatever the layer carried over from the previous panel.
        ch.restore_effects_to_layer(layer)
        try:
            layer._outline_cache = None
            layer._shadow_cache = None
            layer._effects_cache_pixmap = None
        except Exception:
            pass
        self._restore_brush_from_channel(ch)
        self.sync_effects_from_layer()
        self._update_channel_content()

    def sync_effects_from_layer(self) -> None:
        """Sync all layer-level effect widgets (outline, shadow, bevel, structure) from the active DrawLayer."""
        layer = self._get_draw_layer()
        if not layer:
            return

        # --- Outline ---
        self._outline_cb.blockSignals(True)
        self._outline_cb.setChecked(layer.outline_enabled)
        self._outline_cb.blockSignals(False)
        self._outline_container.setEnabled(layer.outline_enabled)
        update_color_btn(self._outline_color_btn, QColor(layer.outline_color))
        self._outline_width_slider.blockSignals(True)
        self._outline_width_slider.setValue(int(layer.outline_width * 2))
        self._outline_width_slider.blockSignals(False)
        self._outline_width_spin.blockSignals(True)
        self._outline_width_spin.setValue(layer.outline_width)
        self._outline_width_spin.blockSignals(False)
        op_pct = int(round(layer.outline_opacity * 100))
        self._outline_opacity_slider.blockSignals(True)
        self._outline_opacity_slider.setValue(op_pct)
        self._outline_opacity_slider.blockSignals(False)
        self._outline_opacity_spin.blockSignals(True)
        self._outline_opacity_spin.setValue(op_pct)
        self._outline_opacity_spin.blockSignals(False)

        # Paint mode + texture state
        is_ol_tex = (layer.outline_paint_mode == "texture")
        self._ol_pm_group.blockSignals(True)
        if is_ol_tex:
            self._ol_pm_tex_btn.setChecked(True)
        else:
            self._ol_pm_color_btn.setChecked(True)
        self._ol_pm_group.blockSignals(False)
        self._ol_tex_container.setVisible(is_ol_tex)
        self._ol_color_container.setVisible(not is_ol_tex)
        self._ol_tex_zoom_slider.blockSignals(True)
        self._ol_tex_zoom_slider.setValue(int(round(layer.outline_texture_zoom * 10)))
        self._ol_tex_zoom_slider.blockSignals(False)
        self._ol_tex_zoom_spin.blockSignals(True)
        self._ol_tex_zoom_spin.setValue(float(layer.outline_texture_zoom))
        self._ol_tex_zoom_spin.blockSignals(False)
        self._ol_tex_rot_slider.blockSignals(True)
        self._ol_tex_rot_slider.setValue(int(round(layer.outline_texture_rotation)))
        self._ol_tex_rot_slider.blockSignals(False)
        self._ol_tex_rot_spin.blockSignals(True)
        self._ol_tex_rot_spin.setValue(int(round(layer.outline_texture_rotation)))
        self._ol_tex_rot_spin.blockSignals(False)
        self._sync_ol_tex_rot_buttons(int(round(layer.outline_texture_rotation)))
        self._dr_ol_update_tex_selection()

        # --- Shadow ---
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

        # --- Bevel & Emboss ---
        self._bevel_angle_slider.blockSignals(True)
        self._bevel_angle_slider.setValue(int(layer.bevel_angle))
        self._bevel_angle_slider.blockSignals(False)
        self._bevel_angle_spin.blockSignals(True)
        self._bevel_angle_spin.setValue(int(layer.bevel_angle))
        self._bevel_angle_spin.blockSignals(False)
        self._bevel_cb.blockSignals(True)
        self._bevel_cb.setChecked(layer.bevel_enabled)
        self._bevel_cb.blockSignals(False)
        self._bevel_container.setEnabled(layer.bevel_enabled)
        self._bevel_type_combo.blockSignals(True)
        self._bevel_type_combo.setCurrentText(
            "Outer" if layer.bevel_type == "outer" else "Inner"
        )
        self._bevel_type_combo.blockSignals(False)
        self._bevel_size_slider.blockSignals(True)
        self._bevel_size_slider.setValue(int(layer.bevel_size * 2))
        self._bevel_size_slider.blockSignals(False)
        self._bevel_size_spin.blockSignals(True)
        self._bevel_size_spin.setValue(layer.bevel_size)
        self._bevel_size_spin.blockSignals(False)
        self._bevel_depth_slider.blockSignals(True)
        self._bevel_depth_slider.setValue(int(layer.bevel_depth * 100))
        self._bevel_depth_slider.blockSignals(False)
        self._bevel_depth_spin.blockSignals(True)
        self._bevel_depth_spin.setValue(layer.bevel_depth)
        self._bevel_depth_spin.blockSignals(False)
        update_color_btn(self._bevel_hl_color_btn, QColor(layer.bevel_highlight_color))
        self._bevel_hl_opacity_spin.blockSignals(True)
        self._bevel_hl_opacity_spin.setValue(int(round(layer.bevel_highlight_opacity * 100)))
        self._bevel_hl_opacity_spin.blockSignals(False)
        update_color_btn(self._bevel_sh_color_btn, QColor(layer.bevel_shadow_color))
        self._bevel_sh_opacity_spin.blockSignals(True)
        self._bevel_sh_opacity_spin.setValue(int(round(layer.bevel_shadow_opacity * 100)))
        self._bevel_sh_opacity_spin.blockSignals(False)

        # --- Structure ---
        self._struct_cb.blockSignals(True)
        self._struct_cb.setChecked(layer.structure_enabled)
        self._struct_cb.blockSignals(False)
        self._struct_container.setEnabled(layer.structure_enabled)
        self._refresh_struct_tex_combo(layer)
        self._struct_scale_slider.blockSignals(True)
        self._struct_scale_slider.setValue(int(layer.structure_scale * 100))
        self._struct_scale_slider.blockSignals(False)
        self._struct_scale_spin.blockSignals(True)
        self._struct_scale_spin.setValue(layer.structure_scale)
        self._struct_scale_spin.blockSignals(False)
        self._struct_depth_slider.blockSignals(True)
        self._struct_depth_slider.setValue(int(layer.structure_depth))
        self._struct_depth_slider.blockSignals(False)
        self._struct_depth_spin.blockSignals(True)
        self._struct_depth_spin.setValue(int(layer.structure_depth))
        self._struct_depth_spin.blockSignals(False)
        self._struct_invert_cb.blockSignals(True)
        self._struct_invert_cb.setChecked(layer.structure_invert)
        self._struct_invert_cb.blockSignals(False)

    def _make_channel_icon(self, channel: DrawChannel) -> QIcon:
        """Create a 16×16 colored icon for a channel list item."""
        pix = QPixmap(16, 16)
        if channel.texture_id:
            pix.fill(QColor("#666666"))
            p = QPainter(pix)
            p.setPen(QColor("#ffffff"))
            p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "T")
            p.end()
        else:
            pix.fill(QColor(channel.color))
        return QIcon(pix)

    # -------------------------------------------------------------------------
    # Channel list
    # -------------------------------------------------------------------------

    def _rebuild_channel_list(self) -> None:
        """Repopulate the channel QListWidget from the active layer."""
        if self._channel_list is None:
            return
        layer = self._get_draw_layer()
        self._channel_list.blockSignals(True)
        self._channel_list.clear()
        if layer:
            active_id = self._tool.active_channel_id if self._tool else None
            active_row = 0
            for i, ch in enumerate(layer.channels):
                item = QListWidgetItem(self._make_channel_icon(ch), ch.name)
                if not ch.visible:
                    item.setForeground(QColor("#888888"))
                self._channel_list.addItem(item)
                if ch.id == active_id:
                    active_row = i
            if layer.channels:
                self._channel_list.setCurrentRow(active_row)
        self._channel_list.blockSignals(False)
        # Sync visible checkbox
        ch = self._get_active_channel()
        if hasattr(self, "_ch_visible_cb"):
            self._ch_visible_cb.blockSignals(True)
            self._ch_visible_cb.setChecked(ch.visible if ch else True)
            self._ch_visible_cb.blockSignals(False)
        # Sync expanded sidebar
        self._sync_channel_sidebar()

    def _update_channel_content(self) -> None:
        """Sync all channel-specific controls with the active channel's data."""
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            # Detect stale list (e.g. after auto-create of first channel)
            layer = self._get_draw_layer()
            if (layer and self._channel_list is not None
                    and self._channel_list.count() != len(layer.channels)):
                self._updating_ui = False
                self._rebuild_channel_list()
                self._updating_ui = True

            ch = self._get_active_channel()
            is_texture = bool(ch.texture_id) if ch else False

            # Mode toggle buttons
            if self._ch_mode_group:
                b0 = self._ch_mode_group.button(0)
                b1 = self._ch_mode_group.button(1)
                if b0 and b1:
                    b0.blockSignals(True)
                    b1.blockSignals(True)
                    b0.setChecked(not is_texture)
                    b1.setChecked(is_texture)
                    b0.blockSignals(False)
                    b1.blockSignals(False)

            # Color/Texture group visibility; disable when no channel is active
            if hasattr(self, "_color_group"):
                self._color_group.setVisible(not is_texture)
                self._color_group.setEnabled(ch is not None)
            if hasattr(self, "_texture_group"):
                self._texture_group.setVisible(is_texture)
                self._texture_group.setEnabled(ch is not None)
            if hasattr(self, "_color_op_container"):
                self._color_op_container.setVisible(not is_texture)
                self._color_op_container.setEnabled(ch is not None)
            if hasattr(self, "_tex_op_container"):
                self._tex_op_container.setVisible(is_texture)
                self._tex_op_container.setEnabled(ch is not None)

            if ch is None:
                return

            # Color button
            if hasattr(self, "_color_btn"):
                update_color_btn(self._color_btn, QColor(ch.color))

            # Opacity (color mode widget)
            if hasattr(self, "_opacity_slider"):
                self._opacity_slider.blockSignals(True)
                self._opacity_slider.setValue(int(ch.opacity * 100))
                self._opacity_slider.blockSignals(False)
            if hasattr(self, "_opacity_spin"):
                self._opacity_spin.blockSignals(True)
                self._opacity_spin.setValue(int(round(ch.opacity * 100)))
                self._opacity_spin.blockSignals(False)
            # Opacity (texture mode widget)
            if hasattr(self, "_tex_opacity_slider"):
                self._tex_opacity_slider.blockSignals(True)
                self._tex_opacity_slider.setValue(int(ch.opacity * 100))
                self._tex_opacity_slider.blockSignals(False)
            if hasattr(self, "_tex_opacity_spin"):
                self._tex_opacity_spin.blockSignals(True)
                self._tex_opacity_spin.setValue(int(round(ch.opacity * 100)))
                self._tex_opacity_spin.blockSignals(False)

            # Texture controls
            if hasattr(self, "_tex_zoom_slider"):
                self._tex_zoom_slider.blockSignals(True)
                self._tex_zoom_slider.setValue(int(ch.texture_zoom * 100))
                self._tex_zoom_slider.blockSignals(False)
            if hasattr(self, "_tex_zoom_spin"):
                self._tex_zoom_spin.blockSignals(True)
                self._tex_zoom_spin.setValue(ch.texture_zoom)
                self._tex_zoom_spin.blockSignals(False)
            if hasattr(self, "_tex_rot_slider"):
                self._tex_rot_slider.blockSignals(True)
                self._tex_rot_slider.setValue(int(ch.texture_rotation))
                self._tex_rot_slider.blockSignals(False)
            if hasattr(self, "_tex_rot_spin"):
                self._tex_rot_spin.blockSignals(True)
                self._tex_rot_spin.setValue(ch.texture_rotation)
                self._tex_rot_spin.blockSignals(False)

            # Texture selection highlight
            self._update_texture_selection()

            # Visible checkbox
            if hasattr(self, "_ch_visible_cb"):
                self._ch_visible_cb.blockSignals(True)
                self._ch_visible_cb.setChecked(ch.visible)
                self._ch_visible_cb.blockSignals(False)

            # Edge bleeding controls (color mode only, and NEVER in
            # Erase mode — _apply_erase_visibility also hides it there,
            # but channel-switch callbacks can re-run this code path
            # while the user is in erase and would un-hide the group.
            if self._edge_group is not None:
                is_erase = (self._tool is not None
                            and getattr(self._tool, "mode", "draw") == "erase")
                self._edge_group.setVisible(not is_texture and not is_erase)
                edge_enabled = bool(getattr(ch, "edge_enabled", bool(ch.edge_color)))
                self._edge_enable_cb.blockSignals(True)
                self._edge_enable_cb.setChecked(edge_enabled)
                self._edge_enable_cb.blockSignals(False)
                if self._edge_container:
                    self._edge_container.setEnabled(edge_enabled)
                # Paint-mode toggle + sub-group visibility
                eb_is_tex = (ch.edge_paint_mode == "texture")
                if self._eb_pm_color_btn and self._eb_pm_tex_btn:
                    self._eb_pm_color_btn.blockSignals(True)
                    self._eb_pm_tex_btn.blockSignals(True)
                    self._eb_pm_color_btn.setChecked(not eb_is_tex)
                    self._eb_pm_tex_btn.setChecked(eb_is_tex)
                    self._eb_pm_color_btn.blockSignals(False)
                    self._eb_pm_tex_btn.blockSignals(False)
                if self._eb_color_container:
                    self._eb_color_container.setVisible(not eb_is_tex)
                if self._eb_tex_container:
                    self._eb_tex_container.setVisible(eb_is_tex)
                # Color colour button (always reflects stored colour)
                if self._edge_color_btn and ch.edge_color:
                    update_color_btn(self._edge_color_btn, QColor(ch.edge_color))
                    self._edge_color_hex = ch.edge_color
                # Texture selection + zoom + rotation
                if self._eb_tex_zoom_slider and self._eb_tex_zoom_spin:
                    self._eb_tex_zoom_slider.blockSignals(True)
                    self._eb_tex_zoom_spin.blockSignals(True)
                    self._eb_tex_zoom_slider.setValue(
                        int(round(ch.edge_texture_zoom * 10))
                    )
                    self._eb_tex_zoom_spin.setValue(float(ch.edge_texture_zoom))
                    self._eb_tex_zoom_slider.blockSignals(False)
                    self._eb_tex_zoom_spin.blockSignals(False)
                if self._eb_tex_rot_slider and self._eb_tex_rot_spin:
                    self._eb_tex_rot_slider.blockSignals(True)
                    self._eb_tex_rot_spin.blockSignals(True)
                    self._eb_tex_rot_slider.setValue(int(ch.edge_texture_rotation))
                    self._eb_tex_rot_spin.setValue(int(ch.edge_texture_rotation))
                    self._eb_tex_rot_slider.blockSignals(False)
                    self._eb_tex_rot_spin.blockSignals(False)
                self._sync_eb_tex_rot_buttons(int(ch.edge_texture_rotation))
                self._dr_eb_update_tex_selection()
                if self._edge_dist_slider:
                    self._edge_dist_slider.blockSignals(True)
                    self._edge_dist_slider.setValue(int(ch.edge_distance))
                    self._edge_dist_slider.blockSignals(False)
                if self._edge_dist_spin:
                    self._edge_dist_spin.blockSignals(True)
                    self._edge_dist_spin.setValue(ch.edge_distance)
                    self._edge_dist_spin.blockSignals(False)
                if self._edge_noise_slider:
                    self._edge_noise_slider.blockSignals(True)
                    self._edge_noise_slider.setValue(int(ch.edge_noise * 100))
                    self._edge_noise_slider.blockSignals(False)
                if self._edge_noise_spin:
                    self._edge_noise_spin.blockSignals(True)
                    self._edge_noise_spin.setValue(ch.edge_noise)
                    self._edge_noise_spin.blockSignals(False)

            self._update_can_paint()
        finally:
            self._updating_ui = False

    def _on_channel_row_changed(self, row: int) -> None:
        if self._updating_ui:
            return
        layer = self._get_draw_layer()
        if not layer or row < 0 or row >= len(layer.channels):
            return
        # Persist the OUTGOING channel's brush state + effects before
        # switching so the user's slider edits aren't lost when they
        # come back to it.
        self._persist_brush_to_channel()
        self._persist_effects_to_channel()
        ch = layer.channels[row]
        if self._tool:
            self._tool.active_channel_id = ch.id
        self._restore_brush_from_channel(ch)
        self._restore_effects_from_channel(ch)
        self._update_channel_content()

    # ------------------------------------------------------------------
    # Per-channel brush state persistence
    # ------------------------------------------------------------------

    def _persist_brush_to_channel(self) -> None:
        """Copy the current tool brush settings into the channel that is
        CURRENTLY marked as active, so a channel switch can restore them.

        Called from (a) every brush-slider handler (so edits accumulate on
        the model) and (b) just before ``_on_channel_row_changed`` flips
        ``active_channel_id`` to the next channel."""
        ch = self._get_active_channel()
        if ch is None or self._tool is None:
            return
        ch.brush_id = self._tool.brush_id
        ch.brush_size = float(self._tool.brush_size)
        ch.brush_hardness = float(self._tool.hardness)
        ch.brush_flow = float(self._tool.flow)
        ch.random_brush_size = bool(self._tool.random_brush_size)
        ch.random_brush_min = float(self._tool.random_brush_min)
        ch.random_brush_max = float(self._tool.random_brush_max)
        ch.random_brush_rotation = bool(
            getattr(self._tool, "random_brush_rotation", False),
        )
        ch.random_brush_shape = bool(getattr(self._tool, "random_brush_shape", False))
        ch.random_brush_shape_points = int(
            getattr(self._tool, "random_brush_shape_points", 5)
        )
        ch.random_brush_shape_squareness = float(
            getattr(self._tool, "random_brush_shape_squareness", 0.0)
        )
        ch.random_brush_shape_aspect = float(
            getattr(self._tool, "random_brush_shape_aspect", 0.0)
        )
        ch.random_brush_shape_depth = float(
            getattr(self._tool, "random_brush_shape_depth", 0.35)
        )
        ch.random_brush_shape_erode = float(
            getattr(self._tool, "random_brush_shape_erode", 0.0)
        )
        ch.fill_expand_px = int(getattr(self._tool, "fill_expand_px", 2))

    def _restore_brush_from_channel(self, ch) -> None:
        """Copy ``ch``'s brush settings into the tool and update EVERY brush
        widget to reflect them (blocks signals to avoid feedback loops)."""
        if ch is None or self._tool is None:
            return
        self._tool.brush_id = ch.brush_id
        self._tool.brush_size = float(ch.brush_size)
        self._tool.hardness = float(ch.brush_hardness)
        self._tool.flow = float(ch.brush_flow)
        self._tool.random_brush_size = bool(ch.random_brush_size)
        self._tool.random_brush_min = float(ch.random_brush_min)
        self._tool.random_brush_max = float(ch.random_brush_max)
        self._tool.random_brush_rotation = bool(
            getattr(ch, "random_brush_rotation", False),
        )
        self._tool.random_brush_shape = bool(getattr(ch, "random_brush_shape", False))
        self._tool.random_brush_shape_points = int(
            getattr(ch, "random_brush_shape_points", 5)
        )
        self._tool.random_brush_shape_squareness = float(
            getattr(ch, "random_brush_shape_squareness", 0.0)
        )
        self._tool.random_brush_shape_aspect = float(
            getattr(ch, "random_brush_shape_aspect", 0.0)
        )
        self._tool.random_brush_shape_depth = float(
            getattr(ch, "random_brush_shape_depth", 0.35)
        )
        self._tool.random_brush_shape_erode = float(
            getattr(ch, "random_brush_shape_erode", 0.0)
        )
        self._tool.fill_expand_px = int(getattr(ch, "fill_expand_px", 2))
        # Keep the Fill-group slider+label in sync with the restored value
        if hasattr(self, "_fill_expand_slider"):
            self._fill_expand_slider.blockSignals(True)
            self._fill_expand_slider.setValue(self._tool.fill_expand_px)
            self._fill_expand_slider.blockSignals(False)
        if hasattr(self, "_fill_expand_lbl"):
            self._fill_expand_lbl.setText(f"{self._tool.fill_expand_px} px")

        # Size slider + spin
        self._size_slider.blockSignals(True)
        self._size_slider.setValue(max(1, min(5000, round(ch.brush_size * 10))))
        self._size_slider.blockSignals(False)
        self._size_spin.blockSignals(True)
        self._size_spin.setValue(ch.brush_size)
        self._size_spin.blockSignals(False)
        self._size_slider.setEnabled(not ch.random_brush_size)
        self._size_spin.setEnabled(not ch.random_brush_size)
        # Random size block
        self._random_size_cb.blockSignals(True)
        self._random_size_cb.setChecked(ch.random_brush_size)
        self._random_size_cb.blockSignals(False)
        self._random_size_details.setEnabled(ch.random_brush_size)
        self._rnd_min_slider.blockSignals(True)
        self._rnd_min_slider.setValue(max(1, round(ch.random_brush_min * 10)))
        self._rnd_min_slider.blockSignals(False)
        self._rnd_min_spin.blockSignals(True)
        self._rnd_min_spin.setValue(ch.random_brush_min)
        self._rnd_min_spin.blockSignals(False)
        self._rnd_max_slider.blockSignals(True)
        self._rnd_max_slider.setValue(max(1, round(ch.random_brush_max * 10)))
        self._rnd_max_slider.blockSignals(False)
        self._rnd_max_spin.blockSignals(True)
        self._rnd_max_spin.setValue(ch.random_brush_max)
        self._rnd_max_spin.blockSignals(False)
        # Random shape
        # Random rotation checkbox
        rbr = bool(getattr(ch, "random_brush_rotation", False))
        self._random_rotation_cb.blockSignals(True)
        self._random_rotation_cb.setChecked(rbr)
        self._random_rotation_cb.blockSignals(False)
        rbs = bool(getattr(ch, "random_brush_shape", False))
        self._random_shape_cb.blockSignals(True)
        self._random_shape_cb.setChecked(rbs)
        self._random_shape_cb.blockSignals(False)
        self._random_shape_details.setEnabled(rbs)
        pts = int(getattr(ch, "random_brush_shape_points", 5))
        self._rnd_shape_points_slider.blockSignals(True)
        self._rnd_shape_points_slider.setValue(pts)
        self._rnd_shape_points_slider.blockSignals(False)
        self._rnd_shape_points_spin.blockSignals(True)
        self._rnd_shape_points_spin.setValue(pts)
        self._rnd_shape_points_spin.blockSignals(False)
        sq_pct = int(round(float(getattr(ch, "random_brush_shape_squareness", 0.0)) * 100))
        self._rnd_shape_sq_slider.blockSignals(True)
        self._rnd_shape_sq_slider.setValue(sq_pct)
        self._rnd_shape_sq_slider.blockSignals(False)
        self._rnd_shape_sq_spin.blockSignals(True)
        self._rnd_shape_sq_spin.setValue(sq_pct)
        self._rnd_shape_sq_spin.blockSignals(False)
        asp_pct = int(round(float(getattr(ch, "random_brush_shape_aspect", 0.0)) * 100))
        self._rnd_shape_asp_slider.blockSignals(True)
        self._rnd_shape_asp_slider.setValue(asp_pct)
        self._rnd_shape_asp_slider.blockSignals(False)
        self._rnd_shape_asp_spin.blockSignals(True)
        self._rnd_shape_asp_spin.setValue(asp_pct)
        self._rnd_shape_asp_spin.blockSignals(False)
        dep_pct = int(round(float(getattr(ch, "random_brush_shape_depth", 0.35)) / 0.8 * 100))
        self._rnd_shape_dep_slider.blockSignals(True)
        self._rnd_shape_dep_slider.setValue(dep_pct)
        self._rnd_shape_dep_slider.blockSignals(False)
        self._rnd_shape_dep_spin.blockSignals(True)
        self._rnd_shape_dep_spin.setValue(dep_pct)
        self._rnd_shape_dep_spin.blockSignals(False)
        ero_pct = int(round(float(getattr(ch, "random_brush_shape_erode", 0.0)) * 100))
        self._rnd_shape_ero_slider.blockSignals(True)
        self._rnd_shape_ero_slider.setValue(ero_pct)
        self._rnd_shape_ero_slider.blockSignals(False)
        self._rnd_shape_ero_spin.blockSignals(True)
        self._rnd_shape_ero_spin.setValue(ero_pct)
        self._rnd_shape_ero_spin.blockSignals(False)
        # Hardness
        self._hard_slider.blockSignals(True)
        self._hard_slider.setValue(int(round(ch.brush_hardness * 100)))
        self._hard_slider.blockSignals(False)
        self._hard_spin.blockSignals(True)
        self._hard_spin.setValue(int(round(ch.brush_hardness * 100)))
        self._hard_spin.blockSignals(False)
        # Flow
        self._flow_slider.blockSignals(True)
        self._flow_slider.setValue(max(1, int(round(ch.brush_flow * 100))))
        self._flow_slider.blockSignals(False)
        self._flow_spin.blockSignals(True)
        self._flow_spin.setValue(max(1, int(round(ch.brush_flow * 100))))
        self._flow_spin.blockSignals(False)
        # Erase size mirrors the brush size when active.
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(max(1, min(5000, round(ch.brush_size * 10))))
        self._erase_size_slider.blockSignals(False)
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(ch.brush_size)
        self._erase_size_spin.blockSignals(False)
        # Brush stamp selection highlight
        try:
            self._update_brush_selection()
        except Exception:
            pass

    def _on_channel_item_double_clicked(self, item: QListWidgetItem) -> None:
        """Double-click → rename channel."""
        row = self._channel_list.row(item)
        layer = self._get_draw_layer()
        if not layer or row < 0 or row >= len(layer.channels):
            return
        ch = layer.channels[row]
        name, ok = QInputDialog.getText(
            self.dock.window(), "Rename Channel", "Name:", text=ch.name
        )
        if ok and name.strip():
            self._apply_channel_edit(name=name.strip())

    def _on_add_channel(self) -> None:
        layer = self._get_draw_layer()
        if not layer or not self._tool:
            return

        # New channel inherits the current content type (Color or Texture).
        is_texture_mode = (
            self._ch_mode_group is not None
            and self._ch_mode_group.button(1) is not None
            and self._ch_mode_group.button(1).isChecked()
        )
        active = self._get_active_channel()
        if is_texture_mode and active and active.texture_id:
            new_ch = DrawChannel(
                name=f"Channel {len(layer.channels) + 1}",
                color="#000000",
                texture_id=active.texture_id,
                texture_zoom=active.texture_zoom,
                texture_rotation=active.texture_rotation,
            )
        else:
            new_ch = DrawChannel(
                name=f"Channel {len(layer.channels) + 1}",
                color=active.color if active else "#000000",
            )

        # Inherit the CURRENT brush state so the user doesn't have to
        # re-dial size / hardness / flow after each Add.
        new_ch.brush_id = self._tool.brush_id
        new_ch.brush_size = float(self._tool.brush_size)
        new_ch.brush_hardness = float(self._tool.hardness)
        new_ch.brush_flow = float(self._tool.flow)
        new_ch.random_brush_size = bool(self._tool.random_brush_size)
        new_ch.random_brush_min = float(self._tool.random_brush_min)
        new_ch.random_brush_max = float(self._tool.random_brush_max)
        new_ch.random_brush_rotation = bool(
            getattr(self._tool, "random_brush_rotation", False),
        )
        # Inherit the CURRENT layer-level effect snapshot too so the new
        # channel starts with the same outline / shadow / bevel the user
        # was just working with.  Keeps the per-channel storage symmetric
        # with brush state inheritance above.
        new_ch.capture_effects_from_layer(layer)

        # Insert ABOVE (before) the currently active channel.
        insert_idx = layer.index_of(active) if active else 0
        insert_idx = max(0, insert_idx)
        cmd = DrawAddChannelCommand(layer, new_ch, index=insert_idx)
        self._tool._command_stack.execute(cmd)
        self._tool.active_channel_id = new_ch.id
        self._rebuild_channel_list()
        self._restore_brush_from_channel(new_ch)
        self._update_channel_content()

        # _update_channel_content derives the mode from texture_id.  When the
        # user was already in Texture mode but the new channel has no texture
        # yet, the toggle would snap back to "Color".  Force it to stay on
        # Texture so the user can immediately pick a texture for the new channel.
        if is_texture_mode and not new_ch.texture_id:
            if self._ch_mode_group:
                b0 = self._ch_mode_group.button(0)
                b1 = self._ch_mode_group.button(1)
                if b0 and b1:
                    b0.blockSignals(True)
                    b1.blockSignals(True)
                    b0.setChecked(False)
                    b1.setChecked(True)
                    b0.blockSignals(False)
                    b1.blockSignals(False)
            if hasattr(self, "_color_group"):
                self._color_group.setVisible(False)
            if hasattr(self, "_texture_group"):
                self._texture_group.setVisible(True)
            if hasattr(self, "_color_op_container"):
                self._color_op_container.setVisible(False)
            if hasattr(self, "_tex_op_container"):
                self._tex_op_container.setVisible(True)

    def _on_remove_channel(self) -> None:
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if not ch or not layer or not self._tool:
            return
        if len(layer.channels) <= 1:
            return  # keep at least one channel
        idx = layer.index_of(ch)
        cmd = DrawRemoveChannelCommand(layer, ch)
        self._tool._command_stack.execute(cmd)
        # Select adjacent channel
        new_idx = max(0, idx - 1)
        if layer.channels:
            self._tool.active_channel_id = layer.channels[new_idx].id
        else:
            self._tool.active_channel_id = None
        self._rebuild_channel_list()
        self._update_channel_content()

    def _on_move_channel_up(self) -> None:
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if not ch or not layer or not self._tool:
            return
        idx = layer.index_of(ch)
        if idx <= 0:
            return
        cmd = DrawMoveChannelCommand(layer, ch, idx - 1)
        self._tool._command_stack.execute(cmd)
        self._rebuild_channel_list()

    def _on_move_channel_down(self) -> None:
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if not ch or not layer or not self._tool:
            return
        idx = layer.index_of(ch)
        if idx >= len(layer.channels) - 1:
            return
        cmd = DrawMoveChannelCommand(layer, ch, idx + 1)
        self._tool._command_stack.execute(cmd)
        self._rebuild_channel_list()

    def _on_channel_visible_changed(self, checked: bool) -> None:
        self._apply_channel_edit(visible=checked)

    def _on_channel_rows_moved(
        self,
        _src_parent,
        src_row: int,
        _src_end: int,
        _dst_parent,
        dst_row: int,
    ) -> None:
        """Called after the user drag-drops a channel row in the list."""
        if self._updating_ui:
            return
        layer = self._get_draw_layer()
        if not layer or not self._tool:
            return
        # Qt inserts before dst_row; adjust target index for the data model.
        target = dst_row if dst_row <= src_row else dst_row - 1
        if src_row == target or src_row < 0 or target < 0:
            return
        if src_row >= len(layer.channels) or target >= len(layer.channels):
            return
        ch = layer.channels[src_row]
        cmd = DrawMoveChannelCommand(layer, ch, target)
        self._tool._command_stack.execute(cmd)
        # Rebuild to keep UI and data in sync (drag-drop already moved the row
        # visually, so we need to reset to the canonical data order).
        self._rebuild_channel_list()

    def _on_sidebar_rows_moved(self, src_row: int, target: int) -> None:
        """Called after the user drag-drops a channel in the expanded sidebar."""
        if self._updating_ui:
            return
        layer = self._get_draw_layer()
        if not layer or not self._tool:
            return
        if src_row == target or src_row < 0 or target < 0:
            return
        if src_row >= len(layer.channels) or target >= len(layer.channels):
            return
        ch = layer.channels[src_row]
        cmd = DrawMoveChannelCommand(layer, ch, target)
        self._tool._command_stack.execute(cmd)
        # _rebuild_channel_list is triggered via _channels_changed_cb;
        # also sync the sidebar to canonical data order.
        self._sync_channel_sidebar()

    # Channel sidebar (Expand)

    def _on_toggle_channel_sidebar(self, checked: bool) -> None:
        if checked:
            if not self._channel_sidebar:
                self._channel_sidebar = ChannelBrowserSidebar(self.dock.window())
                self._channel_sidebar.channel_clicked.connect(self._on_ch_sidebar_channel_clicked)
                self._channel_sidebar.add_clicked.connect(self._on_add_channel)
                self._channel_sidebar.remove_clicked.connect(self._on_remove_channel)
                self._channel_sidebar.move_up_clicked.connect(self._on_move_channel_up)
                self._channel_sidebar.move_down_clicked.connect(self._on_move_channel_down)
                self._channel_sidebar.rows_moved.connect(self._on_sidebar_rows_moved)
                self._channel_sidebar.visible_toggled.connect(self._on_channel_visible_changed)
                self._channel_sidebar.rename_requested.connect(self._on_ch_sidebar_rename)
                self._channel_sidebar.closed.connect(self._on_channel_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, self._channel_sidebar
                )
                main_win.splitDockWidget(
                    self.dock, self._channel_sidebar, Qt.Orientation.Horizontal
                )
            self._channel_sidebar.show()
            self._sync_channel_sidebar()
        else:
            if self._channel_sidebar:
                self._channel_sidebar.hide()

    def _sync_channel_sidebar(self) -> None:
        if not self._channel_sidebar or not self._channel_sidebar.isVisible():
            return
        layer = self._get_draw_layer()
        channels = layer.channels if layer else []
        active_id = self._tool.active_channel_id if self._tool else None
        self._channel_sidebar.set_channels(channels, active_id)

    def _on_channel_sidebar_closed(self) -> None:
        try:
            if hasattr(self, "_ch_expand_btn"):
                self._ch_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _on_ch_sidebar_channel_clicked(self, channel_id: str) -> None:
        """Sidebar row clicked — switch active channel."""
        if not self._tool:
            return
        layer = self._get_draw_layer()
        if not layer:
            return
        ch = layer.find_channel(channel_id)
        if ch is None:
            return
        # Persist outgoing channel's brush + effects, then switch.
        self._persist_brush_to_channel()
        self._persist_effects_to_channel()
        self._tool.active_channel_id = channel_id
        self._restore_brush_from_channel(ch)
        self._restore_effects_from_channel(ch)
        self._rebuild_channel_list()
        self._update_channel_content()

    def _on_ch_sidebar_rename(self, row: int) -> None:
        """Sidebar double-click — rename channel."""
        layer = self._get_draw_layer()
        if not layer or row < 0 or row >= len(layer.channels):
            return
        ch = layer.channels[row]
        name, ok = QInputDialog.getText(
            self.dock.window(), "Rename Channel", "Name:", text=ch.name
        )
        if ok and name.strip():
            # Temporarily set active to the renamed channel
            old_id = self._tool.active_channel_id if self._tool else None
            if self._tool:
                self._tool.active_channel_id = ch.id
            self._apply_channel_edit(name=name.strip())
            if self._tool and old_id and old_id != ch.id:
                self._tool.active_channel_id = old_id

    # -------------------------------------------------------------------------
    # Channel content mode toggle (Color / Texture)
    # -------------------------------------------------------------------------

    def _update_can_paint(self) -> None:
        """Block painting when no channel is selected, or texture mode without texture."""
        if not self._tool or not self._ch_mode_group:
            return
        layer = self._get_draw_layer()
        if not layer or not layer.channels:
            self._tool._can_paint = False
            return
        ch = self._get_active_channel()
        if ch is None:
            self._tool._can_paint = False
            return
        tex_btn = self._ch_mode_group.button(1)
        if tex_btn is not None and tex_btn.isChecked():
            self._tool._can_paint = bool(ch.texture_id)
        else:
            self._tool._can_paint = True

    def _on_ch_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool or self._updating_ui:
            return
        # Respect erase mode: the Edge Bleeding group is ALWAYS hidden
        # in erase, independent of the Color / Texture paint-mode toggle.
        _is_erase = (self._tool is not None
                     and getattr(self._tool, "mode", "draw") == "erase")
        if btn_id == 0:
            # Color mode: clear texture assignment from channel
            ch = self._get_active_channel()
            if ch and ch.texture_id:
                self._apply_channel_edit(texture_id="")
                # _apply_channel_edit → _update_channel_content handles visibility
            else:
                self._color_group.setVisible(True)
                self._texture_group.setVisible(False)
                self._color_op_container.setVisible(True)
                self._tex_op_container.setVisible(False)
                if self._edge_group:
                    self._edge_group.setVisible(not _is_erase)
        else:
            # Texture mode: show texture group; texture is set when user clicks one
            self._color_group.setVisible(False)
            self._texture_group.setVisible(True)
            self._color_op_container.setVisible(False)
            self._tex_op_container.setVisible(True)
            if self._edge_group:
                self._edge_group.setVisible(False)
        self._update_can_paint()

    # -------------------------------------------------------------------------
    # Edge Bleeding
    # -------------------------------------------------------------------------

    def _on_edge_enable_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        ch = self._get_active_channel()
        if ch is None:
            return
        # Toggle the explicit enable flag — leaves ch.edge_color /
        # ch.edge_texture_id untouched so the user does not lose their
        # pick when turning the effect off and on.
        self._apply_channel_edit(edge_enabled=bool(checked))
        if self._edge_container:
            self._edge_container.setEnabled(checked)

    def _on_edge_color_pick(self) -> None:
        ch = self._get_active_channel()
        if ch is None:
            return
        initial = QColor(ch.edge_color) if ch.edge_color else QColor(self._edge_color_hex)
        color = QColorDialog.getColor(initial, self.dock.window(), "Edge Color")
        if color.isValid():
            self._edge_color_hex = color.name()
            update_color_btn(self._edge_color_btn, color)
            self._apply_channel_edit(edge_color=color.name())

    def _on_eb_paint_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or self._updating_ui:
            return
        mode = "texture" if btn_id == 1 else "color"
        if self._eb_color_container:
            self._eb_color_container.setVisible(mode == "color")
        if self._eb_tex_container:
            self._eb_tex_container.setVisible(mode == "texture")
        self._apply_channel_edit(edge_paint_mode=mode)

    # --- Edge Bleeding palette helpers --------------------------------

    def _dr_eb_refresh_palette_combo(self) -> None:
        if not self._eb_palette_combo:
            return
        self._eb_palette_combo.blockSignals(True)
        current = self._eb_palette_combo.currentText()
        self._eb_palette_combo.clear()
        for name in list_palettes():
            self._eb_palette_combo.addItem(name)
        idx = self._eb_palette_combo.findText(current)
        if idx >= 0:
            self._eb_palette_combo.setCurrentIndex(idx)
        self._eb_palette_combo.blockSignals(False)

    def _dr_eb_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._eb_current_palette = load_palette(name)
        except FileNotFoundError:
            self._eb_current_palette = None
        self._eb_selected_palette_idx = -1
        self._dr_eb_rebuild_color_grid()

    def _dr_eb_rebuild_color_grid(self) -> None:
        if not self._eb_color_grid_layout:
            return
        # Defensive: palette-color buttons may have been destroyed on the
        # C++ side by a prior invalidate_cache() / widget rebuild while
        # the Python list still references them.  Guard every access.
        for btn in self._eb_palette_color_buttons:
            try:
                self._eb_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                # Underlying QToolButton already deleted — nothing to do.
                pass
        self._eb_palette_color_buttons.clear()
        if not self._eb_current_palette:
            return
        for i, pc in enumerate(self._eb_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda _checked=False, idx=i: self._dr_eb_on_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._eb_color_grid_layout.addWidget(btn, row, col)
            self._eb_palette_color_buttons.append(btn)

    def _dr_eb_on_palette_color_clicked(self, idx: int) -> None:
        if not self._eb_current_palette or idx >= len(self._eb_current_palette.colors):
            return
        if 0 <= self._eb_selected_palette_idx < len(self._eb_palette_color_buttons):
            old_pc = self._eb_current_palette.colors[self._eb_selected_palette_idx]
            style_palette_swatch(
                self._eb_palette_color_buttons[self._eb_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._eb_selected_palette_idx = idx
        pc = self._eb_current_palette.colors[idx]
        style_palette_swatch(
            self._eb_palette_color_buttons[idx], pc.color, selected=True,
        )
        self._edge_color_hex = QColor(pc.color).name()
        if self._edge_color_btn:
            update_color_btn(self._edge_color_btn, QColor(pc.color))
        self._apply_channel_edit(edge_color=self._edge_color_hex)

    # --- Edge Bleeding texture helpers --------------------------------

    def _dr_eb_refresh_tex_filters(self) -> None:
        if not self._eb_tex_game_combo:
            return
        catalog = load_texture_catalog()
        games = sorted({t.game for t in catalog.textures if t.game})
        cats = sorted({t.category for t in catalog.textures if t.category})
        for combo, items in (
            (self._eb_tex_game_combo, games),
            (self._eb_tex_category_combo, cats),
        ):
            combo.blockSignals(True)
            current = combo.currentText()
            combo.clear()
            combo.addItem("All")
            for it in items:
                combo.addItem(it)
            i = combo.findText(current)
            if i >= 0:
                combo.setCurrentIndex(i)
            combo.blockSignals(False)

    def _dr_eb_filtered_textures(self) -> list[LibraryTexture]:
        catalog = load_texture_catalog()
        if catalog is None:
            return []
        game = (
            self._eb_tex_game_combo.currentText()
            if self._eb_tex_game_combo else "All"
        )
        cat = (
            self._eb_tex_category_combo.currentText()
            if self._eb_tex_category_combo else "All"
        )
        search = (
            self._eb_tex_search_edit.text().lower()
            if self._eb_tex_search_edit else ""
        )
        from app.io.texture_library import tex_scope_matches
        scope = (
            self._eb_tex_scope_combo.currentText()
            if getattr(self, "_eb_tex_scope_combo", None) else "All"
        )
        out = []
        for t in catalog.textures:
            if not tex_scope_matches(t, scope):
                continue
            if game and game != "All" and t.game != game:
                continue
            if cat and cat != "All" and t.category != cat:
                continue
            if search and search not in t.display_name.lower():
                continue
            out.append(t)
        return out

    def _dr_eb_on_tex_filter_changed(self, *_args) -> None:
        self._dr_eb_rebuild_tex_grid()

    def _dr_eb_rebuild_tex_grid(self) -> None:
        if not self._eb_tex_grid_layout:
            return
        for btn in self._eb_tex_buttons.values():
            try:
                self._eb_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._eb_tex_buttons.clear()
        for i, tex in enumerate(self._dr_eb_filtered_textures()):
            btn = self._dr_eb_make_tex_thumb(tex)
            row = i // _TEX_COLS
            col = i % _TEX_COLS
            self._eb_tex_grid_layout.addWidget(btn, row, col)
            self._eb_tex_buttons[tex.id] = btn
        self._dr_eb_update_tex_selection()

    def _dr_eb_get_tex_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        """Fast thumbnail via the persistent disk cache + QImageReader
        scaled-decode path (same idiom as the main texture / asset
        browsers).  Avoids decoding the full-resolution texture PNG
        just to downscale it — was the main source of the 15-second
        hang when the Draw-tool panel was rebuilt for every new layer
        (the Edge-Bleeding sub-group populates 673+ thumbs)."""
        if tex.id in self._eb_tex_thumb_cache:
            return self._eb_tex_thumb_cache[tex.id]
        if not tex.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pm = load_thumb(tex.file_path(), _TEX_THUMB)
        if pm is None:
            return None
        self._eb_tex_thumb_cache[tex.id] = pm
        return pm

    def _dr_eb_make_tex_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(_TEX_THUMB + 12, _TEX_THUMB + 20)
        btn.setToolTip(
            f"{tex.display_name}\n{tex.category}\n(Double-click for full preview)"
        )
        pm = self._dr_eb_get_tex_thumb(tex)
        if pm:
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(_TEX_THUMB, _TEX_THUMB))
        btn.setText(tex.display_name[:8])
        btn.setCheckable(True)
        btn.clicked.connect(
            lambda _checked=False, t=tex: self._dr_eb_on_tex_clicked(t)
        )
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _dr_eb_on_tex_clicked(self, tex: LibraryTexture) -> None:
        self._apply_channel_edit(edge_texture_id=tex.id)
        self._dr_eb_update_tex_selection()

    def _dr_eb_update_tex_selection(self) -> None:
        ch = self._get_active_channel()
        selected = ch.edge_texture_id if ch else ""
        for tex_id, btn in self._eb_tex_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(tex_id == selected)
            btn.blockSignals(False)

    def _on_eb_tex_zoom_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        z = val / 10.0
        if self._eb_tex_zoom_spin:
            self._eb_tex_zoom_spin.blockSignals(True)
            self._eb_tex_zoom_spin.setValue(z)
            self._eb_tex_zoom_spin.blockSignals(False)
        self._apply_channel_edit(edge_texture_zoom=z)

    def _on_eb_tex_zoom_spin(self, val: float) -> None:
        if self._updating_ui:
            return
        if self._eb_tex_zoom_slider:
            self._eb_tex_zoom_slider.blockSignals(True)
            self._eb_tex_zoom_slider.setValue(int(round(val * 10)))
            self._eb_tex_zoom_slider.blockSignals(False)
        self._apply_channel_edit(edge_texture_zoom=float(val))

    def _on_eb_tex_rot_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        if self._eb_tex_rot_spin:
            self._eb_tex_rot_spin.blockSignals(True)
            self._eb_tex_rot_spin.setValue(val)
            self._eb_tex_rot_spin.blockSignals(False)
        self._sync_eb_tex_rot_buttons(val)
        self._apply_channel_edit(edge_texture_rotation=float(val))

    def _on_eb_tex_rot_spin(self, val: int) -> None:
        if self._updating_ui:
            return
        if self._eb_tex_rot_slider:
            self._eb_tex_rot_slider.blockSignals(True)
            self._eb_tex_rot_slider.setValue(val)
            self._eb_tex_rot_slider.blockSignals(False)
        self._sync_eb_tex_rot_buttons(val)
        self._apply_channel_edit(edge_texture_rotation=float(val))

    def _on_eb_tex_rot_preset(self, deg: int) -> None:
        if self._eb_tex_rot_slider:
            self._eb_tex_rot_slider.blockSignals(True)
            self._eb_tex_rot_slider.setValue(deg)
            self._eb_tex_rot_slider.blockSignals(False)
        if self._eb_tex_rot_spin:
            self._eb_tex_rot_spin.blockSignals(True)
            self._eb_tex_rot_spin.setValue(deg)
            self._eb_tex_rot_spin.blockSignals(False)
        self._sync_eb_tex_rot_buttons(deg)
        self._apply_channel_edit(edge_texture_rotation=float(deg))

    def _sync_eb_tex_rot_buttons(self, deg: int) -> None:
        # Button C++ objects can outlive the panel-rebuild lifecycle —
        # on channel switches after a stroke the cached list may hold
        # dangling refs to QPushButtons whose underlying QObject has
        # been deleted.  Guard every access, prune stale entries lazily.
        alive: list = []
        for btn in self._eb_tex_rot_buttons:
            try:
                btn_deg = int(btn.text())
            except (ValueError, RuntimeError):
                continue
            try:
                btn.blockSignals(True)
                btn.setChecked(btn_deg == int(deg))
                btn.blockSignals(False)
            except RuntimeError:
                continue
            alive.append(btn)
        self._eb_tex_rot_buttons = alive

    def _on_edge_dist_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        if self._edge_dist_spin:
            self._edge_dist_spin.blockSignals(True)
            self._edge_dist_spin.setValue(float(val))
            self._edge_dist_spin.blockSignals(False)
        self._edge_pending_changes["edge_distance"] = float(val)
        self._edge_debounce.start()

    def _on_edge_dist_spin(self, val: float) -> None:
        if self._updating_ui:
            return
        if self._edge_dist_slider:
            self._edge_dist_slider.blockSignals(True)
            self._edge_dist_slider.setValue(int(val))
            self._edge_dist_slider.blockSignals(False)
        self._edge_pending_changes["edge_distance"] = val
        self._edge_debounce.start()

    def _on_edge_noise_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        v = val / 100.0
        if self._edge_noise_spin:
            self._edge_noise_spin.blockSignals(True)
            self._edge_noise_spin.setValue(v)
            self._edge_noise_spin.blockSignals(False)
        self._edge_pending_changes["edge_noise"] = v
        self._edge_debounce.start()

    def _on_edge_noise_spin(self, val: float) -> None:
        if self._updating_ui:
            return
        if self._edge_noise_slider:
            self._edge_noise_slider.blockSignals(True)
            self._edge_noise_slider.setValue(int(val * 100))
            self._edge_noise_slider.blockSignals(False)
        self._edge_pending_changes["edge_noise"] = val
        self._edge_debounce.start()

    def _edge_debounce_fire(self) -> None:
        """Apply accumulated edge bleeding slider changes after debounce."""
        if not self._edge_pending_changes:
            return
        changes = self._edge_pending_changes.copy()
        self._edge_pending_changes.clear()
        self._apply_channel_edit(**changes)

    # -------------------------------------------------------------------------
    # Mode (Draw / Erase)
    # -------------------------------------------------------------------------

    def _on_de_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool:
            return
        mode = {0: "draw", 1: "fill", 2: "erase", 3: "scatter"}.get(btn_id, "draw")
        self._tool.mode = mode
        self._fill_mode_group.setVisible(mode == "fill")
        if hasattr(self, "_scatter_group"):
            self._scatter_group.setVisible(mode == "scatter")
        self._apply_erase_visibility(mode)
        self.dock._tool_manager.notify_cursor_changed()
        try:
            self.sync_paint_mode_ui()
        except Exception:
            pass

    def _on_erase_mode_from_tool(self) -> None:
        """Sync UI when mode changes via E key in the tool."""
        if not self._tool:
            return
        mode = self._tool.mode
        btn_id = {"draw": 0, "fill": 1, "erase": 2, "scatter": 3}.get(mode, 0)
        self._de_group.blockSignals(True)
        btn = self._de_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._de_group.blockSignals(False)
        self._fill_mode_group.setVisible(mode == "fill")
        if hasattr(self, "_scatter_group"):
            self._scatter_group.setVisible(mode == "scatter")
        self._apply_erase_visibility(mode)
        self.dock._tool_manager.notify_cursor_changed()

    def _apply_erase_visibility(self, mode: str) -> None:
        """Show/hide groups based on erase mode."""
        is_erase = mode == "erase"
        # Eraser group holds Size + Hardness + Restore button.
        self._eraser_group.setVisible(is_erase)
        # Sync erase sliders from the tool whenever the group becomes visible.
        if is_erase and self._tool:
            self._erase_size_slider.blockSignals(True)
            self._erase_size_spin.blockSignals(True)
            self._erase_size_slider.setValue(max(1, round(self._tool.brush_size * 10)))
            self._erase_size_spin.setValue(self._tool.brush_size)
            self._erase_size_slider.blockSignals(False)
            self._erase_size_spin.blockSignals(False)
            hv = int(round(float(getattr(self._tool, "erase_hardness", 1.0)) * 100))
            self._erase_hard_slider.blockSignals(True)
            self._erase_hard_spin.blockSignals(True)
            self._erase_hard_slider.setValue(hv)
            self._erase_hard_spin.setValue(hv)
            self._erase_hard_slider.blockSignals(False)
            self._erase_hard_spin.blockSignals(False)
        # Hide all groups except Mode in erase mode.  NOTE: _color_group and
        # _texture_group are intentionally NOT in this list — their
        # visibility is exclusive (driven by the Channel Content toggle via
        # _update_channel_content), so flipping both to True here would
        # override that and leave both visible.  Hiding the parent
        # _ch_content_group is enough to hide both children during erase;
        # the exclusive-visibility logic re-applies when _ch_content_group
        # becomes visible again.
        for grp in (
            self._channels_group,
            self._dp_preset_group,
            self._brush_group,
            self._ch_content_group,
            self._edge_group,
            self._outline_group,
            self._shadow_group,
            self._bevel_group,
        ):
            grp.setVisible(not is_erase)
        # Re-apply exclusive color/texture visibility when leaving erase mode
        if not is_erase:
            self._update_channel_content()

    def _on_fill_expand_changed(self, v: int) -> None:
        self._fill_expand_lbl.setText(f"{v} px")
        if self._tool:
            self._tool.fill_expand_px = v
        # Persist to the active channel so each channel remembers its
        # own Fill expand value across channel switches.
        self._persist_brush_to_channel()

    def _on_erase_size_slider(self, v: int) -> None:
        val = v / 10.0
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(val)
        self._erase_size_spin.blockSignals(False)
        if self._tool:
            self._tool.brush_size = val
        self._persist_brush_to_channel()

    def _on_erase_size_spin(self, v: float) -> None:
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(max(1, round(v * 10)))
        self._erase_size_slider.blockSignals(False)
        if self._tool:
            self._tool.brush_size = v
        self._persist_brush_to_channel()

    def _on_erase_hard_slider(self, v: int) -> None:
        self._erase_hard_spin.blockSignals(True)
        self._erase_hard_spin.setValue(v)
        self._erase_hard_spin.blockSignals(False)
        if self._tool:
            self._tool.erase_hardness = float(v) / 100.0

    def _on_erase_hard_spin(self, v: int) -> None:
        self._erase_hard_slider.blockSignals(True)
        self._erase_hard_slider.setValue(v)
        self._erase_hard_slider.blockSignals(False)
        if self._tool:
            self._tool.erase_hardness = float(v) / 100.0

    def _on_erase_restore(self) -> None:
        """Clear the active channel's mask completely (undoable).

        Equivalent to "erase everything on this channel in one click" —
        wraps the mutation in a DrawMaskCommand so Ctrl+Z brings the
        content back.
        """
        if not self._tool:
            return
        layer = self._tool._get_active_layer()
        if layer is None:
            return
        channel = self._tool._get_active_channel(layer)
        if channel is None or channel.mask is None:
            return
        from app.commands.draw_commands import DrawMaskCommand
        from app.hex.hex_math import Hex  # noqa: F401 (import keeps linter calm)
        pre = channel.get_mask_snapshot()
        # Build a blank mask of the same bounds / world params.
        from PySide6.QtGui import QImage as _QImg
        w = channel.mask.width()
        h = channel.mask.height()
        blank = _QImg(w, h, _QImg.Format.Format_ARGB32_Premultiplied)
        blank.fill(0)
        channel.mask_image = blank  # setter rebuilds the TiledMask
        layer.mark_channel_dirty(channel.id)
        post = channel.get_mask_snapshot()
        cmd = DrawMaskCommand(layer, channel.id, pre, post)
        self._tool._command_stack.execute(cmd)

    # -------------------------------------------------------------------------
    # Brush
    # -------------------------------------------------------------------------

    def _rebuild_brush_grid(self) -> None:
        for btn in self._brush_buttons.values():
            try:
                self._brush_grid.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._brush_buttons.clear()
        if not self._brush_catalog:
            return
        # Alphabetical sort by display name — makes the grid predictable
        # once the brush library grows beyond a handful of entries.
        sorted_brushes = sorted(
            self._brush_catalog.brushes,
            key=lambda b: (b.display_name or b.id).casefold(),
        )
        for i, brush in enumerate(sorted_brushes):
            btn = self._make_brush_thumb(brush)
            row = i // _BRUSH_COLS
            col = i % _BRUSH_COLS
            self._brush_grid.addWidget(btn, row, col)
            self._brush_buttons[brush.id] = btn
        self._update_brush_selection()

    def _make_brush_thumb(self, brush: LibraryBrush) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(_BRUSH_THUMB + 12, _BRUSH_THUMB + 20)
        btn.setToolTip(f"{brush.display_name}\n{brush.category}")
        pixmap = self._get_brush_thumb(brush)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(_BRUSH_THUMB, _BRUSH_THUMB))
        btn.setText(brush.display_name[:8])
        btn.clicked.connect(
            lambda checked=False, b=brush: self._on_brush_clicked(b)
        )
        return btn

    def _get_brush_thumb(self, brush: LibraryBrush) -> QPixmap | None:
        """Load (and cache) a ``_BRUSH_THUMB``-px brush thumbnail.

        Goes through the persistent disk thumb cache + fast
        QImageReader-scaled-decode path (same idiom used by the
        texture / asset browsers).  Avoids decoding every full-res
        brush PNG on panel activation — the main source of the "Draw
        Layer activation hangs" lag with large brush libraries."""
        if brush.id in self._brush_thumb_cache:
            return self._brush_thumb_cache[brush.id]
        if not brush.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        src = load_thumb(brush.file_path(), _BRUSH_THUMB)
        if src is None:
            return None
        # Centre the thumbnail on a flat dark background for consistent
        # icon size + visual contrast (brush PNGs are typically
        # transparent-background grey squiggles that would otherwise
        # render invisibly on the dark panel).
        result = QPixmap(_BRUSH_THUMB, _BRUSH_THUMB)
        result.fill(QColor("#2b2b2b"))
        p = QPainter(result)
        x = (_BRUSH_THUMB - src.width()) // 2
        y = (_BRUSH_THUMB - src.height()) // 2
        p.drawPixmap(x, y, src)
        p.end()
        self._brush_thumb_cache[brush.id] = result
        return result

    def _on_brush_clicked(self, brush: LibraryBrush) -> None:
        if self._tool:
            self._tool.brush_id = brush.id
        self._update_brush_selection()
        self._persist_brush_to_channel()

    def _update_brush_selection(self) -> None:
        selected_id = self._tool.brush_id if self._tool else ""
        for bid, btn in self._brush_buttons.items():
            if bid == selected_id:
                btn.setStyleSheet("QToolButton { border: 2px solid #4488ff; }")
            else:
                btn.setStyleSheet("")

    # Brush Manager / Sidebar

    def _on_open_brush_manager(self) -> None:
        dialog = BrushManagerDialog(self.dock.window())
        dialog.catalog_changed.connect(self._on_brush_manager_changed)
        dialog.exec()

    def _on_brush_manager_changed(self) -> None:
        self._brush_catalog = load_brush_catalog()
        self._brush_thumb_cache.clear()
        self._rebuild_brush_grid()
        if self._brush_sidebar and self._brush_sidebar.isVisible():
            self._brush_sidebar.invalidate_cache()
            self._sync_brush_sidebar()

    def _on_toggle_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._brush_sidebar:
                self._brush_sidebar = BrushBrowserSidebar(self.dock.window())
                self._brush_sidebar.brush_clicked.connect(
                    self._on_sidebar_brush_clicked
                )
                self._brush_sidebar.closed.connect(self._on_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, self._brush_sidebar
                )
                main_win.splitDockWidget(
                    self.dock, self._brush_sidebar, Qt.Orientation.Horizontal
                )
            self._brush_sidebar.show()
            self._sync_brush_sidebar()
        else:
            if self._brush_sidebar:
                self._brush_sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_brush_sidebar(self) -> None:
        if not self._brush_sidebar or not self._brush_sidebar.isVisible():
            return
        brushes = self._brush_catalog.brushes if self._brush_catalog else []
        selected_id = self._tool.brush_id if self._tool else None
        self._brush_sidebar.set_brushes(brushes, selected_id)

    def _on_sidebar_brush_clicked(self, brush: LibraryBrush) -> None:
        self._on_brush_clicked(brush)

    def _on_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_expand_btn"):
                self._expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # Texture Manager / Sidebar

    def _on_open_texture_manager(self) -> None:
        ch = self._get_active_channel()
        initial = ch.texture_id if ch is not None else None
        dialog = TextureManagerDialog(
            self.dock.window(), initial_texture_id=initial,
        )
        dialog.catalog_changed.connect(self._on_texture_manager_changed)
        dialog.exec()

    def _on_texture_manager_changed(self) -> None:
        self._texture_catalog = load_texture_catalog()
        self._texture_thumb_cache.clear()
        if self._texture_sidebar:
            self._texture_sidebar.invalidate_cache()
        self._refresh_texture_filter_combos()
        self._rebuild_texture_grid()
        if self._texture_sidebar and self._texture_sidebar.isVisible():
            self._sync_texture_sidebar()

    def refresh_texture_catalog(self) -> None:
        """Reload texture catalog (called on tool switch to pick up imports from other tools)."""
        if not hasattr(self, "_texture_catalog"):
            return
        self._texture_catalog = load_texture_catalog()
        # The texture filter combos + grid only exist after create() has
        # run.  refresh_texture_catalog can be called BEFORE the first
        # create() (e.g. another tool's import while Draw has never been
        # opened) → guard against the attributes missing, otherwise we
        # crash in _rebuild_texture_grid / _refresh_texture_filter_combos.
        if not hasattr(self, "_tex_game_combo"):
            return
        self._refresh_texture_filter_combos()
        self._rebuild_texture_grid()
        if self._texture_sidebar and self._texture_sidebar.isVisible():
            self._sync_texture_sidebar()

    def refresh_palette_catalog(self) -> None:
        """Reload palette combo (called when the palette editor reports changes)."""
        if not hasattr(self, "_d_palette_combo"):
            return
        self._d_refresh_palette_combo()

    def _on_toggle_texture_sidebar(self, checked: bool) -> None:
        if checked:
            self.dock._save_panel_width()
            if not self._texture_sidebar:
                self._texture_sidebar = TextureBrowserSidebar(self.dock.window())
                self._texture_sidebar.texture_clicked.connect(
                    self._on_sidebar_texture_clicked
                )
                self._texture_sidebar.closed.connect(self._on_texture_sidebar_closed)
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

    def _sync_texture_sidebar(self) -> None:
        if not self._texture_sidebar or not self._texture_sidebar.isVisible():
            return
        textures = self._filtered_browser_textures()
        ch = self._get_active_channel()
        selected_id = ch.texture_id if ch else None
        self._texture_sidebar.set_textures(textures, selected_id)

    def _on_sidebar_texture_clicked(self, tex: LibraryTexture) -> None:
        self._on_texture_clicked(tex)

    def _on_texture_sidebar_closed(self) -> None:
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_tex_expand_btn"):
                self._tex_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    # -------------------------------------------------------------------------
    # Size / Hardness / Flow
    # -------------------------------------------------------------------------

    def _on_size_slider(self, val: int) -> None:
        if not self._tool:
            return
        size = val / 10.0
        self._tool.brush_size = size
        self._size_spin.blockSignals(True)
        self._size_spin.setValue(size)
        self._size_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_size_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.brush_size = val
        self._size_slider.blockSignals(True)
        self._size_slider.setValue(max(1, round(val * 10)))
        self._size_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_random_size_toggled(self, checked: bool) -> None:
        if not self._tool:
            return
        self._tool.random_brush_size = checked
        self._random_size_details.setEnabled(checked)
        self._size_slider.setEnabled(not checked)
        self._size_spin.setEnabled(not checked)
        self._persist_brush_to_channel()

    def _on_random_shape_toggled(self, checked: bool) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape = bool(checked)
        self._random_shape_details.setEnabled(bool(checked))
        self._persist_brush_to_channel()

    def _on_random_rotation_toggled(self, checked: bool) -> None:
        if not self._tool:
            return
        self._tool.random_brush_rotation = bool(checked)
        self._persist_brush_to_channel()

    def _on_rnd_shape_points_slider(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_points = int(v)
        self._rnd_shape_points_spin.blockSignals(True)
        self._rnd_shape_points_spin.setValue(int(v))
        self._rnd_shape_points_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_points_spin(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_points = int(v)
        self._rnd_shape_points_slider.blockSignals(True)
        self._rnd_shape_points_slider.setValue(int(v))
        self._rnd_shape_points_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_sq_slider(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_squareness = float(v) / 100.0
        self._rnd_shape_sq_spin.blockSignals(True)
        self._rnd_shape_sq_spin.setValue(int(v))
        self._rnd_shape_sq_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_sq_spin(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_squareness = float(v) / 100.0
        self._rnd_shape_sq_slider.blockSignals(True)
        self._rnd_shape_sq_slider.setValue(int(v))
        self._rnd_shape_sq_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_asp_slider(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_aspect = float(v) / 100.0
        self._rnd_shape_asp_spin.blockSignals(True)
        self._rnd_shape_asp_spin.setValue(int(v))
        self._rnd_shape_asp_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_asp_spin(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_aspect = float(v) / 100.0
        self._rnd_shape_asp_slider.blockSignals(True)
        self._rnd_shape_asp_slider.setValue(int(v))
        self._rnd_shape_asp_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_dep_slider(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_depth = float(v) / 100.0 * 0.8
        self._rnd_shape_dep_spin.blockSignals(True)
        self._rnd_shape_dep_spin.setValue(int(v))
        self._rnd_shape_dep_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_dep_spin(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_depth = float(v) / 100.0 * 0.8
        self._rnd_shape_dep_slider.blockSignals(True)
        self._rnd_shape_dep_slider.setValue(int(v))
        self._rnd_shape_dep_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_ero_slider(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_erode = float(v) / 100.0
        self._rnd_shape_ero_spin.blockSignals(True)
        self._rnd_shape_ero_spin.setValue(int(v))
        self._rnd_shape_ero_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_shape_ero_spin(self, v: int) -> None:
        if not self._tool:
            return
        self._tool.random_brush_shape_erode = float(v) / 100.0
        self._rnd_shape_ero_slider.blockSignals(True)
        self._rnd_shape_ero_slider.setValue(int(v))
        self._rnd_shape_ero_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_min_slider(self, val: int) -> None:
        if not self._tool:
            return
        v = val / 10.0
        self._tool.random_brush_min = v
        self._rnd_min_spin.blockSignals(True)
        self._rnd_min_spin.setValue(v)
        self._rnd_min_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_min_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.random_brush_min = val
        self._rnd_min_slider.blockSignals(True)
        self._rnd_min_slider.setValue(max(1, round(val * 10)))
        self._rnd_min_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_max_slider(self, val: int) -> None:
        if not self._tool:
            return
        v = val / 10.0
        self._tool.random_brush_max = v
        self._rnd_max_spin.blockSignals(True)
        self._rnd_max_spin.setValue(v)
        self._rnd_max_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_rnd_max_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.random_brush_max = val
        self._rnd_max_slider.blockSignals(True)
        self._rnd_max_slider.setValue(max(1, round(val * 10)))
        self._rnd_max_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_hard_slider(self, val: int) -> None:
        if not self._tool:
            return
        h = val / 100.0
        self._tool.hardness = h
        self._hard_spin.blockSignals(True)
        self._hard_spin.setValue(val)
        self._hard_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_hard_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.hardness = val / 100.0
        self._hard_slider.blockSignals(True)
        self._hard_slider.setValue(val)
        self._hard_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_flow_slider(self, val: int) -> None:
        if not self._tool:
            return
        f = max(0.01, val / 100.0)
        self._tool.flow = f
        self._flow_spin.blockSignals(True)
        self._flow_spin.setValue(max(1, val))
        self._flow_spin.blockSignals(False)
        self._persist_brush_to_channel()

    def _on_flow_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.flow = val / 100.0
        self._flow_slider.blockSignals(True)
        self._flow_slider.setValue(max(1, val))
        self._flow_slider.blockSignals(False)
        self._persist_brush_to_channel()

    def _sync_brush_params_from_tool(self) -> None:
        """Sync brush size/hardness/flow UI from tool (called during drag-to-adjust).

        Also persists the updated tool state onto the active channel so the
        drag-adjusted values stick to that channel exactly like slider edits.
        """
        if not self._tool:
            return
        self._persist_brush_to_channel()
        self._size_slider.blockSignals(True)
        self._size_spin.blockSignals(True)
        self._size_slider.setValue(max(1, min(5000, round(self._tool.brush_size * 10))))
        self._size_spin.setValue(self._tool.brush_size)
        self._size_slider.blockSignals(False)
        self._size_spin.blockSignals(False)

        self._hard_slider.blockSignals(True)
        self._hard_spin.blockSignals(True)
        self._hard_slider.setValue(int(self._tool.hardness * 100))
        self._hard_spin.setValue(int(round(self._tool.hardness * 100)))
        self._hard_slider.blockSignals(False)
        self._hard_spin.blockSignals(False)

        self._flow_slider.blockSignals(True)
        self._flow_spin.blockSignals(True)
        self._flow_slider.setValue(max(1, int(self._tool.flow * 100)))
        self._flow_spin.setValue(max(1, int(round(self._tool.flow * 100))))
        self._flow_slider.blockSignals(False)
        self._flow_spin.blockSignals(False)

        # Also sync erase size slider when in erase mode
        if self._tool.mode == "erase":
            self._erase_size_slider.blockSignals(True)
            self._erase_size_spin.blockSignals(True)
            self._erase_size_slider.setValue(max(1, min(5000, round(self._tool.brush_size * 10))))
            self._erase_size_spin.setValue(self._tool.brush_size)
            self._erase_size_slider.blockSignals(False)
            self._erase_size_spin.blockSignals(False)

    # -------------------------------------------------------------------------
    # Color (active channel)
    # -------------------------------------------------------------------------

    def _on_color_pick(self) -> None:
        ch = self._get_active_channel()
        if ch is None:
            return
        color = QColorDialog.getColor(
            QColor(ch.color),
            self.dock.window(), "Channel Color",
        )
        if color.isValid():
            self._apply_channel_edit(color=color.name())
            update_color_btn(self._color_btn, color)

    def _on_opacity_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        o = val / 100.0
        self._opacity_spin.blockSignals(True)
        self._opacity_spin.setValue(val)
        self._opacity_spin.blockSignals(False)
        self._tex_opacity_slider.blockSignals(True)
        self._tex_opacity_slider.setValue(val)
        self._tex_opacity_slider.blockSignals(False)
        self._tex_opacity_spin.blockSignals(True)
        self._tex_opacity_spin.setValue(val)
        self._tex_opacity_spin.blockSignals(False)
        self._apply_channel_edit(opacity=o)

    def _on_opacity_spin(self, val: int) -> None:
        if self._updating_ui:
            return
        self._opacity_slider.blockSignals(True)
        self._opacity_slider.setValue(val)
        self._opacity_slider.blockSignals(False)
        self._tex_opacity_slider.blockSignals(True)
        self._tex_opacity_slider.setValue(val)
        self._tex_opacity_slider.blockSignals(False)
        self._tex_opacity_spin.blockSignals(True)
        self._tex_opacity_spin.setValue(val)
        self._tex_opacity_spin.blockSignals(False)
        self._apply_channel_edit(opacity=val / 100.0)

    def _on_tex_opacity_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        o = val / 100.0
        self._tex_opacity_spin.blockSignals(True)
        self._tex_opacity_spin.setValue(val)
        self._tex_opacity_spin.blockSignals(False)
        self._opacity_slider.blockSignals(True)
        self._opacity_slider.setValue(val)
        self._opacity_slider.blockSignals(False)
        self._opacity_spin.blockSignals(True)
        self._opacity_spin.setValue(val)
        self._opacity_spin.blockSignals(False)
        self._apply_channel_edit(opacity=o)

    def _on_tex_opacity_spin(self, val: int) -> None:
        if self._updating_ui:
            return
        self._tex_opacity_slider.blockSignals(True)
        self._tex_opacity_slider.setValue(val)
        self._tex_opacity_slider.blockSignals(False)
        self._opacity_slider.blockSignals(True)
        self._opacity_slider.setValue(val)
        self._opacity_slider.blockSignals(False)
        self._opacity_spin.blockSignals(True)
        self._opacity_spin.setValue(val)
        self._opacity_spin.blockSignals(False)
        self._apply_channel_edit(opacity=val / 100.0)

    # -------------------------------------------------------------------------
    # Texture (active channel)
    # -------------------------------------------------------------------------

    def _refresh_texture_filter_combos(self) -> None:
        """Populate Game/Category combos from the current catalog."""
        if not self._texture_catalog:
            return
        # Guard: catalog refresh can fire BEFORE create() has built the
        # channel-texture combos (e.g. first-ever catalog refresh after
        # startup, before the user selects the Draw tool).  In that
        # case there is nothing to populate yet; create() calls us
        # again at the end of its setup.
        if not hasattr(self, "_tex_game_combo"):
            return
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

    def _filtered_browser_textures(self) -> list:
        """Return textures matching the current Game/Category/Search filters."""
        from app.io.texture_library import tex_scope_matches
        if not self._texture_catalog:
            return []
        game = self._tex_game_combo.currentText()
        category = self._tex_category_combo.currentText()
        search = self._tex_search_edit.text().strip().lower()
        scope = (
            self._tex_scope_combo.currentText()
            if hasattr(self, "_tex_scope_combo") else "All"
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

    def _on_texture_filter_changed(self) -> None:
        """Rebuild texture grid and sidebar when any filter changes."""
        self._rebuild_texture_grid()
        if self._texture_sidebar and self._texture_sidebar.isVisible():
            self._sync_texture_sidebar()

    def _rebuild_texture_grid(self) -> None:
        for btn in self._texture_buttons.values():
            try:
                self._tex_grid.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._texture_buttons.clear()
        if not self._texture_catalog:
            return
        for i, tex in enumerate(self._filtered_browser_textures()):
            btn = self._make_tex_thumb(tex)
            row = i // _TEX_COLS
            col = i % _TEX_COLS
            self._tex_grid.addWidget(btn, row, col)
            self._texture_buttons[tex.id] = btn
        self._update_texture_selection()

    def _make_tex_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(_TEX_THUMB + 12, _TEX_THUMB + 20)
        btn.setToolTip(f"{tex.display_name}\n{tex.category}\n(Double-click for full preview)")
        pixmap = self._get_tex_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(_TEX_THUMB, _TEX_THUMB))
        btn.setText(tex.display_name[:8])
        btn.clicked.connect(
            lambda checked=False, t=tex: self._on_texture_clicked(t)
        )
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _get_tex_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        if tex.id in self._texture_thumb_cache:
            return self._texture_thumb_cache[tex.id]
        if not tex.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pixmap = load_thumb(tex.file_path(), _TEX_THUMB)
        if pixmap is None:
            return None
        self._texture_thumb_cache[tex.id] = pixmap
        return pixmap

    def _on_texture_clicked(self, tex: LibraryTexture) -> None:
        self._apply_channel_edit(texture_id=tex.id)
        # _apply_channel_edit → _update_channel_content will switch to Texture mode
        self._sync_texture_sidebar()

    def _update_texture_selection(self) -> None:
        ch = self._get_active_channel()
        selected_id = ch.texture_id if ch else ""
        for tid, btn in self._texture_buttons.items():
            if tid == selected_id:
                btn.setStyleSheet("QToolButton { border: 2px solid #4488ff; }")
            else:
                btn.setStyleSheet("")

    def _on_tex_zoom_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        z = val / 100.0
        self._tex_zoom_spin.blockSignals(True)
        self._tex_zoom_spin.setValue(z)
        self._tex_zoom_spin.blockSignals(False)
        # Light edit: zoom change must NOT trigger `_update_channel_content`.
        # That helper reads `ch.texture_id` and would flip the Color/Texture
        # mode button back to Color when the channel has no texture assigned
        # yet, kicking the user out of Texture mode.  Zoom / rotation never
        # affect mode / group visibility, so the full rebuild is unnecessary.
        self._apply_channel_edit_light(texture_zoom=z)

    def _on_tex_zoom_spin(self, val: float) -> None:
        if self._updating_ui:
            return
        self._tex_zoom_slider.blockSignals(True)
        self._tex_zoom_slider.setValue(int(val * 100))
        self._tex_zoom_slider.blockSignals(False)
        self._apply_channel_edit_light(texture_zoom=val)

    def _on_tex_rot_slider(self, val: int) -> None:
        if self._updating_ui:
            return
        self._tex_rot_spin.blockSignals(True)
        self._tex_rot_spin.setValue(float(val))
        self._tex_rot_spin.blockSignals(False)
        self._apply_channel_edit_light(texture_rotation=float(val))

    def _on_tex_rot_spin(self, val: float) -> None:
        if self._updating_ui:
            return
        self._tex_rot_slider.blockSignals(True)
        self._tex_rot_slider.setValue(int(val))
        self._tex_rot_slider.blockSignals(False)
        self._apply_channel_edit_light(texture_rotation=val)

    # -------------------------------------------------------------------------
    # Outline (layer-level)
    # -------------------------------------------------------------------------

    def _on_outline_toggled(self, checked: bool) -> None:
        self._outline_container.setEnabled(checked)
        self._apply_layer_effect(outline_enabled=checked)

    def _on_dr_outline_above_toggled(self, checked: bool) -> None:
        self._apply_layer_effect(outline_above_effects=bool(checked))

    def _on_outline_color(self) -> None:
        layer = self._get_draw_layer()
        if not layer:
            return
        color = QColorDialog.getColor(
            QColor(layer.outline_color),
            self.dock.window(), "Outline Color",
        )
        if color.isValid():
            update_color_btn(self._outline_color_btn, color)
            self._apply_layer_effect(outline_color=color.name())

    def _on_outline_width_slider(self, val: int) -> None:
        w = val / 2.0
        self._outline_width_spin.blockSignals(True)
        self._outline_width_spin.setValue(w)
        self._outline_width_spin.blockSignals(False)
        self._apply_layer_effect(outline_width=w)

    def _on_outline_width_spin(self, val: float) -> None:
        self._outline_width_slider.blockSignals(True)
        self._outline_width_slider.setValue(int(val * 2))
        self._outline_width_slider.blockSignals(False)
        self._apply_layer_effect(outline_width=val)

    def _on_outline_opacity_slider(self, val: int) -> None:
        self._outline_opacity_spin.blockSignals(True)
        self._outline_opacity_spin.setValue(val)
        self._outline_opacity_spin.blockSignals(False)
        self._apply_layer_effect(outline_opacity=val / 100.0)

    def _on_outline_opacity_spin(self, val: int) -> None:
        self._outline_opacity_slider.blockSignals(True)
        self._outline_opacity_slider.setValue(val)
        self._outline_opacity_slider.blockSignals(False)
        self._apply_layer_effect(outline_opacity=val / 100.0)

    # --- Outline Paint Mode / Texture handlers ---------------------------

    def _on_ol_paint_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        is_tex = button_id == 1
        self._ol_tex_container.setVisible(is_tex)
        self._ol_color_container.setVisible(not is_tex)
        self._apply_layer_effect(outline_paint_mode="texture" if is_tex else "color")

    # --- Outline Color palette helpers (mirrors Hexside / channel) ------

    def _dr_ol_refresh_palette_combo(self) -> None:
        if not hasattr(self, "_ol_palette_combo"):
            return
        self._ol_palette_combo.blockSignals(True)
        current = self._ol_palette_combo.currentText()
        self._ol_palette_combo.clear()
        for name in list_palettes():
            self._ol_palette_combo.addItem(name)
        idx = self._ol_palette_combo.findText(current)
        if idx >= 0:
            self._ol_palette_combo.setCurrentIndex(idx)
        self._ol_palette_combo.blockSignals(False)

    def _dr_ol_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._ol_current_palette = load_palette(name)
        except FileNotFoundError:
            self._ol_current_palette = None
        self._ol_selected_palette_idx = -1
        self._dr_ol_rebuild_color_grid()

    def _dr_ol_rebuild_color_grid(self) -> None:
        for btn in self._ol_palette_color_buttons:
            try:
                self._ol_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._ol_palette_color_buttons.clear()
        if not self._ol_current_palette:
            return
        for i, pc in enumerate(self._ol_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._dr_ol_on_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._ol_color_grid_layout.addWidget(btn, row, col)
            self._ol_palette_color_buttons.append(btn)

    def _dr_ol_on_palette_color_clicked(self, idx: int) -> None:
        if not self._ol_current_palette or idx >= len(self._ol_current_palette.colors):
            return
        if 0 <= self._ol_selected_palette_idx < len(self._ol_palette_color_buttons):
            old_pc = self._ol_current_palette.colors[self._ol_selected_palette_idx]
            style_palette_swatch(
                self._ol_palette_color_buttons[self._ol_selected_palette_idx],
                old_pc.color, selected=False,
            )
        self._ol_selected_palette_idx = idx
        pc = self._ol_current_palette.colors[idx]
        style_palette_swatch(
            self._ol_palette_color_buttons[idx], pc.color, selected=True,
        )
        self._apply_layer_effect(outline_color=QColor(pc.color).name())
        update_color_btn(self._outline_color_btn, QColor(pc.color))

    # --- Outline Texture picker helpers (mirrors Hexside) ---------------

    def _dr_ol_refresh_tex_filters(self) -> None:
        if not hasattr(self, "_ol_tex_game_combo"):
            return
        catalog = load_texture_catalog()
        games = sorted({t.game for t in catalog.textures if t.game})
        cats = sorted({t.category for t in catalog.textures if t.category})
        for combo, items in (
            (self._ol_tex_game_combo, games),
            (self._ol_tex_category_combo, cats),
        ):
            combo.blockSignals(True)
            current = combo.currentText()
            combo.clear()
            combo.addItem("All")
            for it in items:
                combo.addItem(it)
            i = combo.findText(current)
            if i >= 0:
                combo.setCurrentIndex(i)
            combo.blockSignals(False)

    def _dr_ol_filtered_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        catalog = load_texture_catalog()
        if catalog is None:
            return []
        game = self._ol_tex_game_combo.currentText() if hasattr(self, "_ol_tex_game_combo") else "All"
        cat = self._ol_tex_category_combo.currentText() if hasattr(self, "_ol_tex_category_combo") else "All"
        search = self._ol_tex_search_edit.text().lower() if hasattr(self, "_ol_tex_search_edit") else ""
        scope = self._ol_tex_scope_combo.currentText() if hasattr(self, "_ol_tex_scope_combo") else "All"
        out = []
        for t in catalog.textures:
            if not tex_scope_matches(t, scope):
                continue
            if game and game != "All" and t.game != game:
                continue
            if cat and cat != "All" and t.category != cat:
                continue
            if search and search not in t.display_name.lower():
                continue
            out.append(t)
        return out

    def _dr_ol_on_tex_filter_changed(self, *_args) -> None:
        self._dr_ol_rebuild_tex_grid()

    def _dr_ol_rebuild_tex_grid(self) -> None:
        if not hasattr(self, "_ol_tex_grid_layout"):
            return
        for btn in self._ol_tex_buttons.values():
            try:
                self._ol_tex_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._ol_tex_buttons.clear()
        for i, tex in enumerate(self._dr_ol_filtered_textures()):
            btn = self._dr_ol_make_tex_thumb(tex)
            row = i // _TEX_COLS
            col = i % _TEX_COLS
            self._ol_tex_grid_layout.addWidget(btn, row, col)
            self._ol_tex_buttons[tex.id] = btn
        self._dr_ol_update_tex_selection()

    def _dr_ol_get_tex_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        """Fast thumbnail via the persistent disk cache + QImageReader
        scaled-decode (same as _dr_eb_get_tex_thumb).  Turns the second
        15-second hang in the Draw-tool panel rebuild into a few ms per
        thumb (and effectively instant after the first project load,
        once the disk cache is warm)."""
        if tex.id in self._ol_tex_thumb_cache:
            return self._ol_tex_thumb_cache[tex.id]
        if not tex.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pm = load_thumb(tex.file_path(), _TEX_THUMB)
        if pm is None:
            return None
        self._ol_tex_thumb_cache[tex.id] = pm
        return pm

    def _dr_ol_make_tex_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(_TEX_THUMB + 12, _TEX_THUMB + 20)
        btn.setToolTip(f"{tex.display_name}\n{tex.category}\n(Double-click for full preview)")
        pm = self._dr_ol_get_tex_thumb(tex)
        if pm:
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(_TEX_THUMB, _TEX_THUMB))
        btn.setText(tex.display_name[:8])
        btn.setCheckable(True)
        btn.clicked.connect(
            lambda checked=False, t=tex: self._dr_ol_on_tex_clicked(t)
        )
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _dr_ol_on_tex_clicked(self, tex: LibraryTexture) -> None:
        self._apply_layer_effect(outline_texture_id=tex.id)
        self._dr_ol_update_tex_selection()

    def _dr_ol_update_tex_selection(self) -> None:
        layer = self._get_draw_layer()
        selected = layer.outline_texture_id if layer else ""
        for tex_id, btn in self._ol_tex_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(tex_id == selected)
            btn.blockSignals(False)

    # --- Zoom / Rotation handlers (unchanged semantics) -----------------

    def _on_ol_tex_zoom_slider(self, val: int) -> None:
        z = val / 10.0
        self._ol_tex_zoom_spin.blockSignals(True)
        self._ol_tex_zoom_spin.setValue(z)
        self._ol_tex_zoom_spin.blockSignals(False)
        self._apply_layer_effect(outline_texture_zoom=z)

    def _on_ol_tex_zoom_spin(self, val: float) -> None:
        self._ol_tex_zoom_slider.blockSignals(True)
        self._ol_tex_zoom_slider.setValue(int(round(val * 10)))
        self._ol_tex_zoom_slider.blockSignals(False)
        self._apply_layer_effect(outline_texture_zoom=float(val))

    def _on_ol_tex_rot_slider(self, val: int) -> None:
        self._ol_tex_rot_spin.blockSignals(True)
        self._ol_tex_rot_spin.setValue(val)
        self._ol_tex_rot_spin.blockSignals(False)
        self._sync_ol_tex_rot_buttons(val)
        self._apply_layer_effect(outline_texture_rotation=float(val))

    def _on_ol_tex_rot_spin(self, val: int) -> None:
        self._ol_tex_rot_slider.blockSignals(True)
        self._ol_tex_rot_slider.setValue(val)
        self._ol_tex_rot_slider.blockSignals(False)
        self._sync_ol_tex_rot_buttons(val)
        self._apply_layer_effect(outline_texture_rotation=float(val))

    def _on_ol_tex_rot_preset(self, deg: int) -> None:
        self._ol_tex_rot_slider.blockSignals(True)
        self._ol_tex_rot_slider.setValue(deg)
        self._ol_tex_rot_slider.blockSignals(False)
        self._ol_tex_rot_spin.blockSignals(True)
        self._ol_tex_rot_spin.setValue(deg)
        self._ol_tex_rot_spin.blockSignals(False)
        self._sync_ol_tex_rot_buttons(deg)
        self._apply_layer_effect(outline_texture_rotation=float(deg))

    def _sync_ol_tex_rot_buttons(self, deg: int) -> None:
        # Same stale-ref guard as _sync_eb_tex_rot_buttons — see note there.
        alive: list = []
        for btn in self._ol_tex_rot_buttons:
            try:
                btn_deg = int(btn.text())
            except (ValueError, RuntimeError):
                continue
            try:
                btn.blockSignals(True)
                btn.setChecked(btn_deg == int(deg))
                btn.blockSignals(False)
            except RuntimeError:
                continue
            alive.append(btn)
        self._ol_tex_rot_buttons = alive

    # -------------------------------------------------------------------------
    # Shadow (layer-level)
    # -------------------------------------------------------------------------

    def _on_shadow_toggled(self, checked: bool) -> None:
        self._shadow_container.setEnabled(checked)
        self._apply_layer_effect(shadow_enabled=checked)

    def _on_shadow_type(self, text: str) -> None:
        self._apply_layer_effect(
            shadow_type="inner" if text == "Inner" else "outer"
        )

    def _on_shadow_color(self) -> None:
        layer = self._get_draw_layer()
        if not layer:
            return
        color = QColorDialog.getColor(
            QColor(layer.shadow_color),
            self.dock.window(), "Shadow Color",
        )
        if color.isValid():
            update_color_btn(self._shadow_color_btn, color)
            self._apply_layer_effect(shadow_color=color.name())

    def _on_shadow_opacity_slider(self, val: int) -> None:
        o = val / 100.0
        self._shadow_opacity_spin.blockSignals(True)
        self._shadow_opacity_spin.setValue(val)
        self._shadow_opacity_spin.blockSignals(False)
        self._apply_layer_effect(shadow_opacity=o)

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
        self._apply_layer_effect(
            bevel_type="inner" if text == "Inner" else "outer")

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
        layer = self._get_draw_layer()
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
        layer = self._get_draw_layer()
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
        """Populate the structure pattern combo from the Pattern library.

        Structure has its own dedicated library (Edit > Edit Patterns…);
        the picker here lists Patterns only, never Textures."""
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

    # -------------------------------------------------------------------------
    # Palette
    # -------------------------------------------------------------------------

    def _d_refresh_palette_combo(self) -> None:
        self._d_palette_combo.blockSignals(True)
        current = self._d_palette_combo.currentText()
        self._d_palette_combo.clear()
        for name in list_palettes():
            self._d_palette_combo.addItem(name)
        idx = self._d_palette_combo.findText(current)
        if idx >= 0:
            self._d_palette_combo.setCurrentIndex(idx)
        self._d_palette_combo.blockSignals(False)

    def _d_on_palette_changed(self, name: str) -> None:
        if not name:
            return
        try:
            self._d_current_palette = load_palette(name)
        except FileNotFoundError:
            self._d_current_palette = None
        self._d_selected_palette_idx = -1
        self._d_rebuild_color_grid()

    def _d_rebuild_color_grid(self) -> None:
        for btn in self._d_palette_color_buttons:
            try:
                self._d_color_grid_layout.removeWidget(btn)
                btn.deleteLater()
            except RuntimeError:
                pass
        self._d_palette_color_buttons.clear()
        if not self._d_current_palette:
            return
        for i, pc in enumerate(self._d_current_palette.colors):
            btn = make_palette_swatch(pc.name, pc.color)
            btn.clicked.connect(
                lambda checked=False, idx=i: self._d_on_palette_color_clicked(idx)
            )
            row = i // PALETTE_GRID_COLS
            col = i % PALETTE_GRID_COLS
            self._d_color_grid_layout.addWidget(btn, row, col)
            self._d_palette_color_buttons.append(btn)

    def _d_on_palette_color_clicked(self, idx: int) -> None:
        if not self._d_current_palette or idx >= len(self._d_current_palette.colors):
            return
        # Deselect previous
        if 0 <= self._d_selected_palette_idx < len(self._d_palette_color_buttons):
            old_pc = self._d_current_palette.colors[self._d_selected_palette_idx]
            self._d_style_palette_btn(
                self._d_palette_color_buttons[self._d_selected_palette_idx],
                old_pc.color, selected=False,
            )
        # Select new
        self._d_selected_palette_idx = idx
        pc = self._d_current_palette.colors[idx]
        self._d_style_palette_btn(
            self._d_palette_color_buttons[idx], pc.color, selected=True,
        )
        # Apply to active channel
        self._apply_channel_edit(color=QColor(pc.color).name())
        if hasattr(self, "_color_btn"):
            update_color_btn(self._color_btn, QColor(pc.color))

    def _d_style_palette_btn(
        self, btn, color_hex: str, selected: bool
    ) -> None:
        style_palette_swatch(btn, color_hex, selected)

    # -------------------------------------------------------------------------
    # Scatter mode handlers
    # -------------------------------------------------------------------------

    def _on_sc_region_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool:
            return
        mode = {0: "lasso", 1: "hex", 2: "path"}.get(btn_id, "lasso")
        self._tool.scatter_region_mode = mode
        # Switching sub-mode discards the current region (a lasso polygon
        # can't be interpreted as a hex selection or path and vice versa).
        self._tool.scatter_clear()
        # Toggle the mode-specific sub-containers.
        is_path = (mode == "path")
        self._sc_path_container.setVisible(is_path)
        self._sc_dist_container.setVisible(not is_path)
        self._sc_count_container.setVisible(
            not is_path and self._tool.scatter_count_mode == "count"
        )
        self._sc_density_container.setVisible(
            not is_path and self._tool.scatter_count_mode == "density"
        )
        self._sc_amount_count_btn.setEnabled(not is_path)
        self._sc_amount_dens_btn.setEnabled(not is_path)
        self._canvas_update()

    def _on_sc_pl_slider(self, val: int) -> None:
        if not self._tool:
            return
        v = float(val) / 10.0
        self._tool.scatter_path_density = v
        self._sc_pl_spin.blockSignals(True)
        self._sc_pl_spin.setValue(v)
        self._sc_pl_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pl_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.scatter_path_density = float(val)
        self._sc_pl_slider.blockSignals(True)
        self._sc_pl_slider.setValue(max(1, int(round(val * 10))))
        self._sc_pl_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pw_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_path_width = float(val)
        self._sc_pw_spin.blockSignals(True)
        self._sc_pw_spin.setValue(float(val))
        self._sc_pw_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pw_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.scatter_path_width = float(val)
        self._sc_pw_slider.blockSignals(True)
        self._sc_pw_slider.setValue(min(200, int(round(val))))
        self._sc_pw_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_ps_slider(self, val: int) -> None:
        if not self._tool:
            return
        v = float(val) / 100.0
        self._tool.scatter_path_smoothness = v
        self._sc_ps_spin.blockSignals(True)
        self._sc_ps_spin.setValue(int(val))
        self._sc_ps_spin.blockSignals(False)
        # Re-finalize the current path with the new smoothness so the
        # user sees the curvature change live (if a path was already
        # drawn).  Only has effect when a raw path is present.
        if self._tool._scatter_path_raw:
            self._tool._finalize_scatter_path()
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_ps_spin(self, val: int) -> None:
        if not self._tool:
            return
        v = float(val) / 100.0
        self._tool.scatter_path_smoothness = v
        self._sc_ps_slider.blockSignals(True)
        self._sc_ps_slider.setValue(int(val))
        self._sc_ps_slider.blockSignals(False)
        if self._tool._scatter_path_raw:
            self._tool._finalize_scatter_path()
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pa_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_path_along_jitter = float(val) / 100.0
        self._sc_pa_spin.blockSignals(True)
        self._sc_pa_spin.setValue(int(val))
        self._sc_pa_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pa_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_path_along_jitter = float(val) / 100.0
        self._sc_pa_slider.blockSignals(True)
        self._sc_pa_slider.setValue(int(val))
        self._sc_pa_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_amount_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked or not self._tool:
            return
        mode = "count" if btn_id == 0 else "density"
        self._tool.scatter_count_mode = mode
        self._sc_count_container.setVisible(mode == "count")
        self._sc_density_container.setVisible(mode == "density")
        # Recompute preview with the new sizing basis if a region is set.
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_count_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_count = int(val)
        self._sc_count_spin.blockSignals(True)
        self._sc_count_spin.setValue(int(val))
        self._sc_count_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_count_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_count = int(val)
        self._sc_count_slider.blockSignals(True)
        # Slider caps at 500 but spin accepts up to 5000 for manual entry.
        self._sc_count_slider.setValue(min(500, int(val)))
        self._sc_count_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_density_slider(self, val: int) -> None:
        if not self._tool:
            return
        v = float(val) / 10.0
        self._tool.scatter_density = v
        self._sc_density_spin.blockSignals(True)
        self._sc_density_spin.setValue(v)
        self._sc_density_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_density_spin(self, val: float) -> None:
        if not self._tool:
            return
        self._tool.scatter_density = float(val)
        self._sc_density_slider.blockSignals(True)
        self._sc_density_slider.setValue(max(1, int(val * 10)))
        self._sc_density_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_reg_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_regularity = float(val) / 100.0
        self._sc_reg_spin.blockSignals(True)
        self._sc_reg_spin.setValue(int(val))
        self._sc_reg_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_reg_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_regularity = float(val) / 100.0
        self._sc_reg_slider.blockSignals(True)
        self._sc_reg_slider.setValue(int(val))
        self._sc_reg_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_dist_slider(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_distribution = float(val) / 100.0
        self._sc_dist_spin.blockSignals(True)
        self._sc_dist_spin.setValue(int(val))
        self._sc_dist_spin.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_dist_spin(self, val: int) -> None:
        if not self._tool:
            return
        self._tool.scatter_distribution = float(val) / 100.0
        self._sc_dist_slider.blockSignals(True)
        self._sc_dist_slider.setValue(int(val))
        self._sc_dist_slider.blockSignals(False)
        self._tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_apply(self) -> None:
        if not self._tool:
            return
        self._tool.scatter_commit()
        self._canvas_update()

    def _on_sc_clear(self) -> None:
        if not self._tool:
            return
        self._tool.scatter_clear()
        self._canvas_update()

    def _on_scatter_changed(self, preview_count: int) -> None:
        """Called by DrawTool when the preview stamp set changes.  Keeps
        the Apply button in sync with whether any preview exists."""
        if not hasattr(self, "_sc_apply_btn"):
            return
        self._sc_apply_btn.setEnabled(preview_count > 0)

    def _canvas_update(self) -> None:
        """Trigger a canvas repaint so the Scatter overlay reflects the
        latest region / preview state."""
        try:
            self.dock.window()._canvas.update()
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Presets (Draw layer — per-channel + layer-level)
    # -------------------------------------------------------------------------

    def _dp_refresh_combo(self) -> None:
        """Populate the preset combo from disk."""
        if not hasattr(self, "_dp_combo"):
            return
        self._dp_combo.blockSignals(True)
        current = self._dp_combo.currentText()
        self._dp_combo.clear()
        for name in list_draw_presets():
            self._dp_combo.addItem(name)
        idx = self._dp_combo.findText(current) if current else -1
        if idx >= 0:
            self._dp_combo.setCurrentIndex(idx)
        self._dp_combo.blockSignals(False)
        self._dp_sync_sidebar()

    def _dp_on_selected(self, name: str) -> None:
        """Update preview when combo selection changes."""
        self._dp_update_preview()
        if self._dp_preset_sidebar:
            self._dp_preset_sidebar.set_selected(name or None)

    def _dp_update_preview(self) -> None:
        """Render the small preview strip for the currently-selected preset."""
        if not hasattr(self, "_dp_preview"):
            return
        name = self._dp_combo.currentText() if hasattr(self, "_dp_combo") else ""
        if not name:
            self._dp_preview.clear()
            self._dp_preview.setText("(no preset selected)")
            return
        try:
            preset = load_draw_preset(name)
            pw = max(120, self._dp_preview.width() - 4)
            ph = max(24, self._dp_preview.height() - 4)
            pm = render_draw_preview(preset, pw, ph)
            self._dp_preview.setPixmap(pm)
        except Exception:
            self._dp_preview.clear()
            self._dp_preview.setText("(error)")

    def _dp_on_load(self) -> None:
        """Apply the selected preset to the active channel + layer."""
        name = self._dp_combo.currentText() if hasattr(self, "_dp_combo") else ""
        if not name:
            return
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if ch is None or layer is None:
            QMessageBox.information(
                self.dock.window(),
                "Draw Preset",
                "Select or create a channel before loading a preset — the "
                "preset's settings are applied to the active channel.",
            )
            return
        try:
            preset = load_draw_preset(name)
        except FileNotFoundError:
            QMessageBox.warning(
                self.dock.window(),
                "Draw Preset",
                f"Preset '{name}' not found.",
            )
            return
        self._dp_apply_preset(preset, ch, layer)
        if self._dp_preset_sidebar:
            self._dp_preset_sidebar.set_selected(name)
        self._dp_update_preview()

    def _dp_apply_preset(
        self, preset: DrawPreset, ch, layer,
    ) -> None:
        """Push preset values into the channel + layer, then resync the UI."""
        # Channel fields (undoable via DrawEditChannelCommand)
        ch_changes = {
            "color": preset.color,
            "texture_id": preset.texture_id or "",
            "texture_zoom": float(preset.texture_zoom),
            "texture_rotation": float(preset.texture_rotation),
            "opacity": float(preset.opacity),
            "edge_enabled": bool(preset.edge_enabled),
            "edge_paint_mode": preset.edge_paint_mode,
            "edge_color": preset.edge_color,
            "edge_distance": float(preset.edge_distance),
            "edge_noise": float(preset.edge_noise),
            "edge_texture_id": preset.edge_texture_id or "",
            "edge_texture_zoom": float(preset.edge_texture_zoom),
            "edge_texture_rotation": float(preset.edge_texture_rotation),
            "brush_id": preset.brush_id,
            "brush_size": float(preset.brush_size),
            "brush_hardness": float(preset.brush_hardness),
            "brush_flow": float(preset.brush_flow),
            "random_brush_size": bool(preset.random_brush_size),
            "random_brush_min": float(preset.random_brush_min),
            "random_brush_max": float(preset.random_brush_max),
            "random_brush_rotation": bool(
                getattr(preset, "random_brush_rotation", False),
            ),
            "random_brush_shape": bool(preset.random_brush_shape),
            "random_brush_shape_points": int(preset.random_brush_shape_points),
            "random_brush_shape_squareness": float(preset.random_brush_shape_squareness),
            "random_brush_shape_aspect": float(preset.random_brush_shape_aspect),
            "random_brush_shape_depth": float(preset.random_brush_shape_depth),
            "random_brush_shape_erode": float(preset.random_brush_shape_erode),
            "fill_expand_px": int(preset.fill_expand_px),
        }
        if self._tool and self._tool._command_stack:
            cmd = DrawEditChannelCommand(layer, ch, **ch_changes)
            self._tool._command_stack.execute(cmd)
        else:
            for k, v in ch_changes.items():
                setattr(ch, k, v)

        # Layer-level effects (undoable via EditDrawLayerEffectsCommand)
        layer_changes = {
            "outline_enabled": bool(preset.outline_enabled),
            "outline_paint_mode": preset.outline_paint_mode,
            "outline_color": preset.outline_color,
            "outline_texture_id": preset.outline_texture_id or "",
            "outline_texture_zoom": float(preset.outline_texture_zoom),
            "outline_texture_rotation": float(preset.outline_texture_rotation),
            "outline_width": float(preset.outline_width),
            "outline_opacity": float(preset.outline_opacity),
            "outline_above_effects": bool(preset.outline_above_effects),
            "shadow_enabled": bool(preset.shadow_enabled),
            "shadow_type": preset.shadow_type,
            "shadow_color": preset.shadow_color,
            "shadow_opacity": float(preset.shadow_opacity),
            "shadow_angle": float(preset.shadow_angle),
            "shadow_distance": float(preset.shadow_distance),
            "shadow_spread": float(preset.shadow_spread),
            "shadow_size": float(preset.shadow_size),
            "bevel_enabled": bool(preset.bevel_enabled),
            "bevel_type": preset.bevel_type,
            "bevel_angle": float(preset.bevel_angle),
            "bevel_size": float(preset.bevel_size),
            "bevel_depth": float(preset.bevel_depth),
            "bevel_highlight_color": preset.bevel_highlight_color,
            "bevel_highlight_opacity": float(preset.bevel_highlight_opacity),
            "bevel_shadow_color": preset.bevel_shadow_color,
            "bevel_shadow_opacity": float(preset.bevel_shadow_opacity),
            "structure_enabled": bool(preset.structure_enabled),
            "structure_pattern_id": preset.structure_pattern_id,
            "structure_scale": float(preset.structure_scale),
            "structure_depth": float(preset.structure_depth),
            "structure_invert": bool(preset.structure_invert),
        }
        if self._tool and self._tool._command_stack:
            lcmd = EditDrawLayerEffectsCommand(layer, **layer_changes)
            self._tool._command_stack.execute(lcmd)
        else:
            for k, v in layer_changes.items():
                setattr(layer, k, v)

        # Resync UI widgets from the mutated channel/layer state.
        # IMPORTANT: brush sliders (size / hardness / flow / random size /
        # random shape family / fill-expand) are bound to ``self._tool``,
        # not the channel directly — the channel is the *persistence* for
        # those values.  _restore_brush_from_channel() pushes the just-
        # loaded channel values back into the tool AND re-populates every
        # brush widget, so the user sees the preset's brush immediately
        # and subsequent strokes use it.
        try:
            self._restore_brush_from_channel(ch)
        except Exception:
            pass
        try:
            self._update_channel_content()
        except Exception:
            pass
        # Full layer-effect widget sync (shadow type/bevel type/outline
        # paint-mode buttons + bevel/structure numeric sliders + outline
        # texture widgets + outline-above-effects checkbox — the partial
        # `_sync_layer_effect_widgets` left several of those stale).
        try:
            self.sync_effects_from_layer()
        except Exception:
            pass
        # Also refresh the outline-above-effects checkbox (not in
        # sync_effects_from_layer).
        try:
            layer = self._get_draw_layer()
            if layer is not None and hasattr(self, "_dr_outline_above_cb"):
                self._dr_outline_above_cb.blockSignals(True)
                self._dr_outline_above_cb.setChecked(
                    bool(getattr(layer, "outline_above_effects", False)),
                )
                self._dr_outline_above_cb.blockSignals(False)
        except Exception:
            pass

    def _dp_on_save(self) -> None:
        """Snapshot active channel + layer as a new / updated preset."""
        ch = self._get_active_channel()
        layer = self._get_draw_layer()
        if ch is None or layer is None:
            QMessageBox.information(
                self.dock.window(),
                "Draw Preset",
                "Select or create a channel before saving a preset.",
            )
            return
        # Make sure the channel holds the up-to-the-second brush state
        # before we snapshot — brush sliders live on ``self._tool`` and
        # are only flushed to the channel via _persist_brush_to_channel.
        try:
            self._persist_brush_to_channel()
        except Exception:
            pass
        default_name = self._dp_combo.currentText() or "New Preset"
        name, ok = QInputDialog.getText(
            self.dock.window(),
            "Save Draw Preset",
            "Preset name:",
            text=default_name,
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        if is_builtin_draw_preset(name):
            QMessageBox.warning(
                self.dock.window(),
                "Draw Preset",
                f"'{name}' is a built-in preset name.  Choose a different name.",
            )
            return
        # Overwrite-confirm when a user preset with the same name exists —
        # same title / text / button layout as every other preset-save
        # dialog in the app (Path / Freeform / Hexside / Border / Text).
        if name in list_draw_presets():
            reply = QMessageBox.question(
                self.dock, "Overwrite Preset",
                f"Preset '{name}' already exists. Overwrite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        preset = self._dp_build_from_state(name, ch, layer)
        try:
            save_draw_preset(preset)
        except Exception as e:
            QMessageBox.critical(
                self.dock.window(),
                "Draw Preset",
                f"Failed to save preset: {e}",
            )
            return
        self._dp_refresh_combo()
        idx = self._dp_combo.findText(name)
        if idx >= 0:
            self._dp_combo.setCurrentIndex(idx)
        self._dp_update_preview()

    def _dp_on_delete(self) -> None:
        """Delete the selected preset (user presets only; built-ins protected)."""
        name = self._dp_combo.currentText() if hasattr(self, "_dp_combo") else ""
        if not name:
            return
        if is_builtin_draw_preset(name):
            QMessageBox.information(
                self.dock.window(),
                "Draw Preset",
                f"'{name}' is a built-in preset and cannot be deleted.",
            )
            return
        confirm = QMessageBox.question(
            self.dock.window(),
            "Delete Draw Preset",
            f"Delete preset '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_draw_preset(name)
        except Exception as e:
            QMessageBox.critical(
                self.dock.window(),
                "Draw Preset",
                f"Failed to delete preset: {e}",
            )
            return
        self._dp_refresh_combo()
        self._dp_update_preview()

    def _dp_build_from_state(self, name: str, ch, layer) -> DrawPreset:
        """Capture current channel + layer tool options into a DrawPreset."""
        return DrawPreset(
            name=name,
            color=getattr(ch, "color", "#000000"),
            texture_id=getattr(ch, "texture_id", "") or "",
            texture_zoom=float(getattr(ch, "texture_zoom", 1.0)),
            texture_rotation=float(getattr(ch, "texture_rotation", 0.0)),
            opacity=float(getattr(ch, "opacity", 1.0)),
            edge_enabled=bool(getattr(ch, "edge_enabled", False)),
            edge_paint_mode=getattr(ch, "edge_paint_mode", "color"),
            edge_color=getattr(ch, "edge_color", "#aaccee"),
            edge_distance=float(getattr(ch, "edge_distance", 20.0)),
            edge_noise=float(getattr(ch, "edge_noise", 0.3)),
            edge_texture_id=getattr(ch, "edge_texture_id", "") or "",
            edge_texture_zoom=float(getattr(ch, "edge_texture_zoom", 1.0)),
            edge_texture_rotation=float(getattr(ch, "edge_texture_rotation", 0.0)),
            brush_id=getattr(ch, "brush_id", "round_hard"),
            brush_size=float(getattr(ch, "brush_size", 20.0)),
            brush_hardness=float(getattr(ch, "brush_hardness", 1.0)),
            brush_flow=float(getattr(ch, "brush_flow", 1.0)),
            random_brush_size=bool(getattr(ch, "random_brush_size", False)),
            random_brush_min=float(getattr(ch, "random_brush_min", 1.0)),
            random_brush_max=float(getattr(ch, "random_brush_max", 50.0)),
            random_brush_rotation=bool(
                getattr(ch, "random_brush_rotation", False),
            ),
            random_brush_shape=bool(getattr(ch, "random_brush_shape", False)),
            random_brush_shape_points=int(getattr(ch, "random_brush_shape_points", 5)),
            random_brush_shape_squareness=float(
                getattr(ch, "random_brush_shape_squareness", 0.0),
            ),
            random_brush_shape_aspect=float(
                getattr(ch, "random_brush_shape_aspect", 0.0),
            ),
            random_brush_shape_depth=float(
                getattr(ch, "random_brush_shape_depth", 0.35),
            ),
            random_brush_shape_erode=float(
                getattr(ch, "random_brush_shape_erode", 0.0),
            ),
            fill_expand_px=int(getattr(ch, "fill_expand_px", 2)),
            outline_enabled=bool(getattr(layer, "outline_enabled", False)),
            outline_paint_mode=getattr(layer, "outline_paint_mode", "color"),
            outline_color=getattr(layer, "outline_color", "#000000"),
            outline_texture_id=getattr(layer, "outline_texture_id", "") or "",
            outline_texture_zoom=float(getattr(layer, "outline_texture_zoom", 1.0)),
            outline_texture_rotation=float(getattr(layer, "outline_texture_rotation", 0.0)),
            outline_width=float(getattr(layer, "outline_width", 2.0)),
            outline_opacity=float(getattr(layer, "outline_opacity", 1.0)),
            outline_above_effects=bool(getattr(layer, "outline_above_effects", False)),
            shadow_enabled=bool(getattr(layer, "shadow_enabled", False)),
            shadow_type=getattr(layer, "shadow_type", "outer"),
            shadow_color=getattr(layer, "shadow_color", "#000000"),
            shadow_opacity=float(getattr(layer, "shadow_opacity", 0.5)),
            shadow_angle=float(getattr(layer, "shadow_angle", 120.0)),
            shadow_distance=float(getattr(layer, "shadow_distance", 5.0)),
            shadow_spread=float(getattr(layer, "shadow_spread", 0.0)),
            shadow_size=float(getattr(layer, "shadow_size", 5.0)),
            bevel_enabled=bool(getattr(layer, "bevel_enabled", False)),
            bevel_type=getattr(layer, "bevel_type", "inner"),
            bevel_angle=float(getattr(layer, "bevel_angle", 120.0)),
            bevel_size=float(getattr(layer, "bevel_size", 3.0)),
            bevel_depth=float(getattr(layer, "bevel_depth", 0.5)),
            bevel_highlight_color=getattr(layer, "bevel_highlight_color", "#ffffff"),
            bevel_highlight_opacity=float(getattr(layer, "bevel_highlight_opacity", 0.75)),
            bevel_shadow_color=getattr(layer, "bevel_shadow_color", "#000000"),
            bevel_shadow_opacity=float(getattr(layer, "bevel_shadow_opacity", 0.75)),
            structure_enabled=bool(getattr(layer, "structure_enabled", False)),
            structure_pattern_id=getattr(layer, "structure_pattern_id", None),
            structure_scale=float(getattr(layer, "structure_scale", 1.0)),
            structure_depth=float(getattr(layer, "structure_depth", 50.0)),
            structure_invert=bool(getattr(layer, "structure_invert", False)),
        )

    def _dp_on_toggle_sidebar(self, checked: bool) -> None:
        """Expand / collapse the draw-preset sidebar."""
        if checked:
            if not self._dp_preset_sidebar:
                self._dp_preset_sidebar = DrawPresetSidebar(self.dock.window())
                self._dp_preset_sidebar.preset_clicked.connect(
                    self._dp_on_sidebar_preset_clicked,
                )
                self._dp_preset_sidebar.closed.connect(
                    self._dp_on_preset_sidebar_closed,
                )
                self.dock.window().addDockWidget(
                    Qt.DockWidgetArea.RightDockWidgetArea,
                    self._dp_preset_sidebar,
                )
                self.dock.window().splitDockWidget(
                    self.dock, self._dp_preset_sidebar, Qt.Orientation.Horizontal,
                )
            self._dp_preset_sidebar.show()
            self._dp_sync_sidebar()
        else:
            if self._dp_preset_sidebar:
                self._dp_preset_sidebar.hide()

    def _dp_sync_sidebar(self) -> None:
        if not self._dp_preset_sidebar or not self._dp_preset_sidebar.isVisible():
            return
        names = list_draw_presets()
        selected = self._dp_combo.currentText() or None
        self._dp_preset_sidebar.set_presets(names, selected)

    def _dp_on_sidebar_preset_clicked(self, name: str) -> None:
        idx = self._dp_combo.findText(name)
        if idx >= 0:
            self._dp_combo.setCurrentIndex(idx)
        self._dp_on_load()
        if self._dp_preset_sidebar:
            self._dp_preset_sidebar.set_selected(name)

    def _dp_on_preset_sidebar_closed(self) -> None:
        try:
            if hasattr(self, "_dp_expand_btn"):
                self._dp_expand_btn.setChecked(False)
        except RuntimeError:
            pass

    def _sync_layer_effect_widgets(self) -> None:
        """Push the owning layer's effect state into the outline / shadow /
        bevel / structure widget tree.  Called after a preset load so the
        UI reflects the newly-applied layer-level settings.  Falls back to
        no-op when the widgets haven't been built yet."""
        layer = self._get_draw_layer()
        if layer is None:
            return
        # Outline
        if hasattr(self, "_outline_cb"):
            self._outline_cb.blockSignals(True)
            self._outline_cb.setChecked(bool(layer.outline_enabled))
            self._outline_cb.blockSignals(False)
        if hasattr(self, "_outline_container"):
            self._outline_container.setEnabled(bool(layer.outline_enabled))
        if hasattr(self, "_outline_width_slider"):
            self._outline_width_slider.blockSignals(True)
            self._outline_width_slider.setValue(int(round(layer.outline_width * 2)))
            self._outline_width_slider.blockSignals(False)
        if hasattr(self, "_outline_width_spin"):
            self._outline_width_spin.blockSignals(True)
            self._outline_width_spin.setValue(float(layer.outline_width))
            self._outline_width_spin.blockSignals(False)
        if hasattr(self, "_outline_opacity_slider"):
            op_pct = int(round(layer.outline_opacity * 100))
            self._outline_opacity_slider.blockSignals(True)
            self._outline_opacity_slider.setValue(op_pct)
            self._outline_opacity_slider.blockSignals(False)
            if hasattr(self, "_outline_opacity_spin"):
                self._outline_opacity_spin.blockSignals(True)
                self._outline_opacity_spin.setValue(op_pct)
                self._outline_opacity_spin.blockSignals(False)
        if hasattr(self, "_outline_color_btn"):
            try:
                update_color_btn(self._outline_color_btn, QColor(layer.outline_color))
            except Exception:
                pass
        # Shadow
        if hasattr(self, "_shadow_cb"):
            self._shadow_cb.blockSignals(True)
            self._shadow_cb.setChecked(bool(layer.shadow_enabled))
            self._shadow_cb.blockSignals(False)
        if hasattr(self, "_shadow_container"):
            self._shadow_container.setEnabled(bool(layer.shadow_enabled))
        if hasattr(self, "_shadow_color_btn"):
            try:
                update_color_btn(self._shadow_color_btn, QColor(layer.shadow_color))
            except Exception:
                pass
        for slider_name, spin_name, value in (
            ("_shadow_opacity_slider", "_shadow_opacity_spin",
             int(round(layer.shadow_opacity * 100))),
            ("_shadow_angle_slider", "_shadow_angle_spin", int(layer.shadow_angle)),
            ("_shadow_dist_slider", "_shadow_dist_spin", int(layer.shadow_distance)),
            ("_shadow_spread_slider", "_shadow_spread_spin", int(layer.shadow_spread)),
            ("_shadow_size_slider", "_shadow_size_spin", int(layer.shadow_size)),
        ):
            sld = getattr(self, slider_name, None)
            spn = getattr(self, spin_name, None)
            if sld is not None:
                sld.blockSignals(True); sld.setValue(value); sld.blockSignals(False)
            if spn is not None:
                spn.blockSignals(True); spn.setValue(value); spn.blockSignals(False)
        # Bevel
        if hasattr(self, "_bevel_cb"):
            self._bevel_cb.blockSignals(True)
            self._bevel_cb.setChecked(bool(layer.bevel_enabled))
            self._bevel_cb.blockSignals(False)
        if hasattr(self, "_bevel_container"):
            self._bevel_container.setEnabled(bool(layer.bevel_enabled))
        if hasattr(self, "_bevel_hl_color_btn"):
            try:
                update_color_btn(self._bevel_hl_color_btn, QColor(layer.bevel_highlight_color))
            except Exception:
                pass
        if hasattr(self, "_bevel_sh_color_btn"):
            try:
                update_color_btn(self._bevel_sh_color_btn, QColor(layer.bevel_shadow_color))
            except Exception:
                pass
        if hasattr(self, "_bevel_hl_opacity_spin"):
            self._bevel_hl_opacity_spin.blockSignals(True)
            self._bevel_hl_opacity_spin.setValue(int(round(layer.bevel_highlight_opacity * 100)))
            self._bevel_hl_opacity_spin.blockSignals(False)
        if hasattr(self, "_bevel_sh_opacity_spin"):
            self._bevel_sh_opacity_spin.blockSignals(True)
            self._bevel_sh_opacity_spin.setValue(int(round(layer.bevel_shadow_opacity * 100)))
            self._bevel_sh_opacity_spin.blockSignals(False)
        # Structure
        if hasattr(self, "_struct_cb"):
            self._struct_cb.blockSignals(True)
            self._struct_cb.setChecked(bool(layer.structure_enabled))
            self._struct_cb.blockSignals(False)
        if hasattr(self, "_struct_container"):
            self._struct_container.setEnabled(bool(layer.structure_enabled))
