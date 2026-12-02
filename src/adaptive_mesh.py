from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from typing import NamedTuple, cast

import numpy as np
import pyvista as pv
from numpy.typing import NDArray

MAX_DEPTH = 9
Vertex = tuple[int, int]


@dataclass(frozen=True)
class AdaptiveOptions:
    error_mm: float
    max_depth: int = 7

    def __post_init__(self) -> None:
        if not isfinite(self.error_mm) or self.error_mm <= 0:
            raise ValueError("A tolerância adaptativa deve ser positiva e finita.")
        if type(self.max_depth) is not int or not 1 <= self.max_depth <= MAX_DEPTH:
            raise ValueError(f"Use profundidade adaptativa entre 1 e {MAX_DEPTH}.")

    @property
    def samples(self) -> int:
        return (1 << self.max_depth) + 1


class _Tile(NamedTuple):
    row: int
    col: int
    width: int

    def corners(self) -> tuple[Vertex, ...]:
        row, col, width = self
        return (
            (row, col),
            (row, col + width),
            (row + width, col + width),
            (row + width, col),
        )


def _leaves(
    x: NDArray[np.float64],
    y: NDArray[np.float64],
    z: NDArray[np.float64],
    error: float,
) -> list[_Tile]:
    leaves: list[_Tile] = []
    pending = [_Tile(0, 0, len(x) - 1)]
    while pending:
        tile = pending.pop()
        row, col, width = tile
        half = width // 2
        if half and not _fits_plane(x, y, z, tile, error / 2):
            pending.extend(
                _Tile(row + dy, col + dx, half)
                for dy, dx in ((0, 0), (0, half), (half, 0), (half, half))
            )
        else:
            leaves.append(tile)
    return leaves


def _fits_plane(
    x: NDArray[np.float64],
    y: NDArray[np.float64],
    z: NDArray[np.float64],
    tile: _Tile,
    bound: float,
) -> bool:
    row, col, width = tile
    end_row, end_col = row + width, col + width
    x_weight = (x[col : end_col + 1] - x[col]) / (x[end_col] - x[col])
    y_weight = (y[row : end_row + 1] - y[row]) / (y[end_row] - y[row])
    initial = z[row, col]
    plane = (
        initial
        + (z[row, end_col] - initial) * x_weight[None, :]
        + (z[end_row, col] - initial) * y_weight[:, None]
    )
    residual = z[row : end_row + 1, col : end_col + 1] - plane
    # Both the probes and any interpolated triangle stay within half the
    # budget of this plane, so their difference is at most the full budget.
    return bool(np.max(np.abs(residual)) <= bound)


def _edge_indices(
    tiles: list[_Tile],
) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    rows: defaultdict[int, set[int]] = defaultdict(set)
    columns: defaultdict[int, set[int]] = defaultdict(set)
    for tile in tiles:
        for row, col in tile.corners():
            rows[row].add(col)
            columns[col].add(row)
    return (
        {row: sorted(values) for row, values in rows.items()},
        {col: sorted(values) for col, values in columns.items()},
    )


def _between(sorted_values: list[int], low: int, high: int) -> list[int]:
    return sorted_values[
        bisect_left(sorted_values, low) : bisect_right(sorted_values, high)
    ]


def _perimeter(
    tile: _Tile, rows: dict[int, list[int]], cols: dict[int, list[int]]
) -> list[Vertex]:
    row, col, width = tile
    top, right = row + width, col + width
    return [
        *((row, c) for c in _between(rows[row], col, right)[:-1]),
        *((r, right) for r in _between(cols[right], row, top)[:-1]),
        *((top, c) for c in _between(rows[top], col, right)[:0:-1]),
        *((r, col) for r in _between(cols[col], row, top)[:0:-1]),
    ]


def adaptive_top(
    x: NDArray[np.float32],
    y: NDArray[np.float32],
    z: NDArray[np.float32],
    options: AdaptiveOptions,
) -> pv.PolyData:
    """Build a conforming XY height mesh with a sampled vertical error budget."""
    tiles = _leaves(x.astype(float), y.astype(float), z.astype(float), options.error_mm)
    rows, cols = _edge_indices(tiles)
    ids: dict[Vertex, int] = {}
    faces: list[tuple[int, int, int]] = []
    for tile in tiles:
        ring = [
            ids.setdefault(point, len(ids)) for point in _perimeter(tile, rows, cols)
        ]
        if len(ring) == 4:
            a, b, c, d = ring
            faces.extend(((a, b, c), (a, c, d)))
        else:
            row, col, width = tile
            center = ids.setdefault((row + width // 2, col + width // 2), len(ids))
            faces.extend(
                (center, a, b) for a, b in zip(ring, (*ring[1:], ring[0]), strict=True)
            )

    indices = np.asarray(tuple(ids))
    j, i = indices[:, 0], indices[:, 1]
    return cast(
        pv.PolyData,
        pv.PolyData.from_regular_faces(np.column_stack((x[i], y[j], z[j, i])), faces),
    )
