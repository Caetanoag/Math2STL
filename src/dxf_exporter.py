from itertools import combinations
from math import isfinite
from typing import cast

import numpy as np
import pyvista as pv
from ezdxf import bbox, units
from ezdxf import path as ezdxf_path
from ezdxf.addons import text2path
from ezdxf.disassemble import recursive_decompose
from ezdxf.document import Drawing
from ezdxf.entities import Hatch
from ezdxf.entities.circle import Circle
from ezdxf.entities.dxfentity import DXFEntity
from ezdxf.entities.dxfgfx import DXFGraphic
from ezdxf.entities.insert import Insert
from ezdxf.entities.text import Text
from ezdxf.enums import TextEntityAlignment
from ezdxf.filemanagement import new as ezdxf_new
from ezdxf.filemanagement import readfile as ezdxf_readfile
from ezdxf.layouts.layout import Modelspace
from ezdxf.lldxf.const import DXFError
from ezdxf.math import BoundingBox2d, Matrix44
from numpy.typing import NDArray

from src.axis_engraving import AxisTick
from src.base_layout import BoardOutline, engraving_bounds
from src.equation_engraving import fit_equation_paths
from src.mesh_geometry import circular_rim, triangulate_profile, validate_closed_solid

DEFAULT_MDF_THICKNESS = 3.0
FITTING_CUT_LAYER = "CORTE_ENCAIXES"
AXIS_ENGRAVING_LAYER = "GRAVACAO_EIXOS"
TEXT_LAYER = "GRAVACAO_TEXTO"
LOGO_LAYER = "GRAVACAO_LOGO"


def model_origin_on_board(
    margin_mm: float, footer_height_mm: float
) -> tuple[float, float]:
    return margin_mm, margin_mm + footer_height_mm


def export_mdf_base_dxf(
    equation_text: str,
    output_path: str | None = "base_mdf.dxf",
    model_size_mm: tuple[float, float] = (100.0, 100.0),
    margin_mm: float = 12.0,
    footer_height_mm: float = 34.0,
    corner_radius_mm: float = 4.0,
    ranges_text: str | None = None,
    logo_dxf_path: str | None = None,
    logo_scale: float | None = None,
    draw_model_guide: bool = True,
    *,
    hole_centers: tuple[tuple[float, float], ...] = (),
    hole_diameter: float = 0.0,
    axis_ticks: tuple[tuple[AxisTick, ...], tuple[AxisTick, ...]] | None = None,
    equation_center_mm: tuple[float, float] | None = None,
    logo_center_mm: tuple[float, float] | None = None,
    draw_equation: bool = True,
    guide_outline: tuple[tuple[float, float], ...] = (),
) -> Drawing:
    """Build the DXF, saving it if a path is supplied. Holes use model-local mm."""
    if not all(isfinite(size) and size > 0 for size in model_size_mm):
        raise ValueError("O tamanho do modelo deve ser positivo e finito.")
    if not all(
        isfinite(value) and value >= 0 for value in (margin_mm, footer_height_mm)
    ):
        raise ValueError(
            "A margem e a altura do rodapé devem ser finitas e não negativas."
        )

    model_w, model_h = model_size_mm
    outline = BoardOutline(
        model_w + 2 * margin_mm,
        model_h + 2 * margin_mm + footer_height_mm,
        corner_radius_mm,
    )
    origin = model_origin_on_board(margin_mm, footer_height_mm)
    openings = _board_openings(
        outline, origin, model_size_mm, hole_centers, hole_diameter
    )

    doc = ezdxf_new(dxfversion="R2010", setup=True)
    doc.units = units.MM
    msp = doc.modelspace()
    _add_board_cuts(
        msp,
        outline,
        origin,
        model_size_mm,
        openings,
        hole_diameter,
        draw_guide=draw_model_guide,
        guide_outline=guide_outline,
    )
    groups = _add_footer_engraving(
        msp,
        (outline.width, model_w, origin[1]),
        margin_mm,
        equation_text=equation_text if draw_equation else None,
        ranges_text=ranges_text,
        logo_dxf_path=logo_dxf_path,
        logo_scale=logo_scale,
        equation_center_mm=equation_center_mm,
        logo_center_mm=logo_center_mm,
    )
    if axis_ticks is not None:
        doc.layers.add(AXIS_ENGRAVING_LAYER, color=4)
        _add_axis_engraving(msp, origin, model_size_mm, axis_ticks)

    _validate_engraving(msp, outline, openings, hole_diameter / 2, groups)
    if output_path is not None:
        doc.saveas(output_path)
    return doc


