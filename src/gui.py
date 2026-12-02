import tkinter as tk
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import cast

import pyvista as pv

from src.adaptive_mesh import AdaptiveOptions
from src.base_layout import BaseOptions
from src.contour_dialog import contour_dialog
from src.cross_sections import SectionPlane, cross_section
from src.dxf_exporter import DEFAULT_MDF_THICKNESS
from src.implicit import ImplicitSurface
from src.implicit_dialog import implicit_dialog
from src.main import (
    DEFAULT_BASE,
    DEFAULT_LOGO_PATH,
    AssemblyGeometry,
    FittingOptions,
    ProjectGeometry,
    ProjectSettings,
    SurfaceOutputOptions,
    build_implicit_project,
    build_parametric_project,
    build_project,
    export_project_contours,
    parse_range,
)
from src.parametric import ParametricSurface
from src.parametric_dialog import parametric_dialog
from src.project_files import load_project_file, save_project_file
from src.section_dialog import section_dialog
from src.stl_exporter import UNIT_SCALE
from src.surface_analysis import analysis_meshes, analyze_surface
from src.viewport import AssemblyViewport


def _add_fields(
    frame: ttk.Frame | ttk.LabelFrame, fields: tuple[tuple[str, tk.StringVar], ...]
) -> None:
    frame.columnconfigure(1, weight=1)
    for row, (label, value) in enumerate(fields):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(frame, textvariable=value, width=36).grid(
            row=row, column=1, sticky="ew", pady=3
        )


def _read_fittings(
    enabled: bool, diameter: str, clearance: str, height: str, offset: str
) -> FittingOptions | None:
    if not enabled:
        return None
    return FittingOptions(
        pin_diameter=float(diameter),
        diametral_clearance=float(clearance),
        pin_height=float(height) if height.strip() else None,
        edge_offset=float(offset),
    )


def _wait_for_job[Result](
    root: tk.Tk,
    future: Future[Result],
    on_success: Callable[[Result], object],
    on_error: Callable[[Exception], object],
    on_finished: Callable[[], None],
) -> None:
    if not future.done():
        root.after(50, _wait_for_job, root, future, on_success, on_error, on_finished)
        return
    try:
        on_success(future.result())
    except Exception as error:
        on_error(error)
    finally:
        on_finished()


def _prepare_preview(
    settings: ProjectSettings,
) -> tuple[ProjectGeometry, AssemblyGeometry]:
    project = build_project(settings)
    return project, project.assembly()


def _export_project(
    settings: ProjectSettings, previewed: tuple[ProjectSettings, ProjectGeometry] | None
) -> tuple[Path, str]:
    project = (
        previewed[1]
        if previewed is not None and previewed[0] == settings
        else build_project(settings)
    )
    return project.save(), project.measurements


def _show_saved(status: tk.StringVar, result: tuple[Path, str]) -> None:
    output, measurements = result
    status.set(f"Arquivos salvos em {output.resolve()}\n{measurements}")


def _axes_controls(
    form: ttk.Frame,
) -> tuple[
    ttk.Frame,
    Callable[[], tuple[float, float] | None],
    Callable[[tuple[float, float] | None], None],
]:
    axes_form = ttk.Frame(form)
    engrave_axes = tk.BooleanVar()
    x_interval = tk.StringVar(value="5")
    y_interval = tk.StringVar(value="5")
    ttk.Checkbutton(axes_form, text="Gravar eixos", variable=engrave_axes).pack(
        side="left"
    )
    for axis, interval in (("X", x_interval), ("Y", y_interval)):
        ttk.Label(axes_form, text=f"Passo {axis}").pack(side="left", padx=(8, 4))
        ttk.Entry(axes_form, textvariable=interval, width=7).pack(side="left")

    def read_axis_intervals() -> tuple[float, float] | None:
        if engrave_axes.get():
            try:
                return float(x_interval.get()), float(y_interval.get())
            except ValueError as error:
                raise ValueError("Informe intervalos numéricos para X e Y.") from error
        return None

    def restore(intervals: tuple[float, float] | None) -> None:
        engrave_axes.set(intervals is not None)
        x, y = intervals if intervals is not None else (5, 5)
        x_interval.set(str(x))
        y_interval.set(str(y))

    return axes_form, read_axis_intervals, restore


