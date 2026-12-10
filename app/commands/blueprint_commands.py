"""Commands for the Blueprint layer: mark/clear hexes, add/remove/move paths
and texts, edit properties.
"""

from __future__ import annotations

import copy

from app.commands.command import Command
from app.hex.hex_math import Hex
from app.layers.blueprint_layer import BlueprintLayer
from app.models.blueprint_objects import BlueprintPath, BlueprintText


# ---------------------------------------------------------------------------
# Marked hexes
# ---------------------------------------------------------------------------

class SetMarkedHexCommand(Command):
    """Set (or overwrite) a marked hex colour."""

    def __init__(self, layer: BlueprintLayer, hex_coord: Hex, color: str):
        self._layer = layer
        self._hex = hex_coord
        self._new = color
        self._old: str | None = layer.marked_hexes.get(hex_coord)

    def execute(self) -> None:
        self._layer.marked_hexes[self._hex] = self._new
        self._layer.mark_dirty()

    def undo(self) -> None:
        if self._old is None:
            self._layer.marked_hexes.pop(self._hex, None)
        else:
            self._layer.marked_hexes[self._hex] = self._old
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Mark blueprint hex"


class ClearMarkedHexCommand(Command):
    """Remove a marked hex."""

    def __init__(self, layer: BlueprintLayer, hex_coord: Hex):
        self._layer = layer
        self._hex = hex_coord
        self._old: str | None = layer.marked_hexes.get(hex_coord)

    def execute(self) -> None:
        self._layer.marked_hexes.pop(self._hex, None)
        self._layer.mark_dirty()

    def undo(self) -> None:
        if self._old is not None:
            self._layer.marked_hexes[self._hex] = self._old
            self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Clear blueprint hex"


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

class PlaceBlueprintPathCommand(Command):
    def __init__(self, layer: BlueprintLayer, obj: BlueprintPath):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.add_path(self._obj)

    def undo(self) -> None:
        self._layer.remove_path(self._obj)

    @property
    def description(self) -> str:
        return "Place blueprint path"


class RemoveBlueprintPathCommand(Command):
    def __init__(self, layer: BlueprintLayer, obj: BlueprintPath):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.remove_path(self._obj)

    def undo(self) -> None:
        self._layer.add_path(self._obj)

    @property
    def description(self) -> str:
        return "Remove blueprint path"


class MoveBlueprintPathCommand(Command):
    def __init__(
        self, layer: BlueprintLayer, obj: BlueprintPath,
        dx: float, dy: float,
    ):
        self._layer = layer
        self._obj = obj
        self._dx = float(dx)
        self._dy = float(dy)

    def execute(self) -> None:
        self._obj.points = [(x + self._dx, y + self._dy) for (x, y) in self._obj.points]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.points = [(x - self._dx, y - self._dy) for (x, y) in self._obj.points]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Move blueprint path"


class EditBlueprintPathCommand(Command):
    """Generic property edit on a BlueprintPath."""

    def __init__(self, layer: BlueprintLayer, obj: BlueprintPath, **changes: object):
        self._layer = layer
        self._obj = obj
        self._new = {k: copy.deepcopy(v) for k, v in changes.items()}
        self._old = {k: copy.deepcopy(getattr(obj, k)) for k in changes}

    def execute(self) -> None:
        for k, v in self._new.items():
            setattr(self._obj, k, v)
        if "points" in self._new:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        for k, v in self._old.items():
            setattr(self._obj, k, v)
        if "points" in self._old:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Edit blueprint path"


# ---------------------------------------------------------------------------
# Texts
# ---------------------------------------------------------------------------

class PlaceBlueprintTextCommand(Command):
    def __init__(self, layer: BlueprintLayer, obj: BlueprintText):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.add_text(self._obj)

    def undo(self) -> None:
        self._layer.remove_text(self._obj)

    @property
    def description(self) -> str:
        return "Place blueprint text"


class RemoveBlueprintTextCommand(Command):
    def __init__(self, layer: BlueprintLayer, obj: BlueprintText):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.remove_text(self._obj)

    def undo(self) -> None:
        self._layer.add_text(self._obj)

    @property
    def description(self) -> str:
        return "Remove blueprint text"


class MoveBlueprintTextCommand(Command):
    def __init__(
        self, layer: BlueprintLayer, obj: BlueprintText,
        dx: float, dy: float,
    ):
        self._layer = layer
        self._obj = obj
        self._dx = float(dx)
        self._dy = float(dy)

    def execute(self) -> None:
        self._obj.x += self._dx
        self._obj.y += self._dy
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.x -= self._dx
        self._obj.y -= self._dy
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Move blueprint text"


class EditBlueprintTextCommand(Command):
    def __init__(self, layer: BlueprintLayer, obj: BlueprintText, **changes: object):
        self._layer = layer
        self._obj = obj
        self._new = {k: copy.deepcopy(v) for k, v in changes.items()}
        self._old = {k: copy.deepcopy(getattr(obj, k)) for k in changes}

    def execute(self) -> None:
        for k, v in self._new.items():
            setattr(self._obj, k, v)
        self._layer.mark_dirty()

    def undo(self) -> None:
        for k, v in self._old.items():
            setattr(self._obj, k, v)
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Edit blueprint text"
