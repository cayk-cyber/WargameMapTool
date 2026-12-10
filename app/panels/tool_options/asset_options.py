"""Asset tool options builder."""

from __future__ import annotations

import os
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
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.panels.tool_options.helpers import update_color_btn

from app.io.asset_library import (
    AssetCatalog,
    LibraryAsset,
    load_catalog,
)
from app.panels.asset_manager_dialog import AssetManagerDialog
from app.panels.tool_options.sidebar_widgets import AssetBrowserSidebar
from app.tools.asset_tool import AssetTool
from app.io.text_preset_manager import list_text_presets, load_text_preset
from app.models.text_object import TextObject
from app.layers.text_layer import TextLayer
from app.commands.text_commands import PlaceTextCommand

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class AssetOptions:
    """Builds and manages the asset tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._asset_tool: AssetTool | None = None
        self._sidebar: AssetBrowserSidebar | None = None

    def create(self, tool: AssetTool) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        self._asset_tool = tool
        tool.on_selection_changed = self._on_selection_changed
        tool._on_erase_size_changed = self._sync_erase_size
        self._asset_catalog: AssetCatalog = load_catalog()
        self._asset_thumb_cache: dict[str, QPixmap] = {}
        self._asset_browser_buttons: dict[str, QPushButton] = {}
        self._selected_browser_asset: LibraryAsset | None = None

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QVBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)
        mode_gl.setSpacing(4)

        place_btn = QPushButton("Place")
        place_btn.setCheckable(True)
        place_btn.setChecked(True)
        place_btn.setToolTip("Place new assets on the canvas")
        select_btn = QPushButton("Select")
        select_btn.setCheckable(True)
        select_btn.setToolTip("Select and transform placed assets")
        erase_btn = QPushButton("Erase")
        erase_btn.setCheckable(True)
        erase_btn.setToolTip("Erase assets with a soft brush mask")
        scatter_btn = QPushButton("Scatter")
        scatter_btn.setCheckable(True)
        scatter_btn.setToolTip(
            "Scatter many assets at once over a lasso region or hex "
            "selection — single undoable batch.  Honours Scale, Rotation, "
            "Random Size, Random Rotation and Randomize + Abundance."
        )
        hex_btn = QPushButton("Hex")
        hex_btn.setCheckable(True)
        hex_btn.setToolTip(
            "Click-select hexes and drop N assets per hex — one undoable "
            "batch.  Uses the full Place group PLUS the Hex Placement "
            "group (count per hex, count variance, per-asset sizes)."
        )

        self._asset_mode_group = QButtonGroup(widget)
        self._asset_mode_group.setExclusive(True)
        self._asset_mode_group.addButton(place_btn, 0)
        self._asset_mode_group.addButton(select_btn, 1)
        self._asset_mode_group.addButton(erase_btn, 2)
        self._asset_mode_group.addButton(scatter_btn, 3)
        self._asset_mode_group.addButton(hex_btn, 4)
        self._asset_mode_group.idToggled.connect(self._on_asset_mode_changed)

        # Max 2 per row: Place / Scatter — Hex / Select — Erase.
        mode_grid = QGridLayout()
        mode_grid.setSpacing(4)
        mode_grid.addWidget(place_btn, 0, 0)
        mode_grid.addWidget(scatter_btn, 0, 1)
        mode_grid.addWidget(hex_btn, 1, 0)
        mode_grid.addWidget(select_btn, 1, 1)
        mode_grid.addWidget(erase_btn, 2, 0)
        mode_gl.addLayout(mode_grid)

        # Draw over grid: per-object flag (default for new placements or toggle for selected)
        self._over_grid_cb = QCheckBox("Draw over Grid")
        self._over_grid_cb.setChecked(tool.draw_over_grid)
        self._over_grid_cb.setToolTip(
            "When enabled, the asset is drawn above the hex grid, coordinates "
            "and center dots. Other layers stacked above the asset layer still "
            "cover the asset."
        )
        self._over_grid_cb.toggled.connect(self._on_over_grid_changed)
        mode_gl.addWidget(self._over_grid_cb)

        # Erase size + hardness controls now live in the standalone
        # "Eraser" group box further down (built in the Eraser group
        # section below), unified across Image / Asset / Draw layers.

        layout.addWidget(mode_group)

        # ===== Browser group =====
        self._browser_group = browser_group = QGroupBox("Assets")
        browser_gl = QVBoxLayout(browser_group)
        browser_gl.setContentsMargins(6, 4, 6, 4)
        browser_gl.setSpacing(4)

        game_layout = QHBoxLayout()
        game_layout.addWidget(QLabel("Game:"))
        self._asset_game_combo = QComboBox()
        self._asset_game_combo.setMinimumWidth(80)
        self._asset_game_combo.setToolTip("Filter assets by game pack")
        self._asset_game_combo.currentTextChanged.connect(self._on_asset_game_changed)
        game_layout.addWidget(self._asset_game_combo, stretch=1)
        browser_gl.addLayout(game_layout)

        cat_layout = QHBoxLayout()
        cat_layout.addWidget(QLabel("Category:"))
        self._asset_category_combo = QComboBox()
        self._asset_category_combo.setMinimumWidth(80)
        self._asset_category_combo.setToolTip("Filter assets by category")
        self._asset_category_combo.currentTextChanged.connect(self._on_asset_filter_changed)
        cat_layout.addWidget(self._asset_category_combo, stretch=1)
        browser_gl.addLayout(cat_layout)

        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("Search:"))
        self._asset_search_edit = QLineEdit()
        self._asset_search_edit.setPlaceholderText("Filter by name...")
        self._asset_search_edit.setToolTip("Filter assets by display name")
        self._asset_search_edit.textChanged.connect(self._on_asset_filter_changed)
        search_layout.addWidget(self._asset_search_edit, stretch=1)
        browser_gl.addLayout(search_layout)

        self._asset_scroll = QScrollArea()
        self._asset_scroll.setWidgetResizable(True)
        self._asset_scroll.setMinimumHeight(180)
        self._asset_scroll.setMaximumHeight(180)
        self._asset_grid_container = QWidget()
        self._asset_grid_layout = QGridLayout(self._asset_grid_container)
        self._asset_grid_layout.setSpacing(4)
        self._asset_grid_layout.setContentsMargins(2, 2, 2, 2)
        self._asset_scroll.setWidget(self._asset_grid_container)
        browser_gl.addWidget(self._asset_scroll)

        self._asset_show_only_on_map_cb = QCheckBox("Show only Assets on map")
        self._asset_show_only_on_map_cb.setToolTip(
            "Restrict the asset picker to assets that are already placed"
            " on the current map — useful for quickly re-selecting one"
            " of the assets you're actively using"
        )
        self._asset_show_only_on_map_cb.toggled.connect(
            self._on_asset_filter_changed,
        )
        browser_gl.addWidget(self._asset_show_only_on_map_cb)

        btn_layout = QHBoxLayout()
        manager_btn = QPushButton("Manager...")
        manager_btn.setToolTip("Open the Asset Manager to add or remove assets")
        manager_btn.clicked.connect(self._on_open_asset_manager)
        btn_layout.addWidget(manager_btn)
        self._maximize_btn = QPushButton("Expand")
        self._maximize_btn.setCheckable(True)
        self._maximize_btn.setToolTip("Show assets in an expanded sidebar panel")
        self._maximize_btn.clicked.connect(self._on_toggle_sidebar)
        btn_layout.addWidget(self._maximize_btn)
        browser_gl.addLayout(btn_layout)

        layout.addWidget(browser_group)

        # ===== Placement group =====
        self._placement_group = placement_group = QGroupBox("Placement")
        placement_gl = QVBoxLayout(placement_group)
        placement_gl.setContentsMargins(6, 4, 6, 4)
        placement_gl.setSpacing(4)

        # Randomize assets (top of group)
        randomize_layout = QHBoxLayout()
        self._randomize_cb = QCheckBox("Randomize")
        self._randomize_cb.setChecked(False)
        self._randomize_cb.setToolTip("Pick randomly from a pool of selected assets on each placement")
        self._randomize_cb.toggled.connect(self._on_randomize_toggled)
        randomize_layout.addWidget(self._randomize_cb)
        self._pool_label = QLabel("(0 assets)")
        self._pool_label.setEnabled(False)
        randomize_layout.addWidget(self._pool_label)
        randomize_layout.addStretch()
        self._abundance_btn = QPushButton("Abundance…")
        self._abundance_btn.setToolTip(
            "Edit per-asset probability weights for the Randomize pool. "
            "A slider per selected asset controls how often it is picked "
            "relative to the others."
        )
        self._abundance_btn.setEnabled(False)
        self._abundance_btn.clicked.connect(self._on_abundance_clicked)
        randomize_layout.addWidget(self._abundance_btn)
        placement_gl.addLayout(randomize_layout)

        self._random_pool_ids: set[str] = set()
        # Snapshot of the user's EXPLICIT Randomize-checkbox state before
        # Hex-mode force-enables randomize.  Restored when leaving Hex,
        # so multi-select in Place / Scatter remains gated behind the
        # Randomize checkbox (user requirement).
        self._pre_hex_randomize: bool | None = None

        self._placement_sep1 = QFrame()
        self._placement_sep1.setFrameShape(QFrame.Shape.HLine)
        self._placement_sep1.setFrameShadow(QFrame.Shadow.Sunken)
        placement_gl.addWidget(self._placement_sep1)

        # Rasterize controls
        self._rasterize_cb = QCheckBox("Rasterize")
        self._rasterize_cb.setChecked(tool.rasterize)
        self._rasterize_cb.setToolTip("Snap asset to the hex edge or corner grid on placement")
        placement_gl.addWidget(self._rasterize_cb)

        # Rasterize sub-controls (visible only when rasterize is checked)
        self._rasterize_details = QWidget()
        rasterize_details_gl = QVBoxLayout(self._rasterize_details)
        rasterize_details_gl.setContentsMargins(0, 0, 0, 0)

        rasterize_mode_layout = QHBoxLayout()
        rasterize_mode_layout.setSpacing(4)
        rasterize_mode_layout.addWidget(QLabel("Mode:"))
        self._rasterize_edge_btn = QPushButton("Edge")
        self._rasterize_edge_btn.setCheckable(True)
        self._rasterize_edge_btn.setChecked(tool.rasterize_mode == "edge")
        self._rasterize_edge_btn.setToolTip("Snap assets to hex edge midpoints")
        self._rasterize_corner_btn = QPushButton("Corner")
        self._rasterize_corner_btn.setCheckable(True)
        self._rasterize_corner_btn.setChecked(tool.rasterize_mode == "corner")
        self._rasterize_corner_btn.setToolTip("Snap assets to hex corner vertices")
        self._rasterize_mode_group = QButtonGroup(widget)
        self._rasterize_mode_group.setExclusive(True)
        self._rasterize_mode_group.addButton(self._rasterize_edge_btn, 0)
        self._rasterize_mode_group.addButton(self._rasterize_corner_btn, 1)
        self._rasterize_mode_group.idToggled.connect(self._on_rasterize_mode_changed)
        rasterize_mode_layout.addWidget(self._rasterize_edge_btn)
        rasterize_mode_layout.addWidget(self._rasterize_corner_btn)
        rasterize_mode_layout.addStretch()
        rasterize_details_gl.addLayout(rasterize_mode_layout)

        self._rasterize_fixed_cb = QCheckBox("Fixed")
        self._rasterize_fixed_cb.setChecked(tool.rasterize_fixed)
        self._rasterize_fixed_cb.setToolTip("Use a fixed percentage offset instead of the pointer position")
        self._rasterize_fixed_cb.toggled.connect(self._on_rasterize_fixed_toggled)
        rasterize_details_gl.addWidget(self._rasterize_fixed_cb)

        self._rasterize_pct_row = QWidget()
        rasterize_pct_vl = QVBoxLayout(self._rasterize_pct_row)
        rasterize_pct_vl.setContentsMargins(0, 0, 0, 0)
        pct_slider_row = QHBoxLayout()
        self._rasterize_pct_slider = QSlider(Qt.Orientation.Horizontal)
        self._rasterize_pct_slider.setRange(0, 100)
        self._rasterize_pct_slider.setValue(tool.rasterize_fixed_pct)
        self._rasterize_pct_slider.setToolTip("Fixed placement offset as percentage along the edge/corner (0–100%)")
        self._rasterize_pct_slider.valueChanged.connect(self._on_rasterize_pct_slider)
        pct_slider_row.addWidget(self._rasterize_pct_slider, stretch=1)
        self._rasterize_pct_spin = QSpinBox()
        self._rasterize_pct_spin.setRange(0, 100)
        self._rasterize_pct_spin.setValue(tool.rasterize_fixed_pct)
        self._rasterize_pct_spin.setSuffix("%")
        self._rasterize_pct_spin.setFixedWidth(70)
        self._rasterize_pct_spin.setToolTip("Fixed placement offset as percentage along the edge/corner (0–100%)")
        self._rasterize_pct_spin.valueChanged.connect(self._on_rasterize_pct_spin)
        pct_slider_row.addWidget(self._rasterize_pct_spin)
        rasterize_pct_vl.addLayout(pct_slider_row)
        self._rasterize_pct_row.setEnabled(tool.rasterize_fixed)
        rasterize_details_gl.addWidget(self._rasterize_pct_row)

        self._rasterize_details.setEnabled(tool.rasterize)
        placement_gl.addWidget(self._rasterize_details)

        self._placement_sep2 = QFrame()
        self._placement_sep2.setFrameShape(QFrame.Shape.HLine)
        self._placement_sep2.setFrameShadow(QFrame.Shadow.Sunken)
        placement_gl.addWidget(self._placement_sep2)

        # Snap to hex
        self._snap_cb = QCheckBox("Snap to Hex Center")
        self._snap_cb.setChecked(tool.snap_to_hex)
        self._snap_cb.setToolTip("Snap asset placement to the nearest hex center point")
        placement_gl.addWidget(self._snap_cb)

        # Radius sub-controls (visible only when snap is checked)
        self._snap_radius_details = QWidget()
        snap_radius_gl = QVBoxLayout(self._snap_radius_details)
        snap_radius_gl.setContentsMargins(0, 0, 0, 0)

        radius_slider_row = QHBoxLayout()
        radius_slider_row.addWidget(QLabel("Radius:"))
        self._asset_radius_slider = QSlider(Qt.Orientation.Horizontal)
        self._asset_radius_slider.setRange(0, 10)
        self._asset_radius_slider.setValue(tool.placement_radius)
        self._asset_radius_slider.setToolTip("Placement radius — fill additional hex rings around the clicked hex (0–10)")
        self._asset_radius_slider.valueChanged.connect(self._on_asset_radius_slider)
        radius_slider_row.addWidget(self._asset_radius_slider, stretch=1)
        self._asset_radius_spin = QSpinBox()
        self._asset_radius_spin.setRange(0, 10)
        self._asset_radius_spin.setValue(tool.placement_radius)
        self._asset_radius_spin.setFixedWidth(55)
        self._asset_radius_spin.setToolTip("Placement radius — fill additional hex rings around the clicked hex (0–10)")
        self._asset_radius_spin.valueChanged.connect(self._on_asset_radius_spin_changed)
        radius_slider_row.addWidget(self._asset_radius_spin)
        snap_radius_gl.addLayout(radius_slider_row)

        self._asset_radius_buttons: list[QPushButton] = []
        radius_btn_layout = QHBoxLayout()
        radius_btn_layout.setSpacing(2)
        for val in (0, 1, 2, 3, 5):
            btn = QPushButton(str(val))
            btn.setCheckable(True)
            btn.setFixedWidth(28)
            btn.setChecked(val == tool.placement_radius)
            btn.setToolTip(f"Set placement radius to {val}")
            btn.clicked.connect(lambda _, v=val: self._on_asset_radius_btn(v))
            radius_btn_layout.addWidget(btn)
            self._asset_radius_buttons.append(btn)
        radius_btn_layout.addStretch()
        snap_radius_gl.addLayout(radius_btn_layout)

        self._snap_radius_details.setEnabled(tool.snap_to_hex)
        placement_gl.addWidget(self._snap_radius_details)

        # Connect snap and rasterize toggles
        self._snap_cb.toggled.connect(self._on_snap_toggled)
        self._rasterize_cb.toggled.connect(self._on_rasterize_toggled)


        layout.addWidget(placement_group)

        # ===== Hex Placement group (Hex Mode only) =====
        self._hex_placement_group = QGroupBox("Hex Placement")
        _hp_gl = QVBoxLayout(self._hex_placement_group)
        _hp_gl.setContentsMargins(6, 4, 6, 4)
        _hp_gl.setSpacing(4)

        # Assets per Hex
        _hp_count_row = QHBoxLayout()
        _hp_count_row.addWidget(QLabel("Assets per Hex:"))
        self._hp_count_spin = QSpinBox()
        self._hp_count_spin.setRange(0, 50)
        self._hp_count_spin.setValue(int(tool.hex_assets_per_hex))
        self._hp_count_spin.setToolTip(
            "How many assets to drop in each selected hex.  Clamped to "
            "[0..50].  Count variance below may push this up or down "
            "per hex at placement time."
        )
        self._hp_count_spin.valueChanged.connect(self._on_hp_count_changed)
        _hp_count_row.addWidget(self._hp_count_spin, 1)
        _hp_gl.addLayout(_hp_count_row)

        # Count variance (positive-only): max +delta + per-step chances.
        _hp_delta_row = QHBoxLayout()
        _hp_delta_row.addWidget(QLabel("Max Delta:"))
        self._hp_delta_combo = QComboBox()
        for v in (0, 1, 2, 3):
            self._hp_delta_combo.addItem(str(v), v)
        # Pre-select the current tool state (fallback to 0 if out of range).
        cur_delta = int(tool.hex_count_delta)
        idx = self._hp_delta_combo.findData(max(0, min(3, cur_delta)))
        if idx >= 0:
            self._hp_delta_combo.setCurrentIndex(idx)
        self._hp_delta_combo.setToolTip(
            "Maximum ADDITION on top of 'Assets per Hex' (0..3).  "
            "Delta = 0 disables the variance; Delta = N creates N per-"
            "step chance rows below (+1, +2, …, +N).  Final per-hex "
            "extra count is picked from those slots (mutually exclusive)."
        )
        self._hp_delta_combo.currentIndexChanged.connect(
            self._on_hp_delta_changed,
        )
        _hp_delta_row.addWidget(self._hp_delta_combo, 1)
        _hp_gl.addLayout(_hp_delta_row)

        # Dynamic per-step chance container: one row per +N up to delta.
        # Rebuilt when delta changes.  Values live in tool.hex_count_step_chances.
        self._hp_step_container = QWidget()
        self._hp_step_container_layout = QVBoxLayout(self._hp_step_container)
        self._hp_step_container_layout.setContentsMargins(0, 0, 0, 0)
        self._hp_step_container_layout.setSpacing(2)
        self._hp_step_spins: list[QSpinBox] = []
        _hp_gl.addWidget(self._hp_step_container)

        self._hp_step_sum_label = QLabel("")
        self._hp_step_sum_label.setStyleSheet("color: #666; font-size: 11px;")
        _hp_gl.addWidget(self._hp_step_sum_label)
        self._rebuild_hp_step_rows()

        # Prevent Pixel Overlap — reject candidates that would collide
        # with already-placed stamps' visible pixels within the SAME hex.
        self._hp_prevent_overlap_cb = QCheckBox("Prevent Pixel Overlap")
        self._hp_prevent_overlap_cb.setChecked(
            bool(tool.hex_prevent_pixel_overlap),
        )
        self._hp_prevent_overlap_cb.setToolTip(
            "When ON, visible (non-transparent) pixels of stamps in the "
            "same hex will never touch each other.  Transparent borders "
            "may still overlap.  Occupancy resets per hex so adjacent "
            "hexes don't influence each other.  Slightly slower preview "
            "compute."
        )
        self._hp_prevent_overlap_cb.toggled.connect(
            self._on_hp_prevent_overlap_toggled,
        )
        _hp_gl.addWidget(self._hp_prevent_overlap_cb)

        # Per-Asset Sizes dialog launcher.
        self._hp_sizes_btn = QPushButton("Per-Asset Sizes…")
        self._hp_sizes_btn.setToolTip(
            "Open a dialog listing every currently-pickable asset "
            "(the active single asset, or the Randomize pool when "
            "Randomize is on) and assign each a base scale + percent "
            "variance.  When set, this overrides the Scale group's "
            "placement_scale / Random Size range for that asset."
        )
        self._hp_sizes_btn.clicked.connect(self._on_hp_sizes_dialog)
        _hp_gl.addWidget(self._hp_sizes_btn)

        self._hex_placement_group.setVisible(False)
        # Insert directly below the Mode group (which sits at position 0
        # in the outer QVBoxLayout).  Construction happens here so the
        # tool / widget references are already set up; layout order is
        # independent of construction order in Qt.
        layout.insertWidget(1, self._hex_placement_group)

        # ===== Scale group =====
        self._scale_group = scale_group = QGroupBox("Scale")
        scale_gl = QVBoxLayout(scale_group)
        scale_gl.setContentsMargins(6, 4, 6, 4)
        scale_gl.setSpacing(4)

        scale_slider_row = QHBoxLayout()
        scale_slider_row.addWidget(QLabel("Scale:"))
        self._asset_scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._asset_scale_slider.setRange(5, 500)  # 0.05-5.0 in 0.01 steps
        self._asset_scale_slider.setValue(max(5, round(tool.placement_scale * 100)))
        self._asset_scale_slider.setToolTip("Asset scale factor (0.05–5.0×)")
        self._asset_scale_slider.valueChanged.connect(self._on_asset_scale_slider)
        scale_slider_row.addWidget(self._asset_scale_slider, stretch=1)
        self._asset_scale_spin = QDoubleSpinBox()
        self._asset_scale_spin.setRange(0.05, 5.0)
        self._asset_scale_spin.setSingleStep(0.01)
        self._asset_scale_spin.setDecimals(2)
        self._asset_scale_spin.setValue(tool.placement_scale)
        self._asset_scale_spin.setSuffix("x")
        self._asset_scale_spin.setFixedWidth(65)
        self._asset_scale_spin.setToolTip("Asset scale factor (0.05–5.0×)")
        self._asset_scale_spin.valueChanged.connect(self._on_asset_scale_spin)
        scale_slider_row.addWidget(self._asset_scale_spin)
        scale_gl.addLayout(scale_slider_row)

        self._random_size_cb = QCheckBox("Random Size")
        self._random_size_cb.setChecked(tool.random_size)
        self._random_size_cb.setToolTip("Use a random scale between Min and Max for each placement")
        self._random_size_cb.toggled.connect(self._on_random_size_toggled)
        scale_gl.addWidget(self._random_size_cb)

        # Min/Max controls (visible only when random size is checked)
        self._random_size_details = QWidget()
        random_size_gl = QVBoxLayout(self._random_size_details)
        random_size_gl.setContentsMargins(0, 0, 0, 0)

        min_slider_row = QHBoxLayout()
        min_slider_row.addWidget(QLabel("Min:"))
        self._random_size_min_slider = QSlider(Qt.Orientation.Horizontal)
        self._random_size_min_slider.setRange(1, 50)  # 0.1-5.0
        self._random_size_min_slider.setValue(int(tool.random_size_min * 10))
        self._random_size_min_slider.setToolTip("Minimum random scale factor (0.1–5.0×)")
        self._random_size_min_slider.valueChanged.connect(self._on_size_min_slider)
        min_slider_row.addWidget(self._random_size_min_slider, stretch=1)
        self._random_size_min_spin = QDoubleSpinBox()
        self._random_size_min_spin.setRange(0.1, 5.0)
        self._random_size_min_spin.setSingleStep(0.1)
        self._random_size_min_spin.setValue(tool.random_size_min)
        self._random_size_min_spin.setSuffix("x")
        self._random_size_min_spin.setFixedWidth(65)
        self._random_size_min_spin.setToolTip("Minimum random scale factor (0.1–5.0×)")
        self._random_size_min_spin.valueChanged.connect(self._on_size_min_spin)
        min_slider_row.addWidget(self._random_size_min_spin)
        random_size_gl.addLayout(min_slider_row)

        max_slider_row = QHBoxLayout()
        max_slider_row.addWidget(QLabel("Max:"))
        self._random_size_max_slider = QSlider(Qt.Orientation.Horizontal)
        self._random_size_max_slider.setRange(1, 50)  # 0.1-5.0
        self._random_size_max_slider.setValue(int(tool.random_size_max * 10))
        self._random_size_max_slider.setToolTip("Maximum random scale factor (0.1–5.0×)")
        self._random_size_max_slider.valueChanged.connect(self._on_size_max_slider)
        max_slider_row.addWidget(self._random_size_max_slider, stretch=1)
        self._random_size_max_spin = QDoubleSpinBox()
        self._random_size_max_spin.setRange(0.1, 5.0)
        self._random_size_max_spin.setSingleStep(0.1)
        self._random_size_max_spin.setValue(tool.random_size_max)
        self._random_size_max_spin.setSuffix("x")
        self._random_size_max_spin.setFixedWidth(65)
        self._random_size_max_spin.setToolTip("Maximum random scale factor (0.1–5.0×)")
        self._random_size_max_spin.valueChanged.connect(self._on_size_max_spin)
        max_slider_row.addWidget(self._random_size_max_spin)
        random_size_gl.addLayout(max_slider_row)

        self._random_size_details.setEnabled(tool.random_size)
        scale_gl.addWidget(self._random_size_details)

        self._asset_scale_spin.setEnabled(not tool.random_size)

        layout.addWidget(scale_group)

        # ===== Rotation group =====
        self._rotation_group = rotation_group = QGroupBox("Rotation")
        rotation_gl = QVBoxLayout(rotation_group)
        rotation_gl.setContentsMargins(6, 4, 6, 4)
        rotation_gl.setSpacing(4)

        rot_slider_row = QHBoxLayout()
        rot_slider_row.addWidget(QLabel("Rotation:"))
        self._asset_rot_slider = QSlider(Qt.Orientation.Horizontal)
        self._asset_rot_slider.setRange(0, 359)
        self._asset_rot_slider.setValue(0)
        self._asset_rot_slider.setToolTip("Asset rotation angle (0\u2013359\u00b0)")
        self._asset_rot_slider.valueChanged.connect(self._on_asset_rot_slider)
        rot_slider_row.addWidget(self._asset_rot_slider, stretch=1)
        self._asset_rot_spin = QSpinBox()
        self._asset_rot_spin.setRange(0, 359)
        self._asset_rot_spin.setSuffix("\u00b0")
        self._asset_rot_spin.setValue(0)
        self._asset_rot_spin.setFixedWidth(70)
        self._asset_rot_spin.setWrapping(True)
        self._asset_rot_spin.setToolTip("Asset rotation angle (0\u2013359\u00b0)")
        self._asset_rot_spin.valueChanged.connect(self._on_asset_rotation_changed)
        rot_slider_row.addWidget(self._asset_rot_spin)
        rotation_gl.addLayout(rot_slider_row)

        self._random_rot_cb = QCheckBox("Random Rotation")
        self._random_rot_cb.setChecked(tool.random_rotation)
        self._random_rot_cb.setToolTip("Apply a random rotation to each placed asset")
        self._random_rot_cb.toggled.connect(self._on_random_rotation_toggled)
        rotation_gl.addWidget(self._random_rot_cb)

        # 30° step rotation buttons (two rows)
        self._rot_buttons: list[QPushButton] = []
        row1_layout = QHBoxLayout()
        row1_layout.setSpacing(2)
        for deg in (0, 30, 60, 90, 120, 150):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(36)
            btn.setChecked(deg == 0)
            btn.setToolTip(f"Set rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_rot_btn_clicked(d))
            row1_layout.addWidget(btn)
            self._rot_buttons.append(btn)
        row1_layout.addStretch()
        rotation_gl.addLayout(row1_layout)

        row2_layout = QHBoxLayout()
        row2_layout.setSpacing(2)
        for deg in (180, 210, 240, 270, 300, 330):
            btn = QPushButton(f"{deg}")
            btn.setCheckable(True)
            btn.setFixedWidth(36)
            btn.setToolTip(f"Set rotation to {deg}°")
            btn.clicked.connect(lambda _, d=deg: self._on_rot_btn_clicked(d))
            row2_layout.addWidget(btn)
            self._rot_buttons.append(btn)
        row2_layout.addStretch()
        rotation_gl.addLayout(row2_layout)

        self._set_rotation_controls_enabled(not tool.random_rotation)

        layout.addWidget(rotation_group)

        # ===== Shadow group (layer-level) =====
        self._shadow_group = shadow_group = QGroupBox("Shadow")
        shadow_gl = QVBoxLayout(shadow_group)
        shadow_gl.setContentsMargins(6, 4, 6, 4)
        shadow_gl.setSpacing(4)

        self._shadow_cb = QCheckBox("Enable Shadow")
        layer = self._get_asset_layer()
        self._shadow_cb.setChecked(layer.shadow_enabled if layer else False)
        self._shadow_cb.setToolTip("Enable a drop/inner shadow on the entire asset layer")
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
        update_color_btn(
            self._shadow_color_btn,
            QColor(layer.shadow_color if layer else "#000000"),
        )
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
        self._shadow_opacity_slider.setToolTip("Shadow opacity (0.0–1.0)")
        self._shadow_opacity_slider.valueChanged.connect(self._on_shadow_opacity_slider)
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
        self._shadow_angle_slider.setToolTip("Shadow cast angle (0–360°)")
        self._shadow_angle_slider.valueChanged.connect(self._on_shadow_angle_slider)
        sa_row.addWidget(self._shadow_angle_slider, 1)
        self._shadow_angle_spin = QSpinBox()
        self._shadow_angle_spin.setRange(0, 360)
        self._shadow_angle_spin.setSuffix("°")
        self._shadow_angle_spin.setFixedWidth(60)
        self._shadow_angle_spin.setValue(int(layer.shadow_angle if layer else 120))
        self._shadow_angle_spin.setToolTip("Shadow cast angle (0–360°)")
        self._shadow_angle_spin.valueChanged.connect(self._on_shadow_angle_spin)
        sa_row.addWidget(self._shadow_angle_spin)
        sc_layout.addLayout(sa_row)

        # Distance
        sd_row = QHBoxLayout()
        sd_row.addWidget(QLabel("Dist:"))
        self._shadow_dist_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_dist_slider.setRange(0, 50)
        self._shadow_dist_slider.setValue(int(layer.shadow_distance if layer else 5))
        self._shadow_dist_slider.setToolTip("Shadow offset distance (0–50 px)")
        self._shadow_dist_slider.valueChanged.connect(self._on_shadow_dist_slider)
        sd_row.addWidget(self._shadow_dist_slider, 1)
        self._shadow_dist_spin = QDoubleSpinBox()
        self._shadow_dist_spin.setRange(0.0, 50.0)
        self._shadow_dist_spin.setSingleStep(1.0)
        self._shadow_dist_spin.setDecimals(1)
        self._shadow_dist_spin.setFixedWidth(60)
        self._shadow_dist_spin.setValue(layer.shadow_distance if layer else 5.0)
        self._shadow_dist_spin.setToolTip("Shadow offset distance (0–50 px)")
        self._shadow_dist_spin.valueChanged.connect(self._on_shadow_dist_spin)
        sd_row.addWidget(self._shadow_dist_spin)
        sc_layout.addLayout(sd_row)

        # Spread
        ssp_row = QHBoxLayout()
        ssp_row.addWidget(QLabel("Spread:"))
        self._shadow_spread_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_spread_slider.setRange(0, 100)
        self._shadow_spread_slider.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_slider.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._shadow_spread_slider.valueChanged.connect(self._on_shadow_spread_slider)
        ssp_row.addWidget(self._shadow_spread_slider, 1)
        self._shadow_spread_spin = QSpinBox()
        self._shadow_spread_spin.setRange(0, 100)
        self._shadow_spread_spin.setSuffix("%")
        self._shadow_spread_spin.setFixedWidth(60)
        self._shadow_spread_spin.setValue(int(layer.shadow_spread if layer else 0))
        self._shadow_spread_spin.setToolTip("Shadow spread / size as percentage (0–100%)")
        self._shadow_spread_spin.valueChanged.connect(self._on_shadow_spread_spin)
        ssp_row.addWidget(self._shadow_spread_spin)
        sc_layout.addLayout(ssp_row)

        # Size
        ss_row = QHBoxLayout()
        ss_row.addWidget(QLabel("Size:"))
        self._shadow_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._shadow_size_slider.setRange(0, 50)
        self._shadow_size_slider.setValue(int(layer.shadow_size if layer else 5))
        self._shadow_size_slider.setToolTip("Shadow blur radius (0–50 px)")
        self._shadow_size_slider.valueChanged.connect(self._on_shadow_size_slider)
        ss_row.addWidget(self._shadow_size_slider, 1)
        self._shadow_size_spin = QDoubleSpinBox()
        self._shadow_size_spin.setRange(0.0, 50.0)
        self._shadow_size_spin.setSingleStep(1.0)
        self._shadow_size_spin.setDecimals(1)
        self._shadow_size_spin.setFixedWidth(60)
        self._shadow_size_spin.setValue(layer.shadow_size if layer else 5.0)
        self._shadow_size_spin.setToolTip("Shadow blur radius (0–50 px)")
        self._shadow_size_spin.valueChanged.connect(self._on_shadow_size_spin)
        ss_row.addWidget(self._shadow_size_spin)
        sc_layout.addLayout(ss_row)

        shadow_gl.addWidget(self._shadow_container)
        self._shadow_container.setEnabled(layer.shadow_enabled if layer else False)

        layout.addWidget(shadow_group)

        # ===== Eraser group =====
        # Unified across Image / Asset / Draw layers: Size, Hardness,
        # Restore Erase Mask button.
        eraser_group = QGroupBox("Eraser")
        eraser_gl = QVBoxLayout(eraser_group)
        eraser_gl.setContentsMargins(6, 4, 6, 4)
        eraser_gl.setSpacing(4)

        # Size (moved out of mode_group so all 3 layers look the same).
        erase_size_row = QHBoxLayout()
        erase_size_row.addWidget(QLabel("Size:"))
        self._erase_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_size_slider.setRange(1, 300)
        self._erase_size_slider.setValue(int(tool.erase_brush_size))
        self._erase_size_slider.setToolTip(
            "Erase brush diameter (1–300 px); Ctrl+drag on canvas to resize"
        )
        self._erase_size_slider.valueChanged.connect(self._on_erase_size_slider)
        erase_size_row.addWidget(self._erase_size_slider, stretch=1)
        self._erase_size_spin = QSpinBox()
        self._erase_size_spin.setRange(1, 300)
        self._erase_size_spin.setSuffix(" px")
        self._erase_size_spin.setValue(int(tool.erase_brush_size))
        self._erase_size_spin.setFixedWidth(70)
        self._erase_size_spin.setToolTip("Erase brush diameter (1–300 px)")
        self._erase_size_spin.valueChanged.connect(self._on_erase_size_spin)
        erase_size_row.addWidget(self._erase_size_spin)
        eraser_gl.addLayout(erase_size_row)

        # Hardness (0 = full soft falloff, 100 = sharp hard circle).
        erase_hard_row = QHBoxLayout()
        erase_hard_row.addWidget(QLabel("Hardness:"))
        self._erase_hard_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_hard_slider.setRange(0, 100)
        self._erase_hard_slider.setValue(
            int(round(float(getattr(tool, "erase_hardness", 1.0)) * 100))
        )
        self._erase_hard_slider.setToolTip(
            "Eraser hardness (0 – 100 %).  100 % = sharp circular edge.  "
            "Lower values soften the eraser via a radial fade so the "
            "boundary blends gradually into visible assets."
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

        # Restore button — clears the layer's erase mask completely,
        # bringing every previously-erased asset back to full visibility.
        restore_btn = QPushButton("Restore Erase Mask")
        restore_btn.setToolTip(
            "Remove the erase mask entirely — every previously-erased "
            "asset returns to full visibility.  Cannot be undone."
        )
        restore_btn.clicked.connect(self._on_clear_mask)
        eraser_gl.addWidget(restore_btn)

        self._eraser_group = eraser_group
        # Hide (and disable) initially — the group only appears once the user
        # switches to Erase mode via the mode selector above.
        is_erase_init = getattr(tool, "mode", "place") == "erase"
        eraser_group.setEnabled(is_erase_init)
        eraser_group.setVisible(is_erase_init)
        layout.addWidget(eraser_group)

        # ===== Auto-Text group =====
        self._auto_text_group = auto_text_group = QGroupBox("Auto-Text")
        auto_text_gl = QVBoxLayout(auto_text_group)
        auto_text_gl.setContentsMargins(6, 4, 6, 4)
        auto_text_gl.setSpacing(4)

        self._auto_text_cb = QCheckBox("Enable Auto-Text")
        self._auto_text_cb.setChecked(tool.auto_text_enabled)
        self._auto_text_cb.setToolTip("Prompt for a text label after each asset placement")
        auto_text_gl.addWidget(self._auto_text_cb)

        # Sub-panel shown only when enabled
        self._auto_text_sub = QWidget()
        at_sub_gl = QVBoxLayout(self._auto_text_sub)
        at_sub_gl.setContentsMargins(0, 2, 0, 0)
        at_sub_gl.setSpacing(4)

        at_preset_row = QHBoxLayout()
        at_preset_row.addWidget(QLabel("Preset:"))
        self._auto_text_preset_combo = QComboBox()
        self._auto_text_preset_combo.setToolTip("Select a text preset to style the auto-text labels")
        self._auto_text_preset_combo.addItem("(Default Settings)", "")
        for pname in list_text_presets():
            self._auto_text_preset_combo.addItem(pname, pname)
        at_preset_row.addWidget(self._auto_text_preset_combo, stretch=1)
        at_sub_gl.addLayout(at_preset_row)

        at_layer_row = QHBoxLayout()
        at_layer_row.addWidget(QLabel("Layer:"))
        self._auto_text_layer_combo = QComboBox()
        self._auto_text_layer_combo.setToolTip("Select the text layer to place labels in (or create a new one)")
        self._auto_text_layer_combo.addItem("(Create New)", "")
        at_layer_row.addWidget(self._auto_text_layer_combo, stretch=1)
        at_sub_gl.addLayout(at_layer_row)

        at_offset_row = QHBoxLayout()
        at_offset_row.addWidget(QLabel("Y Offset:"))
        self._auto_text_y_offset_spin = QDoubleSpinBox()
        self._auto_text_y_offset_spin.setRange(-500.0, 500.0)
        self._auto_text_y_offset_spin.setSingleStep(5.0)
        self._auto_text_y_offset_spin.setValue(-30.0)
        self._auto_text_y_offset_spin.setSuffix(" px")
        self._auto_text_y_offset_spin.setToolTip("Vertical offset of the text label relative to the asset center (−500–+500 px)")
        at_offset_row.addWidget(self._auto_text_y_offset_spin, stretch=1)
        at_sub_gl.addLayout(at_offset_row)

        # Placement mode toggle: free (cursor-follow, user clicks to
        # confirm position) vs anchored (snap directly to
        # asset_pos + Y-offset, no second click needed).
        self._auto_text_free_cb = QCheckBox("Free placement (click to confirm)")
        self._auto_text_free_cb.setChecked(
            bool(getattr(tool, "auto_text_free_placement", True)),
        )
        self._auto_text_free_cb.setToolTip(
            "ON: after the asset is placed, the text label follows the "
            "mouse cursor — click to confirm the label position. The "
            "asset preview under the cursor is hidden during this step.\n"
            "OFF: the label is placed automatically at (asset position "
            "+ Y Offset) — a single click places asset + label at once."
        )
        self._auto_text_free_cb.toggled.connect(self._on_auto_text_free_toggled)
        at_sub_gl.addWidget(self._auto_text_free_cb)

        self._auto_text_sub.setEnabled(False)
        auto_text_gl.addWidget(self._auto_text_sub)

        self._auto_text_cb.toggled.connect(self._on_auto_text_toggled)
        layout.addWidget(auto_text_group)

        # Set up Auto-Text placement callback
        tool.on_auto_text_place = self._on_auto_text_place

        # ===== Scatter group (visible only in Scatter mode) =====
        # Inserted ABOVE the Assets browser group — users requested the
        # Scatter sliders to sit right under the Mode buttons so they
        # don't have to scroll past the full Assets catalogue every time
        # they tune a scatter.  Index 1 places it between the Mode group
        # (index 0) and the Assets browser (previously index 1).
        self._build_scatter_group(tool)
        layout.insertWidget(1, self._scatter_group)
        self._scatter_group.setVisible(tool.mode == "scatter")

        # Initialize browser
        self._refresh_asset_browser()

        # Register callback for Ctrl+drag UI sync
        tool._on_placement_changed = self._sync_placement_spinners
        # Keep the Mode buttons in sync when the tool toggles mode via E / V keys.
        tool._mode_changed_cb = self._sync_mode_from_tool
        # Scatter: preview-count callback for the in-panel Apply button.
        tool._scatter_changed_cb = self._on_scatter_preview_changed

        return widget

    # ------------------------------------------------------------------
    # Scatter panel
    # ------------------------------------------------------------------

    def _build_scatter_group(self, tool) -> None:
        """Build the Scatter options group — 1:1 port of the Draw-layer
        Scatter panel so both tools present an identical UI.  Flat rows
        with inline labels (NO sub-QGroupBoxes), Count / Density as two
        toggleable containers that show/hide with the Amount button."""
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
            "Freehand-draw a line with the left mouse button; assets are "
            "distributed along it with optional perpendicular jitter"
        )
        self._sc_region_group = QButtonGroup(self._scatter_group)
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
        self._sc_amount_group = QButtonGroup(self._scatter_group)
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
        # the area-based Count / Density / Distribution rows are hidden
        # alongside, as they don't apply to a linear region.
        self._sc_path_container = QWidget()
        _sc_path_vl = QVBoxLayout(self._sc_path_container)
        _sc_path_vl.setContentsMargins(0, 0, 0, 0)
        _sc_path_vl.setSpacing(4)

        _sc_pl_row = QHBoxLayout()
        _sc_pl_row.addWidget(QLabel("Per 100 wu:"))
        self._sc_pl_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pl_slider.setRange(1, 200)  # 0.1 .. 20.0 per 100 wu
        self._sc_pl_slider.setValue(max(1, int(tool.scatter_path_density * 10)))
        self._sc_pl_slider.setToolTip(
            "Assets per 100 world-unit path length (total count scales "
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

        _sc_pw_row = QHBoxLayout()
        _sc_pw_row.addWidget(QLabel("Width:"))
        self._sc_pw_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pw_slider.setRange(0, 200)
        self._sc_pw_slider.setValue(int(tool.scatter_path_width))
        self._sc_pw_slider.setToolTip(
            "Perpendicular jitter range in world units "
            "(0 = all assets sit exactly on the centreline)"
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

        # Along-jitter (shift assets forward/backward along the centreline).
        _sc_pa_row = QHBoxLayout()
        _sc_pa_row.addWidget(QLabel("Along Jitter:"))
        self._sc_pa_slider = QSlider(Qt.Orientation.Horizontal)
        self._sc_pa_slider.setRange(0, 100)
        self._sc_pa_slider.setValue(int(tool.scatter_path_along_jitter * 100))
        self._sc_pa_slider.setToolTip(
            "Randomly shift each asset forward/backward along the "
            "centreline.  0 % = exact arc-length steps, 100 % = each "
            "asset may move up to half a slice in either direction "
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

        # Distribution slider — radial density gradient.  Wrapped in a
        # container so Path region can hide it (doesn't apply to a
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

        # Prevent Pixel Overlap — visible-alpha overlap rejection.
        self._sc_prevent_overlap_cb = QCheckBox("Prevent Pixel Overlap")
        self._sc_prevent_overlap_cb.setChecked(bool(tool.scatter_prevent_pixel_overlap))
        self._sc_prevent_overlap_cb.setToolTip(
            "When ON, scattered assets' visible (non-transparent) pixels "
            "will never touch each other.  Fully transparent outer "
            "regions are still allowed to overlap.  Each candidate "
            "position is tested against an accumulating alpha-mask "
            "occupancy buffer — slightly slower preview compute but "
            "the result is guaranteed collision-free at the pixel level."
        )
        self._sc_prevent_overlap_cb.toggled.connect(self._on_sc_prevent_overlap)
        _sc_gl.addWidget(self._sc_prevent_overlap_cb)

        # Apply + Clear buttons
        _sc_btn_row = QHBoxLayout()
        self._sc_apply_btn = QPushButton("Apply")
        self._sc_apply_btn.setToolTip(
            "Place one asset per preview dot in a single undo step. "
            "Keyboard shortcut: Enter"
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

        # Sync the sub-containers to the initial Amount mode and region.
        is_path = (tool.scatter_region_mode == "path")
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

    # ---- Scatter handlers (named + structured identically to draw_options) ----

    def _on_sc_region_changed(self, button_id: int, checked: bool) -> None:
        if not checked or self._asset_tool is None:
            return
        mode = {0: "lasso", 1: "hex", 2: "path"}.get(button_id, "lasso")
        self._asset_tool.scatter_region_mode = mode
        # Switching sub-mode discards the current region (a lasso polygon
        # can't be interpreted as a hex selection or path and vice versa).
        self._asset_tool.scatter_clear()
        is_path = (mode == "path")
        self._sc_path_container.setVisible(is_path)
        self._sc_dist_container.setVisible(not is_path)
        self._sc_count_container.setVisible(
            not is_path and self._asset_tool.scatter_count_mode == "count"
        )
        self._sc_density_container.setVisible(
            not is_path and self._asset_tool.scatter_count_mode == "density"
        )
        self._sc_amount_count_btn.setEnabled(not is_path)
        self._sc_amount_dens_btn.setEnabled(not is_path)
        self._canvas_update()

    def _on_sc_pl_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        v = float(val) / 10.0
        self._asset_tool.scatter_path_density = v
        self._sc_pl_spin.blockSignals(True)
        self._sc_pl_spin.setValue(v)
        self._sc_pl_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pl_spin(self, val: float) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_path_density = float(val)
        self._sc_pl_slider.blockSignals(True)
        self._sc_pl_slider.setValue(max(1, int(round(val * 10))))
        self._sc_pl_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pw_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_path_width = float(val)
        self._sc_pw_spin.blockSignals(True)
        self._sc_pw_spin.setValue(float(val))
        self._sc_pw_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pw_spin(self, val: float) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_path_width = float(val)
        self._sc_pw_slider.blockSignals(True)
        self._sc_pw_slider.setValue(min(200, int(round(val))))
        self._sc_pw_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_ps_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        v = float(val) / 100.0
        self._asset_tool.scatter_path_smoothness = v
        self._sc_ps_spin.blockSignals(True)
        self._sc_ps_spin.setValue(int(val))
        self._sc_ps_spin.blockSignals(False)
        if self._asset_tool._scatter_path_raw:
            self._asset_tool._finalize_scatter_path()
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_ps_spin(self, val: int) -> None:
        if self._asset_tool is None:
            return
        v = float(val) / 100.0
        self._asset_tool.scatter_path_smoothness = v
        self._sc_ps_slider.blockSignals(True)
        self._sc_ps_slider.setValue(int(val))
        self._sc_ps_slider.blockSignals(False)
        if self._asset_tool._scatter_path_raw:
            self._asset_tool._finalize_scatter_path()
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pa_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_path_along_jitter = float(val) / 100.0
        self._sc_pa_spin.blockSignals(True)
        self._sc_pa_spin.setValue(int(val))
        self._sc_pa_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_pa_spin(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_path_along_jitter = float(val) / 100.0
        self._sc_pa_slider.blockSignals(True)
        self._sc_pa_slider.setValue(int(val))
        self._sc_pa_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_amount_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or self._asset_tool is None:
            return
        mode = "count" if button_id == 0 else "density"
        self._asset_tool.scatter_count_mode = mode
        self._sc_count_container.setVisible(mode == "count")
        self._sc_density_container.setVisible(mode == "density")
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_count_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_count = int(val)
        self._sc_count_spin.blockSignals(True)
        self._sc_count_spin.setValue(int(val))
        self._sc_count_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_count_spin(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_count = int(val)
        self._sc_count_slider.blockSignals(True)
        # Slider caps at 500 but spin accepts up to 5000 for manual entry.
        self._sc_count_slider.setValue(min(500, int(val)))
        self._sc_count_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_density_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        v = float(val) / 10.0
        self._asset_tool.scatter_density = v
        self._sc_density_spin.blockSignals(True)
        self._sc_density_spin.setValue(v)
        self._sc_density_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_density_spin(self, val: float) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_density = float(val)
        self._sc_density_slider.blockSignals(True)
        self._sc_density_slider.setValue(max(1, int(val * 10)))
        self._sc_density_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_reg_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_regularity = float(val) / 100.0
        self._sc_reg_spin.blockSignals(True)
        self._sc_reg_spin.setValue(int(val))
        self._sc_reg_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_reg_spin(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_regularity = float(val) / 100.0
        self._sc_reg_slider.blockSignals(True)
        self._sc_reg_slider.setValue(int(val))
        self._sc_reg_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_dist_slider(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_distribution = float(val) / 100.0
        self._sc_dist_spin.blockSignals(True)
        self._sc_dist_spin.setValue(int(val))
        self._sc_dist_spin.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_dist_spin(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_distribution = float(val) / 100.0
        self._sc_dist_slider.blockSignals(True)
        self._sc_dist_slider.setValue(int(val))
        self._sc_dist_slider.blockSignals(False)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_prevent_overlap(self, checked: bool) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_prevent_pixel_overlap = bool(checked)
        self._asset_tool._scatter_recompute_preview()
        self._canvas_update()

    def _on_sc_apply(self) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_commit()
        self._canvas_update()

    def _on_sc_clear(self) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.scatter_clear()
        self._canvas_update()

    # ---- Hex-Placement handlers -------------------------------------

    def _on_hp_count_changed(self, val: int) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.hex_assets_per_hex = int(val)
        self._asset_tool._hex_mode_recompute_preview()
        self._canvas_update()

    def _on_hp_delta_changed(self, _idx: int) -> None:
        if self._asset_tool is None:
            return
        # Dropdown carries the integer value in its item data.
        data = self._hp_delta_combo.currentData()
        delta = max(0, int(data if data is not None else 0))
        self._asset_tool.hex_count_delta = delta
        # Resize the chance list to match the new delta: preserve existing
        # values, pad with 0 for new slots, truncate on shrink.
        cur = list(self._asset_tool.hex_count_step_chances)
        while len(cur) < delta:
            cur.append(0.0)
        cur = cur[:delta]
        self._asset_tool.hex_count_step_chances = cur
        self._rebuild_hp_step_rows()
        self._asset_tool._hex_mode_recompute_preview()
        self._canvas_update()

    def _rebuild_hp_step_rows(self) -> None:
        """Rebuild the per-step chance rows to match the current delta.
        Preserves tool-side values; also updates the sum-warning label."""
        if self._asset_tool is None:
            return
        # Clear existing rows.
        self._hp_step_spins = []
        while self._hp_step_container_layout.count() > 0:
            item = self._hp_step_container_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        delta = int(self._asset_tool.hex_count_delta)
        chances = list(self._asset_tool.hex_count_step_chances)
        while len(chances) < delta:
            chances.append(0.0)
        # Build one row per +N.
        for i in range(delta):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(QLabel(f"+{i + 1} Chance:"))
            spin = QSpinBox()
            spin.setRange(0, 100)
            spin.setSuffix(" %")
            spin.setValue(int(round(chances[i])))
            spin.setToolTip(
                f"Probability per hex that exactly +{i + 1} extra "
                "asset(s) spawn in that hex.  Mutually exclusive with "
                "the other +N slots: at most ONE slot fires per hex.  "
                "Sum of all chances should stay ≤ 100 % — excess is "
                "silently clipped (slots further down get skipped)."
            )
            spin.valueChanged.connect(
                lambda v, idx=i: self._on_hp_step_chance_changed(idx, v),
            )
            row.addWidget(spin, 1)
            self._hp_step_spins.append(spin)
            wrapper = QWidget()
            wrapper.setLayout(row)
            self._hp_step_container_layout.addWidget(wrapper)
        self._update_hp_step_sum_label()

    def _update_hp_step_sum_label(self) -> None:
        if self._asset_tool is None:
            return
        chances = list(self._asset_tool.hex_count_step_chances)
        total = int(round(sum(chances)))
        if not chances:
            self._hp_step_sum_label.setText("")
            return
        if total > 100:
            self._hp_step_sum_label.setText(
                f"Sum: {total} %  (over 100 — excess slots will be "
                "ignored)"
            )
            self._hp_step_sum_label.setStyleSheet(
                "color: #c05050; font-size: 11px;",
            )
        else:
            no_var = max(0, 100 - total)
            self._hp_step_sum_label.setText(
                f"Sum: {total} %  ({no_var} % chance of no variance)"
            )
            self._hp_step_sum_label.setStyleSheet(
                "color: #666; font-size: 11px;",
            )

    def _on_hp_step_chance_changed(self, idx: int, val: int) -> None:
        if self._asset_tool is None:
            return
        chances = list(self._asset_tool.hex_count_step_chances)
        while len(chances) <= idx:
            chances.append(0.0)
        chances[idx] = float(val)
        self._asset_tool.hex_count_step_chances = chances
        self._update_hp_step_sum_label()
        self._asset_tool._hex_mode_recompute_preview()
        self._canvas_update()

    def _on_hp_prevent_overlap_toggled(self, checked: bool) -> None:
        if self._asset_tool is None:
            return
        self._asset_tool.hex_prevent_pixel_overlap = bool(checked)
        self._asset_tool._hex_mode_recompute_preview()
        self._canvas_update()

    def _on_hp_sizes_dialog(self) -> None:
        if self._asset_tool is None:
            return
        tool = self._asset_tool
        # Build the list of assets to show: Randomize-pool entries when
        # on, otherwise the single pending asset.  Each row gets a
        # thumbnail + base-scale spin + variance-% spin.
        from app.panels.hex_asset_sizes_dialog import HexAssetSizesDialog
        paths: list[str] = []
        if tool.randomize_assets and tool._random_pool:
            # _random_pool is a list[str] of image paths.
            seen = set()
            for p in tool._random_pool:
                if p and p not in seen:
                    seen.add(p)
                    paths.append(p)
        elif tool._pending_image_path:
            paths.append(tool._pending_image_path)
        if not paths:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self.dock, "Per-Asset Sizes",
                "Pick an asset first (or enable Randomize with a non-"
                "empty pool) before configuring per-asset sizes.",
            )
            return
        dlg = HexAssetSizesDialog(
            self.dock, paths,
            dict(tool.hex_per_asset_sizes),
            default_base_scale=float(tool.placement_scale),
            existing_roles=dict(tool.hex_per_asset_roles),
        )
        if dlg.exec():
            tool.hex_per_asset_sizes = dlg.result_sizes()
            tool.hex_per_asset_roles = dlg.result_roles()
            tool._hex_mode_recompute_preview()
            self._canvas_update()

    def _on_scatter_preview_changed(self, preview_count: int) -> None:
        """Called by AssetTool when the preview stamp set changes.
        Keeps the Apply button in sync with whether any preview exists."""
        if hasattr(self, "_sc_apply_btn"):
            self._sc_apply_btn.setEnabled(preview_count > 0)

    def _canvas_update(self) -> None:
        try:
            self.dock.window()._canvas.update()
        except Exception:
            pass

    def _sync_mode_from_tool(self) -> None:
        """Sync the Mode button group when the tool switches via E / V keys."""
        if not hasattr(self, "_asset_tool") or self._asset_tool is None:
            return
        mode = self._asset_tool.mode
        btn_id = {"place": 0, "select": 1, "erase": 2, "scatter": 3}.get(mode, 0)
        self._asset_mode_group.blockSignals(True)
        btn = self._asset_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._asset_mode_group.blockSignals(False)
        self._apply_mode_visibility(mode)
        self.dock._tool_manager.notify_cursor_changed()

    def _apply_mode_visibility(self, mode: str) -> None:
        """Toggle visibility of UI groups depending on the active mode."""
        is_erase = mode == "erase"
        is_scatter = mode == "scatter"
        is_hex = mode == "hex"
        # Eraser group holds Size + Hardness + Restore button — toggled
        # visible in erase mode only.  (Size is no longer in mode_group.)
        self._eraser_group.setVisible(is_erase)
        self._eraser_group.setEnabled(is_erase)
        # Groups hidden in erase mode.  In scatter mode we keep the
        # browser + placement + scale + rotation groups visible (Scatter
        # uses the same asset selection + Scale/Rotation/Random sliders
        # as Place).  Shadow is a LAYER-LEVEL effect that applies to every
        # asset on the layer — including scattered ones — so we keep its
        # group editable in Scatter too.  Only Auto-Text (which fires a
        # modal label prompt per single click in Place) is Place-only and
        # hidden in Scatter / Hex.
        self._browser_group.setVisible(not is_erase)
        # Hex Mode replaces the Placement group's purpose entirely —
        # per-asset selection is done directly via the picker (multi-
        # select), Snap / Rasterize / Radius / Randomize-pool / Abundance
        # are all driven from the Hex Placement group + Per-Asset Sizes
        # dialog instead.
        self._placement_group.setVisible(not is_erase and not is_hex)
        self._scale_group.setVisible(not is_erase)
        # Hex Mode always uses a fully random rotation, so the Rotation
        # group would be misleading — hide it.
        self._rotation_group.setVisible(not is_erase and not is_hex)
        # Random Size is driven per-asset in the Per-Asset Sizes dialog
        # for Hex Mode — disable the global Random Size row so it can't
        # conflict with the per-asset variance.  When Hex is activated,
        # force it OFF too so the Scale group shows a consistent state
        # (tool side is updated by _on_asset_mode_changed).
        if hasattr(self, "_random_size_cb"):
            self._random_size_cb.setEnabled(not is_hex)
        if hasattr(self, "_random_size_details"):
            self._random_size_details.setEnabled(not is_hex)
        self._shadow_group.setVisible(not is_erase)
        self._auto_text_group.setVisible(
            not is_erase and not is_scatter and not is_hex,
        )
        self._eraser_group.setVisible(is_erase)
        # Scatter panel visibility.
        if hasattr(self, "_scatter_group"):
            self._scatter_group.setVisible(is_scatter)
        # Hex Placement group — Hex mode only.
        if hasattr(self, "_hex_placement_group"):
            self._hex_placement_group.setVisible(is_hex)
        # Hide Place-mode-only controls inside the Placement group when in
        # Scatter OR Hex mode — both of them deliberately ignore Rasterize,
        # Snap to Hex Center and the Radius sub-widgets (commit creates
        # AssetObjects with snap_to_hex=False and does not call the hex/
        # radius expansion), so leaving them clickable would just mislead
        # the user.  The Randomize row + Abundance button stay visible
        # because they ARE honoured by both modes.
        hide_place_only = is_scatter or is_hex or is_erase
        for w in (
            getattr(self, "_placement_sep1", None),
            getattr(self, "_rasterize_cb", None),
            getattr(self, "_rasterize_details", None),
            getattr(self, "_placement_sep2", None),
            getattr(self, "_snap_cb", None),
            getattr(self, "_snap_radius_details", None),
        ):
            if w is not None:
                w.setVisible(not hide_place_only)

    # --- Asset browser ---

    def _on_asset_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked:
            return
        # Track whether we were in Hex-mode BEFORE this change.  Hex-mode
        # force-enables randomize_assets for its always-on multi-select
        # browser; when LEAVING Hex we must restore the user's explicit
        # pre-Hex Randomize state (plus clear the pool when it was off).
        # Otherwise Place / Scatter inherit the Hex multi-select which
        # makes the Randomize checkbox feel bypassable.
        was_hex = self._asset_tool.mode == "hex"
        if button_id == 0:
            self._asset_tool.mode = "place"
            self._asset_tool._selected_asset = None
            self._asset_tool._notify_selection()
        elif button_id == 1:
            self._asset_tool.mode = "select"
        elif button_id == 2:
            self._asset_tool.mode = "erase"
            self._asset_tool._selected_asset = None
            self._asset_tool._notify_selection()
        elif button_id == 3:
            self._asset_tool.mode = "scatter"
            self._asset_tool._selected_asset = None
            self._asset_tool._notify_selection()
            # Leaving scatter in a dirty state later would leave a stale
            # overlay — but entering scatter should start fresh.
            self._asset_tool.scatter_clear()
        else:
            # Hex Mode (button_id == 4).  Reuses the same Rasterize /
            # Snap / Radius reset as Scatter because the same commit path
            # (snap_to_hex=False inside AssetObject) is used.
            self._asset_tool.mode = "hex"
            self._asset_tool._selected_asset = None
            self._asset_tool._notify_selection()
            self._asset_tool.scatter_clear()
            # Force Random Size OFF — per-asset size dialog owns scale
            # variance in Hex mode; keeping the global flag on would
            # double up the randomisation.
            if self._asset_tool.random_size:
                self._asset_tool.random_size = False
                if hasattr(self, "_random_size_cb"):
                    self._random_size_cb.blockSignals(True)
                    self._random_size_cb.setChecked(False)
                    self._random_size_cb.blockSignals(False)
            # Hex mode always uses the random pool for picking so the
            # browser can be multi-select (click toggles pool
            # membership).
            # Snapshot the user's EXPLICIT Randomize state before Hex
            # overwrites it, so we can restore it on mode-leave.
            if getattr(self, "_pre_hex_randomize", None) is None:
                self._pre_hex_randomize = bool(self._asset_tool.randomize_assets)
            if not self._asset_tool.randomize_assets:
                self._asset_tool.randomize_assets = True
                # Seed the pool from the current single selection if any.
                if (self._asset_tool._pending_image_path
                        and not self._random_pool_ids
                        and self._selected_browser_asset is not None):
                    self._random_pool_ids.add(
                        self._selected_browser_asset.id,
                    )
                    self._sync_random_pool()
            try:
                self._update_browser_selection()
            except Exception:
                pass
        # Restore pre-Hex Randomize state when LEAVING Hex mode.  Pool
        # is cleared if the user wasn't explicitly in Randomize mode
        # before Hex — this re-enforces the "Randomize checkbox is the
        # only way to multi-select in Place / Scatter" invariant.
        if was_hex and self._asset_tool.mode != "hex":
            pre_hex_rand = getattr(self, "_pre_hex_randomize", None)
            if pre_hex_rand is None:
                # Safety: no snapshot captured (e.g. app just started
                # in Hex) — default to OFF so multi-select is lost.
                pre_hex_rand = False
            self._asset_tool.randomize_assets = bool(pre_hex_rand)
            if not pre_hex_rand:
                # Collapse the Hex multi-selection down to at most ONE
                # asset so Place / Scatter respect the "Randomize OFF =
                # single select" invariant.  Keep the first pool entry
                # as the single-selected asset when possible so the user
                # does not lose the active brush entirely.
                kept_id = next(iter(self._random_pool_ids), None)
                self._random_pool_ids.clear()
                self._sync_random_pool()
                if kept_id is not None:
                    for asset in self._asset_catalog.assets:
                        if asset.id == kept_id and asset.exists():
                            self._selected_browser_asset = asset
                            self._asset_tool.set_pending_image(asset.file_path())
                            break
            # Clear snapshot so the next Hex-entry re-captures.
            self._pre_hex_randomize = None
            if hasattr(self, "_randomize_cb"):
                self._randomize_cb.blockSignals(True)
                self._randomize_cb.setChecked(bool(pre_hex_rand))
                self._randomize_cb.blockSignals(False)
            # Repaint browser borders + sidebar so the stale Hex
            # multi-select highlight disappears.
            try:
                self._update_browser_selection()
            except Exception:
                pass
            if self._sidebar and self._sidebar.isVisible():
                if pre_hex_rand:
                    self._sidebar.set_multi_selected(self._random_pool_ids)
                else:
                    self._sidebar.set_multi_selected(set())
                    if self._selected_browser_asset is not None:
                        self._sidebar.set_selected(self._selected_browser_asset.id)
        # Scatter + Hex share the Rasterize / Snap / Radius force-off
        # reset so the Place-group controls stay in a consistent state
        # across mode switches.
        if button_id in (3, 4):
            self._asset_tool.rasterize = False
            self._asset_tool.snap_to_hex = False
            self._asset_tool.placement_radius = 0
            for cb in (self._rasterize_cb, self._snap_cb):
                cb.blockSignals(True)
                cb.setChecked(False)
                cb.blockSignals(False)
            self._rasterize_details.setEnabled(False)
            self._snap_radius_details.setEnabled(False)
            self._asset_radius_slider.blockSignals(True)
            self._asset_radius_slider.setValue(0)
            self._asset_radius_slider.blockSignals(False)
            self._asset_radius_spin.blockSignals(True)
            self._asset_radius_spin.setValue(0)
            self._asset_radius_spin.blockSignals(False)
            self._sync_asset_radius_buttons(0)
        # If we LEAVE scatter / hex mode, discard any in-progress region
        # so the floating Apply/Abort bar + preview overlay disappear.
        if button_id not in (3, 4):
            self._asset_tool.scatter_clear()
        self._apply_mode_visibility(self._asset_tool.mode)
        self.dock._tool_manager.notify_cursor_changed()
        # Free overlay cache memory when leaving erase mode
        if button_id != 2:
            self._asset_tool._mask_overlay_image = None
            self._asset_tool._mask_overlay_version = -1
        try:
            self.refresh_ui_from_tool()
        except Exception:
            pass

    # --- Selection sync ---

    def _on_selection_changed(self, asset) -> None:
        """Called when the selected asset changes."""
        if asset:
            self._sync_widgets_from_object(asset)

    def refresh_ui_from_tool(self) -> None:
        """Deep UI refresh (tool-reactivation / layer-change)."""
        tool = self._asset_tool
        if tool is None:
            return
        sel = getattr(tool, "_selected_asset", None)
        if sel is not None:
            try:
                self._sync_widgets_from_object(sel)
            except Exception:
                pass
        # Resync scatter settings so a cached tool-options widget shows
        # the current tool state after reactivation.  Matches
        # Developer-Checklist §3 ("every UI widget must reflect the
        # model state when a selection / channel / layer is activated").
        if hasattr(self, "_sc_prevent_overlap_cb"):
            self._sc_prevent_overlap_cb.blockSignals(True)
            self._sc_prevent_overlap_cb.setChecked(
                bool(tool.scatter_prevent_pixel_overlap),
            )
            self._sc_prevent_overlap_cb.blockSignals(False)
        # Hex Mode spinboxes + dynamic per-step chance rows.
        if hasattr(self, "_hp_count_spin"):
            self._hp_count_spin.blockSignals(True)
            self._hp_count_spin.setValue(int(tool.hex_assets_per_hex))
            self._hp_count_spin.blockSignals(False)
            self._hp_delta_combo.blockSignals(True)
            idx = self._hp_delta_combo.findData(
                max(0, min(3, int(tool.hex_count_delta))),
            )
            if idx >= 0:
                self._hp_delta_combo.setCurrentIndex(idx)
            self._hp_delta_combo.blockSignals(False)
            self._rebuild_hp_step_rows()
            if hasattr(self, "_hp_prevent_overlap_cb"):
                self._hp_prevent_overlap_cb.blockSignals(True)
                self._hp_prevent_overlap_cb.setChecked(
                    bool(tool.hex_prevent_pixel_overlap),
                )
                self._hp_prevent_overlap_cb.blockSignals(False)

    def _sync_widgets_from_object(self, asset) -> None:
        """Sync scale and rotation widgets from a selected AssetObject."""
        tool = self._asset_tool
        if tool is None:
            return

        # Safety-net: copy matching dataclass fields (asset model uses
        # some differently-named attrs — scale/rotation → placement_*
        # — handled explicitly below; this helper catches any identical-
        # name fields like draw_over_grid, texture refs, shadow params).
        from app.panels.tool_options.helpers import copy_object_style_to_tool
        copy_object_style_to_tool(asset, tool)

        # Update placement defaults so new placements inherit selected style
        tool.placement_scale = asset.scale
        tool.placement_rotation = asset.rotation % 360
        tool.draw_over_grid = asset.draw_over_grid

        self._over_grid_cb.blockSignals(True)
        self._over_grid_cb.setChecked(asset.draw_over_grid)
        self._over_grid_cb.blockSignals(False)

        # Sync snap-to-hex checkbox from the selected asset
        if hasattr(self, "_snap_cb"):
            snap_val = bool(getattr(asset, "snap_to_hex", True))
            tool.snap_to_hex = snap_val
            self._snap_cb.blockSignals(True)
            self._snap_cb.setChecked(snap_val)
            self._snap_cb.blockSignals(False)
            if hasattr(self, "_snap_radius_details"):
                self._snap_radius_details.setEnabled(snap_val)

        # Sync scale widgets
        self._asset_scale_slider.blockSignals(True)
        self._asset_scale_slider.setValue(max(5, round(asset.scale * 100)))
        self._asset_scale_slider.blockSignals(False)
        self._asset_scale_spin.blockSignals(True)
        self._asset_scale_spin.setValue(asset.scale)
        self._asset_scale_spin.blockSignals(False)

        # Sync rotation widgets
        rot_val = int(asset.rotation) % 360
        self._asset_rot_slider.blockSignals(True)
        self._asset_rot_slider.setValue(rot_val)
        self._asset_rot_slider.blockSignals(False)
        self._asset_rot_spin.blockSignals(True)
        self._asset_rot_spin.setValue(rot_val)
        self._asset_rot_spin.blockSignals(False)
        self._sync_rot_buttons(rot_val)

    def _on_over_grid_changed(self, checked: bool) -> None:
        """Update tool default and (in select mode) apply to selected asset."""
        tool = self._asset_tool
        if tool is None:
            return
        tool.draw_over_grid = checked
        if tool.mode == "select" and tool._selected_asset is not None:
            from app.commands.asset_commands import SetAssetOverGridCommand
            layer = tool._get_active_asset_layer()
            asset = tool._selected_asset
            if layer and asset.draw_over_grid != checked:
                cmd = SetAssetOverGridCommand(layer, asset, checked)
                tool._command_stack.execute(cmd)

    def _apply_scale_to_selected(self, scale: float) -> None:
        """Apply scale to selected asset via TransformAssetCommand."""
        if (
            self._asset_tool
            and self._asset_tool.mode == "select"
            and self._asset_tool._selected_asset is not None
        ):
            from app.commands.asset_commands import TransformAssetCommand
            layer = self._asset_tool._get_active_asset_layer()
            asset = self._asset_tool._selected_asset
            if layer and asset.scale != scale:
                cmd = TransformAssetCommand(layer, asset, new_scale=scale)
                self._asset_tool._command_stack.execute(cmd)

    # --- Slider/spin sync handlers ---

    def _on_rasterize_pct_slider(self, value: int) -> None:
        self._asset_tool.rasterize_fixed_pct = value
        self._rasterize_pct_spin.blockSignals(True)
        self._rasterize_pct_spin.setValue(value)
        self._rasterize_pct_spin.blockSignals(False)

    def _on_rasterize_pct_spin(self, value: int) -> None:
        self._asset_tool.rasterize_fixed_pct = value
        self._rasterize_pct_slider.blockSignals(True)
        self._rasterize_pct_slider.setValue(value)
        self._rasterize_pct_slider.blockSignals(False)

    def _on_asset_radius_slider(self, value: int) -> None:
        self._asset_tool.placement_radius = value
        self._asset_radius_spin.blockSignals(True)
        self._asset_radius_spin.setValue(value)
        self._asset_radius_spin.blockSignals(False)
        self._sync_asset_radius_buttons(value)

    def _on_asset_scale_slider(self, value: int) -> None:
        real_val = value * 0.01
        self._asset_tool.placement_scale = real_val
        self._asset_scale_spin.blockSignals(True)
        self._asset_scale_spin.setValue(real_val)
        self._asset_scale_spin.blockSignals(False)
        self._apply_scale_to_selected(real_val)

    def _on_asset_scale_spin(self, value: float) -> None:
        self._asset_tool.placement_scale = value
        self._asset_scale_slider.blockSignals(True)
        self._asset_scale_slider.setValue(round(value * 100))
        self._asset_scale_slider.blockSignals(False)
        self._apply_scale_to_selected(value)

    def _on_size_min_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._asset_tool.random_size_min = real_val
        self._random_size_min_spin.blockSignals(True)
        self._random_size_min_spin.setValue(real_val)
        self._random_size_min_spin.blockSignals(False)

    def _on_size_min_spin(self, value: float) -> None:
        self._asset_tool.random_size_min = value
        self._random_size_min_slider.blockSignals(True)
        self._random_size_min_slider.setValue(int(value * 10))
        self._random_size_min_slider.blockSignals(False)

    def _on_size_max_slider(self, value: int) -> None:
        real_val = value / 10.0
        self._asset_tool.random_size_max = real_val
        self._random_size_max_spin.blockSignals(True)
        self._random_size_max_spin.setValue(real_val)
        self._random_size_max_spin.blockSignals(False)

    def _on_size_max_spin(self, value: float) -> None:
        self._asset_tool.random_size_max = value
        self._random_size_max_slider.blockSignals(True)
        self._random_size_max_slider.setValue(int(value * 10))
        self._random_size_max_slider.blockSignals(False)

    def _on_asset_rot_slider(self, value: int) -> None:
        self._asset_rot_spin.blockSignals(True)
        self._asset_rot_spin.setValue(value)
        self._asset_rot_spin.blockSignals(False)
        self._sync_rot_buttons(value)
        self._apply_rotation(value)

    def _sync_placement_spinners(self) -> None:
        """Sync UI spinners after Ctrl+drag adjustment."""
        self._asset_scale_slider.blockSignals(True)
        self._asset_scale_slider.setValue(max(5, round(self._asset_tool.placement_scale * 100)))
        self._asset_scale_slider.blockSignals(False)
        self._asset_scale_spin.blockSignals(True)
        self._asset_scale_spin.setValue(self._asset_tool.placement_scale)
        self._asset_scale_spin.blockSignals(False)

        rot_val = int(self._asset_tool.placement_rotation) % 360
        self._asset_rot_slider.blockSignals(True)
        self._asset_rot_slider.setValue(rot_val)
        self._asset_rot_slider.blockSignals(False)
        self._asset_rot_spin.blockSignals(True)
        self._asset_rot_spin.setValue(rot_val)
        self._asset_rot_spin.blockSignals(False)
        self._sync_rot_buttons(rot_val)

    def _on_asset_radius_spin_changed(self, value: int) -> None:
        self._asset_tool.placement_radius = value
        self._asset_radius_slider.blockSignals(True)
        self._asset_radius_slider.setValue(value)
        self._asset_radius_slider.blockSignals(False)
        self._sync_asset_radius_buttons(value)

    def _on_snap_toggled(self, checked: bool) -> None:
        self._asset_tool.snap_to_hex = checked
        self._snap_radius_details.setEnabled(checked)
        if checked:
            # Mutual exclusion: uncheck rasterize
            self._rasterize_cb.blockSignals(True)
            self._rasterize_cb.setChecked(False)
            self._rasterize_cb.blockSignals(False)
            self._asset_tool.rasterize = False
            self._rasterize_details.setEnabled(False)

    def _on_rasterize_toggled(self, checked: bool) -> None:
        self._asset_tool.rasterize = checked
        self._rasterize_details.setEnabled(checked)
        if checked:
            # Mutual exclusion: uncheck snap
            self._snap_cb.blockSignals(True)
            self._snap_cb.setChecked(False)
            self._snap_cb.blockSignals(False)
            self._asset_tool.snap_to_hex = False
            self._snap_radius_details.setEnabled(False)

    def _on_rasterize_mode_changed(self, id: int, checked: bool) -> None:
        if not checked:
            return
        self._asset_tool.rasterize_mode = "edge" if id == 0 else "corner"

    def _on_rasterize_fixed_toggled(self, checked: bool) -> None:
        self._asset_tool.rasterize_fixed = checked
        self._rasterize_pct_row.setEnabled(checked)

    def _on_asset_radius_btn(self, value: int) -> None:
        self._asset_radius_slider.blockSignals(True)
        self._asset_radius_slider.setValue(value)
        self._asset_radius_slider.blockSignals(False)
        self._asset_radius_spin.blockSignals(True)
        self._asset_radius_spin.setValue(value)
        self._asset_radius_spin.blockSignals(False)
        self._asset_tool.placement_radius = value
        self._sync_asset_radius_buttons(value)

    def _sync_asset_radius_buttons(self, value: int) -> None:
        presets = (0, 1, 2, 3, 5)
        for i, btn in enumerate(self._asset_radius_buttons):
            btn.setChecked(presets[i] == value)

    def _on_randomize_toggled(self, checked: bool) -> None:
        self._asset_tool.randomize_assets = checked
        self._pool_label.setEnabled(checked)
        if checked:
            # Reset radius
            self._asset_radius_slider.blockSignals(True)
            self._asset_radius_slider.setValue(0)
            self._asset_radius_slider.blockSignals(False)
            self._asset_radius_spin.setValue(0)
            self._asset_tool.placement_radius = 0
            self._sync_asset_radius_buttons(0)
            # Clear single selection, start fresh pool
            self._selected_browser_asset = None
            self._random_pool_ids.clear()
            self._sync_random_pool()
        else:
            # Clear pool, revert to single-select
            self._random_pool_ids.clear()
            self._asset_tool.randomize_assets = False
            self._asset_tool.set_random_pool([])
        self._update_browser_selection()
        if self._sidebar and self._sidebar.isVisible():
            self._sidebar.set_selected(None)
        self._update_abundance_btn_enabled()

    def _sync_random_pool(self) -> None:
        """Sync pool paths from pool IDs to the asset tool."""
        paths = []
        for asset in self._asset_catalog.assets:
            if asset.id in self._random_pool_ids and asset.exists():
                paths.append(asset.file_path())
        self._asset_tool.set_random_pool(paths)
        self._pool_label.setText(f"({len(paths)} assets)")
        self._update_abundance_btn_enabled()

    def _update_abundance_btn_enabled(self) -> None:
        """Enable the Abundance button only when Randomize is ON and the
        pool contains at least two assets (nothing to weight below that)."""
        if not hasattr(self, "_abundance_btn"):
            return
        enabled = (
            bool(self._asset_tool.randomize_assets)
            and len(self._random_pool_ids) >= 2
        )
        self._abundance_btn.setEnabled(enabled)

    def _on_abundance_clicked(self) -> None:
        """Open the Abundance dialog to edit per-asset random weights."""
        if not self._asset_tool.randomize_assets or not self._random_pool_ids:
            return
        # Map pool path → LibraryAsset (for name + thumbnail in the dialog).
        pool_assets: list[LibraryAsset] = []
        for la in self._asset_catalog.assets:
            if la.id in self._random_pool_ids and la.exists():
                pool_assets.append(la)
        if not pool_assets:
            return
        from app.panels.asset_abundance_dialog import AssetAbundanceDialog
        current: dict[str, float] = {}
        for la in pool_assets:
            current[la.file_path()] = float(
                self._asset_tool.asset_abundance.get(la.file_path(), 1.0)
            )
        dlg = AssetAbundanceDialog(pool_assets, current, self.dock.window())
        if dlg.exec() == dlg.DialogCode.Accepted:
            new_weights = dlg.weights()
            # Write the whole subset back; don't clobber entries for
            # assets no longer in the pool — they'll just stay in the
            # dict with their old weight for next time.
            for path, w in new_weights.items():
                self._asset_tool.asset_abundance[path] = float(w)

    def _on_random_size_toggled(self, checked: bool) -> None:
        self._asset_tool.random_size = checked
        self._random_size_details.setEnabled(checked)
        self._asset_scale_spin.setEnabled(not checked)

    def _on_rot_btn_clicked(self, degrees: int) -> None:
        self._asset_rot_slider.blockSignals(True)
        self._asset_rot_slider.setValue(degrees)
        self._asset_rot_slider.blockSignals(False)
        self._asset_rot_spin.blockSignals(True)
        self._asset_rot_spin.setValue(degrees)
        self._asset_rot_spin.blockSignals(False)
        self._sync_rot_buttons(degrees)
        self._apply_rotation(degrees)

    def _on_asset_rotation_changed(self, value: int) -> None:
        self._asset_rot_slider.blockSignals(True)
        self._asset_rot_slider.setValue(value)
        self._asset_rot_slider.blockSignals(False)
        self._sync_rot_buttons(value)
        self._apply_rotation(value)

    def _apply_rotation(self, degrees: int) -> None:
        """Apply rotation to placement default or selected asset."""
        self._asset_tool.placement_rotation = float(degrees)
        # If in select mode with a selected asset, apply immediately
        if (self._asset_tool.mode == "select"
                and self._asset_tool._selected_asset is not None):
            from app.commands.asset_commands import TransformAssetCommand
            layer = self._asset_tool._get_active_asset_layer()
            asset = self._asset_tool._selected_asset
            if layer and asset.rotation != float(degrees):
                cmd = TransformAssetCommand(layer, asset, new_rotation=float(degrees))
                self._asset_tool._command_stack.execute(cmd)

    def _uncheck_all_rot_buttons(self) -> None:
        for btn in self._rot_buttons:
            btn.setChecked(False)

    def _sync_rot_buttons(self, value: int) -> None:
        _ALL_PRESETS = (0, 60, 120, 180, 240, 300, 45, 90, 135, 225, 270, 315)
        for i, preset in enumerate(_ALL_PRESETS):
            self._rot_buttons[i].setChecked(preset == value)

    def _on_random_rotation_toggled(self, checked: bool) -> None:
        self._asset_tool.random_rotation = checked
        self._set_rotation_controls_enabled(not checked)

    def _set_rotation_controls_enabled(self, enabled: bool) -> None:
        self._asset_rot_spin.setEnabled(enabled)
        for btn in self._rot_buttons:
            btn.setEnabled(enabled)

    def _refresh_asset_browser(self):
        """Reload catalog and refresh filter combos + grid."""
        self._asset_catalog = load_catalog()
        self._refresh_asset_filter_combos()
        self._rebuild_asset_browser()

    def _refresh_asset_filter_combos(self):
        """Update the game and category filter combos.

        Category entries are restricted to those with at least one
        asset in the currently selected Game, so switching games never
        leaves obsolete categories in the dropdown.
        """
        self._asset_game_combo.blockSignals(True)
        current_game = self._asset_game_combo.currentText() or "All"
        self._asset_game_combo.clear()
        self._asset_game_combo.addItem("All")
        for g in self._asset_catalog.games():
            self._asset_game_combo.addItem(g)
        idx = self._asset_game_combo.findText(current_game)
        self._asset_game_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._asset_game_combo.blockSignals(False)
        self._refresh_asset_category_combo()

    def _refresh_asset_category_combo(self):
        """Repopulate Category combo with categories available in the
        currently selected Game.  Preserves the current selection when
        still valid, otherwise falls back to "All"."""
        game = self._asset_game_combo.currentText() or "All"
        if game == "All":
            cats = self._asset_catalog.categories()
        else:
            cats = sorted({
                a.category for a in self._asset_catalog.assets
                if a.game == game and a.category
            })
        self._asset_category_combo.blockSignals(True)
        current_cat = self._asset_category_combo.currentText() or "All"
        self._asset_category_combo.clear()
        self._asset_category_combo.addItem("All")
        for cat in cats:
            self._asset_category_combo.addItem(cat)
        idx = self._asset_category_combo.findText(current_cat)
        self._asset_category_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._asset_category_combo.blockSignals(False)

    def _filtered_browser_assets(self) -> list[LibraryAsset]:
        """Return assets matching current browser filter."""
        game = self._asset_game_combo.currentText()
        category = self._asset_category_combo.currentText()
        search = self._asset_search_edit.text().strip().lower()
        only_on_map = (
            self._asset_show_only_on_map_cb.isChecked()
            if hasattr(self, "_asset_show_only_on_map_cb") else False
        )

        placed_paths: set[str] | None = None
        if only_on_map:
            placed_paths = set()
            if self._asset_tool is not None:
                project = getattr(self._asset_tool, "_project", None)
                if project is not None:
                    from app.layers.asset_layer import AssetLayer
                    for layer in project.layer_stack._layers:
                        if isinstance(layer, AssetLayer):
                            for obj in layer.objects:
                                if obj.image_path:
                                    placed_paths.add(
                                        os.path.normcase(
                                            os.path.normpath(obj.image_path),
                                        ),
                                    )

        result = []
        for asset in self._asset_catalog.assets:
            if game != "All" and asset.game != game:
                continue
            if category != "All" and asset.category != category:
                continue
            if search and search not in asset.display_name.lower():
                continue
            if placed_paths is not None:
                asset_path = os.path.normcase(
                    os.path.normpath(asset.file_path()),
                )
                if asset_path not in placed_paths:
                    continue
            result.append(asset)
        return result

    def _rebuild_asset_browser(self):
        """Rebuild thumbnail grid from filtered results.

        Repaints are suppressed on the container widget during the
        rebuild so the user doesn't see individual buttons popping in
        one-by-one when the asset catalog is large (visible flicker +
        wasted paints).  The disk-cached thumbnail path
        (``_get_browser_thumb`` → ``load_thumb``) keeps the heavy image
        decode work off this loop on subsequent opens."""
        container = self._asset_grid_container
        container.setUpdatesEnabled(False)
        try:
            for btn in self._asset_browser_buttons.values():
                self._asset_grid_layout.removeWidget(btn)
                btn.deleteLater()
            self._asset_browser_buttons.clear()

            filtered = self._filtered_browser_assets()
            cols = 3
            for i, asset in enumerate(filtered):
                btn = self._make_browser_thumb(asset)
                row = i // cols
                col = i % cols
                self._asset_grid_layout.addWidget(btn, row, col)
                self._asset_browser_buttons[asset.id] = btn

            self._update_browser_selection()
        finally:
            container.setUpdatesEnabled(True)

    def _make_browser_thumb(self, asset: LibraryAsset) -> QToolButton:
        """Create a 48x48 thumbnail button for the browser."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(56, 70)
        game_info = f"  ({asset.game})" if asset.game else ""
        btn.setToolTip(f"{asset.display_name}{game_info}\n{asset.category}")

        pixmap = self._get_browser_thumb(asset)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(48, 48))

        btn.setText(asset.display_name[:8])
        btn.setStyleSheet(
            "QToolButton { padding: 1px; }"
        )
        btn.clicked.connect(lambda checked=False, a=asset: self._on_browser_asset_clicked(a))
        return btn

    def _get_browser_thumb(self, asset: LibraryAsset) -> QPixmap | None:
        """Get or create a cached 48x48 thumbnail.

        First try the persistent disk thumb cache + QImageReader fast
        decode path (``load_thumb``) — same idiom used by the texture
        browser / expand sidebar / Random Map picker.  Avoids decoding
        the full-resolution source image just to downscale it to 48 px,
        which is the main source of lag when refreshing the asset
        picker with many assets."""
        if asset.id in self._asset_thumb_cache:
            return self._asset_thumb_cache[asset.id]
        if not asset.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pixmap = load_thumb(asset.file_path(), 48)
        if pixmap is None:
            return None
        self._asset_thumb_cache[asset.id] = pixmap
        return pixmap

    def _on_browser_asset_clicked(self, asset: LibraryAsset):
        """Select an asset from the browser and activate it in the tool."""
        if self._asset_tool.randomize_assets:
            # Multi-select mode: toggle asset in/out of pool
            if asset.id in self._random_pool_ids:
                self._random_pool_ids.discard(asset.id)
            else:
                self._random_pool_ids.add(asset.id)
            self._sync_random_pool()
            self._update_browser_selection()
            # Sync sidebar
            if self._sidebar and self._sidebar.isVisible():
                self._sidebar.set_multi_selected(self._random_pool_ids)
            # Hex Mode re-samples the preview on every pool change so the
            # user sees the effect of adding / removing an asset live.
            if self._asset_tool.mode == "hex":
                self._asset_tool._hex_mode_recompute_preview()
                self._canvas_update()
            return

        # Normal single-select mode
        self._selected_browser_asset = asset
        self._update_browser_selection()

        if asset.exists():
            self._asset_tool.set_pending_image(asset.file_path())
            self.dock._tool_manager.notify_cursor_changed()

        # Sync sidebar selection
        if self._sidebar and self._sidebar.isVisible():
            self._sidebar.set_selected(asset.id)

    def _update_browser_selection(self):
        """Update button borders to show selection.

        Multi-select (Randomize-pool OR Hex Mode): colour follows the
        pool COUNT rather than randomize-flag alone — 1 selected = blue
        (single-asset feel), 2+ selected = green (pool feel).  Helps
        the user see at a glance whether the roll will pick a single
        asset or draw from a pool.
        """
        multi_mode = bool(self._asset_tool.randomize_assets)
        pool_count = len(self._random_pool_ids) if multi_mode else 0
        for asset_id, btn in self._asset_browser_buttons.items():
            if multi_mode:
                if asset_id in self._random_pool_ids:
                    if pool_count >= 2:
                        # Green border — true pool of ≥ 2 assets.
                        btn.setStyleSheet(
                            "QToolButton { padding: 1px; "
                            "border: 2px solid #00cc44; }"
                        )
                    else:
                        # Blue border — effectively a single selection.
                        btn.setStyleSheet(
                            "QToolButton { padding: 1px; "
                            "border: 2px solid #00aaff; }"
                        )
                else:
                    btn.setStyleSheet(
                        "QToolButton { padding: 1px; }"
                    )
            else:
                # Blue border for single selection
                if self._selected_browser_asset and asset_id == self._selected_browser_asset.id:
                    btn.setStyleSheet(
                        "QToolButton { padding: 1px; "
                        "border: 2px solid #00aaff; }"
                    )
                else:
                    btn.setStyleSheet(
                        "QToolButton { padding: 1px; }"
                    )

    def _on_asset_filter_changed(self):
        """Rebuild browser when filter changes."""
        self._rebuild_asset_browser()
        self._sync_sidebar()

    def _on_asset_game_changed(self):
        """Game change → shrink the Category combo to categories present
        in the new game, then rebuild the browser."""
        self._refresh_asset_category_combo()
        self._on_asset_filter_changed()

    def _on_open_asset_manager(self):
        """Open the full Asset Manager dialog."""
        dialog = AssetManagerDialog(self.dock.window())  # L12: center on main window, not dock panel
        dialog.catalog_changed.connect(self._on_asset_manager_changed)
        dialog.exec()

    def _on_asset_manager_changed(self):
        """Refresh browser when the manager changes the catalog."""
        self._asset_thumb_cache.clear()
        if self._sidebar:
            self._sidebar.invalidate_cache()
        self._refresh_asset_browser()

    def refresh_asset_catalog(self) -> None:
        """Reload asset catalog (called when the catalog has actually changed)."""
        if not hasattr(self, "_asset_catalog"):
            return
        self._asset_thumb_cache.clear()
        if self._sidebar:
            self._sidebar.invalidate_cache()
        self._refresh_asset_browser()

    # --- Sidebar management ---

    def _on_toggle_sidebar(self, checked: bool):
        """Toggle the expanded asset browser sidebar."""
        if checked:
            self.dock._save_panel_width()
            if not self._sidebar:
                self._sidebar = AssetBrowserSidebar(self.dock.window())
                self._sidebar.asset_clicked.connect(self._on_sidebar_asset_clicked)
                self._sidebar.closed.connect(self._on_sidebar_closed)
                main_win = self.dock.window()
                main_win.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, self._sidebar
                )
                main_win.splitDockWidget(
                    self.dock, self._sidebar, Qt.Orientation.Horizontal
                )
            self._sidebar.show()
            self._sync_sidebar()
        else:
            if self._sidebar:
                self._sidebar.hide()
            self.dock._restore_panel_width()

    def _sync_sidebar(self):
        """Update sidebar contents from current filter state."""
        if not self._sidebar or not self._sidebar.isVisible():
            return
        filtered = self._filtered_browser_assets()
        selected_id = (
            self._selected_browser_asset.id
            if self._selected_browser_asset
            else None
        )
        self._sidebar.set_assets(filtered, selected_id)
        # Sync multi-select state for randomize mode
        if self._asset_tool.randomize_assets:
            self._sidebar.set_multi_selected(self._random_pool_ids)

    def close_sidebar(self):
        """Hide the sidebar and reset toggle button."""
        if self._sidebar:
            self._sidebar.hide()
        try:
            if hasattr(self, "_maximize_btn"):
                self._maximize_btn.setChecked(False)
        except RuntimeError:
            pass  # C++ object already deleted

    def _on_sidebar_asset_clicked(self, asset: LibraryAsset):
        """Handle asset selection from the sidebar."""
        # Delegate to main handler (handles both single and randomize modes)
        self._on_browser_asset_clicked(asset)

    def _on_sidebar_closed(self):
        """Handle sidebar close button."""
        self.dock._restore_panel_width()
        try:
            if hasattr(self, "_maximize_btn"):
                self._maximize_btn.setChecked(False)
        except RuntimeError:
            pass  # C++ object already deleted

    # --- Eraser helpers ---

    def _sync_erase_size(self, new_size: float) -> None:
        """Sync erase size slider/spin after Ctrl+drag adjustment."""
        value = max(5, min(300, round(new_size)))
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(value)
        self._erase_size_slider.blockSignals(False)
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(value)
        self._erase_size_spin.blockSignals(False)

    def _on_erase_size_slider(self, value: int) -> None:
        if self._asset_tool:
            self._asset_tool.erase_brush_size = float(value)
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(value)
        self._erase_size_spin.blockSignals(False)

    def _on_erase_size_spin(self, value: int) -> None:
        if self._asset_tool:
            self._asset_tool.erase_brush_size = float(value)
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(value)
        self._erase_size_slider.blockSignals(False)

    def _on_erase_hard_slider(self, value: int) -> None:
        if self._asset_tool:
            self._asset_tool.erase_hardness = float(value) / 100.0
        self._erase_hard_spin.blockSignals(True)
        self._erase_hard_spin.setValue(value)
        self._erase_hard_spin.blockSignals(False)

    def _on_erase_hard_spin(self, value: int) -> None:
        if self._asset_tool:
            self._asset_tool.erase_hardness = float(value) / 100.0
        self._erase_hard_slider.blockSignals(True)
        self._erase_hard_slider.setValue(value)
        self._erase_hard_slider.blockSignals(False)

    def _on_clear_mask(self) -> None:
        layer = self._get_asset_layer()
        if layer and self._asset_tool:
            pre = layer.get_mask_snapshot()
            layer.clear_mask()
            post = layer.get_mask_snapshot()
            if pre is not None:
                from app.commands.asset_commands import PaintMaskCommand
                cmd = PaintMaskCommand(layer, pre, post)
                self._asset_tool._command_stack.execute(cmd)

    def sync_shadow_from_layer(self) -> None:
        """Sync shadow widgets from the currently active AssetLayer."""
        layer = self._get_asset_layer()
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

    # --- Shadow helpers ---

    def _get_asset_layer(self):
        """Return the active AssetLayer, or None."""
        from app.layers.asset_layer import AssetLayer
        if not self._asset_tool:
            return None
        layer = self._asset_tool._project.layer_stack.active_layer
        if isinstance(layer, AssetLayer):
            return layer
        return None

    def _apply_asset_layer_effect(self, **changes) -> None:
        """Apply a layer-level effect change via undoable command."""
        from app.commands.asset_commands import EditAssetLayerEffectsCommand
        layer = self._get_asset_layer()
        if not layer or not self._asset_tool:
            return
        cmd = EditAssetLayerEffectsCommand(layer, **changes)
        self._asset_tool._command_stack.execute(cmd)

    def _on_shadow_toggled(self, checked: bool) -> None:
        self._shadow_container.setEnabled(checked)
        self._apply_asset_layer_effect(shadow_enabled=checked)

    def _on_shadow_type(self, text: str) -> None:
        self._apply_asset_layer_effect(
            shadow_type="inner" if text == "Inner" else "outer"
        )

    def _on_shadow_color(self) -> None:
        layer = self._get_asset_layer()
        current = QColor(layer.shadow_color if layer else "#000000")
        color = QColorDialog.getColor(current, self.dock, "Shadow Color")
        if color.isValid():
            update_color_btn(self._shadow_color_btn, color)
            self._apply_asset_layer_effect(shadow_color=color.name())

    def _on_shadow_opacity_slider(self, val: int) -> None:
        o = val / 100.0
        self._shadow_opacity_spin.blockSignals(True)
        self._shadow_opacity_spin.setValue(val)
        self._shadow_opacity_spin.blockSignals(False)
        self._apply_asset_layer_effect(shadow_opacity=o)

    def _on_shadow_opacity_spin(self, val: int) -> None:
        self._shadow_opacity_slider.blockSignals(True)
        self._shadow_opacity_slider.setValue(val)
        self._shadow_opacity_slider.blockSignals(False)
        self._apply_asset_layer_effect(shadow_opacity=val / 100.0)

    def _on_shadow_angle_slider(self, val: int) -> None:
        self._shadow_angle_spin.blockSignals(True)
        self._shadow_angle_spin.setValue(val)
        self._shadow_angle_spin.blockSignals(False)
        self._apply_asset_layer_effect(shadow_angle=float(val))

    def _on_shadow_angle_spin(self, val: int) -> None:
        self._shadow_angle_slider.blockSignals(True)
        self._shadow_angle_slider.setValue(val)
        self._shadow_angle_slider.blockSignals(False)
        self._apply_asset_layer_effect(shadow_angle=float(val))

    def _on_shadow_dist_slider(self, val: int) -> None:
        self._shadow_dist_spin.blockSignals(True)
        self._shadow_dist_spin.setValue(float(val))
        self._shadow_dist_spin.blockSignals(False)
        self._apply_asset_layer_effect(shadow_distance=float(val))

    def _on_shadow_dist_spin(self, val: float) -> None:
        self._shadow_dist_slider.blockSignals(True)
        self._shadow_dist_slider.setValue(int(val))
        self._shadow_dist_slider.blockSignals(False)
        self._apply_asset_layer_effect(shadow_distance=val)

    def _on_shadow_spread_slider(self, val: int) -> None:
        self._shadow_spread_spin.blockSignals(True)
        self._shadow_spread_spin.setValue(val)
        self._shadow_spread_spin.blockSignals(False)
        self._apply_asset_layer_effect(shadow_spread=float(val))

    def _on_shadow_spread_spin(self, val: int) -> None:
        self._shadow_spread_slider.blockSignals(True)
        self._shadow_spread_slider.setValue(val)
        self._shadow_spread_slider.blockSignals(False)
        self._apply_asset_layer_effect(shadow_spread=float(val))

    def _on_shadow_size_slider(self, val: int) -> None:
        self._shadow_size_spin.blockSignals(True)
        self._shadow_size_spin.setValue(float(val))
        self._shadow_size_spin.blockSignals(False)
        self._apply_asset_layer_effect(shadow_size=float(val))

    def _on_shadow_size_spin(self, val: float) -> None:
        self._shadow_size_slider.blockSignals(True)
        self._shadow_size_slider.setValue(int(val))
        self._shadow_size_slider.blockSignals(False)
        self._apply_asset_layer_effect(shadow_size=val)

    # --- Auto-Text helpers ---

    def _on_auto_text_free_toggled(self, checked: bool) -> None:
        """Flip between cursor-follow (free) and auto-anchored placement."""
        if self._asset_tool is not None:
            self._asset_tool.auto_text_free_placement = bool(checked)

    def _on_auto_text_toggled(self, checked: bool) -> None:
        self._auto_text_sub.setEnabled(checked)
        if self._asset_tool:
            self._asset_tool.auto_text_enabled = checked
        if checked:
            self._refresh_auto_text_layer_combo()

    def _refresh_auto_text_layer_combo(self) -> None:
        """Populate layer combo with TextLayers above the active asset layer."""
        if self._asset_tool is None:
            return
        project = self._asset_tool._project
        layers = list(project.layer_stack)
        asset_layer = self._asset_tool._get_active_asset_layer()
        asset_idx = next((i for i, l in enumerate(layers) if l is asset_layer), -1)

        current = self._auto_text_layer_combo.currentData() or ""
        self._auto_text_layer_combo.blockSignals(True)
        self._auto_text_layer_combo.clear()
        self._auto_text_layer_combo.addItem("(Create New)", "")
        for i, layer in enumerate(layers):
            if isinstance(layer, TextLayer) and i > asset_idx:
                self._auto_text_layer_combo.addItem(layer.name, layer.id)  # M14: use UUID as data
        idx = self._auto_text_layer_combo.findData(current)
        if idx >= 0:
            self._auto_text_layer_combo.setCurrentIndex(idx)
        self._auto_text_layer_combo.blockSignals(False)

    def _resolve_auto_text_layer(self) -> TextLayer | None:
        """Return the target TextLayer, creating one above the asset layer if needed."""
        if self._asset_tool is None:
            return None
        project = self._asset_tool._project
        layer_id = self._auto_text_layer_combo.currentData() or ""

        if layer_id:
            for layer in project.layer_stack:
                if isinstance(layer, TextLayer) and layer.id == layer_id:  # M14: match by UUID
                    return layer
            # Layer was deleted — fall through to create a new one

        # Create a new TextLayer directly above the active asset layer
        asset_layer = self._asset_tool._get_active_asset_layer()
        layers = list(project.layer_stack)
        asset_idx = next((i for i, l in enumerate(layers) if l is asset_layer), -1)
        insert_idx = asset_idx + 1 if asset_idx >= 0 else len(layers)

        new_layer = TextLayer("Auto-Text")
        project.layer_stack.add_layer(new_layer, insert_idx)

        # Refresh UI
        self._refresh_auto_text_layer_combo()
        idx = self._auto_text_layer_combo.findData(new_layer.id)  # M14: find by UUID
        if idx >= 0:
            self._auto_text_layer_combo.setCurrentIndex(idx)
        main_window = self.dock.window()
        if hasattr(main_window, "_layer_panel"):
            main_window._layer_panel._refresh_list()

        return new_layer

    def _on_auto_text_place(self, x: float, y: float) -> None:
        """Called by AssetTool after a single asset is placed with Auto-Text active."""
        if self._asset_tool is None:
            return

        # Remember the asset layer by identity so we can restore it after text placement
        # (creating a new TextLayer via add_layer() changes the active layer as a side effect)
        asset_layer = self._asset_tool._get_active_asset_layer()

        parent = self.dock.window()
        text, ok = QInputDialog.getText(parent, "Auto-Text", "Enter label:")
        if not ok or not text.strip():
            return
        text = text.strip()

        text_layer = self._resolve_auto_text_layer()
        if text_layer is None:
            return

        # Load preset (or use defaults)
        preset_name = self._auto_text_preset_combo.currentData() or ""
        preset = None
        if preset_name:
            try:
                preset = load_text_preset(preset_name)
            except Exception:
                preset = None

        y_offset = self._auto_text_y_offset_spin.value()

        obj = TextObject(
            text=text,
            x=x,
            y=y + y_offset,
            font_family=preset.font_family if preset else "Arial",
            font_size=preset.font_size if preset else 12.0,
            bold=preset.bold if preset else False,
            italic=preset.italic if preset else False,
            color=preset.color if preset else "#000000",
            alignment=preset.alignment if preset else "center",
            opacity=preset.opacity if preset else 1.0,
            rotation=preset.rotation if preset else 0.0,
            outline=preset.outline if preset else False,
            outline_color=preset.outline_color if preset else "#ffffff",
            outline_width=preset.outline_width if preset else 1.0,
        )

        cmd = PlaceTextCommand(text_layer, obj)
        self._asset_tool._command_stack.execute(cmd)

        # Restore active layer back to the asset layer so the user stays in asset placement mode
        if asset_layer is not None:
            layer_stack = self._asset_tool._project.layer_stack
            asset_idx = next((i for i, l in enumerate(layer_stack) if l is asset_layer), -1)
            if asset_idx >= 0 and layer_stack.active_index != asset_idx:
                layer_stack.active_index = asset_idx

        # Cursor-follow mode (default): hand the just-placed TextObject
        # over to the AssetTool for live repositioning.  Next LEFT click
        # confirms the new position (undoable); RIGHT click / Esc
        # cancels and leaves it at the computed anchor.  No new asset is
        # placed on that confirm/cancel click — regular asset placement
        # resumes on the click AFTER.
        #
        # Anchored mode (Free placement OFF): the text already sits at
        # (asset_x, asset_y + y_offset) and the user wants it there
        # immediately — no second click, no cursor-follow.  Skip the
        # follow registration so the next click places the next asset.
        if bool(getattr(self._asset_tool, "auto_text_free_placement", True)):
            self._asset_tool.begin_auto_text_follow(
                obj, text_layer, obj.x, obj.y,
            )