def _position_text(position: tuple[float, float] | None) -> str:
    return "" if position is None else f"{position[0]}, {position[1]}"


def _read_position(text: str, label: str) -> tuple[float, float] | None:
    if not text.strip():
        return None
    try:
        x, y = map(float, text.split(","))
    except ValueError as error:
        raise ValueError(f"Informe {label} no formato X, Y.") from error
    return x, y


def _edit_base(
    root: tk.Tk, options: BaseOptions, logo: str | None
) -> tuple[BaseOptions, str | None]:
    window = tk.Toplevel(root)
    window.title("Configurar base MDF")
    window.transient(root)
    window.columnconfigure(0, weight=1)
    form = ttk.Frame(window, padding=16)
    form.grid(sticky="ew")
    margin = tk.StringVar(value=str(options.margin_mm))
    footer = tk.StringVar(value=str(options.footer_height_mm))
    radius = tk.StringVar(value=str(options.corner_radius_mm))
    equation_center = tk.StringVar(value=_position_text(options.equation_center_mm))
    logo_center = tk.StringVar(value=_position_text(options.logo_center_mm))
    logo_path = tk.StringVar(value=logo if logo != DEFAULT_LOGO_PATH and logo else "")
    _add_fields(
        form,
        (
            ("Margem (mm)", margin),
            ("Altura do rodapé (mm)", footer),
            ("Raio dos cantos (mm)", radius),
            ("Centro da equação (X, Y em mm)", equation_center),
            ("Centro da logo (X, Y em mm)", logo_center),
            ("DXF da logo (vazio = padrão)", logo_path),
        ),
    )
    ttk.Label(form, text="Centros vazios usam as posições automáticas.").grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(4, 8)
    )
    engraving = (
        ("Equação", tk.BooleanVar(value=options.draw_equation)),
        ("Domínios", tk.BooleanVar(value=options.draw_ranges)),
        ("Logo", tk.BooleanVar(value=options.draw_logo)),
        ("Guia do modelo", tk.BooleanVar(value=options.draw_model_guide)),
    )
    for row, (label, variable) in enumerate(engraving, start=7):
        ttk.Checkbutton(form, text=label, variable=variable).grid(
            row=row, column=0, sticky="w"
        )

    def choose_logo() -> None:
        chosen = filedialog.askopenfilename(
            parent=window, title="Selecionar logo", filetypes=[("DXF", "*.dxf")]
        )
        if chosen:
            logo_path.set(chosen)

    def save() -> None:
        nonlocal options, logo
        try:
            equation_on, ranges_on, logo_on, guide_on = (
                value.get() for _, value in engraving
            )
            options = BaseOptions(
                margin_mm=float(margin.get()),
                footer_height_mm=float(footer.get()),
                corner_radius_mm=float(radius.get()),
                equation_center_mm=_read_position(equation_center.get(), "a equação"),
                logo_center_mm=_read_position(logo_center.get(), "a logo"),
                draw_equation=equation_on,
                draw_ranges=ranges_on,
                draw_logo=logo_on,
                draw_model_guide=guide_on,
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=window)
            return
        logo = logo_path.get().strip() or DEFAULT_LOGO_PATH
        window.destroy()

    ttk.Button(form, text="Selecionar DXF…", command=choose_logo).grid(
        row=5, column=2, padx=(8, 0)
    )
    ttk.Button(form, text="Aplicar", command=save).grid(row=11, column=1, sticky="e")
    window.grab_set()
    root.wait_window(window)
    return options, logo


def _read_adaptive(error: str, depth: str) -> AdaptiveOptions | None:
    return AdaptiveOptions(float(error), int(depth)) if error.strip() else None


