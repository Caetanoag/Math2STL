from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import product
from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
import sympy as sp
from numpy.typing import NDArray
from sympy.polys.polyerrors import PolynomialError, UnsolvableFactorError

from src.parser import parse_equation
from src.project_settings import ProjectSettings
from src.stl_exporter import scaled_ranges
from src.surface_sampling import sample_project_surface

ExprPair = tuple[sp.Expr, sp.Expr]
FloatPair = tuple[float, float]
FloatArray = NDArray[np.float64]
_Numeric = Callable[[float, float], object]


@dataclass(frozen=True)
class CriticalPoint:
    coordinates: ExprPair
    height: sp.Expr
    classification: str
    exact: bool


@dataclass(frozen=True)
class TangentPlane:
    point: ExprPair
    height: sp.Expr
    slopes: ExprPair
    equation: sp.Expr


@dataclass(frozen=True)
class SurfaceAnalysis:
    variables: ExprPair
    gradient: ExprPair
    points: tuple[CriticalPoint, ...]
    method: str
    tangent: TangentPlane | None

    def report(self) -> str:
        lines = [
            f"∂f/∂{self.variables[0]} = {self.gradient[0]}",
            f"∂f/∂{self.variables[1]} = {self.gradient[1]}",
            f"∇f = ({self.gradient[0]}, {self.gradient[1]})",
            f"Pontos críticos no interior: {self.method}",
        ]
        for point in self.points[:20]:
            label = "exato" if point.exact else "aproximado"
            lines.append(f"{point.coordinates}: {point.classification} ({label})")
        if len(self.points) > 20:
            lines.append(f"Total de pontos encontrados: {len(self.points)}")
        if self.tangent is not None:
            lines.append(f"Plano tangente: z = {self.tangent.equation}")
        return "\n".join(lines)


def analyze_surface(
    settings: ProjectSettings, tangent_at: FloatPair | None = None
) -> SurfaceAnalysis:
    _, names, expression, _, _ = parse_equation(settings.equation)
    if len(names) != 2:
        raise ValueError("A análise requer uma função de duas variáveis.")
    scaled_ranges(settings.x_range, settings.y_range, settings.scale)
    x, y = (sp.Symbol(name, real=True) for name in names)
    expression = expression.xreplace({sp.Symbol(names[0]): x, sp.Symbol(names[1]): y})
    symbols = (x, y)
    gradient = (sp.diff(expression, x), sp.diff(expression, y))
    hessian = sp.hessian(expression, symbols)
    roots, method = _critical_roots(gradient, hessian, symbols, settings)
    candidates = tuple(
        point
        for root in roots
        if (point := _critical_point(root, expression, hessian, symbols, settings))
        is not None
    )
    tangent = (
        _tangent(expression, gradient, symbols, tangent_at, settings)
        if tangent_at is not None
        else None
    )
    return SurfaceAnalysis(symbols, gradient, candidates, method, tangent)


def _critical_roots(
    gradient: ExprPair, hessian: sp.Matrix, symbols: ExprPair, settings: ProjectSettings
) -> tuple[list[ExprPair], str]:
    if any(not item.free_symbols and item.is_zero is False for item in gradient):
        return [], "nenhum (verificação simbólica)"
    if any(item.is_zero is True for item in gradient):
        return [], "inconclusivo para conjuntos não isolados"
    if _small_exact_polynomials(gradient, symbols):
        try:
            roots = sp.solve_poly_system(gradient, *symbols, strict=True)
        except (NotImplementedError, PolynomialError, UnsolvableFactorError):
            pass
        else:
            return list(roots or []), "solução simbólica"
    roots = _numerical_roots(gradient, hessian, symbols, settings)
    method = "busca numérica aproximada" if roots else "busca numérica inconclusiva"
    return roots, method


def _small_exact_polynomials(gradient: ExprPair, symbols: ExprPair) -> bool:
    return all(
        not item.has(sp.Float)
        and sp.count_ops(item) <= 96
        and item.is_polynomial(*symbols)
        and sp.Poly(item, *symbols).total_degree() <= 3
        for item in gradient
    )


