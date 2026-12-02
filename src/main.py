import re
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import cast

import pyvista as pv
from ezdxf.document import Drawing

from src.adaptive_mesh import AdaptiveOptions
from src.axis_engraving import coordinate_ticks
from src.base_layout import BaseOptions
from src.contours import contour_drawing
from src.cross_sections import SectionPlane, cross_section
from src.desktop import configure_launcher
from src.dxf_exporter import (
    DEFAULT_MDF_THICKNESS,
    board_geometry,
    export_mdf_base_dxf,
    load_dxf_for_preview,
    model_origin_on_board,
)
from src.implicit import ImplicitSurface, build_implicit
from src.parametric import ParametricSurface, build_parametric
from src.parser import parse_equation
from src.project_files import load_project_file
from src.project_settings import (
    DEFAULT_BASE as DEFAULT_BASE,
)
from src.project_settings import (
    DEFAULT_LOGO_PATH as DEFAULT_LOGO_PATH,
)
from src.project_settings import (
    FittingOptions as FittingOptions,
)
from src.project_settings import (
    ProjectSettings as ProjectSettings,
)
from src.stl_exporter import (
    BODY_BOTTOM_Z,
    UNIT_SCALE,
    VOLUME_MM3,
    export_stl_pyvista,
    scaled_ranges,
)
from src.surface_analysis import analyze_surface


def _fitting_centers(
    width: float, depth: float, fittings: FittingOptions, pin_height: float
) -> tuple[tuple[float, float], ...]:
    offset = fittings.edge_offset
    if not all(
        isfinite(value) and value > 0
        for value in (width, depth, fittings.pin_diameter, pin_height, offset)
    ):
        raise ValueError("As dimensões do modelo e dos pinos devem ser positivas.")
    clearance = fittings.diametral_clearance
    if not isfinite(clearance) or clearance < 0:
        raise ValueError("A folga diametral deve ser finita e maior ou igual a zero.")

    if offset <= fittings.hole_diameter / 2.0:
        raise ValueError("Os furos devem ficar inteiramente dentro do modelo.")
    if min(width, depth) - 2.0 * offset <= fittings.hole_diameter:
        raise ValueError("O modelo é pequeno demais para separar os quatro encaixes.")

    return tuple(
        (x, y) for x in (offset, width - offset) for y in (offset, depth - offset)
    )


@dataclass(frozen=True)
class AssemblyGeometry:
    model: pv.PolyData
    board: pv.PolyData | None
    engravings: pv.PolyData


@dataclass(frozen=True)
class ProjectGeometry:
    model: pv.PolyData
    drawing: Drawing | None
    mdf_thickness: float
    xy_offset: tuple[float, float]
    output_dir: Path
    stl_name: str
    dxf_name: str

    @property
    def measurements(self) -> str:
        bounds = self.model.bounds
        width = bounds.x_max - bounds.x_min
        depth = bounds.y_max - bounds.y_min
        height = bounds.z_max - bounds.z_min
        volume = float(self.model.field_data[VOLUME_MM3][0])
        return (
            f"Dimensões do STL {width:.4g} × {depth:.4g} × {height:.4g} mm\n"
            f"Volume {volume:.4g} mm³"
        )

    def save(self) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.model.save(self.output_dir / self.stl_name)
        if self.drawing is not None:
            self.drawing.saveas(self.output_dir / self.dxf_name)
        return self.output_dir

    def assembly(self) -> AssemblyGeometry:
        if self.drawing is None:
            return AssemblyGeometry(self.model, None, pv.PolyData())
        board, engravings = board_geometry(self.drawing, self.mdf_thickness)
        return _assemble(self.model, board, engravings, self.xy_offset)


def _assemble(
    solid: pv.PolyData,
    board: pv.PolyData | None,
    engravings: pv.PolyData,
    xy_offset: tuple[float, float],
) -> AssemblyGeometry:
    z_bottom = float(solid.bounds.z_min)
    if BODY_BOTTOM_Z in solid.field_data:
        z_bottom = float(solid.field_data[BODY_BOTTOM_Z][0])
    model = solid.translate((*xy_offset, -z_bottom), inplace=False)
    return AssemblyGeometry(model, board, engravings)


