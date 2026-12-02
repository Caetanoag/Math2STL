from collections.abc import Callable
from dataclasses import dataclass
from functools import reduce
from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
import sympy as sp
from numpy.typing import NDArray
from sympy.utilities.lambdify import implemented_function

from src.mesh_geometry import validate_closed_solid
from src.parametric import XY, Interval, pin_positions, projected_footprint
from src.parser import parse_equation
from src.project_settings import FittingOptions
from src.stl_exporter import BODY_BOTTOM_Z, UNIT_SCALE, VOLUME_MM3, build_pinned_base
from src.surface_domain import pole_factors

MAX_GRID = 160
VALUES = "implicit_values"
FloatArray = NDArray[np.float64]
Evaluator = Callable[[FloatArray, FloatArray, float], object]
_AXIS_NAMES = ("X", "Y", "Z")
_UNSUPPORTED_JUMPS = (sp.floor, sp.ceiling, sp.sign, sp.Heaviside, sp.Mod, sp.Piecewise)
_TRIG_POLES = {sp.tan: sp.cos, sp.sec: sp.cos, sp.cot: sp.sin, sp.csc: sp.sin}
_MINIMUM = implemented_function("implicit_minimum", lambda *xs: reduce(np.minimum, xs))
_MAXIMUM = implemented_function("implicit_maximum", lambda *xs: reduce(np.maximum, xs))


@dataclass(frozen=True)
class ImplicitSurface:
    expression: str
    x_range: Interval = (-20.0, 20.0)
    y_range: Interval = (-20.0, 20.0)
    z_range: Interval = (-20.0, 20.0)
    samples: tuple[int, int, int] = (64, 64, 64)


@dataclass(frozen=True)
class ImplicitSolid:
    mesh: pv.PolyData
    footprint: XY = ()
    pin_centers: XY = ()


def _grid_axes(
    spec: ImplicitSurface, scale: tuple[float, float, float]
) -> list[FloatArray]:
    if not all(isfinite(value) and value > 0 for value in scale):
        raise ValueError("As escalas devem ser positivas e finitas.")
    if not all(3 <= count <= MAX_GRID for count in spec.samples):
        raise ValueError(f"Use 3 a {MAX_GRID} amostras por eixo.")
    axes = []
    domains = (spec.x_range, spec.y_range, spec.z_range)
    for label, (low, high), count, factor in zip(
        _AXIS_NAMES, domains, spec.samples, scale, strict=True
    ):
        if not low < high or not isfinite(high - low):
            raise ValueError(f"O domínio {label} deve ser crescente e finito.")
        if max(abs(low * factor), abs(high * factor)) > np.finfo(np.float32).max:
            raise ValueError(f"O domínio físico {label} excede a precisão do STL.")
        mathematical = np.linspace(low, high, count)
        if np.any(np.diff((mathematical * factor).astype(np.float32)) <= 0):
            raise ValueError(
                f"A escala e a resolução excedem a precisão do eixo {label}."
            )
        axes.append(mathematical)
    return axes


def _math_evaluators(text: str) -> tuple[Evaluator, tuple[Evaluator, ...]]:
    parts = text.split("=")
    if len(parts) == 2:
        left, right = parts
        text = f"({left.strip()})-({right.strip()})"
    elif len(parts) != 1:
        raise ValueError("Informe uma expressão ou uma equação implícita.")
    _, _, expression, _, _ = parse_equation(f"field(x,y,z) = {text}")
    if expression.has(*_UNSUPPORTED_JUMPS):
        raise ValueError("A superfície implícita exige uma expressão contínua.")
    poles = {
        factor
        for term in sp.preorder_traversal(expression)
        if term.is_Pow and term.exp.is_negative
        for factor in pole_factors(term.base)
    }
    poles.update(
        _TRIG_POLES[term.func](term.args[0])
        for term in sp.preorder_traversal(expression)
        if term.func in _TRIG_POLES
    )
    symbols = sp.symbols("x y z")

    def compile_expression(expr: sp.Expr) -> Evaluator:
        converted = expr.replace(sp.Min, _MINIMUM).replace(sp.Max, _MAXIMUM)
        return cast(Evaluator, sp.lambdify(symbols, converted, modules=["numpy"]))

    return compile_expression(expression), tuple(
        compile_expression(pole) for pole in poles
    )


def _slice(evaluate: Evaluator, x: FloatArray, y: FloatArray, z: float) -> FloatArray:
    try:
        data = np.asarray(evaluate(x, y, z))
        if np.iscomplexobj(data) and np.any(data.imag != 0):
            raise ValueError("valor não real")
        values = np.broadcast_to(
            data.real.astype(np.float64, copy=False), (y.size, x.size)
        )
        if not np.all(np.isfinite(values)):
            raise ValueError("valor indefinido ou infinito")
    except (
        ArithmeticError,
        TypeError,
        ValueError,
        NameError,
        NotImplementedError,
    ) as error:
        raise ValueError(f"Campo implícito inválido em z={z:.8g}: {error}.") from error
    return values


