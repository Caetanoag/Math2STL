from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
from vtkmodules.vtkFiltersCore import vtkPolyDataEdgeConnectivityFilter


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


def _check_closed_topology(mesh: pv.PolyData, label: str) -> None:
    defective_edges = mesh.n_open_edges
    if defective_edges:
        open_edges = mesh.extract_feature_edges(
            boundary_edges=True,
            non_manifold_edges=False,
            manifold_edges=False,
            feature_edges=False,
        ).n_lines
        non_manifold_edges = defective_edges - open_edges
        raise ValueError(
            f"{label} tem {open_edges} arestas abertas e "
            f"{non_manifold_edges} arestas não manifold."
        )

    connectivity = vtkPolyDataEdgeConnectivityFilter()
    connectivity.SetInputData(mesh)
    connectivity.SetExtractionModeToAllRegions()
    connectivity.Update()
    regions = connectivity.GetNumberOfExtractedRegions()
    if regions != 1:
        raise ValueError(f"{label} tem {regions} componentes sem arestas em comum.")


def _oriented_volume(mesh: pv.PolyData, label: str) -> float:
    faces = mesh.regular_faces
    starts = faces.ravel()
    ends = np.roll(faces, -1, axis=1).ravel()
    order = np.lexsort((np.maximum(starts, ends), np.minimum(starts, ends)))
    forward = np.less(starts, ends)[order]
    # The topology check guarantees exactly two directed entries per edge.
    if np.any(forward[::2] == forward[1::2]):
        raise ValueError(f"{label} contém faces com orientação inconsistente.")

    points = np.asarray(mesh.points, dtype=np.float64)
    first = points[faces[:, 0]]
    edges_u = points[faces[:, 1]] - first
    edges_v = points[faces[:, 2]] - first
    # Translate the origin near the mesh before summing signed tetrahedral volumes.
    normals = np.cross(edges_u, edges_v)
    volume = float(np.einsum("ij,ij->", first - points[0], normals)) / 6
    if volume < 0:
        raise ValueError(f"{label} tem faces orientadas para dentro.")
    if not isfinite(volume) or volume == 0:
        raise ValueError(f"{label} deve ter volume positivo e finito.")
    return volume


def validate_closed_solid(
    mesh: pv.PolyData, label: str, *, orient: bool = False
) -> float:
    """Return the volume of an outward shell, optionally orienting it in place."""
    if not mesh.is_all_triangles:
        raise ValueError(f"{label} deve conter apenas faces triangulares.")
    if not np.all(np.isfinite(mesh.points)):
        raise ValueError(f"{label} contém coordenadas não finitas.")
    areas = mesh.compute_cell_sizes(length=False, volume=False)["Area"]
    if not np.all(np.isfinite(areas) & (areas > 0)):
        raise ValueError(f"{label} contém triângulos degenerados.")
    _check_closed_topology(mesh, label)
    if orient:
        mesh.compute_normals(
            consistent_normals=True, auto_orient_normals=True, inplace=True
        )
    return _oriented_volume(mesh, label)
