"""Project Bundle — export/import a complete reproducible map package.

A ``.hexmap-bundle`` is a ZIP archive that contains everything needed to
re-open a map on another machine, even when the recipient does not have
the referenced textures / brushes / palettes / presets installed:

``manifest.json``        bundle format version + app version + summary
``project.hexmap``       the standard project JSON (verbatim)
``textures/catalog.json``   subset of the texture catalog (only bundled ids)
``textures/<filename>``     texture PNGs referenced by the project
``brushes/catalog.json``    subset of the brush catalog
``brushes/<filename>``      brush PNGs referenced by Draw channels
``palettes/*.json``         all user palettes (small, always included)
``presets/{grid,hexside,border,path,text}/*.json``  all user presets
``user_assets/<path>``      user AssetObject images (relative tree)

Design goals:
- Round-trips cleanly: export → delete source assets → import on a bare
  install reproduces the exact same visual state.
- Never bundles built-in files (they are present on every install;
  bundling them would multiply bundle size and risk overwriting the
  canonical installation).
- Conflict resolution on import is caller-driven: ``overwrite``,
  ``skip`` or ``rename`` applied uniformly to every conflict.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Callable

from app.io import brush_library, palette_manager, texture_library
from app.io import (
    border_preset_manager,
    hexside_preset_manager,
    path_preset_manager,
    preset_manager,
    text_preset_manager,
)
from app.io.user_data import (
    get_app_data_dir,
    get_border_presets_dir,
    get_builtin_assets_dir,
    get_draw_presets_dir,
    get_hexside_presets_dir,
    get_palettes_dir,
    get_path_presets_dir,
    get_presets_dir,
    get_text_presets_dir,
    get_user_assets_dir,
    get_user_brushes_dir,
    get_user_textures_dir,
)
from app.io.project_io import save_project
from app.models.project import Project
from app.version import VERSION

BUNDLE_FORMAT_VERSION = 1
BUNDLE_EXTENSION = ".hexmap-bundle"
_BUILTIN_PREFIX = "builtin:"


# ────────────────────────────────────────────────────────────────────────
# Reference collection
# ────────────────────────────────────────────────────────────────────────

@dataclass
class ReferencedAssets:
    """Set of asset IDs / paths the project depends on."""

    texture_ids: set[str] = field(default_factory=set)
    brush_ids: set[str] = field(default_factory=set)
    # Pattern IDs are tracked separately from texture IDs because the
    # Structure effect now reads from a dedicated Pattern library
    # (Edit > Edit Patterns…) with its own catalog + file tree.
    pattern_ids: set[str] = field(default_factory=set)
    user_asset_paths: set[str] = field(default_factory=set)
    user_background_paths: set[str] = field(default_factory=set)


def _walk(obj, visit: Callable) -> None:
    """Recursively walk dict/list structures, calling visit(key, value) for
    every leaf (and every container).
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            visit(k, v)
            _walk(v, visit)
    elif isinstance(obj, list):
        for item in obj:
            _walk(item, visit)


# Keys in any layer-dict / nested dict whose string value is a texture id.
_TEXTURE_ID_KEYS = {
    "texture_id",
    "outline_texture_id",
    "edge_texture_id",
    "fill_texture_id",
    "border_fill_texture_id",
    "bg_texture_id",
    "bg2_texture_id",
    "bg3_texture_id",
}
# Keys whose string value is a pattern id (Structure effect).
_PATTERN_ID_KEYS = {
    "structure_pattern_id",
    "grunge_structure_pattern_id",
}
_BRUSH_ID_KEYS = {"brush_id"}
# Image path keys for user assets (background + markers)
_IMAGE_PATH_KEYS = {"image", "image_path", "edited_image_path"}


