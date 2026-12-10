"""Sidebar dock widgets for expanded asset/texture/preset browsing."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (
    QCheckBox,
    QDockWidget,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.io.asset_library import LibraryAsset
from app.io.brush_library import LibraryBrush
from app.io.border_preset_manager import (
    BorderPreset,
    list_border_presets,
    load_border_preset,
)
from app.io.draw_preset_manager import (
    DrawPreset,
    list_draw_presets,
    load_draw_preset,
)
from app.io.hexside_preset_manager import (
    HexsidePreset,
    list_hexside_presets,
    load_hexside_preset,
)
from app.io.path_preset_manager import (
    PathPreset,
    list_path_presets,
    load_path_preset,
)
from app.io.text_preset_manager import (
    TextPreset,
    list_text_presets,
    load_text_preset,
)
from app.io.texture_cache import get_texture_image
from app.io.texture_library import LibraryTexture
from app.panels.tool_options.helpers import install_texture_doubleclick

SIDEBAR_THUMB = 80
SIDEBAR_COLS = 3
_BRUSH_DARK_BG = QColor("#2b2b2b")


class BrushBrowserSidebar(QDockWidget):
    """Expanded brush browser sidebar for selecting brushes from the library."""

    brush_clicked = Signal(object)  # emits LibraryBrush
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Brush Browser", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(320)

        self._thumb_cache: dict[str, QPixmap] = {}
        self._buttons: dict[str, QToolButton] = {}
        self._selected_id: str | None = None

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(6)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._grid_container)
        layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_brushes(
        self, brushes: list[LibraryBrush], selected_id: str | None = None
    ):
        """Update the displayed brushes."""
        self._selected_id = selected_id

        for btn in self._buttons.values():
            self._grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        for i, brush in enumerate(brushes):
            btn = self._make_thumb(brush)
            row = i // SIDEBAR_COLS
            col = i % SIDEBAR_COLS
            self._grid_layout.addWidget(btn, row, col)
            self._buttons[brush.id] = btn

        self._update_selection()

    def set_selected(self, brush_id: str | None):
        """Update selection highlight."""
        self._selected_id = brush_id
        self._update_selection()

    def invalidate_cache(self):
        """Clear thumbnail cache (call after catalog changes)."""
        self._thumb_cache.clear()

    def _make_thumb(self, brush: LibraryBrush) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(SIDEBAR_THUMB + 16, SIDEBAR_THUMB + 28)
        btn.setToolTip(f"{brush.display_name}\n{brush.category}")

        pixmap = self._get_thumb(brush)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(SIDEBAR_THUMB, SIDEBAR_THUMB))

        btn.setText(brush.display_name[:12])
        btn.setStyleSheet("QToolButton { padding: 2px; }")
        btn.clicked.connect(
            lambda checked=False, b=brush: self._on_clicked(b)
        )
        return btn

    def _get_thumb(self, brush: LibraryBrush) -> QPixmap | None:
        """Brush sidebar thumbnail via the shared disk cache + fast
        scaled-decode (same idiom as the Draw-tool brush grid)."""
        if brush.id in self._thumb_cache:
            return self._thumb_cache[brush.id]
        if not brush.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        src = load_thumb(brush.file_path(), SIDEBAR_THUMB)
        if src is None:
            return None
        result = QPixmap(SIDEBAR_THUMB, SIDEBAR_THUMB)
        result.fill(_BRUSH_DARK_BG)
        p = QPainter(result)
        x = (SIDEBAR_THUMB - src.width()) // 2
        y = (SIDEBAR_THUMB - src.height()) // 2
        p.drawPixmap(x, y, src)
        p.end()
        self._thumb_cache[brush.id] = result
        return result

    def _on_clicked(self, brush: LibraryBrush):
        self._selected_id = brush.id
        self._update_selection()
        self.brush_clicked.emit(brush)

    def _update_selection(self):
        for brush_id, btn in self._buttons.items():
            if self._selected_id and brush_id == self._selected_id:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; "
                    "border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 2px; }")

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class AssetBrowserSidebar(QDockWidget):
    """Expanded asset browser sidebar for better asset overview."""

    asset_clicked = Signal(object)  # emits LibraryAsset
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Asset Browser", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(350)

        self._thumb_cache: dict[str, QPixmap] = {}
        self._buttons: dict[str, QPushButton] = {}
        self._selected_id: str | None = None
        self._multi_selected_ids: set[str] = set()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(6)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._grid_container)
        layout.addWidget(self._scroll)

        self.setWidget(container)

    def invalidate_cache(self) -> None:
        """Clear the thumbnail cache so stale images are not shown after catalog changes."""
        self._thumb_cache.clear()

    def set_assets(
        self, assets: list[LibraryAsset], selected_id: str | None = None
    ):
        """Update the displayed assets."""
        self._selected_id = selected_id

        for btn in self._buttons.values():
            self._grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        for i, asset in enumerate(assets):
            btn = self._make_thumb(asset)
            row = i // SIDEBAR_COLS
            col = i % SIDEBAR_COLS
            self._grid_layout.addWidget(btn, row, col)
            self._buttons[asset.id] = btn

        self._update_selection()

    def set_selected(self, asset_id: str | None):
        """Update selection highlight (single-select mode)."""
        self._selected_id = asset_id
        self._multi_selected_ids.clear()
        self._update_selection()

    def set_multi_selected(self, ids: set[str]):
        """Update selection highlights for multi-select mode (randomize)."""
        self._selected_id = None
        self._multi_selected_ids = set(ids)
        self._update_selection()

    def _make_thumb(self, asset: LibraryAsset) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(SIDEBAR_THUMB + 16, SIDEBAR_THUMB + 28)
        game_info = f"  ({asset.game})" if asset.game else ""
        btn.setToolTip(f"{asset.display_name}{game_info}\n{asset.category}")

        pixmap = self._get_thumb(asset)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(SIDEBAR_THUMB, SIDEBAR_THUMB))

        btn.setText(asset.display_name[:12])
        btn.setStyleSheet(
            "QToolButton { padding: 2px; }"
        )
        btn.clicked.connect(
            lambda checked=False, a=asset: self._on_clicked(a)
        )
        return btn

    def _get_thumb(self, asset: LibraryAsset) -> QPixmap | None:
        """Asset sidebar thumbnail via the shared disk cache + fast
        scaled-decode (same idiom as the Asset-tool picker grid)."""
        if asset.id in self._thumb_cache:
            return self._thumb_cache[asset.id]
        if not asset.exists():
            return None
        from app.io.texture_thumb_cache import load_thumb
        pixmap = load_thumb(asset.file_path(), SIDEBAR_THUMB)
        if pixmap is None:
            return None
        self._thumb_cache[asset.id] = pixmap
        return pixmap

    def _on_clicked(self, asset: LibraryAsset):
        self._selected_id = asset.id
        self._update_selection()
        self.asset_clicked.emit(asset)

    def _update_selection(self):
        for asset_id, btn in self._buttons.items():
            if self._multi_selected_ids and asset_id in self._multi_selected_ids:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; "
                    "border: 2px solid #00cc44; }"
                )
            elif self._selected_id and asset_id == self._selected_id:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; "
                    "border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class TextureBrowserSidebar(QDockWidget):
    """Expanded texture browser sidebar for better texture overview."""

    texture_clicked = Signal(object)  # emits LibraryTexture
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Texture Browser", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(350)

        self._thumb_cache: dict[str, QPixmap] = {}
        self._buttons: dict[str, QToolButton] = {}
        self._selected_id: str | None = None

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(6)
        self._grid_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._grid_container)
        layout.addWidget(self._scroll)

        self.setWidget(container)
        # Cache signature of the last-rendered texture list to avoid
        # redundant rebuilds when the sidebar is toggled closed/open.
        self._last_signature: tuple[str, ...] | None = None
        # Progressive thumb loader (starts after set_textures with a pending list)
        from PySide6.QtCore import QTimer
        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(False)
        self._progress_timer.setInterval(0)  # process ASAP, batches of N
        self._progress_timer.timeout.connect(self._load_next_batch)
        self._progress_pending: list[tuple[str, LibraryTexture]] = []

    def invalidate_cache(self) -> None:
        """Clear the thumbnail cache so stale images are not shown after catalog changes."""
        self._thumb_cache.clear()
        self._last_signature = None

    def set_textures(
        self, textures: list[LibraryTexture], selected_id: str | None = None
    ):
        """Update the displayed textures.

        Fast path: when the texture list is identical to the previous call,
        only the selection highlight is updated (no widget rebuild).  This
        turns a toggle-close-then-open into an O(1) operation instead of
        rebuilding hundreds of QToolButtons.
        """
        new_signature = tuple(t.id for t in textures)
        prev_signature = getattr(self, "_last_signature", None)

        if prev_signature == new_signature:
            # Only selection may have changed
            self._selected_id = selected_id
            self._update_selection()
            return

        self._selected_id = selected_id

        self._progress_timer.stop()
        self._progress_pending = []

        for btn in self._buttons.values():
            self._grid_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        # Create empty button placeholders immediately (fast — no icon work).
        # Thumbnails are loaded progressively via a QTimer so the UI stays
        # responsive.
        for i, tex in enumerate(textures):
            btn = self._make_empty_thumb(tex)
            row = i // SIDEBAR_COLS
            col = i % SIDEBAR_COLS
            self._grid_layout.addWidget(btn, row, col)
            self._buttons[tex.id] = btn
            self._progress_pending.append((tex.id, tex))

        self._last_signature = new_signature
        self._update_selection()
        if self._progress_pending:
            self._progress_timer.start()

    def _load_next_batch(self) -> None:
        """Load thumbnails for the next ~20 pending buttons (one timer tick)."""
        batch = self._progress_pending[:20]
        del self._progress_pending[:20]
        for tex_id, tex in batch:
            btn = self._buttons.get(tex_id)
            if btn is None:
                continue
            pixmap = self._get_thumb(tex)
            if pixmap:
                btn.setIcon(QIcon(pixmap))
                btn.setIconSize(QSize(SIDEBAR_THUMB, SIDEBAR_THUMB))
        if not self._progress_pending:
            self._progress_timer.stop()

    def _make_empty_thumb(self, tex: LibraryTexture) -> QToolButton:
        """Create a thumbnail button without the icon (icon loaded later)."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(SIDEBAR_THUMB + 16, SIDEBAR_THUMB + 28)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")
        btn.setText(tex.display_name[:12])
        btn.setStyleSheet("QToolButton { padding: 2px; }")
        btn.clicked.connect(
            lambda checked=False, t=tex: self._on_clicked(t)
        )
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def set_selected(self, tex_id: str | None):
        """Update selection highlight."""
        self._selected_id = tex_id
        self._update_selection()

    def _make_thumb(self, tex: LibraryTexture) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setFixedSize(SIDEBAR_THUMB + 16, SIDEBAR_THUMB + 28)
        game_info = f"  ({tex.game})" if tex.game else ""
        btn.setToolTip(f"{tex.display_name}{game_info}\n{tex.category}\n(Double-click for full preview)")

        pixmap = self._get_thumb(tex)
        if pixmap:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(SIDEBAR_THUMB, SIDEBAR_THUMB))

        btn.setText(tex.display_name[:12])
        btn.setStyleSheet("QToolButton { padding: 2px; }")
        btn.clicked.connect(
            lambda checked=False, t=tex: self._on_clicked(t)
        )
        install_texture_doubleclick(
            btn, lambda t=tex: t.file_path(), lambda t=tex: t.display_name,
        )
        return btn

    def _get_thumb(self, tex: LibraryTexture) -> QPixmap | None:
        if tex.id in self._thumb_cache:
            return self._thumb_cache[tex.id]

        if not tex.exists():
            return None

        from app.io.texture_thumb_cache import load_thumb
        pixmap = load_thumb(tex.file_path(), SIDEBAR_THUMB)
        if pixmap is None:
            return None
        self._thumb_cache[tex.id] = pixmap
        return pixmap

    def _on_clicked(self, tex: LibraryTexture):
        self._selected_id = tex.id
        self._update_selection()
        self.texture_clicked.emit(tex)

    def _update_selection(self):
        for tex_id, btn in self._buttons.items():
            if self._selected_id and tex_id == self._selected_id:
                btn.setStyleSheet(
                    "QToolButton { padding: 2px; "
                    "border: 2px solid #00aaff; }"
                )
            else:
                btn.setStyleSheet("QToolButton { padding: 2px; }")

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Hexside preset preview rendering (shared by sidebar + tool options)
# ---------------------------------------------------------------------------

