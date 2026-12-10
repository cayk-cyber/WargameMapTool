"""Dialog for editing per-asset probability weights in the Randomize pool.

One slider per selected asset controls how often it is picked relative to
the others.  Weights are stored as integers in the UI (1..100) but applied
as floats; absolute magnitude doesn't matter — only the ratio between
assets determines pick probability (``asset_tool._weighted_random_pick``
normalises by sum).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.io.asset_library import LibraryAsset


class AssetAbundanceDialog(QDialog):
    """Modal dialog with one weight slider per asset in the Randomize pool.

    Pass the list of LibraryAssets currently in the pool plus a
    ``{file_path: current_weight}`` dict.  Accept → ``weights()`` returns
    the edited ``{file_path: weight}`` dict (ints 1..100 as floats)."""

    _SLIDER_MIN = 1
    _SLIDER_MAX = 100
    _THUMB_PX = 48

    def __init__(
        self,
        pool_assets: list[LibraryAsset],
        current: dict[str, float],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Asset Abundance")
        self.setMinimumWidth(460)
        self.setMinimumHeight(320)

        self._pool_assets = pool_assets
        # Store slider widgets so weights() can read them back.
        self._sliders: dict[str, QSlider] = {}
        self._spins: dict[str, QSpinBox] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        hdr = QLabel(
            "Adjust each asset's relative weight in the random pool.\n"
            "Higher value = picked more often.  Only the RATIO matters — "
            "an asset at 100 is picked 10× as often as one at 10."
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        rows_container = QWidget()
        rows_layout = QVBoxLayout(rows_container)
        rows_layout.setContentsMargins(4, 4, 4, 4)
        rows_layout.setSpacing(6)

        for la in pool_assets:
            row = QHBoxLayout()
            row.setSpacing(8)

            # Thumbnail
            thumb_lbl = QLabel()
            thumb_lbl.setFixedSize(self._THUMB_PX, self._THUMB_PX)
            thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb_lbl.setStyleSheet(
                "background-color: #2a2a2a; border: 1px solid #444;"
            )
            try:
                pm = QPixmap(la.file_path())
                if not pm.isNull():
                    pm = pm.scaled(
                        self._THUMB_PX - 4, self._THUMB_PX - 4,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    thumb_lbl.setPixmap(pm)
            except Exception:
                pass
            row.addWidget(thumb_lbl)

            # Name
            name_lbl = QLabel(la.display_name)
            name_lbl.setMinimumWidth(110)
            name_lbl.setMaximumWidth(180)
            name_lbl.setWordWrap(True)
            row.addWidget(name_lbl)

            # Slider
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(self._SLIDER_MIN, self._SLIDER_MAX)
            init = max(
                self._SLIDER_MIN,
                min(self._SLIDER_MAX, int(round(current.get(la.file_path(), 1.0) * 10))
                    if current.get(la.file_path(), 1.0) < 10 else int(current.get(la.file_path(), 10))),
            )
            # The above is a kludge to map legacy float weights (often 1.0) into
            # the integer slider range.  Treat weights <10 as "× 10 to use them
            # as slider units" so a default 1.0 shows up as 10 on the slider.
            slider.setValue(init)
            slider.setToolTip(f"Weight for '{la.display_name}' in the random pool")
            row.addWidget(slider, stretch=1)

            spin = QSpinBox()
            spin.setRange(self._SLIDER_MIN, self._SLIDER_MAX)
            spin.setValue(init)
            spin.setFixedWidth(60)
            row.addWidget(spin)

            # Two-way sync.
            slider.valueChanged.connect(
                lambda v, s=spin: (s.blockSignals(True), s.setValue(v), s.blockSignals(False))
            )
            spin.valueChanged.connect(
                lambda v, s=slider: (s.blockSignals(True), s.setValue(v), s.blockSignals(False))
            )

            self._sliders[la.file_path()] = slider
            self._spins[la.file_path()] = spin

            rows_layout.addLayout(row)

        rows_layout.addStretch(1)
        scroll.setWidget(rows_container)
        root.addWidget(scroll, stretch=1)

        # Equalise + buttons.
        util_row = QHBoxLayout()
        equal_btn = QPushButton("Equalise")
        equal_btn.setToolTip("Reset every asset to the same (equal) weight")
        equal_btn.clicked.connect(self._on_equalise)
        util_row.addWidget(equal_btn)
        util_row.addStretch(1)
        root.addLayout(util_row)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _on_equalise(self) -> None:
        mid = (self._SLIDER_MIN + self._SLIDER_MAX) // 2
        for sl in self._sliders.values():
            sl.setValue(mid)

    def weights(self) -> dict[str, float]:
        """Return ``{file_path: weight}`` after Accept."""
        return {p: float(sl.value()) for p, sl in self._sliders.items()}
