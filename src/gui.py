import tkinter as tk
from math import isfinite
from tkinter import messagebox, ttk

from src.dxf_exporter import DEFAULT_MDF_THICKNESS
from src.main import FittingOptions, generate_project_files, parse_range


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
    preview = tk.BooleanVar(value=True)
    status = tk.StringVar()

    _add_fields(
        form,
        (
            ("Equação", equation),
            ("Intervalo X (mín, máx em mm)", x_limits),
            ("Intervalo Y (mín, máx em mm)", y_limits),
            ("Espessura da base STL (mm)", thickness),
            ("Resolução (pontos por eixo)", resolution),
            ("Espessura do MDF (mm)", mdf_thickness),
        ),
    )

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
    fitting_form.grid(row=7, column=0, columnspan=2, sticky="ew")
    fitting_form.grid_remove()

    def toggle_fittings() -> None:
        if use_fittings.get():
            fitting_form.grid()
        else:
            fitting_form.grid_remove()

    ttk.Checkbutton(
        form, text="Adicionar encaixes", variable=use_fittings, command=toggle_fittings
    ).grid(row=6, column=0, sticky="w", pady=(8, 0))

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
        root.update_idletasks()
        try:
            output_dir = generate_project_files(
                equation_str=equation.get().strip(),
                x_range=x_range,
                y_range=y_range,
                num_points=num_points,
                base_thickness=base_thickness,
                preview=preview.get(),
                mdf_thickness=mdf_mm,
                fittings=fittings,
            )
            status.set(f"Arquivos salvos em {output_dir.resolve()}")
        except Exception as error:
            status.set("Falha ao concluir a geração.")
            messagebox.showerror("Erro na geração", str(error), parent=root)
        finally:
            generate_button.state(["!disabled"])

    ttk.Checkbutton(form, text="Abrir pré-visualização 3D", variable=preview).grid(
        row=8, column=0, sticky="w", pady=(10, 0)
    )
    generate_button = ttk.Button(form, text="Gerar STL e DXF", command=generate)
    generate_button.grid(row=8, column=1, sticky="e", pady=(10, 0))
    ttk.Label(form, textvariable=status, wraplength=400).grid(
        row=9, column=0, columnspan=2, sticky="w", pady=(10, 0)
    )

    root.mainloop()


if __name__ == "__main__":
    main()