def render_hexside_preview(preset: HexsidePreset, w: int, h: int) -> QPixmap:
    """Render a preview pixmap for a hexside preset by running the real
    HexsideLayer paint pipeline on a straight synthetic edge.  That way
    the preview reflects every tool option of the preset — colour,
    texture, width, outline (colour + texture), opacity, hardness,
    shift, random waviness, taper, etc."""
    from app.layers.hexside_layer import HexsideLayer
    from app.models.hexside_object import HexsideObject

    pm = QPixmap(w, h)
    pm.fill(QColor("#d0d0d0"))

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    # Build a stand-alone 2-hex strip so we have one shared edge to
    # drop the hexside onto.  The edge geometry is manufactured
    # directly from the preview rect — no HexGridConfig needed.
    from app.hex.hex_math import Layout, FLAT_TOP
    import math as _m
    margin = max(10.0, preset.width + preset.outline_width * 2 + 4)
    y_center = h / 2.0
    x0 = margin; x1 = w - margin
    # Fake Layout: hex_size big enough so endpoint displacements stay
    # inside the preview rect.
    hex_r = max(h, 60) * 1.2
    layout = Layout(orientation=FLAT_TOP, size_x=hex_r, size_y=hex_r,
                    origin_x=0.0, origin_y=y_center)

    layer = HexsideLayer("preview")
    # Make the preset's flags visible (no grid clipping for this
    # stand-alone preview; otherwise the outline halo would be cropped).
    layer.clip_to_grid = False
    # --- Layer-level effects (shadow / bevel / structure) ---
    layer.shadow_enabled = bool(getattr(preset, "shadow_enabled", False))
    layer.shadow_type = getattr(preset, "shadow_type", "outer")
    layer.shadow_color = getattr(preset, "shadow_color", "#000000")
    layer.shadow_opacity = float(getattr(preset, "shadow_opacity", 0.5))
    layer.shadow_angle = float(getattr(preset, "shadow_angle", 120.0))
    layer.shadow_distance = float(getattr(preset, "shadow_distance", 5.0))
    layer.shadow_spread = float(getattr(preset, "shadow_spread", 0.0))
    layer.shadow_size = float(getattr(preset, "shadow_size", 5.0))
    layer.bevel_enabled = bool(getattr(preset, "bevel_enabled", False))
    layer.bevel_type = getattr(preset, "bevel_type", "inner")
    layer.bevel_angle = float(getattr(preset, "bevel_angle", 120.0))
    layer.bevel_size = float(getattr(preset, "bevel_size", 3.0))
    layer.bevel_depth = float(getattr(preset, "bevel_depth", 0.5))
    layer.bevel_highlight_color = getattr(preset, "bevel_highlight_color", "#ffffff")
    layer.bevel_highlight_opacity = float(getattr(preset, "bevel_highlight_opacity", 0.75))
    layer.bevel_shadow_color = getattr(preset, "bevel_shadow_color", "#000000")
    layer.bevel_shadow_opacity = float(getattr(preset, "bevel_shadow_opacity", 0.75))
    layer.structure_enabled = bool(getattr(preset, "structure_enabled", False))
    layer.structure_pattern_id = getattr(preset, "structure_pattern_id", None)
    layer.structure_scale = float(getattr(preset, "structure_scale", 1.0))
    layer.structure_depth = float(getattr(preset, "structure_depth", 50.0))
    layer.structure_invert = bool(getattr(preset, "structure_invert", False))
    layer.outline_above_effects = bool(getattr(preset, "outline_above_effects", False))

    # Inject a single HexsideObject pre-populated from the preset.
    tex_id = preset.texture_id if (
        preset.paint_mode == "texture" and preset.texture_id
    ) else None
    obj = HexsideObject(
        hex_a_q=0, hex_a_r=0, hex_b_q=1, hex_b_r=0,
        color=preset.color,
        width=float(preset.width),
        outline=bool(preset.outline),
        outline_color=preset.outline_color,
        outline_width=float(preset.outline_width),
        outline_texture_id=getattr(preset, "outline_texture_id", "") or "",
        outline_texture_zoom=float(getattr(preset, "outline_texture_zoom", 1.0)),
        outline_texture_rotation=float(getattr(preset, "outline_texture_rotation", 0.0)),
        shift=float(preset.shift),
        random=bool(preset.random),
        random_amplitude=float(preset.random_amplitude),
        random_distance=float(preset.random_distance),
        random_jitter=float(preset.random_jitter),
        random_endpoint=float(preset.random_endpoint),
        random_offset=float(preset.random_offset),
        taper=bool(preset.taper),
        taper_length=float(preset.taper_length),
        texture_id=tex_id,
        texture_zoom=float(preset.texture_zoom),
        texture_rotation=float(preset.texture_rotation),
        opacity=float(preset.opacity),
        outline_opacity=float(preset.outline_opacity),
        hardness=float(getattr(preset, "hardness", 1.0)),
    )
    layer.add_hexside(obj)

    # Override the layer's path builder so we don't need a real grid:
    # we just return a straight line from (x0, y_center) to (x1, y_center),
    # optionally with random waviness baked in.
    from PySide6.QtGui import QPainterPath
    def _straight_path(_layout, _obj, _eff_shift):
        p = QPainterPath()
        if _obj.random and _obj.random_amplitude > 0:
            # Simple sine waviness so the user sees random is active.
            n = max(16, int((x1 - x0) / 4))
            p.moveTo(x0, y_center)
            for i in range(1, n + 1):
                t = i / n
                px = x0 + (x1 - x0) * t
                py = y_center + _m.sin(t * _m.pi * 2.5) * _obj.random_amplitude
                p.lineTo(px, py)
        else:
            p.moveTo(x0, y_center + _obj.shift)
            p.lineTo(x1, y_center + _obj.shift)
        return p
    layer._get_cached_hexside_path = _straight_path  # type: ignore[attr-defined]

    # Teeth / lines decorators look weird on a straight line in preview;
    # the user sees them on the real canvas.  We just render the main
    # line + outline.
    layer.paint(painter, QRectF(0, 0, w, h), layout)
    painter.end()
    return pm


