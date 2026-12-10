"""Module-level brush stamp cache with programmatic round-brush generation."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtGui import QColor, QImage

from app.io.brush_library import load_catalog

# Built-in brush IDs that are generated programmatically from a hardness value
# instead of being loaded from their PNG file.
_ROUND_BRUSH_IDS = {"round_soft", "round_hard"}
# Procedural speckle brushes — scattered soft dots inside a radial
# footprint.  Three variants with different density / dot size for
# different weathering looks.
_SPECKLE_VARIANTS: dict[str, dict] = {
    "speckle_dots": dict(
        density=0.040,        # dots per sq-px of brush area
        dot_radius_px=4.0,    # mean dot radius in px
        size_jitter=0.3,      # ± fraction of dot radius variation
    ),
    "speckle_grain": dict(
        density=0.12,
        dot_radius_px=1.8,
        size_jitter=0.2,
    ),
    "speckle_splatter": dict(
        density=0.010,
        dot_radius_px=9.0,
        size_jitter=0.7,      # heavy size variation = splat look
    ),
}
# Procedural non-round brushes — same "built-in, not loaded from PNG"
# contract.  All three grunge variants share the same irregular polygon
# silhouette + ridge-crosshatch generator; they differ only in how many
# ridge bands the generator sums (dense → sparse → single scratch).
# Stable seed so repeated stamps along a stroke don't flicker.
# Per-variant generator parameters.  Keep the grunge family DISTINCT:
#   * ``grunge``       — round outline, dense crosshatch, moderate ridges.
#   * ``grunge_sparse``— polygon outline, FEW crossing scratches, each
#                        scratch THINNER + LONGER (wider ridge spacing +
#                        sharper band profile).
#   * ``grunge_single``— polygon outline, ONE scratch, also thin + long.
_GRUNGE_VARIANTS: dict[str, dict] = {
    # Standard round-silhouette variants.  ``grunge_thin`` is the same
    # shape with THINNER crosshatch lines (smaller ridge_sharpness
    # exponent → narrower bright bands).
    "grunge": dict(
        n_ridges=5,
        polygon_silhouette=False,
        ridge_spacing_px=38.0,
        ridge_sharpness=0.5,
    ),
    "grunge_thin": dict(
        n_ridges=5,
        polygon_silhouette=False,
        ridge_spacing_px=38.0,
        ridge_sharpness=0.22,    # much thinner than classic Grunge
    ),
    # Polygon-silhouette "sparse" variant — a single short thin line.
    "grunge_sparse": dict(
        n_ridges=1,
        polygon_silhouette=True,
        ridge_spacing_px=90.0,
        ridge_sharpness=0.25,
    ),
    # Polygon-silhouette "scratch" — a single long thin line across the stamp.
    "grunge_single": dict(
        n_ridges=1,
        polygon_silhouette=True,
        ridge_spacing_px=140.0,
        ridge_sharpness=0.22,
    ),
    # Polygon-silhouette "solo" — single thick line across the stamp.
    # Counterpart to Grunge Scratch: same shape but a BOLDER line for
    # heavier single-mark weathering.
    "grunge_solo": dict(
        n_ridges=1,
        polygon_silhouette=True,
        ridge_spacing_px=140.0,
        ridge_sharpness=0.70,
    ),
}
# Procedural puddle/mud brush — one irregular main pool + 1-2 connected
# lobes (metaball-merged for natural wet silhouette) + small satellite
# droplets around the body.  Perfect for painting puddles, mud splashes,
# wet ground stains.
_PUDDLE_BRUSH_IDS = {"puddle"}
_PROCEDURAL_BRUSH_IDS = (
    _ROUND_BRUSH_IDS
    | set(_GRUNGE_VARIANTS.keys())
    | set(_SPECKLE_VARIANTS.keys())
    | _PUDDLE_BRUSH_IDS
)

# Extra diameter added to round-brush stamps (= 2 px extra radius each side).
# The fringe ensures that even the very edge of a hard-brush stamp slightly
# overlaps neighbouring stamps, eliminating the scalloped/beaded artefact that
# would otherwise appear at the nominal brush radius.
_ROUND_FRINGE_PX: int = 4

# Gaussian sigma range for the soft-zone (fringe beyond the hard inner zone).
# At hardness=0: sigma = _SIGMA_SOFT (wide, gentle falloff)
# At hardness=1: sigma = _SIGMA_HARD (very narrow, almost-instant dropoff → crisp edge)
_SIGMA_SOFT: float = 0.40
_SIGMA_HARD: float = 0.15

# Cache key: (brush_id, nominal_size_px, hardness_level 0-20)
_cache: dict[tuple[str, int, int], QImage] = {}
_MAX_CACHE_ENTRIES = 256  # L19: cap memory usage (256 stamps ≈ a few MB)


def get_stamp_draw_size(brush_id: str, brush_size: float) -> float:
    """Return the world-space draw diameter for a brush stamp.

    Round brushes add a fringe beyond the nominal radius so that adjacent
    stamps always overlap → no scalloping at the nominal brush edge.
    PNG brushes draw at exactly brush_size.
    """
    if brush_id in _ROUND_BRUSH_IDS:
        return brush_size + _ROUND_FRINGE_PX
    return brush_size


def get_brush_stamp(
    brush_id: str, size_px: int, hardness: float
) -> QImage | None:
    """Return a cached brush stamp at the given pixel size.

    For built-in round brushes (round_soft, round_hard) the stamp is
    generated mathematically from the hardness value:
      0.0 = pure gradient from center to edge (maximum softness)
      1.0 = nearly hard circular edge (very narrow transition zone)

    For all other brushes the PNG is loaded as-is; hardness is ignored.

    Returns a QImage in ARGB32_Premultiplied format (white pixels, varying alpha).
    """
    hardness_level = max(0, min(20, round(hardness * 20)))
    size_px = max(1, size_px)
    key = (brush_id, size_px, hardness_level)

    if key in _cache:
        return _cache[key]

    if brush_id in _ROUND_BRUSH_IDS:
        stamp = _generate_round_brush(size_px, hardness)
    elif brush_id in _GRUNGE_VARIANTS:
        stamp = _generate_grunge_brush(
            size_px, hardness,
            variant_seed=hash(brush_id) & 0xFFFFFFFF,
            **_GRUNGE_VARIANTS[brush_id],
        )
    elif brush_id in _SPECKLE_VARIANTS:
        stamp = _generate_speckle_brush(
            size_px, hardness,
            variant_seed=hash(brush_id) & 0xFFFFFFFF,
            **_SPECKLE_VARIANTS[brush_id],
        )
    elif brush_id in _PUDDLE_BRUSH_IDS:
        stamp = _generate_puddle_brush(
            size_px, hardness,
            variant_seed=hash(brush_id) & 0xFFFFFFFF,
        )
    else:
        stamp = _load_png_brush(brush_id, size_px)

    if stamp is not None:
        if len(_cache) >= _MAX_CACHE_ENTRIES:  # L19: evict oldest entry to cap memory
            _cache.pop(next(iter(_cache)))
        _cache[key] = stamp
    return stamp


def _generate_round_brush(nominal_px: int, hardness: float) -> QImage:
    """Generate a round brush stamp with pixel-perfect Gaussian falloff.

    The returned image is (nominal_px + _ROUND_FRINGE_PX) × (…) pixels.
    It should be drawn at world size get_stamp_draw_size(id, nominal_px).

    Peak alpha is always 1.0 (fully opaque centre).
    Hardness controls only the width of the soft transition zone:
      0.0 = Gaussian spans the full stamp radius (maximum softness)
      1.0 = hard edge at nominal radius + 2 px anti-alias fringe only

    With CompositionMode_Lighten (MAX) a single stroke never exceeds 1.0.
    Multiple strokes accumulate via SourceOver in the composite.

    Alpha is computed pixel-by-pixel (not via QRadialGradient) for a
    mathematically exact profile — no gradient-stop approximation artefacts.
    """
    stamp_px = nominal_px + _ROUND_FRINGE_PX
    nominal_r = nominal_px / 2.0
    stamp_r = stamp_px / 2.0
    cx = cy = stamp_px / 2.0

    # Build coordinate grids vectorized — avoids per-pixel Python loop
    xs = np.arange(stamp_px, dtype=np.float32) - cx
    ys = np.arange(stamp_px, dtype=np.float32) - cy
    xx, yy = np.meshgrid(xs, ys)  # shape: (stamp_px, stamp_px)
    dist = np.hypot(xx, yy)  # absolute distance from centre

    if hardness >= 1.0:
        # Perfect hard circle at nominal radius with 1px anti-aliasing.
        # Signed-distance-field technique: alpha = clamp(nominal_r + 0.5 - dist).
        alpha_f = np.clip(nominal_r + 0.5 - dist, 0.0, 1.0).astype(np.float32)
    else:
        t = dist / stamp_r  # normalized distance from centre

        # Inner zone: flat peak up to inner_frac of stamp radius
        inner_frac = hardness * (nominal_r / stamp_r)
        inner_frac = max(0.0, min(0.998, inner_frac))

        # Sigma interpolates between hard (sharp fringe) and soft (wide fringe)
        sigma = _SIGMA_HARD + (1.0 - hardness) * (_SIGMA_SOFT - _SIGMA_HARD)

        # Compute alpha for each pixel
        alpha_f = np.zeros(t.shape, dtype=np.float32)

        inside_mask = t < 1.0
        hard_mask = inside_mask & (t <= inner_frac)
        soft_mask = inside_mask & ~hard_mask

        # Hard inner zone: fully opaque
        alpha_f[hard_mask] = 1.0

        # Soft fringe: Gaussian falloff
        if inner_frac < 0.998:
            t_norm = (t[soft_mask] - inner_frac) / (1.0 - inner_frac)
            alpha_f[soft_mask] = np.exp(-0.5 * (t_norm / sigma) ** 2)

    # Convert to uint8 alpha channel
    alpha_u8 = np.clip(np.round(alpha_f * 255), 0, 255).astype(np.uint8)

    # Build ARGB32_Premultiplied pixel values: R=G=B=A (white stamp)
    # Pack as uint32 in row-major order for QImage
    a32 = alpha_u8.astype(np.uint32)
    pixels = (a32 << 24) | (a32 << 16) | (a32 << 8) | a32  # shape: (stamp_px, stamp_px)

    # Write pixels into QImage via scanline bytes
    img = QImage(stamp_px, stamp_px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))

    # pixels is in row-major (y, x) order — copy row by row using tobytes()
    pixels_c = np.ascontiguousarray(pixels)
    for row in range(stamp_px):
        row_bytes = pixels_c[row].tobytes()
        bits = img.scanLine(row)
        bits[:len(row_bytes)] = row_bytes

    return img


# ---------------------------------------------------------------------------
# Procedural "Grunge" brush — large, noise-carved, irregular edge
# ---------------------------------------------------------------------------

# Deterministic seed so every call with the same (size, hardness) returns
# EXACTLY the same stamp — important for stroke stability (stamps along a
# stroke stay visually consistent, not flickering between random shapes).
_GRUNGE_SEED = 0x6E756472   # ascii "nudr" — stable, arbitrary

def _generate_grunge_brush(
    size_px: int,
    hardness: float,
    n_ridges: int = 5,
    variant_seed: int = 0,
    polygon_silhouette: bool = False,
    ridge_spacing_px: float = 38.0,
    ridge_sharpness: float = 0.5,
) -> QImage:
    """Generate a grunge stamp — crosshatch scratches on a round OR
    irregular polygonal silhouette.  Perfect for mud / dirt / scratches.

    * ``n_ridges`` — 1 = single scratch, 2 = a few crossings,
      5 = dense crosshatch.
    * ``polygon_silhouette`` — False (default) = round outline (the
      classic grunge look); True = irregular 10-corner polygon outline
      (used by the sparse / single scratch variants).
    * ``ridge_spacing_px`` — larger = fewer, more widely-spaced ridges
      → "longer" lines across the stamp.
    * ``ridge_sharpness`` — ``abs(sin())`` is raised to this power.
      Lower = sharper / thinner bright line; higher = wider soft band.
    * ``variant_seed`` perturbs polygon + ridge angles so the sparse /
      single variants look distinct from the main grunge.

    ``hardness`` controls how much of the inner area stays solid:
      * 0.0 = very ragged, lots of inner holes
      * 1.0 = mostly solid interior, only the edges are eroded
    """
    stamp_px = max(8, int(size_px))
    r = stamp_px / 2.0
    cx = cy = stamp_px / 2.0

    xs = np.arange(stamp_px, dtype=np.float32) - cx
    ys = np.arange(stamp_px, dtype=np.float32) - cy
    xx, yy = np.meshgrid(xs, ys)
    dist = np.hypot(xx, yy)

    import random as _random
    if polygon_silhouette:
        # Irregular 10-corner polygon silhouette (same math as before —
        # kept behind the flag because the plain round outline is what
        # the user prefers for the main Grunge brush).
        angle = np.arctan2(yy, xx)
        angle = np.where(angle < 0, angle + 2.0 * math.pi, angle)
        shape_rng = _random.Random(_GRUNGE_SEED ^ variant_seed ^ 0x5417)
        n_corners = 10
        raw_angles = sorted(
            (i + shape_rng.uniform(-0.35, 0.35))
            * (2.0 * math.pi / n_corners)
            % (2.0 * math.pi)
            for i in range(n_corners)
        )
        corner_angles = np.array(raw_angles, dtype=np.float32)
        corner_radii = np.array(
            [r * shape_rng.uniform(0.60, 1.00) for _ in range(n_corners)],
            dtype=np.float32,
        )
        idx = np.searchsorted(corner_angles, angle, side="right") - 1
        idx = idx % n_corners
        nxt = (idx + 1) % n_corners
        a0 = corner_angles[idx]
        a1 = corner_angles[nxt]
        delta_a = np.where(a1 > a0, a1 - a0, a1 - a0 + 2.0 * math.pi)
        pix_delta = np.where(
            angle >= a0, angle - a0, angle - a0 + 2.0 * math.pi,
        )
        t = np.where(delta_a > 1e-6, pix_delta / delta_a, 0.0).astype(np.float32)
        local_r = (
            corner_radii[idx] + t * (corner_radii[nxt] - corner_radii[idx])
        )
    else:
        # Round silhouette — the classic grunge look.
        local_r = np.full_like(dist, r, dtype=np.float32)

    # --- Base alpha: solid core → Gaussian falloff → cut at silhouette
    inner_frac = 0.20 + 0.45 * max(0.0, min(1.0, hardness))
    inner_r = local_r * inner_frac
    sigma = np.maximum(1.0, (local_r - inner_r) * 0.6)
    base = np.where(
        dist <= inner_r,
        np.ones_like(dist, dtype=np.float32),
        np.exp(-0.5 * ((dist - inner_r) / sigma) ** 2).astype(np.float32),
    )
    base = np.where(dist < local_r, base, 0.0).astype(np.float32)

    # --- Ridge noise ---------------------------------------------------
    # ``ridge_spacing_px`` larger = wider gaps between parallel ridges →
    # fewer visible scratches across the stamp = "longer" lines (each
    # ridge spans a bigger fraction of the brush width).
    # ``ridge_sharpness`` smaller = thinner bright line.
    rng = _random.Random(_GRUNGE_SEED ^ variant_seed)
    noise = np.zeros_like(dist, dtype=np.float32)
    n_ridges = max(1, int(n_ridges))
    base_freq = math.pi / max(1.0, ridge_spacing_px)
    for i in range(n_ridges):
        freq = base_freq * rng.uniform(0.6, 1.8)
        phase = rng.uniform(0.0, 2.0 * math.pi)
        theta = rng.uniform(0.0, 2.0 * math.pi)
        ct, st = math.cos(theta), math.sin(theta)
        u = xx * ct - yy * st
        band = 1.0 - np.power(
            np.abs(np.sin(freq * u + phase)), ridge_sharpness,
        )
        noise = np.maximum(noise, band.astype(np.float32))
    noise = np.clip(0.5 + (noise - 0.5) * 1.5, 0.0, 1.0)

    # --- Erosion ------------------------------------------------------
    # Hole-probability threshold varies radially: the silhouette rim
    # gets more eroded than the centre so the outline stays ragged, but
    # inside the brush the carving is UNIFORM — no big dense clumps vs
    # empty gaps.  (A low-frequency "macro clumpiness" mask used to be
    # layered on top for extra variation; removed because it dominated
    # the look and the user preferred the straightforward crosshatch.)
    radial_frac = np.clip(dist / r, 0.0, 1.0)
    erode = 1.0 - max(0.0, min(1.0, hardness))
    inner_hole_prob = 0.35 + 0.35 * erode
    edge_hole_prob = 0.75 + 0.20 * erode
    hole_prob = (
        inner_hole_prob
        + (edge_hole_prob - inner_hole_prob) * radial_frac
    )

    band_half = 0.10
    carve = np.clip((noise - hole_prob) / (2.0 * band_half) + 0.5, 0.0, 1.0)

    alpha_f = base * carve

    alpha_u8 = np.clip(np.round(alpha_f * 255), 0, 255).astype(np.uint8)
    a32 = alpha_u8.astype(np.uint32)
    pixels = (a32 << 24) | (a32 << 16) | (a32 << 8) | a32
    img = QImage(stamp_px, stamp_px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    pixels_c = np.ascontiguousarray(pixels)
    for row in range(stamp_px):
        row_bytes = pixels_c[row].tobytes()
        bits = img.scanLine(row)
        bits[:len(row_bytes)] = row_bytes
    return img


# ---------------------------------------------------------------------------
# Procedural "Speckle" brushes — scattered soft dots inside a circle
# ---------------------------------------------------------------------------

_SPECKLE_SEED = 0x53504B4C   # ascii "SPKL"

def _generate_speckle_brush(
    size_px: int,
    hardness: float,
    density: float = 0.04,
    dot_radius_px: float = 4.0,
    size_jitter: float = 0.3,
    variant_seed: int = 0,
) -> QImage:
    """Generate a speckle stamp — N soft dots scattered at random
    positions inside the brush circle.

    * ``density``     — dots per square pixel of brush area.  Scales
      naturally with brush size so a big brush contains proportionally
      more dots (no visible gaps, same visual density).
    * ``dot_radius_px`` — mean dot radius; each dot's actual size is
      jittered by ``±size_jitter × dot_radius_px``.
    * ``hardness``   — fades the OUTER ring of dots so the silhouette
      doesn't end at a hard circle.  1 = crisp edge, 0 = very soft.
    """
    stamp_px = max(8, int(size_px))
    r = stamp_px / 2.0
    cx = cy = stamp_px / 2.0

    xs = np.arange(stamp_px, dtype=np.float32) - cx
    ys = np.arange(stamp_px, dtype=np.float32) - cy
    xx, yy = np.meshgrid(xs, ys)
    dist = np.hypot(xx, yy)

    # Base radial falloff — dots near the rim fade out so the stamp
    # has a rounded silhouette instead of a hard circle crop.
    inner_frac = 0.55 + 0.40 * max(0.0, min(1.0, hardness))
    inner_r = r * inner_frac
    sigma = max(1.0, (r - inner_r) * 0.6)
    base_falloff = np.where(
        dist <= inner_r,
        np.ones_like(dist, dtype=np.float32),
        np.exp(-0.5 * ((dist - inner_r) / sigma) ** 2).astype(np.float32),
    )
    base_falloff = np.where(dist < r, base_falloff, 0.0).astype(np.float32)

    # Number of dots scales with brush AREA so visual dot density is
    # constant across brush sizes.
    area = math.pi * r * r
    n_dots = max(1, int(area * density))

    import random as _random
    rng = _random.Random(_SPECKLE_SEED ^ variant_seed)

    alpha = np.zeros_like(dist, dtype=np.float32)
    placed = 0
    attempts = 0
    # Rejection-sample dot positions with a radial density that falls off
    # toward the silhouette edge → the brush is DENSE in the centre and
    # noticeably SPARSER near the rim.  Each candidate is kept with
    # probability p(rad) = 1 − (rad/R)².  ``max_attempts`` caps the loop
    # so edge-heavy configs never spin forever.
    max_attempts = n_dots * 8
    while placed < n_dots and attempts < max_attempts:
        attempts += 1
        dx = rng.uniform(-r, r)
        dy = rng.uniform(-r, r)
        rad_sq = dx * dx + dy * dy
        if rad_sq >= r * r:
            continue
        radial_frac = math.sqrt(rad_sq) / r
        keep_prob = 1.0 - radial_frac * radial_frac
        if rng.random() > keep_prob:
            continue
        placed += 1
        dot_r = dot_radius_px * (
            1.0 + size_jitter * rng.uniform(-1.0, 1.0)
        )
        dot_r = max(0.6, dot_r)
        # Soft Gaussian dot.  sigma = 0.55 × radius keeps the visible
        # dot close to the nominal radius while fading smoothly.
        sg = max(0.5, dot_r * 0.55)
        d2 = (xx - dx) ** 2 + (yy - dy) ** 2
        dot_alpha = np.exp(-0.5 * d2 / (sg * sg)).astype(np.float32)
        # Hard-clip after 3σ so we don't carry long dim tails across
        # the whole stamp (perf + clean look).
        dot_alpha = np.where(d2 > (3.0 * sg) ** 2, 0.0, dot_alpha)
        alpha = np.maximum(alpha, dot_alpha)

    alpha_f = alpha * base_falloff

    alpha_u8 = np.clip(np.round(alpha_f * 255), 0, 255).astype(np.uint8)
    a32 = alpha_u8.astype(np.uint32)
    pixels = (a32 << 24) | (a32 << 16) | (a32 << 8) | a32
    img = QImage(stamp_px, stamp_px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    pixels_c = np.ascontiguousarray(pixels)
    for row in range(stamp_px):
        row_bytes = pixels_c[row].tobytes()
        bits = img.scanLine(row)
        bits[:len(row_bytes)] = row_bytes
    return img


# ---------------------------------------------------------------------------
# Procedural "Puddle" brush — connected organic pools + satellite droplets
# ---------------------------------------------------------------------------

_PUDDLE_SEED = 0x50444C21   # ascii "PDL!"

def _generate_puddle_brush(
    size_px: int,
    hardness: float,
    variant_seed: int = 0,
) -> QImage:
    """Generate a puddle/mud stamp — one irregular main pool with 1-2
    connected lobes (metaball-merged) and a few small satellite droplets
    scattered around the body.

    The silhouette is produced by a metaball potential field
    ``field(p) = sum_b rad_b(theta_b) / dist_b``.  Threshold at ``field == 1``
    gives the puddle outline; nearby blobs merge with a smooth neck
    (natural wet-pool look) instead of appearing as separate circles.

    Each blob's radius is deformed by low-order harmonics so the outline
    is rounded but not perfectly circular.

    ``hardness`` controls the edge softness: 1.0 = crisp outline,
    0.0 = wide feathered fringe (looks like wet bleed into surroundings).
    """
    stamp_px = max(8, int(size_px))
    r = stamp_px / 2.0
    cx = cy = stamp_px / 2.0

    xs = np.arange(stamp_px, dtype=np.float32) - cx
    ys = np.arange(stamp_px, dtype=np.float32) - cy
    xx, yy = np.meshgrid(xs, ys)

    import random as _random
    rng = _random.Random(_PUDDLE_SEED ^ variant_seed)

    # ----- Build CLUSTERS of blobs ------------------------------------
    # A few cluster centres (= separate wet patches); each cluster is
    # 3–6 small blobs placed around its centre.  Within a cluster the
    # blobs SUM-merge into one irregular patch; between clusters we
    # MAX-combine so the patches stay DISTINCT with real gaps between.
    # This reproduces the reference-image look: several separate wet
    # stains of various irregular shapes, not one giant uniform blob.
    cluster_centers: list[tuple[float, float, float]] = []
    n_clusters = rng.randint(6, 10)
    placed_c: list[tuple[float, float, float]] = []
    attempts = 0
    while len(cluster_centers) < n_clusters and attempts < n_clusters * 40:
        attempts += 1
        ang = rng.uniform(0.0, 2.0 * math.pi)
        dst = r * math.sqrt(rng.uniform(0.0, 0.80))
        cxp = math.cos(ang) * dst
        cyp = math.sin(ang) * dst
        # Varying cluster sizes → a couple big patches + several small
        # ones, matching the mixed-scale reference image.
        if rng.random() < 0.3:
            cluster_rad = r * rng.uniform(0.18, 0.26)
        else:
            cluster_rad = r * rng.uniform(0.08, 0.16)
        # Enforce a clear gap between clusters so patches stay distinct
        # (>1.0 of the combined radii = strictly separated).
        too_close = False
        for (ox, oy, orad) in placed_c:
            if math.hypot(cxp - ox, cyp - oy) < (cluster_rad + orad) * 1.15:
                too_close = True
                break
        if too_close:
            continue
        placed_c.append((cxp, cyp, cluster_rad))
        cluster_centers.append((cxp, cyp, cluster_rad))

    # For each cluster, generate 3–6 small deformed blobs placed near
    # the centre, then SUM their potentials into a per-cluster field.
    # MAX across clusters keeps patches separated.
    field = np.zeros_like(xx, dtype=np.float32)
    for (cxp, cyp, crad) in cluster_centers:
        cluster_field = np.zeros_like(xx, dtype=np.float32)
        n_blobs = rng.randint(3, 6)
        for _ in range(n_blobs):
            # Uniform-area placement inside the cluster disk.
            ang = rng.uniform(0.0, 2.0 * math.pi)
            dst = crad * math.sqrt(rng.uniform(0.0, 1.0))
            bx = cxp + math.cos(ang) * dst
            by = cyp + math.sin(ang) * dst
            rad = crad * rng.uniform(0.35, 0.65)
            h_amps = [
                rng.uniform(0.18, 0.30),
                rng.uniform(0.10, 0.18),
                rng.uniform(0.05, 0.10),
                rng.uniform(0.03, 0.07),
            ]
            h_ks = [2, 3, 5, 7]
            h_phases = [rng.uniform(0, 2 * math.pi) for _ in range(4)]
            dx = xx - bx
            dy = yy - by
            dist = np.hypot(dx, dy)
            theta = np.arctan2(dy, dx)
            rad_def = rad * (
                1.0
                + h_amps[0] * np.sin(h_ks[0] * theta + h_phases[0])
                + h_amps[1] * np.sin(h_ks[1] * theta + h_phases[1])
                + h_amps[2] * np.sin(h_ks[2] * theta + h_phases[2])
                + h_amps[3] * np.sin(h_ks[3] * theta + h_phases[3])
            )
            ratio = rad_def / np.maximum(dist, 0.5)
            cluster_field += ratio * ratio
        field = np.maximum(field, cluster_field)

    # ----- Soft field-to-alpha mapping (every puddle gets a soft rim) --
    # Puddles are wet — even at full hardness the silhouette should
    # fade from a dark core to a semi-transparent wet fringe, matching
    # the reference image where big puddles have a visible soft halo.
    # Using smoothstep over a wide band around field=1.0 means BIG
    # puddles (high peak field) get a thick soft rim and SMALL puddles
    # (low peak field) get a proportionally thinner one.
    # hardness just widens the band further for extra bleed.
    h = max(0.0, min(1.0, hardness))
    edge_lo = 0.35 - (1.0 - h) * 0.25   # 0.10 at h=0, 0.35 at h=1
    edge_hi = 1.15 + (1.0 - h) * 0.15   # 1.30 at h=0, 1.15 at h=1
    t = np.clip(
        (field - edge_lo) / max(1e-4, edge_hi - edge_lo), 0.0, 1.0,
    ).astype(np.float32)
    # Smoothstep (3t²-2t³) → smoother shoulder than a plain linear ramp,
    # avoids a visible contour line at the edge of each puddle.
    alpha_f = (t * t * (3.0 - 2.0 * t)).astype(np.float32)

    # ----- Darker cores on top of the soft rim -------------------------
    # The field value peaks at cluster centres; boost alpha there so the
    # inside of each puddle reads as "deeper wet" against its soft halo.
    core_boost = np.clip((field - 1.0) * 0.6, 0.0, 0.4).astype(np.float32)
    alpha_f = np.clip(alpha_f + core_boost * alpha_f, 0.0, 1.0)

    # ----- Tiny splash droplets scattered across the stamp -------------
    n_sat = rng.randint(12, 22)
    for _ in range(n_sat):
        ang = rng.uniform(0.0, 2.0 * math.pi)
        dst = r * math.sqrt(rng.uniform(0.0, 0.95))
        sdx = math.cos(ang) * dst
        sdy = math.sin(ang) * dst
        sat_r = rng.uniform(r * 0.010, r * 0.035)
        d2 = (xx - sdx) ** 2 + (yy - sdy) ** 2
        sigma = max(0.8, sat_r * 0.6)
        dot = np.exp(-0.5 * d2 / (sigma * sigma)).astype(np.float32)
        dot = np.where(d2 > (3.0 * sigma) ** 2, 0.0, dot)
        alpha_f = np.maximum(alpha_f, dot)

    # ----- Final circular clip (keeps everything inside stamp bounds) ---
    dist_center = np.hypot(xx, yy)
    alpha_f = np.where(dist_center < r, alpha_f, 0.0).astype(np.float32)

    alpha_u8 = np.clip(np.round(alpha_f * 255), 0, 255).astype(np.uint8)
    a32 = alpha_u8.astype(np.uint32)
    pixels = (a32 << 24) | (a32 << 16) | (a32 << 8) | a32
    img = QImage(stamp_px, stamp_px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    pixels_c = np.ascontiguousarray(pixels)
    for row in range(stamp_px):
        row_bytes = pixels_c[row].tobytes()
        bits = img.scanLine(row)
        bits[:len(row_bytes)] = row_bytes
    return img


# ---------------------------------------------------------------------------
# Organic random-shape brush (used by the Draw-tool "Random Shape" option)
# ---------------------------------------------------------------------------

# Cache for organic stamps keyed by
# (size_px, seed, hardness_level, points, squareness_level, aspect_level,
#  depth_level, erode_level).
# Capped so repeated strokes with the same key don't re-generate the blob.
_organic_cache: dict[tuple[int, int, int, int, int, int, int, int], QImage] = {}
_MAX_ORGANIC_CACHE = 64


def get_organic_blob(
    size_px: int, seed: int, hardness: float, points: int = 5,
    squareness: float = 0.0, aspect: float = 0.0, depth: float = 0.35,
    erode: float = 0.0,
) -> QImage:
    """Return an irregular blob-shaped stamp of the given pixel size.

    The silhouette is produced by a smooth radial noise function
    r(theta) = base * (1 + amp * sum_k a_k * sin(k*theta + phi_k))
    with random phases + amplitudes keyed by ``seed`` — so two strokes
    with different seeds produce different shapes, but the same seed is
    deterministic (handy for undo + repaint).

    ``points`` controls how many harmonics are summed (2–25).  Low values
    produce a nearly-round blob with 1–2 big bulges (smooth tree crown);
    high values add fine ripples / spikes (jagged shape).  Default 5.

    ``squareness`` in [0, 1] morphs the base shape from a circle (0) to
    an axis-aligned square (1).  Linear interpolation between a circle
    radius (constant 1) and a square radius (1 / max(|cos θ|, |sin θ|)).

    ``aspect`` in [0, 1] controls the random axis-stretch per seed:
    0 keeps the shape 1:1, 1 draws a log-uniform ratio in [1/2 .. 2]
    (so up to a 2:1 aspect ratio in either orientation).  The longer
    axis becomes ``size_px``; the shorter one shrinks accordingly.
    When ``aspect`` > 0, the stretched shape is ALSO rotated by a
    seed-driven random angle so the long axis is not always aligned
    with the pixel grid.

    ``depth`` in [0, ~0.8] controls how deeply the noise lobes bite into
    the blob (and how far they bulge out).  0 = perfect base shape with
    no deformation; higher values produce deeper valleys and taller
    bumps.  Default 0.35 matches the original look.

    ``erode`` in [0, 1] punches irregular holes out of the alpha mask —
    stronger near the silhouette boundary but with some baseline holes
    inside the blob too.  0 = pristine blob (default).  1 = maximum
    erosion.  The hole pattern is seeded from ``seed`` so it stays
    stable within one stroke.

    ``hardness`` in [0, 1] controls the edge softness: 1.0 = crisp
    silhouette, lower values add a Gaussian falloff band.  The blob
    bounding box STAYS ``size_px`` × ``size_px`` regardless of hardness.
    """
    size_px = max(1, int(size_px))
    hardness_level = max(0, min(20, round(hardness * 20)))
    n_harmonics = max(2, min(25, int(points)))
    squareness = max(0.0, min(1.0, float(squareness)))
    aspect = max(0.0, min(1.0, float(aspect)))
    depth = max(0.0, min(0.8, float(depth)))
    erode = max(0.0, min(1.0, float(erode)))
    sq_level = int(round(squareness * 100))
    aspect_level = int(round(aspect * 100))
    depth_level = int(round(depth * 100))
    erode_level = int(round(erode * 100))
    key = (
        size_px, int(seed), hardness_level, n_harmonics,
        sq_level, aspect_level, depth_level, erode_level,
    )
    if key in _organic_cache:
        return _organic_cache[key]

    import random as _random
    rng = _random.Random(int(seed))

    # Pre-compute random radial noise coefficients.  Low frequencies = big
    # bulges, high frequencies = fine ripples.  More harmonics → more
    # distinct lobes / spikes.
    phases = [rng.uniform(0.0, 2.0 * math.pi) for _ in range(n_harmonics)]
    amps = [rng.uniform(0.6, 1.0) / (k + 1) for k in range(n_harmonics)]
    amp_sum = sum(amps) or 1.0
    # Overall deformation strength — slider-driven ("Depth").
    amp_strength = depth

    # Seed-driven aspect ratio: log-uniform in [2^-aspect, 2^aspect].
    # When stretched, also pick a random rotation so the long axis
    # points in a random direction.
    if aspect > 0.0:
        exponent = rng.uniform(-aspect, +aspect)
        ratio_y = 2.0 ** exponent
        base_rotation = rng.uniform(0.0, 2.0 * math.pi)
    else:
        ratio_y = 1.0
        base_rotation = 0.0
    ratio_x = 1.0

    radius = size_px / 2.0
    # Base radius slightly smaller than the stamp so the deformed max still
    # fits inside the image (otherwise the blob gets clipped at lobes).
    base_r = radius * (1.0 - amp_strength)

    # --- PAD the image to accommodate the Gaussian falloff at low hardness ---
    # Without padding the Gaussian tail (up to 3·feather) would be clipped at
    # the image border → the stamp acquires a visible square outline when the
    # user drops hardness.  We over-allocate by `pad` pixels on every side so
    # the whole falloff fits; the caller (draw_tool) detects the oversize
    # image via image.width() and scales its draw-rect proportionally so the
    # nominal blob still occupies brush_size on the map.
    if hardness >= 0.99:
        feather = 0.0
        pad = 1
    else:
        feather = max(1.0, (1.0 - hardness) * radius * 0.4)
        # 3·sigma captures ~99.7% of the Gaussian; add 1 pixel safety margin.
        pad = int(math.ceil(3.0 * feather)) + 1
    img_size = size_px + 2 * pad
    cx = cy = img_size / 2.0

    def shape_base(theta: float) -> float:
        """Base radius: linear mix of unit circle and axis-aligned square,
        then anisotropically stretched by (ratio_x, ratio_y) in a
        coordinate frame rotated by ``base_rotation``."""
        tr = theta - base_rotation
        ct = math.cos(tr)
        st = math.sin(tr)
        max_cs = max(abs(ct), abs(st))
        square_r = 1.0 / max_cs if max_cs > 1e-9 else 1.0
        base = (1.0 - squareness) * 1.0 + squareness * square_r
        if ratio_x != 1.0 or ratio_y != 1.0:
            stretch_denom = math.sqrt((ct / ratio_x) ** 2 + (st / ratio_y) ** 2)
            if stretch_denom > 1e-9:
                base *= 1.0 / stretch_denom
        return base

    def shape_radius(theta: float) -> float:
        n = 0.0
        for k in range(n_harmonics):
            n += amps[k] * math.sin((k + 1) * theta + phases[k])
        n /= amp_sum
        return base_r * shape_base(theta) * (1.0 + amp_strength * n)

    # Pre-compute r(theta) for every angle on a 1-degree grid, then look
    # the value up per-pixel (cheaper than evaluating the full Fourier
    # sum for every pixel).
    import numpy as _np
    theta_grid = _np.linspace(0.0, 2.0 * math.pi, 361, endpoint=True, dtype=_np.float32)
    r_grid = _np.array([shape_radius(float(t)) for t in theta_grid], dtype=_np.float32)

    # Normalize so the blob's bounding box fits exactly into size_px:
    # scale r(theta) so that max(|x|, |y|) == radius across all theta.
    x_grid = r_grid * _np.cos(theta_grid)
    y_grid = r_grid * _np.sin(theta_grid)
    half_extent = max(
        float(_np.max(_np.abs(x_grid))),
        float(_np.max(_np.abs(y_grid))),
    )
    if half_extent > 1e-6:
        r_grid = r_grid * (radius / half_extent)

    xs = _np.arange(img_size, dtype=_np.float32) - cx
    ys = _np.arange(img_size, dtype=_np.float32) - cy
    xx, yy = _np.meshgrid(xs, ys)
    dist = _np.hypot(xx, yy)
    # atan2 in [-pi, pi]; map to [0, 2pi] for the lookup.
    ang = _np.arctan2(yy, xx)
    ang = _np.where(ang < 0, ang + 2.0 * math.pi, ang)
    # Nearest-degree lookup.
    idx = _np.clip(_np.round(ang * (360.0 / (2.0 * math.pi))).astype(_np.int32), 0, 360)
    r_at = r_grid[idx]

    if hardness >= 0.99:
        # Crisp silhouette with 1-px anti-alias.
        alpha_f = _np.clip(r_at + 0.5 - dist, 0.0, 1.0).astype(_np.float32)
    else:
        # Gaussian soft fringe whose width scales with (1 - hardness).
        alpha_f = _np.ones(dist.shape, dtype=_np.float32)
        outside = dist > r_at
        # Inside the silhouette → full alpha; outside → Gaussian falloff.
        d_out = dist[outside] - r_at[outside]
        alpha_f[outside] = _np.exp(-0.5 * (d_out / feather) ** 2)
        # Hard-clip to zero after 3 sigma (prevents long dim tails).
        alpha_f = _np.where(dist > r_at + 3.0 * feather, 0.0, alpha_f)

    # --- Erode: punch irregular holes out of the alpha mask ---
    # Driven by a sum of seed-keyed sinusoidal gratings (cheap value noise).
    # Hole probability biases toward the silhouette edge so the eroded
    # look is strongest near the boundary but still has some holes inside.
    if erode > 1e-4:
        nrng = _random.Random(int(seed) ^ 0xBEEF9A17)
        noise = _np.zeros(dist.shape, dtype=_np.float32)
        n_bands = 5
        total_amp = 0.0
        # Frequency scale relative to the blob radius so patterns are
        # shape-size-stable: ~3 cells across the blob at the base band.
        base_freq = 3.0 / max(1.0, radius)
        for b in range(n_bands):
            band_scale = 2.0 ** b
            fx = base_freq * band_scale * nrng.uniform(0.7, 1.3)
            fy = base_freq * band_scale * nrng.uniform(0.7, 1.3)
            px_phase = nrng.uniform(0.0, 2.0 * math.pi)
            py_phase = nrng.uniform(0.0, 2.0 * math.pi)
            # Random orientation per band
            theta_band = nrng.uniform(0.0, 2.0 * math.pi)
            ct_b = math.cos(theta_band); st_b = math.sin(theta_band)
            u = xx * ct_b - yy * st_b
            v = xx * st_b + yy * ct_b
            amp = 1.0 / band_scale
            total_amp += amp
            noise += amp * _np.sin(fx * u + px_phase) * _np.sin(fy * v + py_phase)
        if total_amp > 0:
            noise /= total_amp
        # Normalised radial fraction (0 at centre, 1 at silhouette edge).
        radial_frac = _np.clip(
            dist / _np.maximum(r_at, 1.0), 0.0, 1.0,
        ).astype(_np.float32)
        # Hole probability field: baseline + edge boost.
        # At erode == 1.0 → base 0.30 inside, up to 1.00 near the edge.
        base_prob = erode * 0.30
        edge_prob = erode * 0.70
        hole_prob = base_prob + edge_prob * radial_frac
        # Map probability to threshold on the noise field in [-1, 1]:
        # pixels with noise < threshold become holes.
        threshold = -1.0 + 2.0 * hole_prob
        # Soft-edged holes: smoothstep around the threshold so the holes
        # don't look stippled.
        band_half = 0.08  # tanh-like soft edge width
        mask = _np.clip((noise - threshold) / (2.0 * band_half) + 0.5, 0.0, 1.0)
        alpha_f = alpha_f * mask.astype(_np.float32)

    alpha_u8 = _np.clip(_np.round(alpha_f * 255), 0, 255).astype(_np.uint8)
    a32 = alpha_u8.astype(_np.uint32)
    pixels = (a32 << 24) | (a32 << 16) | (a32 << 8) | a32
    img = QImage(img_size, img_size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    pixels_c = _np.ascontiguousarray(pixels)
    for row in range(img_size):
        row_bytes = pixels_c[row].tobytes()
        bits = img.scanLine(row)
        bits[:len(row_bytes)] = row_bytes

    if len(_organic_cache) >= _MAX_ORGANIC_CACHE:
        _organic_cache.pop(next(iter(_organic_cache)))
    _organic_cache[key] = img
    return img


def _load_png_brush(brush_id: str, size_px: int) -> QImage | None:
    """Load a brush from the library PNG, scaled to size_px."""
    catalog = load_catalog()
    brush = catalog.find_by_id(brush_id)
    if brush is None or not brush.exists():
        return None

    raw = QImage(brush.file_path())
    if raw.isNull():
        return None

    scaled = raw.scaled(size_px, size_px)
    return scaled.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def invalidate(brush_id: str | None = None) -> None:
    """Clear cached stamp(s).

    If brush_id is given, removes only entries for that brush.
    If None, clears the entire cache.
    """
    if brush_id is None:
        _cache.clear()
    else:
        keys_to_remove = [k for k in _cache if k[0] == brush_id]
        for k in keys_to_remove:
            del _cache[k]
