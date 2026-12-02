from dataclasses import dataclass
from decimal import Decimal, localcontext
from math import ceil, floor, isfinite


@dataclass(frozen=True)
class AxisTick:
    fraction: float
    label: str


def _tick_label(value: Decimal) -> str:
    normalized = value.normalize()
    if -5 <= normalized.adjusted() <= 8:
        return format(normalized, "f")
    return str(normalized)


def coordinate_ticks(
    domain: tuple[float, float], interval: float
) -> tuple[AxisTick, ...]:
    """Locate mathematical multiples of the interval along the model edge."""
    low, high = domain
    if not isfinite(interval) or interval <= 0:
        raise ValueError("O intervalo de marcas deve ser positivo e finito.")
    if not all(map(isfinite, domain)) or low >= high:
        raise ValueError("O domínio do eixo deve ser crescente e finito.")

    # Decimal preserves decimal endpoints such as 0.3 with an interval of 0.1.
    # Its precision also covers ratios between the smallest and largest floats.
    with localcontext() as context:
        context.prec = 650
        start, end, step = map(lambda value: Decimal(str(value)), (low, high, interval))
        first, last = ceil(start / step), floor(end / step)
        if last - first >= 200:
            raise ValueError("Use um intervalo que produza até 200 marcas por eixo.")
        if first > last:
            return (AxisTick(0.0, _tick_label(start)),)
        return tuple(
            AxisTick(
                fraction=float((value - start) / (end - start)),
                label=_tick_label(value),
            )
            for index in range(first, last + 1)
            for value in (index * step,)
        )