def _show_assembly(assembly: AssemblyGeometry) -> None:
    plotter = pv.Plotter(title="math2stl - Pré-visualização da Montagem")

    if assembly.board is not None:
        plotter.add_mesh(assembly.board, color="#c19a6b", label="Base MDF")

    if assembly.engravings.n_points > 0:
        plotter.add_mesh(
            assembly.engravings, color="#3b2615", line_width=2, label="Gravação Laser"
        )

    plotter.add_mesh(
        assembly.model, color="#4a90e2", smooth_shading=True, label="Modelo 3D (STL)"
    )

    plotter.renderer.add_legend()
    plotter.renderer.add_axes()
    cast(Callable[[], object], plotter.show_grid)()
    plotter.show()


def preview_assembly(
    solid_mesh: pv.PolyData,
    dxf_path: str,
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    margin_mm: float = 12.0,
    footer_height_mm: float = 34.0,
    mdf_thickness: float = DEFAULT_MDF_THICKNESS,
) -> None:
    """Open the standalone viewer for a model and an exported board."""
    board, engravings = load_dxf_for_preview(dxf_path, mdf_thickness)
    model_x, model_y = model_origin_on_board(margin_mm, footer_height_mm)
    _show_assembly(
        _assemble(
            solid_mesh, board, engravings, (model_x - x_range[0], model_y - y_range[0])
        )
    )


def sanitize_filename(text: str) -> str:
    rhs = text.split("=", 1)[-1].strip()
    rhs = rhs.replace("**", "pow").replace("^", "pow")
    rhs = rhs.replace("*", "_").replace("/", "_div_")
    rhs = rhs.replace("+", "_plus_").replace("-", "_minus_")
    clean = re.sub(r"[^a-zA-Z0-9_.]+", "_", rhs)
    clean = re.sub(r"_+", "_", clean).strip("_")
    return clean or "custom"


def parse_range(raw: str, label: str) -> tuple[float, float]:
    parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError(
            f"Formato inválido para {label}. Use 'min, max' (ex: -30, 30)."
        )

    low, high = float(parts[0]), float(parts[1])
    if not isfinite(low) or not isfinite(high):
        raise ValueError(f"Os limites de {label} devem ser finitos.")
    if low >= high:
        raise ValueError(
            f"O valor mínimo ({low}) deve ser menor que o máximo ({high})."
        )
    return (low, high)


def _prompt_range(label: str, default: tuple[float, float]) -> tuple[float, float]:
    """Lê um intervalo 'min, max' no terminal ou retorna o padrão."""
    raw = input(f"{label} [padrão {default[0]}, {default[1]}]: ").strip()
    return parse_range(raw, label) if raw else default


def _prompt_float(label: str, default: float) -> float:
    raw = input(f"{label} [padrão {default}]: ").strip()
    return float(raw) if raw else default


def _prompt_int(label: str, default: int) -> int:
    raw = input(f"{label} [padrão {default}]: ").strip()
    return int(raw) if raw else default


def _project_board(
    equation: str,
    domains: tuple[tuple[float, float], tuple[float, float]],
    variables: tuple[str, str],
    model_size: tuple[float, float],
    options: BaseOptions,
    logo_path: str | None,
    centers: tuple[tuple[float, float], ...],
    hole_diameter: float,
    axis_intervals: tuple[float, float] | None,
) -> Drawing:
    x_range, y_range = domains
    axis_ticks = (
        (
            coordinate_ticks(x_range, axis_intervals[0]),
            coordinate_ticks(y_range, axis_intervals[1]),
        )
        if axis_intervals is not None
        else None
    )
    var_x, var_y = variables
    ranges_label = (
        f"{var_x}: [{x_range[0]:g}, {x_range[1]:g}]   "
        f"{var_y}: [{y_range[0]:g}, {y_range[1]:g}]"
    )
    return export_mdf_base_dxf(
        equation_text=equation,
        output_path=None,
        model_size_mm=model_size,
        margin_mm=options.margin_mm,
        footer_height_mm=options.footer_height_mm,
        corner_radius_mm=options.corner_radius_mm,
        ranges_text=ranges_label if options.draw_ranges else None,
        logo_dxf_path=logo_path if options.draw_logo else None,
        draw_model_guide=options.draw_model_guide,
        hole_centers=centers,
        hole_diameter=hole_diameter,
        axis_ticks=axis_ticks,
        equation_center_mm=options.equation_center_mm,
        logo_center_mm=options.logo_center_mm,
        draw_equation=options.draw_equation,
    )


