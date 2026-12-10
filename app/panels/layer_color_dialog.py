"""Non-modal dialog for editing a layer's per-layer colour adjustment.

Mirrors the Global Lighting dialog idiom: four live-updating sliders for
Hue / Saturation / Brightness / Contrast plus a Reset button that restores
all four to their identity defaults.  Changes are applied directly to the
provided ``Layer`` instance and trigger a canvas repaint via ``on_change``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

# Reuse the clickable-gradient hue slider from the Texture Edit dialog
# so both colour-adjust surfaces behave identically.
from app.panels.texture_edit_dialog import HueSlider


class LayerColorAdjustDialog(QDialog):
    """Modal-ish dialog for editing a single layer's colour adjustment.

    The dialog stays open and edits the layer live; closing it accepts the
    current values.  Clicking Reset restores all four sliders to the
    identity defaults (no colour change).  Undo history is NOT recorded by
    this dialog — the sliders are treated as a live preview; the caller
    may snapshot the values before opening and record a single command on
    close if desired.
    """

    def __init__(self, layer, on_change=None, parent=None):
        super().__init__(parent)
        self._layer = layer
        self._on_change = on_change
        self.setWindowTitle(f"Adjust Colors — {layer.name}")
        self.setMinimumWidth(360)

        # Snapshot original values so closing via the window-manager "X"
        # (reject path) can restore them.  Only a click on Apply commits
        # — this is explicit so the user never accidentally bakes a
        # preview into the layer by closing the dialog.
        self._original_values = (
            float(layer.color_hue),
            float(layer.color_saturation),
            float(layer.color_brightness),
            float(layer.color_contrast),
        )
        self._applied: bool = False

        # Preview repaint strategy: live widget-sync + value-write while
        # dragging, but the expensive canvas repaint (mark_dirty + on_change)
        # fires EXACTLY ONCE when the slider is released or the spin box
        # finishes editing.  Dragging a slider therefore produces zero
        # intermediate renders — avoids chokes on large maps.

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # --- Hue (-180..+180) ----------------------------------------------
        # Clickable rainbow gradient widget (same as the Edit Texture
        # dialog) replaces the plain QSlider + separate colour-band.
        hue_row = QHBoxLayout()
        hue_lbl = QLabel("Hue:")
        hue_lbl.setFixedWidth(80)
        hue_row.addWidget(hue_lbl)
        self._hue_slider = HueSlider(self)
        self._hue_slider.setValue(int(round(layer.color_hue)))
        self._hue_slider.setToolTip(
            "Hue shift (-180° to +180°).  Click anywhere in the "
            "gradient to set the hue; the centre line is 0° = no change."
        )
        hue_row.addWidget(self._hue_slider, stretch=1)
        self._hue_spin = QSpinBox()
        self._hue_spin.setRange(-180, 180)
        self._hue_spin.setValue(int(round(layer.color_hue)))
        self._hue_spin.setSuffix("°")
        self._hue_spin.setFixedWidth(70)
        hue_row.addWidget(self._hue_spin)
        root.addLayout(hue_row)
        self._hue_slider.valueChanged.connect(self._on_hue_slider)
        self._hue_slider.sliderReleased.connect(self._commit_preview)
        self._hue_spin.valueChanged.connect(self._on_hue_spin)
        self._hue_spin.editingFinished.connect(self._commit_preview)

        # --- Saturation (0..200 → 0.0..2.0) --------------------------------
        self._sat_slider, self._sat_spin = self._make_float_row(
            root, "Saturation",
            0, 200, 100,
            float(layer.color_saturation),
            tooltip=(
                "Saturation multiplier (0 = grayscale, 1 = unchanged, "
                "2 = double).  Uses luma-based desaturation so grey tones "
                "stay perceptually correct."
            ),
        )
        self._sat_slider.valueChanged.connect(self._on_sat_slider)
        self._sat_slider.sliderReleased.connect(self._commit_preview)
        self._sat_spin.valueChanged.connect(self._on_sat_spin)
        self._sat_spin.editingFinished.connect(self._commit_preview)

        # --- Brightness (0..200 → 0.0..2.0) --------------------------------
        self._bri_slider, self._bri_spin = self._make_float_row(
            root, "Brightness",
            0, 200, 100,
            float(layer.color_brightness),
            tooltip="Brightness multiplier (0 = black, 1 = unchanged, 2 = double).",
        )
        self._bri_slider.valueChanged.connect(self._on_bri_slider)
        self._bri_slider.sliderReleased.connect(self._commit_preview)
        self._bri_spin.valueChanged.connect(self._on_bri_spin)
        self._bri_spin.editingFinished.connect(self._commit_preview)

        # --- Contrast (0..200 → 0.0..2.0) ----------------------------------
        self._con_slider, self._con_spin = self._make_float_row(
            root, "Contrast",
            0, 200, 100,
            float(layer.color_contrast),
            tooltip="Contrast multiplier (0 = flat gray, 1 = unchanged, 2 = double).",
        )
        self._con_slider.valueChanged.connect(self._on_con_slider)
        self._con_slider.sliderReleased.connect(self._commit_preview)
        self._con_spin.valueChanged.connect(self._on_con_spin)
        self._con_spin.editingFinished.connect(self._commit_preview)

        # --- Buttons -------------------------------------------------------
        btn_row = QHBoxLayout()
        self._reset_btn = QPushButton("Reset")
        self._reset_btn.setToolTip("Reset all four sliders to identity defaults (no colour change).")
        self._reset_btn.clicked.connect(self._on_reset)
        btn_row.addWidget(self._reset_btn)
        btn_row.addStretch()
        self._confirm_btn = QPushButton("Apply")
        self._confirm_btn.setDefault(True)
        self._confirm_btn.setToolTip("Apply the current slider values and close the dialog.")
        self._confirm_btn.clicked.connect(self._on_confirm)
        btn_row.addWidget(self._confirm_btn)
        root.addLayout(btn_row)

    # -------------------------------------------------------------------
    # Row builders
    # -------------------------------------------------------------------

    def _make_int_row(self, parent_layout, label, s_min, s_max, s_def, s_val,
                      unit="", tooltip=""):
        row = QHBoxLayout()
        lbl = QLabel(label + ":")
        lbl.setFixedWidth(80)
        row.addWidget(lbl)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(s_min, s_max)
        slider.setValue(s_val)
        slider.setToolTip(tooltip)
        row.addWidget(slider, stretch=1)
        spin = QSpinBox()
        spin.setRange(s_min, s_max)
        spin.setValue(s_val)
        spin.setSuffix(unit)
        spin.setFixedWidth(70)
        spin.setToolTip(tooltip)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    def _make_float_row(self, parent_layout, label, s_min_pct, s_max_pct,
                        s_def_pct, s_val_float, tooltip=""):
        """Row with slider (percent integer) + float spin box (x factor)."""
        row = QHBoxLayout()
        lbl = QLabel(label + ":")
        lbl.setFixedWidth(80)
        row.addWidget(lbl)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(s_min_pct, s_max_pct)
        slider.setValue(int(round(s_val_float * 100)))
        slider.setToolTip(tooltip)
        row.addWidget(slider, stretch=1)
        spin = QDoubleSpinBox()
        spin.setRange(s_min_pct / 100.0, s_max_pct / 100.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setValue(float(s_val_float))
        spin.setFixedWidth(70)
        spin.setToolTip(tooltip)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    # -------------------------------------------------------------------
    # Slider handlers (sync + apply)
    # -------------------------------------------------------------------

    def _commit_preview(self) -> None:
        """Invalidate layer cache and tell the canvas to repaint — ONCE.
        Called on ``sliderReleased`` / ``editingFinished`` only.  While the
        user drags, the slider handlers only sync values (no mark_dirty,
        no on_change), so the canvas is never asked to re-render per
        intermediate slider tick."""
        self._layer.mark_dirty()
        if self._on_change:
            self._on_change()

    def _on_hue_slider(self, val: int) -> None:
        self._hue_spin.blockSignals(True)
        self._hue_spin.setValue(val)
        self._hue_spin.blockSignals(False)
        self._layer.color_hue = float(val)

    def _on_hue_spin(self, val: int) -> None:
        self._hue_slider.blockSignals(True)
        self._hue_slider.setValue(val)
        self._hue_slider.blockSignals(False)
        self._layer.color_hue = float(val)

    def _sync_float(self, slider, spin, float_val):
        slider.blockSignals(True)
        slider.setValue(int(round(float_val * 100)))
        slider.blockSignals(False)
        spin.blockSignals(True)
        spin.setValue(float_val)
        spin.blockSignals(False)

    def _on_sat_slider(self, pct: int) -> None:
        v = pct / 100.0
        self._sat_spin.blockSignals(True)
        self._sat_spin.setValue(v)
        self._sat_spin.blockSignals(False)
        self._layer.color_saturation = v

    def _on_sat_spin(self, v: float) -> None:
        self._sat_slider.blockSignals(True)
        self._sat_slider.setValue(int(round(v * 100)))
        self._sat_slider.blockSignals(False)
        self._layer.color_saturation = v

    def _on_bri_slider(self, pct: int) -> None:
        v = pct / 100.0
        self._bri_spin.blockSignals(True)
        self._bri_spin.setValue(v)
        self._bri_spin.blockSignals(False)
        self._layer.color_brightness = v

    def _on_bri_spin(self, v: float) -> None:
        self._bri_slider.blockSignals(True)
        self._bri_slider.setValue(int(round(v * 100)))
        self._bri_slider.blockSignals(False)
        self._layer.color_brightness = v

    def _on_con_slider(self, pct: int) -> None:
        v = pct / 100.0
        self._con_spin.blockSignals(True)
        self._con_spin.setValue(v)
        self._con_spin.blockSignals(False)
        self._layer.color_contrast = v

    def _on_con_spin(self, v: float) -> None:
        self._con_slider.blockSignals(True)
        self._con_slider.setValue(int(round(v * 100)))
        self._con_slider.blockSignals(False)
        self._layer.color_contrast = v

    def _on_reset(self) -> None:
        """Reset every slider + spinbox to its identity default and clear
        the layer's colour adjustment entirely.  Fires a single commit
        so the user sees the reset on-screen immediately."""
        self._layer.color_hue = 0.0
        self._layer.color_saturation = 1.0
        self._layer.color_brightness = 1.0
        self._layer.color_contrast = 1.0
        self._hue_slider.blockSignals(True)
        self._hue_slider.setValue(0)
        self._hue_slider.blockSignals(False)
        self._hue_spin.blockSignals(True)
        self._hue_spin.setValue(0)
        self._hue_spin.blockSignals(False)
        for slider, spin in ((self._sat_slider, self._sat_spin),
                             (self._bri_slider, self._bri_spin),
                             (self._con_slider, self._con_spin)):
            slider.blockSignals(True)
            slider.setValue(100)
            slider.blockSignals(False)
            spin.blockSignals(True)
            spin.setValue(1.0)
            spin.blockSignals(False)
        self._commit_preview()

    def _on_confirm(self) -> None:
        """Apply button — ensure a final repaint with the committed values,
        mark the dialog as 'applied', then close.  The applied flag tells
        the reject path (window-manager X / Esc / closeEvent) to keep the
        values on the layer instead of restoring the originals."""
        self._commit_preview()
        self._applied = True
        self.accept()

    def _restore_originals(self) -> None:
        """Roll back to the snapshot taken at __init__ (= dialog open)
        so a cancel path leaves the layer visually unchanged."""
        h, s, b, c = self._original_values
        self._layer.color_hue = h
        self._layer.color_saturation = s
        self._layer.color_brightness = b
        self._layer.color_contrast = c
        self._commit_preview()

    def reject(self) -> None:  # noqa: D401 (Qt override)
        """Esc / window-manager X: do NOT commit, restore originals.
        This is the key piece of 'close discards, Apply commits'."""
        if not self._applied:
            self._restore_originals()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Window-manager X also reaches here on some platforms before
        reject().  Treat the same way: if the user never clicked Apply,
        roll back to the originals so the preview doesn't stick."""
        if not self._applied:
            self._restore_originals()
        super().closeEvent(event)
