"""Pattern library — import, catalog and manage grayscale height-/bump-map
images used exclusively by the Structure effect (Draw / Fill-Grunge /
Hexside / Path / Freeform-Path / Shape / Sketch layers).

Kept deliberately separate from the Texture library so:
  * Structure cannot accidentally pick a colour tile (and the picker
    doesn't need to filter by scope every time).
  * Patterns don't inherit the Texture catalog's Game / Category
    taxonomy — the Structure picker shows a flat, searchable grid.

File layout:
  * Built-in patterns ship under ``assets/patterns/`` next to the
    other asset trees (read-only, loaded on every start).
  * User-imported patterns land in ``%APPDATA%/WargameMapTool/patterns/``
    with a per-user ``catalog.json`` listing them.

Rename / display-name edits for built-ins are stored in a per-user
``builtin_overrides.json`` so the shipped ``catalog.json`` stays
untouched and gets picked up correctly on updates.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import dataclass, field

from app.io.user_data import get_builtin_patterns_dir, get_user_patterns_dir

_cached_catalog: "PatternCatalog | None" = None
_catalog_version: int = 0


def get_catalog_version() -> int:
    """Return the current catalog version (bumped on every mutation)."""
    return _catalog_version


def _invalidate_cache() -> None:
    global _cached_catalog, _catalog_version
    _cached_catalog = None
    _catalog_version += 1


@dataclass
class LibraryPattern:
    """A single pattern entry in the catalog."""

    id: str
    filename: str  # stored name under the patterns dir
    display_name: str
    builtin: bool = False  # True when loaded from assets/patterns/

    def file_path(self) -> str:
        """Absolute path to the pattern image file."""
        if self.builtin:
            builtin_dir = get_builtin_patterns_dir()
            if builtin_dir:
                return os.path.join(builtin_dir, self.filename)
        return os.path.join(get_user_patterns_dir(), self.filename)

    def exists(self) -> bool:
        return os.path.isfile(self.file_path())


@dataclass
class PatternCatalog:
    """Collection of library patterns with serialization."""

    patterns: list[LibraryPattern] = field(default_factory=list)

    def serialize(self) -> dict:
        return {
            "patterns": [
                {
                    "id": p.id,
                    "filename": p.filename,
                    "display_name": p.display_name,
                }
                for p in self.patterns
            ]
        }

    @classmethod
    def deserialize(cls, data: dict) -> "PatternCatalog":
        patterns = []
        for entry in data.get("patterns", []):
            patterns.append(
                LibraryPattern(
                    id=entry["id"],
                    filename=entry["filename"],
                    display_name=entry.get(
                        "display_name", entry["filename"],
                    ),
                )
            )
        return cls(patterns=patterns)

    def find_by_id(self, pattern_id: str) -> "LibraryPattern | None":
        for p in self.patterns:
            if p.id == pattern_id:
                return p
        return None


# ---------------------------------------------------------------------------
# On-disk paths
# ---------------------------------------------------------------------------

def _catalog_path() -> str:
    return os.path.join(get_user_patterns_dir(), "catalog.json")


def _builtin_overrides_path() -> str:
    return os.path.join(get_user_patterns_dir(), "builtin_overrides.json")


def _load_builtin_overrides() -> dict:
    path = _builtin_overrides_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_builtin_overrides(overrides: dict) -> None:
    path = _builtin_overrides_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(overrides, f, indent=2, ensure_ascii=False)
    except OSError:
        pass
    _invalidate_cache()


def _update_builtin_override(pattern_id: str, **changes) -> None:
    overrides = _load_builtin_overrides()
    entry = overrides.get(pattern_id, {})
    entry.update({k: v for k, v in changes.items() if v is not None})
    overrides[pattern_id] = entry
    _save_builtin_overrides(overrides)


# ---------------------------------------------------------------------------
# Catalog load / save
# ---------------------------------------------------------------------------

def load_catalog() -> PatternCatalog:
    """Load the pattern catalog (built-in + user), caching the result.

    Built-in patterns are discovered via ``assets/patterns/catalog.json``
    OR — if no catalog file exists — by scanning the directory for any
    PNG / JPG files and synthesising entries on the fly.  The synth path
    keeps the barrier to adding a new built-in low (= just drop a PNG
    into ``assets/patterns/`` and re-run the app)."""
    global _cached_catalog
    if _cached_catalog is not None:
        return _cached_catalog

    # Load user catalog
    user_path = _catalog_path()
    if os.path.isfile(user_path):
        try:
            with open(user_path, "r", encoding="utf-8") as f:
                catalog = PatternCatalog.deserialize(json.load(f))
        except (OSError, json.JSONDecodeError):
            catalog = PatternCatalog()
    else:
        catalog = PatternCatalog()

    user_ids = {p.id for p in catalog.patterns}

    # Load built-in patterns
    builtin_dir = get_builtin_patterns_dir()
    if builtin_dir and os.path.isdir(builtin_dir):
        builtin_catalog_path = os.path.join(builtin_dir, "catalog.json")
        if os.path.isfile(builtin_catalog_path):
            try:
                with open(builtin_catalog_path, "r", encoding="utf-8") as f:
                    bc = PatternCatalog.deserialize(json.load(f))
                for p in bc.patterns:
                    if p.id in user_ids:
                        continue
                    p.builtin = True
                    catalog.patterns.append(p)
            except (OSError, json.JSONDecodeError):
                pass
        else:
            # Catalog-less bootstrap: scan the directory for image files.
            # ID is a stable hash of the filename so built-ins keep their
            # id across app runs (needed for project references).
            import hashlib
            for name in sorted(os.listdir(builtin_dir)):
                if not name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    continue
                stem, _ = os.path.splitext(name)
                h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
                pid = f"builtin_{h}"
                if pid in user_ids:
                    continue
                catalog.patterns.append(
                    LibraryPattern(
                        id=pid,
                        filename=name,
                        display_name=stem.replace("_", " ").title(),
                        builtin=True,
                    )
                )

    # Apply user-side renames for built-ins.
    overrides = _load_builtin_overrides()
    if overrides:
        for p in catalog.patterns:
            if not p.builtin:
                continue
            o = overrides.get(p.id)
            if not o:
                continue
            if o.get("display_name"):
                p.display_name = o["display_name"]

    _cached_catalog = catalog
    return catalog


def save_catalog(catalog: PatternCatalog) -> None:
    """Persist the user-side pattern catalog (built-ins are excluded)."""
    user_only = PatternCatalog(
        patterns=[p for p in catalog.patterns if not p.builtin],
    )
    path = _catalog_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(user_only.serialize(), f, indent=2, ensure_ascii=False)
    except OSError:
        pass
    _invalidate_cache()


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------

def import_pattern(
    source_path: str,
    display_name: str,
) -> LibraryPattern:
    """Copy an image file into the user patterns directory and add it to
    the catalog.  Returns the created ``LibraryPattern``."""
    catalog = load_catalog()

    pattern_id = uuid.uuid4().hex[:8]
    ext = os.path.splitext(source_path)[1].lower()
    safe = display_name or "pattern"
    for ch in r'<>:"/\|?*':
        safe = safe.replace(ch, "_")
    stored_name = f"{pattern_id}_{safe}{ext}".replace(" ", "_")

    dest_path = os.path.join(get_user_patterns_dir(), stored_name)
    try:
        shutil.copy2(source_path, dest_path)
    except OSError as exc:
        raise OSError(f"Failed to copy pattern to library: {exc}") from exc

    pattern = LibraryPattern(
        id=pattern_id,
        filename=stored_name,
        display_name=display_name,
    )
    catalog.patterns.append(pattern)
    save_catalog(catalog)
    return pattern


def rename_pattern(pattern_id: str, new_name: str) -> None:
    """Rename a pattern's display name.  Built-ins go through overrides."""
    catalog = load_catalog()
    pat = catalog.find_by_id(pattern_id)
    if not pat:
        return
    pat.display_name = new_name
    if pat.builtin:
        _update_builtin_override(pattern_id, display_name=new_name)
    else:
        save_catalog(catalog)


def delete_pattern(pattern_id: str) -> None:
    """Remove a pattern and its file.  Built-ins cannot be deleted."""
    catalog = load_catalog()
    pat = catalog.find_by_id(pattern_id)
    if not pat or pat.builtin:
        return
    path = pat.file_path()
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass
    catalog.patterns = [p for p in catalog.patterns if p.id != pattern_id]
    save_catalog(catalog)
