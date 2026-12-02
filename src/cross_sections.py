from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

import numpy as np
import pyvista as pv
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new
from numpy.typing import NDArray

from src.project_settings import ProjectSettings
from src.stl_exporter import scaled_ranges
from src.surface_sampling import sample_project_surface

PROFILE_LAYER = "SECAO_PERFIL"
CONTACT_LAYER = "SECAO_PONTOS"
Node = tuple[int, int]
Edge = tuple[Node, Node]
Vector = NDArray[np.float64]


@dataclass(frozen=True)
class SectionPlane:
    """A plane a*x + b*y + c*z = offset in mathematical coordinates."""

    a: float
    b: float
    c: float
    offset: float

    def normalized(self) -> tuple[Vector, float]:
        if not all(isfinite(value) for value in (self.a, self.b, self.c, self.offset)):
            raise ValueError("Os coeficientes do plano devem ser finitos.")
        normal = np.array((self.a, self.b, self.c), dtype=np.float64)
        maximum = float(np.abs(normal).max())
        if maximum == 0:
            raise ValueError("O vetor normal do plano deve ser diferente de zero.")
        normal /= maximum
        offset = self.offset / maximum
        if not isfinite(offset):
            raise ValueError("O deslocamento do plano excede a precisão numérica.")
        return normal, offset


@dataclass(frozen=True)
class CrossSection:
    surface: pv.PolyData
    plane: pv.PolyData | None
    paths: tuple[Vector, ...]
    contacts: Vector
    normal: Vector

    @property
    def profile_mesh(self) -> pv.PolyData:
        points = np.concatenate((*self.paths, self.contacts), axis=0)
        mesh = pv.PolyData(points, force_float=False)
        lines: list[int] = []
        start = 0
        for path in self.paths:
            lines.extend((len(path), *range(start, start + len(path))))
            start += len(path)
        mesh.lines = np.asarray(lines, dtype=np.int64)
        # Render vertices only for isolated contacts.
        mesh.verts = np.column_stack(
            (np.ones(len(self.contacts), dtype=int), np.arange(start, len(points)))
        ).ravel()
        return mesh

    def drawing(self) -> Drawing:
        drawing = new("R2010")
        drawing.units = units.MM
        drawing.layers.add(PROFILE_LAYER, color=1)
        drawing.layers.add(CONTACT_LAYER, color=2)
        horizontal, vertical = _profile_axes(self.normal)
        space = drawing.modelspace()
        for path in self.paths:
            closed = np.array_equal(path[0], path[-1])
            vertices = path[:-1] if closed else path
            space.add_lwpolyline(
                zip(vertices @ horizontal, vertices @ vertical, strict=True),
                close=closed,
                dxfattribs={"layer": PROFILE_LAYER},
            )
        for contact in self.contacts:
            space.add_point(
                (float(contact @ horizontal), float(contact @ vertical)),
                dxfattribs={"layer": CONTACT_LAYER},
            )
        return drawing


def _profile_axes(normal: Vector) -> tuple[Vector, Vector]:
    horizontal = np.cross((0.0, 0.0, 1.0), normal)
    length = float(np.linalg.norm(horizontal))
    if length:
        horizontal /= length
    else:
        horizontal = np.array((1.0, 0.0, 0.0))
    return horizontal, np.cross(normal, horizontal)


def _edge(a: Node, b: Node) -> Edge:
    return (a, b) if a < b else (b, a)


def _intersection_graph(
    faces: NDArray[np.int64], distances: Vector
) -> tuple[set[Edge], set[Node]]:
    signs = distances[faces]
    candidates = faces[(signs.min(axis=1) <= 0) & (signs.max(axis=1) >= 0)]
    edges: set[Edge] = set()
    contacts: set[Node] = set()
    flat_edges: Counter[Edge] = Counter()
    for triangle in candidates:
        nodes = _triangle_nodes(tuple(map(int, triangle)), distances)
        if len(nodes) == 3:
            a, b, c = nodes
            flat_edges.update((_edge(a, b), _edge(b, c), _edge(c, a)))
        elif len(nodes) == 2:
            edges.add(_edge(*nodes))
        elif len(nodes) == 1:
            contacts.add(nodes[0])
    edges.update(edge for edge, count in flat_edges.items() if count == 1)
    return edges, contacts


