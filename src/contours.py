from dataclasses import dataclass
from math import ceil, floor, hypot, isfinite, sqrt
from typing import cast

import numpy as np
from ezdxf import bbox, units
from ezdxf.document import Drawing
from ezdxf.entities.circle import Circle
from ezdxf.filemanagement import new
from ezdxf.math import BoundingBox2d
from matplotlib.figure import Figure
from numpy.typing import NDArray

from src.dxf_exporter import FITTING_CUT_LAYER, add_vector_text, model_origin_on_board
from src.project_settings import ProjectSettings
from src.stl_exporter import scaled_ranges
from src.surface_sampling import sample_project_surface

CONTOUR_LAYER = "GRAVACAO_CURVAS"
ELEVATION_LAYER = "GRAVACAO_COTAS"
Point = tuple[float, float]
Hole = tuple[float, float, float]


@dataclass(frozen=True)
class Contour:
    level: float
    vertices: tuple[Point, ...]


def _levels(low: float, high: float, interval: float) -> list[float]:
    if not isfinite(interval) or interval <= 0:
        raise ValueError("O intervalo das curvas deve ser positivo e finito.")
    if low == high:
        return []
    scaled_low, scaled_high = low / interval, high / interval
    if not all(isfinite(value) for value in (scaled_low, scaled_high)):
        raise ValueError("O intervalo das curvas é pequeno demais.")
    first, last = ceil(scaled_low), floor(scaled_high)
    if last - first >= 200:
        raise ValueError("Use um intervalo que produza até 200 níveis.")
    return [level * interval for level in range(first, last + 1)]


def surface_contours(settings: ProjectSettings, interval: float) -> list[Contour]:
    x, y, z = sample_project_surface(settings)
    levels = _levels(float(z.min()), float(z.max()), interval)
    if not levels:
        return []
    axes = Figure().add_subplot()
    paths = axes.contour(x, y, z, levels=levels)
    groups = cast(list[list[NDArray[np.float64]]], paths.allsegs)
    contours = []
    for level, segments in zip(levels, groups, strict=True):
        for segment in segments:
            if len(segment) >= 2 and np.any(segment[1:] != segment[:-1]):
                vertices = tuple((float(a), float(b)) for a, b in segment)
                contours.append(Contour(level, vertices))
    return contours


def _segment_outside_hole(
    a: Point, b: Point, hole: Hole
) -> tuple[tuple[Point, Point], ...]:
    x, y, radius = hole
    dx, dy = b[0] - a[0], b[1] - a[1]
    fx, fy = a[0] - x, a[1] - y
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        return ()
    along = -(fx * dx + fy * dy) / length_squared
    # Squared distance from the center to the infinite supporting line.
    distance_squared = (fx * dy - fy * dx) ** 2 / length_squared
    if distance_squared >= radius * radius:
        return ((a, b),)
    half_span = sqrt((radius * radius - distance_squared) / length_squared)
    start, end = max(0.0, along - half_span), min(1.0, along + half_span)
    if start >= end:
        return ((a, b),)
    pieces: list[tuple[Point, Point]] = []
    if start > 0:
        pieces.append((a, (a[0] + dx * start, a[1] + dy * start)))
    if end < 1:
        pieces.append(((a[0] + dx * end, a[1] + dy * end), b))
    return tuple(pieces)


def _without_hole(vertices: tuple[Point, ...], hole: Hole) -> list[tuple[Point, ...]]:
    paths: list[list[Point]] = []
    for start, end in zip(vertices, vertices[1:], strict=False):
        for a, b in _segment_outside_hole(start, end, hole):
            if paths and paths[-1][-1] == a:
                paths[-1].append(b)
            else:
                paths.append([a, b])
    return [tuple(path) for path in paths]


def _cut_openings(drawing: Drawing) -> list[Hole]:
    return [
        (entity.dxf.center.x, entity.dxf.center.y, entity.dxf.radius + 0.05)
        for entity in drawing.modelspace().query(
            f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]'
        )
        if isinstance(entity, Circle)
    ]