def _board_openings(
    outline: BoardOutline,
    origin: tuple[float, float],
    model_size: tuple[float, float],
    centers: tuple[tuple[float, float], ...],
    diameter: float,
) -> tuple[tuple[float, float], ...]:
    x, y = origin
    width, height = model_size
    if not outline.contains(BoundingBox2d([(x, y), (x + width, y + height)])):
        raise ValueError("O raio de canto corta a área de apoio do modelo.")
    if not centers:
        return ()
    if not isfinite(diameter) or diameter <= 0:
        raise ValueError("O diâmetro dos furos deve ser positivo e finito.")
    radius = diameter / 2
    for cx, cy in centers:
        if not radius < cx < width - radius or not radius < cy < height - radius:
            raise ValueError("Os furos devem ficar inteiramente dentro do modelo.")
    return tuple((x + cx, y + cy) for cx, cy in centers)


def _add_board_cuts(
    msp: Modelspace,
    outline: BoardOutline,
    origin: tuple[float, float],
    model_size: tuple[float, float],
    openings: tuple[tuple[float, float], ...],
    hole_diameter: float,
    *,
    draw_guide: bool,
    guide_outline: tuple[tuple[float, float], ...],
) -> None:
    doc = msp.doc
    doc.layers.add("CORTE_EXTERNO", color=1)
    _add_rounded_rect(
        msp, 0.0, 0.0, outline.width, outline.height, outline.radius, "CORTE_EXTERNO"
    )
    if draw_guide:
        doc.layers.add("GUIA_POSICAO", color=8)
        if guide_outline:
            msp.add_lwpolyline(
                [(origin[0] + x, origin[1] + y) for x, y in guide_outline],
                close=True,
                dxfattribs={"layer": "GUIA_POSICAO"},
            )
        else:
            _add_rounded_rect(msp, *origin, *model_size, 0, "GUIA_POSICAO")
    if openings:
        doc.layers.add(FITTING_CUT_LAYER, color=1)
        for center in openings:
            msp.add_circle(
                center,
                radius=hole_diameter / 2,
                dxfattribs={"layer": FITTING_CUT_LAYER},
            )


def _add_footer_engraving(
    msp: Modelspace,
    dimensions: tuple[float, float, float],
    margin: float,
    *,
    equation_text: str | None,
    ranges_text: str | None,
    logo_dxf_path: str | None,
    logo_scale: float | None,
    equation_center_mm: tuple[float, float] | None,
    logo_center_mm: tuple[float, float] | None,
) -> dict[str, BoundingBox2d]:
    total_width, model_width, model_y = dimensions
    has_logo = logo_dxf_path is not None
    has_ranges = bool(ranges_text)
    footer = model_y - margin
    if footer <= 0 and (
        has_ranges
        or (equation_text and equation_center_mm is None)
        or (has_logo and logo_center_mm is None)
    ):
        raise ValueError("Informe uma altura positiva para as gravações do rodapé.")

    doc = msp.doc
    doc.layers.add(TEXT_LAYER, color=5)
    doc.styles.add("TEXTO_LASER", font="arial.ttf")
    eq_y, ranges_y, logo_y, max_logo_h = _compute_footer_layout(
        margin, footer, has_logo, has_ranges
    )
    center_x, text_width = total_width / 2, total_width * 0.85
    groups: dict[str, BoundingBox2d] = {}
    if ranges_text:
        font_height = min(3.2, text_width / max(len(ranges_text) * 0.65, 1.0))
        entities = add_vector_text(
            msp, ranges_text, (center_x, ranges_y), font_height, TEXT_LAYER
        )
        groups["Os intervalos"] = _bounds_2d(entities)
    if logo_dxf_path is not None:
        doc.layers.add(LOGO_LAYER, color=3)
        logo = _insert_dxf_logo(
            doc,
            logo_dxf_path,
            logo_center_mm or (center_x, logo_y),
            (model_width * 0.80, max_logo_h or 10.0),
            logo_scale,
        )
        groups["A logo"] = _bounds_2d([logo])
    if equation_text is not None:
        groups["A equação"] = _add_equation_engraving(
            msp,
            equation_text,
            equation_center_mm or (center_x, eq_y),
            text_width,
            None if equation_center_mm is not None else (margin, model_y),
            list(groups.values()),
        )
    return groups


