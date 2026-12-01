import tkinter as tk
from math import isfinite
from tkinter import messagebox, ttk

from src.main import generate_project_files, parse_range


def main() -> None:
    root = tk.Tk()
    root.title("math2stl")
    root.columnconfigure(0, weight=1)

    form = ttk.Frame(root, padding=16)
    form.grid(sticky="ew")
    form.columnconfigure(1, weight=1)

    equation = tk.StringVar(value="f(x, y) = 4 * sin(x/4) * cos(y/4)")
    x_limits = tk.StringVar(value="-20, 20")
    y_limits = tk.StringVar(value="-20, 20")
    thickness = tk.StringVar(value="2.0")
    resolution = tk.StringVar(value="250")
    preview = tk.BooleanVar(value=True)
    status = tk.StringVar()

    fields = (
        ("Equação", equation),
        ("Intervalo X (mín, máx em mm)", x_limits),
        ("Intervalo Y (mín, máx em mm)", y_limits),
        ("Espessura da base (mm)", thickness),
        ("Resolução (pontos por eixo)", resolution),
    )
    for row, (label, value) in enumerate(fields):
        ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(form, textvariable=value, width=36).grid(
            row=row, column=1, sticky="ew", pady=3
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
            )
        except Exception as error:
            status.set("Falha ao concluir a geração.")
            messagebox.showerror("Erro na geração", str(error), parent=root)
        else:
            status.set(f"Arquivos salvos em {output_dir.resolve()}")
        finally:
            generate_button.state(["!disabled"])

    ttk.Checkbutton(form, text="Abrir pré-visualização 3D", variable=preview).grid(
        row=5, column=0, sticky="w", pady=(10, 0)
    )
    generate_button = ttk.Button(form, text="Gerar STL e DXF", command=generate)
    generate_button.grid(row=5, column=1, sticky="e", pady=(10, 0))
    ttk.Label(form, textvariable=status, wraplength=400).grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(10, 0)
    )

    root.mainloop()


if __name__ == "__main__":
    main()
