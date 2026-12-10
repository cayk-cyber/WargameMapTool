"""Export dialog - choose format, content options, and resolution."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QPushButton,
)

from app.hex.hex_grid_config import HexGridConfig


@dataclass
class ExportSettings:
    """Settings chosen in the export dialog."""

    formats: list[str]  # subset of ["png", "pdf", "svg", "hexmap"]
    dpi: int  # 72, 96, 150, 300
    show_grid: bool
    show_center_dots: bool
    show_coordinates: bool
    show_megahexes: bool = True
    single_layer_id: str | None = None  # None = all layers
    # Include image layers extending beyond the map's hex bounds.  When True,
    # the export canvas grows to fit the bounding box of all visible Image
    # layers that are not clipped to the grid.
    include_image_overhang: bool = False
    # Max GB of RAM a single layer's Shadow / Bevel / Structure composite
    # may allocate.  When the required composite exceeds this, the layer
    # renders its effects at REDUCED resolution (bilinear upscaled back
    # to display size — shadow is diffuse so the slight softening is
    # imperceptible).  Default 2 GB is safe on any 8+ GB system.
    max_effect_memory_gb: int = 2
    # Render each layer into its own temporary PNG on disk, then
    # composite all PNGs to the final output.  Peak RAM becomes
    # independent of the number of layers (only ONE layer + the output
    # in memory at a time) — lets users export huge maps with many
    # layers on modest hardware.  Costs disk I/O.
    disk_cached_rendering: bool = False


# DPI presets available in the dropdown
_DPI_PRESETS = [72, 96, 150, 300]
# Effect-memory cap presets (GB).  Converted to pixel count via
# `gb * 1024**3 // 4` (ARGB32 = 4 bytes per pixel).
_EFFECT_MEMORY_PRESETS = [1, 2, 4, 8, 16]


class ExportDialog(QDialog):
    """Dialog for configuring map export options."""

    def __init__(
        self,
        config: HexGridConfig,
        project_name: str = "Untitled",
        layers: list[tuple[str, str]] | None = None,
        parent=None,
    ):
        """
        Args:
            config: Grid configuration.
            project_name: Used for the default filename.
            layers: List of (layer_id, layer_name) tuples, top-to-bottom order.
        """
        super().__init__(parent)
        self.setWindowTitle("Export Map")
        self.setMinimumWidth(520)
        self._config = config
        self._project_name = project_name
        self._layers = layers or []

        layout = QVBoxLayout(self)

        # --- Format (multi-select) ---
        format_group = QGroupBox("Format")
        format_layout = QVBoxLayout(format_group)

        self._png_cb_fmt = QCheckBox("PNG (raster image)")
        self._pdf_cb_fmt = QCheckBox("PDF (vector)")
        self._svg_cb_fmt = QCheckBox("SVG (vector image)")
        self._hexmap_cb_fmt = QCheckBox("Hexmap (project file)")
        self._png_cb_fmt.setChecked(True)

        format_layout.addWidget(self._png_cb_fmt)
        format_layout.addWidget(self._pdf_cb_fmt)
        format_layout.addWidget(self._svg_cb_fmt)
        format_layout.addWidget(self._hexmap_cb_fmt)
        layout.addWidget(format_group)

        # --- Content ---
        self._content_group = QGroupBox("Content")
        content_layout = QVBoxLayout(self._content_group)

        self._grid_cb = QCheckBox("Show Grid")
        self._grid_cb.setChecked(config.show_grid)
        content_layout.addWidget(self._grid_cb)

        self._dots_cb = QCheckBox("Show Center Dots")
        self._dots_cb.setChecked(config.show_center_dots)
        content_layout.addWidget(self._dots_cb)

        self._coords_cb = QCheckBox("Show Coordinates")
        self._coords_cb.setChecked(config.show_coordinates)
        content_layout.addWidget(self._coords_cb)

        self._megahexes_cb = QCheckBox("Show Megahexes")
        self._megahexes_cb.setChecked(config.megahex_enabled)
        self._megahexes_cb.setEnabled(config.megahex_enabled)
        content_layout.addWidget(self._megahexes_cb)

        self._overhang_cb = QCheckBox("Include image extending beyond map")
        self._overhang_cb.setChecked(False)
        self._overhang_cb.setToolTip(
            "When enabled, the exported image is enlarged to also include "
            "parts of unclipped Image layers that extend outside the hex "
            "grid boundary. Area outside the map is filled with the canvas "
            "background color."
        )
        content_layout.addWidget(self._overhang_cb)

        layout.addWidget(self._content_group)

        # --- Layer Selection ---
        self._layer_group = QGroupBox("Layers")
        layer_layout = QVBoxLayout(self._layer_group)

        self._all_layers_radio = QRadioButton("All Layers")
        self._all_layers_radio.setChecked(True)
        self._single_layer_radio = QRadioButton("Single Layer:")

        layer_btn_group = QButtonGroup(self)
        layer_btn_group.addButton(self._all_layers_radio)
        layer_btn_group.addButton(self._single_layer_radio)

        self._layer_combo = QComboBox()
        for layer_id, layer_name in self._layers:
            self._layer_combo.addItem(layer_name, layer_id)
        self._layer_combo.setEnabled(False)

        layer_layout.addWidget(self._all_layers_radio)
        layer_layout.addWidget(self._single_layer_radio)
        layer_layout.addWidget(self._layer_combo)

        # Hide group entirely when no layers are available
        if not self._layers:
            self._layer_group.setVisible(False)

        layout.addWidget(self._layer_group)

        # --- Resolution (PNG only) ---
        self._res_group = QGroupBox("Resolution (PNG)")
        res_layout = QFormLayout(self._res_group)

        self._dpi_combo = QComboBox()
        for dpi in _DPI_PRESETS:
            self._dpi_combo.addItem(f"{dpi} DPI", dpi)
        # Default to 300 DPI
        self._dpi_combo.setCurrentIndex(_DPI_PRESETS.index(300))
        res_layout.addRow("DPI:", self._dpi_combo)

        self._size_label = QLabel()
        res_layout.addRow("Estimated:", self._size_label)

        # Max effect memory cap (GB per layer)
        self._mem_cap_combo = QComboBox()
        for gb in _EFFECT_MEMORY_PRESETS:
            self._mem_cap_combo.addItem(f"{gb} GB", gb)
        self._mem_cap_combo.setCurrentIndex(_EFFECT_MEMORY_PRESETS.index(2))
        self._mem_cap_combo.setToolTip(
            "Maximum RAM allowed per layer for Shadow / Bevel / Structure.\n"
            "If a layer needs more, its effects render at REDUCED resolution\n"
            "(slight shadow softening, acceptable since blur is diffuse).\n"
            "Raise if you have lots of RAM and want pixel-perfect effects on huge maps."
        )
        res_layout.addRow("Max effect RAM / layer:", self._mem_cap_combo)

        # Disk-cached rendering: render each layer into a temporary PNG
        # on disk, then composite all PNGs.  Peak RAM becomes independent
        # of the layer count — essential for 50+ layers on huge maps.
        self._disk_cache_cb = QCheckBox("Disk-cached rendering (for huge exports)")
        self._disk_cache_cb.setToolTip(
            "Renders each layer into a temporary PNG in AppData/temp_export, then\n"
            "composites them all to the final output.  Peak memory becomes\n"
            "independent of the layer count — enables huge exports (e.g. 50+\n"
            "layers at 300 DPI on a 250×150 cm map) on modest hardware.\n"
            "Downside: extra disk I/O (slower by 20-60 s typically)."
        )
        res_layout.addRow(self._disk_cache_cb)

        # Warning / notice label — live-updates based on DPI × bounds ×
        # cap × disk-cache choice.
        self._effects_warning = QLabel()
        self._effects_warning.setWordWrap(True)
        self._effects_warning.setStyleSheet(
            "color: #d78a1a; font-weight: bold; padding: 4px;"
        )
        self._effects_warning.setVisible(False)
        res_layout.addRow(self._effects_warning)

        layout.addWidget(self._res_group)

        # --- Buttons ---
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        # --- Signals ---
        self._png_cb_fmt.toggled.connect(self._on_format_changed)
        self._pdf_cb_fmt.toggled.connect(self._on_format_changed)
        self._svg_cb_fmt.toggled.connect(self._on_format_changed)
        self._hexmap_cb_fmt.toggled.connect(self._on_format_changed)
        self._dpi_combo.currentIndexChanged.connect(self._update_size_label)
        self._mem_cap_combo.currentIndexChanged.connect(self._update_size_label)
        self._disk_cache_cb.toggled.connect(self._update_size_label)
        self._all_layers_radio.toggled.connect(self._on_layer_selection_changed)
        self._single_layer_radio.toggled.connect(self._on_layer_selection_changed)

        # Keep reference to OK button for enable/disable
        self._ok_btn: QPushButton = button_box.button(QDialogButtonBox.StandardButton.Ok)

        # Initial update
        self._on_format_changed()
        self._update_size_label()

    def _on_format_changed(self):
        """Enable/disable sections based on selected formats."""
        has_png = self._png_cb_fmt.isChecked()
        has_pdf = self._pdf_cb_fmt.isChecked()
        has_svg = self._svg_cb_fmt.isChecked()
        has_image = has_png or has_pdf or has_svg
        any_checked = has_image or self._hexmap_cb_fmt.isChecked()

        # Content/Layer only relevant when an image format is selected
        self._content_group.setEnabled(has_image)
        self._res_group.setEnabled(has_png)
        if self._layers:
            self._layer_group.setEnabled(has_image)

        # Must select at least one format
        self._ok_btn.setEnabled(any_checked)

    def _on_layer_selection_changed(self):
        """Enable/disable the layer combo based on the radio selection."""
        self._layer_combo.setEnabled(self._single_layer_radio.isChecked())

    def _update_size_label(self):
        """Update the estimated image size + effect-memory label."""
        dpi = self._dpi_combo.currentData()
        scale = dpi / 96.0

        bounds = self._config.get_effective_bounds()
        if bounds.isEmpty():
            self._size_label.setText("(empty map)")
            self._effects_warning.setVisible(False)
            return

        margin = 20  # export whitespace margin
        w = int(bounds.width() * scale) + margin * 2
        h = int(bounds.height() * scale) + margin * 2

        # Shadow / Bevel / Structure build a per-layer composite roughly
        # 2× the output pixel count (effect margins).
        composite_pixels = int(bounds.width() * scale) * int(bounds.height() * scale) * 2
        composite_gb = composite_pixels * 4 / (1024 ** 3)
        total_mb = w * h * 4 / (1024 * 1024)
        self._size_label.setText(
            f"{w} × {h} px  (~{total_mb:.0f} MB per image)"
        )

        cap_gb = self._mem_cap_combo.currentData() or 2
        cap_pixels = cap_gb * (1024 ** 3) // 4
        disk_mode = self._disk_cache_cb.isChecked()

        # Decision tree for the warning/notice.
        orange_style = "color: #d78a1a; font-weight: bold; padding: 4px;"
        gray_style = "color: #777; font-style: italic; padding: 4px;"

        if disk_mode:
            # Disk-cached mode: effects always render — no warning needed.
            self._effects_warning.setVisible(False)
            return

        if composite_pixels > cap_pixels:
            # Cap will be exceeded → Option D downscale kicks in.
            scale_factor = (cap_pixels / composite_pixels) ** 0.5
            self._effects_warning.setText(
                f"⚠  Per-layer effect composite would need ≈ {composite_gb:.1f} GB "
                f"but cap is {cap_gb} GB.  Effects render at "
                f"{scale_factor * 100:.0f}% resolution (slight shadow "
                f"softening, imperceptible for diffuse shadows).  "
                f"Raise 'Max effect RAM' or enable 'Disk-cached rendering' "
                f"for full-resolution effects."
            )
            self._effects_warning.setStyleSheet(orange_style)
            self._effects_warning.setVisible(True)
        elif composite_pixels > cap_pixels // 2:
            self._effects_warning.setText(
                f"Note: effect composites ≈ {composite_gb:.1f} GB per layer "
                f"(cap {cap_gb} GB).  Fits — but slow on low-RAM systems."
            )
            self._effects_warning.setStyleSheet(gray_style)
            self._effects_warning.setVisible(True)
        else:
            self._effects_warning.setVisible(False)
            # Restore the warning style for next time.
            self._effects_warning.setStyleSheet(
                "color: #d78a1a; font-weight: bold; padding: 4px;"
            )

    def get_settings(self) -> ExportSettings:
        """Return the chosen export settings."""
        formats: list[str] = []
        if self._png_cb_fmt.isChecked():
            formats.append("png")
        if self._pdf_cb_fmt.isChecked():
            formats.append("pdf")
        if self._svg_cb_fmt.isChecked():
            formats.append("svg")
        if self._hexmap_cb_fmt.isChecked():
            formats.append("hexmap")

        has_image = "png" in formats or "pdf" in formats or "svg" in formats
        single_layer_id = None
        if (
            has_image
            and self._layers
            and self._single_layer_radio.isChecked()
            and self._layer_combo.count() > 0
        ):
            single_layer_id = self._layer_combo.currentData()

        return ExportSettings(
            formats=formats,
            dpi=self._dpi_combo.currentData(),
            show_grid=self._grid_cb.isChecked(),
            show_center_dots=self._dots_cb.isChecked(),
            show_coordinates=self._coords_cb.isChecked(),
            show_megahexes=self._megahexes_cb.isChecked(),
            single_layer_id=single_layer_id,
            include_image_overhang=self._overhang_cb.isChecked(),
            max_effect_memory_gb=int(self._mem_cap_combo.currentData() or 2),
            disk_cached_rendering=bool(self._disk_cache_cb.isChecked()),
        )

    def get_default_basename(self) -> str:
        """Generate a default base filename (no extension) from project metadata."""
        config = self._config
        settings = self.get_settings()
        name = self._project_name
        size = f"{config.width}x{config.height}"
        hex_mm = f"{config.hex_size_mm:.0f}mm"

        layer_suffix = ""
        if settings.single_layer_id is not None and self._layer_combo.count() > 0:
            layer_name = self._layer_combo.currentText()
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in layer_name)
            layer_suffix = f"_{safe}"

        has_png = "png" in settings.formats
        half_suffix = "_half" if (has_png and config.half_hexes) else ""
        dpi_suffix = f"_{settings.dpi}dpi" if has_png else ""

        return f"{name}_{size}_{hex_mm}{layer_suffix}{dpi_suffix}{half_suffix}"
