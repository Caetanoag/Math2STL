from __future__ import annotations

import tkinter as tk
from functools import partial
from tkinter import ttk

import pyvista as pv

from src.main import AssemblyGeometry

COMPONENTS = (
    ("Modelo 3D", "#4a90e2"),
    ("Base MDF", "#c19a6b"),
    ("Gravações", "#3b2615"),
)


class AssemblyViewport(ttk.Frame):
    """Display VTK's offscreen render in Tk without a second native window."""

    def __init__(
        self,
        parent: ttk.Notebook,
        components: tuple[tuple[str, str], ...] = COMPONENTS,
        opacities: tuple[float, ...] = (1.0, 1.0, 1.0),
    ) -> None:
        super().__init__(parent, padding=12)
        self._components = components
        self._opacities = opacities
        self._plotter: pv.Plotter | None = None
        self._bounds: tuple[float, ...] | None = None
        self._actors: dict[str, pv.Actor] = {}
        self._visible: dict[str, tk.BooleanVar] = {}
        self._toggles: dict[str, ttk.Checkbutton] = {}
        self._image: tk.PhotoImage | None = None
        self._drag_at: tuple[int, int] | None = None
        self._render_id: str | None = None
        self.preview_requested = False
        self._message = tk.StringVar()

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._canvas = tk.Canvas(self, background="#edf2f8", highlightthickness=0)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._frame = self._canvas.create_image(0, 0, anchor="nw")
        self._canvas.bind("<Configure>", self._queue_render)
        self._canvas.bind("<ButtonPress-1>", self._start_drag)
        self._canvas.bind("<B1-Motion>", self._rotate)
        self._canvas.bind("<MouseWheel>", self._wheel)
        self._canvas.bind("<Button-4>", partial(self._zoom, 1.15))
        self._canvas.bind("<Button-5>", partial(self._zoom, 1 / 1.15))

        controls = ttk.Frame(self)
        controls.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        for label, _ in self._components:
            enabled = tk.BooleanVar(value=True)
            toggle = ttk.Checkbutton(
                controls,
                text=label,
                variable=enabled,
                command=partial(self._toggle, label),
                state="disabled",
            )
            toggle.pack(side="left", padx=(0, 8))
            self._visible[label] = enabled
            self._toggles[label] = toggle
        self._reset = ttk.Button(
            controls,
            text="Restaurar câmera",
            command=self._reset_camera,
            state="disabled",
        )
        self._reset.pack(side="right")
        ttk.Label(self, text="Arraste para girar. Role para ajustar o zoom.").grid(
            row=2, column=0, sticky="w", pady=(4, 0)
        )

        self._message_label = ttk.Label(
            self, textvariable=self._message, wraplength=475
        )
        self._message_label.grid(row=3, column=0, sticky="w")
        self._message_label.grid_remove()

    def set_message(self, message: str) -> None:
        self._message.set(message)
        self._message_label.grid()

    def show(self, scene: AssemblyGeometry) -> None:
        self.show_meshes((scene.model, scene.board, scene.engravings))

    def show_meshes(self, meshes: tuple[pv.PolyData | None, ...]) -> None:
        if self._plotter is None:
            self._plotter = pv.Plotter(off_screen=True)
            self._plotter.renderer.set_background("#edf2f8")
        plotter = self._plotter
        plotter.renderer.clear_actors()
        self._actors.clear()
        for (label, color), mesh, opacity in zip(
            self._components, meshes, self._opacities, strict=True
        ):
            if mesh is None or not mesh.n_points:
                self._toggles[label].state(["disabled"])
                continue
            self._actors[label] = plotter.add_mesh(
                mesh,
                color=color,
                opacity=opacity,
                line_width=3,
                point_size=9,
                render=False,
            )
            self._toggles[label].state(["!disabled"])
        self._bounds = tuple(plotter.bounds)
        for label, actor in self._actors.items():
            actor.visibility = self._visible[label].get()
        self._reset.state(["!disabled"])
        self._set_default_camera()
        if self._render_id is not None:
            self.after_cancel(self._render_id)
        self._render()

    def close(self) -> None:
        if self._render_id is not None:
            self.after_cancel(self._render_id)
            self._render_id = None
        if self._plotter is not None:
            self._plotter.close()
            self._plotter = None

    def _queue_render(self, _event: tk.Event[tk.Canvas] | None = None) -> None:
        if self._plotter is not None and self._render_id is None:
            self._render_id = self.after(20, self._render)

    def _render(self) -> None:
        self._render_id = None
        plotter = self._plotter
        if plotter is None:
            return

        width, height = self._canvas.winfo_width(), self._canvas.winfo_height()
        if min(width, height) < 2:
            return
        if tuple(plotter.window_size) != (width, height):
            plotter.window_size = (width, height)
        plotter.render()
        frame = plotter.screenshot(return_img=True, transparent_background=False)
        if frame is None:
            raise RuntimeError("Não foi possível renderizar a montagem.")
        data = f"P6\n{width} {height}\n255\n".encode() + frame.tobytes()
        if self._image is None:
            self._image = tk.PhotoImage(master=self._canvas, data=data, format="PPM")
            self._canvas.itemconfigure(self._frame, image=self._image)
        else:
            self._image.configure(data=data, format="PPM")

    def _start_drag(self, event: tk.Event[tk.Canvas]) -> None:
        self._drag_at = (event.x, event.y)

    def _rotate(self, event: tk.Event[tk.Canvas]) -> None:
        if self._plotter is None or self._drag_at is None:
            return
        x, y = self._drag_at
        self._drag_at = (event.x, event.y)
        camera = self._plotter.camera
        camera.Azimuth((x - event.x) * 0.5)
        camera.Elevation((event.y - y) * 0.5)
        camera.OrthogonalizeViewUp()
        self._queue_render()

    def _wheel(self, event: tk.Event[tk.Canvas]) -> None:
        if event.delta:
            self._zoom(1.15 if event.delta > 0 else 1 / 1.15)

    def _zoom(self, factor: float, _event: tk.Event[tk.Canvas] | None = None) -> None:
        if self._plotter is not None:
            camera = self._plotter.camera
            camera.view_angle = min(100.0, max(5.0, camera.view_angle / factor))
            self._queue_render()

    def _reset_camera(self) -> None:
        self._set_default_camera()
        self._queue_render()

    def _set_default_camera(self) -> None:
        if self._plotter is not None:
            self._plotter.window_size = (
                max(self._canvas.winfo_width(), 2),
                max(self._canvas.winfo_height(), 2),
            )
            self._plotter.camera.view_angle = 30
            self._plotter.renderer.view_isometric(render=False, bounds=self._bounds)

    def _toggle(self, label: str) -> None:
        self._actors[label].visibility = self._visible[label].get()
        self._queue_render()