# ---------------------------------------------------------------------------
# Hexside preset sidebar
# ---------------------------------------------------------------------------

_PRESET_CARD_HEIGHT = 60
_PRESET_PREVIEW_HEIGHT = 30


class HexsidePresetSidebar(QDockWidget):
    """Expanded sidebar showing all hexside presets with rendered previews."""

    preset_clicked = Signal(str)  # emits preset name
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Hexside Presets", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(310)

        self._buttons: dict[str, QPushButton] = {}
        self._selected_name: str | None = None

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setSpacing(4)
        self._list_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._list_container)
        layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_presets(self, names: list[str], selected: str | None = None) -> None:
        """Rebuild the preset list from the given names."""
        self._selected_name = selected

        for btn in self._buttons.values():
            self._list_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        # Remove old stretch
        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for name in names:
            btn = self._make_card(name)
            self._list_layout.addWidget(btn)
            self._buttons[name] = btn

        self._list_layout.addStretch()
        self._update_selection()

    def set_selected(self, name: str | None) -> None:
        """Update selection highlight."""
        self._selected_name = name
        self._update_selection()

    def _make_card(self, name: str) -> QPushButton:
        """Create a preset card button with name + rendered preview."""
        btn = QPushButton()
        btn.setFixedHeight(_PRESET_CARD_HEIGHT)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        # Build card content as a widget inside the button
        card = QWidget(btn)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 4, 6, 4)
        card_layout.setSpacing(2)

        # Name label
        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; background: transparent;")
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout.addWidget(name_label)

        # Rendered preview
        preview_label = QLabel()
        preview_label.setFixedHeight(_PRESET_PREVIEW_HEIGHT)
        preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        try:
            preset = load_hexside_preset(name)
            pm = render_hexside_preview(preset, 240, _PRESET_PREVIEW_HEIGHT)
            preview_label.setPixmap(pm)
        except Exception:
            preview_label.setText("(error)")
        preview_label.setStyleSheet("background: transparent;")
        card_layout.addWidget(preview_label)

        btn.setStyleSheet("QPushButton { text-align: left; padding: 0px; }")
        btn.clicked.connect(lambda checked=False, n=name: self._on_clicked(n))

        # Resize card widget to match button size
        btn.resizeEvent = lambda e, c=card: c.setGeometry(
            0, 0, e.size().width(), e.size().height()
        )

        return btn

    def _on_clicked(self, name: str) -> None:
        self._selected_name = name
        self._update_selection()
        self.preset_clicked.emit(name)

    def _update_selection(self) -> None:
        for name, btn in self._buttons.items():
            if self._selected_name and name == self._selected_name:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; "
                    "border: 2px solid #00aaff; background: #2a3a4a; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Path preset preview rendering (shared by sidebar + tool options)