def _numeric_array(function: _Numeric, position: FloatArray) -> FloatArray:
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        result = np.asarray(function(float(position[0]), float(position[1])))
    if np.iscomplexobj(result) or not np.all(np.isfinite(result)):
        raise ValueError("Derivada não real ou indefinida.")
    return result.astype(np.float64, copy=False)


def _newton(
    seed: FloatPair,
    gradient: _Numeric,
    hessian: _Numeric,
    low: FloatArray,
    high: FloatArray,
) -> FloatArray | None:
    point = np.array(seed, dtype=np.float64)
    reference = max(float(np.abs(_numeric_array(gradient, point)).max()), 1e-150)
    for _ in range(30):
        residual = _numeric_array(gradient, point)
        if np.abs(residual).max() <= reference * 1e-10:
            return point
        correction = np.linalg.solve(_numeric_array(hessian, point), residual)
        point = point - correction
        if not np.all(np.isfinite(point) & (point > low) & (point < high)):
            return None
    return None


def _numerical_roots(
    gradient: ExprPair, hessian: sp.Matrix, symbols: ExprPair, settings: ProjectSettings
) -> list[ExprPair]:
    roots: list[FloatArray] = []
    try:
        evaluate = cast(_Numeric, sp.lambdify(symbols, gradient, modules="numpy"))
        matrix = cast(_Numeric, sp.lambdify(symbols, hessian, modules="numpy"))
    except (TypeError, ValueError, NotImplementedError, SyntaxError):
        return []
    low = np.array((settings.x_range[0], settings.y_range[0]))
    high = np.array((settings.x_range[1], settings.y_range[1]))
    seeds = product(
        np.linspace(low[0], high[0], 9)[1:-1], np.linspace(low[1], high[1], 9)[1:-1]
    )
    for x, y in seeds:
        try:
            root = _newton((float(x), float(y)), evaluate, matrix, low, high)
        except (
            ArithmeticError,
            NameError,
            TypeError,
            ValueError,
            np.linalg.LinAlgError,
        ):
            continue
        if root is not None and not any(
            np.all(np.abs(old - root) <= 1e-6 * (high - low)) for old in roots
        ):
            roots.append(root)
    return [(sp.Float(float(root[0])), sp.Float(float(root[1]))) for root in roots]


def _real(value: sp.Expr) -> float:
    try:
        numeric = complex(value.evalf())
    except (ArithmeticError, TypeError, ValueError) as error:
        raise ValueError("O valor deve ser real e finito.") from error
    if numeric.imag != 0 or not isfinite(numeric.real):
        raise ValueError("O valor deve ser real e finito.")
    return numeric.real


def _critical_point(
    root: ExprPair,
    expression: sp.Expr,
    hessian: sp.Matrix,
    symbols: ExprPair,
    settings: ProjectSettings,
) -> CriticalPoint | None:
    substitutions = dict(zip(symbols, root, strict=True))
    try:
        x, y = map(_real, root)
        if not settings.x_range[0] < x < settings.x_range[1] or not (
            settings.y_range[0] < y < settings.y_range[1]
        ):
            return None
        if _nonsmooth_at(expression, substitutions):
            return None
        height = expression.subs(substitutions)
        _real(height)
    except ValueError:
        return None
    exact = not any(coordinate.has(sp.Float) for coordinate in root)
    classification = _classify(hessian.subs(substitutions), exact=exact)
    return CriticalPoint(root, height, classification, exact)


def _classify_exact(matrix: sp.Matrix) -> str:
    determinant, xx = matrix.det(), matrix[0, 0]
    if determinant.is_negative:
        return "sela"
    if determinant.is_positive and xx.is_positive:
        return "mínimo local"
    if determinant.is_positive and xx.is_negative:
        return "máximo local"
    return "classificação inconclusiva"


