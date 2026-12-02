import tkinter as tk
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from math import isfinite
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.base_layout import BaseOptions
from src.dxf_exporter import DEFAULT_MDF_THICKNESS
from src.main import (
    DEFAULT_BASE,
    DEFAULT_LOGO_PATH,
    FittingOptions,
    generate_project_files,
    parse_range,
)
from src.stl_exporter import UNIT_SCALE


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


def _wait_for_export(
    root: tk.Tk, result: Future[Path], on_done: Callable[[Future[Path]], None]
) -> None:
    if result.done():
        on_done(result)
    else:
        root.after(50, _wait_for_export, root, result, on_done)


def _finish_generation(
    button: ttk.Button,
    status: tk.StringVar,
    previews: list[Callable[[], None]],
    measurements: list[str],
    result: Future[Path],
) -> None:
    try:
        output_dir = result.result()
        saved = f"Arquivos salvos em {output_dir.resolve()}"
        status.set("\n".join((saved, *measurements)))
        for show in previews:
            show()
    except Exception as error:
        status.set("Falha ao concluir a geração.")
        messagebox.showerror(
            "Erro na geração", str(error), parent=button.winfo_toplevel()
        )
    finally:
        button.state(["!disabled"])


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


def main() -> None:
    root = tk.Tk()
    root.title("math2stl")
    root.columnconfigure(0, weight=1)

    form = ttk.Frame(root, padding=16)
    form.grid(sticky="ew")

    equation = tk.StringVar(value="f(x, y) = 4 * sin(x/4) * cos(y/4)")
    x_limits = tk.StringVar(value="-20, 20")
    y_limits = tk.StringVar(value="-20, 20")
    thickness = tk.StringVar(value="2.0")
    resolution = tk.StringVar(value="250")
    mdf_thickness = tk.StringVar(value=str(DEFAULT_MDF_THICKNESS))
    height_limits_field = tk.StringVar()
    preview = tk.BooleanVar(value=True)
    status = tk.StringVar()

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

    def generate() -> None:
        status.set("")
        try:
            x_range = parse_range(x_limits.get(), "X")
            y_range = parse_range(y_limits.get(), "Y")
            base_thickness = float(thickness.get())
            if not isfinite(base_thickness) or base_thickness <= 0:
                raise ValueError("A espessura deve ser um número positivo e finito.")

            num_points = int(resolution.get())
            if num_points < 2:
                raise ValueError("Informe pelo menos 2 pontos por eixo.")

            mdf_mm = float(mdf_thickness.get())
            scale = (float(x_scale.get()), float(y_scale.get()), float(z_scale.get()))
            z_limits = height_limits_field.get().strip()
            height_limits = parse_range(z_limits, "Z") if z_limits else None
            axis_intervals = read_axis_intervals()
            fittings = _read_fittings(
                use_fittings.get(),
                pin_diameter.get(),
                clearance.get(),
                pin_height.get(),
                edge_offset.get(),
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=root)
            return

        generate_button.state(["disabled"])
        status.set("Gerando arquivos…")
        previews: list[Callable[[], None]] = []
        measurements: list[str] = []
        result = executor.submit(
            generate_project_files,
            equation_str=equation.get().strip(),
            x_range=x_range,
            y_range=y_range,
            num_points=num_points,
            base_thickness=base_thickness,
            preview=preview.get(),
            mdf_thickness=mdf_mm,
            fittings=fittings,
            scale=scale,
            height_limits=height_limits,
            dispatch_preview=previews.append,
            report_measurements=measurements.append,
            axis_intervals=axis_intervals,
            base_options=base_options,
            logo_dxf_path=logo_path or DEFAULT_LOGO_PATH,
        )
        on_done = partial(
            _finish_generation, generate_button, status, previews, measurements
        )
        _wait_for_export(root, result, on_done)

    ttk.Checkbutton(form, text="Abrir pré-visualização 3D", variable=preview).grid(
        row=11, column=0, sticky="w", pady=(10, 0)
    )
    generate_button = ttk.Button(form, text="Gerar STL e DXF", command=generate)
    generate_button.grid(row=11, column=1, sticky="e", pady=(10, 0))
    ttk.Label(form, textvariable=status, wraplength=400).grid(
        row=12, column=0, columnspan=2, sticky="w", pady=(10, 0)
    )

    with ThreadPoolExecutor(max_workers=1) as executor:
        root.mainloop()


if __name__ == "__main__":
    main()