# ---------------------------------------------------------------------------

_PREVIEW_CAP_MAP = {
    "flat": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}


def _make_preview_pen(
    color: str, width: float, line_type: str,
    dash_length: float, gap_length: float,
    texture_id: str = "", texture_zoom: float = 1.0,
    texture_rotation: float = 0.0,
    dash_cap: str = "round",
) -> QPen:
    """Create a QPen with the specified path line type for preview rendering."""
    if texture_id:
        img = get_texture_image(texture_id)
        if img is not None:
            brush = QBrush(QPixmap.fromImage(img))
            brush_xf = QTransform()
            if texture_rotation != 0.0:
                brush_xf.rotate(texture_rotation)
            if texture_zoom != 1.0:
                brush_xf.scale(texture_zoom, texture_zoom)
            brush.setTransform(brush_xf)
            pen = QPen(brush, width)
        else:
            pen = QPen(QColor(color), width)
    else:
        pen = QPen(QColor(color), width)
    cap = _PREVIEW_CAP_MAP.get(dash_cap, Qt.PenCapStyle.RoundCap)
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    if line_type == "dashed":
        pw = max(width, 0.5)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([dash_length / pw, gap_length / pw])
    elif line_type == "dotted":
        pw = max(width, 0.5)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([0.1, gap_length / pw])

    return pen


def render_path_preview(preset: "PathPreset", w: int, h: int) -> QPixmap:
    """Render a preview pixmap for a path preset by running the real
    FreeformPathLayer paint pipeline on a straight synthetic stroke.
    Reflects BG2, BG, FG, ring mode, textures, hardness and opacity
    exactly as on the canvas."""
    from app.layers.freeform_path_layer import FreeformPathLayer
    from app.models.freeform_path_object import FreeformPathObject

    pm = QPixmap(w, h)
    pm.fill(QColor("#d0d0d0"))

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    # Inner margin large enough for the fattest background stroke's
    # outline halo, so nothing is clipped.
    max_w = max(
        preset.width,
        preset.bg_width if preset.bg_enabled else 0,
        getattr(preset, "bg2_width", 0.0)
        if getattr(preset, "bg2_enabled", False) else 0,
        getattr(preset, "bg3_width", 0.0)
        if getattr(preset, "bg3_enabled", False) else 0,
    )
    margin = max(10.0, max_w / 2 + 6)
    y_center = h / 2.0
    pts = [(margin, y_center), (w - margin, y_center)]

    layer = FreeformPathLayer("preview")
    layer.clip_to_grid = False
    # --- Layer-level effects (shadow / bevel / structure) ---
    layer.shadow_enabled = bool(getattr(preset, "shadow_enabled", False))
    layer.shadow_type = getattr(preset, "shadow_type", "outer")
    layer.shadow_color = getattr(preset, "shadow_color", "#000000")
    layer.shadow_opacity = float(getattr(preset, "shadow_opacity", 0.5))
    layer.shadow_angle = float(getattr(preset, "shadow_angle", 120.0))
    layer.shadow_distance = float(getattr(preset, "shadow_distance", 5.0))
    layer.shadow_spread = float(getattr(preset, "shadow_spread", 0.0))
    layer.shadow_size = float(getattr(preset, "shadow_size", 5.0))
    layer.bevel_enabled = bool(getattr(preset, "bevel_enabled", False))
    layer.bevel_type = getattr(preset, "bevel_type", "inner")
    layer.bevel_angle = float(getattr(preset, "bevel_angle", 120.0))
    layer.bevel_size = float(getattr(preset, "bevel_size", 3.0))
    layer.bevel_depth = float(getattr(preset, "bevel_depth", 0.5))
    layer.bevel_highlight_color = getattr(preset, "bevel_highlight_color", "#ffffff")
    layer.bevel_highlight_opacity = float(getattr(preset, "bevel_highlight_opacity", 0.75))
    layer.bevel_shadow_color = getattr(preset, "bevel_shadow_color", "#000000")
    layer.bevel_shadow_opacity = float(getattr(preset, "bevel_shadow_opacity", 0.75))
    layer.structure_enabled = bool(getattr(preset, "structure_enabled", False))
    layer.structure_pattern_id = getattr(preset, "structure_pattern_id", None)
    layer.structure_scale = float(getattr(preset, "structure_scale", 1.0))
    layer.structure_depth = float(getattr(preset, "structure_depth", 50.0))
    layer.structure_invert = bool(getattr(preset, "structure_invert", False))
    layer.outline_above_effects = bool(getattr(preset, "outline_above_effects", False))

    obj = FreeformPathObject(
        points=pts,
        smoothness=float(getattr(preset, "smoothness", 0.5)),
        color=preset.color,
        width=float(preset.width),
        line_type=preset.line_type,
        dash_length=float(preset.dash_length),
        gap_length=float(preset.gap_length),
        dash_cap=preset.dash_cap,
        texture_id=preset.texture_id or "",
        texture_zoom=float(preset.texture_zoom),
        texture_rotation=float(preset.texture_rotation),
        bg_enabled=bool(preset.bg_enabled),
        bg_color=preset.bg_color,
        bg_width=float(preset.bg_width),
        bg_line_type=preset.bg_line_type,
        bg_dash_length=float(preset.bg_dash_length),
        bg_gap_length=float(preset.bg_gap_length),
        bg_dash_cap=preset.bg_dash_cap,
        bg_texture_id=preset.bg_texture_id or "",
        bg_texture_zoom=float(preset.bg_texture_zoom),
        bg_texture_rotation=float(preset.bg_texture_rotation),
        bg2_enabled=bool(getattr(preset, "bg2_enabled", False)),
        bg2_color=getattr(preset, "bg2_color", "#000000"),
        bg2_width=float(getattr(preset, "bg2_width", 9.0)),
        bg2_line_type=getattr(preset, "bg2_line_type", "solid"),
        bg2_dash_length=float(getattr(preset, "bg2_dash_length", 6.0)),
        bg2_gap_length=float(getattr(preset, "bg2_gap_length", 4.0)),
        bg2_dash_cap=getattr(preset, "bg2_dash_cap", "flat"),
        bg2_texture_id=getattr(preset, "bg2_texture_id", "") or "",
        bg2_texture_zoom=float(getattr(preset, "bg2_texture_zoom", 1.0)),
        bg2_texture_rotation=float(getattr(preset, "bg2_texture_rotation", 0.0)),
        bg2_opacity=float(getattr(preset, "bg2_opacity", 1.0)),
        bg2_hardness=float(getattr(preset, "bg2_hardness", 1.0)),
        bg2_as_ring=bool(getattr(preset, "bg2_as_ring", False)),
        bg3_enabled=bool(getattr(preset, "bg3_enabled", False)),
        bg3_color=getattr(preset, "bg3_color", "#000000"),
        bg3_width=float(getattr(preset, "bg3_width", 12.0)),
        bg3_line_type=getattr(preset, "bg3_line_type", "solid"),
        bg3_dash_length=float(getattr(preset, "bg3_dash_length", 6.0)),
        bg3_gap_length=float(getattr(preset, "bg3_gap_length", 4.0)),
        bg3_dash_cap=getattr(preset, "bg3_dash_cap", "flat"),
        bg3_texture_id=getattr(preset, "bg3_texture_id", "") or "",
        bg3_texture_zoom=float(getattr(preset, "bg3_texture_zoom", 1.0)),
        bg3_texture_rotation=float(getattr(preset, "bg3_texture_rotation", 0.0)),
        bg3_opacity=float(getattr(preset, "bg3_opacity", 1.0)),
        bg3_hardness=float(getattr(preset, "bg3_hardness", 1.0)),
        bg3_as_ring=bool(getattr(preset, "bg3_as_ring", False)),
        opacity=float(preset.opacity),
        bg_opacity=float(preset.bg_opacity),
        bg_as_ring=bool(getattr(preset, "bg_as_ring", False)),
        hardness=float(getattr(preset, "hardness", 1.0)),
        bg_hardness=float(getattr(preset, "bg_hardness", 1.0)),
    )
    layer.add_path(obj)

    from app.hex.hex_math import Layout, FLAT_TOP
    layout = Layout(orientation=FLAT_TOP, size_x=h, size_y=h,
                    origin_x=0.0, origin_y=0.0)
    layer.paint(painter, QRectF(0, 0, w, h), layout)
    painter.end()
    return pm