def build_project(settings: ProjectSettings) -> ProjectGeometry:
    """Validate and generate both parts of the project without writing files."""
    equation = settings.equation
    func_name, variables, expression, _, _ = parse_equation(equation)
    if len(variables) != 2:
        raise ValueError(
            "O fluxo STL + Base MDF requer 2 variáveis (ex: f(x, y)). "
            f"Recebido: {variables}"
        )

    mdf_thickness = settings.mdf_thickness
    if not isfinite(mdf_thickness) or mdf_thickness <= 0:
        raise ValueError("A espessura do MDF deve ser positiva e finita.")

    x_range, y_range = settings.x_range, settings.y_range
    physical_x, physical_y = scaled_ranges(x_range, y_range, settings.scale)
    model_size = physical_x[1] - physical_x[0], physical_y[1] - physical_y[0]
    fittings = settings.fittings
    centers: tuple[tuple[float, float], ...] = ()
    pin_height = 0.0
    if fittings is not None:
        pin_height = (
            mdf_thickness if fittings.pin_height is None else fittings.pin_height
        )
        centers = _fitting_centers(*model_size, fittings, pin_height)

    model = export_stl_pyvista(
        expr=expression,
        vars_list=variables,
        output_path=None,
        x_range=x_range,
        y_range=y_range,
        num_points=settings.num_points,
        base_thickness=settings.base_thickness,
        pin_centers=tuple((x + physical_x[0], y + physical_y[0]) for x, y in centers),
        pin_diameter=fittings.pin_diameter if fittings is not None else 0.0,
        pin_height=pin_height,
        scale=settings.scale,
        height_limits=settings.height_limits,
        adaptive=settings.adaptive,
    )
    drawing = _project_board(
        equation,
        (x_range, y_range),
        (variables[0], variables[1]),
        model_size,
        settings.base_options,
        settings.logo_dxf_path,
        centers,
        fittings.hole_diameter if fittings is not None else 0.0,
        settings.axis_intervals,
    )
    model_x, model_y = model_origin_on_board(
        settings.base_options.margin_mm, settings.base_options.footer_height_mm
    )
    filename = sanitize_filename(equation)
    return ProjectGeometry(
        model,
        drawing,
        mdf_thickness,
        (model_x - physical_x[0], model_y - physical_y[0]),
        _output_dir(
            filename, settings.scale, settings.height_limits, settings.adaptive
        ),
        f"{func_name}_{filename}.stl",
        f"base_mdf_{filename}.dxf",
    )


@dataclass(frozen=True)
class SurfaceOutputOptions:
    scale: tuple[float, float, float] = UNIT_SCALE
    with_base: bool = False
    fittings: FittingOptions | None = None
    mdf_thickness: float = DEFAULT_MDF_THICKNESS
    base_options: BaseOptions = DEFAULT_BASE
    logo: str | None = DEFAULT_LOGO_PATH


def _surface_project(
    name: str,
    identity: object,
    solid: pv.PolyData,
    options: SurfaceOutputOptions,
    footprint: tuple[tuple[float, float], ...] = (),
    pin_centers: tuple[tuple[float, float], ...] = (),
    ranges: str | None = None,
) -> ProjectGeometry:
    bounds = solid.bounds
    base = options.base_options
    origin = model_origin_on_board(base.margin_mm, base.footer_height_mm)
    drawing = None
    if options.with_base or options.fittings is not None:
        drawing = export_mdf_base_dxf(
            "",
            output_path=None,
            draw_equation=False,
            model_size_mm=(bounds.x_max - bounds.x_min, bounds.y_max - bounds.y_min),
            margin_mm=base.margin_mm,
            footer_height_mm=base.footer_height_mm,
            corner_radius_mm=base.corner_radius_mm,
            ranges_text=ranges if base.draw_ranges else None,
            draw_model_guide=base.draw_model_guide,
            logo_dxf_path=options.logo if base.draw_logo else None,
            logo_center_mm=base.logo_center_mm,
            guide_outline=tuple(
                (x - bounds.x_min, y - bounds.y_min) for x, y in footprint
            ),
            hole_centers=tuple(
                (x - bounds.x_min, y - bounds.y_min) for x, y in pin_centers
            ),
            hole_diameter=options.fittings.hole_diameter if options.fittings else 0.0,
        )
    digest = sha256(repr((identity, options)).encode()).hexdigest()[:12]
    return ProjectGeometry(
        solid,
        drawing,
        options.mdf_thickness,
        (origin[0] - bounds.x_min, origin[1] - bounds.y_min),
        Path("equations") / f"{name}-{digest}",
        f"{name}.stl",
        "base_mdf.dxf",
    )