def _bounds_2d(entities: list[DXFGraphic]) -> BoundingBox2d:
    extents = bbox.extents(entities)
    return (
        BoundingBox2d([extents.extmin, extents.extmax])
        if extents.has_data
        else BoundingBox2d()
    )


def _validate_engraving(
    msp: Modelspace,
    outline: BoardOutline,
    openings: tuple[tuple[float, float], ...],
    hole_radius: float,
    groups: dict[str, BoundingBox2d],
) -> None:
    for label, bounds in groups.items():
        engraving_bounds(label, bounds, outline, openings, hole_radius)
    for (label, bounds), (other, other_bounds) in combinations(groups.items(), 2):
        if bounds.has_overlap(other_bounds):
            raise ValueError(f"{label} e {other.lower()} se sobrepõem.")

    for entity in msp.query(f'*[layer=="{AXIS_ENGRAVING_LAYER}"]'):
        axis = _bounds_2d([cast(DXFGraphic, entity)])
        engraving_bounds("A gravação dos eixos", axis, outline, openings, hole_radius)
        if any(axis.has_overlap(bounds) for bounds in groups.values()):
            raise ValueError("As gravações da base se sobrepõem aos eixos.")


def _add_axis_engraving(
    msp: Modelspace,
    origin: tuple[float, float],
    size: tuple[float, float],
    ticks: tuple[tuple[AxisTick, ...], tuple[AxisTick, ...]],
) -> None:
    left, bottom = origin
    width, depth = size
    top = bottom + depth
    margin = left
    if margin < 3:
        raise ValueError("A gravação dos eixos requer margem de pelo menos 3 mm.")

    # Keep the complete engraving clear of the assembled model and its holes.
    x_band = (top + margin * 0.18, top + margin * 0.35, top + margin * 0.66)
    y_band = (left - margin * 0.18, left - margin * 0.35, left - margin * 0.66)
    _engrave_axis(msp, left, width, x_band, margin, ticks[0], horizontal=True)
    _engrave_axis(msp, bottom, depth, y_band, margin, ticks[1], horizontal=False)


def _engrave_axis(
    msp: Modelspace,
    start: float,
    length: float,
    band: tuple[float, float, float],
    margin: float,
    ticks: tuple[AxisTick, ...],
    *,
    horizontal: bool,
) -> None:
    def point(along: float, across: float) -> tuple[float, float]:
        return (along, across) if horizontal else (across, along)

    baseline, tip, label_center = band
    attributes = {"layer": AXIS_ENGRAVING_LAYER}
    msp.add_line(
        point(start, baseline), point(start + length, baseline), dxfattribs=attributes
    )
    last_label_end = start - margin * 0.17
    clearance = min(0.5, margin * 0.05)
    across_low, across_high = sorted(
        (tip + clearance, baseline + margin * 0.74)
        if horizontal
        else (tip - clearance, baseline - margin * 0.74)
    )
    for tick in ticks:
        along = start + tick.fraction * length
        msp.add_line(point(along, baseline), point(along, tip), dxfattribs=attributes)
        label = add_vector_text(
            msp,
            tick.label,
            point(along, label_center),
            min(2.4, margin * 0.19),
            AXIS_ENGRAVING_LAYER,
        )
        bounds = bbox.extents(label)
        along_min, across_min = point(bounds.extmin.x, bounds.extmin.y)
        along_max, across_max = point(bounds.extmax.x, bounds.extmax.y)
        if (
            along_min < last_label_end + clearance
            or along_max > start + length + margin * 0.17
            or across_min < across_low
            or across_max > across_high
        ):
            for entity in label:
                msp.delete_entity(entity)
        else:
            last_label_end = along_max


