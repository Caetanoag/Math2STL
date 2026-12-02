import tkinter as tk
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import cast

from src.base_layout import BaseOptions
from src.dxf_exporter import DEFAULT_MDF_THICKNESS
from src.main import (
    DEFAULT_BASE,
    DEFAULT_LOGO_PATH,
    AssemblyGeometry,
    FittingOptions,
    ProjectGeometry,
    ProjectSettings,
    build_project,
    parse_range,
)
from src.stl_exporter import UNIT_SCALE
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
    on_success: Callable[[Result], None],
    on_error: Callable[[Exception], None],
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
) -> tuple[ttk.Frame, Callable[[], tuple[float, float] | None]]:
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

    return axes_form, read_axis_intervals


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


def _edit_base(root: tk.Tk, options: BaseOptions, logo: str) -> tuple[BaseOptions, str]:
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
    logo_path = tk.StringVar(value=logo)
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
        logo = logo_path.get().strip()
        window.destroy()

    ttk.Button(form, text="Selecionar DXF…", command=choose_logo).grid(
        row=5, column=2, padx=(8, 0)
    )
    ttk.Button(form, text="Aplicar", command=save).grid(row=11, column=1, sticky="e")
    window.grab_set()
    root.wait_window(window)
    return options, logo


def _project_form(
    root: tk.Tk,
    notebook: ttk.Notebook,
) -> tuple[ttk.Frame, Callable[[], ProjectSettings | None]]:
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

    axes_form, read_axis_intervals = _axes_controls(form)
    axes_form.grid(row=10, column=0, columnspan=2, sticky="w", pady=(8, 0))

    base_options = DEFAULT_BASE
    logo_path = ""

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
                logo_dxf_path=logo_path or DEFAULT_LOGO_PATH,
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=root)
            return None

    return form, read_settings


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


def main() -> None:
    root = tk.Tk()
    root.title("math2stl")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    root.geometry("800x690")
    root.minsize(510, 600)

    notebook = ttk.Notebook(root)
    notebook.grid(row=0, column=0, sticky="nsew")
    form, read_settings = _project_form(root, notebook)
    viewport = AssemblyViewport(notebook)
    notebook.add(form, text="Configuração")
    notebook.add(viewport, text="Visualização 3D")

    def close() -> None:
        viewport.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    with ThreadPoolExecutor(max_workers=1) as executor:
        _project_actions(root, notebook, viewport, read_settings, executor)
        root.mainloop()


if __name__ == "__main__":
    main()
