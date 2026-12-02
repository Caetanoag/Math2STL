from dataclasses import dataclass
from itertools import combinations, product
from math import hypot, isfinite, pi
from typing import cast

import numpy as np
import pyvista as pv
import sympy as sp
from numpy.typing import NDArray

from src.mesh_geometry import validate_closed_solid
from src.parser import parse_equation
from src.project_settings import FittingOptions
from src.stl_exporter import BODY_BOTTOM_Z, UNIT_SCALE, VOLUME_MM3, build_pinned_base
from src.surface_domain import sample_mathematical_heights

Interval = tuple[float, float]
XY = tuple[tuple[float, float], ...]
FloatGrid = NDArray[np.float64]
MAX_PARAMETRIC_SAMPLES = 512


@dataclass(frozen=True)
class ParametricSurface:
    coordinates: tuple[str, str, str]
    u_range: Interval = (0.0, pi)
    v_range: Interval = (0.0, 2 * pi)
    samples: tuple[int, int] = (64, 96)
    periodic: tuple[bool, bool] = (False, True)
    thickness: float | None = None


@dataclass(frozen=True)
class ParametricSolid:
    mesh: pv.PolyData
    footprint: XY = ()
    pin_centers: XY = ()


def _evaluate_coordinate(
    coordinate: str, spec: ParametricSurface, scale: float
) -> FloatGrid:
    # Use the expression parser's restricted mathematical grammar.
    _, _, expression, _, _ = parse_equation(f"coordinate(u,v) = {coordinate}")
    with np.errstate(over="ignore"):
        values = (
            sample_mathematical_heights(
                expression,
                (sp.Symbol("u"), sp.Symbol("v")),
                spec.u_range,
                spec.v_range,
                spec.samples[0],
                None,
                second_points=spec.samples[1],
            )
            * scale
        )
    if not np.all(np.isfinite(values) & (np.abs(values) <= np.finfo(np.float32).max)):
        raise ValueError("A escala gera coordenadas fora do formato STL.")
    return values


def parametric_mesh(
    spec: ParametricSurface, scale: tuple[float, float, float] = UNIT_SCALE
) -> pv.PolyData:
    if not all(isfinite(value) and value > 0 for value in scale):
        raise ValueError("As escalas devem ser positivas e finitas.")
    if not all(3 <= count <= MAX_PARAMETRIC_SAMPLES for count in spec.samples):
        raise ValueError(f"Use 3 a {MAX_PARAMETRIC_SAMPLES} amostras por parâmetro.")
    if any(
        periodic and count < 4
        for periodic, count in zip(spec.periodic, spec.samples, strict=True)
    ):
        raise ValueError("Uma costura periódica requer pelo menos quatro amostras.")
    grid = np.stack(
        [
            _evaluate_coordinate(expr, spec, factor)
            for expr, factor in zip(spec.coordinates, scale, strict=True)
        ],
        axis=2,
    )
    tolerance = float(np.ptp(grid.reshape(-1, 3), axis=0).max()) * 1e-9
    if not tolerance:
        raise ValueError("A superfície paramétrica é degenerada.")
    periodic_u, periodic_v = spec.periodic
    if periodic_u and np.any(np.abs(grid[:, 0] - grid[:, -1]) > tolerance):
        raise ValueError("As extremidades de U não coincidem na costura periódica.")
    if periodic_v and np.any(np.abs(grid[0] - grid[-1]) > tolerance):
        raise ValueError("As extremidades de V não coincidem na costura periódica.")
    grid = grid[: -1 if periodic_v else None, : -1 if periodic_u else None]
    return _triangulate_grid(grid, spec.periodic, tolerance)


def _triangulate_grid(
    grid: FloatGrid, periodic: tuple[bool, bool], tolerance: float
) -> pv.PolyData:
    nv, nu = grid.shape[:2]
    periodic_u, periodic_v = periodic
    u, v = np.meshgrid(
        np.arange(nu if periodic_u else nu - 1), np.arange(nv if periodic_v else nv - 1)
    )
    a, b = v * nu + u, v * nu + (u + 1) % nu
    d, c = ((v + 1) % nv) * nu + u, ((v + 1) % nv) * nu + (u + 1) % nu
    first = np.column_stack((np.full(a.size, 3), a.ravel(), b.ravel(), c.ravel()))
    second = np.column_stack((np.full(a.size, 3), a.ravel(), c.ravel(), d.ravel()))
    points = grid.reshape(-1, 3).astype(np.float32)
    # Identify duplicate endpoint vertices and collapsed rows at poles.
    mesh = pv.PolyData(points, faces=np.concatenate((first, second)).ravel()).clean(
        tolerance=tolerance,
        absolute=True,
        polys_to_lines=False,
        lines_to_points=False,
        strips_to_polys=False,
    )
    if not mesh.n_faces:
        raise ValueError("A parametrização não produz faces de área positiva.")
    return cast(pv.PolyData, mesh)