def build_parametric_project(
    spec: ParametricSurface,
    options: SurfaceOutputOptions = SurfaceOutputOptions(),
) -> ProjectGeometry:
    if not isfinite(options.mdf_thickness) or options.mdf_thickness <= 0:
        raise ValueError("A espessura do MDF deve ser positiva e finita.")
    solid = build_parametric(
        spec, options.scale, options.fittings, options.mdf_thickness
    )
    ranges = (
        f"u: [{spec.u_range[0]:g}, {spec.u_range[1]:g}] "
        f"v: [{spec.v_range[0]:g}, {spec.v_range[1]:g}]"
    )
    return _surface_project(
        "parametric",
        spec,
        solid.mesh,
        options,
        solid.footprint,
        solid.pin_centers,
        ranges,
    )


def build_implicit_project(
    spec: ImplicitSurface,
    options: SurfaceOutputOptions = SurfaceOutputOptions(),
) -> ProjectGeometry:
    if not isfinite(options.mdf_thickness) or options.mdf_thickness <= 0:
        raise ValueError("A espessura do MDF deve ser positiva e finita.")
    solid = build_implicit(
        spec,
        options.scale,
        with_base=options.with_base,
        fittings=options.fittings,
        mdf_thickness=options.mdf_thickness,
    )
    ranges = "   ".join(
        f"{axis}: [{low:g}, {high:g}]"
        for axis, (low, high) in zip(
            "xyz", (spec.x_range, spec.y_range, spec.z_range), strict=True
        )
    )
    return _surface_project(
        "implicit",
        spec,
        solid.mesh,
        options,
        solid.footprint,
        solid.pin_centers,
        ranges,
    )


def _output_dir(
    filename: str,
    scale: tuple[float, float, float],
    height_limits: tuple[float, float] | None,
    adaptive: AdaptiveOptions | None,
) -> Path:
    scale_suffix = ""
    if scale != UNIT_SCALE:
        scale_suffix = "-scale-" + "x".join(str(float(factor)) for factor in scale)
    height_suffix = (
        "-z-" + "to".join(str(float(height)) for height in height_limits)
        if height_limits is not None
        else ""
    )
    adaptive_suffix = (
        f"-adaptive-{adaptive.error_mm:g}-d{adaptive.max_depth}"
        if adaptive is not None
        else ""
    )
    return Path(
        f"equations/equation-{filename}{scale_suffix}{height_suffix}{adaptive_suffix}"
    )


def generate_project_files(
    equation_str: str,
    x_range: tuple[float, float] = (-25.0, 25.0),
    y_range: tuple[float, float] = (-25.0, 25.0),
    num_points: int = 200,
    base_thickness: float = 2.0,
    logo_dxf_path: str | None = DEFAULT_LOGO_PATH,
    preview: bool = True,
    *,
    fittings: FittingOptions | None = None,
    mdf_thickness: float = DEFAULT_MDF_THICKNESS,
    scale: tuple[float, float, float] = UNIT_SCALE,
    dispatch_preview: Callable[[Callable[[], None]], None] | None = None,
    height_limits: tuple[float, float] | None = None,
    report_measurements: Callable[[str], None] = print,
    axis_intervals: tuple[float, float] | None = None,
    base_options: BaseOptions = DEFAULT_BASE,
    adaptive: AdaptiveOptions | None = None,
) -> Path:
    settings = ProjectSettings(
        equation=equation_str,
        x_range=x_range,
        y_range=y_range,
        num_points=num_points,
        base_thickness=base_thickness,
        logo_dxf_path=logo_dxf_path,
        fittings=fittings,
        mdf_thickness=mdf_thickness,
        scale=scale,
        height_limits=height_limits,
        axis_intervals=axis_intervals,
        base_options=base_options,
        adaptive=adaptive,
    )
    return _generate(settings, preview, dispatch_preview, report_measurements)


