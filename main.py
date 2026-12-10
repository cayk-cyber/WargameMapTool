"""Hex Map Editor - Entry Point."""

import os
import sys
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen

from app.io.debug_log import install as install_debug_log, write_entry as log_debug_entry
from app.main_window import MainWindow
from app.version import LOADING_SCREEN, VERSION


def main():
    install_debug_log()
    log_debug_entry(f"Startup — version {VERSION}")

    QImageReader.setAllocationLimit(512)

    app = QApplication(sys.argv)
    app.setApplicationName("Wargame Map Tool")

    app.setStyleSheet("""
        QScrollBar:vertical {
            background: #c0c0c0;
            width: 6px;
            margin: 0px;
        }
        QScrollBar::handle:vertical {
            background: #666666;
            min-height: 24px;
            border-radius: 5px;
        }
        QScrollBar::handle:vertical:hover {
            background: #888888;
        }
        QScrollBar::handle:vertical:pressed {
            background: #aaaaaa;
        }
        QScrollBar::add-line:vertical,
        QScrollBar::sub-line:vertical {
            height: 0px;
        }
        QScrollBar::add-page:vertical,
        QScrollBar::sub-page:vertical {
            background: none;
        }
        QScrollBar:horizontal {
            background: #c0c0c0;
            height: 6px;
            margin: 0px;
        }
        QScrollBar::handle:horizontal {
            background: #666666;
            min-width: 24px;
            border-radius: 5px;
        }
        QScrollBar::handle:horizontal:hover {
            background: #888888;
        }
        QScrollBar::handle:horizontal:pressed {
            background: #aaaaaa;
        }
        QScrollBar::add-line:horizontal,
        QScrollBar::sub-line:horizontal {
            width: 0px;
        }
        QScrollBar::add-page:horizontal,
        QScrollBar::sub-page:horizontal {
            background: none;
        }
    """)

    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    icon_path = os.path.join(base_path, "assets", "icon.ico")
    app.setWindowIcon(QIcon(icon_path))

    # Show splash screen BEFORE creating MainWindow so the user sees
    # immediate feedback while imports and initialisation run.
    splash = None
    if LOADING_SCREEN:
        pm = QPixmap(icon_path)
        if not pm.isNull():
            if pm.width() < 256 or pm.height() < 256:
                pm = pm.scaled(
                    256, 256,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            splash = QSplashScreen(pm)
            splash.show()
            app.processEvents()

    # Create MainWindow (heavy: imports, panels, tools, etc.)
    try:
        window = MainWindow()
    except Exception:
        tb = traceback.format_exc()
        log_debug_entry("STARTUP FAILURE", tb)
        if splash:
            splash.close()
        msg = QMessageBox()
        msg.setWindowTitle("Startup Error")
        msg.setText("Failed to start WargameMapTool.")
        msg.setDetailedText(tb)
        msg.setIcon(QMessageBox.Icon.Critical)
        msg.exec()
        sys.exit(1)

    # Keep splash visible for a minimum time after construction,
    # then show the main window.  The StartupDialog is then shown ON TOP
    # of the empty-project MainWindow so the user picks between a new
    # project, loading an existing .hexmap, or the classic 12-layer
    # test template — faster boot since none of that work is done yet.
    def _after_show():
        if splash:
            splash.close()
        _run_startup_dialog(window)

    if splash:
        QTimer.singleShot(800, lambda: (window.showMaximized(), _after_show()))
    else:
        window.showMaximized()
        _after_show()

    sys.exit(app.exec())


def _run_startup_dialog(window) -> None:
    """Show the StartupDialog and dispatch the user's choice."""
    from app.panels.startup_dialog import (
        CHOICE_NEW,
        CHOICE_OPEN,
        CHOICE_TEMPLATE,
        StartupDialog,
    )
    dlg = StartupDialog(VERSION, window)
    # Centre the dialog on the parent window (QDialog defaults to the
    # top-left corner of the screen, which looks off when the main
    # window is maximised on a secondary monitor).
    dlg.adjustSize()
    parent_geom = window.frameGeometry()
    x = parent_geom.center().x() - dlg.width() // 2
    y = parent_geom.center().y() - dlg.height() // 2
    dlg.move(max(0, x), max(0, y))
    dlg.exec()
    choice = dlg.selected_choice

    if choice == CHOICE_TEMPLATE:
        # Classic behaviour — load the 11-layer sample map.  Show the
        # standard "Please wait" marquee dialog since the Terrain fill
        # loop can take a noticeable moment on large grids.
        # Hide the central canvas during load so the user does not see
        # the empty grid flash between the dialog closing and the
        # template being applied.
        window._canvas.hide()
        loading = window._show_loading_dialog("Loading Test Template…")
        try:
            window.apply_default_template()
        finally:
            loading.close()
            window._canvas.show()
        return
    if choice == CHOICE_NEW:
        # Delegates to the New Map dialog + _apply_new_project pipeline.
        window._on_new()
        return
    if choice == CHOICE_OPEN:
        # Show the Recent Projects dialog first — picks between the
        # last 5 opened/saved .hexmap files OR falls through to the
        # standard file picker via the "Locate…" button.
        from app.panels.recent_projects_dialog import RecentProjectsDialog
        rp = RecentProjectsDialog(window)
        rp.adjustSize()
        rx = parent_geom.center().x() - rp.width() // 2
        ry = parent_geom.center().y() - rp.height() // 2
        rp.move(max(0, rx), max(0, ry))
        rp.exec()
        if rp.selected_path:
            window._open_project_by_path(rp.selected_path)
        elif rp.locate_requested:
            window._on_open()
        return
    # Dialog closed / "Close (keep empty project)" — leave the window as
    # an empty project.  User can still use File > New / Open / Project
    # Bundle > Open later.
    # Un-hide the dock panels so the empty project remains usable.
    window._show_panels_after_load()

if __name__ == "__main__":
    main()

# --- PyInstaller Build Commands ---
#
# Run from the project root directory (where main.py lives).
# Output lands in dist/WargameMapTool/  (onedir) or dist/Wargam eMapTool.exe (onefile).
#
# Option A: Unpacked folder (faster startup, recommended for distribution)
#
# One-liner (copy-paste ready — auto-bumps the patch version first):
#
#   python bump_version.py; if ($?) { pyinstaller --onedir --windowed --noconfirm --icon=assets/icon.ico --add-data "assets;assets" --hidden-import PySide6.QtPrintSupport --name WargameMapTool main.py }
#
# Option B: Single EXE (slower startup due to extraction, easier to share)
#
#   python bump_version.py; if ($?) { pyinstaller --onefile --windowed --noconfirm --icon=assets/icon.ico --add-data "assets;assets" --hidden-import PySide6.QtPrintSupport --name WargameMapTool main.py }
#
# Notes:
#   --add-data "assets;assets"  bundles the entire assets/ tree (icon, brushes,
#       palettes, textures, presets/grid|path|hexside|border|text, assets/assets/).
#       All user_data.py helpers read sys._MEIPASS + "assets/..." when frozen,
#       so no additional --add-data entries are needed.
#   --hidden-import PySide6.QtPrintSupport  prevents a runtime import error that
#       PySide6 sometimes triggers even when printing is not used directly.
#   numpy is detected automatically (used by brush_cache.py).