def _add_equation_engraving(
    msp: Modelspace,
    equation_text: str,
    preferred_center: tuple[float, float],
    width_mm: float,
    footer_bounds: tuple[float, float] | None,
    occupied: list[BoundingBox2d],
) -> BoundingBox2d:
    center_x, center_y = preferred_center
    height_mm = 4.8
    if footer_bounds is not None:
        lower, upper = footer_bounds
        clearance = min(0.5, (upper - lower) * 0.05)
        lower = max(
            [
                lower,
                *(
                    box.extmax.y
                    for box in occupied
                    if box.extmin.y < upper
                    and box.extmax.y > lower
                    and box.extmin.x < center_x + width_mm / 2
                    and box.extmax.x > center_x - width_mm / 2
                ),
            ]
        )
        lower += clearance
        upper -= clearance
        height_mm = min(height_mm, upper - lower)
        if height_mm <= 0:
            raise ValueError("O rodapé não tem espaço para gravar a equação.")
        center_y = min(max(center_y, lower + height_mm / 2), upper - height_mm / 2)

    if not all(isfinite(value) for value in (center_x, center_y)):
        raise ValueError("A posição da equação deve ter coordenadas finitas.")
    paths = fit_equation_paths(
        equation_text, (center_x, center_y), (width_mm, height_mm)
    )

    attributes = {"layer": TEXT_LAYER}
    for contour in paths:
        vertices = contour.control_vertices()[:-1]
        msp.add_lwpolyline(
            ((vertex.x, vertex.y) for vertex in vertices),
            close=True,
            dxfattribs=attributes,
        )
    for hatch in ezdxf_path.to_hatches(paths, edge_path=False, dxfattribs=attributes):
        msp.add_entity(hatch)
    extents = ezdxf_path.bbox(paths)
    return BoundingBox2d([extents.extmin, extents.extmax])


def _compute_footer_layout(
    margin_mm: float,
    footer_height_mm: float,
    has_logo: bool,
    has_ranges: bool,
) -> tuple[float, float, float, float]:
    """Calcula coordenadas Y de equação, intervalos e altura máxima da logo."""
    if has_logo and has_ranges:
        return (
            margin_mm + (footer_height_mm * 0.80),
            margin_mm + (footer_height_mm * 0.56),
            margin_mm + (footer_height_mm * 0.22),
            footer_height_mm * 0.32,
        )
    if has_logo:
        return (
            margin_mm + (footer_height_mm * 0.72),
            0.0,
            margin_mm + (footer_height_mm * 0.26),
            footer_height_mm * 0.38,
        )
    if has_ranges:
        return (
            margin_mm + (footer_height_mm * 0.65),
            margin_mm + (footer_height_mm * 0.32),
            0.0,
            0.0,
        )
    return (margin_mm + (footer_height_mm * 0.50), 0.0, 0.0, 0.0)