def _projected_footprint(mesh: pv.PolyData, boundary: pv.PolyData) -> FloatGrid:
    loop = boundary.strip(max_length=boundary.n_lines + 1)
    indices = loop.lines
    if loop.n_lines != 1 or indices[1] != indices[-1]:
        raise ValueError("O espessamento requer um único contorno fechado.")
    xy = np.asarray(loop.points, dtype=np.float64)[indices[1:-1], :2]
    sample = np.asarray(mesh.points, dtype=np.float64)[mesh.regular_faces, :2]
    p, q = sample[:, 1] - sample[:, 0], sample[:, 2] - sample[:, 0]
    signed_area = p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]
    if np.any(signed_area == 0) or (signed_area.min() < 0 < signed_area.max()):
        raise ValueError(
            "O espessamento requer uma superfície sem dobras na projeção XY."
        )

    centered = xy - xy[0]
    nxt = np.roll(centered, -1, axis=0)
    if np.sum(centered[:, 0] * nxt[:, 1] - centered[:, 1] * nxt[:, 0]) < 0:
        xy = xy[::-1]
    vectors = np.roll(xy, -1, axis=0) - xy
    if _is_convex(vectors):
        return xy
    raise ValueError("O espessamento requer um contorno convexo na projeção XY.")


def _is_convex(vectors: FloatGrid) -> bool:
    lengths = np.linalg.norm(vectors, axis=1)
    if np.any(lengths <= 0):
        return False
    unit = vectors / lengths[:, None]
    following = np.roll(unit, -1, axis=0)
    turns = np.arctan2(
        unit[:, 0] * following[:, 1] - unit[:, 1] * following[:, 0],
        np.sum(unit * following, axis=1),
    )
    return bool(np.all(turns >= -1e-7) and abs(float(turns.sum()) - 2 * pi) < 1e-7)


def _pin_positions(footprint: FloatGrid, fittings: FittingOptions) -> XY:
    if (
        not all(
            isfinite(value)
            for value in (
                fittings.edge_offset,
                fittings.pin_diameter,
                fittings.diametral_clearance,
            )
        )
        or fittings.pin_diameter <= 0
        or fittings.diametral_clearance < 0
    ):
        raise ValueError("As dimensões dos encaixes devem ser finitas e válidas.")
    if fittings.edge_offset <= fittings.hole_diameter / 2:
        raise ValueError("Os furos devem ficar inteiramente dentro do modelo.")
    center = footprint.mean(axis=0)
    edges = np.roll(footprint, -1, axis=0) - footprint
    inward = np.column_stack((-edges[:, 1], edges[:, 0]))
    inward /= np.linalg.norm(inward, axis=1)[:, None]
    clearance = np.sum((center - footprint) * inward, axis=1) - fittings.edge_offset
    if np.any(clearance <= 0):
        raise ValueError("O contorno não tem área suficiente para quatro encaixes.")
    centers = []
    for sx, sy in product((-1, 1), repeat=2):
        direction = np.asarray((sx, sy), dtype=np.float64) * np.ptp(footprint, axis=0)
        toward_edge = -(inward @ direction)
        approaching = toward_edge > 0
        factor = float((clearance[approaching] / toward_edge[approaching]).min())
        x, y = center + factor * direction
        centers.append((float(x), float(y)))
    if any(
        hypot(x - a, y - b) <= fittings.hole_diameter
        for (x, y), (a, b) in combinations(centers, 2)
    ):
        raise ValueError("O contorno é pequeno demais para separar os quatro encaixes.")
    return tuple(centers)


def _thicken(
    top: pv.PolyData,
    boundary: pv.PolyData,
    thickness: float,
    fittings: FittingOptions | None,
    pin_height: float,
) -> ParametricSolid:
    if not isfinite(thickness) or thickness <= 0:
        raise ValueError("A espessura deve ser positiva e finita.")
    outline = _projected_footprint(top, boundary)
    bottom_z = float(np.float32(top.bounds.z_min - thickness))
    if not isfinite(bottom_z) or bottom_z >= top.bounds.z_min:
        raise ValueError("A espessura excede a precisão do STL.")
    walls = boundary.extrude((0, 0, -1.0), capping=False)
    walls.points[boundary.n_points :, 2] = bottom_z
    centers: XY = ()
    if fittings is None:
        bottom = top.copy()
        np.asarray(bottom.points)[:, 2] = bottom_z
        underside = [bottom]
    else:
        centers = _pin_positions(outline, fittings)
        underside = build_pinned_base(
            boundary, bottom_z, centers, fittings.pin_diameter, pin_height
        )
    mesh = cast(pv.PolyData, pv.merge([top, walls.triangulate(), *underside]).clean())
    mesh.field_data[BODY_BOTTOM_Z] = [bottom_z]
    footprint = tuple((float(x), float(y)) for x, y in outline)
    return ParametricSolid(mesh, footprint, centers)


def build_parametric(
    spec: ParametricSurface,
    scale: tuple[float, float, float] = UNIT_SCALE,
    fittings: FittingOptions | None = None,
    mdf_thickness: float = 3.0,
) -> ParametricSolid:
    top = parametric_mesh(spec, scale)
    boundary = top.extract_feature_edges(
        boundary_edges=True,
        feature_edges=False,
        manifold_edges=False,
        non_manifold_edges=False,
    )
    if boundary.n_lines:
        if spec.thickness is None:
            raise ValueError(
                "A superfície é aberta. Informe a espessura para fechá-la."
            )
        pin_height = (
            fittings.pin_height
            if fittings and fittings.pin_height is not None
            else mdf_thickness
        )
        solid = _thicken(top, boundary, spec.thickness, fittings, pin_height)
    else:
        if spec.thickness is not None or fittings is not None:
            raise ValueError(
                "Use espessura e encaixes apenas em superfícies abertas compatíveis."
            )
        solid = ParametricSolid(top)
    solid.mesh.field_data[VOLUME_MM3] = [
        validate_closed_solid(solid.mesh, "A superfície paramétrica", orient=True)
    ]
    return solid