# ---------------------------------------------------------------------------
# Path preset sidebar
# ---------------------------------------------------------------------------

class PathPresetSidebar(QDockWidget):
    """Expanded sidebar showing all path presets with rendered previews."""

    preset_clicked = Signal(str)  # emits preset name
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Path Presets", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(310)

        self._buttons: dict[str, QPushButton] = {}
        self._selected_name: str | None = None

        container = QWidget()
        sb_layout = QVBoxLayout(container)
        sb_layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setSpacing(4)
        self._list_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._list_container)
        sb_layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_presets(self, names: list[str], selected: str | None = None) -> None:
        """Rebuild the preset list from the given names."""
        self._selected_name = selected

        for btn in self._buttons.values():
            self._list_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for name in names:
            btn = self._make_card(name)
            self._list_layout.addWidget(btn)
            self._buttons[name] = btn

        self._list_layout.addStretch()
        self._update_selection()

    def set_selected(self, name: str | None) -> None:
        """Update selection highlight."""
        self._selected_name = name
        self._update_selection()

    def _make_card(self, name: str) -> QPushButton:
        """Create a preset card button with name + rendered preview."""
        btn = QPushButton()
        btn.setFixedHeight(_PRESET_CARD_HEIGHT)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        card = QWidget(btn)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 4, 6, 4)
        card_layout.setSpacing(2)

        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; background: transparent;")
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout.addWidget(name_label)

        preview_label = QLabel()
        preview_label.setFixedHeight(_PRESET_PREVIEW_HEIGHT)
        preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        try:
            preset = load_path_preset(name)
            pm = render_path_preview(preset, 240, _PRESET_PREVIEW_HEIGHT)
            preview_label.setPixmap(pm)
        except Exception:
            preview_label.setText("(error)")
        preview_label.setStyleSheet("background: transparent;")
        card_layout.addWidget(preview_label)

        btn.setStyleSheet("QPushButton { text-align: left; padding: 0px; }")
        btn.clicked.connect(lambda checked=False, n=name: self._on_clicked(n))

        btn.resizeEvent = lambda e, c=card: c.setGeometry(
            0, 0, e.size().width(), e.size().height()
        )

        return btn

    def _on_clicked(self, name: str) -> None:
        self._selected_name = name
        self._update_selection()
        self.preset_clicked.emit(name)

    def _update_selection(self) -> None:
        for pname, btn in self._buttons.items():
            if self._selected_name and pname == self._selected_name:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; "
                    "border: 2px solid #00aaff; background: #2a3a4a; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Border preset preview rendering (shared by sidebar + tool options)
# ---------------------------------------------------------------------------

def render_border_preview(preset: BorderPreset, w: int, h: int) -> QPixmap:
    """Render a preview pixmap for a border preset by running the real
    BorderLayer paint pipeline on a straight synthetic edge.  That way the
    preview reflects every tool option — colour, width, line type (solid /
    dashed / dotted / hatch), element_size / gap_size / dash_cap,
    element_count + include_corners, hatch_rotation (world-space),
    opacity, outline (colour / width / opacity) and offset."""
    from app.layers.border_layer import BorderLayer
    from app.models.border_object import BorderObject
    from app.hex.hex_math import Layout, FLAT_TOP
    from PySide6.QtGui import QPainterPath

    pm = QPixmap(w, h)
    pm.fill(QColor("#d0d0d0"))

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    margin = max(10.0, preset.width + preset.outline_width * 2 + 4)
    y_center = h / 2.0
    x0 = margin
    x1 = w - margin

    # Fake Layout — only needed so hex_to_pixel doesn't blow up in the
    # viewport-visibility pre-check inside BorderLayer._paint_content.
    hex_r = max(h, 60) * 1.2
    layout = Layout(orientation=FLAT_TOP, size_x=hex_r, size_y=hex_r,
                    origin_x=0.0, origin_y=y_center)

    layer = BorderLayer("preview")
    layer.clip_to_grid = False
    # --- Layer-level shadow effect ---
    layer.shadow_enabled = bool(getattr(preset, "shadow_enabled", False))
    layer.shadow_type = getattr(preset, "shadow_type", "outer")
    layer.shadow_color = getattr(preset, "shadow_color", "#000000")
    layer.shadow_opacity = float(getattr(preset, "shadow_opacity", 0.5))
    layer.shadow_angle = float(getattr(preset, "shadow_angle", 120.0))
    layer.shadow_distance = float(getattr(preset, "shadow_distance", 5.0))
    layer.shadow_spread = float(getattr(preset, "shadow_spread", 0.0))
    layer.shadow_size = float(getattr(preset, "shadow_size", 5.0))

    obj = BorderObject(
        hex_a_q=0, hex_a_r=0, hex_b_q=1, hex_b_r=0,
        color=preset.color,
        width=float(preset.width),
        opacity=float(preset.opacity),
        line_type=preset.line_type,
        element_size=float(preset.element_size),
        gap_size=float(preset.gap_size),
        dash_cap=preset.dash_cap,
        hatch_rotation=float(preset.hatch_rotation),
        element_count=int(preset.element_count),
        include_corners=bool(preset.include_corners),
        outline=bool(preset.outline),
        outline_color=preset.outline_color,
        outline_width=float(preset.outline_width),
        outline_opacity=float(preset.outline_opacity),
        offset=0.0,  # offset is a map-geometry concept — not useful in a 1-edge preview
    )
    layer.borders[obj.key()] = obj

    # Replace the layer's path builder with a straight horizontal segment
    # spanning the preview width.  Both the main-line pass AND the outline
    # pass (which also calls _get_cached_border_path) pick this up.
    def _straight_path(_layout, _obj):
        p = QPainterPath()
        p.moveTo(QPointF(x0, y_center))
        p.lineTo(QPointF(x1, y_center))
        return p
    layer._get_cached_border_path = _straight_path  # type: ignore[attr-defined]

    # Viewport = pixmap bounds.  Must NOT be oversized (e.g. huge
    # 2M x 2M "big" rect) because the shadow-composite path allocates
    # a buffer sized to the viewport × device_scale and downscales to
    # fit a pixel cap — a giant viewport forces massive downscale,
    # the composite collapses to near-nothing, and the preview renders
    # blank for every shadow-enabled preset.
    # The midpoint-visibility pre-check still passes: hex(0,0) sits at
    # (0, y_center), hex(1,0) at (hex_r*1.5, y_center); midpoint at
    # ~hex_r*0.75 which lies inside the ±margin-expanded pixmap rect.
    viewport = QRectF(0, 0, w, h)
    layer.paint(painter, viewport, layout)
    painter.end()
    return pm