def _project_form(
    root: tk.Tk,
    notebook: ttk.Notebook,
) -> tuple[
    ttk.Frame, Callable[[], ProjectSettings | None], Callable[[ProjectSettings], None]
]:
    form = ttk.Frame(notebook, padding=16)

    equation = tk.StringVar(value="f(x, y) = 4 * sin(x/4) * cos(y/4)")
    x_limits = tk.StringVar(value="-20, 20")
    y_limits = tk.StringVar(value="-20, 20")
    thickness = tk.StringVar(value="2.0")
    resolution = tk.StringVar(value="250")
    mdf_thickness = tk.StringVar(value=str(DEFAULT_MDF_THICKNESS))
    height_limits_field = tk.StringVar()

    _add_fields(
        form,
        (
            ("Equação", equation),
            ("Domínio X (mín, máx)", x_limits),
            ("Domínio Y (mín, máx)", y_limits),
            ("Espessura da base STL (mm)", thickness),
            ("Resolução (pontos por eixo)", resolution),
            ("Espessura do MDF (mm)", mdf_thickness),
            ("Recorte Z (mín, máx, opcional)", height_limits_field),
        ),
    )

    x_scale, y_scale, z_scale = (tk.StringVar(value=str(value)) for value in UNIT_SCALE)
    scale_form = ttk.LabelFrame(form, text="Escala (mm por unidade)", padding=8)
    _add_fields(scale_form, (("X", x_scale), ("Y", y_scale), ("Z", z_scale)))
    scale_form.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    defaults = FittingOptions()
    use_fittings = tk.BooleanVar(value=False)
    pin_diameter = tk.StringVar(value=str(defaults.pin_diameter))
    clearance = tk.StringVar(value=str(defaults.diametral_clearance))
    pin_height = tk.StringVar()
    edge_offset = tk.StringVar(value=str(defaults.edge_offset))
    fitting_form = ttk.LabelFrame(form, text="Dimensões dos encaixes (mm)", padding=8)
    _add_fields(
        fitting_form,
        (
            ("Diâmetro dos pinos", pin_diameter),
            ("Folga diametral", clearance),
            ("Altura dos pinos (vazio = MDF)", pin_height),
            ("Distância do centro à borda", edge_offset),
        ),
    )
    fitting_form.grid(row=9, column=0, columnspan=2, sticky="ew")
    fitting_form.grid_remove()

    def toggle_fittings() -> None:
        if use_fittings.get():
            fitting_form.grid()
        else:
            fitting_form.grid_remove()

    ttk.Checkbutton(
        form, text="Adicionar encaixes", variable=use_fittings, command=toggle_fittings
    ).grid(row=8, column=0, sticky="w", pady=(8, 0))

    axes_form, read_axis_intervals, restore_axes = _axes_controls(form)
    axes_form.grid(row=10, column=0, columnspan=2, sticky="w", pady=(8, 0))

    adapt = ttk.Frame(form)
    adapt.grid(row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))
    error_mm, depth = tk.StringVar(), tk.StringVar(value="7")
    ttk.Label(adapt, text="Erro adaptativo (mm, opcional)").pack(side="left")
    ttk.Entry(adapt, textvariable=error_mm, width=7).pack(side="left", padx=5)
    ttk.Label(adapt, text="Profundidade").pack(side="left")
    ttk.Entry(adapt, textvariable=depth, width=4).pack(side="left", padx=5)
    base_options = DEFAULT_BASE
    logo_path: str | None = DEFAULT_LOGO_PATH

    def configure_base() -> None:
        nonlocal base_options, logo_path
        base_options, logo_path = _edit_base(root, base_options, logo_path)

    ttk.Button(form, text="Configurar base MDF…", command=configure_base).grid(
        row=8, column=1, sticky="e", pady=(8, 0)
    )

    def read_settings() -> ProjectSettings | None:
        z_limits = height_limits_field.get().strip()
        try:
            return ProjectSettings(
                equation=equation.get().strip(),
                x_range=parse_range(x_limits.get(), "X"),
                y_range=parse_range(y_limits.get(), "Y"),
                base_thickness=float(thickness.get()),
                num_points=int(resolution.get()),
                mdf_thickness=float(mdf_thickness.get()),
                scale=(
                    float(x_scale.get()),
                    float(y_scale.get()),
                    float(z_scale.get()),
                ),
                height_limits=parse_range(z_limits, "Z") if z_limits else None,
                axis_intervals=read_axis_intervals(),
                fittings=_read_fittings(
                    use_fittings.get(),
                    pin_diameter.get(),
                    clearance.get(),
                    pin_height.get(),
                    edge_offset.get(),
                ),
                base_options=base_options,
                logo_dxf_path=logo_path,
                adaptive=_read_adaptive(error_mm.get(), depth.get()),
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=root)
            return None

    def restore(settings: ProjectSettings) -> None:
        nonlocal base_options, logo_path
        equation.set(settings.equation)
        x_limits.set(_position_text(settings.x_range))
        y_limits.set(_position_text(settings.y_range))
        thickness.set(str(settings.base_thickness))
        resolution.set(str(settings.num_points))
        mdf_thickness.set(str(settings.mdf_thickness))
        height_limits_field.set(_position_text(settings.height_limits))
        for field, factor in zip(
            (x_scale, y_scale, z_scale), settings.scale, strict=True
        ):
            field.set(str(factor))
        fitting = settings.fittings or defaults
        use_fittings.set(settings.fittings is not None)
        pin_diameter.set(str(fitting.pin_diameter))
        clearance.set(str(fitting.diametral_clearance))
        pin_height.set("" if fitting.pin_height is None else str(fitting.pin_height))
        edge_offset.set(str(fitting.edge_offset))
        toggle_fittings()
        restore_axes(settings.axis_intervals)
        error_mm.set(
            "" if settings.adaptive is None else str(settings.adaptive.error_mm)
        )
        depth.set(
            "7" if settings.adaptive is None else str(settings.adaptive.max_depth)
        )
        base_options, logo_path = settings.base_options, settings.logo_dxf_path

    return form, read_settings, restore