def _check_pole_slice(
    pole: FloatArray, previous: NDArray[np.bool_] | None, depth: float
) -> NDArray[np.bool_]:
    negative = pole < 0
    if (
        np.any(pole == 0)
        or np.any(negative[:, 1:] != negative[:, :-1])
        or np.any(negative[1:] != negative[:-1])
        or (previous is not None and np.any(previous != negative))
    ):
        raise ValueError(
            f"O domínio implícito cruza uma descontinuidade perto de z={depth:.8g}."
        )
    return negative


def _sample_field(spec: ImplicitSurface, axes: list[FloatArray]) -> FloatArray:
    evaluate, poles = _math_evaluators(spec.expression)
    x, y, z = axes
    values = np.empty((z.size, y.size, x.size), dtype=np.float64)
    previous: list[NDArray[np.bool_] | None] = [None] * len(poles)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        for index, depth in enumerate(z):
            values[index] = _slice(evaluate, x[None, :], y[:, None], float(depth))
            for number, pole in enumerate(poles):
                plane = _slice(pole, x[None, :], y[:, None], float(depth))
                previous[number] = _check_pole_slice(
                    plane, previous[number], float(depth)
                )
    return values


def _verify_field(values: FloatArray) -> None:
    if not values.min() < 0 < values.max():
        raise ValueError("Nenhuma superfície de nível zero com volume foi encontrada.")
    faces = (
        values[0],
        values[-1],
        values[:, 0],
        values[:, -1],
        values[:, :, 0],
        values[:, :, -1],
    )
    sign = values[0, 0, 0] > 0
    if not all(np.all((face > 0) if sign else (face < 0)) for face in faces):
        raise ValueError("A superfície toca o limite de amostragem. Amplie o domínio.")


def _isosurface(
    spec: ImplicitSurface, scale: tuple[float, float, float]
) -> pv.PolyData:
    axes = _grid_axes(spec, scale)
    values = _sample_field(spec, axes)
    _verify_field(values)
    origin = tuple(
        float(axis[0]) * factor for axis, factor in zip(axes, scale, strict=True)
    )
    step = tuple(
        float(axis[1] - axis[0]) * factor
        for axis, factor in zip(axes, scale, strict=True)
    )
    grid = pv.ImageData(dimensions=spec.samples, spacing=step, origin=origin)
    grid.point_data[VALUES] = values.ravel()
    mesh = grid.contour([0.0], scalars=VALUES, method="flying_edges")
    cleaned = mesh.clean(polys_to_lines=False, lines_to_points=False)
    return cast(pv.PolyData, cleaned)


def _bottom(
    mesh: pv.PolyData, fittings: FittingOptions | None, height: float
) -> ImplicitSolid:
    points = np.asarray(mesh.points).copy()
    z_min = mesh.bounds.z_min
    faces = mesh.regular_faces
    tolerance = (mesh.bounds.z_max - z_min) * 1e-6
    at_bottom = (points[:, 2] - z_min) <= tolerance
    flat = np.all(at_bottom[faces], axis=1)
    if not np.any(flat):
        raise ValueError(
            "A base MDF requer uma região inferior plana com área positiva."
        )
    points[at_bottom, 2] = z_min
    bottom = pv.PolyData.from_regular_faces(points, faces[flat]).clean()
    boundary = bottom.extract_feature_edges(
        boundary_edges=True,
        feature_edges=False,
        manifold_edges=False,
        non_manifold_edges=False,
    )
    outline = projected_footprint(bottom, boundary)
    if np.any(
        np.ptp(outline, axis=0)
        < 0.25
        * np.array(
            (
                mesh.bounds.x_max - mesh.bounds.x_min,
                mesh.bounds.y_max - mesh.bounds.y_min,
            )
        )
    ):
        raise ValueError("A região plana de apoio é pequena para a base MDF.")
    footprint = tuple((float(x), float(y)) for x, y in outline)
    if fittings is None:
        return ImplicitSolid(mesh, footprint)

    centers = pin_positions(outline, fittings)
    pinned = build_pinned_base(boundary, z_min, centers, fittings.pin_diameter, height)
    sides = pv.PolyData.from_regular_faces(points, faces[~flat])
    solid = cast(pv.PolyData, pv.merge([sides, *pinned]).clean())
    solid.field_data[BODY_BOTTOM_Z] = [z_min]
    return ImplicitSolid(solid, footprint, centers)


def build_implicit(
    spec: ImplicitSurface,
    scale: tuple[float, float, float] = UNIT_SCALE,
    *,
    with_base: bool = False,
    fittings: FittingOptions | None = None,
    mdf_thickness: float = 3.0,
) -> ImplicitSolid:
    mesh = _isosurface(spec, scale)
    volume = validate_closed_solid(mesh, "A superfície implícita", orient=True)
    solid = ImplicitSolid(mesh)
    if with_base or fittings is not None:
        height = (
            fittings.pin_height
            if fittings and fittings.pin_height is not None
            else mdf_thickness
        )
        solid = _bottom(mesh, fittings, height)
        if fittings is not None:
            volume = validate_closed_solid(
                solid.mesh, "A superfície com encaixes", orient=True
            )
    solid.mesh.field_data[VOLUME_MM3] = [volume]
    return solid
