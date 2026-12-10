"""Non-modal dialog for configuring the global lighting tint and grain overlay."""

from __future__ import annotations

import random as _random

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QDialog, QGroupBox, QHBoxLayout,
    QLabel, QPushButton, QSlider, QSpinBox, QVBoxLayout,
)

from app.panels.tool_options.helpers import update_color_btn


class GlobalLightingDialog(QDialog):
    """Live-preview dialog to set a color tint and grain overlay over the hex map area."""

    def __init__(self, project, canvas, parent=None, command_stack=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Global Lighting")
        self.setModal(False)
        self.setFixedWidth(300)

        self._project = project
        self._canvas = canvas
        self._command_stack = command_stack

        cfg = project.grid_config

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Enable toggle
        self._enable_cb = QCheckBox("Enable Global Lighting")
        self._enable_cb.setChecked(cfg.global_lighting_enabled)
        self._enable_cb.toggled.connect(self._on_enabled)
        root.addWidget(self._enable_cb)

        # --- Tint group ---
        grp = QGroupBox("Tint")
        gl = QVBoxLayout(grp)
        gl.setContentsMargins(8, 6, 8, 6)
        gl.setSpacing(6)

        # Color row
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color:"))
        self._color_btn = QPushButton()
        self._color_btn.setFixedSize(32, 32)
        update_color_btn(self._color_btn, cfg.global_lighting_color)
        self._color_btn.setToolTip("Pick tint color")
        self._color_btn.clicked.connect(self._on_pick_color)
        color_row.addWidget(self._color_btn)
        color_row.addStretch()
        gl.addLayout(color_row)

        # Opacity row
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Opacity:"))
        self._opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._opacity_slider.setRange(0, 100)
        pct = int(round(cfg.global_lighting_opacity / 255 * 100))
        self._opacity_slider.setValue(pct)
        self._opacity_slider.valueChanged.connect(self._on_opacity)
        opacity_row.addWidget(self._opacity_slider, stretch=1)
        self._opacity_lbl = QLabel(f"{pct}%")
        self._opacity_lbl.setFixedWidth(36)
        opacity_row.addWidget(self._opacity_lbl)
        gl.addLayout(opacity_row)

        root.addWidget(grp)

        # --- Grain group ---
        # Grain shares the master "Enable Global Lighting" checkbox above,
        # so there is no separate Enable checkbox here any more.  Grain can
        # still be fully silenced per-effect by dragging Intensity to 0.
        grain_grp = QGroupBox("Grain")
        gg = QVBoxLayout(grain_grp)
        gg.setContentsMargins(8, 6, 8, 6)
        gg.setSpacing(6)

        # Intensity slider (0-100)
        intensity_row = QHBoxLayout()
        intensity_row.addWidget(QLabel("Intensity:"))
        self._grain_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self._grain_intensity_slider.setRange(0, 100)
        self._grain_intensity_slider.setValue(cfg.grain_intensity)
        self._grain_intensity_slider.valueChanged.connect(self._on_grain_intensity)
        intensity_row.addWidget(self._grain_intensity_slider, stretch=1)
        self._grain_intensity_lbl = QLabel(f"{cfg.grain_intensity}%")
        self._grain_intensity_lbl.setFixedWidth(36)
        intensity_row.addWidget(self._grain_intensity_lbl)
        gg.addLayout(intensity_row)

        # Scale slider (10-100 integer → 1.0-10.0 float)
        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel("Scale:"))
        self._grain_scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._grain_scale_slider.setRange(10, 100)
        self._grain_scale_slider.setValue(int(round(cfg.grain_scale * 10)))
        self._grain_scale_slider.valueChanged.connect(self._on_grain_scale)
        scale_row.addWidget(self._grain_scale_slider, stretch=1)
        self._grain_scale_lbl = QLabel(f"{cfg.grain_scale:.1f}x")
        self._grain_scale_lbl.setFixedWidth(36)
        scale_row.addWidget(self._grain_scale_lbl)
        gg.addLayout(scale_row)

        # Monochrome checkbox
        self._grain_mono_cb = QCheckBox("Monochrome")
        self._grain_mono_cb.setChecked(cfg.grain_monochrome)
        self._grain_mono_cb.toggled.connect(self._on_grain_mono)
        gg.addWidget(self._grain_mono_cb)

        # Seed row with Randomize button
        seed_row = QHBoxLayout()
        seed_row.addWidget(QLabel("Seed:"))
        self._grain_seed_spin = QSpinBox()
        self._grain_seed_spin.setRange(0, 999999)
        self._grain_seed_spin.setValue(cfg.grain_seed)
        self._grain_seed_spin.valueChanged.connect(self._on_grain_seed)
        seed_row.addWidget(self._grain_seed_spin)
        randomize_btn = QPushButton("Randomize")
        randomize_btn.clicked.connect(self._on_grain_randomize)
        seed_row.addWidget(randomize_btn)
        seed_row.addStretch()
        gg.addLayout(seed_row)

        root.addWidget(grain_grp)

        # --- Bake to Layer ---
        # Renders the current live tint + grain into a new Image layer on
        # top of the stack and disables the live-render path, saving the
        # per-frame tint/grain compositing cost.  Undoable.
        bake_row = QHBoxLayout()
        self._bake_btn = QPushButton("Bake to Layer")
        self._bake_btn.setToolTip(
            "Render the current Global Lighting (tint + grain) into a new\n"
            "Image layer placed on top of the stack, and disable the live\n"
            "effect to save per-frame rendering cost. Undoable (Ctrl+Z)."
        )
        self._bake_btn.clicked.connect(self._on_bake)
        bake_row.addWidget(self._bake_btn)
        bake_row.addStretch()
        root.addLayout(bake_row)

        # Close button
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        root.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

    # ------------------------------------------------------------------
    # Tint slots
    # ------------------------------------------------------------------

    def _on_enabled(self, checked: bool) -> None:
        """Master toggle: drives both the colour tint AND the grain overlay.

        The two effects used to have separate Enable checkboxes; they were
        merged at the user's request because you almost always want both
        together (and leave the sliders / colour to control the mix).
        """
        cfg = self._project.grid_config
        cfg.global_lighting_enabled = checked
        cfg.grain_enabled = checked
        self._project.dirty = True
        self._canvas.update()

    def _on_pick_color(self) -> None:
        color = QColorDialog.getColor(
            self._project.grid_config.global_lighting_color, self, "Lighting Tint Color"
        )
        if color.isValid():
            self._project.grid_config.global_lighting_color = color
            update_color_btn(self._color_btn, color)
            self._project.dirty = True
            self._canvas.update()

    def _on_opacity(self, v: int) -> None:
        self._opacity_lbl.setText(f"{v}%")
        self._project.grid_config.global_lighting_opacity = int(round(v / 100 * 255))
        self._project.dirty = True
        self._canvas.update()

    # ------------------------------------------------------------------
    # Grain slots
    # ------------------------------------------------------------------

    def _on_grain_intensity(self, v: int) -> None:
        self._grain_intensity_lbl.setText(f"{v}%")
        self._project.grid_config.grain_intensity = v
        self._project.dirty = True
        self._canvas.update()

    def _on_grain_scale(self, v: int) -> None:
        scale = v / 10.0
        self._grain_scale_lbl.setText(f"{scale:.1f}x")
        self._project.grid_config.grain_scale = scale
        self._project.dirty = True
        self._canvas.update()

    def _on_grain_mono(self, checked: bool) -> None:
        self._project.grid_config.grain_monochrome = checked
        self._project.dirty = True
        self._canvas.update()

    def _on_grain_seed(self, v: int) -> None:
        self._project.grid_config.grain_seed = v
        self._project.dirty = True
        self._canvas.update()

    def _on_grain_randomize(self) -> None:
        new_seed = _random.randint(0, 999999)
        self._grain_seed_spin.setValue(new_seed)

    # ------------------------------------------------------------------
    # Bake
    # ------------------------------------------------------------------

    def _on_bake(self) -> None:
        """Bake the live tint + grain into a new top Image layer."""
        cfg = self._project.grid_config
        nothing_to_bake = (
            (not cfg.global_lighting_enabled or cfg.global_lighting_opacity <= 0)
            and (not cfg.grain_enabled or cfg.grain_intensity <= 0)
        )
        if nothing_to_bake:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, "Bake Global Lighting",
                "Nothing to bake — tint and grain are both disabled or at 0%.",
            )
            return
        if self._command_stack is None:
            return
        # Save-first guard: baked image is auto-saved next to the .hexmap
        main_win = self.window()
        if hasattr(main_win, "ensure_project_saved_for_image_op"):
            if not main_win.ensure_project_saved_for_image_op("Bake Global Lighting"):
                return
        from app.commands.bake_lighting_commands import BakeGlobalLightingCommand
        cmd = BakeGlobalLightingCommand(
            self._project, self._project.layer_stack, "Global Lighting",
        )
        self._command_stack.execute(cmd)
        # Sync the master enable checkbox (command flipped lighting + grain
        # both off).  There is no separate grain-enable checkbox any more.
        self._enable_cb.blockSignals(True)
        self._enable_cb.setChecked(cfg.global_lighting_enabled)
        self._enable_cb.blockSignals(False)
        self._canvas.update()
