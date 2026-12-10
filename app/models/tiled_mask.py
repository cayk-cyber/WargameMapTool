"""Sparse-tile-backed alpha mask for DrawChannel.

Replaces a single large QImage with a dict of small fixed-size tiles that are
allocated lazily on first touch.  Memory therefore scales with painted area
rather than total map area, and rendering can skip empty tiles entirely.

Design goals (Option A of DRAW_LAYER_REWRITE_PLAN.md):
  - Behaviour-identical to the old single-QImage path for every call site.
  - `mask_image` compatibility: a stitched QImage can be produced on demand
    for legacy code that still reads the full mask.
  - Serialization bridge: `to_png_bytes()` and `from_png_bytes()` produce the
    same PNG blob format as the legacy mask so `.hexmap` files round-trip
    without migration.
  - Incremental painting: `paint_stamp()` writes directly into the affected
    tiles, never allocating or touching untouched regions.
"""

from __future__ import annotations

import math
from typing import Callable, Iterator

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

TILE_SIZE = 256

# --- Debug instrumentation -------------------------------------------------
# When enabled, TiledMask dumps per-stamp alpha samples around every tile
# boundary that the stamp touches so we can see whether the artifact is
# introduced DURING the paint (scratch-to-tile roundtrip) or LATER by a
# downstream composite step.  The log goes to the project's debug_log so
# it survives app restarts.  Toggle via the env var:
#     set WMT_TRACE_MASK_SEAMS=1
# before launching, or edit the constant below for a persistent on/off.
import os as _os
_TRACE_MASK_SEAMS = bool(_os.environ.get("WMT_TRACE_MASK_SEAMS", ""))


def _trace(msg: str) -> None:
    if not _TRACE_MASK_SEAMS:
        return
    try:
        from app.io.debug_log import write_entry
        write_entry("tiled_mask", msg)
    except Exception:
        # Debug log unavailable → fall back to stderr so testing still works
        import sys
        print(f"[tiled_mask] {msg}", file=sys.stderr)


def _sample_alpha_row(img: "QImage", y: int, x_start: int, count: int) -> str:
    """Return a space-separated string of alpha samples at a horizontal
    row — tiny helper for seam diagnostics."""
    if img is None or y < 0 or y >= img.height():
        return "(y out of range)"
    out = []
    for i in range(count):
        x = x_start + i
        if 0 <= x < img.width():
            c = img.pixelColor(x, y)
            out.append(str(c.alpha()))
        else:
            out.append("--")
    return " ".join(out)