def _generate(
    settings: ProjectSettings,
    preview: bool,
    dispatch_preview: Callable[[Callable[[], None]], None] | None = None,
    report_measurements: Callable[[str], None] = print,
) -> Path:
    print("Gerando STL e base MDF…")
    project = build_project(settings)
    output_dir = project.save()
    print(f"Arquivos salvos em '{output_dir.resolve()}'")
    report_measurements(project.measurements)

    if preview:
        scene = project.assembly()

        def show() -> None:
            _show_assembly(scene)

        if dispatch_preview is None:
            show()
        else:
            dispatch_preview(show)
    return output_dir


def _add_base_arguments(parser: ArgumentParser) -> None:
    base = parser.add_argument_group("Base MDF")
    base.add_argument(
        "--margin",
        type=float,
        default=DEFAULT_BASE.margin_mm,
        help="margem ao redor do modelo em mm",
    )
    base.add_argument(
        "--footer-height",
        type=float,
        default=DEFAULT_BASE.footer_height_mm,
        help="altura adicional do rodapé em mm",
    )
    base.add_argument(
        "--corner-radius",
        type=float,
        default=DEFAULT_BASE.corner_radius_mm,
        help="raio de canto em mm",
    )
    base.add_argument(
        "--equation-position",
        type=float,
        nargs=2,
        metavar=("X", "Y"),
        help="centro da equação medido a partir da origem do DXF em mm",
    )
    base.add_argument(
        "--logo-position",
        type=float,
        nargs=2,
        metavar=("X", "Y"),
        help="centro da logo medido a partir da origem do DXF em mm",
    )
    base.add_argument(
        "--logo-dxf",
        default=DEFAULT_LOGO_PATH,
        help="arquivo DXF para gravar como logo",
    )
    base.add_argument("--no-equation", action="store_true", help="omite a equação")
    base.add_argument("--no-ranges", action="store_true", help="omite os domínios")
    base.add_argument("--no-logo", action="store_true", help="omite a logo")
    base.add_argument("--no-guide", action="store_true", help="omite a guia do modelo")


def export_project_contours(
    settings: ProjectSettings,
    path: Path,
    interval: float,
    *,
    on_base: bool,
    labels: bool,
) -> None:
    board = build_project(settings).drawing if on_base else None
    contour_drawing(settings, interval, board, labels=labels).saveas(path)


def _run_cli(settings: ProjectSettings, args: Namespace) -> None:
    if args.analyze:
        tangent = tuple(args.tangent_at) if args.tangent_at is not None else None
        print(analyze_surface(settings, tangent).report())
        return
    if args.section is not None:
        section = cross_section(settings, SectionPlane(*args.section_plane))
        section.drawing().saveas(args.section)
        if not (section.paths or len(section.contacts)):
            print("O plano não intercepta a superfície amostrada.")
        print(f"Seção transversal salva em '{args.section.resolve()}'")
        return
    if args.contours is None:
        _generate(settings, not args.no_preview)
        return
    export_project_contours(
        settings,
        args.contours,
        args.contour_step,
        on_base=args.contours_on_base,
        labels=args.contour_labels,
    )
    print(f"Curvas de nível salvas em '{args.contours.resolve()}'")


def _add_parametric_arguments(parser: ArgumentParser) -> None:
    group = parser.add_argument_group("Superfícies paramétricas")
    group.add_argument("--parametric", nargs=3, metavar=("X", "Y", "Z"))
    group.add_argument(
        "--u-range",
        nargs=2,
        type=float,
        default=ParametricSurface(("", "", "")).u_range,
    )
    group.add_argument(
        "--v-range",
        nargs=2,
        type=float,
        default=ParametricSurface(("", "", "")).v_range,
    )
    group.add_argument("--uv-samples", nargs=2, type=int, default=(64, 96))
    group.add_argument("--periodic-u", action="store_true")
    group.add_argument("--periodic-v", action="store_true")
    group.add_argument("--surface-thickness", type=float, help="espessura mínima em mm")
    group.add_argument("--surface-base", action="store_true", help="gera uma base MDF")


def _add_implicit_arguments(parser: ArgumentParser) -> None:
    group = parser.add_argument_group("Superfícies implícitas")
    group.add_argument("--implicit", metavar="F", help="campo implícito em x, y, z")
    default = ImplicitSurface("")
    for label, limits in zip(
        "xyz", (default.x_range, default.y_range, default.z_range), strict=True
    ):
        group.add_argument(f"--implicit-{label}", nargs=2, type=float, default=limits)
    group.add_argument("--xyz-samples", nargs=3, type=int, default=default.samples)