# ---------------------------------------------------------------------------
# Border preset sidebar
# ---------------------------------------------------------------------------

class BorderPresetSidebar(QDockWidget):
    """Expanded sidebar showing all border presets with rendered previews."""

    preset_clicked = Signal(str)  # emits preset name
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Border Presets", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(310)

        self._buttons: dict[str, QPushButton] = {}
        self._selected_name: str | None = None

        container = QWidget()
        sb_layout = QVBoxLayout(container)
        sb_layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setSpacing(4)
        self._list_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._list_container)
        sb_layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_presets(self, names: list[str], selected: str | None = None) -> None:
        """Rebuild the preset list from the given names."""
        self._selected_name = selected

        for btn in self._buttons.values():
            self._list_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for name in names:
            btn = self._make_card(name)
            self._list_layout.addWidget(btn)
            self._buttons[name] = btn

        self._list_layout.addStretch()
        self._update_selection()

    def set_selected(self, name: str | None) -> None:
        """Update selection highlight."""
        self._selected_name = name
        self._update_selection()

    def _make_card(self, name: str) -> QPushButton:
        """Create a preset card button with name + rendered preview."""
        btn = QPushButton()
        btn.setFixedHeight(_PRESET_CARD_HEIGHT)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        card = QWidget(btn)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 4, 6, 4)
        card_layout.setSpacing(2)

        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; background: transparent;")
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout.addWidget(name_label)

        preview_label = QLabel()
        preview_label.setFixedHeight(_PRESET_PREVIEW_HEIGHT)
        preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        try:
            preset = load_border_preset(name)
            pm = render_border_preview(preset, 240, _PRESET_PREVIEW_HEIGHT)
            preview_label.setPixmap(pm)
        except Exception:
            preview_label.setText("(error)")
        preview_label.setStyleSheet("background: transparent;")
        card_layout.addWidget(preview_label)

        btn.setStyleSheet("QPushButton { text-align: left; padding: 0px; }")
        btn.clicked.connect(lambda checked=False, n=name: self._on_clicked(n))

        btn.resizeEvent = lambda e, c=card: c.setGeometry(
            0, 0, e.size().width(), e.size().height()
        )

        return btn

    def _on_clicked(self, name: str) -> None:
        self._selected_name = name
        self._update_selection()
        self.preset_clicked.emit(name)

    def _update_selection(self) -> None:
        for pname, btn in self._buttons.items():
            if self._selected_name and pname == self._selected_name:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; "
                    "border: 2px solid #00aaff; background: #2a3a4a; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Text preset preview rendering (shared by sidebar + tool options)
# ---------------------------------------------------------------------------

def render_text_preset_preview_pm(preset, w: int, h: int):
    """Render a preview pixmap for a text preset — uses the real
    ``TextLayer`` paint pipeline so Shadow is reflected in the preview
    (matches how the other preset previews work)."""
    from app.layers.text_layer import TextLayer
    from app.models.text_object import TextObject
    from app.hex.hex_math import Layout, FLAT_TOP

    pm = QPixmap(w, h)
    pm.fill(QColor("#d0d0d0"))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    # Dummy Layout (TextLayer only uses it as a bag parameter).
    layout = Layout(orientation=FLAT_TOP, size_x=h, size_y=h,
                    origin_x=0.0, origin_y=0.0)

    # Build a TextLayer and inject one TextObject carrying every preset
    # field so the real paint pipeline renders it (shadow included).
    layer = TextLayer("preview")
    layer.shadow_enabled = bool(getattr(preset, "shadow_enabled", False))
    layer.shadow_type = getattr(preset, "shadow_type", "outer")
    layer.shadow_color = getattr(preset, "shadow_color", "#000000")
    layer.shadow_opacity = float(getattr(preset, "shadow_opacity", 0.5))
    layer.shadow_angle = float(getattr(preset, "shadow_angle", 120.0))
    layer.shadow_distance = float(getattr(preset, "shadow_distance", 5.0))
    layer.shadow_spread = float(getattr(preset, "shadow_spread", 0.0))
    layer.shadow_size = float(getattr(preset, "shadow_size", 5.0))

    # Fit the font size into the preview height.
    from PySide6.QtGui import QFont, QFontMetrics
    probe_font = QFont(preset.font_family)
    probe_font.setBold(preset.bold)
    probe_font.setItalic(preset.italic)
    probe_font.setPointSizeF(max(preset.font_size, 6.0))
    fm = QFontMetrics(probe_font)
    max_h = h - 6
    size = preset.font_size
    if fm.height() > max_h and fm.height() > 0:
        size = preset.font_size * max_h / fm.height()
    size = max(size, 6.0)

    sample = preset.name or "Text"
    # Centre the text roughly in the pixmap.
    probe_font.setPointSizeF(size)
    fm = QFontMetrics(probe_font)
    text_w = fm.horizontalAdvance(sample)
    cx = (w - text_w) / 2.0
    # TextObject's (x, y) is the BASELINE position — the glyphs extend
    # ascent-pixels above and descent-pixels below.  Centring the
    # BASELINE at h/2 therefore makes the visual mass sit above centre
    # (ascent > descent for most fonts).  Shift cy down by half the
    # ascent-descent difference so the glyph BODY is vertically centred.
    cy = h / 2.0 + (fm.ascent() - fm.descent()) / 2.0

    obj = TextObject(
        x=cx, y=cy, text=sample,
        font_family=preset.font_family,
        font_size=float(size),
        bold=bool(preset.bold),
        italic=bool(preset.italic),
        underline=bool(preset.underline),
        color=preset.color,
        alignment=preset.alignment,
        opacity=float(preset.opacity),
        rotation=float(preset.rotation),
        outline=bool(preset.outline),
        outline_color=preset.outline_color,
        outline_width=float(preset.outline_width),
        over_grid=bool(getattr(preset, "over_grid", False)),
        bend=float(getattr(preset, "bend", 0.0)),
    )
    layer.add_text(obj)
    # Viewport = pixmap bounds.  Must NOT be oversized — the
    # TextLayer's shadow path allocates an offscreen buffer sized to
    # the viewport × device_scale and downscales to fit a pixel cap.
    # A huge viewport (previously QRectF(-1e5, -1e5, 2e5, 2e5) =
    # 4e10 pixels) makes the downscale collapse the composite to
    # near-nothing → blank preview for every shadow-enabled preset.
    layer.paint(painter, QRectF(0, 0, w, h), layout)
    painter.end()
    return pm