class TiledMask:
    """Mask stored as a sparse grid of ``TILE_SIZE × TILE_SIZE`` QImage tiles.

    Tile coordinates are ``(tx, ty)`` — a tile's top-left in mask pixel space is
    ``(tx * TILE_SIZE, ty * TILE_SIZE)``.  The mask's logical bounding rect
    (``mask_width`` × ``mask_height`` pixels, anchored at world offset
    ``world_offset`` at scale ``world_scale``) is independent of which tiles
    are actually allocated; reads outside allocated tiles return transparent.

    Painting operations snap the dirty region to tile boundaries, allocate
    freshly-touched tiles with a transparent fill, and never resize the
    logical bounds.  ``resize()`` and ``rescale()`` return a new TiledMask so
    callers can replace the stored reference atomically.
    """

    __slots__ = (
        "mask_width",
        "mask_height",
        "world_offset",
        "world_scale",
        "_tiles",
    )

    def __init__(
        self,
        mask_width: int,
        mask_height: int,
        world_offset: tuple[float, float] = (0.0, 0.0),
        world_scale: float = 1.0,
    ) -> None:
        self.mask_width: int = max(1, int(mask_width))
        self.mask_height: int = max(1, int(mask_height))
        self.world_offset: tuple[float, float] = world_offset
        self.world_scale: float = float(world_scale)
        self._tiles: dict[tuple[int, int], QImage] = {}

    # ------------------------------------------------------------------
    # Legacy-compatibility shims so existing call-sites keep working.
    # ------------------------------------------------------------------

    def width(self) -> int:
        return self.mask_width

    def height(self) -> int:
        return self.mask_height

    # ------------------------------------------------------------------
    # Tile lifecycle
    # ------------------------------------------------------------------

    @staticmethod
    def _tile_range(mask_rect: QRect) -> tuple[int, int, int, int]:
        """Inclusive tile-coord range covering a mask-pixel rect."""
        x0 = mask_rect.x()
        y0 = mask_rect.y()
        x1 = mask_rect.x() + mask_rect.width() - 1
        y1 = mask_rect.y() + mask_rect.height() - 1
        return (
            x0 // TILE_SIZE,
            y0 // TILE_SIZE,
            x1 // TILE_SIZE,
            y1 // TILE_SIZE,
        )

    def _ensure_tile(self, tx: int, ty: int) -> QImage:
        key = (tx, ty)
        tile = self._tiles.get(key)
        if tile is None:
            tile = QImage(TILE_SIZE, TILE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
            tile.fill(QColor(0, 0, 0, 0))
            self._tiles[key] = tile
        return tile

    def _get_tile(self, tx: int, ty: int) -> QImage | None:
        return self._tiles.get((tx, ty))

    def tile_count(self) -> int:
        return len(self._tiles)

    def iter_tiles(self) -> Iterator[tuple[tuple[int, int], QImage]]:
        """Iterate ``((tx, ty), tile_image)`` pairs for every allocated tile."""
        return iter(self._tiles.items())

    def painted_bounds(self) -> QRect | None:
        """Return the union of all allocated tile rects in mask-pixel space.

        Returns ``None`` when no tile has been touched.  The returned rect
        is clipped to the logical mask bounds (``mask_width × mask_height``).
        Used by the Draw layer renderer to clip color-fill and distance
        transforms to the actually-painted region instead of operating on
        the full map.
        """
        if not self._tiles:
            return None
        xs = [k[0] for k in self._tiles.keys()]
        ys = [k[1] for k in self._tiles.keys()]
        tx0, tx1 = min(xs), max(xs)
        ty0, ty1 = min(ys), max(ys)
        rect = QRect(
            tx0 * TILE_SIZE,
            ty0 * TILE_SIZE,
            (tx1 - tx0 + 1) * TILE_SIZE,
            (ty1 - ty0 + 1) * TILE_SIZE,
        )
        return rect.intersected(QRect(0, 0, self.mask_width, self.mask_height))

    def painted_world_bounds(self) -> QRectF | None:
        """``painted_bounds`` mapped to world coordinates.  ``None`` if empty."""
        pb = self.painted_bounds()
        if pb is None or pb.isEmpty():
            return None
        s = self.world_scale
        if s <= 0.0:
            return None
        ox, oy = self.world_offset
        return QRectF(
            ox + pb.x() / s,
            oy + pb.y() / s,
            pb.width() / s,
            pb.height() / s,
        )

    def estimated_bytes(self) -> int:
        """Rough memory estimate for the allocated tiles (ARGB32)."""
        return len(self._tiles) * TILE_SIZE * TILE_SIZE * 4

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paint(
        self,
        paint_fn: Callable[[QPainter], None],
        dirty_mask_rect: QRectF | None = None,
        composition_mode: QPainter.CompositionMode | None = None,
        opacity: float = 1.0,
        smooth: bool = False,
    ) -> None:
        """Apply ``paint_fn`` to the dirty-mask region as if the mask was
        a single continuous QImage.

        The implementation uses a staged pipeline to eliminate per-tile
        seam artifacts:

          1. Read the current state of every affected tile into a
             CONTIGUOUS scratch QImage covering ``dirty_mask_rect``.
          2. Open a SINGLE QPainter on that scratch image and invoke
             ``paint_fn``.  Composition mode, opacity and
             SmoothPixmapTransform are applied ONCE on this painter,
             so the raster engine never clips an opacity-group buffer
             against tile boundaries — all pixels of the brush stroke
             are drawn under identical conditions.
          3. Copy the scratch image back into each affected tile,
             overwriting that tile's painted region in-place.

        The previous per-tile-painter path produced TILE_SIZE-aligned
        seams whenever ``opacity != 1.0`` OR the stamp had sub-pixel
        / soft-falloff edges, because Qt opened one opacity-group
        buffer per tile and clipped each independently.  The scratch
        approach uses one buffer total so identical inputs yield
        identical outputs across the whole stroke.

        When ``dirty_mask_rect`` is None, every allocated tile is
        repainted (used by region-wide ops like ``clear_region``
        fallback).
        """
        if dirty_mask_rect is None:
            full = QRect(0, 0, self.mask_width, self.mask_height)
        else:
            # Inflate by one pixel to absorb float-to-int rounding noise.
            r = dirty_mask_rect.adjusted(-1.0, -1.0, 1.0, 1.0).toAlignedRect()
            full = r.intersected(QRect(0, 0, self.mask_width, self.mask_height))
        if full.isEmpty():
            return

        tx0, ty0, tx1, ty1 = self._tile_range(full)

        # Ensure every affected tile exists so step 3 can write them
        # back even if the dirty region currently covers empty areas.
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                self._ensure_tile(tx, ty)

        # --- 1. Build the scratch buffer from current tile contents.
        scratch = QImage(
            full.width(), full.height(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        scratch.fill(QColor(0, 0, 0, 0))
        sp = QPainter(scratch)
        try:
            for ty in range(ty0, ty1 + 1):
                for tx in range(tx0, tx1 + 1):
                    tile = self._get_tile(tx, ty)
                    if tile is None:
                        continue
                    sp.drawImage(
                        QPoint(
                            tx * TILE_SIZE - full.x(),
                            ty * TILE_SIZE - full.y(),
                        ),
                        tile,
                    )
        finally:
            sp.end()

        # --- 2. Invoke paint_fn against a SINGLE painter on the scratch.
        # paint_fn expects mask-pixel coords, so translate the scratch
        # origin to compensate for its offset into the mask.
        p = QPainter(scratch)
        try:
            if smooth:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if composition_mode is not None:
                p.setCompositionMode(composition_mode)
            if opacity != 1.0:
                p.setOpacity(opacity)
            p.translate(-full.x(), -full.y())
            paint_fn(p)
        finally:
            p.end()

        # --- 3. Write the scratch back into each affected tile.
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                tile = self._get_tile(tx, ty)
                if tile is None:
                    continue
                tile_origin_x = tx * TILE_SIZE
                tile_origin_y = ty * TILE_SIZE
                # Source rect inside scratch corresponding to this tile.
                src_x = tile_origin_x - full.x()
                src_y = tile_origin_y - full.y()
                # Intersection of tile with dirty region in scratch coords.
                sx0 = max(0, src_x)
                sy0 = max(0, src_y)
                sx1 = min(scratch.width(), src_x + TILE_SIZE)
                sy1 = min(scratch.height(), src_y + TILE_SIZE)
                if sx0 >= sx1 or sy0 >= sy1:
                    continue
                # Where in the tile does the scratch region land?
                dx = sx0 - src_x
                dy = sy0 - src_y
                tp = QPainter(tile)
                try:
                    # CompositionMode_Source overwrites — the scratch
                    # already holds the fully-composed post-stroke
                    # pixels (it was initialised from this very tile
                    # and then had the brush applied on top), so we
                    # want byte-identical replacement, not blending.
                    tp.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_Source,
                    )
                    tp.drawImage(
                        QPoint(dx, dy),
                        scratch,
                        QRect(sx0, sy0, sx1 - sx0, sy1 - sy0),
                    )
                finally:
                    tp.end()

        # --- Debug: sample pixel alphas on BOTH sides of every tile
        # boundary that the brush stamp touched, both in the scratch
        # (= what we wanted to write) and in the tiles (= what actually
        # got stored).  A mismatch here would mean the Source-mode blit
        # above is corrupting pixels; identical values prove the mask
        # itself is seam-free and the artifact comes from a downstream
        # consumer (read_region, update_composite_dirty_rect, _ibuf
        # composite, or the final layer paint).
        if _TRACE_MASK_SEAMS:
            op_name = "unknown"
            if composition_mode == QPainter.CompositionMode.CompositionMode_SourceOver:
                op_name = "SourceOver"
            elif composition_mode == QPainter.CompositionMode.CompositionMode_DestinationOut:
                op_name = "DestinationOut"
            _trace(
                f"paint() op={op_name} opacity={opacity:.3f} "
                f"smooth={smooth} dirty={full.x()},{full.y()} "
                f"{full.width()}x{full.height()} "
                f"tiles=({tx0}..{tx1}, {ty0}..{ty1})"
            )
            # Compare scratch vs. stored tile at every inter-tile seam
            # within the affected range.
            sample_y = full.y() + full.height() // 2
            for tx in range(tx0, tx1):
                seam_mask_x = (tx + 1) * TILE_SIZE  # first px of next tile
                # Only probe if the seam falls inside dirty region.
                if not (full.x() <= seam_mask_x < full.x() + full.width()):
                    continue
                sc_x = seam_mask_x - full.x()
                scratch_row = _sample_alpha_row(
                    scratch, sample_y - full.y(), sc_x - 2, 4,
                )
                # Rebuild the equivalent from the tile store.
                tile_left = self._get_tile(tx, sample_y // TILE_SIZE)
                tile_right = self._get_tile(tx + 1, sample_y // TILE_SIZE)
                tl_row = "(-)"
                tr_row = "(-)"
                if tile_left is not None:
                    tl_y = sample_y - (sample_y // TILE_SIZE) * TILE_SIZE
                    tl_row = _sample_alpha_row(
                        tile_left, tl_y, TILE_SIZE - 2, 2,
                    )
                if tile_right is not None:
                    tr_y = sample_y - (sample_y // TILE_SIZE) * TILE_SIZE
                    tr_row = _sample_alpha_row(tile_right, tr_y, 0, 2)
                _trace(
                    f"  vseam x={seam_mask_x} y={sample_y} | "
                    f"scratch=[{scratch_row}] | "
                    f"tile_L_right=[{tl_row}] tile_R_left=[{tr_row}]"
                )

    def paint_stamp(
        self,
        stamp: QImage,
        mask_rect: QRectF,
        composition_mode: QPainter.CompositionMode = QPainter.CompositionMode.CompositionMode_SourceOver,
        opacity: float = 1.0,
        smooth: bool = True,
    ) -> None:
        """Blit a stamp QImage into the tiles covering ``mask_rect``.

        ``mask_rect`` is the destination rectangle in mask-pixel coordinates;
        the stamp is scaled into it (matches the caller's existing
        ``drawImage(QRectF(x, y, w, h), stamp)`` idiom).
        """
        def _blit(p: QPainter) -> None:
            p.drawImage(mask_rect, stamp)

        self.paint(
            _blit,
            dirty_mask_rect=mask_rect,
            composition_mode=composition_mode,
            opacity=opacity,
            smooth=smooth,
        )

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def read_region(self, mask_rect: QRect) -> QImage:
        """Return a QImage covering ``mask_rect`` with painted tile content.

        Pixels outside allocated tiles are returned transparent.  The returned
        image is a fresh buffer; callers can mutate it without affecting the
        tile store.
        """
        rect = mask_rect.intersected(QRect(0, 0, self.mask_width, self.mask_height))
        if rect.isEmpty():
            return QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)

        out = QImage(rect.width(), rect.height(), QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(QColor(0, 0, 0, 0))

        tx0, ty0, tx1, ty1 = self._tile_range(rect)
        p = QPainter(out)
        try:
            # Use CompositionMode_Source so each tile's pixels OVERWRITE
            # the transparent initial state instead of being
            # SourceOver-blended.  SourceOver with an empty premultiplied
            # dest should mathematically produce src-identical pixels,
            # but Qt's raster engine has shown rounding differences at
            # low-alpha premultiplied inputs — using Source removes the
            # blend formula entirely and guarantees byte-exact tile
            # content lands in the output buffer.  Adjacent tiles do
            # not overlap in output coords, so Source cannot cause
            # inter-tile corruption.
            p.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_Source,
            )
            for ty in range(ty0, ty1 + 1):
                for tx in range(tx0, tx1 + 1):
                    tile = self._get_tile(tx, ty)
                    if tile is None:
                        continue
                    p.drawImage(
                        QPoint(tx * TILE_SIZE - rect.x(), ty * TILE_SIZE - rect.y()),
                        tile,
                    )
        finally:
            p.end()

        if _TRACE_MASK_SEAMS:
            # Sample alpha across every vertical tile seam inside `rect`
            # to prove read_region produced contiguous pixels.
            sample_y = rect.height() // 2
            for tx in range(tx0, tx1):
                seam_mask_x = (tx + 1) * TILE_SIZE
                if not (rect.x() <= seam_mask_x < rect.x() + rect.width()):
                    continue
                out_x = seam_mask_x - rect.x()
                row = _sample_alpha_row(out, sample_y, out_x - 2, 4)
                _trace(
                    f"read_region seam x={seam_mask_x} y={rect.y()+sample_y} | "
                    f"out[{row}]"
                )

        return out

    def to_full_image(self) -> QImage:
        """Return a stitched QImage covering the whole logical mask bounds.

        Use for legacy call-sites that still consume ``channel.mask_image``
        as a single buffer.  Pixels outside allocated tiles are transparent.
        """
        return self.read_region(QRect(0, 0, self.mask_width, self.mask_height))

    # ------------------------------------------------------------------
    # Snapshots for undo/redo
    # ------------------------------------------------------------------

    def snapshot(self) -> dict:
        """Deep-copy every tile so it can be restored by ``restore()``.

        Returns a dict mapping tile-coord tuples to deep-copied QImages so
        subsequent paints do not mutate the snapshot.
        """
        return {
            key: img.copy()
            for key, img in self._tiles.items()
        }

    def restore(self, snap: dict) -> None:
        """Replace the tile store with a snapshot taken by ``snapshot()``."""
        self._tiles = {
            key: img.copy()
            for key, img in snap.items()
        }

    # ------------------------------------------------------------------
    # Structural transforms
    # ------------------------------------------------------------------

    def resize(self, new_world_rect: QRectF) -> "TiledMask":
        """Return a new TiledMask covering ``new_world_rect`` with content preserved."""
        from app.models.draw_object import _MAX_MASK_DIM  # local import to avoid cycle

        w_raw = max(1, math.ceil(new_world_rect.width()))
        h_raw = max(1, math.ceil(new_world_rect.height()))
        scale = self.world_scale
        w_desired = max(1, round(w_raw * scale))
        h_desired = max(1, round(h_raw * scale))
        if _MAX_MASK_DIM > 0 and (w_desired > _MAX_MASK_DIM or h_desired > _MAX_MASK_DIM):
            cap = min(_MAX_MASK_DIM / w_desired, _MAX_MASK_DIM / h_desired)
            scale *= cap
        new_w = max(1, int(w_raw * scale))
        new_h = max(1, int(h_raw * scale))

        out = TiledMask(new_w, new_h, (new_world_rect.x(), new_world_rect.y()), scale)
        if not self._tiles:
            return out

        # Blit every old tile into the new mask at the correct offset.
        ox = (self.world_offset[0] - new_world_rect.x()) * scale
        oy = (self.world_offset[1] - new_world_rect.y()) * scale
        sf = scale / self.world_scale

        full_old = self.to_full_image()
        def _blit(p: QPainter) -> None:
            p.translate(ox, oy)
            p.scale(sf, sf)
            p.drawImage(QPointF(0.0, 0.0), full_old)

        out.paint(
            _blit,
            dirty_mask_rect=QRectF(0, 0, new_w, new_h),
            composition_mode=QPainter.CompositionMode.CompositionMode_SourceOver,
            smooth=True,
        )
        return out

    def rescale(self, new_scale: float) -> "TiledMask":
        """Return a new TiledMask rescaled to ``new_scale``, content preserved."""
        if abs(self.world_scale - new_scale) < 0.001 or not self._tiles:
            # No-op path: duplicate without extra work.
            out = TiledMask(self.mask_width, self.mask_height, self.world_offset, new_scale)
            out._tiles = {k: v.copy() for k, v in self._tiles.items()}
            return out

        ratio = new_scale / self.world_scale
        new_w = max(1, round(self.mask_width * ratio))
        new_h = max(1, round(self.mask_height * ratio))

        full_old = self.to_full_image()
        scaled = full_old.scaled(
            new_w, new_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        out = TiledMask(new_w, new_h, self.world_offset, new_scale)
        out.replace_from_image(scaled)
        return out

    def replace_from_image(self, img: QImage) -> None:
        """Replace all tile content with pixels from ``img``.

        ``img`` is sliced into TILE_SIZE × TILE_SIZE tiles.  Fully-transparent
        tiles are dropped so untouched regions keep their zero-memory
        footprint — this is what makes a project's in-RAM cost scale with
        painted area instead of map area after a reload.
        """
        self._tiles.clear()
        if img.isNull() or img.width() == 0 or img.height() == 0:
            return

        try:
            import numpy as _np
        except Exception:
            _np = None

        w = min(img.width(), self.mask_width)
        h = min(img.height(), self.mask_height)
        ntx = (w + TILE_SIZE - 1) // TILE_SIZE
        nty = (h + TILE_SIZE - 1) // TILE_SIZE

        # Read the alpha plane once for the whole image so we can cheaply
        # skip empty tiles (numpy max-reduce) instead of allocating + blitting
        # them first.
        alpha_plane = None
        if _np is not None:
            src = img
            if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
                src = src.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            try:
                arr = _np.frombuffer(src.constBits(), dtype=_np.uint8,
                                     count=src.height() * src.bytesPerLine())
                arr = arr.reshape(src.height(), src.bytesPerLine())[:, : src.width() * 4]
                arr = arr.reshape(src.height(), src.width(), 4)
                alpha_plane = arr[:, :, 3]
            except Exception:
                alpha_plane = None

        for ty in range(nty):
            for tx in range(ntx):
                tx_px = tx * TILE_SIZE
                ty_px = ty * TILE_SIZE
                tw = min(TILE_SIZE, w - tx_px)
                th = min(TILE_SIZE, h - ty_px)

                if alpha_plane is not None:
                    region = alpha_plane[ty_px:ty_px + th, tx_px:tx_px + tw]
                    if region.size == 0 or not region.any():
                        continue  # skip — fully transparent tile, zero memory

                sub = img.copy(QRect(tx_px, ty_px, tw, th))
                if sub.width() != TILE_SIZE or sub.height() != TILE_SIZE:
                    padded = QImage(TILE_SIZE, TILE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
                    padded.fill(QColor(0, 0, 0, 0))
                    pp = QPainter(padded)
                    pp.drawImage(QPoint(0, 0), sub)
                    pp.end()
                    sub = padded
                elif sub.format() != QImage.Format.Format_ARGB32_Premultiplied:
                    sub = sub.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                self._tiles[(tx, ty)] = sub

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_image(
        cls,
        img: QImage,
        world_offset: tuple[float, float],
        world_scale: float,
    ) -> "TiledMask":
        """Build a TiledMask from an existing full-size QImage."""
        out = cls(img.width(), img.height(), world_offset, world_scale)
        out.replace_from_image(img)
        return out
