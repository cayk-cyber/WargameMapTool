"""Draw channel data class - mask-based painting channel."""

from __future__ import annotations

import base64
import math
import uuid

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage

from app.models.tiled_mask import TiledMask

# Safety cap: maximum mask dimension in pixels per axis.
_MAX_MASK_DIM = 8192

# Draw quality scale: 1.0 = Performance (1× world-res), 2.0 = Quality (2× world-res).
_draw_quality_scale: float = 1.0


def set_draw_quality_mode(quality: bool) -> None:
    """Set draw mask quality scale (True = 2×, False = 1×)."""
    global _draw_quality_scale
    _draw_quality_scale = 2.0 if quality else 1.0


def get_draw_quality_scale() -> float:
    """Return current draw quality scale factor."""
    return _draw_quality_scale


class DrawChannel:
    """A single paint channel with its own color/texture and accumulation mask.

    Multiple channels in one DrawLayer allow different colors/textures to be
    painted on the same layer.  The mask is a world-space QImage whose alpha
    channel controls where the channel content is visible:
      alpha = 0   → not yet painted (transparent)
      alpha = 255 → fully painted (opaque)

    The mask is created lazily via ensure_mask() the first time the user
    paints on this channel.
    """

    def __init__(
        self,
        ch_id: str | None = None,
        name: str = "Channel",
        color: str = "#000000",
        texture_id: str = "",
        texture_zoom: float = 1.0,
        texture_rotation: float = 0.0,
        opacity: float = 1.0,
        visible: bool = True,
    ) -> None:
        self.id: str = ch_id or uuid.uuid4().hex[:8]
        self.name: str = name
        self.color: str = color
        self.texture_id: str = texture_id
        self.texture_zoom: float = texture_zoom
        self.texture_rotation: float = texture_rotation
        self.opacity: float = opacity
        self.visible: bool = visible

        # Edge bleeding effect (per-channel, color mode only).
        # Enable flag is now explicit so Color/Texture modes can toggle
        # without losing the picked color.
        self.edge_enabled: bool = False
        self.edge_paint_mode: str = "color"  # "color" | "texture"
        self.edge_color: str = "#aaccee"     # edge color (used when paint_mode="color")
        self.edge_distance: float = 20.0     # transition length in mask pixels
        self.edge_noise: float = 0.3         # 0.0 = smooth gradient, 1.0 = max organic
        self.edge_texture_id: str = ""       # texture ID when paint_mode="texture"
        self.edge_texture_zoom: float = 1.0
        self.edge_texture_rotation: float = 0.0

        # Per-channel BRUSH settings — restored into the tool whenever this
        # channel becomes active so every channel remembers its own brush
        # size / hardness / flow / random min-max / brush stamp choice.
        # Mirrors the tool's defaults on construction so a fresh channel
        # inherits the current brush before the user has touched the sliders.
        self.brush_id: str = "round_hard"
        self.brush_size: float = 20.0
        self.brush_hardness: float = 1.0
        self.brush_flow: float = 1.0
        self.random_brush_size: bool = False
        self.random_brush_min: float = 1.0
        self.random_brush_max: float = 50.0
        # When True, each STAMP along a stroke is rotated by a random
        # angle in [0, 360).  Great for grunge / scratch brushes so
        # successive stamps don't look identically oriented.
        self.random_brush_rotation: bool = False
        # When True the Draw tool generates a fresh irregular blob shape
        # for every new stroke on this channel (see Draw > Brush > Random
        # Shape).  Independent of ``random_brush_size``.
        self.random_brush_shape: bool = False
        # Number of radial-noise harmonics (2–25). Controls the
        # "jaggedness" of the random blob (2 = round, 25 = very spiky).
        self.random_brush_shape_points: int = 5
        # Morph the base shape from circle (0.0) to axis-aligned square (1.0).
        self.random_brush_shape_squareness: float = 0.0
        # Per-stroke aspect-ratio randomness: 0.0 → always 1:1,
        # 1.0 → random up to 2:1 in either axis.  When >0 the stretched
        # shape is also rotated by a random (seed-driven) angle.
        self.random_brush_shape_aspect: float = 0.0
        # Depth of the radial-noise lobes (0 = round base shape,
        # ~0.8 = deep concave valleys).  0.35 = original look.
        self.random_brush_shape_depth: float = 0.35
        # Erode: 0 = no erosion, 1 = maximum.  Punches irregular holes
        # out of the brush alpha mask, stronger near the silhouette
        # boundary but with some holes inside too.
        self.random_brush_shape_erode: float = 0.0

        # Fill-mode "Expand" value in pixels — how far a bucket-fill
        # bleeds into surrounding walls to close hair-line gaps.
        # Per-channel so different channels can have different fill
        # behaviours (e.g. one channel's forest bleeds wider than
        # another's tiny markers).
        self.fill_expand_px: int = 2

        # Per-channel layer-effect snapshot — Outline / Shadow / Bevel.
        # Defaults mirror the matching fields on DrawLayer so a fresh
        # channel inherits the current layer state.  They are swapped
        # into the DrawLayer every time this channel becomes active, so
        # each channel keeps its own full effect configuration.
        # -- Outline --
        self.outline_enabled: bool = False
        self.outline_paint_mode: str = "color"      # "color" | "texture"
        self.outline_color: str = "#000000"
        self.outline_texture_id: str = ""
        self.outline_texture_zoom: float = 1.0
        self.outline_texture_rotation: float = 0.0
        self.outline_width: float = 2.0
        self.outline_opacity: float = 1.0
        self.outline_above_effects: bool = False
        # -- Drop shadow --
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"             # "outer" | "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0
        # -- Bevel & Emboss --
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"              # "inner" | "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75

        # Mask (ARGB32_Premultiplied, white pixels = painted, transparent = empty).
        # Initialized lazily via ensure_mask().  Backed by TiledMask — tiles
        # are allocated on first touch so memory tracks painted area rather
        # than map area.  The legacy `mask_image`, `_mask_world_offset` and
        # `_mask_world_scale` attributes are exposed as properties below so
        # every existing call site (draw_layer renderer, draw_tool paint,
        # map_resize, serialize) keeps working unchanged.
        self.mask: TiledMask | None = None

    # -------------------------------------------------------------------------
    # Backward-compat properties
    # -------------------------------------------------------------------------
    # Every existing read of `ch.mask_image` returns a freshly-stitched
    # QImage of the full mask bounds.  Writes rebuild the TiledMask from
    # the assigned QImage (used e.g. by flood-fill which bulk-rewrites
    # pixels, and by the deserializer).  Reads of the world offset/scale
    # go through the TiledMask so the source of truth stays consistent.

    @property
    def mask_image(self) -> QImage | None:
        if self.mask is None:
            return None
        # Legacy API semantics: a never-painted mask that has been ensured
        # still returns a transparent full-size image.
        return self.mask.to_full_image()

    @mask_image.setter
    def mask_image(self, value: QImage | None) -> None:
        if value is None:
            self.mask = None
            return
        offset = self.mask.world_offset if self.mask is not None else (0.0, 0.0)
        scale = self.mask.world_scale if self.mask is not None else 1.0
        self.mask = TiledMask.from_image(value, offset, scale)

    @property
    def _mask_world_offset(self) -> tuple[float, float]:
        return self.mask.world_offset if self.mask is not None else (0.0, 0.0)

    @_mask_world_offset.setter
    def _mask_world_offset(self, value: tuple[float, float]) -> None:
        if self.mask is not None:
            self.mask.world_offset = (float(value[0]), float(value[1]))

    @property
    def _mask_world_scale(self) -> float:
        return self.mask.world_scale if self.mask is not None else 1.0

    @_mask_world_scale.setter
    def _mask_world_scale(self, value: float) -> None:
        if self.mask is not None:
            self.mask.world_scale = float(value)

    # -------------------------------------------------------------------------
    # Mask management
    # -------------------------------------------------------------------------

    def ensure_mask(self, world_rect: QRectF) -> None:
        """Create the mask if it does not exist yet (idempotent).

        The mask covers world_rect at _draw_quality_scale × world-pixel
        resolution (1× Performance, 2× Quality).  Capped to _MAX_MASK_DIM
        per axis as safety net.  No tiles are allocated until the first
        paint operation — the mask starts with zero tile RAM usage.
        """
        if self.mask is not None:
            return

        w_raw = max(1, math.ceil(world_rect.width()))
        h_raw = max(1, math.ceil(world_rect.height()))
        scale = _draw_quality_scale
        w_desired = max(1, round(w_raw * scale))
        h_desired = max(1, round(h_raw * scale))
        if _MAX_MASK_DIM > 0 and (w_desired > _MAX_MASK_DIM or h_desired > _MAX_MASK_DIM):
            cap = min(_MAX_MASK_DIM / w_desired, _MAX_MASK_DIM / h_desired)
            scale *= cap
        w = max(1, int(w_raw * scale))
        h = max(1, int(h_raw * scale))

        self.mask = TiledMask(w, h, (world_rect.x(), world_rect.y()), scale)

    def rescale_mask(self, new_scale: float) -> None:
        """Rescale an existing mask to a new world scale (e.g. 1.0 → 2.0).

        Preserves painted content via smooth bilinear interpolation.
        No-op if mask is None or the scale is already matching.
        """
        if self.mask is None:
            return
        if abs(self.mask.world_scale - new_scale) < 0.001:
            return
        self.mask = self.mask.rescale(new_scale)

    def resize_mask(self, new_world_rect: QRectF) -> None:
        """Resize mask to cover a new (larger/smaller) world rect, preserving content."""
        if self.mask is None:
            return
        self.mask = self.mask.resize(new_world_rect)

    def get_mask_snapshot(self):
        """Return a snapshot of the current mask for undo purposes.

        Returns a dict carrying the full TiledMask state (bounds, scale,
        tiles) so ``restore_mask`` can reconstruct the mask even when the
        current ``self.mask`` is None (e.g. undo across an ensure_mask).
        Returns None when the channel has no mask at all.
        """
        if self.mask is None:
            return None
        return {
            "__tiled__": True,
            "mask_width": self.mask.mask_width,
            "mask_height": self.mask.mask_height,
            "world_offset": self.mask.world_offset,
            "world_scale": self.mask.world_scale,
            "tiles": self.mask.snapshot(),
        }

    def restore_mask(self, snapshot) -> None:
        """Restore the mask from a snapshot (called during undo/redo).

        Accepts three snapshot flavours for robustness:
          - the new dict-with-metadata produced by ``get_mask_snapshot``,
          - a bare tile-dict produced by older in-session snapshots,
          - a legacy QImage snapshot from the pre-tiled code path.
        A None snapshot restores the channel to its never-ensured state.
        """
        if snapshot is None:
            self.mask = None
            return
        if isinstance(snapshot, dict) and snapshot.get("__tiled__"):
            self.mask = TiledMask(
                snapshot["mask_width"], snapshot["mask_height"],
                tuple(snapshot["world_offset"]), snapshot["world_scale"],
            )
            self.mask.restore(snapshot["tiles"])
            return
        if isinstance(snapshot, dict):
            # Bare tile-dict — only meaningful when bounds are already in place.
            if self.mask is None:
                return
            self.mask.restore(snapshot)
            return
        if isinstance(snapshot, QImage):
            # Legacy QImage snapshot path (in-memory undo across the migration).
            self.mask_image = snapshot.copy()

    # -------------------------------------------------------------------------
    # Per-channel effect snapshot helpers
    # -------------------------------------------------------------------------

    _OUTLINE_FIELDS = (
        "outline_enabled", "outline_paint_mode", "outline_color",
        "outline_texture_id", "outline_texture_zoom", "outline_texture_rotation",
        "outline_width", "outline_opacity", "outline_above_effects",
    )
    _SHADOW_FIELDS = (
        "shadow_enabled", "shadow_type", "shadow_color", "shadow_opacity",
        "shadow_angle", "shadow_distance", "shadow_spread", "shadow_size",
    )
    _BEVEL_FIELDS = (
        "bevel_enabled", "bevel_type", "bevel_angle", "bevel_size",
        "bevel_depth", "bevel_highlight_color", "bevel_highlight_opacity",
        "bevel_shadow_color", "bevel_shadow_opacity",
    )

    def capture_effects_from_layer(self, layer) -> None:
        """Copy outline / shadow / bevel fields from ``layer`` into this channel."""
        for f in self._OUTLINE_FIELDS + self._SHADOW_FIELDS + self._BEVEL_FIELDS:
            setattr(self, f, getattr(layer, f))

    def restore_effects_to_layer(self, layer) -> None:
        """Copy this channel's outline / shadow / bevel snapshot onto ``layer``."""
        for f in self._OUTLINE_FIELDS + self._SHADOW_FIELDS + self._BEVEL_FIELDS:
            setattr(layer, f, getattr(self, f))

    def _outline_non_default(self) -> bool:
        return (
            self.outline_color != "#000000"
            or self.outline_paint_mode != "color"
            or self.outline_texture_id != ""
            or self.outline_texture_zoom != 1.0
            or self.outline_texture_rotation != 0.0
            or self.outline_width != 2.0
            or self.outline_opacity != 1.0
            or self.outline_above_effects
        )

    def _shadow_non_default(self) -> bool:
        return (
            self.shadow_type != "outer"
            or self.shadow_color != "#000000"
            or self.shadow_opacity != 0.5
            or self.shadow_angle != 120.0
            or self.shadow_distance != 5.0
            or self.shadow_spread != 0.0
            or self.shadow_size != 5.0
        )

    def _bevel_non_default(self) -> bool:
        return (
            self.bevel_type != "inner"
            or self.bevel_angle != 120.0
            or self.bevel_size != 3.0
            or self.bevel_depth != 0.5
            or self.bevel_highlight_color != "#ffffff"
            or self.bevel_highlight_opacity != 0.75
            or self.bevel_shadow_color != "#000000"
            or self.bevel_shadow_opacity != 0.75
        )

    # -------------------------------------------------------------------------
    # Serialization
    # -------------------------------------------------------------------------

    def serialize(self) -> dict:
        data: dict = {"id": self.id, "name": self.name}
        if self.texture_id:
            data["texture_id"] = self.texture_id
            if self.texture_zoom != 1.0:
                data["texture_zoom"] = round(self.texture_zoom, 2)
            if self.texture_rotation != 0.0:
                data["texture_rotation"] = round(self.texture_rotation, 2)
        else:
            data["color"] = self.color
        if self.opacity != 1.0:
            data["opacity"] = round(self.opacity, 2)
        if not self.visible:
            data["visible"] = False
        # Edge bleeding — persist the whole block whenever the effect is
        # enabled (so Color/Texture mode + both sets of params survive the
        # round-trip).  Legacy files from before the enable flag used a
        # non-empty ``edge_color`` string as the flag; the deserializer
        # below still understands that.
        if self.edge_enabled:
            data["edge_enabled"] = True
            if self.edge_paint_mode != "color":
                data["edge_paint_mode"] = self.edge_paint_mode
            data["edge_color"] = self.edge_color
            data["edge_distance"] = round(self.edge_distance, 1)
            data["edge_noise"] = round(self.edge_noise, 3)
            if self.edge_texture_id:
                data["edge_texture_id"] = self.edge_texture_id
                if self.edge_texture_zoom != 1.0:
                    data["edge_texture_zoom"] = round(self.edge_texture_zoom, 3)
                if self.edge_texture_rotation != 0.0:
                    data["edge_texture_rotation"] = round(self.edge_texture_rotation, 2)
        # Per-channel brush settings (only write non-defaults to keep JSON clean)
        if self.brush_id != "round_hard":
            data["brush_id"] = self.brush_id
        if self.brush_size != 20.0:
            data["brush_size"] = round(self.brush_size, 2)
        if self.brush_hardness != 1.0:
            data["brush_hardness"] = round(self.brush_hardness, 3)
        if self.brush_flow != 1.0:
            data["brush_flow"] = round(self.brush_flow, 3)
        if self.random_brush_size:
            data["random_brush_size"] = True
            data["random_brush_min"] = round(self.random_brush_min, 2)
            data["random_brush_max"] = round(self.random_brush_max, 2)
        if self.random_brush_rotation:
            data["random_brush_rotation"] = True
        if self.random_brush_shape:
            data["random_brush_shape"] = True
        if self.random_brush_shape_points != 5:
            data["random_brush_shape_points"] = int(self.random_brush_shape_points)
        if self.random_brush_shape_squareness != 0.0:
            data["random_brush_shape_squareness"] = float(
                self.random_brush_shape_squareness,
            )
        if self.random_brush_shape_aspect != 0.0:
            data["random_brush_shape_aspect"] = float(
                self.random_brush_shape_aspect,
            )
        if self.random_brush_shape_depth != 0.35:
            data["random_brush_shape_depth"] = float(
                self.random_brush_shape_depth,
            )
        if self.random_brush_shape_erode != 0.0:
            data["random_brush_shape_erode"] = float(
                self.random_brush_shape_erode,
            )
        if self.fill_expand_px != 2:
            data["fill_expand_px"] = int(self.fill_expand_px)
        # -- Per-channel effect snapshot (Outline / Shadow / Bevel) --
        # Nested dicts keep the JSON tidy and backwards-compatible.
        if self.outline_enabled or self._outline_non_default():
            ol: dict = {"enabled": self.outline_enabled}
            if self.outline_paint_mode != "color":
                ol["paint_mode"] = self.outline_paint_mode
            ol["color"] = self.outline_color
            if self.outline_texture_id:
                ol["texture_id"] = self.outline_texture_id
            if self.outline_texture_zoom != 1.0:
                ol["texture_zoom"] = round(self.outline_texture_zoom, 3)
            if self.outline_texture_rotation != 0.0:
                ol["texture_rotation"] = round(self.outline_texture_rotation, 2)
            ol["width"] = round(self.outline_width, 2)
            if self.outline_opacity != 1.0:
                ol["opacity"] = round(self.outline_opacity, 3)
            if self.outline_above_effects:
                ol["above_effects"] = True
            data["outline"] = ol
        if self.shadow_enabled or self._shadow_non_default():
            sh: dict = {"enabled": self.shadow_enabled}
            if self.shadow_type != "outer":
                sh["type"] = self.shadow_type
            sh["color"] = self.shadow_color
            sh["opacity"] = round(self.shadow_opacity, 3)
            sh["angle"] = round(self.shadow_angle, 1)
            sh["distance"] = round(self.shadow_distance, 2)
            sh["spread"] = round(self.shadow_spread, 2)
            sh["size"] = round(self.shadow_size, 2)
            data["shadow"] = sh
        if self.bevel_enabled or self._bevel_non_default():
            bv: dict = {"enabled": self.bevel_enabled}
            if self.bevel_type != "inner":
                bv["type"] = self.bevel_type
            bv["angle"] = round(self.bevel_angle, 1)
            bv["size"] = round(self.bevel_size, 2)
            bv["depth"] = round(self.bevel_depth, 3)
            bv["highlight_color"] = self.bevel_highlight_color
            bv["highlight_opacity"] = round(self.bevel_highlight_opacity, 3)
            bv["shadow_color"] = self.bevel_shadow_color
            bv["shadow_opacity"] = round(self.bevel_shadow_opacity, 3)
            data["bevel"] = bv
        # Only emit the mask blob when at least one tile is painted — a
        # freshly ensured-but-untouched mask has zero tiles and nothing
        # worth persisting.  Full stitched PNG format keeps `.hexmap`
        # files backwards-compatible with the pre-tile versions.
        if self.mask is not None and self.mask.tile_count() > 0:
            stitched = self.mask.to_full_image()
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            stitched.save(buf, "PNG")
            buf.close()
            data["mask_image"] = base64.b64encode(ba.data()).decode("ascii")
            data["mask_world_offset_x"] = round(self.mask.world_offset[0], 4)
            data["mask_world_offset_y"] = round(self.mask.world_offset[1], 4)
            data["mask_world_scale"] = round(self.mask.world_scale, 6)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> DrawChannel:
        ch = cls(
            ch_id=data.get("id"),
            name=data.get("name", "Channel"),
            color=data.get("color", "#000000"),
            texture_id=data.get("texture_id", ""),
            texture_zoom=data.get("texture_zoom", 1.0),
            texture_rotation=data.get("texture_rotation", 0.0),
            opacity=data.get("opacity", 1.0),
            visible=data.get("visible", True),
        )
        if "mask_image" in data:
            try:
                raw = base64.b64decode(data["mask_image"])  # M16: guard against corrupt base64
            except Exception:
                raw = None
            if raw:
                img = QImage()
                img.loadFromData(raw, "PNG")
                if not img.isNull():
                    img = img.convertToFormat(
                        QImage.Format.Format_ARGB32_Premultiplied
                    )
                    # Build the tiled mask with the stored world anchor in
                    # one step so tiles are sliced from the stitched PNG
                    # with the correct offset/scale on first read.  Empty
                    # (fully transparent) tiles are skipped by the slicer
                    # so sparse maps stay sparse after reload.
                    ch.mask = TiledMask.from_image(
                        img,
                        (
                            float(data.get("mask_world_offset_x", 0.0)),
                            float(data.get("mask_world_offset_y", 0.0)),
                        ),
                        float(data.get("mask_world_scale", 1.0)),
                    )
        # Edge bleed — backwards-compat: legacy files used non-empty
        # ``edge_color`` as the on/off flag.  New files carry an explicit
        # ``edge_enabled`` field.
        raw_edge_color = data.get("edge_color", "")
        if "edge_enabled" in data:
            ch.edge_enabled = bool(data["edge_enabled"])
        else:
            ch.edge_enabled = bool(raw_edge_color)
        ch.edge_paint_mode = data.get("edge_paint_mode", "color")
        if raw_edge_color:
            ch.edge_color = raw_edge_color
        ch.edge_distance = float(data.get("edge_distance", 20.0))
        ch.edge_noise = float(data.get("edge_noise", 0.3))
        ch.edge_texture_id = data.get("edge_texture_id", "")
        ch.edge_texture_zoom = float(data.get("edge_texture_zoom", 1.0))
        ch.edge_texture_rotation = float(data.get("edge_texture_rotation", 0.0))
        ch.brush_id = data.get("brush_id", "round_hard")
        ch.brush_size = float(data.get("brush_size", 20.0))
        ch.brush_hardness = float(data.get("brush_hardness", 1.0))
        ch.brush_flow = float(data.get("brush_flow", 1.0))
        ch.random_brush_size = bool(data.get("random_brush_size", False))
        ch.random_brush_min = float(data.get("random_brush_min", 1.0))
        ch.random_brush_max = float(data.get("random_brush_max", 50.0))
        ch.random_brush_rotation = bool(
            data.get("random_brush_rotation", False),
        )
        ch.random_brush_shape = bool(data.get("random_brush_shape", False))
        ch.random_brush_shape_points = int(data.get("random_brush_shape_points", 5))
        ch.random_brush_shape_squareness = float(
            data.get("random_brush_shape_squareness", 0.0),
        )
        ch.random_brush_shape_aspect = float(
            data.get("random_brush_shape_aspect", 0.0),
        )
        ch.random_brush_shape_depth = float(
            data.get("random_brush_shape_depth", 0.35),
        )
        ch.random_brush_shape_erode = float(
            data.get("random_brush_shape_erode", 0.0),
        )
        ch.fill_expand_px = int(data.get("fill_expand_px", 2))
        # -- Outline / Shadow / Bevel per-channel snapshot --
        ol = data.get("outline")
        if isinstance(ol, dict):
            ch.outline_enabled = bool(ol.get("enabled", False))
            ch.outline_paint_mode = ol.get("paint_mode", "color")
            ch.outline_color = ol.get("color", "#000000")
            ch.outline_texture_id = ol.get("texture_id", "")
            ch.outline_texture_zoom = float(ol.get("texture_zoom", 1.0))
            ch.outline_texture_rotation = float(ol.get("texture_rotation", 0.0))
            ch.outline_width = float(ol.get("width", 2.0))
            ch.outline_opacity = float(ol.get("opacity", 1.0))
            ch.outline_above_effects = bool(ol.get("above_effects", False))
        sh = data.get("shadow")
        if isinstance(sh, dict):
            ch.shadow_enabled = bool(sh.get("enabled", False))
            ch.shadow_type = sh.get("type", "outer")
            ch.shadow_color = sh.get("color", "#000000")
            ch.shadow_opacity = float(sh.get("opacity", 0.5))
            ch.shadow_angle = float(sh.get("angle", 120.0))
            ch.shadow_distance = float(sh.get("distance", 5.0))
            ch.shadow_spread = float(sh.get("spread", 0.0))
            ch.shadow_size = float(sh.get("size", 5.0))
        bv = data.get("bevel")
        if isinstance(bv, dict):
            ch.bevel_enabled = bool(bv.get("enabled", False))
            ch.bevel_type = bv.get("type", "inner")
            ch.bevel_angle = float(bv.get("angle", 120.0))
            ch.bevel_size = float(bv.get("size", 3.0))
            ch.bevel_depth = float(bv.get("depth", 0.5))
            ch.bevel_highlight_color = bv.get("highlight_color", "#ffffff")
            ch.bevel_highlight_opacity = float(bv.get("highlight_opacity", 0.75))
            ch.bevel_shadow_color = bv.get("shadow_color", "#000000")
            ch.bevel_shadow_opacity = float(bv.get("shadow_opacity", 0.75))
        return ch
