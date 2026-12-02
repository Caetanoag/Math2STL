import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk

from src.implicit import ImplicitSurface
from src.main import parse_range


def implicit_dialog(
    root: tk.Tk, run: Callable[[ImplicitSurface, bool, bool], None]
) -> None:
    window = tk.Toplevel(root)
    window.title("Superfície implícita")
    window.transient(root)
    form = ttk.Frame(window, padding=16)
    form.grid(sticky="nsew")
    form.columnconfigure(1, weight=1)
    labels = (
        "Equação F(x,y,z) = 0",
        "Domínio X",
        "Domínio Y",
        "Domínio Z",
        "Amostras X",
        "Amostras Y",
        "Amostras Z",
    )
    defaults = ("x^2+y^2+z^2=225", "-20, 20", "-20, 20", "-20, 20", "64", "64", "64")
    fields = [tk.StringVar(value=value) for value in defaults]
    for row, (label, field) in enumerate(zip(labels, fields, strict=True)):
        ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(form, textvariable=field, width=28).grid(row=row, column=1, pady=2)
    with_base = tk.BooleanVar()
    ttk.Checkbutton(form, text="Gerar base MDF", variable=with_base).grid(
        row=7, column=0, columnspan=2, sticky="w"
    )
    ttk.Label(form, text="Base e encaixes requerem uma região plana de apoio.").grid(
        row=8, column=0, columnspan=2, sticky="w", pady=(8, 0)
    )

    def submit(*, export: bool) -> None:
        expression, x, y, z, nx, ny, nz = (field.get().strip() for field in fields)
        try:
            spec = ImplicitSurface(
                expression,
                parse_range(x, "X"),
                parse_range(y, "Y"),
                parse_range(z, "Z"),
                (int(nx), int(ny), int(nz)),
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=window)
            return
        run(spec, with_base.get(), export)
        window.destroy()

    ttk.Button(form, text="Visualizar", command=lambda: submit(export=False)).grid(
        row=9, column=0, sticky="w", pady=(8, 0)
    )
    ttk.Button(form, text="Exportar", command=lambda: submit(export=True)).grid(
        row=9, column=1, sticky="e", pady=(8, 0)
    )
    window.grab_set()
