"""Commands for the shape layer."""

from __future__ import annotations

import copy

from app.commands.command import Command
from app.layers.shape_layer import ShapeLayer
from app.models.shape_object import ShapeObject


class PlaceShapeCommand(Command):
    def __init__(self, layer: ShapeLayer, obj: ShapeObject, bottom: bool = False):
        self._layer = layer
        self._obj = obj
        self._bottom = bottom

    def execute(self) -> None:
        self._layer.add_shape(self._obj, bottom=self._bottom)

    def undo(self) -> None:
        self._layer.remove_shape(self._obj)

    @property
    def description(self) -> str:
        return "Place shape"


class RemoveShapeCommand(Command):
    def __init__(self, layer: ShapeLayer, obj: ShapeObject):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.remove_shape(self._obj)

    def undo(self) -> None:
        self._layer.add_shape(self._obj)

    @property
    def description(self) -> str:
        return "Remove shape"


class EditShapeCommand(Command):
    """Generic command for editing any ShapeObject property."""

    def __init__(self, layer: ShapeLayer, obj: ShapeObject, **changes: object):
        self._layer = layer
        self._obj = obj
        self._new_values = {k: copy.deepcopy(v) for k, v in changes.items()}
        self._old_values = {k: copy.deepcopy(getattr(obj, k)) for k in changes}

    def execute(self) -> None:
        for k, v in self._new_values.items():
            setattr(self._obj, k, v)
        if "points" in self._new_values:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        for k, v in self._old_values.items():
            setattr(self._obj, k, v)
        if "points" in self._old_values:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Edit shape"


class MoveShapeCommand(Command):
    """Translate all points of a shape by a delta."""

    def __init__(
        self,
        layer: ShapeLayer,
        obj: ShapeObject,
        dx: float,
        dy: float,
    ):
        self._layer = layer
        self._obj = obj
        self._dx = dx
        self._dy = dy

    def execute(self) -> None:
        self._obj.points = [(x + self._dx, y + self._dy) for x, y in self._obj.points]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.points = [(x - self._dx, y - self._dy) for x, y in self._obj.points]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Move shape"