def add_vector_text(
    msp: Modelspace,
    text: str,
    center_xy: tuple[float, float],
    height: float,
    layer: str,
) -> list[DXFGraphic]:
    """Generate closed LWPOLYLINE outlines and HATCH fills with islands preserved."""
    temp_text = msp.add_text(
        text,
        height=height,
        dxfattribs={"layer": layer, "style": "TEXTO_LASER"},
    )
    temp_text.set_placement(center_xy, align=TextEntityAlignment.MIDDLE_CENTER)

    created_entities = [
        cast(DXFGraphic, entity)
        for entity in text2path.explode(
            temp_text,
            kind=text2path.Kind.HATCHES | text2path.Kind.LWPOLYLINES,
            target=msp,
        )
    ]
    for ent in created_entities:
        ent.dxf.layer = layer
    return created_entities


def _add_rounded_rect(
    msp: Modelspace,
    x: float,
    y: float,
    width: float,
    height: float,
    radius: float,
    layer: str,
) -> None:
    """Desenha um retângulo fechado com cantos arredondados via bulge no LWPOLYLINE."""
    r = min(radius, width / 2.0, height / 2.0)
    if r <= 0:
        pts = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
        return

    b = 0.41421356237309503
    points = [
        (x + r, y, 0, 0, 0),
        (x + width - r, y, 0, 0, b),
        (x + width, y + r, 0, 0, 0),
        (x + width, y + height - r, 0, 0, b),
        (x + width - r, y + height, 0, 0, 0),
        (x + r, y + height, 0, 0, b),
        (x, y + height - r, 0, 0, 0),
        (x, y + r, 0, 0, b),
    ]
    # At the maximum radius, a straight edge can shrink to zero length.
    corners = [
        point
        for point, following in zip(points, points[1:] + points[:1], strict=True)
        if point[:2] != following[:2]
    ]
    msp.add_lwpolyline(corners, format="xyseb", close=True, dxfattribs={"layer": layer})


def _insert_dxf_logo(
    target_doc: Drawing,
    logo_path: str,
    center_xy: tuple[float, float],
    max_size_mm: tuple[float, float],
    manual_scale: float | None,
) -> Insert:
    if not all(isfinite(value) for value in center_xy):
        raise ValueError("A posição da logo deve ter coordenadas finitas.")
    paths = _read_logo_paths(logo_path)
    bounds = ezdxf_path.bbox(paths)
    if not bounds.has_data or not all(
        isfinite(value) for value in (*bounds.extmin, *bounds.extmax, *bounds.size)
    ):
        raise ValueError("O DXF da logo não contém contornos finitos.")
    if bounds.size.z > 1e-6 or max(bounds.size.x, bounds.size.y) <= 0:
        raise ValueError("O DXF da logo deve conter contornos planos no plano XY.")
    scale = (
        manual_scale
        if manual_scale is not None
        else min(
            limit / size
            for limit, size in zip(
                max_size_mm, (bounds.size.x, bounds.size.y), strict=True
            )
            if size > 0
        )
    )
    if not isfinite(scale) or scale <= 0:
        raise ValueError("A logo não pode ser redimensionada com precisão.")
    transform = Matrix44.chain(
        Matrix44.translate(-bounds.center.x, -bounds.center.y, -bounds.center.z),
        Matrix44.scale(scale, scale, 1),
    )
    block = target_doc.blocks.new(name="LOGO_PROJETO")
    for path in paths:
        points = [
            (vertex.x, vertex.y)
            for vertex in path.transform(transform).flattening(distance=0.01)
        ]
        if path.is_closed:
            points.pop()
        if len(points) >= 2:
            block.add_lwpolyline(points, close=path.is_closed)
    return target_doc.modelspace().add_blockref(
        block.name,
        center_xy,
        dxfattribs={"layer": LOGO_LAYER},
    )


def _read_logo_paths(logo_path: str) -> list[ezdxf_path.Path]:
    try:
        logo = ezdxf_readfile(logo_path)
        return [
            path
            for entity in recursive_decompose(logo.modelspace())
            for path in _logo_entity_paths(entity)
            if len(path) > 0
        ]
    except (DXFError, OSError, RecursionError, UnicodeError) as error:
        raise ValueError(f"Não foi possível ler o DXF da logo: {logo_path}.") from error


