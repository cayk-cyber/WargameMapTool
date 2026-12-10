"""Dialog shown after the user picks 'Load User Project' in the
StartupDialog.  Lists the 5 most recently opened/saved .hexmap files
as big buttons with thumbnail + file name, plus a 'Locate...' button
that opens the standard file picker instead."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.io.user_data import (
    get_recent_projects,
    project_thumbnail_path,
    remove_recent_project,
)


_THUMB_W = 160
_THUMB_H = 100


class RecentProjectsDialog(QDialog):
    """Show the five most recent .hexmap projects + a 'Locate' fallback.

    `selected_path` is set when the user clicks a recent-project tile.
    `locate_requested` is True when the user clicks 'Locate...' instead.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Load User Project")
        self.setModal(True)
        # Fixed dialog width so every recent-project button has the same
        # horizontal footprint regardless of filename / path length.
        # (Without this the dialog resized itself to the longest path
        # and short-named rows ended up noticeably narrower.)
        self.setMinimumWidth(820)

        self.selected_path: str | None = None
        self.locate_requested: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(10)

        title = QLabel("Recent Projects")
        tf = QFont()
        tf.setPointSize(13)
        tf.setBold(True)
        title.setFont(tf)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)

        subtitle = QLabel(
            "Pick a recent project or click 'Locate...' to browse."
        )
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #aaa;")
        root.addWidget(subtitle)

        recents = get_recent_projects()
        if not recents:
            empty = QLabel(
                "No recent projects yet.  Use 'Locate...' to open one."
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #888; font-style: italic;")
            root.addWidget(empty)
        else:
            for path in recents:
                root.addWidget(self._build_recent_button(path))

        root.addSpacing(8)

        # Locate button — same width as recent buttons so it blends in.
        locate = QPushButton("Locate another project…")
        locate.setFixedHeight(40)
        locate.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed,
        )
        lf = QFont()
        lf.setPointSize(10)
        lf.setBold(True)
        locate.setFont(lf)
        locate.setStyleSheet(
            "QPushButton { "
            "  border: 1px dashed #777;"
            "  border-radius: 6px;"
            "  background-color: #2f2f2f;"
            "  color: #e8e8e8;"
            "} "
            "QPushButton:hover { "
            "  border: 1px solid #00aaff;"
            "  background-color: #404656;"
            "}"
        )
        locate.setCursor(Qt.CursorShape.PointingHandCursor)
        locate.clicked.connect(self._on_locate_clicked)
        root.addWidget(locate)

        # Cancel row
        btn_row = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        btn_row.rejected.connect(self.reject)
        root.addWidget(btn_row)

    # -----------------------------------------------------------------

    def _build_recent_button(self, path: str) -> QWidget:
        """One big horizontal button showing thumbnail + name + path."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        btn.setIconSize(QSize(_THUMB_W, _THUMB_H))
        name = os.path.splitext(os.path.basename(path))[0]
        btn.setText(f"  {name}\n  {path}")
        icon = self._load_or_placeholder_icon(path)
        btn.setIcon(icon)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setMinimumHeight(_THUMB_H + 20)
        # Expand horizontally so every row fills the dialog width and
        # all buttons end up identically wide (plus the full path stays
        # visible; too-long paths get clipped by the button border, with
        # a tooltip for the full text).
        btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed,
        )
        btn.setToolTip(path)
        btn.setStyleSheet(
            "QToolButton { "
            "  border: 1px solid #555;"
            "  border-radius: 6px;"
            "  padding: 8px;"
            "  background-color: #3a3a3a;"
            "  color: #e8e8e8;"
            "  text-align: left;"
            "  font-size: 10pt;"
            "} "
            "QToolButton:hover { "
            "  border: 1px solid #00aaff;"
            "  background-color: #404656;"
            "}"
        )
        btn.clicked.connect(lambda _=False, p=path: self._on_pick(p))
        return btn

    def _load_or_placeholder_icon(self, project_path: str) -> QIcon:
        """Return the project's sidecar thumbnail if present, else a
        simple placeholder pixmap."""
        thumb = project_thumbnail_path(project_path)
        if os.path.isfile(thumb):
            pm = QPixmap(thumb)
            if not pm.isNull():
                scaled = pm.scaled(
                    _THUMB_W, _THUMB_H,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                return QIcon(scaled)
        # Placeholder: plain gray pixmap with a tiny hex-ish silhouette.
        pm = QPixmap(_THUMB_W, _THUMB_H)
        pm.fill(Qt.GlobalColor.darkGray)
        from PySide6.QtGui import QPainter, QPen, QPolygon
        from PySide6.QtCore import QPoint
        import math
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(Qt.GlobalColor.lightGray, 1))
        p.setBrush(Qt.GlobalColor.gray)
        cx, cy = _THUMB_W // 2, _THUMB_H // 2
        r = _THUMB_H // 3
        pts = [
            QPoint(
                int(cx + r * math.cos(math.radians(60 * i))),
                int(cy + r * math.sin(math.radians(60 * i))),
            )
            for i in range(6)
        ]
        p.drawPolygon(QPolygon(pts))
        p.end()
        return QIcon(pm)

    def _on_pick(self, path: str) -> None:
        if not os.path.isfile(path):
            # File vanished since the list was loaded — drop it and close.
            remove_recent_project(path)
            self.reject()
            return
        self.selected_path = path
        self.accept()

    def _on_locate_clicked(self) -> None:
        self.locate_requested = True
        self.accept()