def collect_referenced_assets(project: Project) -> ReferencedAssets:
    """Scan the project's serialized form for every texture-id, brush-id
    and user-asset path the renderer will later need.

    We serialize first and then walk the JSON tree so new fields that
    follow the ``*_texture_id`` / ``brush_id`` naming convention are
    picked up automatically without needing to touch this module.
    """
    refs = ReferencedAssets()

    # Grid config may reference a border-fill texture.
    grid = project.grid_config.serialize()
    tid = grid.get("border_fill_texture_id", "")
    if tid:
        refs.texture_ids.add(tid)

    builtin_dir = get_builtin_assets_dir() or ""

    # Serialize every layer into plain dicts and walk the tree.
    for layer in project.layer_stack:
        try:
            d = layer.serialize()
        except Exception:
            continue

        def visit(key, value):
            if not isinstance(value, str) or not value:
                return
            if key in _TEXTURE_ID_KEYS:
                refs.texture_ids.add(value)
            elif key in _PATTERN_ID_KEYS:
                refs.pattern_ids.add(value)
            elif key in _BRUSH_ID_KEYS:
                refs.brush_ids.add(value)
            elif key in _IMAGE_PATH_KEYS:
                # Only USER assets need bundling.  Built-in refs stay as
                # ``builtin:<rel>`` (resolved against the recipient's app
                # install at load-time).  Absolute paths under the user
                # assets dir get bundled.  Everything else (ad-hoc user
                # drops, random drive paths) also gets bundled by its
                # absolute path so the recipient still sees the image.
                if value.startswith(_BUILTIN_PREFIX):
                    return
                if builtin_dir and os.path.normcase(value).startswith(
                    os.path.normcase(builtin_dir)
                ):
                    return
                if key == "image":
                    refs.user_asset_paths.add(value)
                else:
                    refs.user_background_paths.add(value)

        _walk(d, visit)

    return refs


# ────────────────────────────────────────────────────────────────────────
# Export
# ────────────────────────────────────────────────────────────────────────

@dataclass
class BundleResult:
    bundle_path: str
    file_count: int
    texture_count: int
    brush_count: int
    pattern_count: int
    palette_count: int
    preset_count: int
    user_asset_count: int
    background_count: int
    total_bytes: int
    warnings: list[str] = field(default_factory=list)


def _safe_add(zf: zipfile.ZipFile, src: str, arcname: str) -> bool:
    """Add ``src`` to the zip at ``arcname`` if the file exists.  Returns
    True on success, False if the source file is missing.
    """
    if not os.path.isfile(src):
        return False
    zf.write(src, arcname)
    return True