def _logo_entity_paths(entity: DXFEntity) -> list[ezdxf_path.Path]:
    if not isinstance(entity, DXFGraphic) or entity.dxftype() not in {
        "LINE",
        "LWPOLYLINE",
        "POLYLINE",
        "ARC",
        "CIRCLE",
        "ELLIPSE",
        "SPLINE",
        "HATCH",
        "TEXT",
    }:
        raise ValueError(f"Entidade incompatível no DXF da logo: {entity.dxftype()}.")
    return _extract_entity_paths(entity)


def _extract_entity_paths(entity: DXFGraphic) -> list[ezdxf_path.Path]:
    """Converte uma entidade DXF em uma lista de objetos Path do ezdxf."""
    dxftype = entity.dxftype()
    if dxftype == "TEXT":
        return text2path.make_paths_from_entity(cast(Text, entity))
    if dxftype == "HATCH":
        return list(ezdxf_path.from_hatch(cast(Hatch, entity)))
    if dxftype == "INSERT":
        paths: list[ezdxf_path.Path] = []
        for virtual_ent in cast(Insert, entity).virtual_entities():
            p = ezdxf_path.make_path(virtual_ent)
            paths.extend(p.sub_paths() if p.has_sub_paths else [p])
        return paths

    p = ezdxf_path.make_path(entity)
    return list(p.sub_paths()) if p.has_sub_paths else [p]


def load_dxf_for_preview(
    dxf_path: str,
    mdf_thickness: float = DEFAULT_MDF_THICKNESS,
) -> tuple[pv.PolyData | None, pv.PolyData]:
    """Read the DXF and return the extruded board and engraving lines."""
    return board_geometry(ezdxf_readfile(dxf_path), mdf_thickness)


def board_geometry(
    doc: Drawing, mdf_thickness: float
) -> tuple[pv.PolyData | None, pv.PolyData]:
    """Build the preview from the same drawing used for DXF export."""
    outline: NDArray[np.float64] | None = None
    openings: list[pv.PolyData] = []
    engraving_lines: list[pv.PolyData] = []

    for entity in doc.modelspace():
        layer = entity.dxf.layer
        if layer == FITTING_CUT_LAYER:
            if entity.dxftype() != "CIRCLE":
                raise ValueError(f"A camada {FITTING_CUT_LAYER} deve conter círculos.")
            circle = cast(Circle, entity)
            center = circle.dxf.center
            openings.append(circular_rim((center.x, center.y, 0.0), circle.dxf.radius))
            continue

        for p in _extract_entity_paths(entity):
            vertices = [(v.x, v.y, 0.0) for v in p.flattening(distance=0.05)]
            if len(vertices) < 2:
                continue

            pts = np.array(vertices, dtype=np.float64)
            if layer == "CORTE_EXTERNO" and len(pts) >= 3:
                outline = pts[:-1] if np.allclose(pts[0], pts[-1]) else pts
            else:
                pts[:, 2] = 0.05
                engraving_lines.append(pv.lines_from_points(pts))

    board_mesh = _extrude_board(outline, openings, mdf_thickness)
    engravings = pv.merge(engraving_lines) if engraving_lines else pv.PolyData()
    return board_mesh, engravings


def _extrude_board(
    outline: NDArray[np.float64] | None,
    openings: list[pv.PolyData],
    mdf_thickness: float,
) -> pv.PolyData | None:
    if outline is None:
        return None
    if openings:
        board_profile = triangulate_profile(
            pv.lines_from_points(outline, close=True), openings
        )
    else:
        board_profile = pv.PolyData(outline)
        board_profile.faces = np.hstack([[len(outline)], np.arange(len(outline))])
        board_profile = board_profile.triangulate()

    board = cast(
        pv.PolyData, board_profile.extrude((0.0, 0.0, -mdf_thickness), capping=True)
    )
    if openings:
        board = board.triangulate()
        validate_closed_solid(board, "A base MDF com encaixes", orient=True)
    return board