def _project_actions(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
) -> None:
    actions = ttk.Frame(root, padding=(16, 8, 16, 12))
    actions.grid(row=1, column=0, sticky="ew")
    previewed: tuple[ProjectSettings, ProjectGeometry] | None = None
    status = tk.StringVar()

    def finish() -> None:
        preview_button.state(["!disabled"])
        export_button.state(["!disabled"])

    def show_error(error: Exception) -> None:
        status.set("Falha na geração.")
        messagebox.showerror("Erro na geração", str(error), parent=root)

    def preview() -> None:
        settings = read_settings()
        if settings is None:
            return
        preview_button.state(["disabled"])
        export_button.state(["disabled"])
        status.set("Gerando pré-visualização…")

        def show(result: tuple[ProjectGeometry, AssemblyGeometry]) -> None:
            nonlocal previewed
            project, scene = result
            cast(Callable[[ttk.Frame], object], notebook.select)(viewport)
            root.update_idletasks()
            viewport.show(scene)
            previewed = settings, project
            status.set(project.measurements)

        job = executor.submit(_prepare_preview, settings)
        _wait_for_job(root, job, show, show_error, finish)

    def export() -> None:
        settings = read_settings()
        if settings is None:
            return
        preview_button.state(["disabled"])
        export_button.state(["disabled"])
        status.set("Exportando STL e DXF…")

        job = executor.submit(_export_project, settings, previewed)
        _wait_for_job(root, job, partial(_show_saved, status), show_error, finish)

    preview_button = ttk.Button(actions, text="Pré-visualizar", command=preview)
    preview_button.grid(row=0, column=0, sticky="w", padx=(0, 8))
    export_button = ttk.Button(actions, text="Exportar STL e DXF", command=export)
    export_button.grid(row=0, column=1, sticky="w")
    ttk.Label(actions, textvariable=status, wraplength=440).grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(6, 0)
    )