def _base_options_from_args(args: Namespace) -> BaseOptions:
    return BaseOptions(
        margin_mm=args.margin,
        footer_height_mm=args.footer_height,
        corner_radius_mm=args.corner_radius,
        equation_center_mm=tuple(args.equation_position or ()) or None,
        logo_center_mm=tuple(args.logo_position or ()) or None,
        draw_equation=not args.no_equation,
        draw_ranges=not args.no_ranges,
        draw_logo=not args.no_logo,
        draw_model_guide=not args.no_guide,
    )


def _run_surface_cli(args: Namespace, fittings: FittingOptions | None) -> None:
    options = SurfaceOutputOptions(
        scale=(args.scale_x, args.scale_y, args.scale_z),
        with_base=args.surface_base,
        fittings=fittings,
        mdf_thickness=args.mdf_thickness,
        base_options=_base_options_from_args(args),
        logo=args.logo_dxf,
    )
    if args.parametric is not None:
        parametric = ParametricSurface(
            tuple(args.parametric),
            tuple(args.u_range),
            tuple(args.v_range),
            tuple(args.uv_samples),
            (args.periodic_u, args.periodic_v),
            args.surface_thickness,
        )
        project = build_parametric_project(parametric, options)
    else:
        implicit = ImplicitSurface(
            args.implicit,
            tuple(args.implicit_x),
            tuple(args.implicit_y),
            tuple(args.implicit_z),
            tuple(args.xyz_samples),
        )
        project = build_implicit_project(implicit, options)
    print(f"Arquivos salvos em '{project.save().resolve()}'")
    print(project.measurements)
    if not args.no_preview:
        _show_assembly(project.assembly())


def _adaptive_from_args(args: Namespace) -> AdaptiveOptions | None:
    if args.adaptive_error is None:
        return None
    depth = 7 if args.adaptive_depth is None else args.adaptive_depth
    return AdaptiveOptions(args.adaptive_error, depth)


def _validate_cli_modes(args: Namespace, parser: ArgumentParser) -> None:
    modes = sum(value is not None for value in (args.parametric, args.implicit))
    if modes > 1 or (
        modes
        and any(
            (
                args.project,
                args.section,
                args.contours,
                args.analyze,
                args.adaptive_error is not None,
            )
        )
    ):
        parser.error("--parametric e --implicit devem ser executados separadamente.")
    if sum((args.section is not None, args.contours is not None, args.analyze)) > 1:
        parser.error(
            "--section, --contours e --analyze devem ser executados separadamente."
        )
    if args.tangent_at is not None and not args.analyze:
        parser.error("--tangent-at requer --analyze.")
    if args.adaptive_depth is not None and args.adaptive_error is None:
        parser.error("--adaptive-depth requer --adaptive-error.")


