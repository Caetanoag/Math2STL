from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
import sympy as sp

from src.mesh_geometry import circular_rim, triangulate_profile, validate_closed_solid

BODY_BOTTOM_Z = "body_bottom_z"
UNIT_SCALE = (1.0, 1.0, 1.0)


def scaled_ranges(
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    scale: tuple[float, float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Translate mathematical intervals to millimeters using the requested scale."""
    if not all(isfinite(factor) and factor > 0 for factor in scale):
        raise ValueError("As escalas devem ser positivas e finitas.")

    x_scale, y_scale, _ = scale
    physical_x = (x_range[0] * x_scale, x_range[1] * x_scale)
    physical_y = (y_range[0] * y_scale, y_range[1] * y_scale)
    limit = float(np.finfo(np.float32).max)
    if not all(-limit <= low < high <= limit for low, high in (physical_x, physical_y)):
        raise ValueError("Os intervalos físicos devem ser crescentes e caber no STL.")

    return physical_x, physical_y


def _sample_surface(
    expr: sp.Expr,
    vars_list: list[str] | list[sp.Symbol],
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    num_points: int,
    z_scale: float,
) -> np.ndarray[tuple[int, int], np.dtype[np.float32]]:
    x_sym, y_sym = [sp.Symbol(str(v)) for v in vars_list]
    domain_x, domain_y = np.meshgrid(
        np.linspace(*x_range, num_points), np.linspace(*y_range, num_points)
    )
    evaluate = sp.lambdify((x_sym, y_sym), expr, modules=["numpy"])
    values = np.asarray(evaluate(domain_x, domain_y))

    if z_scale != 1.0:
        with np.errstate(over="ignore", invalid="ignore"):
            scaled = values * z_scale
        too_large = np.abs(scaled) > np.finfo(np.float32).max
        if np.any(np.isfinite(values) & too_large):
            raise ValueError("A escala Z gera alturas fora do formato STL.")
        values = scaled

    heights = np.broadcast_to(values, domain_x.shape).astype(np.float32)
    return cast(
        np.ndarray[tuple[int, int], np.dtype[np.float32]],
        np.nan_to_num(heights, nan=0.0, posinf=0.0, neginf=0.0),
    )


def _build_pinned_base(
    boundary: pv.PolyData,
    body_bottom_z: float,
    pin_centers: tuple[tuple[float, float], ...],
    pin_diameter: float,
    pin_height: float,
) -> list[pv.PolyData]:
    tip_z = float(np.float32(body_bottom_z - pin_height))
    if not np.isfinite(tip_z) or tip_z >= body_bottom_z:
        raise ValueError("A altura do pino deve ser positiva e representável no STL.")

    outline = boundary.copy()
    np.asarray(outline.points)[:, 2] = body_bottom_z
    rims = [
        circular_rim((x, y, body_bottom_z), pin_diameter / 2.0) for x, y in pin_centers
    ]

    # Each opening shares its rim with a pin wall. Cap only the free end of each pin.
    surfaces = [triangulate_profile(outline, rims)]
    for rim in rims:
        walls = rim.extrude((0.0, 0.0, tip_z - body_bottom_z), capping=False)
        tip = rim.copy()
        np.asarray(tip.points)[:, 2] = tip_z
        surfaces.extend((walls.triangulate(), tip.triangulate_contours()))

    return surfaces


def export_stl_pyvista(
    expr: sp.Expr,
    vars_list: list[str] | list[sp.Symbol],
    output_path: str = "modelo.stl",
    x_range: tuple[float, float] = (-10, 10),
    y_range: tuple[float, float] = (-10, 10),
    num_points: int = 200,
    base_thickness: float = 2.0,
    *,
    pin_centers: tuple[tuple[float, float], ...] = (),
    pin_diameter: float = 0.0,
    pin_height: float = 0.0,
    scale: tuple[float, float, float] = UNIT_SCALE,
) -> pv.PolyData:
    """Sample in the mathematical domain and export with pins positioned in mm."""
    if len(vars_list) != 2:
        raise ValueError(f"Esperadas 2 variáveis, recebeu {len(vars_list)}.")
    if num_points < 2:
        raise ValueError("O STL requer ao menos dois pontos por eixo.")

    physical_x, physical_y = scaled_ranges(x_range, y_range, scale)
    x_vals = np.linspace(*physical_x, num_points, dtype=np.float32)
    y_vals = np.linspace(*physical_y, num_points, dtype=np.float32)
    if np.any(x_vals[1:] <= x_vals[:-1]) or np.any(y_vals[1:] <= y_vals[:-1]):
        raise ValueError("A escala e a resolução excedem a precisão do STL.")

    x, y = np.meshgrid(x_vals, y_vals)
    z = _sample_surface(expr, vars_list, x_range, y_range, num_points, scale[2])
    z_min = float(np.min(z)) - base_thickness

    top_grid = pv.StructuredGrid(x, y, z)
    top = top_grid.extract_surface(algorithm="dataset_surface").triangulate()

    boundary = top.extract_feature_edges(
        boundary_edges=True,
        feature_edges=False,
        manifold_edges=False,
        non_manifold_edges=False,
    )
    walls = boundary.extrude((0.0, 0.0, -1.0), capping=False)
    walls.points[boundary.n_points :, 2] = z_min
    if pin_centers:
        # Use the Z coordinate already stored on the wall seam at STL precision.
        body_bottom_z = float(walls.points[boundary.n_points, 2])
        if body_bottom_z >= z.min():
            raise ValueError("A espessura da base deve ser positiva no STL.")
        underside = _build_pinned_base(
            boundary, body_bottom_z, pin_centers, pin_diameter, pin_height
        )
    else:
        bot_grid = pv.StructuredGrid(x, y, np.full_like(z, z_min))
        bottom = bot_grid.extract_surface(algorithm="dataset_surface").triangulate()
        underside = [bottom]

    solid = pv.merge([top, *underside, walls.triangulate()]).clean()
    if pin_centers:
        validate_closed_solid(solid, "O STL com encaixes")
        solid.field_data[BODY_BOTTOM_Z] = [body_bottom_z]
    solid = cast(
        pv.PolyData,
        solid.compute_normals(consistent_normals=True, auto_orient_normals=True),
    )

    solid.save(output_path)
    return solid
