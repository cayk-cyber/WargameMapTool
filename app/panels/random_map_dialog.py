"""Dialog for procedural random map generation."""

from __future__ import annotations

import random as _random_mod

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.commands.command_stack import CommandStack
from app.commands.random_map_commands import RandomMapCommand
from app.generation.random_map_generator import (
    GeneratorSettings,
    MapGenerationResult,
    TerrainColors,
    generate_map,
)
from app.hex.hex_math import Hex, hex_corners, hex_to_pixel
from app.hex.hex_grid_config import HexGridConfig
from app.io.palette_manager import ColorPalette, list_palettes, load_palette
from app.io.texture_library import LibraryTexture, load_catalog
from app.layers.fill_layer import FillLayer, HexTexture
from app.models.project import Project


# ---------------------------------------------------------------------------
# Terrain role auto-assignment keywords
# ---------------------------------------------------------------------------
_ROLE_KEYWORDS: dict[str, list[str]] = {
    "ground": ["ground", "open", "plains", "grass", "field"],
    "hill1":  ["hill_1", "hill1", "low_hill"],
    "hill2":  ["hill_2", "hill2", "mid_hill"],
    "hill3":  ["hill_3", "hill3", "high_hill", "mountain"],
    "water":  ["water", "sea", "lake", "ocean"],
    "forest": ["forest", "wood", "bocage", "jungle", "orchard", "tree"],
}

# Default terrain colors (fallback when no palette match)
_DEFAULT_COLORS: dict[str, str] = {
    "ground": "#94ae5c",
    "hill1":  "#c88256",
    "hill2":  "#b9543e",
    "hill3":  "#91413c",
    "water":  "#5ad7e2",
    "forest": "#3e5b2f",
}

_THUMB_SIZE = 48


# ---------------------------------------------------------------------------
# Texture picker dialog
# ---------------------------------------------------------------------------

