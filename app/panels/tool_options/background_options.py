"""Background tool options builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

# Process-local clipboard for copying position+zoom between background layers.
# Stores {"offset_x": float, "offset_y": float, "scale": float} or None.
_transform_clipboard: dict | None = None

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.layers.background_layer import BLEND_MODES

from app.hex.hex_math import hex_corners
from app.tools.background_tool import BackgroundTool

if TYPE_CHECKING:
    from app.panels.tool_options.dock_widget import ToolOptionsPanel


class BackgroundOptions:
    """Builds and manages the background tool options UI."""

    def __init__(self, dock: ToolOptionsPanel) -> None:
        self.dock = dock
        self._bg_tool: BackgroundTool | None = None
        self._edit_dialog = None  # BackgroundEditDialog instance (modeless)

    def create(self, tool: BackgroundTool) -> QWidget:
        """Build background options widget."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        self._bg_tool = tool
        bg_layer = tool.find_background_layer()

        # ===== Mode group =====
        mode_group = QGroupBox("Mode")
        mode_gl = QHBoxLayout(mode_group)
        mode_gl.setContentsMargins(6, 4, 6, 4)

        self._bg_mode_move_btn = QPushButton("Image")
        self._bg_mode_move_btn.setCheckable(True)
        self._bg_mode_move_btn.setChecked(True)
        self._bg_mode_move_btn.setToolTip("Move and scale the image layer")
        self._bg_mode_erase_btn = QPushButton("Erase")
        self._bg_mode_erase_btn.setCheckable(True)
        self._bg_mode_erase_btn.setToolTip("Paint transparency (erase) directly on the image")

        self._bg_mode_group = QButtonGroup(widget)
        self._bg_mode_group.setExclusive(True)
        self._bg_mode_group.addButton(self._bg_mode_move_btn, 0)
        self._bg_mode_group.addButton(self._bg_mode_erase_btn, 1)
        self._bg_mode_group.idToggled.connect(self._on_bg_mode_changed)

        mode_gl.addWidget(self._bg_mode_move_btn)
        mode_gl.addWidget(self._bg_mode_erase_btn)
        layout.addWidget(mode_group)

        # ===== Image group =====
        image_group = QGroupBox("Image")
        image_gl = QVBoxLayout(image_group)
        image_gl.setContentsMargins(6, 4, 6, 4)
        image_gl.setSpacing(4)

        load_btn = QPushButton("Load Image...")
        load_btn.setToolTip("Load an image file to use as a background layer")
        load_btn.clicked.connect(self._on_load_bg_image)
        image_gl.addWidget(load_btn)

        self._bg_filename_label = QLabel("No image loaded")
        self._bg_filename_label.setWordWrap(True)
        if bg_layer and bg_layer.image_path:
            import os
            self._bg_filename_label.setText(os.path.basename(bg_layer.image_path))
        image_gl.addWidget(self._bg_filename_label)

        self._bg_image_group = image_group
        layout.addWidget(image_group)

        # ===== Edit group =====
        # Holds the pixel-level editor + non-destructive HSL adjust +
        # the Tile checkbox.  Visually grouped so the Image group above
        # stays focused on "which file" and this one on "what to do
        # with it".
        edit_group = QGroupBox("Edit")
        edit_gl = QVBoxLayout(edit_group)
        edit_gl.setContentsMargins(6, 4, 6, 4)
        edit_gl.setSpacing(4)

        self._edit_image_btn = QPushButton("Edit Image...")
        self._edit_image_btn.setToolTip(
            "Open the image editor (Paint, Posterize, Select Color, "
            "Outline).  Modifies the image's pixel data — the result "
            "is saved as a PNG next to the project file on save."
        )
        self._edit_image_btn.clicked.connect(self._on_edit_image)
        edit_gl.addWidget(self._edit_image_btn)

        self._adjust_image_btn = QPushButton("Adjust Image...")
        self._adjust_image_btn.setToolTip(
            "Non-destructive Hue / Saturation / Brightness / Contrast "
            "adjustment (identical to the right-click 'Adjust Colors' "
            "entry in the Layer Panel).  Does NOT touch the underlying "
            "pixels — the settings travel with the layer via "
            "color_hue / color_saturation / color_brightness / "
            "color_contrast."
        )
        self._adjust_image_btn.clicked.connect(self._on_adjust_image)
        edit_gl.addWidget(self._adjust_image_btn)

        self._tile_cb = QCheckBox("Tile")
        self._tile_cb.setToolTip(
            "Repeat the image across the whole map area in both X and "
            "Y.  The tile unit is the current scaled image size, so "
            "Scale / Define Hexgrid all control how large one tile is.  "
            "Morph Corners are ignored while Tile is on.  REQUIRES Cut "
            "at Edges (automatically enabled)."
        )
        self._tile_cb.setChecked(
            bool(bg_layer.tile_enabled) if bg_layer else False
        )
        self._tile_cb.toggled.connect(self._on_tile_toggled)
        edit_gl.addWidget(self._tile_cb)

        self._bg_edit_group = edit_group
        layout.addWidget(edit_group)

        # ===== Hexgrid group =====
        hexgrid_group = QGroupBox("Hexgrid")
        hexgrid_gl = QVBoxLayout(hexgrid_group)
        hexgrid_gl.setContentsMargins(6, 4, 6, 4)
        hexgrid_gl.setSpacing(4)

        # Define Hexgrid: click 3 corners of a hex on the image to auto-scale +
        # align the image so its hex size matches the app's grid hex size.
        self._define_hexgrid_btn = QPushButton("Define Hexgrid")
        self._define_hexgrid_btn.setCheckable(True)
        self._define_hexgrid_btn.setToolTip(
            "Click 3 corners of a hex on the image. The image is then scaled "
            "and positioned so its hex size matches the app's hex grid. Use "
            "this to import an existing map image and extend it."
        )
        self._define_hexgrid_btn.toggled.connect(self._on_define_hexgrid_toggled)
        hexgrid_gl.addWidget(self._define_hexgrid_btn)

        self._define_hint_label = QLabel(
            "Click 3 hex corners on the image. Press Escape to cancel."
        )
        self._define_hint_label.setStyleSheet(
            "color: #d9822b; font-size: 11px; padding: 2px;"
        )
        self._define_hint_label.setVisible(False)
        hexgrid_gl.addWidget(self._define_hint_label)

        # Snap image hex to map: when enabled, dragging the image snaps its
        # hex-center-aligned position to the nearest app-hex center each move.
        self._snap_image_cb = QCheckBox("Snap image hex to map")
        self._snap_image_cb.setToolTip(
            "When enabled, dragging the image no longer moves it freely — "
            "on each release the image jumps so that the hex nearest to the "
            "drag origin aligns with the nearest map hex center. Requires "
            "the image to be scaled to the map's hex size first (via "
            "Define Hexgrid)."
        )
        self._snap_image_cb.setChecked(bool(getattr(tool, "snap_image_to_hex", False)))
        self._snap_image_cb.toggled.connect(self._on_snap_image_toggled)
        hexgrid_gl.addWidget(self._snap_image_cb)

        self._hexgrid_group = hexgrid_group
        layout.addWidget(hexgrid_group)

        # Wire the tool callbacks (completed pick + cancel)
        tool.on_hexgrid_defined = self._on_hexgrid_defined
        tool.on_hexgrid_cancelled = self._on_hexgrid_cancelled

        # ===== Merge group =====
        merge_group = QGroupBox("Merge")
        merge_gl = QVBoxLayout(merge_group)
        merge_gl.setContentsMargins(6, 4, 6, 4)
        merge_gl.setSpacing(4)

        self._merge_down_btn = QPushButton("Merge Down")
        self._merge_down_btn.setToolTip(
            "Merge this Image layer onto the Image layer directly below "
            "it.  Requires an Image layer directly below.  Asks for "
            "confirmation."
        )
        self._merge_down_btn.clicked.connect(self._on_merge_down)
        merge_gl.addWidget(self._merge_down_btn)

        self._merge_group = merge_group
        layout.addWidget(merge_group)
        self._update_merge_button()

        # ===== Affect Layer Below group (Photoshop-style blend mode) =====
        # Combines this Image layer with everything already drawn under
        # it using the chosen formula.  The underlying pixel data of
        # BOTH this image AND the layers below is never modified — the
        # blend is purely a render-time compositing step.
        self._blend_group = QGroupBox("Affect Layer Below")
        blend_gl = QVBoxLayout(self._blend_group)
        blend_gl.setContentsMargins(6, 4, 6, 4)
        blend_gl.setSpacing(4)

        blend_row = QHBoxLayout()
        blend_row.addWidget(QLabel("Blend:"))
        self._blend_mode_combo = QComboBox()
        self._blend_mode_combo.setToolTip(
            "Photoshop-style blend mode applied at render time.  Use "
            "Multiply with grunge textures to darken terrain below, "
            "Screen to lighten, Overlay / Soft Light for subtle tinting, "
            "etc.  The layer below is NEVER altered — only the composite "
            "is affected."
        )
        for label, mode_id in BLEND_MODES:
            self._blend_mode_combo.addItem(label, mode_id)
        self._blend_mode_combo.currentIndexChanged.connect(
            self._on_blend_mode_changed,
        )
        blend_row.addWidget(self._blend_mode_combo, stretch=1)
        blend_gl.addLayout(blend_row)

        # Strength slider — scales the blend effect from 0 % (no effect)
        # to 100 % (full blend formula).  Independent of the layer-level
        # opacity slider.  Only relevant when blend mode != Normal.
        strength_row = QHBoxLayout()
        strength_row.addWidget(QLabel("Strength:"))
        self._blend_strength_slider = QSlider(Qt.Orientation.Horizontal)
        self._blend_strength_slider.setRange(0, 100)
        self._blend_strength_slider.setValue(100)
        self._blend_strength_slider.setToolTip(
            "How strongly the blend formula is applied (0 – 100 %).  "
            "0 = no effect, 100 = full blend."
        )
        self._blend_strength_slider.valueChanged.connect(
            self._on_blend_strength_slider,
        )
        strength_row.addWidget(self._blend_strength_slider, stretch=1)
        self._blend_strength_spin = QSpinBox()
        self._blend_strength_spin.setRange(0, 100)
        self._blend_strength_spin.setSuffix(" %")
        self._blend_strength_spin.setFixedWidth(70)
        self._blend_strength_spin.setValue(100)
        self._blend_strength_spin.setToolTip(
            "How strongly the blend formula is applied (0 – 100 %)."
        )
        self._blend_strength_spin.valueChanged.connect(
            self._on_blend_strength_spin,
        )
        strength_row.addWidget(self._blend_strength_spin)
        blend_gl.addLayout(strength_row)

        # --- Blend If (Photoshop-style luminance window) ---
        # Three sliders that restrict which pixel luminances contribute
        # to the blend result.  Defaults let every pixel through; the
        # user can dial in "only shadows", "only highlights", "midtones
        # only" by narrowing the 0..100 % luma window + an optional
        # softness band for smooth falloffs.
        dark_row = QHBoxLayout()
        dark_row.addWidget(QLabel("Dark Cutoff:"))
        self._blend_luma_min_slider = QSlider(Qt.Orientation.Horizontal)
        self._blend_luma_min_slider.setRange(0, 100)
        self._blend_luma_min_slider.setValue(0)
        self._blend_luma_min_slider.setToolTip(
            "Pixels DARKER than this luma cutoff (0 – 100 %) become "
            "transparent before blending.  0 % = include every pixel "
            "down to pure black (no dark exclusion)."
        )
        self._blend_luma_min_slider.valueChanged.connect(
            self._on_blend_luma_min_slider,
        )
        dark_row.addWidget(self._blend_luma_min_slider, stretch=1)
        self._blend_luma_min_spin = QSpinBox()
        self._blend_luma_min_spin.setRange(0, 100)
        self._blend_luma_min_spin.setSuffix(" %")
        self._blend_luma_min_spin.setFixedWidth(70)
        self._blend_luma_min_spin.setValue(0)
        self._blend_luma_min_spin.valueChanged.connect(
            self._on_blend_luma_min_spin,
        )
        dark_row.addWidget(self._blend_luma_min_spin)
        blend_gl.addLayout(dark_row)

        light_row = QHBoxLayout()
        light_row.addWidget(QLabel("Light Cutoff:"))
        self._blend_luma_max_slider = QSlider(Qt.Orientation.Horizontal)
        self._blend_luma_max_slider.setRange(0, 100)
        self._blend_luma_max_slider.setValue(100)
        self._blend_luma_max_slider.setToolTip(
            "Pixels BRIGHTER than this luma cutoff (0 – 100 %) become "
            "transparent before blending.  100 % = include every pixel "
            "up to pure white (no light exclusion)."
        )
        self._blend_luma_max_slider.valueChanged.connect(
            self._on_blend_luma_max_slider,
        )
        light_row.addWidget(self._blend_luma_max_slider, stretch=1)
        self._blend_luma_max_spin = QSpinBox()
        self._blend_luma_max_spin.setRange(0, 100)
        self._blend_luma_max_spin.setSuffix(" %")
        self._blend_luma_max_spin.setFixedWidth(70)
        self._blend_luma_max_spin.setValue(100)
        self._blend_luma_max_spin.valueChanged.connect(
            self._on_blend_luma_max_spin,
        )
        light_row.addWidget(self._blend_luma_max_spin)
        blend_gl.addLayout(light_row)

        soft_row = QHBoxLayout()
        soft_row.addWidget(QLabel("Softness:"))
        self._blend_luma_soft_slider = QSlider(Qt.Orientation.Horizontal)
        self._blend_luma_soft_slider.setRange(0, 100)
        self._blend_luma_soft_slider.setValue(0)
        self._blend_luma_soft_slider.setToolTip(
            "Soft falloff width at both cutoffs (0 – 100 %).  0 = hard "
            "edge, higher values smooth the transition from excluded to "
            "fully blended pixels."
        )
        self._blend_luma_soft_slider.valueChanged.connect(
            self._on_blend_luma_soft_slider,
        )
        soft_row.addWidget(self._blend_luma_soft_slider, stretch=1)
        self._blend_luma_soft_spin = QSpinBox()
        self._blend_luma_soft_spin.setRange(0, 100)
        self._blend_luma_soft_spin.setSuffix(" %")
        self._blend_luma_soft_spin.setFixedWidth(70)
        self._blend_luma_soft_spin.setValue(0)
        self._blend_luma_soft_spin.valueChanged.connect(
            self._on_blend_luma_soft_spin,
        )
        soft_row.addWidget(self._blend_luma_soft_spin)
        blend_gl.addLayout(soft_row)

        # Bake button — flattens the current blend result into a NEW
        # Image Layer above this one (sets blend_mode="normal" on the
        # baked layer, hides the source so it does not render twice).
        self._bake_blend_btn = QPushButton("Bake Blend to New Layer")
        self._bake_blend_btn.setToolTip(
            "Render the live blend result (image + current composite "
            "below) into a flat Image Layer placed directly above this "
            "one.  The source image is hidden (not deleted).  Undoable."
        )
        self._bake_blend_btn.clicked.connect(self._on_bake_blend)
        blend_gl.addWidget(self._bake_blend_btn)

        layout.addWidget(self._blend_group)
        self._sync_blend_mode_from_layer()

        # ===== Eraser group (visible only in Erase mode) =====
        self._eraser_group = QGroupBox("Eraser")
        eraser_gl = QVBoxLayout(self._eraser_group)
        eraser_gl.setContentsMargins(6, 4, 6, 4)
        eraser_gl.setSpacing(4)

        erase_size_row = QHBoxLayout()
        erase_size_row.addWidget(QLabel("Size:"))
        self._erase_size_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_size_slider.setRange(1, 300)
        self._erase_size_slider.setValue(int(tool.erase_brush_size))
        self._erase_size_slider.setToolTip("Eraser brush diameter (1–300 px); Ctrl+drag on canvas to resize")
        self._erase_size_slider.valueChanged.connect(self._on_erase_size_slider)
        erase_size_row.addWidget(self._erase_size_slider, stretch=1)

        self._erase_size_spin = QSpinBox()
        self._erase_size_spin.setRange(1, 300)
        self._erase_size_spin.setSuffix(" px")
        self._erase_size_spin.setValue(int(tool.erase_brush_size))
        self._erase_size_spin.setFixedWidth(70)
        self._erase_size_spin.setToolTip("Eraser brush diameter (1–300 px)")
        self._erase_size_spin.valueChanged.connect(self._on_erase_size_spin)
        erase_size_row.addWidget(self._erase_size_spin)
        eraser_gl.addLayout(erase_size_row)

        # Hardness controls the soft falloff of the eraser brush — at
        # 100 % the brush is a sharp circle, lower values fade the
        # edge so the erase looks gradual.  Only the NEW world-mask
        # erase path (tile mode + any layer that has started a new
        # erase stroke after this feature shipped) honours this; the
        # legacy image-pixel erase path always behaves like 100 %.
        erase_hard_row = QHBoxLayout()
        erase_hard_row.addWidget(QLabel("Hardness:"))
        self._erase_hard_slider = QSlider(Qt.Orientation.Horizontal)
        self._erase_hard_slider.setRange(0, 100)
        self._erase_hard_slider.setValue(
            int(round(float(getattr(tool, "erase_hardness", 1.0)) * 100))
        )
        self._erase_hard_slider.setToolTip(
            "Eraser hardness (0 – 100 %).  100 % = sharp circular "
            "edge.  Lower values create a soft radial fade so the "
            "erase blends into the surroundings."
        )
        self._erase_hard_slider.valueChanged.connect(
            self._on_erase_hard_slider,
        )
        erase_hard_row.addWidget(self._erase_hard_slider, stretch=1)
        self._erase_hard_spin = QSpinBox()
        self._erase_hard_spin.setRange(0, 100)
        self._erase_hard_spin.setSuffix(" %")
        self._erase_hard_spin.setFixedWidth(70)
        self._erase_hard_spin.setValue(
            int(round(float(getattr(tool, "erase_hardness", 1.0)) * 100))
        )
        self._erase_hard_spin.setToolTip("Eraser hardness (0 – 100 %)")
        self._erase_hard_spin.valueChanged.connect(
            self._on_erase_hard_spin,
        )
        erase_hard_row.addWidget(self._erase_hard_spin)
        eraser_gl.addLayout(erase_hard_row)

        self._restore_image_btn = QPushButton("Restore Erase Mask")
        self._restore_image_btn.setToolTip(
            "Undo all erases on this layer by reloading the original "
            "image from disk (cannot be undone)"
        )
        self._restore_image_btn.clicked.connect(self._on_restore_image)
        eraser_gl.addWidget(self._restore_image_btn)

        self._eraser_group.setVisible(False)
        layout.addWidget(self._eraser_group)

        # Zoom + Morph widgets live INSIDE the Position group (see below).
        # The old separate "Zoom" group has been removed per user request —
        # Zoom and Morph are conceptually part of positioning anyway.
        # ``_bg_zoom_container`` is a QWidget wrapper so the lock toggle
        # can grey out Zoom + Morph together, exactly like the old
        # ``_bg_zoom_group`` did.
        self._bg_zoom_container = QWidget()
        zoom_gl = QVBoxLayout(self._bg_zoom_container)
        zoom_gl.setContentsMargins(0, 0, 0, 0)
        zoom_gl.setSpacing(4)

        zoom_layout = QHBoxLayout()
        zoom_layout.addWidget(QLabel("Zoom:"))
        self._bg_zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._bg_zoom_slider.setRange(1, 500)
        current_scale = bg_layer.scale if bg_layer else 1.0
        self._bg_zoom_slider.setValue(int(current_scale * 100))
        self._bg_zoom_slider.setToolTip("Scale factor for the background image (0.01–5.0×)")
        self._bg_zoom_slider.valueChanged.connect(self._on_bg_zoom_slider_changed)
        zoom_layout.addWidget(self._bg_zoom_slider, stretch=1)

        self._bg_zoom_spin = QDoubleSpinBox()
        self._bg_zoom_spin.setRange(0.01, 5.0)
        self._bg_zoom_spin.setSingleStep(0.01)
        self._bg_zoom_spin.setDecimals(3)
        self._bg_zoom_spin.setSuffix("x")
        self._bg_zoom_spin.setValue(current_scale)
        self._bg_zoom_spin.setToolTip("Scale factor for the background image (0.01–5.0×)")
        self._bg_zoom_spin.valueChanged.connect(self._on_bg_zoom_spin_changed)
        zoom_layout.addWidget(self._bg_zoom_spin)
        zoom_gl.addLayout(zoom_layout)

        # Corner-morph toggle: turns on the 4 draggable corner handles so the
        # user can skew / change the aspect ratio of the image.  While OFF
        # the image is rendered with uniform scale (standard behaviour); once
        # ON, dragging a handle warps the image via a projective transform.
        morph_row = QHBoxLayout()
        morph_row.setContentsMargins(0, 2, 0, 0)
        self._bg_morph_btn = QPushButton("Morph Corners")
        self._bg_morph_btn.setCheckable(True)
        self._bg_morph_btn.setToolTip(
            "Toggle corner-morph mode.  While active, 4 draggable handles "
            "appear at the image corners — drag any corner to skew the image "
            "or change its aspect ratio.  A projective warp is applied."
        )
        if bg_layer is not None:
            self._bg_morph_btn.setChecked(bool(bg_layer.morph_enabled))
        self._bg_morph_btn.toggled.connect(self._on_bg_morph_toggled)
        morph_row.addWidget(self._bg_morph_btn, stretch=1)
        self._bg_morph_reset_btn = QPushButton("Reset")
        self._bg_morph_reset_btn.setToolTip(
            "Snap the 4 morph corners back to a rectangle at the current "
            "offset + uniform scale."
        )
        self._bg_morph_reset_btn.clicked.connect(self._on_bg_morph_reset)
        morph_row.addWidget(self._bg_morph_reset_btn)
        zoom_gl.addLayout(morph_row)

        # Backwards-compat alias so existing lock/visibility code that
        # referenced ``_bg_zoom_group`` still works.
        self._bg_zoom_group = self._bg_zoom_container

        # ===== Opacity group =====
        opacity_group = QGroupBox("Opacity")
        opacity_gl = QVBoxLayout(opacity_group)
        opacity_gl.setContentsMargins(6, 4, 6, 4)
        opacity_gl.setSpacing(4)

        opacity_layout = QHBoxLayout()
        self._bg_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._bg_opacity_slider.setRange(0, 100)
        current_opacity = bg_layer.opacity if bg_layer else 1.0
        self._bg_opacity_slider.setValue(int(current_opacity * 100))
        self._bg_opacity_slider.setToolTip("Background image opacity (0–100 %)")
        self._bg_opacity_slider.valueChanged.connect(self._on_bg_opacity_slider_changed)
        opacity_layout.addWidget(self._bg_opacity_slider, stretch=1)

        self._bg_opacity_spin = QSpinBox()
        self._bg_opacity_spin.setRange(0, 100)
        self._bg_opacity_spin.setSuffix("%")
        self._bg_opacity_spin.setValue(int(round(current_opacity * 100)))
        self._bg_opacity_spin.setToolTip("Background image opacity (0 – 100%)")
        self._bg_opacity_spin.valueChanged.connect(self._on_bg_opacity_spin_changed)
        opacity_layout.addWidget(self._bg_opacity_spin)
        opacity_gl.addLayout(opacity_layout)

        self._bg_opacity_group = opacity_group
        layout.addWidget(opacity_group)

        # ===== Position group =====
        position_group = QGroupBox("Position")
        position_gl = QVBoxLayout(position_group)
        position_gl.setContentsMargins(6, 4, 6, 4)
        position_gl.setSpacing(4)

        # Zoom + Morph widgets at the top of the Position group.
        position_gl.addWidget(self._bg_zoom_container)

        self._bg_lock_cb = QCheckBox("Lock Position && Zoom")
        # Initial checked state follows the ACTIVE image layer's stored
        # ``locked`` flag so the UI reopens with the same setting the
        # layer was last saved with.  Falls back to the tool's own
        # ``locked`` for the no-layer case.
        _initial_locked = (
            bool(bg_layer.locked) if bg_layer is not None else bool(tool.locked)
        )
        self._bg_lock_cb.setChecked(_initial_locked)
        self._bg_lock_cb.setToolTip("Prevent accidental moves or rescaling of this image layer")
        self._bg_lock_cb.toggled.connect(self._on_bg_lock_toggled)
        position_gl.addWidget(self._bg_lock_cb)

        self._clip_cb = QCheckBox("Cut at Edges")
        self._clip_cb.setToolTip(
            "Clip the image to the outer boundary of the hex grid"
        )
        self._clip_cb.setChecked(bg_layer.clip_to_grid if bg_layer else False)
        self._clip_cb.toggled.connect(self._on_clip_toggled)
        position_gl.addWidget(self._clip_cb)

        self._bg_reset_btn = QPushButton("Reset Position")
        self._bg_reset_btn.setToolTip("Reset image position and scale to defaults (cannot be undone)")
        self._bg_reset_btn.clicked.connect(self._on_bg_reset_position)
        position_gl.addWidget(self._bg_reset_btn)

        # Align corner to hex grid
        position_gl.addWidget(QLabel("Align Corner to Grid:"))
        align_row1 = QHBoxLayout()
        self._align_tl_btn = QPushButton("↖ TL")
        self._align_tl_btn.setToolTip("Align top-left corner of the image to the top-left of the hex grid")
        self._align_tr_btn = QPushButton("↗ TR")
        self._align_tr_btn.setToolTip("Align top-right corner of the image to the top-right of the hex grid")
        align_row1.addWidget(self._align_tl_btn)
        align_row1.addWidget(self._align_tr_btn)
        position_gl.addLayout(align_row1)

        align_row2 = QHBoxLayout()
        self._align_bl_btn = QPushButton("↙ BL")
        self._align_bl_btn.setToolTip("Align bottom-left corner of the image to the bottom-left of the hex grid")
        self._align_br_btn = QPushButton("↘ BR")
        self._align_br_btn.setToolTip("Align bottom-right corner of the image to the bottom-right of the hex grid")
        align_row2.addWidget(self._align_bl_btn)
        align_row2.addWidget(self._align_br_btn)
        position_gl.addLayout(align_row2)

        self._align_tl_btn.clicked.connect(lambda: self._on_align_corner("tl"))
        self._align_tr_btn.clicked.connect(lambda: self._on_align_corner("tr"))
        self._align_bl_btn.clicked.connect(lambda: self._on_align_corner("bl"))
        self._align_br_btn.clicked.connect(lambda: self._on_align_corner("br"))

        # Copy / Paste transform
        copy_paste_row = QHBoxLayout()
        self._copy_transform_btn = QPushButton("Copy Transform")
        self._copy_transform_btn.setToolTip(
            "Copy position, zoom AND morph corners of this layer to the "
            "clipboard"
        )
        self._copy_transform_btn.clicked.connect(self._on_copy_transform)
        copy_paste_row.addWidget(self._copy_transform_btn)

        self._paste_transform_btn = QPushButton("Paste Transform")
        self._paste_transform_btn.setToolTip(
            "Apply the copied position, zoom AND morph corners to this "
            "layer (overwrites the target's current morph corners; "
            "clears them if the source had none)"
        )
        self._paste_transform_btn.clicked.connect(self._on_paste_transform)
        copy_paste_row.addWidget(self._paste_transform_btn)
        position_gl.addLayout(copy_paste_row)

        self._bg_position_group = position_group
        layout.addWidget(position_group)

        # Apply initial lock state
        self._set_bg_lock_state(tool.locked)

        # Track anchor corner for zoom
        self._zoom_anchor: str | None = None
        tool._on_offset_changed = self._on_image_dragged
        tool._on_erase_size_changed = self._sync_erase_size

        # Keep Mode buttons + erase-size slider in sync when the tool
        # toggles mode via E / [ / ] keys.
        tool._mode_changed_cb = self._sync_mode_from_tool

        return widget

    def _sync_mode_from_tool(self) -> None:
        if not self._bg_tool:
            return
        btn_id = 1 if self._bg_tool.edit_mode == "erase" else 0
        self._bg_mode_group.blockSignals(True)
        btn = self._bg_mode_group.button(btn_id)
        if btn:
            btn.setChecked(True)
        self._bg_mode_group.blockSignals(False)
        try:
            self._sync_erase_size(self._bg_tool.erase_brush_size)
        except Exception:
            pass
        self.dock._tool_manager.notify_cursor_changed()

    def sync_from_layer(self) -> None:
        """Sync background options UI with the current active background layer."""
        if self._bg_tool is None:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer:
            import os
            if bg_layer.has_edits and bg_layer.edited_image_path:  # L22: use public property
                label = os.path.basename(bg_layer.edited_image_path) + " (edited)"
            elif bg_layer.image_path:
                label = os.path.basename(bg_layer.image_path)
            else:
                label = "No image loaded"
            self._bg_filename_label.setText(label)
            self._clip_cb.blockSignals(True)
            self._clip_cb.setChecked(bg_layer.clip_to_grid)
            self._clip_cb.blockSignals(False)
            if hasattr(self, "_tile_cb"):
                self._tile_cb.blockSignals(True)
                self._tile_cb.setChecked(bool(bg_layer.tile_enabled))
                self._tile_cb.blockSignals(False)
            self._sync_clip_cb_enabled()
            # Sync Lock-Position-and-Zoom from the per-layer persisted state.
            if hasattr(self, "_bg_lock_cb"):
                self._bg_lock_cb.blockSignals(True)
                self._bg_lock_cb.setChecked(bool(bg_layer.locked))
                self._bg_lock_cb.blockSignals(False)
                self._bg_tool.locked = bool(bg_layer.locked)
                self._set_bg_lock_state(bool(bg_layer.locked))
            self._sync_bg_zoom(bg_layer.scale)
            self._sync_bg_opacity(bg_layer.opacity)
        else:
            self._bg_filename_label.setText("No image loaded")
            self._clip_cb.blockSignals(True)
            self._clip_cb.setChecked(False)
            self._clip_cb.blockSignals(False)
            if hasattr(self, "_tile_cb"):
                self._tile_cb.blockSignals(True)
                self._tile_cb.setChecked(False)
                self._tile_cb.blockSignals(False)
            self._sync_clip_cb_enabled()
            self._sync_bg_zoom(1.0)
            self._sync_bg_opacity(1.0)
        self._update_merge_button()
        self._sync_blend_mode_from_layer()

    def close_sidebar(self) -> None:
        """Close the edit dialog if open (called when tool is deactivated)."""
        if self._edit_dialog is not None and self._edit_dialog.isVisible():
            self._edit_dialog.close()

    # ------------------------------------------------------------------
    # Edit Image dialog
    # ------------------------------------------------------------------

    def _build_composite_image(self, bg_layer):
        """Flatten all visible layers (except bg_layer) into a single QPixmap.

        Returns (QPixmap, QPointF) tuple where QPointF is the world-space
        origin of the composite, or (None, None) if nothing to render.
        """
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QImage, QPainter, QPixmap

        project = self._bg_tool._project
        config = project.grid_config
        bounds = config.get_map_pixel_bounds()
        if bounds.isEmpty():
            return None, None

        # Limit to reasonable size
        w = min(int(bounds.width()), 4096)
        h = min(int(bounds.height()), 4096)
        if w <= 0 or h <= 0:
            return None, None

        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        layout = config.create_layout()

        p = QPainter(img)
        # Scale if bounds are larger than limit
        sx = w / bounds.width()
        sy = h / bounds.height()
        if sx < 1.0 or sy < 1.0:
            scale = min(sx, sy)
            p.scale(scale, scale)
        p.translate(-bounds.x(), -bounds.y())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        view = QRectF(bounds.x(), bounds.y(), bounds.width(), bounds.height())
        grid_clip = config.get_grid_clip_path()
        from app.layers.background_layer import BackgroundImageLayer
        for layer in project.layer_stack:
            if layer is bg_layer or not layer.visible:
                continue
            try:
                p.save()
                p.setOpacity(layer.opacity)
                # Clip other image layers to grid boundary
                if isinstance(layer, BackgroundImageLayer):
                    p.setClipPath(grid_clip)
                layer.paint(p, view, layout)
                p.restore()
            except Exception:
                p.restore()
        p.end()

        origin = QPointF(bounds.x(), bounds.y())
        return QPixmap.fromImage(img), origin

    def _on_edit_image(self) -> None:
        """Open the image editor dialog (or raise if already open)."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            QMessageBox.information(
                self.dock, "Edit Image", "Please load an image first."
            )
            return
        main_win = self.dock.window()
        if hasattr(main_win, "ensure_project_saved_for_image_op"):
            if not main_win.ensure_project_saved_for_image_op("Edit Image"):
                return

        from app.panels.background_edit_dialog import BackgroundEditDialog

        if self._edit_dialog is None or not self._edit_dialog.isVisible():
            project = self._bg_tool._project
            composite, composite_origin = self._build_composite_image(bg_layer)

            self._edit_dialog = BackgroundEditDialog(
                bg_layer,
                self._bg_tool._command_stack,
                self.dock.window(),
                grid_config=project.grid_config,
                grid_renderer=project.grid_renderer,
                composite_image=composite,
                composite_origin=composite_origin,
            )
            self._edit_dialog.apply_to_new_layer.connect(
                self._on_apply_to_new_layer,
            )
            # Sync lock/clip UI to the active layer's state (which may
            # be the source after Apply, or the newly-created layer
            # after Apply-to-New-Layer — the latter inherits source's
            # lock/clip via ApplyToNewLayerCommand).  NO FORCE — the
            # user's chosen toggles are preserved.
            self._edit_dialog.accepted.connect(self._sync_after_image_op)
            self._edit_dialog.show()
        else:
            self._edit_dialog.raise_()
            self._edit_dialog.activateWindow()

    def _on_apply_to_new_layer(self, image: 'QImage') -> None:
        """Handle 'Apply to New Layer' from the edit dialog."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        from app.commands.background_commands import ApplyToNewLayerCommand
        cmd = ApplyToNewLayerCommand(
            self._bg_tool._project.layer_stack,
            bg_layer,
            image,
        )
        self._bg_tool._command_stack.execute(cmd)

    # ------------------------------------------------------------------
    # Define Hexgrid
    # ------------------------------------------------------------------

    def _on_snap_image_toggled(self, checked: bool) -> None:
        """Enable/disable snap-to-hex for image movement.

        Requires the image to have been fitted via Define Hexgrid first
        (stores a per-image hex anchor pixel).  Otherwise a hint is shown.
        """
        tool = self._bg_tool
        if tool is None:
            return
        if checked:
            bg_layer = tool.find_background_layer()
            if bg_layer is None or bg_layer.hex_anchor_px is None:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.information(
                    self.dock, "Snap image hex to map",
                    "Run 'Define Hexgrid' first so the app knows which "
                    "pixel of your image is a hex center. Only then can "
                    "snap-to-hex align the image correctly.",
                )
                self._snap_image_cb.blockSignals(True)
                self._snap_image_cb.setChecked(False)
                self._snap_image_cb.blockSignals(False)
                return
        tool.snap_image_to_hex = bool(checked)
        # Snap immediately once so the current position aligns
        if checked:
            tool._snap_image_offset()

    def _on_define_hexgrid_toggled(self, checked: bool) -> None:
        """Enter/exit the 3-point hex-corner picker on the canvas."""
        tool = self._bg_tool
        if tool is None:
            return
        bg_layer = tool.find_background_layer()
        if checked and (bg_layer is None or not bg_layer.has_image()):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self.dock, "Define Hexgrid",
                "Load an image first.",
            )
            self._define_hexgrid_btn.blockSignals(True)
            self._define_hexgrid_btn.setChecked(False)
            self._define_hexgrid_btn.blockSignals(False)
            return
        if checked:
            tool.start_define_hexgrid()
            self._define_hint_label.setVisible(True)
            # Give the canvas keyboard focus so Escape reaches the tool.
            canvas = self.dock.window()._canvas \
                if hasattr(self.dock.window(), "_canvas") else None
            if canvas is not None:
                canvas.setFocus()
        else:
            tool.cancel_define_hexgrid()
            self._define_hint_label.setVisible(False)
        # Notify canvas to redraw so overlay updates immediately
        self.dock._tool_manager.notify_cursor_changed()

    def _on_hexgrid_cancelled(self) -> None:
        """Tool-side cancel (e.g. Escape press): un-check the button + hide hint."""
        self._define_hint_label.setVisible(False)
        self._define_hexgrid_btn.blockSignals(True)
        self._define_hexgrid_btn.setChecked(False)
        self._define_hexgrid_btn.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def _on_hexgrid_defined(self, center, radius_world: float, orientation: str) -> None:
        """Callback from BackgroundTool after 3 corners were clicked.

        Scales the image so its hex size (=`radius_world`) matches the app's
        grid hex size, shifts the image so the clicked hex center falls on
        the nearest app-hex center, and stores the anchor pixel + detected
        image hex orientation for later use by "Snap image hex to map".
        """
        from PySide6.QtWidgets import QMessageBox
        from app.commands.background_commands import SetImageTransformCommand
        from app.hex.hex_math import hex_to_pixel, pixel_to_hex

        tool = self._bg_tool
        bg_layer = tool.find_background_layer()
        if bg_layer is None or not bg_layer.has_image():
            self._define_hexgrid_btn.setChecked(False)
            return

        if radius_world <= 1e-6:
            QMessageBox.warning(
                self.dock, "Define Hexgrid",
                "The 3 points are collinear or too close together. "
                "Please pick 3 distinct hex corners.",
            )
            self._define_hexgrid_btn.setChecked(False)
            return

        project = tool._project

        target_hex_size = float(project.grid_config.hex_size)
        scale_factor = target_hex_size / radius_world

        old_scale = float(bg_layer.scale)
        old_ox = float(bg_layer.offset_x)
        old_oy = float(bg_layer.offset_y)
        new_scale = old_scale * scale_factor

        # Position: keep the clicked hex CENTER, but snap it to the nearest
        # app-hex center so the image aligns with the grid.
        cx, cy = center.x(), center.y()

        layout = project.grid_config.create_layout()
        nearest = pixel_to_hex(layout, cx, cy)
        tcx, tcy = hex_to_pixel(layout, nearest)

        # Required new offset so image pixel at old world (cx, cy)
        # ends up at world (tcx, tcy) at the new scale.
        new_ox = tcx - (cx - old_ox) * scale_factor
        new_oy = tcy - (cy - old_oy) * scale_factor

        # Convert the clicked hex center (world coords, in the OLD frame)
        # into IMAGE pixel coords — this is the persistent anchor.
        anchor_px = ((cx - old_ox) / old_scale, (cy - old_oy) / old_scale)

        cmd = SetImageTransformCommand(
            bg_layer, new_scale, new_ox, new_oy,
            new_anchor_px=anchor_px,
            new_anchor_orientation=orientation,
            description="Fit Image to Hexgrid",
        )
        tool._command_stack.execute(cmd)

        # Update UI widgets that mirror scale/offset
        self._bg_zoom_slider.blockSignals(True)
        self._bg_zoom_slider.setValue(int(max(1, min(500, round(new_scale * 100)))))
        self._bg_zoom_slider.blockSignals(False)
        if hasattr(self, "_bg_zoom_spin"):
            self._bg_zoom_spin.blockSignals(True)
            self._bg_zoom_spin.setValue(new_scale)
            self._bg_zoom_spin.blockSignals(False)

        self._define_hint_label.setVisible(False)
        self._define_hexgrid_btn.blockSignals(True)
        self._define_hexgrid_btn.setChecked(False)
        self._define_hexgrid_btn.blockSignals(False)

        # Warn if the detected image hex orientation differs from the map.
        map_orientation = project.grid_config.orientation
        warning = ""
        if orientation and orientation != map_orientation:
            warning = (
                f"\n\n⚠ Warning: the image appears to have "
                f"{orientation}-top hexes, but the map is configured as "
                f"{map_orientation}-top. Snap-to-hex alignment will not "
                f"work correctly. Either rotate the image or change the "
                f"map orientation in Map Settings."
            )

        QMessageBox.information(
            self.dock, "Define Hexgrid",
            f"Image fitted to grid.\n\n"
            f"Detected hex radius on image: {radius_world / old_scale:.1f} px\n"
            f"Detected image orientation: {orientation}-top\n"
            f"New image scale: {new_scale:.3f}× "
            f"(was {old_scale:.3f}×)"
            + warning,
        )

    # ------------------------------------------------------------------
    # Image load
    # ------------------------------------------------------------------

    def _on_load_bg_image(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self.dock, "Load Background Image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp);;All Files (*)"
        )
        if not path:
            return

        if self._bg_tool.load_image(path):
            import os
            self._bg_filename_label.setText(os.path.basename(path))
            bg_layer = self._bg_tool.find_background_layer()
            if bg_layer:
                self._sync_bg_opacity(bg_layer.opacity)
                self._sync_bg_zoom(bg_layer.scale)
        else:
            QMessageBox.warning(self.dock, "Error", "Failed to load image.")

    # --- Background lock ---

    def _apply_lock_and_clip(self) -> None:
        """Lock position and enable clip_to_grid after image operations
        where the user clearly wants the new composite pinned (Merge
        Down).  For Edit-Image Apply / Apply-to-New-Layer, use
        ``_sync_after_image_op`` instead — it preserves whatever
        lock/clip state the source layer already had."""
        self._bg_tool.locked = True
        self._bg_lock_cb.blockSignals(True)
        self._bg_lock_cb.setChecked(True)
        self._bg_lock_cb.blockSignals(False)
        self._set_bg_lock_state(True)
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer:
            bg_layer.clip_to_grid = True
            self._clip_cb.blockSignals(True)
            self._clip_cb.setChecked(True)
            self._clip_cb.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def _sync_after_image_op(self) -> None:
        """Refresh the tool + UI state after an image operation to match
        the active layer's CURRENT lock / clip state — no force.

        Used after Edit-Image Apply / Apply-to-New-Layer so the source
        layer's existing toggles (or the newly inherited ones on the
        just-created layer) are reflected in the UI without silently
        turning Lock / Clip on when the user had them off.
        """
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is None:
            return
        locked = bool(getattr(bg_layer, "locked", False))
        clip = bool(getattr(bg_layer, "clip_to_grid", False))
        self._bg_tool.locked = locked
        self._bg_lock_cb.blockSignals(True)
        self._bg_lock_cb.setChecked(locked)
        self._bg_lock_cb.blockSignals(False)
        self._set_bg_lock_state(locked)
        self._clip_cb.blockSignals(True)
        self._clip_cb.setChecked(clip)
        self._clip_cb.blockSignals(False)
        self.dock._tool_manager.notify_cursor_changed()

    def _on_bg_lock_toggled(self, checked: bool):
        self._bg_tool.locked = checked
        # Persist the lock state on the LAYER so it survives save/load.
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is not None:
            bg_layer.locked = bool(checked)
        self._set_bg_lock_state(checked)
        # Locking disables all position/zoom edits including corner-morph.
        # If morph was active, flip it off so dragging a handle on the canvas
        # can no longer modify the image.
        if checked and self._bg_morph_btn.isChecked():
            self._bg_morph_btn.blockSignals(True)
            self._bg_morph_btn.setChecked(False)
            self._bg_morph_btn.blockSignals(False)
            bg_layer = self._bg_tool.find_background_layer()
            if bg_layer is not None:
                from app.commands.background_commands import SetMorphEnabledCommand
                cmd = SetMorphEnabledCommand(bg_layer, False)
                self._bg_tool._command_stack.execute(cmd)
                if self._bg_tool.edit_mode == "morph":
                    self._bg_tool.edit_mode = "move"
                self._bg_tool._project.layer_stack.layers_changed.emit()
        self.dock._tool_manager.notify_cursor_changed()

    def _set_bg_lock_state(self, locked: bool):
        self._bg_zoom_group.setEnabled(not locked)
        self._bg_reset_btn.setEnabled(not locked)
        self._paste_transform_btn.setEnabled(not locked)
        for btn in (self._align_tl_btn, self._align_tr_btn,
                    self._align_bl_btn, self._align_br_btn):
            btn.setEnabled(not locked)
        # Erase mode is EXPLICITLY allowed while locked: erase only touches
        # the layer's alpha pixels, never its position / scale / rotation,
        # so the lock (which protects against accidental re-positioning) is
        # not violated.  The user asked to stay in erase while locked.
        self._bg_mode_erase_btn.setEnabled(True)
        self._eraser_group.setEnabled(True)

        # Lock also freezes the Morph warp: hide the corner handles, flip
        # the Morph Corners toggle off, and bump the tool out of morph
        # edit mode — but KEEP the custom morph_corners so the warped
        # view stays intact (just non-editable).
        if locked and self._bg_tool is not None:
            bg_layer = self._bg_tool.find_background_layer()
            if bg_layer is not None and bg_layer.morph_enabled:
                from app.commands.background_commands import SetMorphEnabledCommand
                cmd = SetMorphEnabledCommand(bg_layer, False)
                self._bg_tool._command_stack.execute(cmd)
                self._bg_morph_btn.blockSignals(True)
                self._bg_morph_btn.setChecked(False)
                self._bg_morph_btn.blockSignals(False)
                if self._bg_tool.edit_mode == "morph":
                    self._bg_tool.edit_mode = "move"
                self._bg_tool._project.layer_stack.layers_changed.emit()

    # --- Mode switching ---

    def _on_bg_mode_changed(self, button_id: int, checked: bool) -> None:
        if not checked or not self._bg_tool:
            return
        is_erase = button_id == 1
        if is_erase:
            self._bg_tool.set_edit_mode("erase")
        else:
            self._bg_tool.set_edit_mode("move")
        # In erase mode: only show Mode + Eraser groups
        self._eraser_group.setVisible(is_erase)
        self._bg_image_group.setVisible(not is_erase)
        if hasattr(self, "_bg_edit_group"):
            self._bg_edit_group.setVisible(not is_erase)
        self._merge_group.setVisible(not is_erase)
        if hasattr(self, "_blend_group"):
            self._blend_group.setVisible(not is_erase)
        self._bg_zoom_group.setVisible(not is_erase)
        self._bg_opacity_group.setVisible(not is_erase)
        self._bg_position_group.setVisible(not is_erase)
        self._hexgrid_group.setVisible(not is_erase)
        self.dock._tool_manager.notify_cursor_changed()
        try:
            self.sync_from_layer()
        except Exception:
            pass

    # --- Eraser controls ---

    def _on_erase_size_slider(self, value: int) -> None:
        if self._bg_tool:
            self._bg_tool.erase_brush_size = float(value)
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(value)
        self._erase_size_spin.blockSignals(False)

    def _on_erase_size_spin(self, value: int) -> None:
        if self._bg_tool:
            self._bg_tool.erase_brush_size = float(value)
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(value)
        self._erase_size_slider.blockSignals(False)

    def _on_erase_hard_slider(self, value: int) -> None:
        if self._bg_tool:
            self._bg_tool.erase_hardness = float(value) / 100.0
        self._erase_hard_spin.blockSignals(True)
        self._erase_hard_spin.setValue(value)
        self._erase_hard_spin.blockSignals(False)

    def _on_erase_hard_spin(self, value: int) -> None:
        if self._bg_tool:
            self._bg_tool.erase_hardness = float(value) / 100.0
        self._erase_hard_slider.blockSignals(True)
        self._erase_hard_slider.setValue(value)
        self._erase_hard_slider.blockSignals(False)

    def _sync_erase_size(self, new_size: float) -> None:
        """Called by BackgroundTool after Ctrl+drag adjusts brush size."""
        value = max(5, min(300, round(new_size)))
        self._erase_size_slider.blockSignals(True)
        self._erase_size_slider.setValue(value)
        self._erase_size_slider.blockSignals(False)
        self._erase_size_spin.blockSignals(True)
        self._erase_size_spin.setValue(value)
        self._erase_size_spin.blockSignals(False)

    def _on_restore_image(self) -> None:
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer or not bg_layer.image_path:
            QMessageBox.information(
                self.dock, "Restore Image",
                "No original image path recorded.",
            )
            return
        reply = QMessageBox.question(
            self.dock, "Restore Image",
            "Reload original image from disk?\n"
            "All edits (paint strokes, erasing) will be permanently lost.\n"
            "This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if not self._bg_tool.restore_from_disk():
            QMessageBox.warning(
                self.dock, "Restore Image",
                "Failed to reload image from disk.",
            )
        else:
            self.sync_from_layer()

    # --- Background zoom ---

    def _on_bg_zoom_slider_changed(self, value: int):
        scale = value / 100.0
        self._bg_zoom_spin.blockSignals(True)
        self._bg_zoom_spin.setValue(scale)
        self._bg_zoom_spin.blockSignals(False)
        self._apply_bg_zoom(scale)

    def _on_bg_zoom_spin_changed(self, value: float):
        self._bg_zoom_slider.blockSignals(True)
        self._bg_zoom_slider.setValue(int(value * 100))
        self._bg_zoom_slider.blockSignals(False)
        self._apply_bg_zoom(value)

    def _apply_bg_zoom(self, scale: float):
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer:
            bg_layer.scale = scale
            if self._zoom_anchor:
                self._recalculate_anchor_offset(bg_layer)
            bg_layer.mark_dirty()
            self._bg_tool._project.layer_stack.layers_changed.emit()

    def _sync_bg_zoom(self, scale: float):
        self._bg_zoom_slider.blockSignals(True)
        self._bg_zoom_slider.setValue(int(scale * 100))
        self._bg_zoom_slider.blockSignals(False)
        self._bg_zoom_spin.blockSignals(True)
        self._bg_zoom_spin.setValue(scale)
        self._bg_zoom_spin.blockSignals(False)

    # --- Corner morph ---

    def _on_bg_morph_toggled(self, checked: bool):
        """Enable / disable the Morph edit mode: shows handles, switches
        tool out of plain Move so drags target edges instead of the whole
        image.  Blocked while the layer is locked."""
        from app.commands.background_commands import SetMorphEnabledCommand
        bg_layer = self._bg_tool.find_background_layer()
        if (bg_layer is None or not bg_layer.has_image()
                or self._bg_tool.locked):
            # Locked or no image: revert the toggle so the button stays off.
            self._bg_morph_btn.blockSignals(True)
            self._bg_morph_btn.setChecked(False)
            self._bg_morph_btn.blockSignals(False)
            return
        cmd = SetMorphEnabledCommand(bg_layer, checked)
        self._bg_tool._command_stack.execute(cmd)
        self._bg_tool.edit_mode = "morph" if checked else "move"
        self._bg_tool._project.layer_stack.layers_changed.emit()

    def _on_bg_morph_reset(self):
        """Snap morph corners back to the plain rectangle."""
        from app.commands.background_commands import SetMorphCornersCommand
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is None or not bg_layer.has_image():
            return
        default = bg_layer._default_morph_corners()
        if default is None:
            return
        cmd = SetMorphCornersCommand(
            bg_layer, default, description="Reset Morph Corners",
        )
        self._bg_tool._command_stack.execute(cmd)
        self._bg_tool._project.layer_stack.layers_changed.emit()

    # --- Background opacity ---

    def _on_bg_opacity_slider_changed(self, value: int):
        opacity = value / 100.0
        self._bg_opacity_spin.blockSignals(True)
        self._bg_opacity_spin.setValue(value)
        self._bg_opacity_spin.blockSignals(False)
        self._apply_bg_opacity(opacity)

    def _on_bg_opacity_spin_changed(self, value: int):
        self._bg_opacity_slider.blockSignals(True)
        self._bg_opacity_slider.setValue(value)
        self._bg_opacity_slider.blockSignals(False)
        self._apply_bg_opacity(value / 100.0)

    def _apply_bg_opacity(self, opacity: float):
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer:
            bg_layer.opacity = opacity
            bg_layer.mark_dirty()
            self._bg_tool._project.layer_stack.layers_changed.emit()

    def _sync_bg_opacity(self, opacity: float):
        self._bg_opacity_slider.blockSignals(True)
        self._bg_opacity_slider.setValue(int(opacity * 100))
        self._bg_opacity_slider.blockSignals(False)
        self._bg_opacity_spin.blockSignals(True)
        self._bg_opacity_spin.setValue(int(round(opacity * 100)))
        self._bg_opacity_spin.blockSignals(False)

    # --- Background position ---

    def _on_bg_reset_position(self):
        reply = QMessageBox.question(
            self.dock, "Reset Position",
            "Reset position and zoom to default?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._zoom_anchor = None
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer:
            bg_layer.offset_x = 0.0
            bg_layer.offset_y = 0.0
            bg_layer.scale = 1.0  # M12: also reset scale (dialog says "position and zoom")
            self._sync_bg_zoom(1.0)
            bg_layer.mark_dirty()
            self._bg_tool._project.layer_stack.layers_changed.emit()

    def _get_tight_grid_bounds(self) -> QRectF:
        config = self._bg_tool._project.grid_config
        layout = config.create_layout()
        min_x = min_y = float('inf')
        max_x = max_y = float('-inf')
        for h in config.get_all_hexes():
            for vx, vy in hex_corners(layout, h):
                if vx < min_x: min_x = vx
                if vy < min_y: min_y = vy
                if vx > max_x: max_x = vx
                if vy > max_y: max_y = vy
        if min_x == float('inf'):
            return QRectF()
        return QRectF(min_x, min_y, max_x - min_x, max_y - min_y)

    def _recalculate_anchor_offset(self, bg_layer) -> None:
        if not self._zoom_anchor or not bg_layer.has_image():
            return
        bounds = self._get_tight_grid_bounds()
        if bounds.isEmpty():
            return
        # Visible image extents.  For a plain uniform-scaled image this is
        # just (offset_x, offset_y, w*scale, h*scale); after a morph warp
        # the visible footprint is the bbox of the four morph corners, so
        # we align THAT bbox to the grid, not the pre-morph rectangle.
        if bg_layer.has_custom_morph():
            corners = bg_layer.get_morph_corners() or []
            xs = [p[0] for p in corners]
            ys = [p[1] for p in corners]
            img_left, img_top = min(xs), min(ys)
            img_right, img_bottom = max(xs), max(ys)
        else:
            img_left, img_top = bg_layer.offset_x, bg_layer.offset_y
            img_right = img_left + bg_layer.image_width() * bg_layer.scale
            img_bottom = img_top + bg_layer.image_height() * bg_layer.scale

        if self._zoom_anchor == "tl":
            target_x, target_y = bounds.left(), bounds.top()
            anchor_x, anchor_y = img_left, img_top
        elif self._zoom_anchor == "tr":
            target_x, target_y = bounds.right(), bounds.top()
            anchor_x, anchor_y = img_right, img_top
        elif self._zoom_anchor == "bl":
            target_x, target_y = bounds.left(), bounds.bottom()
            anchor_x, anchor_y = img_left, img_bottom
        elif self._zoom_anchor == "br":
            target_x, target_y = bounds.right(), bounds.bottom()
            anchor_x, anchor_y = img_right, img_bottom
        else:
            return

        dx = target_x - anchor_x
        dy = target_y - anchor_y

        bg_layer.offset_x += dx
        bg_layer.offset_y += dy
        # Translate the warp quad by the same delta so the morph stays
        # intact and moves with the image (mirrors manual-drag behaviour).
        if bg_layer.has_custom_morph() and (dx or dy):
            bg_layer.morph_corners = [
                (x + dx, y + dy)
                for (x, y) in bg_layer.get_morph_corners()
            ]

    def _on_align_corner(self, corner: str) -> None:
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        self._zoom_anchor = corner
        self._recalculate_anchor_offset(bg_layer)
        bg_layer.mark_dirty()
        self._bg_tool._project.layer_stack.layers_changed.emit()

    def _on_image_dragged(self) -> None:
        self._zoom_anchor = None

    # --- Copy / Paste transform ---

    def _on_copy_transform(self) -> None:
        global _transform_clipboard
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            QMessageBox.information(self.dock, "Copy Transform", "No image layer active.")
            return
        # morph_corners is a mutable list — deep-copy so later edits to
        # the source don't mutate the clipboard state.  None means the
        # source has no custom morph (default rectangle); we store None
        # verbatim so paste can restore the target to its own default.
        src_morph = getattr(bg_layer, "morph_corners", None)
        morph_copy = (
            [tuple(c) for c in src_morph] if src_morph is not None else None
        )
        _transform_clipboard = {
            "offset_x": bg_layer.offset_x,
            "offset_y": bg_layer.offset_y,
            "scale":    bg_layer.scale,
            "morph_corners": morph_copy,
        }

    # ------------------------------------------------------------------
    # Merge Down
    # ------------------------------------------------------------------

    def _find_layer_below(self):
        """Return the layer directly below the active background layer, or None."""
        if not self._bg_tool:
            return None
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return None
        stack = self._bg_tool._project.layer_stack
        for i, lyr in enumerate(stack):
            if lyr is bg_layer and i > 0:
                return stack[i - 1]
        return None

    def _update_merge_button(self) -> None:
        """Enable the Merge Down button only when an Image layer exists below."""
        from app.layers.background_layer import BackgroundImageLayer
        below = self._find_layer_below()
        can_merge = isinstance(below, BackgroundImageLayer)
        self._merge_down_btn.setEnabled(can_merge)

    def _on_merge_down(self) -> None:
        """Merge active image layer onto the image layer directly below."""
        from app.layers.background_layer import BackgroundImageLayer
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        below = self._find_layer_below()
        if not isinstance(below, BackgroundImageLayer):
            return
        # Confirmation prompt — Merge Down overwrites the lower layer's
        # pixel data and deletes the upper layer.  The action IS undoable
        # but the result is still a destructive-looking change, so
        # double-check before running it (matches the UX pattern used by
        # the other destructive image ops like Edit Image).
        reply = QMessageBox.question(
            self.dock,
            "Merge Down",
            (
                f"Merge '{bg_layer.name}' onto '{below.name}'?\n\n"
                "The lower layer's pixel data will be overwritten with "
                "the composite, and the upper layer will be removed.  "
                "This action is undoable."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        main_win = self.dock.window()
        if hasattr(main_win, "ensure_project_saved_for_image_op"):
            if not main_win.ensure_project_saved_for_image_op("Merge Down"):
                return

        from app.commands.background_commands import MergeDownCommand
        cmd = MergeDownCommand(
            self._bg_tool._project.layer_stack,
            bg_layer,
            below,
        )
        self._bg_tool._command_stack.execute(cmd)
        self._apply_lock_and_clip()

    # ------------------------------------------------------------------
    # Affect Layer Below (blend mode)
    # ------------------------------------------------------------------

    def _sync_blend_mode_from_layer(self) -> None:
        """Pull blend_mode AND blend_strength from the currently active
        Image layer into the UI without triggering change handlers."""
        if not hasattr(self, "_blend_mode_combo"):
            return
        bg_layer = (
            self._bg_tool.find_background_layer()
            if self._bg_tool is not None else None
        )
        current = getattr(bg_layer, "blend_mode", "normal") if bg_layer else "normal"
        idx = self._blend_mode_combo.findData(current)
        if idx < 0:
            idx = 0
        self._blend_mode_combo.blockSignals(True)
        self._blend_mode_combo.setCurrentIndex(idx)
        self._blend_mode_combo.blockSignals(False)
        strength_pct = int(round(
            100 * float(getattr(bg_layer, "blend_strength", 1.0) if bg_layer else 1.0)
        ))
        if hasattr(self, "_blend_strength_slider"):
            self._blend_strength_slider.blockSignals(True)
            self._blend_strength_slider.setValue(strength_pct)
            self._blend_strength_slider.blockSignals(False)
        if hasattr(self, "_blend_strength_spin"):
            self._blend_strength_spin.blockSignals(True)
            self._blend_strength_spin.setValue(strength_pct)
            self._blend_strength_spin.blockSignals(False)
        # Blend-If luma sliders.
        if hasattr(self, "_blend_luma_min_slider"):
            lo = int(round(float(
                getattr(bg_layer, "blend_luma_min", 0.0) if bg_layer else 0.0,
            )))
            hi = int(round(float(
                getattr(bg_layer, "blend_luma_max", 100.0) if bg_layer else 100.0,
            )))
            soft = int(round(float(
                getattr(bg_layer, "blend_luma_feather", 0.0) if bg_layer else 0.0,
            )))
            for widget, val in (
                (self._blend_luma_min_slider, lo),
                (self._blend_luma_min_spin, lo),
                (self._blend_luma_max_slider, hi),
                (self._blend_luma_max_spin, hi),
                (self._blend_luma_soft_slider, soft),
                (self._blend_luma_soft_spin, soft),
            ):
                widget.blockSignals(True)
                widget.setValue(val)
                widget.blockSignals(False)
        self._update_bake_button_state()
        self._update_blend_strength_enabled()

    def _on_blend_mode_changed(self, _idx: int) -> None:
        """Push a SetBlendModeCommand for the current Image layer."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        new_mode = self._blend_mode_combo.currentData() or "normal"
        if new_mode == bg_layer.blend_mode:
            return
        from app.commands.background_commands import SetBlendModeCommand
        self._bg_tool._command_stack.execute(
            SetBlendModeCommand(bg_layer, new_mode),
        )
        self._update_bake_button_state()
        self._update_blend_strength_enabled()

    # --- Blend Strength ---------------------------------------------------

    def _update_blend_strength_enabled(self) -> None:
        """Strength only matters when blend mode is non-Normal."""
        if not hasattr(self, "_blend_strength_slider"):
            return
        bg_layer = (
            self._bg_tool.find_background_layer()
            if self._bg_tool is not None else None
        )
        enabled = bool(
            bg_layer is not None and bg_layer.blend_mode != "normal"
        )
        self._blend_strength_slider.setEnabled(enabled)
        self._blend_strength_spin.setEnabled(enabled)
        # Blend If sliders only matter in a non-Normal blend mode too.
        if hasattr(self, "_blend_luma_min_slider"):
            for w in (
                self._blend_luma_min_slider, self._blend_luma_min_spin,
                self._blend_luma_max_slider, self._blend_luma_max_spin,
                self._blend_luma_soft_slider, self._blend_luma_soft_spin,
            ):
                w.setEnabled(enabled)

    # --- Blend If (luma window) ---

    def _write_blend_luma(
        self, field: str, val: int, sibling_spin, sibling_slider,
    ) -> None:
        """Write a Blend-If luma slider value to the active layer.  Keeps
        the paired spin/slider in sync and forces a repaint.  No command
        dispatch — the masked pixmap cache is quickly rebuildable and
        users typically dial these in once per layer."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is None:
            return
        setattr(bg_layer, field, float(val))
        # Enforce min <= max invariant: if min slider overshoots max,
        # drag max along with it; same for max dropping below min.
        if field == "blend_luma_min" and bg_layer.blend_luma_min > bg_layer.blend_luma_max:
            bg_layer.blend_luma_max = bg_layer.blend_luma_min
            if hasattr(self, "_blend_luma_max_slider"):
                for w in (self._blend_luma_max_slider, self._blend_luma_max_spin):
                    w.blockSignals(True)
                    w.setValue(int(round(bg_layer.blend_luma_max)))
                    w.blockSignals(False)
        elif field == "blend_luma_max" and bg_layer.blend_luma_max < bg_layer.blend_luma_min:
            bg_layer.blend_luma_min = bg_layer.blend_luma_max
            if hasattr(self, "_blend_luma_min_slider"):
                for w in (self._blend_luma_min_slider, self._blend_luma_min_spin):
                    w.blockSignals(True)
                    w.setValue(int(round(bg_layer.blend_luma_min)))
                    w.blockSignals(False)
        sibling_spin.blockSignals(True)
        sibling_spin.setValue(val)
        sibling_spin.blockSignals(False)
        bg_layer.mark_dirty()
        self._bg_tool._project.layer_stack.layers_changed.emit()

    def _on_blend_luma_min_slider(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_min", val,
            self._blend_luma_min_spin, self._blend_luma_min_slider,
        )

    def _on_blend_luma_min_spin(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_min", val,
            self._blend_luma_min_slider, self._blend_luma_min_spin,
        )

    def _on_blend_luma_max_slider(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_max", val,
            self._blend_luma_max_spin, self._blend_luma_max_slider,
        )

    def _on_blend_luma_max_spin(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_max", val,
            self._blend_luma_max_slider, self._blend_luma_max_spin,
        )

    def _on_blend_luma_soft_slider(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_feather", val,
            self._blend_luma_soft_spin, self._blend_luma_soft_slider,
        )

    def _on_blend_luma_soft_spin(self, val: int) -> None:
        self._write_blend_luma(
            "blend_luma_feather", val,
            self._blend_luma_soft_slider, self._blend_luma_soft_spin,
        )

    def _ensure_blend_strength_debounce(self) -> None:
        if hasattr(self, "_blend_strength_timer"):
            return
        self._blend_strength_timer = QTimer(self.dock)
        self._blend_strength_timer.setSingleShot(True)
        self._blend_strength_timer.setInterval(200)
        self._blend_strength_timer.timeout.connect(self._fire_blend_strength)
        self._blend_strength_pending: float | None = None

    def _live_update_blend_strength(self, val: int) -> None:
        if not self._bg_tool:
            return
        self._ensure_blend_strength_debounce()
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is None:
            return
        # Capture the pre-drag value on the FIRST change so the final
        # undoable command can restore it.
        if not hasattr(self, "_blend_strength_pre_drag"):
            self._blend_strength_pre_drag = float(bg_layer.blend_strength)
        bg_layer.blend_strength = val / 100.0
        bg_layer.mark_dirty()
        self._blend_strength_pending = val / 100.0
        self._blend_strength_timer.start()

    def _on_blend_strength_slider(self, val: int) -> None:
        self._blend_strength_spin.blockSignals(True)
        self._blend_strength_spin.setValue(val)
        self._blend_strength_spin.blockSignals(False)
        self._live_update_blend_strength(val)

    def _on_blend_strength_spin(self, val: int) -> None:
        self._blend_strength_slider.blockSignals(True)
        self._blend_strength_slider.setValue(val)
        self._blend_strength_slider.blockSignals(False)
        self._live_update_blend_strength(val)

    def _fire_blend_strength(self) -> None:
        """Debounce timer fired — coalesce the whole drag into ONE undo
        step by pushing a single SetBlendStrengthCommand from the captured
        pre-drag value to the current (live-previewed) value."""
        if not self._bg_tool or self._blend_strength_pending is None:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if bg_layer is None:
            return
        new_val = float(self._blend_strength_pending)
        self._blend_strength_pending = None
        pre = getattr(self, "_blend_strength_pre_drag", new_val)
        if hasattr(self, "_blend_strength_pre_drag"):
            del self._blend_strength_pre_drag
        if abs(pre - new_val) < 1e-4:
            return
        # Rewind so the command snapshots the pre-drag value as old.
        bg_layer.blend_strength = pre
        from app.commands.background_commands import SetBlendStrengthCommand
        self._bg_tool._command_stack.execute(
            SetBlendStrengthCommand(bg_layer, new_val),
        )

    def _update_bake_button_state(self) -> None:
        """Bake only makes sense when blend_mode is non-Normal AND there
        is at least one visible layer below the active Image layer.
        """
        if not hasattr(self, "_bake_blend_btn"):
            return
        enabled = False
        hint = "Pick a non-Normal blend mode to enable baking."
        if self._bg_tool is not None:
            bg_layer = self._bg_tool.find_background_layer()
            if bg_layer is not None and bg_layer.blend_mode != "normal":
                # Check for at least one visible layer below.
                stack = self._bg_tool._project.layer_stack
                found_below = False
                for layer in stack:
                    if layer is bg_layer:
                        break
                    if layer.visible:
                        found_below = True
                        break
                if found_below:
                    enabled = True
                    hint = (
                        "Flatten the blend into a new Image layer "
                        "placed above this one.  The source layer "
                        "is hidden; undoable."
                    )
                else:
                    hint = "No visible layer below — nothing to blend against."
        self._bake_blend_btn.setEnabled(enabled)
        self._bake_blend_btn.setToolTip(hint)

    def _on_bake_blend(self) -> None:
        """Flatten the current blend result into a new Image layer above
        the source (and hide the source so it does not render twice)."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        if bg_layer.blend_mode == "normal":
            QMessageBox.information(
                self.dock, "Bake Blend",
                "Nothing to bake: blend mode is Normal.",
            )
            return
        main_win = self.dock.window()
        if hasattr(main_win, "ensure_project_saved_for_image_op"):
            if not main_win.ensure_project_saved_for_image_op("Bake Blend"):
                return
        from app.commands.background_commands import BakeImageBlendCommand
        cmd = BakeImageBlendCommand(
            self._bg_tool._project,
            self._bg_tool._project.layer_stack,
            bg_layer,
        )
        self._bg_tool._command_stack.execute(cmd)
        self._update_bake_button_state()

    def _on_clip_toggled(self, checked: bool) -> None:
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        bg_layer.clip_to_grid = checked
        # Mutual gate: Tile cannot exist without Cut-at-Edges, so
        # disabling the clip auto-disables tile too.
        if not checked and bg_layer.tile_enabled:
            bg_layer.tile_enabled = False
            if hasattr(self, "_tile_cb"):
                self._tile_cb.blockSignals(True)
                self._tile_cb.setChecked(False)
                self._tile_cb.blockSignals(False)
        bg_layer.mark_dirty()
        self._bg_tool._project.layer_stack.layers_changed.emit()

    def _on_tile_toggled(self, checked: bool) -> None:
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        bg_layer.tile_enabled = bool(checked)
        # Mutual gate: Tile REQUIRES Cut-at-Edges.  Enabling tile
        # auto-enables clip AND locks the clip checkbox so the user
        # can't accidentally break the invariant mid-session.
        if checked and not bg_layer.clip_to_grid:
            bg_layer.clip_to_grid = True
            if hasattr(self, "_clip_cb"):
                self._clip_cb.blockSignals(True)
                self._clip_cb.setChecked(True)
                self._clip_cb.blockSignals(False)
        self._sync_clip_cb_enabled()
        bg_layer.mark_dirty()
        self._bg_tool._project.layer_stack.layers_changed.emit()

    def _sync_clip_cb_enabled(self) -> None:
        """Grey out the Cut-at-Edges checkbox while Tile is active so
        the user can't violate the Tile → Clip invariant.  Also updates
        the tooltip to explain WHY it's locked."""
        if not hasattr(self, "_clip_cb"):
            return
        bg_layer = (
            self._bg_tool.find_background_layer()
            if self._bg_tool is not None else None
        )
        tile_on = bool(bg_layer and bg_layer.tile_enabled)
        self._clip_cb.setEnabled(not tile_on)
        if tile_on:
            self._clip_cb.setToolTip(
                "Locked ON while Tile is active — the tiled pattern "
                "requires a clip so it does not spill past the map "
                "polygon.  Disable Tile first to unlock this checkbox."
            )
        else:
            self._clip_cb.setToolTip(
                "Clip the image to the hex-grid polygon.  Required by "
                "Tile mode."
            )

    def _on_adjust_image(self) -> None:
        """Open the non-destructive HSL adjust dialog on the active
        image layer.  Reuses the same LayerColorAdjustDialog that the
        right-click 'Adjust Colors' menu entry opens — the Image Layer
        inherits ``color_hue / color_saturation / color_brightness /
        color_contrast`` from the Layer base class, so one dialog fits
        both call sites."""
        if not self._bg_tool:
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            QMessageBox.information(
                self.dock, "Adjust Image",
                "Select an Image layer first.",
            )
            return
        from app.panels.layer_color_dialog import LayerColorAdjustDialog

        def _on_change():
            bg_layer.mark_dirty()
            self._bg_tool._project.layer_stack.layers_changed.emit()

        dlg = LayerColorAdjustDialog(
            bg_layer, on_change=_on_change, parent=self.dock.window(),
        )
        dlg.exec()

    def _on_paste_transform(self) -> None:
        global _transform_clipboard
        if _transform_clipboard is None:
            QMessageBox.information(
                self.dock, "Paste Transform",
                "Nothing copied yet.\n"
                "Switch to a source layer and click 'Copy Transform' first."
            )
            return
        bg_layer = self._bg_tool.find_background_layer()
        if not bg_layer:
            return
        self._zoom_anchor = None
        bg_layer.offset_x = _transform_clipboard["offset_x"]
        bg_layer.offset_y = _transform_clipboard["offset_y"]
        bg_layer.scale    = _transform_clipboard["scale"]
        # morph_corners — deep-copy so the pasted layer gets its own
        # mutable list.  None means "no custom morph on source" → clear
        # custom morph on target (will fall back to its own default
        # rectangle derived from the just-applied offset + scale).
        src_morph = _transform_clipboard.get("morph_corners")
        if src_morph is None:
            bg_layer.morph_corners = None
        else:
            bg_layer.morph_corners = [tuple(c) for c in src_morph]
        # Drop any cached default-morph so the next ``get_morph_corners``
        # or ``has_custom_morph`` sees the new state.
        if hasattr(bg_layer, "_default_morph_cache"):
            bg_layer._default_morph_cache = None
        bg_layer.mark_dirty()
        self._sync_bg_zoom(bg_layer.scale)
        self._bg_tool._project.layer_stack.layers_changed.emit()