def _classify(matrix: sp.Matrix, *, exact: bool) -> str:
    if exact:
        return _classify_exact(matrix)
    try:
        values = np.linalg.eigvalsh(np.array(matrix.evalf().tolist(), dtype=float))
    except (TypeError, ValueError, np.linalg.LinAlgError):
        return "classificação inconclusiva"
    tolerance = float(np.abs(values).max()) * 1e-6
    if values[0] < -tolerance < tolerance < values[1]:
        return "sela"
    if values[0] > tolerance:
        return "mínimo local"
    if values[1] < -tolerance:
        return "máximo local"
    return "classificação inconclusiva"


def _nonsmooth_at(expression: sp.Expr, substitutions: dict[sp.Expr, sp.Expr]) -> bool:
    if expression.has(
        sp.Piecewise, sp.Mod, sp.floor, sp.ceiling, sp.Heaviside, sp.sign
    ):
        return True
    for term in expression.atoms(sp.Abs):
        if term.args[0].subs(substitutions).is_zero:
            return True
    for term in expression.atoms(sp.Min, sp.Max):
        values = [arg.subs(substitutions) for arg in term.args]
        if len(set(values)) != len(values):
            return True
    return False


def _tangent(
    expression: sp.Expr,
    gradient: ExprPair,
    symbols: ExprPair,
    point: FloatPair,
    settings: ProjectSettings,
) -> TangentPlane:
    if not all(
        low <= coordinate <= high
        for coordinate, (low, high) in zip(
            point, (settings.x_range, settings.y_range), strict=True
        )
    ):
        raise ValueError("O ponto de tangência deve estar dentro dos domínios X e Y.")
    x0, y0 = (sp.Rational(str(value)) for value in point)
    substitutions = dict(zip(symbols, (x0, y0), strict=True))
    if _nonsmooth_at(expression, substitutions):
        raise ValueError("O plano tangente não é definido neste ponto.")
    height = expression.subs(substitutions)
    dx, dy = (term.subs(substitutions) for term in gradient)
    for value in (height, dx, dy):
        _real(value)
    x, y = symbols
    return TangentPlane(
        (x0, y0), height, (dx, dy), height + dx * (x - x0) + dy * (y - y0)
    )


def analysis_meshes(
    settings: ProjectSettings, analysis: SurfaceAnalysis
) -> tuple[pv.PolyData, pv.PolyData | None, pv.PolyData]:
    x, y, z = sample_project_surface(replace(settings, height_limits=None))
    xx, yy = np.meshgrid(x, y)
    scale = np.asarray(settings.scale)
    surface = pv.StructuredGrid(xx * scale[0], yy * scale[1], z * scale[2])
    points = [
        (_real(point.coordinates[0]), _real(point.coordinates[1]), _real(point.height))
        for point in analysis.points
    ]
    plane = None
    if analysis.tangent is not None:
        tangent = analysis.tangent
        tx, ty = map(_real, tangent.point)
        tz = _real(tangent.height)
        points.append((tx, ty, tz))
        plane = _tangent_mesh(tangent, (tx, ty, tz), x, y, scale)
    markers = pv.PolyData(np.asarray(points).reshape(-1, 3) * scale)
    return surface.extract_surface(algorithm="dataset_surface"), plane, markers


def _tangent_mesh(
    tangent: TangentPlane,
    point: tuple[float, float, float],
    x: FloatArray,
    y: FloatArray,
    scale: FloatArray,
) -> pv.PolyData:
    tx, ty, tz = point
    dx, dy = map(_real, tangent.slopes)
    rx, ry = float(np.ptp(x)) / 6, float(np.ptp(y)) / 6
    corners = np.array([(-rx, -ry), (rx, -ry), (rx, ry), (-rx, ry)])
    z = tz + corners @ np.array((dx, dy))
    physical = np.column_stack((corners + (tx, ty), z)) * scale
    return pv.PolyData(physical, faces=[4, 0, 1, 2, 3])