def contour_drawing(
    settings: ProjectSettings,
    interval: float,
    board: Drawing | None,
    *,
    labels: bool,
) -> Drawing:
    """Engrave a new plate, or add contours to an existing project drawing."""
    curves = surface_contours(settings, interval)
    x_range, y_range = scaled_ranges(settings.x_range, settings.y_range, settings.scale)
    width, height = x_range[1] - x_range[0], y_range[1] - y_range[0]
    drawing = board if board is not None else _new_plate(width, height)
    origin = (
        model_origin_on_board(
            settings.base_options.margin_mm, settings.base_options.footer_height_mm
        )
        if board is not None
        else (5.0, 5.0)
    )
    sx, sy, _ = settings.scale
    openings = _cut_openings(drawing)
    physical_curves: list[Contour] = []
    for curve in curves:
        vertices = tuple(
            (origin[0] + x * sx - x_range[0], origin[1] + y * sy - y_range[0])
            for x, y in curve.vertices
        )
        paths = [vertices]
        for hole in openings:
            paths = [piece for path in paths for piece in _without_hole(path, hole)]
        physical_curves.extend(Contour(curve.level, path) for path in paths)
    area = BoundingBox2d([origin, (origin[0] + width, origin[1] + height)])
    if board is not None and physical_curves:
        _check_artwork(board, area)
    _engrave(
        drawing,
        physical_curves,
        openings,
        area,
        labels=labels,
    )
    return drawing


def _check_artwork(drawing: Drawing, area: BoundingBox2d) -> None:
    space = drawing.modelspace()
    for layer in ("GRAVACAO_LOGO", "GRAVACAO_TEXTO"):
        for entity in space.query(f'*[layer=="{layer}"]'):
            extents = bbox.extents([entity])
            if extents.has_data and area.has_overlap(
                BoundingBox2d([extents.extmin, extents.extmax])
            ):
                raise ValueError(
                    "Há outra gravação na área das curvas. Use uma placa separada."
                )


def _new_plate(width: float, height: float) -> Drawing:
    drawing = new("R2010")
    drawing.units = units.MM
    drawing.layers.add("CORTE_EXTERNO", color=1)
    drawing.modelspace().add_lwpolyline(
        [(0, 0), (width + 10, 0), (width + 10, height + 10), (0, height + 10)],
        close=True,
        dxfattribs={"layer": "CORTE_EXTERNO"},
    )
    return drawing


def _engrave(
    drawing: Drawing,
    curves: list[Contour],
    openings: list[Hole],
    area: BoundingBox2d,
    *,
    labels: bool,
) -> None:
    drawing.layers.add(CONTOUR_LAYER, color=6)
    space = drawing.modelspace()
    for curve in curves:
        closed = curve.vertices[0] == curve.vertices[-1]
        space.add_lwpolyline(
            curve.vertices[:-1] if closed else curve.vertices,
            close=closed,
            dxfattribs={"layer": CONTOUR_LAYER},
        )
    if labels:
        _engrave_labels(drawing, curves, openings, area)


def _engrave_labels(
    drawing: Drawing, curves: list[Contour], openings: list[Hole], area: BoundingBox2d
) -> None:
    drawing.layers.add(ELEVATION_LAYER, color=5)
    if "TEXTO_LASER" not in drawing.styles:
        drawing.styles.add("TEXTO_LASER", font="arial.ttf")
    space = drawing.modelspace()
    labeled: set[float] = set()
    occupied: list[BoundingBox2d] = [
        BoundingBox2d([(x - r, y - r), (x + r, y + r)]) for x, y, r in openings
    ]
    ordered = sorted(
        curves,
        key=lambda curve: sum(
            hypot(b[0] - a[0], b[1] - a[1])
            for a, b in zip(curve.vertices, curve.vertices[1:], strict=False)
        ),
        reverse=True,
    )
    segments = (
        np.concatenate(
            [
                np.stack((curve.vertices[:-1], curve.vertices[1:]), axis=1)
                for curve in curves
            ]
        )
        if curves
        else np.empty((0, 2, 2))
    )
    lower, upper = segments.min(axis=1), segments.max(axis=1)
    for curve in ordered:
        if curve.level in labeled:
            continue
        middle = len(curve.vertices) // 2
        x, y = curve.vertices[middle]
        ax, ay = curve.vertices[middle - 1]
        dx, dy = x - ax, y - ay
        length = hypot(dx, dy)
        if not length:
            continue
        entities = add_vector_text(
            space,
            f"{curve.level:.8g}",
            (x - 2 * dy / length, y + 2 * dx / length),
            1.5,
            ELEVATION_LAYER,
        )
        extents = bbox.extents(entities)
        bounds = BoundingBox2d([extents.extmin, extents.extmax])
        crosses_curve = np.any(
            np.all(
                (lower <= tuple(bounds.extmax)) & (upper >= tuple(bounds.extmin)),
                axis=1,
            )
        )
        if (
            area.contains(bounds)
            and not crosses_curve
            and not any(box.has_overlap(bounds) for box in occupied)
        ):
            occupied.append(bounds)
            labeled.add(curve.level)
        else:
            for entity in entities:
                space.delete_entity(entity)
