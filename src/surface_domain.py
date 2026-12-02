from dataclasses import dataclass
from math import isfinite
from typing import NoReturn

import numpy as np
import sympy as sp
from numpy.typing import NDArray

_TRIG_DENOMINATORS = {sp.tan: sp.cos, sp.sec: sp.cos, sp.cot: sp.sin, sp.csc: sp.sin}
_JUMP_FUNCTIONS = {sp.floor, sp.ceiling, sp.sign, sp.Heaviside, sp.Mod}
_RESTRICTED_FUNCTIONS = {sp.log, sp.asin, sp.acos, sp.acosh, sp.atanh}


@dataclass(frozen=True)
class _DomainGrid:
    symbols: tuple[sp.Symbol, sp.Symbol]
    x: NDArray[np.float64]
    y: NDArray[np.float64]

    def evaluate(self, expression: sp.Expr) -> NDArray[np.generic]:
        try:
            function = sp.lambdify(self.symbols, expression, modules=["numpy"])
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                values = np.asarray(function(self.x[None, :], self.y[:, None]))
            return np.broadcast_to(values, (self.y.size, self.x.size))
        except ZeroDivisionError as error:
            raise ValueError("A expressão contém uma divisão por zero.") from error
        except (
            TypeError,
            ValueError,
            OverflowError,
            NameError,
            NotImplementedError,
        ) as error:
            raise ValueError(
                f"Não foi possível avaliar {expression}: {error}"
            ) from error

    def fail_at(self, problem: str, mask: NDArray[np.bool_]) -> NoReturn:
        row, column = divmod(int(mask.argmax()), mask.shape[1])
        x_symbol, y_symbol = self.symbols
        coordinates = f"{x_symbol}={self.x[column]:.8g}, {y_symbol}={self.y[row]:.8g}"
        raise ValueError(f"{problem} em {coordinates}.")

    def real_heights(self, expression: sp.Expr) -> NDArray[np.float64]:
        values = self.evaluate(expression)
        if np.iscomplexobj(values):
            non_real = np.imag(values) != 0
            if np.any(non_real):
                self.fail_at("A expressão tem valor não real", non_real)
            values = np.real(values)
        try:
            heights = values.astype(np.float64, copy=False)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                "A expressão deve produzir alturas numéricas reais."
            ) from error

        undefined = np.isnan(heights)
        if np.any(undefined):
            self.fail_at("Expressão indefinida ou fora do domínio real", undefined)
        infinite = np.isinf(heights)
        if np.any(infinite):
            self.fail_at("A expressão tem valor infinito", infinite)
        return heights


def _pole_factors(expression: sp.Expr) -> tuple[sp.Expr, ...]:
    if expression.is_Mul:
        return tuple(
            factor for term in expression.args for factor in _pole_factors(term)
        )
    if (expression.is_Pow and expression.exp.is_nonzero) or expression.func is sp.Abs:
        return _pole_factors(expression.args[0])
    return (expression,)


def _check_pole(grid: _DomainGrid, factor: sp.Expr, tolerance: float = 0.0) -> None:
    evaluated = grid.evaluate(factor)
    if np.iscomplexobj(evaluated):
        return
    values = evaluated.astype(np.float64, copy=False)
    zero = np.abs(values) <= tolerance
    message = f"Descontinuidade onde {factor} é zero"
    if np.any(zero):
        grid.fail_at(message, zero)
    negative = values < 0
    crossings = negative[:, :-1] != negative[:, 1:]
    if np.any(crossings):
        grid.fail_at(f"{message} entre amostras, perto do ponto", crossings)
    crossings = negative[:-1, :] != negative[1:, :]
    if np.any(crossings):
        grid.fail_at(f"{message} entre amostras, perto do ponto", crossings)


def _check_jumps(grid: _DomainGrid, term: sp.Expr, marker: sp.Expr) -> int:
    regions = grid.evaluate(marker)
    changed = regions != regions.flat[0]
    if np.any(changed):
        grid.fail_at(f"O domínio cruza uma descontinuidade de {term}", changed)
    return int(regions.flat[0])


def _check_discontinuities(grid: _DomainGrid, expression: sp.Expr) -> None:
    nodes = sp.preorder_traversal(expression)
    for term in nodes:
        if term.func is sp.Piecewise:
            marker = sp.Piecewise(*((i, cond) for i, (_, cond) in enumerate(term.args)))
            branch = _check_jumps(grid, term, marker)
            nodes.skip()
            _check_discontinuities(grid, term.args[branch][0])
        elif term.func in _JUMP_FUNCTIONS:
            marker = (
                sp.floor(term.args[0] / term.args[1]) if term.func is sp.Mod else term
            )
            _check_jumps(grid, term, marker)
        elif term.func in _TRIG_DENOMINATORS:
            denominator = _TRIG_DENOMINATORS[term.func](term.args[0])
            tolerance = 8 * float(np.finfo(np.float64).eps)
            _check_pole(grid, denominator, tolerance=tolerance)
        elif term.is_Pow and term.exp.is_negative:
            for factor in _pole_factors(term.base):
                _check_pole(grid, factor)
        elif term.func in _RESTRICTED_FUNCTIONS or (
            term.is_Pow and not term.exp.is_integer
        ):
            grid.real_heights(term)


def sample_mathematical_heights(
    expression: sp.Expr,
    symbols: tuple[sp.Symbol, sp.Symbol],
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    num_points: int,
    height_limits: tuple[float, float] | None,
    *,
    second_points: int | None = None,
) -> NDArray[np.float64]:
    if not all(low < high and isfinite(high - low) for low, high in (x_range, y_range)):
        raise ValueError("Use domínios matemáticos com extensão positiva e finita.")
    if height_limits is not None:
        low, high = height_limits
        if not isfinite(low) or not isfinite(high) or low >= high:
            raise ValueError("Os limites de altura devem ser crescentes e finitos.")

    # Check the mesh nodes and cell midpoints without expanding both coordinate arrays.
    probes = 2 * num_points - 1
    domain_x = np.linspace(*x_range, probes, dtype=np.float64)
    y_probes = probes if second_points is None else 2 * second_points - 1
    domain_y = np.linspace(*y_range, y_probes, dtype=np.float64)
    grid = _DomainGrid(symbols, domain_x, domain_y)
    values = grid.real_heights(expression)
    _check_discontinuities(grid, expression)

    heights = values[::2, ::2]
    if height_limits is not None:
        heights = np.clip(heights, *height_limits)
    return heights


def sample_heights(
    expression: sp.Expr,
    symbols: tuple[sp.Symbol, sp.Symbol],
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    num_points: int,
    z_scale: float,
    height_limits: tuple[float, float] | None,
) -> NDArray[np.float32]:
    with np.errstate(over="ignore"):
        heights = (
            sample_mathematical_heights(
                expression, symbols, x_range, y_range, num_points, height_limits
            )
            * z_scale
        )
    if np.any(np.abs(heights) > np.finfo(np.float32).max):
        raise ValueError("A escala Z gera alturas fora do formato STL.")
    return heights.astype(np.float32)
