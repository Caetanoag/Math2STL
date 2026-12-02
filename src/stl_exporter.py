from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
import sympy as sp

from src.adaptive_mesh import AdaptiveOptions, adaptive_top
from src.mesh_geometry import circular_rim, triangulate_profile, validate_closed_solid
from src.surface_domain import sample_heights

BODY_BOTTOM_Z = "body_bottom_z"
VOLUME_MM3 = "volume_mm3"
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


def build_pinned_base(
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


def _validate_sampling(
    num_variables: int, num_points: int, base_thickness: float
) -> None:
    if num_variables != 2:
        raise ValueError(f"Esperadas 2 variáveis, recebeu {num_variables}.")
    if num_points < 2:
        raise ValueError("O STL requer ao menos dois pontos por eixo.")
    if not isfinite(base_thickness) or base_thickness <= 0:
        raise ValueError("A espessura da base STL deve ser positiva e finita.")


def export_stl_pyvista(
    expr: sp.Expr,
    vars_list: list[str] | list[sp.Symbol],
    output_path: str | None = "modelo.stl",
    x_range: tuple[float, float] = (-10, 10),
    y_range: tuple[float, float] = (-10, 10),
    num_points: int = 200,
    base_thickness: float = 2.0,
    *,
    pin_centers: tuple[tuple[float, float], ...] = (),
    pin_diameter: float = 0.0,
    pin_height: float = 0.0,
    scale: tuple[float, float, float] = UNIT_SCALE,
    height_limits: tuple[float, float] | None = None,
    adaptive: AdaptiveOptions | None = None,
) -> pv.PolyData:
    """Build the solid in mm, saving it only when a path is supplied."""
    _validate_sampling(len(vars_list), num_points, base_thickness)

    physical_x, physical_y = scaled_ranges(x_range, y_range, scale)
    count = adaptive.samples if adaptive is not None else num_points
    x_vals = np.linspace(*physical_x, count, dtype=np.float32)
    y_vals = np.linspace(*physical_y, count, dtype=np.float32)
    if np.any(x_vals[1:] <= x_vals[:-1]) or np.any(y_vals[1:] <= y_vals[:-1]):
        raise ValueError("A escala e a resolução excedem a precisão do STL.")

    x_sym, y_sym = (sp.Symbol(str(variable)) for variable in vars_list)
    z = sample_heights(
        expr, (x_sym, y_sym), x_range, y_range, count, scale[2], height_limits
    )
    top_min = float(z.min())
    bottom_z = top_min - base_thickness
    if bottom_z < -float(np.finfo(np.float32).max) or np.float32(bottom_z) >= top_min:
        raise ValueError("A espessura da base STL excede a precisão do modelo.")

    if adaptive is None:
        x, y = np.meshgrid(x_vals, y_vals)
        top_grid = pv.StructuredGrid(x, y, z)
        top = top_grid.extract_surface(algorithm="dataset_surface").triangulate()
    else:
        top = adaptive_top(x_vals, y_vals, z, adaptive)

    solid = _close_surface(top, bottom_z, pin_centers, pin_diameter, pin_height)
    if output_path is not None:
        solid.save(output_path)
    return solid


def _close_surface(
    top: pv.PolyData,
    bottom_z: float,
    pin_centers: tuple[tuple[float, float], ...],
    pin_diameter: float,
    pin_height: float,
) -> pv.PolyData:
    boundary = top.extract_feature_edges(
        boundary_edges=True,
        feature_edges=False,
        manifold_edges=False,
        non_manifold_edges=False,
    )
    walls = boundary.extrude((0.0, 0.0, -1.0), capping=False)
    walls.points[boundary.n_points :, 2] = bottom_z
    if pin_centers:
        # Use the Z coordinate already stored on the wall seam at STL precision.
        body_bottom_z = float(walls.points[boundary.n_points, 2])
        underside = build_pinned_base(
            boundary, body_bottom_z, pin_centers, pin_diameter, pin_height
        )
    else:
        bottom = top.copy()
        np.asarray(bottom.points)[:, 2] = bottom_z
        underside = [bottom]

    solid = cast(pv.PolyData, pv.merge([top, *underside, walls.triangulate()]).clean())
    volume = validate_closed_solid(solid, "O STL", orient=True)
    solid.field_data[VOLUME_MM3] = [volume]
    if pin_centers:
        solid.field_data[BODY_BOTTOM_Z] = [body_bottom_z]

    return solid