def _open_project(root: tk.Tk, restore: Callable[[ProjectSettings], None]) -> None:
    filename = filedialog.askopenfilename(
        parent=root, filetypes=[("Projeto Math2STL", "*.json")]
    )
    if filename:
        try:
            settings = load_project_file(Path(filename))
        except ValueError as error:
            messagebox.showerror("Erro ao abrir projeto", str(error), parent=root)
        else:
            restore(settings)


def _open_contours(
    root: tk.Tk,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
) -> None:
    settings = read_settings()
    if settings is None:
        return

    def export(path: Path, interval: float, on_base: bool, labels: bool) -> None:
        job = executor.submit(
            export_project_contours,
            settings,
            path,
            interval,
            on_base=on_base,
            labels=labels,
        )
        _wait_for_job(
            root,
            job,
            lambda _: messagebox.showinfo(
                "Curvas de nível", f"Arquivo salvo em {path}", parent=root
            ),
            lambda error: messagebox.showerror(
                "Erro nas curvas de nível", str(error), parent=root
            ),
            lambda: None,
        )

    contour_dialog(root, export)


def _show_tab_meshes(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    meshes: tuple[pv.PolyData | None, ...],
    *,
    select: bool,
) -> None:
    if select:
        cast(Callable[[ttk.Frame], object], notebook.select)(viewport)
    root.update_idletasks()
    viewport.show_meshes(meshes)


def _analysis_error(
    root: tk.Tk,
    viewport: AssemblyViewport,
    title: str,
    automatic: bool,
    error: Exception,
) -> None:
    viewport.set_message(str(error))
    if not automatic:
        messagebox.showerror(title, str(error), parent=root)


def _open_section(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
    *,
    automatic: bool = False,
) -> None:
    settings = read_settings()
    if settings is None:
        viewport.set_message("Revise os campos na aba Configuração.")
        return

    def run(plane: SectionPlane, path: Path | None) -> None:
        viewport.preview_requested = True
        viewport.set_message("Calculando a seção…")

        def prepare() -> tuple[tuple[pv.PolyData | None, ...], bool]:
            section = cross_section(settings, plane)
            if path is not None:
                section.drawing().saveas(path)
            return (
                (section.surface, section.plane, section.profile_mesh),
                bool(section.paths or len(section.contacts)),
            )

        def show(result: tuple[tuple[pv.PolyData | None, ...], bool]) -> None:
            meshes, has_section = result
            _show_tab_meshes(root, notebook, viewport, meshes, select=not automatic)
            viewport.set_message(
                f"{plane.a:g}x + {plane.b:g}y + {plane.c:g}z = {plane.offset:g}"
                if has_section
                else "O plano não intercepta a superfície amostrada."
            )
            if path is not None:
                messagebox.showinfo(
                    "Seção transversal", f"Arquivo salvo em {path}", parent=root
                )

        _wait_for_job(
            root,
            executor.submit(prepare),
            show,
            partial(_analysis_error, root, viewport, "Erro na seção", automatic),
            lambda: None,
        )

    if automatic:
        low, high = settings.x_range
        run(SectionPlane(1, 0, 0, low / 2 + high / 2), None)
    else:
        section_dialog(root, run)


def _run_surface_job(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    executor: ThreadPoolExecutor,
    build: Callable[[], ProjectGeometry],
    *,
    export: bool,
) -> None:
    def prepare() -> tuple[AssemblyGeometry, str]:
        project = build()
        scene = project.assembly()
        if export:
            path = project.save()
            message = project.measurements + f"\nArquivos salvos em {path.resolve()}"
        else:
            message = project.measurements
        return scene, message

    def show(result: tuple[AssemblyGeometry, str]) -> None:
        scene, message = result
        cast(Callable[[ttk.Frame], object], notebook.select)(viewport)
        root.update_idletasks()
        viewport.show(scene)
        messagebox.showinfo("Superfície", message, parent=root)

    _wait_for_job(
        root,
        executor.submit(prepare),
        show,
        lambda error: messagebox.showerror(
            "Erro na superfície", str(error), parent=root
        ),
        lambda: None,
    )


