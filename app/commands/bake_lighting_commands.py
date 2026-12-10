"""Command for baking the Global Lighting tint + grain into an image layer."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from app.commands.command import Command
from app.layers.background_layer import BackgroundImageLayer
from app.layers.layer_stack import LayerStack


class BakeGlobalLightingCommand(Command):
    """Render the current Global Lighting (tint + grain) into a new
    BackgroundImageLayer and drop it on top of the layer stack, while
    disabling the live-render settings so the effect isn't drawn twice.

    Undo restores the old live settings and removes the baked layer.
    """

    def __init__(self, project, layer_stack: LayerStack, layer_name: str = "Global Lighting"):
        self._project = project
        self._layer_stack = layer_stack
        self._layer_name = layer_name
        self._created_layer: BackgroundImageLayer | None = None
        self._old_lighting_enabled: bool = False
        self._old_grain_enabled: bool = False

    def execute(self) -> None:
        cfg = self._project.grid_config
        # Snapshot live settings so undo can restore them.
        self._old_lighting_enabled = cfg.global_lighting_enabled
        self._old_grain_enabled = cfg.grain_enabled

        # Render size: effective bounds at 2× supersampling for crisp output.
        bounds = cfg.get_effective_bounds()
        if bounds.isEmpty():
            return
        ss = 2  # super-sampling factor
        w = max(1, int(math.ceil(bounds.width()  * ss)))
        h = max(1, int(math.ceil(bounds.height() * ss)))
        # Cap total pixels so we never allocate a huge image.
        max_px = 64_000_000
        if w * h > max_px:
            k = (max_px / (w * h)) ** 0.5
            ss = max(1.0, ss * k)
            w = max(1, int(math.ceil(bounds.width()  * ss)))
            h = max(1, int(math.ceil(bounds.height() * ss)))

        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # World→image transform: scale by ss and translate so world origin
        # (bounds top-left) lands at image (0, 0).
        p.scale(ss, ss)
        p.translate(-bounds.x(), -bounds.y())

        hex_path = cfg.get_grid_clip_path()

        # --- Tint ---
        if cfg.global_lighting_enabled and cfg.global_lighting_opacity > 0:
            color = QColor(cfg.global_lighting_color)
            color.setAlpha(cfg.global_lighting_opacity)
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPath(hex_path)
            p.restore()

        # --- Grain (baked as straight alpha, no Overlay blend — the layer
        # just sits on top) ---
        if cfg.grain_enabled and cfg.grain_intensity > 0:
            tile = cfg.get_grain_tile()
            if tile is not None and not tile.isNull():
                p.save()
                p.setClipPath(hex_path)
                p.setOpacity(cfg.grain_intensity / 100.0)
                p.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_Overlay
                )
                tiled_rect = cfg.get_map_pixel_bounds().toAlignedRect()
                p.drawTiledPixmap(tiled_rect, QPixmap.fromImage(tile))
                p.restore()
        p.end()

        # Create the Image layer, position it at the map bounds.
        layer = BackgroundImageLayer(self._layer_name)
        layer.set_qimage(img)
        layer.offset_x = bounds.x()
        layer.offset_y = bounds.y()
        # 1 image pixel = 1 / ss world units (so visual size = bounds size).
        layer.scale = 1.0 / ss
        # Unlock so user can move/zoom later if desired — same default as new
        # background images get.
        self._created_layer = layer
        self._layer_stack.add_layer(layer)  # appends to the end = topmost

        # Disable live effects now that they're baked, to avoid double render.
        cfg.global_lighting_enabled = False
        cfg.grain_enabled = False

    def undo(self) -> None:
        if self._created_layer is not None:
            for i, l in enumerate(self._layer_stack):
                if l is self._created_layer:
                    self._layer_stack.remove_layer(i)
                    break
            self._created_layer = None
        cfg = self._project.grid_config
        cfg.global_lighting_enabled = self._old_lighting_enabled
        cfg.grain_enabled = self._old_grain_enabled

    @property
    def description(self) -> str:
        return "Bake Global Lighting to layer"