def export_bundle(project: Project, bundle_path: str) -> BundleResult:
    """Package the project + every asset it references into a ZIP file.

    Raises on filesystem / zip errors.
    """
    if not bundle_path.lower().endswith(BUNDLE_EXTENSION):
        bundle_path += BUNDLE_EXTENSION

    result = BundleResult(
        bundle_path=bundle_path,
        file_count=0,
        texture_count=0,
        brush_count=0,
        pattern_count=0,
        palette_count=0,
        preset_count=0,
        user_asset_count=0,
        background_count=0,
        total_bytes=0,
    )

    refs = collect_referenced_assets(project)

    # Serialize the project to a temp .hexmap so we re-use the existing
    # path-relativisation logic from save_project().  Working in a temp
    # dir also lets save_project write BackgroundImageLayer edit-PNGs
    # next to the .hexmap exactly like a normal save.
    with tempfile.TemporaryDirectory(prefix="hexmap_bundle_") as tmpdir:
        project_tmp_path = os.path.join(tmpdir, "project.hexmap")
        # Remember original state so we can restore after export.
        orig_file_path = project.file_path
        orig_dirty = project.dirty
        try:
            save_project(project, project_tmp_path)
        finally:
            # save_project overwrites file_path + clears dirty — restore
            # so the user's working session is not disturbed.
            project.file_path = orig_file_path
            project.dirty = orig_dirty

        with zipfile.ZipFile(
            bundle_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as zf:
            # 1. project.hexmap + any background edit PNGs save_project wrote
            for name in sorted(os.listdir(tmpdir)):
                src = os.path.join(tmpdir, name)
                if os.path.isfile(src):
                    zf.write(src, name)
                    result.file_count += 1
                    result.total_bytes += os.path.getsize(src)

            # 2. Textures
            tex_catalog = texture_library.load_catalog()
            bundled_textures: list[dict] = []
            seen_filenames: set[str] = set()
            for tid in sorted(refs.texture_ids):
                t = tex_catalog.find_by_id(tid)
                if t is None:
                    result.warnings.append(
                        f"Texture id '{tid}' referenced but not found in catalog",
                    )
                    continue
                if t.builtin:
                    # Built-in: already present on every install, do NOT bundle.
                    continue
                src = t.file_path()
                # Use only basename inside the bundle to avoid user-dir path
                # leakage in the archive.
                arc_filename = os.path.basename(t.filename)
                if arc_filename in seen_filenames:
                    arc_filename = f"{uuid.uuid4().hex[:6]}_{arc_filename}"
                if _safe_add(zf, src, f"textures/{arc_filename}"):
                    seen_filenames.add(arc_filename)
                    bundled_textures.append({
                        "id": t.id,
                        "filename": arc_filename,
                        "display_name": t.display_name,
                        "category": t.category,
                        "game": t.game,
                    })
                    result.file_count += 1
                    result.texture_count += 1
                    result.total_bytes += os.path.getsize(src)
                else:
                    result.warnings.append(
                        f"Texture file missing: {src}",
                    )
            if bundled_textures:
                zf.writestr(
                    "textures/catalog.json",
                    json.dumps({"textures": bundled_textures}, indent=2),
                )

            # 3. Patterns (Structure effect)
            from app.io import pattern_library
            pat_catalog = pattern_library.load_catalog()
            bundled_patterns: list[dict] = []
            seen_filenames = set()
            for pid in sorted(refs.pattern_ids):
                p = pat_catalog.find_by_id(pid)
                if p is None:
                    result.warnings.append(
                        f"Pattern id '{pid}' referenced but not found in catalog",
                    )
                    continue
                if p.builtin:
                    # Built-in patterns ship with every install → skip.
                    continue
                src = p.file_path()
                arc_filename = os.path.basename(p.filename)
                if arc_filename in seen_filenames:
                    arc_filename = f"{uuid.uuid4().hex[:6]}_{arc_filename}"
                if _safe_add(zf, src, f"patterns/{arc_filename}"):
                    seen_filenames.add(arc_filename)
                    bundled_patterns.append({
                        "id": p.id,
                        "filename": arc_filename,
                        "display_name": p.display_name,
                    })
                    result.file_count += 1
                    result.pattern_count += 1
                    result.total_bytes += os.path.getsize(src)
                else:
                    result.warnings.append(f"Pattern file missing: {src}")
            if bundled_patterns:
                zf.writestr(
                    "patterns/catalog.json",
                    json.dumps({"patterns": bundled_patterns}, indent=2),
                )

            # 4. Brushes
            brush_catalog = brush_library.load_catalog()
            bundled_brushes: list[dict] = []
            seen_filenames = set()
            for bid in sorted(refs.brush_ids):
                b = brush_catalog.find_by_id(bid)
                if b is None:
                    # ``round_hard`` and similar built-in defaults may not
                    # appear in the catalog with that exact ID — ignore
                    # cleanly.
                    continue
                if b.builtin:
                    continue
                src = b.file_path()
                arc_filename = os.path.basename(b.filename)
                if arc_filename in seen_filenames:
                    arc_filename = f"{uuid.uuid4().hex[:6]}_{arc_filename}"
                if _safe_add(zf, src, f"brushes/{arc_filename}"):
                    seen_filenames.add(arc_filename)
                    bundled_brushes.append({
                        "id": b.id,
                        "filename": arc_filename,
                        "display_name": b.display_name,
                    })
                    result.file_count += 1
                    result.brush_count += 1
                    result.total_bytes += os.path.getsize(src)
                else:
                    result.warnings.append(
                        f"Brush file missing: {src}",
                    )
            if bundled_brushes:
                zf.writestr(
                    "brushes/catalog.json",
                    json.dumps({"brushes": bundled_brushes}, indent=2),
                )

            # 4. Palettes — bundle ALL user palettes (cheap, important
            #    for style continuity on the recipient's PC).
            palettes_dir = get_palettes_dir()
            if os.path.isdir(palettes_dir):
                for name in sorted(os.listdir(palettes_dir)):
                    if not name.endswith(".json"):
                        continue
                    src = os.path.join(palettes_dir, name)
                    if _safe_add(zf, src, f"palettes/{name}"):
                        result.file_count += 1
                        result.palette_count += 1
                        result.total_bytes += os.path.getsize(src)

            # 5. Presets — bundle ALL user presets of every type.
            preset_dirs = {
                "grid": get_presets_dir(),
                "hexside": get_hexside_presets_dir(),
                "border": get_border_presets_dir(),
                "path": get_path_presets_dir(),
                "text": get_text_presets_dir(),
                "draw": get_draw_presets_dir(),
            }
            for ptype, pdir in preset_dirs.items():
                if not pdir or not os.path.isdir(pdir):
                    continue
                for name in sorted(os.listdir(pdir)):
                    if not name.endswith(".json"):
                        continue
                    src = os.path.join(pdir, name)
                    if _safe_add(zf, src, f"presets/{ptype}/{name}"):
                        result.file_count += 1
                        result.preset_count += 1
                        result.total_bytes += os.path.getsize(src)

            # 6. User AssetObject images (markers, custom overlays).
            user_assets_dir = get_user_assets_dir()
            for path in sorted(refs.user_asset_paths):
                if not os.path.isfile(path):
                    result.warnings.append(f"Asset image missing: {path}")
                    continue
                # Try to preserve relative layout under user_assets/ so the
                # same tree can be rebuilt on import.
                try:
                    rel = os.path.relpath(path, user_assets_dir).replace("\\", "/")
                    if rel.startswith(".."):
                        raise ValueError("outside")
                    arcname = f"user_assets/{rel}"
                except (ValueError, OSError):
                    arcname = f"user_assets/_external/{os.path.basename(path)}"
                zf.write(path, arcname)
                result.file_count += 1
                result.user_asset_count += 1
                result.total_bytes += os.path.getsize(path)

            # 7. User BackgroundImageLayer images (not saved next to the
            #    project because save_project() only copies the EDIT PNG,
            #    not the base image).  The base image may live anywhere on
            #    the user's disk.
            for path in sorted(refs.user_background_paths):
                if not os.path.isfile(path):
                    result.warnings.append(f"Background image missing: {path}")
                    continue
                arcname = f"background/{os.path.basename(path)}"
                zf.write(path, arcname)
                result.file_count += 1
                result.background_count += 1
                result.total_bytes += os.path.getsize(path)

            # 8. Manifest (last, carries counts from above).
            manifest = {
                "format_version": BUNDLE_FORMAT_VERSION,
                "app_version": VERSION,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "summary": {
                    "textures": result.texture_count,
                    "brushes": result.brush_count,
                    "patterns": result.pattern_count,
                    "palettes": result.palette_count,
                    "presets": result.preset_count,
                    "user_assets": result.user_asset_count,
                    "backgrounds": result.background_count,
                },
                "warnings": list(result.warnings),
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    return result


# ────────────────────────────────────────────────────────────────────────
# Import
# ────────────────────────────────────────────────────────────────────────

CONFLICT_OVERWRITE = "overwrite"
CONFLICT_SKIP = "skip"
CONFLICT_RENAME = "rename"


@dataclass
class ImportResult:
    """Outcome of an import_bundle() call.

    ``project_path`` is the extracted ``project.hexmap`` on disk — the
    caller loads it via the normal ``load_project()`` flow.  The file
    lives under the user's AppData until the user saves it elsewhere.
    """

    project_path: str
    textures_installed: int = 0
    brushes_installed: int = 0
    patterns_installed: int = 0
    palettes_installed: int = 0
    presets_installed: int = 0
    user_assets_installed: int = 0
    backgrounds_installed: int = 0
    skipped: int = 0
    renamed: int = 0
    warnings: list[str] = field(default_factory=list)


def _unique_rename(dst_dir: str, filename: str) -> str:
    """Return a filename inside ``dst_dir`` that does not collide, by
    appending ``_imported``, ``_imported_2``, … before the extension.
    """
    stem, ext = os.path.splitext(filename)
    base = stem + "_imported"
    candidate = base + ext
    n = 2
    while os.path.exists(os.path.join(dst_dir, candidate)):
        candidate = f"{base}_{n}{ext}"
        n += 1
    return candidate


def _files_identical(a: str, b: str) -> bool:
    """Byte-exact comparison of two files.  Returns False on any I/O
    error or size mismatch — keeps the caller on the safe renaming
    path when identity cannot be confirmed."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ba = fa.read(65536)
                bb = fb.read(65536)
                if ba != bb:
                    return False
                if not ba:
                    return True
    except OSError:
        return False


def _place_file(
    src: str,
    dst_dir: str,
    arc_filename: str,
    conflict_mode: str,
) -> tuple[str | None, bool]:
    """Copy ``src`` into ``dst_dir`` honouring the conflict mode.

    Returns ``(final_filename, renamed)``.  ``final_filename`` is None
    when the file was skipped.

    Rename is NO-OP when the destination file already exists AND has the
    same byte content as the source — otherwise every repeated bundle
    import (or re-import of a built-in preset) would stack up copies
    like ``tactical_Railroad_imported.json``,
    ``tactical_Railroad_imported_2.json``, … forever even though
    nothing actually changed.
    """
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, arc_filename)
    renamed = False
    if os.path.exists(dst):
        # IDENTICAL-CONTENT FAST PATH (runs for every conflict mode).
        # If the incoming file byte-matches the existing one there is
        # nothing to install — treat as "already there, nothing to do"
        # regardless of overwrite / skip / rename.  This is what
        # prevents repeated bundle imports (round-trip export → import,
        # re-importing a shared bundle, …) from stacking up
        # ``*_imported.json`` duplicates of unchanged presets, palettes,
        # textures, brushes, user assets and background images.
        if _files_identical(src, dst):
            return arc_filename, False
        if conflict_mode == CONFLICT_SKIP:
            return None, False
        if conflict_mode == CONFLICT_RENAME:
            new_name = _unique_rename(dst_dir, arc_filename)
            dst = os.path.join(dst_dir, new_name)
            arc_filename = new_name
            renamed = True
        # overwrite: leave dst as-is → copy will overwrite
    try:
        shutil.copy2(src, dst)
    except OSError as e:
        raise OSError(f"Failed to copy {src} → {dst}: {e}") from e
    return arc_filename, renamed


def _merge_catalog(catalog_path: str, new_entries: list[dict], key: str) -> None:
    """Merge ``new_entries`` into the on-disk catalog JSON at
    ``catalog_path``, preserving existing entries.  Entries are keyed by
    ``id``; later entries win over earlier ones.
    """
    existing: list[dict] = []
    if os.path.isfile(catalog_path):
        try:
            with open(catalog_path, "r", encoding="utf-8") as f:
                existing = json.load(f).get(key, [])
        except (OSError, json.JSONDecodeError):
            existing = []
    merged: dict[str, dict] = {e["id"]: e for e in existing if "id" in e}
    for e in new_entries:
        if "id" in e:
            merged[e["id"]] = e
    with open(catalog_path, "w", encoding="utf-8") as f:
        json.dump({key: list(merged.values())}, f, indent=2, ensure_ascii=False)


def import_bundle(
    bundle_path: str,
    conflict_mode: str = CONFLICT_RENAME,
) -> ImportResult:
    """Extract ``bundle_path`` into the user's AppData, merging catalogs
    and copying assets.  Returns an ``ImportResult`` whose
    ``project_path`` is the extracted project JSON — call
    ``load_project()`` on it to open the map.
    """
    if conflict_mode not in (CONFLICT_OVERWRITE, CONFLICT_SKIP, CONFLICT_RENAME):
        raise ValueError(f"Unknown conflict mode: {conflict_mode}")

    # Extract the whole archive into a session-specific temp dir under
    # AppData so the project.hexmap can be loaded even after the function
    # returns (the dir is deliberately NOT auto-deleted — the caller may
    # want to save the project elsewhere later).
    sess = time.strftime("import_%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    workdir = os.path.join(get_app_data_dir(), "bundle_imports", sess)
    os.makedirs(workdir, exist_ok=True)

    try:
        with zipfile.ZipFile(bundle_path, "r") as zf:
            # Validate: refuse archives with path-traversal entries.
            for name in zf.namelist():
                norm = name.replace("\\", "/")
                if norm.startswith("/") or ".." in norm.split("/"):
                    raise ValueError(f"Unsafe bundle entry: {name}")
            zf.extractall(workdir)
    except zipfile.BadZipFile as e:
        raise ValueError(f"Not a valid bundle: {e}") from e

    project_path = os.path.join(workdir, "project.hexmap")
    if not os.path.isfile(project_path):
        raise ValueError("Bundle contains no project.hexmap")

    result = ImportResult(project_path=project_path)

    # Textures
    tex_catalog_path = os.path.join(workdir, "textures", "catalog.json")
    tex_entries: list[dict] = []
    if os.path.isfile(tex_catalog_path):
        try:
            with open(tex_catalog_path, "r", encoding="utf-8") as f:
                tex_entries = json.load(f).get("textures", [])
        except (OSError, json.JSONDecodeError):
            tex_entries = []
    if tex_entries:
        dst_dir = get_user_textures_dir()
        placed: list[dict] = []
        for entry in tex_entries:
            src = os.path.join(workdir, "textures", entry["filename"])
            if not os.path.isfile(src):
                continue
            final_name, renamed = _place_file(src, dst_dir, entry["filename"], conflict_mode)
            if final_name is None:
                result.skipped += 1
                continue
            entry_copy = dict(entry)
            entry_copy["filename"] = final_name
            placed.append(entry_copy)
            result.textures_installed += 1
            if renamed:
                result.renamed += 1
        if placed:
            _merge_catalog(
                os.path.join(dst_dir, "catalog.json"), placed, "textures",
            )
        texture_library._invalidate_cache()

    # Patterns (Structure effect)
    from app.io import pattern_library
    from app.io.user_data import get_user_patterns_dir
    pat_catalog_path = os.path.join(workdir, "patterns", "catalog.json")
    pat_entries: list[dict] = []
    if os.path.isfile(pat_catalog_path):
        try:
            with open(pat_catalog_path, "r", encoding="utf-8") as f:
                pat_entries = json.load(f).get("patterns", [])
        except (OSError, json.JSONDecodeError):
            pat_entries = []
    if pat_entries:
        dst_dir = get_user_patterns_dir()
        placed = []
        for entry in pat_entries:
            src = os.path.join(workdir, "patterns", entry["filename"])
            if not os.path.isfile(src):
                continue
            final_name, renamed = _place_file(src, dst_dir, entry["filename"], conflict_mode)
            if final_name is None:
                result.skipped += 1
                continue
            entry_copy = dict(entry)
            entry_copy["filename"] = final_name
            placed.append(entry_copy)
            result.patterns_installed += 1
            if renamed:
                result.renamed += 1
        if placed:
            _merge_catalog(
                os.path.join(dst_dir, "catalog.json"), placed, "patterns",
            )
        pattern_library._invalidate_cache()

    # Brushes
    brush_catalog_path = os.path.join(workdir, "brushes", "catalog.json")
    brush_entries: list[dict] = []
    if os.path.isfile(brush_catalog_path):
        try:
            with open(brush_catalog_path, "r", encoding="utf-8") as f:
                brush_entries = json.load(f).get("brushes", [])
        except (OSError, json.JSONDecodeError):
            brush_entries = []
    if brush_entries:
        dst_dir = get_user_brushes_dir()
        placed = []
        for entry in brush_entries:
            src = os.path.join(workdir, "brushes", entry["filename"])
            if not os.path.isfile(src):
                continue
            final_name, renamed = _place_file(src, dst_dir, entry["filename"], conflict_mode)
            if final_name is None:
                result.skipped += 1
                continue
            entry_copy = dict(entry)
            entry_copy["filename"] = final_name
            placed.append(entry_copy)
            result.brushes_installed += 1
            if renamed:
                result.renamed += 1
        if placed:
            _merge_catalog(
                os.path.join(dst_dir, "catalog.json"), placed, "brushes",
            )
        brush_library._invalidate_cache()

    # Palettes
    pal_src_dir = os.path.join(workdir, "palettes")
    if os.path.isdir(pal_src_dir):
        dst_dir = get_palettes_dir()
        for name in sorted(os.listdir(pal_src_dir)):
            if not name.endswith(".json"):
                continue
            src = os.path.join(pal_src_dir, name)
            final_name, renamed = _place_file(src, dst_dir, name, conflict_mode)
            if final_name is None:
                result.skipped += 1
                continue
            result.palettes_installed += 1
            if renamed:
                result.renamed += 1

    # Presets (grid / hexside / border / path / text / draw)
    preset_targets = {
        "grid": get_presets_dir(),
        "hexside": get_hexside_presets_dir(),
        "border": get_border_presets_dir(),
        "path": get_path_presets_dir(),
        "text": get_text_presets_dir(),
        "draw": get_draw_presets_dir(),
    }
    presets_src = os.path.join(workdir, "presets")
    if os.path.isdir(presets_src):
        for ptype, dst_dir in preset_targets.items():
            src_dir = os.path.join(presets_src, ptype)
            if not os.path.isdir(src_dir) or not dst_dir:
                continue
            for name in sorted(os.listdir(src_dir)):
                if not name.endswith(".json"):
                    continue
                src = os.path.join(src_dir, name)
                final_name, renamed = _place_file(src, dst_dir, name, conflict_mode)
                if final_name is None:
                    result.skipped += 1
                    continue
                result.presets_installed += 1
                if renamed:
                    result.renamed += 1

    # User assets — preserve relative tree under user_assets/.
    user_assets_src = os.path.join(workdir, "user_assets")
    if os.path.isdir(user_assets_src):
        user_assets_dst = get_user_assets_dir()
        for root, _dirs, files in os.walk(user_assets_src):
            for fn in files:
                src = os.path.join(root, fn)
                rel = os.path.relpath(src, user_assets_src)
                rel_dir, rel_name = os.path.split(rel)
                dst_dir = os.path.join(user_assets_dst, rel_dir) if rel_dir else user_assets_dst
                final_name, renamed = _place_file(src, dst_dir, rel_name, conflict_mode)
                if final_name is None:
                    result.skipped += 1
                    continue
                result.user_assets_installed += 1
                if renamed:
                    result.renamed += 1

    # Background base images — stored alongside the project.hexmap so
    # relative resolution in project_io.load_project just works.
    bg_src = os.path.join(workdir, "background")
    if os.path.isdir(bg_src):
        for name in sorted(os.listdir(bg_src)):
            src = os.path.join(bg_src, name)
            if os.path.isfile(src):
                # Already extracted alongside project.hexmap would be
                # ideal, but we placed it in background/ to avoid name
                # collisions with other extracted entries.  Copy it next
                # to project.hexmap so the project loader can resolve
                # the relative path.
                dst = os.path.join(workdir, name)
                if not os.path.exists(dst):
                    try:
                        shutil.copy2(src, dst)
                        result.backgrounds_installed += 1
                    except OSError as e:
                        result.warnings.append(
                            f"Could not place background '{name}': {e}",
                        )

    return result