def _surface_options(
    settings: ProjectSettings, *, with_base: bool
) -> SurfaceOutputOptions:
    return SurfaceOutputOptions(
        scale=settings.scale,
        with_base=with_base,
        fittings=settings.fittings,
        mdf_thickness=settings.mdf_thickness,
        base_options=settings.base_options,
        logo=settings.logo_dxf_path,
    )


def _open_parametric(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
) -> None:
    settings = read_settings()
    if settings is None:
        return

    def run(spec: ParametricSurface, with_base: bool, export: bool) -> None:
        options = _surface_options(settings, with_base=with_base)
        _run_surface_job(
            root,
            notebook,
            viewport,
            executor,
            partial(build_parametric_project, spec, options),
            export=export,
        )

    parametric_dialog(root, run)


def _open_implicit(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
) -> None:
    settings = read_settings()
    if settings is None:
        return

    def run(spec: ImplicitSurface, with_base: bool, export: bool) -> None:
        options = _surface_options(settings, with_base=with_base)
        _run_surface_job(
            root,
            notebook,
            viewport,
            executor,
            partial(build_implicit_project, spec, options),
            export=export,
        )

    implicit_dialog(root, run)


def _open_analysis(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    read_settings: Callable[[], ProjectSettings | None],
    executor: ThreadPoolExecutor,
    *,
    automatic: bool = False,
) -> None:
    settings = read_settings()
    if settings is None:
        viewport.set_message("Revise os campos na aba Configuração.")
        return
    point = None
    if not automatic:
        value = simpledialog.askstring(
            "Análise da superfície",
            "Ponto do plano tangente (X, Y; vazio para omitir):",
            parent=root,
        )
        if value is None:
            return
        try:
            point = _read_position(value, "o ponto de tangência")
        except ValueError as error:
            messagebox.showerror("Erro na análise", str(error), parent=root)
            return

    _run_analysis(
        root, notebook, viewport, executor, settings, point, automatic=automatic
    )


def _run_analysis(
    root: tk.Tk,
    notebook: ttk.Notebook,
    viewport: AssemblyViewport,
    executor: ThreadPoolExecutor,
    settings: ProjectSettings,
    point: tuple[float, float] | None,
    *,
    automatic: bool,
) -> None:
    viewport.preview_requested = True
    viewport.set_message("Analisando a superfície…")

    def prepare() -> tuple[tuple[pv.PolyData | None, ...], str, str]:
        result = analyze_surface(settings, point)
        status = f"{len(result.points)} ponto(s) crítico(s) ({result.method})."
        return analysis_meshes(settings, result), status, result.report()

    def show(result: tuple[tuple[pv.PolyData | None, ...], str, str]) -> None:
        meshes, status, report = result
        _show_tab_meshes(root, notebook, viewport, meshes, select=not automatic)
        viewport.set_message(status)
        if not automatic:
            messagebox.showinfo("Análise da superfície", report, parent=root)

    _wait_for_job(
        root,
        executor.submit(prepare),
        show,
        partial(_analysis_error, root, viewport, "Erro na análise", automatic),
        lambda: None,
    )


def _load_analysis_tabs(
    notebook: ttk.Notebook,
    entries: tuple[tuple[AssemblyViewport, Callable[[], None]], ...],
) -> None:
    by_name = {str(view): (view, load) for view, load in entries}

    def on_tab_changed(_event: object) -> None:
        selected = by_name.get(str(cast(Callable[[], object], notebook.select)()))
        if selected is None:
            return
        view, load = selected
        if not view.preview_requested:
            view.preview_requested = True
            load()

    notebook.bind("<<NotebookTabChanged>>", on_tab_changed, add="+")


