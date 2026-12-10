"""Commands for the freeform path layer."""

from __future__ import annotations

import copy

from app.commands.command import Command
from app.layers.freeform_path_layer import FreeformPathLayer
from app.models.freeform_path_object import FreeformPathObject


class PlaceFreeformPathCommand(Command):
    def __init__(self, layer: FreeformPathLayer, obj: FreeformPathObject, bottom: bool = False):
        self._layer = layer
        self._obj = obj
        self._bottom = bottom

    def execute(self) -> None:
        self._layer.add_path(self._obj, bottom=self._bottom)

    def undo(self) -> None:
        self._layer.remove_path(self._obj)

    @property
    def description(self) -> str:
        return "Place freeform path"


class RemoveFreeformPathCommand(Command):
    def __init__(self, layer: FreeformPathLayer, obj: FreeformPathObject):
        self._layer = layer
        self._obj = obj

    def execute(self) -> None:
        self._layer.remove_path(self._obj)

    def undo(self) -> None:
        self._layer.add_path(self._obj)

    @property
    def description(self) -> str:
        return "Remove freeform path"


class EditFreeformPathCommand(Command):
    """Generic command for editing any FreeformPathObject property."""

    def __init__(self, layer: FreeformPathLayer, obj: FreeformPathObject, **changes: object):
        self._layer = layer
        self._obj = obj
        # M04: deep-copy mutable values (e.g. points list) to prevent aliasing
        self._new_values = {k: copy.deepcopy(v) for k, v in changes.items()}
        self._old_values = {k: copy.deepcopy(getattr(obj, k)) for k in changes}

    def execute(self) -> None:
        for k, v in self._new_values.items():
            setattr(self._obj, k, v)
        # Invalidate path cache whenever the points list is replaced
        if "points" in self._new_values:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        for k, v in self._old_values.items():
            setattr(self._obj, k, v)
        # Invalidate path cache when restoring a previous points list
        if "points" in self._old_values:
            self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Edit freeform path"


class MoveFreeformPointCommand(Command):
    """Move a single waypoint in a freeform path."""

    def __init__(
        self,
        layer: FreeformPathLayer,
        obj: FreeformPathObject,
        point_index: int,
        old_pos: tuple[float, float],
        new_pos: tuple[float, float],
    ):
        self._layer = layer
        self._obj = obj
        self._index = point_index
        self._old = old_pos
        self._new = new_pos

    def execute(self) -> None:
        self._obj.points[self._index] = self._new
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.points[self._index] = self._old
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Move freeform point"


class MoveFreeformPathCommand(Command):
    """Translate every point of a freeform path by a 2-D delta.  Used by
    the "drag whole path" interaction in the select mode."""

    def __init__(
        self,
        layer: FreeformPathLayer,
        obj: FreeformPathObject,
        dx: float,
        dy: float,
    ):
        self._layer = layer
        self._obj = obj
        self._dx = float(dx)
        self._dy = float(dy)

    def execute(self) -> None:
        self._obj.points = [
            (x + self._dx, y + self._dy) for (x, y) in self._obj.points
        ]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.points = [
            (x - self._dx, y - self._dy) for (x, y) in self._obj.points
        ]
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Move freeform path"


class ExtendFreeformPathCommand(Command):
    """Append / prepend new points to an existing path (used by the
    'Snap to endpoints' feature in draw mode).  The existing path's
    style is preserved; only its ``points`` list grows.
    """

    def __init__(
        self,
        layer: FreeformPathLayer,
        obj: FreeformPathObject,
        new_points: list[tuple[float, float]],
    ):
        self._layer = layer
        self._obj = obj
        self._old_points = list(obj.points)
        self._new_points = list(new_points)

    def execute(self) -> None:
        self._obj.points = list(self._new_points)
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._obj.points = list(self._old_points)
        self._obj.increment_points_version()
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Extend freeform path"


class JoinFreeformPathsCommand(Command):
    """Merge two existing paths via a bridge of ``new_points``.  The
    style of ``path_a`` is preserved on the merged result; ``path_b``
    is removed.  Supports undo (restores both original paths).
    """

    def __init__(
        self,
        layer: FreeformPathLayer,
        path_a: FreeformPathObject,
        path_b: FreeformPathObject,
        merged_points: list[tuple[float, float]],
    ):
        self._layer = layer
        self._path_a = path_a
        self._path_b = path_b
        self._old_a_points = list(path_a.points)
        self._merged_points = list(merged_points)

    def execute(self) -> None:
        self._path_a.points = list(self._merged_points)
        self._path_a.increment_points_version()
        self._layer.remove_path(self._path_b)
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._path_a.points = list(self._old_a_points)
        self._path_a.increment_points_version()
        self._layer.add_path(self._path_b)
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Join freeform paths"


class EditFreeformPathLayerEffectsCommand(Command):
    """Edit layer-level effects (shadow)."""

    def __init__(self, layer: FreeformPathLayer, **changes: object):
        self._layer = layer
        self._new_values = changes
        self._old_values = {k: getattr(layer, k) for k in changes}

    def execute(self) -> None:
        for k, v in self._new_values.items():
            setattr(self._layer, k, v)
        self._layer.mark_dirty()

    def undo(self) -> None:
        for k, v in self._old_values.items():
            setattr(self._layer, k, v)
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Edit freeform path layer effects"
