"""User data directory management (AppData on Windows)."""

from __future__ import annotations

import json
import os
import sys

_APP_NAME = "WargameMapTool"


def get_app_data_dir() -> str:
    """Return the app data directory, creating it if needed.

    Windows: %APPDATA%/WargameMapTool/
    """
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = os.path.join(appdata, _APP_NAME)
    else:
        base = os.path.join(os.path.expanduser("~"), f".{_APP_NAME}")
    os.makedirs(base, exist_ok=True)
    return base


def get_presets_dir() -> str:
    """Return the presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_user_assets_dir() -> str:
    """Return the user assets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "assets")
    os.makedirs(path, exist_ok=True)
    return path


def get_palettes_dir() -> str:
    """Return the color palettes directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "palettes")
    os.makedirs(path, exist_ok=True)
    return path


def get_user_textures_dir() -> str:
    """Return the user textures directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "textures")
    os.makedirs(path, exist_ok=True)
    return path


def get_text_presets_dir() -> str:
    """Return the text presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "text_presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_hexside_presets_dir() -> str:
    """Return the hexside presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "hexside_presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_border_presets_dir() -> str:
    """Return the border presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "border_presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_path_presets_dir() -> str:
    """Return the path presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "path_presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_draw_presets_dir() -> str:
    """Return the draw presets directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "draw_presets")
    os.makedirs(path, exist_ok=True)
    return path


def get_builtin_textures_dir() -> str | None:
    """Return path to built-in textures directory, or None if not found."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "textures")
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None


def get_user_patterns_dir() -> str:
    """Return the user patterns directory, creating it if needed.

    Patterns are the grayscale height-/bump-maps consumed by the
    Structure effect (Draw / Fill-Grunge / Hexside / Path / Freeform /
    Shape / Sketch).  Kept separate from textures so users can't
    accidentally pick a colour tile for Structure (or the other way)."""
    path = os.path.join(get_app_data_dir(), "patterns")
    os.makedirs(path, exist_ok=True)
    return path


def get_builtin_patterns_dir() -> str | None:
    """Return path to built-in patterns directory, or None if not found."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "patterns")
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None


def get_builtin_assets_dir() -> str | None:
    """Return path to built-in assets directory, or None if not found."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "assets")
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None


def get_user_brushes_dir() -> str:
    """Return the user brushes directory, creating it if needed."""
    path = os.path.join(get_app_data_dir(), "brushes")
    os.makedirs(path, exist_ok=True)
    return path


def get_builtin_brushes_dir() -> str | None:
    """Return path to built-in brushes directory, or None if not found."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "brushes")
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None


def get_builtin_palettes_dir() -> str | None:
    """Return path to built-in palettes directory, or None if not found."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "palettes")
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None


def _app_settings_path() -> str:
    return os.path.join(get_app_data_dir(), "app_settings.json")


def load_app_settings() -> dict:
    """Load persistent application settings from AppData."""
    path = _app_settings_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_app_settings(settings: dict) -> None:
    """Persist application settings to AppData."""
    path = _app_settings_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Warning: Failed to save app settings: {e}")


# --- Recent Projects list -----------------------------------------
# Tracked in app_settings under the key "recent_projects" as a list of
# absolute filesystem paths, newest first, max 5 entries.  Dead entries
# (file no longer exists) are pruned on every read.
_RECENT_MAX = 5


def get_recent_projects() -> list[str]:
    """Return the list of recently opened/saved project paths, newest
    first.  Dead entries (file no longer on disk) are pruned."""
    settings = load_app_settings()
    paths = list(settings.get("recent_projects") or [])
    alive = [p for p in paths if isinstance(p, str) and os.path.isfile(p)]
    if alive != paths:
        settings["recent_projects"] = alive
        save_app_settings(settings)
    return alive[:_RECENT_MAX]


def add_recent_project(path: str) -> None:
    """Prepend ``path`` to the recent-projects list (removing any
    existing entry for the same path first).  Trimmed to the 5 newest."""
    if not path:
        return
    abs_path = os.path.abspath(path)
    settings = load_app_settings()
    paths = list(settings.get("recent_projects") or [])
    # Remove any existing case-insensitive match (Windows paths).
    paths = [
        p for p in paths
        if isinstance(p, str)
        and os.path.abspath(p).lower() != abs_path.lower()
    ]
    paths.insert(0, abs_path)
    settings["recent_projects"] = paths[:_RECENT_MAX]
    save_app_settings(settings)


def remove_recent_project(path: str) -> None:
    """Remove ``path`` from the recent-projects list (e.g. after the
    file was explicitly deleted or the user clicked "forget this
    entry")."""
    if not path:
        return
    abs_path = os.path.abspath(path).lower()
    settings = load_app_settings()
    paths = list(settings.get("recent_projects") or [])
    new = [
        p for p in paths
        if isinstance(p, str)
        and os.path.abspath(p).lower() != abs_path
    ]
    if new != paths:
        settings["recent_projects"] = new
        save_app_settings(settings)


def project_thumbnail_path(project_path: str) -> str:
    """Return the conventional thumbnail path for a given .hexmap
    project (sits next to the file as ``{name}.thumbnail.png``)."""
    return project_path + ".thumbnail.png"


def get_builtin_presets_dir(preset_type: str) -> str | None:
    """Return built-in presets dir for a type ('grid','path','hexside','text',
    'border','draw').

    Returns None if the directory does not exist.
    """
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        app_io_dir = os.path.dirname(os.path.abspath(__file__))  # app/io/
        base = os.path.dirname(os.path.dirname(app_io_dir))  # project root
    builtin_dir = os.path.join(base, "assets", "presets", preset_type)
    if os.path.isdir(builtin_dir):
        return builtin_dir
    return None