def _project_menu(
    root: tk.Tk,
    read_settings: Callable[[], ProjectSettings | None],
    restore: Callable[[ProjectSettings], None],
    executor: ThreadPoolExecutor,
    open_section: Callable[[], None],
    open_parametric: Callable[[], None],
    open_implicit: Callable[[], None],
    open_analysis: Callable[[], None],
) -> None:
    filetypes = [("Projeto Math2STL", "*.json")]
    menu = tk.Menu(root)
    project = tk.Menu(menu, tearoff=False)

    def save_file() -> None:
        settings = read_settings()
        if settings is None:
            return
        filename = filedialog.asksaveasfilename(
            parent=root,
            filetypes=filetypes,
            defaultextension=".json",
        )
        if filename:
            try:
                save_project_file(Path(filename), settings)
            except (OSError, ValueError) as error:
                messagebox.showerror("Erro ao salvar projeto", str(error), parent=root)

    project.add_command(
        label="Abrir projeto…", command=partial(_open_project, root, restore)
    )
    project.add_command(label="Salvar projeto…", command=save_file)
    project.add_separator()
    project.add_command(
        label="Exportar curvas de nível…",
        command=partial(_open_contours, root, read_settings, executor),
    )
    project.add_command(label="Seção transversal…", command=open_section)
    project.add_command(label="Superfície paramétrica…", command=open_parametric)
    project.add_command(label="Superfície implícita…", command=open_implicit)
    project.add_command(label="Analisar superfície…", command=open_analysis)
    menu.add_cascade(label="Projeto", menu=project)
    root.configure(menu=menu)


def main() -> None:
    root = tk.Tk()
    root.title("math2stl")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    root.geometry("800x690")
    root.minsize(510, 600)

    notebook = ttk.Notebook(root)
    notebook.grid(row=0, column=0, sticky="nsew")
    form, read_settings, restore_settings = _project_form(root, notebook)
    viewport = AssemblyViewport(notebook)
    notebook.add(form, text="Configuração")
    notebook.add(viewport, text="Visualização 3D")
    section_view = AssemblyViewport(
        notebook,
        components=(
            ("Superfície", "#4a90e2"),
            ("Plano", "#f6c453"),
            ("Perfil", "#b71532"),
        ),
        opacities=(1.0, 0.35, 1.0),
    )
    notebook.add(section_view, text="Seção transversal")
    analysis_view = AssemblyViewport(
        notebook,
        components=(
            ("Superfície", "#4a90e2"),
            ("Plano tangente", "#f6c453"),
            ("Pontos", "#b71532"),
        ),
        opacities=(1.0, 0.35, 1.0),
    )
    notebook.add(analysis_view, text="Análise")

    def open_settings(settings: ProjectSettings) -> None:
        restore_settings(settings)
        cast(Callable[[ttk.Frame], object], notebook.select)(form)

    def close() -> None:
        viewport.close()
        section_view.close()
        analysis_view.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    with ThreadPoolExecutor(max_workers=1) as executor:
        open_section = partial(
            _open_section, root, notebook, section_view, read_settings, executor
        )
        open_analysis = partial(
            _open_analysis, root, notebook, analysis_view, read_settings, executor
        )
        ttk.Button(section_view, text="Configurar seção…", command=open_section).grid(
            row=4, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Button(
            analysis_view, text="Analisar superfície…", command=open_analysis
        ).grid(row=4, column=0, sticky="w", pady=(4, 0))
        _load_analysis_tabs(
            notebook,
            (
                (section_view, partial(open_section, automatic=True)),
                (analysis_view, partial(open_analysis, automatic=True)),
            ),
        )
        _project_menu(
            root,
            read_settings,
            open_settings,
            executor,
            open_section,
            partial(
                _open_parametric, root, notebook, viewport, read_settings, executor
            ),
            partial(_open_implicit, root, notebook, viewport, read_settings, executor),
            open_analysis,
        )
        _project_actions(root, notebook, viewport, read_settings, executor)
        root.mainloop()


if __name__ == "__main__":
    main()