class TexturePickerDialog(QDialog):
    """Modal dialog for selecting a texture from the library."""

    def __init__(
        self,
        parent=None,
        selected_id: str | None = None,
        thumb_cache: dict[str, QPixmap] | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Select Texture")
        self.setMinimumSize(400, 350)
        self.selected_texture: LibraryTexture | None = None

        self._catalog = load_catalog()
        self._thumb_cache: dict[str, QPixmap] = thumb_cache if thumb_cache is not None else {}
        self._selected_id = selected_id

        self._build_ui()
        self._refresh_grid()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # Search
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Filter by name...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._refresh_grid)
        search_row.addWidget(self._search_edit, 1)
        root.addLayout(search_row)

        # Filters
        filter_row = QHBoxLayout()
        self._game_combo = QComboBox()
        self._game_combo.addItem("All Games")
        games = sorted({t.game for t in self._catalog.textures if t.game})
        self._game_combo.addItems(games)
        self._game_combo.currentIndexChanged.connect(self._refresh_grid)
        filter_row.addWidget(QLabel("Game:"))
        filter_row.addWidget(self._game_combo, 1)

        self._cat_combo = QComboBox()
        self._cat_combo.addItem("All Categories")
        cats = sorted({t.category for t in self._catalog.textures if t.category})
        self._cat_combo.addItems(cats)
        self._cat_combo.currentIndexChanged.connect(self._refresh_grid)
        filter_row.addWidget(QLabel("Category:"))
        filter_row.addWidget(self._cat_combo, 1)

        self._scope_combo = QComboBox()
        self._scope_combo.addItems(["All", "User Only"])
        self._scope_combo.setToolTip(
            "Show All textures (built-in + user + edited) or only the "
            "User-imported + edited ones.  Default: All."
        )
        self._scope_combo.currentIndexChanged.connect(self._refresh_grid)
        filter_row.addWidget(QLabel("Scope:"))
        filter_row.addWidget(self._scope_combo, 1)
        root.addLayout(filter_row)

        # Scrollable thumbnail grid
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._grid_widget = QWidget()
        self._grid_layout = QGridLayout(self._grid_widget)
        self._grid_layout.setSpacing(4)
        self._scroll.setWidget(self._grid_widget)
        root.addWidget(self._scroll, 1)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        clear_btn = QPushButton("Clear (No Texture)")
        clear_btn.clicked.connect(self._on_clear)
        btn_row.addWidget(clear_btn)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _get_filtered_textures(self) -> list[LibraryTexture]:
        from app.io.texture_library import tex_scope_matches
        textures = list(self._catalog.textures)
        scope = self._scope_combo.currentText() if hasattr(self, "_scope_combo") else "All"
        textures = [t for t in textures if tex_scope_matches(t, scope)]
        game = self._game_combo.currentText()
        if game != "All Games":
            textures = [t for t in textures if t.game == game]
        cat = self._cat_combo.currentText()
        if cat != "All Categories":
            textures = [t for t in textures if t.category == cat]
        search = self._search_edit.text().strip().lower()
        if search:
            textures = [t for t in textures if search in t.display_name.lower()]
        return sorted(textures, key=lambda t: t.display_name.lower())

    def _refresh_grid(self) -> None:
        # Clear existing widgets
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        textures = self._get_filtered_textures()
        cols = 3
        cell_w = _THUMB_SIZE + 16
        for i, tex in enumerate(textures):
            # Container for thumbnail + label
            cell = QWidget()
            cell.setFixedWidth(cell_w)
            vl = QVBoxLayout(cell)
            vl.setContentsMargins(0, 0, 0, 0)
            vl.setSpacing(1)

            btn = QPushButton()
            btn.setFixedSize(_THUMB_SIZE + 8, _THUMB_SIZE + 8)
            btn.setIconSize(QSize(_THUMB_SIZE, _THUMB_SIZE))
            btn.setToolTip(tex.display_name)

            thumb = self._get_thumb(tex)
            if thumb:
                btn.setIcon(QIcon(thumb))

            # Highlight selected
            if self._selected_id and tex.id == self._selected_id:
                btn.setStyleSheet("border: 2px solid #4488ff;")

            btn.clicked.connect(lambda checked=False, t=tex: self._on_select(t))
            vl.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)

            lbl = QLabel(tex.display_name)
            lbl.setFixedWidth(cell_w)
            lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("font-size: 9px; color: #aaa;")
            vl.addWidget(lbl)

            self._grid_layout.addWidget(cell, i // cols, i % cols)

    def _get_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        if tex.id in self._thumb_cache:
            return self._thumb_cache[tex.id]
        from app.io.texture_thumb_cache import load_thumb
        pm = load_thumb(tex.file_path(), _THUMB_SIZE)
        self._thumb_cache[tex.id] = pm
        return pm

    def _on_select(self, tex: LibraryTexture) -> None:
        self.selected_texture = tex
        self.accept()

    def _on_clear(self) -> None:
        self.selected_texture = None
        self.accept()


# ---------------------------------------------------------------------------
# Preview widget
# ---------------------------------------------------------------------------

class _MapPreviewWidget(QWidget):
    """Renders a scaled-down hex map preview with terrain fills and rivers."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self._result: MapGenerationResult | None = None
        self._grid_config: HexGridConfig | None = None
        # Per-role texture image cache (texture_id -> QImage tiled brush source)
        self._tex_img_cache: dict[str, "QImage"] = {}
        # Per-role zoom factors forwarded from the dialog so the preview
        # matches what Apply will produce.
        self._tex_zooms: dict[str, float] = {}

    def set_data(
        self,
        result: MapGenerationResult,
        grid_config: HexGridConfig,
        tex_zooms: dict[str, float] | None = None,
        role_textures: dict[str, str] | None = None,
    ) -> None:
        self._result = result
        self._grid_config = grid_config
        self._tex_zooms = dict(tex_zooms) if tex_zooms else {}
        # Rebuild texture-image cache (role -> QImage)
        self._tex_img_cache.clear()
        if role_textures:
            from app.io.texture_cache import get_texture_image
            for role, tex_id in role_textures.items():
                if tex_id:
                    img = get_texture_image(tex_id)
                    if img is not None and not img.isNull():
                        self._tex_img_cache[role] = img
        self.update()

    def clear(self) -> None:
        self._result = None
        self._grid_config = None
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        # Background
        painter.fillRect(self.rect(), QColor("#2b2b2b"))

        if self._result is None or self._grid_config is None:
            painter.setPen(QColor("#888888"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "Click 'Preview' to generate")
            painter.end()
            return

        cfg = self._grid_config
        layout = cfg.create_layout()

        # Calculate bounds of all hex centers to determine scale
        bounds = cfg.get_map_pixel_bounds()
        if bounds.isEmpty():
            painter.end()
            return

        # Scale to fit widget with margin
        margin = 6
        avail_w = self.width() - margin * 2
        avail_h = self.height() - margin * 2
        if avail_w <= 0 or avail_h <= 0:
            painter.end()
            return

        scale_x = avail_w / bounds.width()
        scale_y = avail_h / bounds.height()
        scale = min(scale_x, scale_y)

        rendered_w = bounds.width() * scale
        rendered_h = bounds.height() * scale
        offset_x = (self.width() - rendered_w) / 2
        offset_y = (self.height() - rendered_h) / 2

        painter.translate(offset_x, offset_y)
        painter.scale(scale, scale)
        painter.translate(-bounds.x(), -bounds.y())

        # Figure out which hexes are textured — those are drawn with a
        # tiled texture brush instead of the plain colour fill.
        role_of_hex: dict = {}
        if self._result.texture_fills:
            for role, hex_list in self._result.texture_fills.items():
                for h in hex_list:
                    role_of_hex[h] = role

        # Draw filled hexagons (color fills first; textured hexes skipped)
        for h, color in self._result.fills.items():
            if h in role_of_hex:
                continue
            corners = hex_corners(layout, h)
            poly = QPolygonF([QPointF(x, y) for x, y in corners])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(poly)

        # Draw textured hexagons on top (clipped per-hex)
        if self._result.texture_fills:
            from PySide6.QtGui import QBrush, QTransform
            for role, hex_list in self._result.texture_fills.items():
                tex_id = None
                # role -> texture_id via generator settings is not stored in
                # the result; walk the preview's cache that we built in
                # set_data() instead.  Fallback: use the colour fill when
                # the texture image failed to load.
                tex_img = self._tex_img_cache.get(role)
                if tex_img is None or tex_img.isNull():
                    # Fallback: plain colour polygon
                    for h in hex_list:
                        corners = hex_corners(layout, h)
                        poly = QPolygonF([QPointF(x, y) for x, y in corners])
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(self._result.fills.get(h, QColor("#808080")))
                        painter.drawPolygon(poly)
                    continue
                from PySide6.QtGui import QPixmap as _QPixmap
                pm = _QPixmap.fromImage(tex_img)
                zoom = self._tex_zooms.get(role, 1.0) or 1.0
                brush = QBrush(pm)
                xf = QTransform()
                xf.scale(zoom, zoom)
                brush.setTransform(xf)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                for h in hex_list:
                    corners = hex_corners(layout, h)
                    poly = QPolygonF([QPointF(x, y) for x, y in corners])
                    painter.drawPolygon(poly)

        # Draw fill edges between different terrains
        if self._result.edge_borders:
            from app.hex.hex_math import hex_edge_key, hex_edge_vertices
            for hex_a, hex_b, color, _tex_id in self._result.edge_borders:
                # Find the direction from hex_a to hex_b
                for d in range(6):
                    from app.hex.hex_math import hex_neighbor
                    if hex_neighbor(hex_a, d) == hex_b:
                        v1, v2 = hex_edge_vertices(layout, hex_a, d)
                        pen = QPen(color, max(1.0, cfg.hex_size * 0.08))
                        pen.setCosmetic(False)
                        painter.setPen(pen)
                        painter.drawLine(
                            QPointF(v1[0], v1[1]), QPointF(v2[0], v2[1])
                        )
                        break

        # Draw rivers on top
        if self._result.river_edges:
            pen = QPen(QColor("#4488ff"), max(1.0, cfg.hex_size * 0.06))
            pen.setCosmetic(False)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for hex_a, hex_b in self._result.river_edges:
                ax, ay = hex_to_pixel(layout, hex_a)
                bx, by = hex_to_pixel(layout, hex_b)
                painter.drawLine(QPointF(ax, ay), QPointF(bx, by))

        painter.end()


# ---------------------------------------------------------------------------
# Main dialog
# ---------------------------------------------------------------------------

class RandomMapDialog(QDialog):
    """Non-modal dialog for creating a procedurally generated random map."""

    def __init__(self, project: Project, command_stack: CommandStack, parent=None):
        super().__init__(parent)
        self._project = project
        self._command_stack = command_stack
        self._result: MapGenerationResult | None = None

        # Current terrain colors (role -> QColor)
        self._terrain_colors: dict[str, QColor] = {
            role: QColor(hex_str) for role, hex_str in _DEFAULT_COLORS.items()
        }
        # Current terrain textures (role -> texture_id or None)
        self._terrain_textures: dict[str, str | None] = {
            role: None for role in _DEFAULT_COLORS
        }
        # Per-role texture zoom (role -> float, 1.0 = native size)
        self._terrain_tex_zooms: dict[str, float] = {
            role: 1.0 for role in _DEFAULT_COLORS
        }
        # Shared thumbnail cache (persists across TexturePickerDialog openings)
        self._thumb_cache: dict[str, QPixmap] = {}

        self.setWindowTitle("Create Random Map")
        # Two-column layout needs horizontal headroom: left column holds the
        # static config groups, right column the seed + preview.
        self.setMinimumWidth(820)
        self.resize(1000, 680)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self._build_ui()
        self._load_initial_palette()
        self._on_preview()  # generate initial preview

    # ----- UI construction --------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(6)

        # Two-column layout: static config on the left, seed + preview on
        # the right.  Bottom button row (Apply / Close) spans both.
        two_col = QHBoxLayout()
        two_col.setSpacing(8)
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        right_col = QVBoxLayout()
        right_col.setSpacing(6)

        # -- Map Type --
        grp = QGroupBox("Map Type")
        form = QFormLayout(grp)
        self._type_combo = QComboBox()
        self._type_combo.addItems(["Continental", "Coast", "Island"])
        self._type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Type:", self._type_combo)

        self._coast_side_combo = QComboBox()
        self._coast_side_combo.addItems(["North", "South", "East", "West"])
        self._coast_side_combo.setCurrentIndex(1)  # default South
        self._coast_side_label = QLabel("Coast side:")
        form.addRow(self._coast_side_label, self._coast_side_combo)
        self._coast_side_label.setVisible(False)
        self._coast_side_combo.setVisible(False)
        left_col.addWidget(grp)

        # -- Terrain parameters --
        grp = QGroupBox("Terrain")
        form = QFormLayout(grp)

        self._water_slider, self._water_label = self._make_slider(0, 100, 15)
        form.addRow("Water:", self._make_slider_row(self._water_slider, self._water_label))

        self._mountain_slider, self._mountain_label = self._make_slider(0, 100, 40)
        form.addRow("Mountains:", self._make_slider_row(self._mountain_slider, self._mountain_label))

        self._max_hill_combo = QComboBox()
        self._max_hill_combo.addItems(["Hill 1", "Hill 2", "Hill 3"])
        self._max_hill_combo.setCurrentIndex(2)  # default Hill 3
        form.addRow("Max Level:", self._max_hill_combo)

        self._forest_slider, self._forest_label = self._make_slider(0, 100, 35)
        form.addRow("Forest:", self._make_slider_row(self._forest_slider, self._forest_label))

        self._forest_hill_slider, self._forest_hill_label = self._make_slider(0, 100, 0)
        self._forest_hill_slider.setToolTip(
            "Forest patches inside hill regions (only where fully surrounded by hills)"
        )
        form.addRow("Forest on Hill:", self._make_slider_row(self._forest_hill_slider, self._forest_hill_label))

        # Transition style: Hexside Edges (bisheriges Verhalten) /
        # Grunge Fills (neue per-role Grunge-Layer) / None.
        self._transition_combo = QComboBox()
        self._transition_combo.addItem("Hexside Edges", "hexside")
        self._transition_combo.addItem("Grunge Fills",  "grunge")
        self._transition_combo.addItem("None",          "none")
        self._transition_combo.setCurrentIndex(0)
        self._transition_combo.currentIndexChanged.connect(
            lambda _: self._on_preview()
        )
        self._transition_combo.setToolTip(
            "How terrain transitions should be rendered:\n"
            "• Hexside Edges: a Hexside layer with coloured edges between\n"
            "  different terrains (classic behaviour).\n"
            "• Grunge Fills: one Fill layer per non-ground role, drawn in\n"
            "  Grunge mode so each terrain gets an organic inset boundary\n"
            "  (hills use the Smooth preset, water/forest the Irregular one).\n"
            "• None: no transition decoration."
        )
        form.addRow("Transitions:", self._transition_combo)

        left_col.addWidget(grp)

        # -- Terrain Fills --
        grp = QGroupBox("Terrain Fills")
        form = QFormLayout(grp)

        self._palette_combo = QComboBox()
        palettes = list_palettes()
        self._palette_combo.addItems(palettes)
        if "Classic" in palettes:
            self._palette_combo.setCurrentText("Classic")
        self._palette_combo.currentTextChanged.connect(self._on_palette_changed)
        form.addRow("Palette:", self._palette_combo)

        # Terrain role combos + color buttons + texture buttons
        self._role_combos: dict[str, QComboBox] = {}
        self._role_btns: dict[str, QPushButton] = {}
        self._role_tex_btns: dict[str, QPushButton] = {}
        roles = [
            ("ground", "Ground:"),
            ("hill1", "Hill 1:"),
            ("hill2", "Hill 2:"),
            ("hill3", "Hill 3:"),
            ("water", "Water:"),
            ("forest", "Forest:"),
        ]
        # Per-role zoom spinboxes (one per terrain row)
        self._role_tex_zoom_spins: dict[str, QDoubleSpinBox] = {}

        for role, label in roles:
            combo = QComboBox()
            combo.setMinimumWidth(100)
            btn = QPushButton()
            btn.setFixedSize(24, 24)
            self._update_color_btn(btn, self._terrain_colors[role])
            btn.clicked.connect(lambda checked=False, r=role: self._pick_color(r))
            combo.currentIndexChanged.connect(
                lambda idx, r=role, c=combo: self._on_role_combo_changed(r, c)
            )

            # Texture button (shows a 24×24 preview icon; "None" when empty)
            tex_btn = QPushButton("None")
            tex_btn.setFixedSize(60, 28)
            tex_btn.setIconSize(QSize(22, 22))
            tex_btn.setToolTip("Click to select texture, right-click to clear")
            tex_btn.clicked.connect(lambda checked=False, r=role: self._pick_texture(r))
            tex_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            tex_btn.customContextMenuRequested.connect(
                lambda pos, r=role: self._clear_texture(r)
            )

            # Per-texture zoom (only used when a texture is set)
            tex_zoom_spin = QDoubleSpinBox()
            tex_zoom_spin.setRange(0.1, 5.0)
            tex_zoom_spin.setSingleStep(0.1)
            tex_zoom_spin.setDecimals(2)
            tex_zoom_spin.setSuffix("×")
            tex_zoom_spin.setValue(1.0)
            tex_zoom_spin.setFixedWidth(70)
            tex_zoom_spin.setToolTip("Texture zoom (only applies when a texture is set).")
            tex_zoom_spin.setEnabled(False)
            tex_zoom_spin.valueChanged.connect(
                lambda v, r=role: self._on_tex_zoom_changed(r, v)
            )

            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.addWidget(combo, 1)
            hl.addWidget(btn)
            hl.addWidget(tex_btn)
            hl.addWidget(tex_zoom_spin)
            form.addRow(label, row)

            self._role_combos[role] = combo
            self._role_btns[role] = btn
            self._role_tex_btns[role] = tex_btn
            self._role_tex_zoom_spins[role] = tex_zoom_spin

        left_col.addWidget(grp)
        left_col.addStretch(1)

        # -- Seed --
        grp = QGroupBox("Seed")
        hl = QHBoxLayout(grp)
        self._seed_spin = QSpinBox()
        self._seed_spin.setRange(0, 999999)
        self._seed_spin.setValue(_random_mod.randint(0, 999999))
        hl.addWidget(self._seed_spin, 1)
        randomize_btn = QPushButton("Randomize")
        randomize_btn.clicked.connect(
            lambda: self._seed_spin.setValue(_random_mod.randint(0, 999999))
        )
        hl.addWidget(randomize_btn)
        self._seed_spin.valueChanged.connect(self._on_seed_changed)
        right_col.addWidget(grp)

        # -- Preview --
        grp = QGroupBox("Preview")
        vl = QVBoxLayout(grp)
        self._preview = _MapPreviewWidget()
        vl.addWidget(self._preview)
        # Reload button: regenerate the preview with the CURRENT seed so the
        # user can re-roll fills / textures / sliders without changing the
        # underlying layout.
        preview_btn_row = QHBoxLayout()
        preview_btn_row.addStretch()
        self._reload_preview_btn = QPushButton("Reload Preview")
        self._reload_preview_btn.setToolTip(
            "Regenerate the preview with the current seed "
            "(apply colour / texture / slider changes without rolling a new map)."
        )
        self._reload_preview_btn.clicked.connect(self._on_reload_preview)
        preview_btn_row.addWidget(self._reload_preview_btn)
        vl.addLayout(preview_btn_row)
        right_col.addWidget(grp, 1)

        # Wire the two columns into the dialog.  Left column holds static
        # config (static widgets, no stretch); right column grows with the
        # dialog so the preview gets the available space.
        left_wrap = QWidget()
        left_wrap.setLayout(left_col)
        right_wrap = QWidget()
        right_wrap.setLayout(right_col)
        two_col.addWidget(left_wrap, 0)
        two_col.addWidget(right_wrap, 1)
        root.addLayout(two_col, 1)

        # -- Bottom buttons (span both columns) --
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._apply_btn = QPushButton("Apply")
        self._apply_btn.setDefault(True)
        self._apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(self._apply_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    # ----- Helpers ----------------------------------------------------------

    @staticmethod
    def _make_slider(lo: int, hi: int, default: int) -> tuple[QSlider, QLabel]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(default)
        label = QLabel(str(default))
        label.setFixedWidth(28)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider.valueChanged.connect(lambda v, lbl=label: lbl.setText(str(v)))
        return slider, label

    @staticmethod
    def _make_slider_row(slider: QSlider, label: QLabel) -> QWidget:
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(slider, 1)
        hl.addWidget(label)
        return w

    @staticmethod
    def _update_color_btn(btn: QPushButton, color: QColor) -> None:
        btn.setStyleSheet(
            f"background-color: {color.name()}; border: 1px solid #555;"
        )

    def _pick_color(self, role: str) -> None:
        from PySide6.QtWidgets import QColorDialog
        color = QColorDialog.getColor(self._terrain_colors[role], self, f"Pick {role} color")
        if color.isValid():
            self._terrain_colors[role] = color
            self._update_color_btn(self._role_btns[role], color)

    # ----- Texture handling -------------------------------------------------

    def _pick_texture(self, role: str) -> None:
        dlg = TexturePickerDialog(
            self,
            selected_id=self._terrain_textures.get(role),
            thumb_cache=self._thumb_cache,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.selected_texture is not None:
                self._terrain_textures[role] = dlg.selected_texture.id
                self._update_tex_btn(role, dlg.selected_texture)
            else:
                self._terrain_textures[role] = None
                self._update_tex_btn(role, None)

    def _clear_texture(self, role: str) -> None:
        self._terrain_textures[role] = None
        self._update_tex_btn(role, None)

    def _update_tex_btn(self, role: str, tex: 'LibraryTexture | None') -> None:
        """Update the texture button: show a thumbnail icon when a texture is
        set, otherwise the text 'None'.  Also enables/disables the per-role
        zoom spinbox."""
        from PySide6.QtGui import QIcon
        btn = self._role_tex_btns[role]
        zoom_spin = self._role_tex_zoom_spins.get(role)
        if tex is not None:
            from app.io.texture_thumb_cache import load_thumb
            pm = load_thumb(tex.file_path(), 22)
            if pm is not None:
                btn.setIcon(QIcon(pm))
            btn.setText("")
            btn.setStyleSheet("border: 1px solid #4488ff;")
            btn.setToolTip(
                f"Texture: {tex.display_name}\nRight-click to clear"
            )
            if zoom_spin is not None:
                zoom_spin.setEnabled(True)
        else:
            btn.setIcon(QIcon())
            btn.setText("None")
            btn.setStyleSheet("")
            btn.setToolTip("Click to select texture, right-click to clear")
            if zoom_spin is not None:
                zoom_spin.setEnabled(False)

    def _on_tex_zoom_changed(self, role: str, value: float) -> None:
        """Store the per-role texture zoom (used by preview + apply)."""
        self._terrain_tex_zooms[role] = float(value)

    # ----- Palette handling -------------------------------------------------

    def _load_initial_palette(self) -> None:
        name = self._palette_combo.currentText()
        if name:
            self._on_palette_changed(name)

    def _on_palette_changed(self, name: str) -> None:
        try:
            palette = load_palette(name)
        except FileNotFoundError:
            return

        # Populate role combos with palette color names
        for combo in self._role_combos.values():
            combo.blockSignals(True)
            combo.clear()
            for pc in palette.colors:
                combo.addItem(pc.name, pc.color)
            combo.blockSignals(False)

        # Auto-assign colors to roles by name matching
        self._auto_assign_palette(palette)

    def _auto_assign_palette(self, palette: ColorPalette) -> None:
        for role, keywords in _ROLE_KEYWORDS.items():
            combo = self._role_combos[role]
            matched = False
            for i, pc in enumerate(palette.colors):
                name_lower = pc.name.lower()
                if any(kw in name_lower for kw in keywords):
                    combo.setCurrentIndex(i)
                    self._terrain_colors[role] = QColor(pc.color)
                    self._update_color_btn(self._role_btns[role], self._terrain_colors[role])
                    matched = True
                    break
            if not matched and combo.count() > 0:
                # Use first available color as fallback
                combo.setCurrentIndex(0)
                self._terrain_colors[role] = QColor(combo.itemData(0))
                self._update_color_btn(self._role_btns[role], self._terrain_colors[role])

    def _on_role_combo_changed(self, role: str, combo: QComboBox) -> None:
        idx = combo.currentIndex()
        if idx >= 0:
            color_str = combo.itemData(idx)
            if color_str:
                self._terrain_colors[role] = QColor(color_str)
                self._update_color_btn(self._role_btns[role], self._terrain_colors[role])

    # ----- Map type ---------------------------------------------------------

    def _on_seed_changed(self, _value: int) -> None:
        self._on_preview()

    def _on_type_changed(self, index: int) -> None:
        is_coast = self._type_combo.currentText() == "Coast"
        self._coast_side_label.setVisible(is_coast)
        self._coast_side_combo.setVisible(is_coast)

    # ----- Generation -------------------------------------------------------

    def _build_settings(self) -> GeneratorSettings:
        colors = TerrainColors(
            ground=QColor(self._terrain_colors["ground"]),
            hill1=QColor(self._terrain_colors["hill1"]),
            hill2=QColor(self._terrain_colors["hill2"]),
            hill3=QColor(self._terrain_colors["hill3"]),
            water=QColor(self._terrain_colors["water"]),
            forest=QColor(self._terrain_colors["forest"]),
        )
        # Collect role->texture_id mapping (only roles with texture set)
        role_textures: dict[str, str] = {}
        for role, tex_id in self._terrain_textures.items():
            if tex_id is not None:
                role_textures[role] = tex_id

        # Only generate hexside edge-borders when the transition style is
        # explicitly "hexside".  Grunge-mode handles transitions on its own
        # via per-role Grunge FillLayers (built in _on_apply).
        transition_style = self._transition_combo.currentData() or "hexside"
        return GeneratorSettings(
            map_type=self._type_combo.currentText().lower(),
            coast_side=self._coast_side_combo.currentText().lower(),
            water_pct=self._water_slider.value() / 100.0,
            mountain_pct=self._mountain_slider.value() / 100.0,
            forest_pct=self._forest_slider.value() / 100.0,
            forest_on_hill_pct=self._forest_hill_slider.value() / 100.0,
            river_count=0,
            fill_edges=(transition_style == "hexside"),
            colors=colors,
            seed=self._seed_spin.value(),
            grid_config=self._project.grid_config,
            max_hill_level=self._max_hill_combo.currentIndex() + 1,
            role_textures=role_textures if role_textures else None,
            texture_zoom=1.0,  # per-role zoom is applied in _on_apply instead
        )

    def _on_preview(self) -> None:
        settings = self._build_settings()
        self._result = generate_map(settings)
        # Forward per-role texture mapping + zoom to the preview widget so
        # textured hexes render with the real tile instead of just colour.
        role_textures = {
            r: t for r, t in self._terrain_textures.items() if t
        }
        self._preview.set_data(
            self._result, self._project.grid_config,
            tex_zooms=dict(self._terrain_tex_zooms),
            role_textures=role_textures,
        )

    def _on_reload_preview(self) -> None:
        """Regenerate the preview with the CURRENT seed (no new random seed).

        Used after the user changes colours, textures, or terrain sliders
        and wants to see the effect on the already-rolled layout.
        """
        self._on_preview()

    def _on_apply(self) -> None:
        # Generate if not previewed yet
        if self._result is None:
            self._on_preview()

        if self._result is None:
            return

        # Find the fill layer
        fill_layer = None
        for layer in self._project.layer_stack:
            if isinstance(layer, FillLayer):
                fill_layer = layer
                break

        if fill_layer is None:
            return

        # Role labels for layer names
        role_labels = {
            "ground": "Ground", "hill1": "Hill 1", "hill2": "Hill 2",
            "hill3": "Hill 3", "water": "Water", "forest": "Forest",
        }

        transition_style = self._transition_combo.currentData() or "hexside"

        # When Grunge-Fills transition style is active, the per-role
        # Grunge FillLayers already carry the role's texture (see
        # _build_grunge_layers → paint_mode='texture', texture_id=...).
        # Creating a second Hex-mode texture Fill layer for the same
        # role would stack identical textures below the grunge contour
        # AND punch holes in the base Ground layer at those hexes.
        # Skip texture_layers entirely for roles that will land in
        # grunge_layers (i.e. every non-ground role) when grunge mode
        # is active.
        grunge_roles: set[str] = set()
        if transition_style == "grunge":
            # Roles handled by _build_grunge_layers are every non-ground
            # role present in the terrain.  Mirror its selection here so
            # we don't accidentally allow a texture layer for a role the
            # grunge pass will also cover.
            grunge_roles = {
                role for role in (self._result.texture_fills or {}).keys()
                if role != "ground"
            }
            # Also include roles that have NO texture but do get a grunge
            # layer (e.g. a colour-only Water with Grunge transition).
            if self._result.terrain_by_hex:
                grunge_roles.update(
                    r for r in self._result.terrain_by_hex.values()
                    if r != "ground"
                )

        # Build separate texture layers per role (per-role zoom) — SKIP
        # any role that will be delivered as a Grunge layer instead.
        texture_layers: list[tuple[str, dict[Hex, HexTexture]]] = []
        textured_hexes: set[Hex] = set()
        if self._result.texture_fills:
            for role, hex_list in self._result.texture_fills.items():
                if role in grunge_roles:
                    continue
                tex_id = self._terrain_textures.get(role)
                if tex_id is None:
                    continue
                layer_name = role_labels.get(role, role.title())
                zoom = float(self._terrain_tex_zooms.get(role, 1.0))
                tex_fills = {
                    h: HexTexture(texture_id=tex_id, zoom=zoom)
                    for h in hex_list
                }
                texture_layers.append((layer_name, tex_fills))
                textured_hexes.update(hex_list)

        # Base "Ground" fill layer: must be COMPLETELY filled (no holes)
        # regardless of which transition style is active.  Hexes that
        # will be covered by a texture layer or a grunge layer still get
        # the GROUND colour on the base layer so any transparency /
        # soft-edge contour of the overlay reads against a consistent
        # backdrop instead of an empty canvas.
        ground_color = QColor(self._terrain_colors["ground"])
        new_fills = {
            h: (c if h not in textured_hexes else ground_color)
            for h, c in self._result.fills.items()
        }

        # Build per-role Grunge layers when "Grunge Fills" transition style
        # was selected.  Each non-ground role becomes its own FillLayer with
        # grunge entries on all of its hexes.
        grunge_layers = None
        if transition_style == "grunge":
            grunge_layers = self._build_grunge_layers(role_labels)
            # Repaint every grunge-covered hex with the GROUND colour so
            # the grunge contour sits on a gap-free Ground backdrop (see
            # the comment above — this preserves the invariant across
            # grunge mode as well).
            hexes_on_grunge: set[Hex] = set()
            for _name, gfills in grunge_layers:
                hexes_on_grunge.update(gfills.keys())
            new_fills = {
                h: (c if h not in hexes_on_grunge else ground_color)
                for h, c in new_fills.items()
            }

        # Defensive: when Grunge-Fills mode is active, NEVER create a
        # hexside Edges layer — even if the cached preview result still
        # carries edge_borders from an earlier run.  The Grunge layers
        # already encode terrain transitions via their contour.
        edge_borders_to_use = (
            [] if transition_style == "grunge"
            else self._result.edge_borders
        )

        # Create and execute the command
        cmd = RandomMapCommand(
            fill_layer=fill_layer,
            layer_stack=self._project.layer_stack,
            new_fills=new_fills,
            river_edges=[],
            river_preset=None,
            edge_borders=edge_borders_to_use,
            texture_layers=texture_layers if texture_layers else None,
            texture_zoom=1.0,  # per-role zoom already applied via tex_fills above
            grunge_layers=grunge_layers,
        )
        self._command_stack.execute(cmd)
        self.close()

    # ----- Grunge transition style -----------------------------------------

    def _build_grunge_layers(
        self, role_labels: dict[str, str],
    ) -> list[tuple[str, dict]]:
        """Produce one (layer_name, {hex: GrungeFill}) tuple per non-ground
        role that has at least one hex assigned.

        Preset mapping per user spec:
          * Hill 1 / Hill 2 / Hill 3 → Smooth preset
          * Water / Forest           → Irregular preset

        Hill hierarchy: a hex at Hill 3 is also included in the Hill 2 and
        Hill 1 layers; a hex at Hill 2 is also included in Hill 1.  This way
        each higher-level hill reads as "built on top of" the lower level,
        matching the user's mental model of nested contour rings.
        """
        from app.layers.fill_layer import GrungeFill as _GF
        import hashlib as _hashlib

        if self._result is None or self._result.terrain_by_hex is None:
            return []

        smooth = dict(distance=0.10, in_shift=1.10, out_shift=1.50,
                      points=2, jitter=0.3)
        irregular = dict(distance=0.15, in_shift=1.00, out_shift=1.00,
                         points=9, jitter=0.8)
        preset_for_role = {
            "hill1": smooth, "hill2": smooth, "hill3": smooth,
            "water": irregular, "forest": irregular,
        }

        # Role → set of hex coords for THIS layer.  Hill levels use a nested
        # containment rule: each lower hill level also contains every hex of
        # the higher levels, so hill1 ⊇ hill2 ⊇ hill3.  Non-hill roles are
        # one layer = one role's hexes only.
        #
        # Forest-on-Hill hexes (originally hill, overlaid with forest) are
        # painted as "forest on Hill 1":  they go into the Forest Grunge
        # layer AND the Hill 1 Grunge layer, but NOT into Hill 2 / Hill 3.
        # This matches the user's mental model of forest growing on a low
        # hill, rather than a stacked hill-ring beneath the forest.
        forest_on_hill = self._result.forest_on_hill_hexes or set()
        by_role: dict[str, list[Hex]] = {}
        hill_members: dict[str, set[Hex]] = {
            "hill1": set(), "hill2": set(), "hill3": set(),
        }
        other_members: dict[str, list[Hex]] = {}
        for h, role in self._result.terrain_by_hex.items():
            if role == "ground":
                continue
            if role == "hill3":
                hill_members["hill3"].add(h)
                hill_members["hill2"].add(h)
                hill_members["hill1"].add(h)
            elif role == "hill2":
                hill_members["hill2"].add(h)
                hill_members["hill1"].add(h)
            elif role == "hill1":
                hill_members["hill1"].add(h)
            elif role == "forest" and h in forest_on_hill:
                # Forest-on-Hill: also add to Hill 1 (but not Hill 2/3)
                other_members.setdefault("forest", []).append(h)
                hill_members["hill1"].add(h)
            else:
                other_members.setdefault(role, []).append(h)
        # Convert hill sets to lists (stable iteration order)
        for role, hexes in hill_members.items():
            if hexes:
                by_role[role] = sorted(hexes, key=lambda h: (h.q, h.r))
        # Other roles
        for role, hexes in other_members.items():
            by_role[role] = hexes

        def _seed(h: Hex) -> int:
            key = f"{h.q},{h.r}".encode()
            return int(_hashlib.sha1(key).hexdigest()[:8], 16)

        out: list[tuple[str, dict]] = []
        for role, hex_list in by_role.items():
            params = preset_for_role.get(role, smooth)
            layer_name = f"{role_labels.get(role, role.title())} Grunge"
            # Paint mode: texture when the user picked one, else colour
            tex_id = self._terrain_textures.get(role)
            paint_mode = "texture" if tex_id else "color"
            color_hex = QColor(self._terrain_colors[role]).name()
            tex_zoom = float(self._terrain_tex_zooms.get(role, 1.0))
            gfills: dict[Hex, _GF] = {}
            for h in hex_list:
                if paint_mode == "texture":
                    gfills[h] = _GF(
                        paint_mode="texture",
                        texture_id=tex_id or "",
                        texture_zoom=tex_zoom,
                        distance=params["distance"],
                        in_shift=params["in_shift"],
                        out_shift=params["out_shift"],
                        points=params["points"],
                        jitter=params["jitter"],
                        seed=_seed(h),
                    )
                else:
                    gfills[h] = _GF(
                        paint_mode="color",
                        color=color_hex,
                        distance=params["distance"],
                        in_shift=params["in_shift"],
                        out_shift=params["out_shift"],
                        points=params["points"],
                        jitter=params["jitter"],
                        seed=_seed(h),
                    )
            out.append((layer_name, gfills))
        return out
