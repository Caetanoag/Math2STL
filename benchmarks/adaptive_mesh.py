"""Compare closed STL mesh generation against an analytical height reference."""

from argparse import ArgumentParser
from collections.abc import Callable
from math import sqrt
from statistics import median
from time import perf_counter
from typing import cast

import numpy as np
import pyvista as pv
from numpy.typing import NDArray

from src.adaptive_mesh import AdaptiveOptions
from src.parser import parse_equation
from src.stl_exporter import export_stl_pyvista

FloatArray = NDArray[np.float64]
Domain = (-10.0, 10.0)
OPTIONS = AdaptiveOptions(0.05, 7)


def maximum_error(
    mesh: pv.PolyData, exact: Callable[[FloatArray, FloatArray], FloatArray]
) -> float:
    points = np.asarray(mesh.points)
    triangles = mesh.regular_faces
    top = triangles[np.all(points[triangles, 2] > mesh.bounds.z_min, axis=1)]
    flattened = points.copy()
    flattened[:, 2] = 0
    height = pv.PolyData.from_regular_faces(flattened, top)
    height.point_data["height"] = points[:, 2]
    reference = np.linspace(*Domain, 257)
    x, y = np.meshgrid(reference, reference)
    query = pv.PolyData(np.column_stack((x.ravel(), y.ravel(), np.zeros(x.size))))
    sampled = query.sample(height)
    if not np.all(sampled["vtkValidPointMask"]):
        raise ValueError("The mesh did not cover every reference point.")
    return float(np.max(np.abs(sampled["height"] - exact(x, y).ravel())))


def measure(
    equation: str,
    count: int,
    adaptive: AdaptiveOptions | None,
    repeat: int,
) -> tuple[pv.PolyData, float]:
    _, variables, expression, _, _ = parse_equation(equation)
    durations = []
    for _ in range(repeat):
        start = perf_counter()
        mesh = export_stl_pyvista(
            expression, variables, None, Domain, Domain, count, adaptive=adaptive
        )
        durations.append(perf_counter() - start)
    return mesh, median(durations)


def plane_reference(x: FloatArray, y: FloatArray) -> FloatArray:
    return x / 2 - y


def peak_reference(x: FloatArray, y: FloatArray) -> FloatArray:
    return cast(FloatArray, 5 * np.exp(-(x * x + y * y) / 4))


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive.")
    examples = (
        ("plane", "f(x,y)=x/2-y", plane_reference),
        (
            "localized peak",
            "f(x,y)=5*exp(-(x^2+y^2)/4)",
            peak_reference,
        ),
    )
    print("case,mode,triangles,median_seconds,max_height_error_mm")
    for name, equation, reference in examples:
        adaptive, elapsed = measure(equation, OPTIONS.samples, OPTIONS, args.repeat)
        budget_points = max(2, round(sqrt(adaptive.n_cells / 4 + 1)))
        print(
            f"{name},adaptive,{adaptive.n_cells},{elapsed:.6f},"
            f"{maximum_error(adaptive, reference):.6f}"
        )
        for label, count in (
            ("uniform fine", OPTIONS.samples),
            ("uniform similar budget", budget_points),
        ):
            uniform, elapsed = measure(equation, count, None, args.repeat)
            print(
                f"{name},{label},{uniform.n_cells},{elapsed:.6f},"
                f"{maximum_error(uniform, reference):.6f}"
            )


if __name__ == "__main__":
    main()