# ---------------------------------------------------------------------------
# Text preset sidebar
# ---------------------------------------------------------------------------

class TextPresetSidebar(QDockWidget):
    """Expanded sidebar showing all text presets with rendered previews."""

    preset_clicked = Signal(str)  # emits preset name
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Text Presets", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(310)

        self._buttons: dict[str, QPushButton] = {}
        self._selected_name: str | None = None

        container = QWidget()
        sb_layout = QVBoxLayout(container)
        sb_layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setSpacing(4)
        self._list_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._list_container)
        sb_layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_presets(self, names: list[str], selected: str | None = None) -> None:
        """Rebuild the preset list from the given names."""
        self._selected_name = selected

        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._buttons.clear()

        for name in names:
            btn = self._make_card(name)
            self._list_layout.addWidget(btn)
            self._buttons[name] = btn

        self._list_layout.addStretch()
        self._update_selection()

    def set_selected(self, name: str | None) -> None:
        """Update selection highlight."""
        self._selected_name = name
        self._update_selection()

    def _make_card(self, name: str) -> QPushButton:
        """Create a preset card button with name + rendered text preview."""
        btn = QPushButton()
        btn.setFixedHeight(_PRESET_CARD_HEIGHT)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        card = QWidget(btn)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 4, 6, 4)
        card_layout.setSpacing(2)

        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; background: transparent;")
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout.addWidget(name_label)

        preview_label = QLabel()
        preview_label.setFixedHeight(_PRESET_PREVIEW_HEIGHT)
        preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        try:
            preset = load_text_preset(name)
            pm = render_text_preset_preview_pm(preset, 240, _PRESET_PREVIEW_HEIGHT)
            preview_label.setPixmap(pm)
        except Exception:
            preview_label.setText("(error)")
        preview_label.setStyleSheet("background: transparent;")
        card_layout.addWidget(preview_label)

        btn.setStyleSheet("QPushButton { text-align: left; padding: 0px; }")
        btn.clicked.connect(lambda checked=False, n=name: self._on_clicked(n))

        btn.resizeEvent = lambda e, c=card: c.setGeometry(
            0, 0, e.size().width(), e.size().height()
        )

        return btn

    def _on_clicked(self, name: str) -> None:
        self._selected_name = name
        self._update_selection()
        self.preset_clicked.emit(name)

    def _update_selection(self) -> None:
        for pname, btn in self._buttons.items():
            if self._selected_name and pname == self._selected_name:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; "
                    "border: 2px solid #00aaff; background: #2a3a4a; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class ChannelBrowserSidebar(QDockWidget):
    """Expanded channel browser sidebar for the draw tool."""

    channel_clicked = Signal(str)    # channel id
    add_clicked = Signal()
    remove_clicked = Signal()
    move_up_clicked = Signal()
    move_down_clicked = Signal()
    rows_moved = Signal(int, int)    # src_row, dst_row (after Qt adjust)
    visible_toggled = Signal(bool)
    rename_requested = Signal(int)   # row index
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Channels", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(200)

        self._active_id: str | None = None
        self._channel_ids: list[str] = []

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self._list = QListWidget()
        self._list.setMinimumHeight(200)
        self._list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self._list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._list.currentRowChanged.connect(self._on_row_changed)
        self._list.itemDoubleClicked.connect(self._on_double_clicked)
        self._list.model().rowsMoved.connect(self._on_rows_moved)

        _orig_kp = self._list.keyPressEvent
        def _list_key_press(event):
            if event.key() == Qt.Key.Key_Delete:
                self.remove_clicked.emit()
            else:
                _orig_kp(event)
        self._list.keyPressEvent = _list_key_press

        layout.addWidget(self._list)

        self.setWidget(container)

    def set_channels(self, channels, active_id: str | None) -> None:
        """Rebuild the list from DrawChannel objects."""
        self._active_id = active_id
        self._channel_ids = [ch.id for ch in channels]

        self._list.blockSignals(True)
        self._list.clear()
        active_row = 0
        for i, ch in enumerate(channels):
            icon = self._make_icon(ch.color, getattr(ch, "texture_id", ""))
            item = QListWidgetItem(icon, ch.name)
            if not ch.visible:
                item.setForeground(QColor("#888888"))
            self._list.addItem(item)
            if ch.id == active_id:
                active_row = i
        if channels:
            self._list.setCurrentRow(active_row)
        self._list.blockSignals(False)

    @staticmethod
    def _make_icon(color_hex: str, texture_id: str) -> QIcon:
        """Create a 20×20 colour swatch icon (or ‘T’ for texture channels)."""
        pix = QPixmap(20, 20)
        if texture_id:
            pix.fill(QColor("#666666"))
            p = QPainter(pix)
            p.setPen(QColor("#ffffff"))
            p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "T")
            p.end()
        else:
            pix.fill(QColor(color_hex))
        return QIcon(pix)

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._channel_ids):
            self.channel_clicked.emit(self._channel_ids[row])

    def _on_double_clicked(self, item: QListWidgetItem) -> None:
        row = self._list.row(item)
        if row >= 0:
            self.rename_requested.emit(row)

    def _on_rows_moved(
        self,
        _src_parent,
        src_row: int,
        _src_end: int,
        _dst_parent,
        dst_row: int,
    ) -> None:
        """Called by Qt model after internal drag-drop reorder."""
        # Qt uses insert-before semantics: adjust to actual target index.
        target = dst_row if dst_row <= src_row else dst_row - 1
        if target == src_row:
            return
        # Keep _channel_ids in sync with the new visual order.
        if 0 <= src_row < len(self._channel_ids) and 0 <= target < len(self._channel_ids):
            ch_id = self._channel_ids.pop(src_row)
            self._channel_ids.insert(target, ch_id)
        self.rows_moved.emit(src_row, target)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Draw preset preview rendering + sidebar
# ---------------------------------------------------------------------------