def _triangle_nodes(vertices: tuple[int, ...], distances: Vector) -> list[Node]:
    nodes: list[Node] = []
    for a, b in zip(vertices, (*vertices[1:], vertices[0]), strict=True):
        da, db = distances[a], distances[b]
        if da == 0:
            nodes.append((a, a))
        elif (da < 0 < db) or (db < 0 < da):
            nodes.append((min(a, b), max(a, b)))
    return nodes


def _join_edges(edges: set[Edge]) -> tuple[list[list[Node]], set[Node]]:
    neighbors: defaultdict[Node, set[Node]] = defaultdict(set)
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    remaining = edges.copy()
    paths: list[list[Node]] = []
    for node, adjacent in sorted(neighbors.items()):
        if len(adjacent) != 2:
            for following in sorted(adjacent):
                if _edge(node, following) in remaining:
                    paths.append(_trace_path(node, following, neighbors, remaining))
    for a, b in sorted(remaining):
        if (a, b) in remaining:
            paths.append(_trace_path(a, b, neighbors, remaining))
    return paths, set(neighbors)


def _trace_path(
    start: Node, following: Node, neighbors: dict[Node, set[Node]], remaining: set[Edge]
) -> list[Node]:
    path = [start, following]
    remaining.remove(_edge(start, following))
    while len(neighbors[path[-1]]) == 2 and path[-1] != start:
        before, at = path[-2:]
        (next_node,) = neighbors[at] - {before}
        remaining.remove(_edge(at, next_node))
        path.append(next_node)
    return path


def _node_point(node: Node, points: Vector, distances: Vector) -> Vector:
    a, b = node
    if a == b:
        return np.asarray(points[a], dtype=np.float64)
    da, db = distances[a], distances[b]
    return np.asarray(points[a] + da / (da - db) * (points[b] - points[a]))


def cross_section(settings: ProjectSettings, plane: SectionPlane) -> CrossSection:
    normal, offset = plane.normalized()
    scaled_ranges(settings.x_range, settings.y_range, settings.scale)
    x, y, z = sample_project_surface(settings)
    grid_x, grid_y = np.meshgrid(x, y)
    scale = np.array(settings.scale)
    with np.errstate(over="ignore"):
        physical_z = z * scale[2]
    if np.any(np.abs(physical_z) > np.finfo(np.float32).max):
        raise ValueError("As alturas físicas excedem a precisão do STL.")
    grid = pv.StructuredGrid(grid_x * scale[0], grid_y * scale[1], physical_z)
    surface = grid.extract_surface(algorithm="dataset_surface").triangulate()
    points = np.asarray(surface.points, dtype=np.float64)
    mathematical = points / scale
    dots = mathematical @ normal
    distances = dots - offset
    tolerance = (
        8
        * np.finfo(float).eps
        * np.maximum(np.abs(mathematical) @ np.abs(normal), abs(offset))
    )
    distances[np.abs(distances) <= tolerance] = 0
    faces = np.asarray(surface.faces.reshape(-1, 4)[:, 1:], dtype=np.int64)
    edges, contacts = _intersection_graph(faces, distances)
    paths, connected = _join_edges(edges)
    profiles = tuple(
        np.array([_node_point(node, points, distances) for node in path])
        for path in paths
    )
    isolated = np.array(
        [_node_point(node, points, distances) for node in sorted(contacts - connected)]
    ).reshape(-1, 3)
    with np.errstate(over="ignore", invalid="ignore"):
        scaled_normal = normal / scale
    maximum = float(np.abs(scaled_normal).max())
    if not isfinite(maximum) or maximum <= 0:
        raise ValueError("A escala excede a precisão necessária ao plano de corte.")
    scaled_normal /= maximum
    length = float(np.linalg.norm(scaled_normal))
    unit_normal = scaled_normal / length
    physical_offset = offset / maximum / length
    plane_mesh = _plane_mesh(surface, unit_normal, physical_offset)
    return CrossSection(surface, plane_mesh, profiles, isolated, unit_normal)


def _plane_mesh(
    surface: pv.PolyData, normal: Vector, offset: float
) -> pv.PolyData | None:
    center = np.array(surface.center)
    displacement = offset - float(center @ normal)
    diameter = surface.length
    if abs(displacement) > diameter:
        return None
    return pv.Plane(
        center=center + displacement * normal,
        direction=normal,
        i_size=diameter,
        j_size=diameter,
        i_resolution=1,
        j_resolution=1,
    )