def main(*, desktop_gui: Path | None = None) -> None:
    defaults = FittingOptions()
    parser = ArgumentParser(description="Gera um STL e sua base MDF em DXF.")
    if desktop_gui is not None:
        desktop = parser.add_mutually_exclusive_group()
        desktop.add_argument(
            "--install-desktop",
            action="store_const",
            dest="desktop_action",
            const="install",
            help="adiciona o Math2STL ao menu de aplicativos",
        )
        desktop.add_argument(
            "--remove-desktop",
            action="store_const",
            dest="desktop_action",
            const="remove",
            help="remove o Math2STL do menu de aplicativos",
        )
    parser.add_argument(
        "--project", type=Path, help="regenera arquivos de um projeto JSON"
    )
    parser.add_argument(
        "--no-preview", action="store_true", help="exporta sem abrir a visualização"
    )
    parser.add_argument("--fittings", action="store_true", help="adiciona os encaixes")
    parser.add_argument("--mdf-thickness", type=float, default=DEFAULT_MDF_THICKNESS)
    parser.add_argument("--pin-diameter", type=float, default=defaults.pin_diameter)
    parser.add_argument("--clearance", type=float, default=defaults.diametral_clearance)
    parser.add_argument("--pin-height", type=float)
    parser.add_argument("--edge-offset", type=float, default=defaults.edge_offset)
    parser.add_argument("--scale-x", type=float, default=UNIT_SCALE[0])
    parser.add_argument("--scale-y", type=float, default=UNIT_SCALE[1])
    parser.add_argument("--scale-z", type=float, default=UNIT_SCALE[2])
    parser.add_argument(
        "--axis-ticks",
        nargs=2,
        type=float,
        metavar=("X", "Y"),
        help="grava eixos com estes intervalos de marcação em unidades matemáticas",
    )
    parser.add_argument(
        "--height-limits",
        nargs=2,
        type=float,
        metavar=("MIN", "MAX"),
        help="recorta alturas finitas antes da escala Z",
    )
    _add_base_arguments(parser)
    contours = parser.add_argument_group("Curvas de nível")
    contours.add_argument(
        "--contours", type=Path, metavar="DXF", help="exporta curvas de nível"
    )
    contours.add_argument(
        "--contour-step",
        type=float,
        default=1,
        help="intervalo em unidades matemáticas",
    )
    contours.add_argument(
        "--contours-on-base", action="store_true", help="grava na base MDF"
    )
    contours.add_argument(
        "--contour-labels", action="store_true", help="grava rótulos de elevação"
    )
    sections = parser.add_argument_group("Seções transversais")
    sections.add_argument(
        "--section", type=Path, metavar="DXF", help="exporta uma seção"
    )
    sections.add_argument(
        "--section-plane",
        nargs=4,
        type=float,
        default=(1, 0, 0, 0),
        metavar=("A", "B", "C", "D"),
        help="plano Ax + By + Cz = D",
    )
    analysis = parser.add_argument_group("Análise da superfície explícita")
    analysis.add_argument(
        "--analyze", action="store_true", help="calcula derivadas e pontos críticos"
    )
    analysis.add_argument("--tangent-at", type=float, nargs=2, metavar=("X", "Y"))
    mesh = parser.add_argument_group("Malha explícita")
    mesh.add_argument(
        "--adaptive-error", type=float, metavar="MM", help="erro vertical adaptativo"
    )
    mesh.add_argument(
        "--adaptive-depth", type=int, help="limite de subdivisões (1 a 9)"
    )
    _add_parametric_arguments(parser)
    _add_implicit_arguments(parser)
    args = parser.parse_args()
    if desktop_gui is not None and args.desktop_action is not None:
        if len(sys.argv) != 2:
            parser.error("Execute a opção de lançador sem outros argumentos.")
        try:
            configure_launcher(
                desktop_gui, remove=args.desktop_action == "remove", bundled=True
            )
        except (OSError, ValueError) as error:
            parser.error(str(error))
        return
    _validate_cli_modes(args, parser)
    adaptive = _adaptive_from_args(args)
    if args.project is not None:
        loaded = load_project_file(args.project)
        _run_cli(
            replace(loaded, adaptive=adaptive) if adaptive is not None else loaded, args
        )
        return
    fittings = None
    if args.fittings:
        fittings = FittingOptions(
            pin_diameter=args.pin_diameter,
            diametral_clearance=args.clearance,
            pin_height=args.pin_height,
            edge_offset=args.edge_offset,
        )

    if args.parametric is not None or args.implicit is not None:
        _run_surface_cli(args, fittings)
        return

    print("=== math2stl ===")
    equacao = (
        input("Equação [padrão f(x, y) = 4 * sin(x/4) * cos(y/4)]: ").strip()
        or "f(x, y) = 4 * sin(x/4) * cos(y/4)"
    )

    x_lim = _prompt_range("Domínio X (min, max)", (-20.0, 20.0))
    y_lim = _prompt_range("Domínio Y (min, max)", (-20.0, 20.0))
    espessura_base = _prompt_float("Espessura mínima da base STL (mm)", 2.0)
    resolucao = _prompt_int("Resolução da grade (pontos por eixo)", 250)

    settings = ProjectSettings(
        equation=equacao,
        x_range=x_lim,
        y_range=y_lim,
        num_points=resolucao,
        base_thickness=espessura_base,
        logo_dxf_path=args.logo_dxf,
        fittings=fittings,
        mdf_thickness=args.mdf_thickness,
        scale=(args.scale_x, args.scale_y, args.scale_z),
        height_limits=tuple(args.height_limits) if args.height_limits else None,
        axis_intervals=tuple(args.axis_ticks) if args.axis_ticks else None,
        base_options=_base_options_from_args(args),
        adaptive=adaptive,
    )

    _run_cli(settings, args)


def cli(*, desktop_gui: Path | None = None) -> None:
    try:
        main(desktop_gui=desktop_gui)
    except ValueError as error:
        raise SystemExit(f"Erro: {error}") from None


if __name__ == "__main__":
    cli()