def render_draw_preview(preset: DrawPreset, w: int, h: int) -> QPixmap:
    """Render a preview pixmap for a draw preset.

    Builds a temporary DrawLayer + DrawChannel from the preset, paints a
    filled horizontal band into the channel's mask so the layer has
    visible content, then runs the real DrawLayer.paint() pipeline on an
    intermediate QImage.  The image is finally returned as a QPixmap.
    """
    from app.layers.draw_layer import DrawLayer
    from app.models.draw_object import DrawChannel as _Ch
    from PySide6.QtCore import QRectF as _QRectF
    from app.hex.hex_math import Layout, FLAT_TOP

    backing = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    backing.fill(QColor("#d0d0d0"))

    layer = DrawLayer("preview")
    layer.clip_to_grid = False

    # Layer-level effects
    layer.outline_enabled = bool(getattr(preset, "outline_enabled", False))
    layer.outline_paint_mode = getattr(preset, "outline_paint_mode", "color")
    layer.outline_color = getattr(preset, "outline_color", "#000000")
    layer.outline_texture_id = getattr(preset, "outline_texture_id", "")
    layer.outline_texture_zoom = float(getattr(preset, "outline_texture_zoom", 1.0))
    layer.outline_texture_rotation = float(getattr(preset, "outline_texture_rotation", 0.0))
    layer.outline_width = float(getattr(preset, "outline_width", 2.0))
    layer.outline_opacity = float(getattr(preset, "outline_opacity", 1.0))
    layer.outline_above_effects = bool(getattr(preset, "outline_above_effects", False))

    layer.shadow_enabled = bool(getattr(preset, "shadow_enabled", False))
    layer.shadow_type = getattr(preset, "shadow_type", "outer")
    layer.shadow_color = getattr(preset, "shadow_color", "#000000")
    layer.shadow_opacity = float(getattr(preset, "shadow_opacity", 0.5))
    layer.shadow_angle = float(getattr(preset, "shadow_angle", 120.0))
    layer.shadow_distance = float(getattr(preset, "shadow_distance", 5.0))
    layer.shadow_spread = float(getattr(preset, "shadow_spread", 0.0))
    layer.shadow_size = float(getattr(preset, "shadow_size", 5.0))

    layer.bevel_enabled = bool(getattr(preset, "bevel_enabled", False))
    layer.bevel_type = getattr(preset, "bevel_type", "inner")
    layer.bevel_angle = float(getattr(preset, "bevel_angle", 120.0))
    layer.bevel_size = float(getattr(preset, "bevel_size", 3.0))
    layer.bevel_depth = float(getattr(preset, "bevel_depth", 0.5))
    layer.bevel_highlight_color = getattr(preset, "bevel_highlight_color", "#ffffff")
    layer.bevel_highlight_opacity = float(getattr(preset, "bevel_highlight_opacity", 0.75))
    layer.bevel_shadow_color = getattr(preset, "bevel_shadow_color", "#000000")
    layer.bevel_shadow_opacity = float(getattr(preset, "bevel_shadow_opacity", 0.75))

    layer.structure_enabled = bool(getattr(preset, "structure_enabled", False))
    layer.structure_pattern_id = getattr(preset, "structure_pattern_id", None)
    layer.structure_scale = float(getattr(preset, "structure_scale", 1.0))
    layer.structure_depth = float(getattr(preset, "structure_depth", 50.0))
    layer.structure_invert = bool(getattr(preset, "structure_invert", False))

    ch = _Ch(name="preview")
    ch.color = preset.color
    ch.texture_id = preset.texture_id or ""
    ch.texture_zoom = float(preset.texture_zoom)
    ch.texture_rotation = float(preset.texture_rotation)
    ch.opacity = float(preset.opacity)
    ch.edge_enabled = bool(preset.edge_enabled)
    ch.edge_paint_mode = preset.edge_paint_mode
    ch.edge_color = preset.edge_color
    ch.edge_distance = float(preset.edge_distance)
    ch.edge_noise = float(preset.edge_noise)
    ch.edge_texture_id = preset.edge_texture_id or ""
    ch.edge_texture_zoom = float(preset.edge_texture_zoom)
    ch.edge_texture_rotation = float(preset.edge_texture_rotation)

    world_rect = _QRectF(0, 0, w, h)
    ch.ensure_mask(world_rect)
    layer.channels.append(ch)

    # Fill a central band of the mask with opaque white = "painted".
    margin = max(6.0, layer.outline_width + 4.0)
    if layer.shadow_enabled:
        margin = max(margin, layer.shadow_distance + layer.shadow_size + 2.0)
    y0 = margin
    y1 = h - margin
    x0 = margin
    x1 = w - margin

    ws = ch._mask_world_scale
    mask_rect = _QRectF(
        (x0 - ch._mask_world_offset[0]) * ws,
        (y0 - ch._mask_world_offset[1]) * ws,
        (x1 - x0) * ws,
        (y1 - y0) * ws,
    )

    def _fill_mask(painter_: QPainter) -> None:
        painter_.setPen(Qt.PenStyle.NoPen)
        painter_.setBrush(QColor(255, 255, 255, 255))
        painter_.drawRect(mask_rect)

    ch.mask.paint(_fill_mask, dirty_mask_rect=mask_rect)

    layout = Layout(orientation=FLAT_TOP, size_x=h, size_y=h,
                    origin_x=0.0, origin_y=0.0)
    ip = QPainter(backing)
    ip.setRenderHint(QPainter.RenderHint.Antialiasing)
    ip.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    layer.paint(ip, world_rect, layout)
    ip.end()

    return QPixmap.fromImage(backing)


class DrawPresetSidebar(QDockWidget):
    """Expanded sidebar showing all draw presets with rendered previews."""

    preset_clicked = Signal(str)  # emits preset name
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__("Draw Presets", parent)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(310)

        self._buttons: dict[str, QPushButton] = {}
        self._selected_name: str | None = None

        container = QWidget()
        sb_layout = QVBoxLayout(container)
        sb_layout.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setSpacing(4)
        self._list_layout.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._list_container)
        sb_layout.addWidget(self._scroll)

        self.setWidget(container)

    def set_presets(self, names: list[str], selected: str | None = None) -> None:
        self._selected_name = selected

        for btn in self._buttons.values():
            self._list_layout.removeWidget(btn)
            btn.deleteLater()
        self._buttons.clear()

        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for name in names:
            btn = self._make_card(name)
            self._list_layout.addWidget(btn)
            self._buttons[name] = btn

        self._list_layout.addStretch()
        self._update_selection()

    def set_selected(self, name: str | None) -> None:
        self._selected_name = name
        self._update_selection()

    def _make_card(self, name: str) -> QPushButton:
        btn = QPushButton()
        btn.setFixedHeight(_PRESET_CARD_HEIGHT)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        card = QWidget(btn)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 4, 6, 4)
        card_layout.setSpacing(2)

        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; background: transparent;")
        name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        card_layout.addWidget(name_label)

        preview_label = QLabel()
        preview_label.setFixedHeight(_PRESET_PREVIEW_HEIGHT)
        preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        try:
            preset = load_draw_preset(name)
            pm = render_draw_preview(preset, 240, _PRESET_PREVIEW_HEIGHT)
            preview_label.setPixmap(pm)
        except Exception:
            preview_label.setText("(error)")
        preview_label.setStyleSheet("background: transparent;")
        card_layout.addWidget(preview_label)

        btn.setStyleSheet("QPushButton { text-align: left; padding: 0px; }")
        btn.clicked.connect(lambda checked=False, n=name: self._on_clicked(n))

        btn.resizeEvent = lambda e, c=card: c.setGeometry(
            0, 0, e.size().width(), e.size().height()
        )

        return btn

    def _on_clicked(self, name: str) -> None:
        self._selected_name = name
        self._update_selection()
        self.preset_clicked.emit(name)

    def _update_selection(self) -> None:
        for pname, btn in self._buttons.items():
            if self._selected_name and pname == self._selected_name:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; "
                    "border: 2px solid #00aaff; background: #2a3a4a; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 0px; }"
                )

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)
