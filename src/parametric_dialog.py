import tkinter as tk
from collections.abc import Callable
from math import pi
from tkinter import messagebox, ttk

from src.main import parse_range
from src.parametric import ParametricSurface


def parametric_dialog(
    root: tk.Tk, run: Callable[[ParametricSurface, bool, bool], None]
) -> None:
    window = tk.Toplevel(root)
    window.title("Superfície paramétrica")
    window.transient(root)
    form = ttk.Frame(window, padding=16)
    form.grid(sticky="nsew")
    form.columnconfigure(1, weight=1)
    labels = (
        "X(u,v)",
        "Y(u,v)",
        "Z(u,v)",
        "Domínio U (mín, máx)",
        "Domínio V (mín, máx)",
        "Amostras U",
        "Amostras V",
        "Espessura mínima (mm, opcional)",
    )
    defaults = (
        "20*sin(u)*cos(v)",
        "20*sin(u)*sin(v)",
        "20*cos(u)",
        f"0, {pi}",
        f"0, {2 * pi}",
        "64",
        "96",
        "",
    )
    fields = [tk.StringVar(value=value) for value in defaults]
    for row, (label, field) in enumerate(zip(labels, fields, strict=True)):
        ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(form, textvariable=field, width=28).grid(
            row=row, column=1, sticky="ew", pady=2
        )
    u_periodic, v_periodic, with_base = (
        tk.BooleanVar(value=value) for value in (False, True, False)
    )
    for row, (label, flag) in enumerate(
        (
            ("Costura periódica U", u_periodic),
            ("Costura periódica V", v_periodic),
            ("Gerar base MDF", with_base),
        ),
        start=len(labels),
    ):
        ttk.Checkbutton(form, text=label, variable=flag).grid(
            row=row, column=0, sticky="w"
        )
    ttk.Label(form, text="Escala, base e encaixes usam a aba Configuração.").grid(
        row=11, column=0, columnspan=2, sticky="w", pady=(8, 0)
    )

    def submit(*, export: bool) -> None:
        x, y, z, u, v, nu, nv, thickness = (field.get().strip() for field in fields)
        try:
            spec = ParametricSurface(
                (x, y, z),
                parse_range(u, "U"),
                parse_range(v, "V"),
                (int(nu), int(nv)),
                (u_periodic.get(), v_periodic.get()),
                float(thickness) if thickness else None,
            )
        except ValueError as error:
            messagebox.showerror("Campos inválidos", str(error), parent=window)
            return
        run(spec, with_base.get(), export)
        window.destroy()

    ttk.Button(form, text="Visualizar", command=lambda: submit(export=False)).grid(
        row=12, column=0, sticky="w", pady=(8, 0)
    )
    ttk.Button(form, text="Exportar", command=lambda: submit(export=True)).grid(
        row=12, column=1, sticky="e", pady=(8, 0)
    )
    window.grab_set()
