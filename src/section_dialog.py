import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.cross_sections import SectionPlane


def section_dialog(
    root: tk.Tk, run: Callable[[SectionPlane, Path | None], None]
) -> None:
    window = tk.Toplevel(root)
    window.title("Seção transversal")
    window.transient(root)
    form = ttk.Frame(window, padding=16)
    form.grid(sticky="nsew")
    ttk.Label(form, text="Ax + By + Cz = D   (coordenadas matemáticas)").grid(
        row=0, column=0, columnspan=4, pady=(0, 8), sticky="w"
    )
    fields = [tk.StringVar(value=value) for value in ("1", "0", "0", "0")]
    for column, (label, field) in enumerate(zip("ABCD", fields, strict=True)):
        ttk.Label(form, text=label).grid(row=1, column=column)
        ttk.Entry(form, textvariable=field, width=8).grid(row=2, column=column)

    def submit(*, save: bool) -> None:
        try:
            a, b, c, d = (float(field.get()) for field in fields)
            plane = SectionPlane(a, b, c, d)
            plane.normalized()
        except ValueError:
            messagebox.showerror(
                "Plano inválido",
                "Informe coeficientes finitos e um vetor normal não nulo.",
                parent=window,
            )
            return
        path = None
        if save:
            filename = filedialog.asksaveasfilename(
                parent=window, defaultextension=".dxf", filetypes=[("DXF", "*.dxf")]
            )
            if not filename:
                return
            path = Path(filename)
        run(plane, path)
        window.destroy()

    ttk.Button(form, text="Visualizar", command=lambda: submit(save=False)).grid(
        row=3, column=0, columnspan=2, pady=(10, 0), sticky="w"
    )
    ttk.Button(form, text="Exportar DXF…", command=lambda: submit(save=True)).grid(
        row=3, column=2, columnspan=2, pady=(10, 0), sticky="e"
    )
    window.grab_set()
