from typing import cast

import numpy as np
import pyvista as pv


def circular_rim(center: tuple[float, float, float], radius: float) -> pv.PolyData:
    """Match the angular sampling of the printed pins and preview holes."""
    polygon = pv.Polygon(center=center, radius=radius, n_sides=64, fill=False)
    return pv.lines_from_points(polygon.points, close=True)


def triangulate_profile(
    outline: pv.PolyData, openings: list[pv.PolyData]
) -> pv.PolyData:
    loop = outline.strip(max_length=outline.n_lines + 1)
    line = loop.lines
    if loop.n_lines != 1 or line[0] < 4 or line[1] != line[-1]:
        raise ValueError("Os encaixes requerem um único contorno externo fechado.")
    exterior = np.asarray(loop.points)[line[1:-1]]

    # VTK uses counterclockwise polygons for the exterior and clockwise for holes.
    xy = exterior[:, :2].astype(np.float64)
    xy -= xy[0].copy()
    following = np.roll(xy, -1, axis=0)
    if np.sum(xy[:, 0] * following[:, 1] - xy[:, 1] * following[:, 0]) < 0:
        exterior = exterior[::-1]

    contours = [exterior, *(np.asarray(opening.points) for opening in openings)]
    points = np.concatenate(contours)
    faces: list[int] = []
    start = 0
    for contour in contours:
        end = start + len(contour)
        faces.append(len(contour))
        faces.extend(range(start, end))
        start = end

    constraints = pv.PolyData(points, faces=faces)
    # Keep all sampled exterior and circular edges so adjacent surfaces share seams.
    profile = cast(
        pv.PolyData, constraints.delaunay_2d(edge_source=constraints, tol=0.0)
    )
    boundary = profile.extract_feature_edges(
        boundary_edges=True,
        feature_edges=False,
        manifold_edges=False,
        non_manifold_edges=False,
    )
    if boundary.n_lines != len(points):
        raise ValueError("Não foi possível preservar todos os contornos dos encaixes.")

    return profile


def validate_closed_solid(mesh: pv.PolyData, label: str) -> None:
    if not mesh.is_all_triangles or not mesh.is_manifold:
        raise ValueError(f"{label} deve ser uma malha triangular fechada e manifold.")
    areas = mesh.compute_cell_sizes(length=False, volume=False)["Area"]
    if not np.all(np.isfinite(areas) & (areas > 0)):
        raise ValueError(f"{label} contém triângulos degenerados.")
    if mesh.connectivity("largest", label_regions=False).n_cells != mesh.n_cells:
        raise ValueError(f"{label} deve formar um único sólido conectado.")
