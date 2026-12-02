import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def contour_dialog(
    root: tk.Tk, export: Callable[[Path, float, bool, bool], None]
) -> None:
    window = tk.Toplevel(root)
    window.title("Exportar curvas de nível")
    window.transient(root)
    form = ttk.Frame(window, padding=16)
    form.grid(sticky="nsew")
    interval = tk.StringVar(value="1")
    on_base = tk.BooleanVar()
    labels = tk.BooleanVar()
    ttk.Label(form, text="Intervalo em unidades matemáticas").grid(row=0, column=0)
    ttk.Entry(form, textvariable=interval, width=10).grid(row=0, column=1, padx=(8, 0))
    for row, (title, value) in enumerate(
        (("Placa separada", False), ("Base MDF", True)), 1
    ):
        ttk.Radiobutton(form, text=title, variable=on_base, value=value).grid(
            row=row, column=0, sticky="w"
        )
    ttk.Checkbutton(form, text="Gravar rótulos de elevação", variable=labels).grid(
        row=3, column=0, sticky="w"
    )

    def save() -> None:
        try:
            step = float(interval.get())
        except ValueError:
            messagebox.showerror(
                "Intervalo inválido", "Informe um número.", parent=window
            )
            return
        filename = filedialog.asksaveasfilename(
            parent=window,
            defaultextension=".dxf",
            filetypes=[("DXF", "*.dxf")],
        )
        if filename:
            export(Path(filename), step, on_base.get(), labels.get())
            window.destroy()

    ttk.Button(form, text="Exportar DXF…", command=save).grid(
        row=4, column=1, pady=(8, 0)
    )
    window.grab_set()
