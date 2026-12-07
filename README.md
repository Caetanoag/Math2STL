<div align="center">

<img src="assets/banner.svg" alt="Math2STL banner" width="100%">

# Math2STL

**From mathematical equations to physical models.**

An open-source desktop and command-line application for mathematical surface modeling, analysis, 3D printing and laser cutting.

[![Release](https://img.shields.io/github/v/release/Caetanoag/Math2STL?label=release)](https://github.com/Caetanoag/Math2STL/releases) [![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![Python](https://img.shields.io/badge/Python-3.12%2B-blue)](https://www.python.org/)

[Download](https://github.com/Caetanoag/Math2STL/releases) · [Features](#features) · [Getting started](#getting-started) · [Documentation](docs/REFERENCE.md)

<img src="assets/mount_with_paraelio_logo.png" alt="Mathematical surface mounted on a custom MDF base" width="900">

</div>

## Overview

Math2STL bridges mathematical visualization and digital fabrication. Define a surface, explore its geometry and generate files for manufacturing a physical model — without manually reconstructing the equation in CAD software.

The application combines an interactive 3D interface, symbolic analysis and a configurable mesh generation pipeline. It is designed for mathematics education, scientific visualization and digital fabrication workflows.

## Features

| Mathematical modeling                      | Digital fabrication                | Surface analysis                            |
| ------------------------------------------ | ---------------------------------- | ------------------------------------------- |
| Explicit, parametric and implicit surfaces | STL solids and DXF layouts         | Symbolic partial derivatives and gradient   |
| Independent domains and axis scales        | Custom MDF bases and mounting pins | Critical points and Hessian classification  |
| Uniform and adaptive meshing               | Equation, logo and axis engraving  | Tangent planes, contours and cross sections |
| Configurable sampling resolution           | Interactive assembly preview       | DXF contour and section export              |

### Mathematical modeling

Define surfaces using three mathematical representations:

| Representation | Example                                            |
| -------------- | -------------------------------------------------- |
| Explicit       | $z=\sin(x)\cos(y)$                                 |
| Parametric     | $(x,y,z)=(20\sin u\cos v,20\sin u\sin v,20\cos u)$ |
| Implicit       | $x^2+y^2+z^2=225$                                  |

Control the sampling domain, resolution and physical scale of each axis. Explicit surfaces also support height clipping and adaptive mesh refinement.

### Digital fabrication

Generate closed STL solids for 3D printing and, where supported by the surface geometry, matching DXF layouts for laser-cut MDF bases.

- Configure mounting pins, hole clearances, base dimensions and corner radii.
- Engrave mathematical notation, coordinate axes, domain labels and custom logos.
- Preview the complete assembly before writing any output files.
- Validate mesh connectivity, orientation, degeneracy and manifold edges before export.

### Mathematical analysis

<p align="center">
  <img src="assets/analysis_view.png" alt="Math2STL mathematical surface analysis interface" width="900">
</p>

Explore explicit surfaces beyond their visual appearance. Math2STL computes symbolic partial derivatives and gradients, searches for stationary points, classifies supported critical points using the Hessian and displays tangent planes at selected coordinates.

### Cross sections and contour maps

<p align="center">
  <img src="assets/transversal_view.png" alt="Interactive cross section of a mathematical surface" width="900">
</p>

Intersect explicit surfaces with arbitrary planes of the form $Ax+By+Cz=D$. Inspect the resulting profiles interactively or export them as DXF geometry. Generate contour maps as separate plates or engrave them directly onto compatible MDF bases.

## Getting started

### Download a binary

Download the archive for your platform from [GitHub Releases](https://github.com/Caetanoag/Math2STL/releases). Python and application dependencies are bundled.

| Platform     | Archive suffix         | Desktop            | CLI            |
| ------------ | ---------------------- | ------------------ | -------------- |
| Linux x86-64 | `linux-x86_64.tar.gz`  | `./math2stl-gui`   | `./math2stl`   |
| Linux ARM64  | `linux-aarch64.tar.gz` | `./math2stl-gui`   | `./math2stl`   |
| Windows x64  | `windows-x86_64.zip`   | `math2stl-gui.exe` | `math2stl.exe` |

Extract the entire archive, keeping `_internal` beside the executables. Linux desktop use requires a graphical session and OpenGL drivers. Release archives can be verified using `SHA256SUMS`.

On Linux, optionally install an application menu entry:

```sh
./math2stl --install-desktop
./math2stl --uninstall-desktop
./math2stl --version
```

`--remove-desktop` is also supported. The shortcut points to the extracted GUI executable; reinstall the shortcut if you move the extracted directory.

### Install from source (Linux)

Requires Python 3.12 or newer, Tkinter and a compatible graphics stack.

```sh
git clone https://github.com/Caetanoag/Math2STL.git
cd Math2STL
python -m venv .venv
source .venv/bin/activate
python -m pip install .
math2stl-gui
```

### Create your first model

1. Enter `f(x, y) = sin(x) * cos(y)` in the desktop interface.
2. Configure the domain, resolution and physical scale.
3. Click **Pré-visualizar** to inspect the assembly.
4. Click **Exportar STL e DXF** to generate the manufacturing files.

Save your configuration through **Projeto → Salvar projeto…** to reproduce the same model later. Project files store the mathematical and manufacturing settings in JSON.

## Command-line interface

The CLI supports interactive generation and reproducible exports from saved project files.

```sh
# Interactive export without opening a preview
math2stl --no-preview

# Regenerate a saved project
math2stl --project model.json --no-preview

# Symbolic analysis and tangent plane
math2stl --project model.json --analyze --tangent-at 1 1

# Export a cross section
math2stl --project model.json --section profile.dxf --section-plane 1 0 0 2

# Export contour lines
math2stl --project model.json --contours plate.dxf --contour-step 2 --contour-labels
```

Use `math2stl --help` for the complete command-line interface. Ordinary exports are stored under `equations/` in the working directory.

## Adaptive meshing

For explicit surfaces, adaptive meshing refines regions according to a configurable vertical tolerance while preserving a closed underside and mounting alignment.

In the following sample benchmark, both adaptive meshes use a tolerance of 0.05 mm. Maximum height error is measured on a separate 257 × 257 reference grid.

| Surface        | Mesh                             | Triangles | Max error (mm) |
| -------------- | -------------------------------- | --------: | -------------: |
| Plane          | Adaptive                         |        12 |              0 |
| Plane          | Uniform, same sampling depth     |    66,560 |              0 |
| Localized peak | Adaptive                         |     7,848 |         0.0162 |
| Localized peak | Uniform, same sampling depth     |    66,560 |         0.0152 |
| Localized peak | Uniform, similar triangle budget |     7,740 |         0.1334 |

Reproduce the benchmark with `python -m benchmarks.adaptive_mesh`.

## Documentation

See the [technical reference](docs/REFERENCE.md) for installation details, CLI options, surface constraints, DXF layers, project files, mesh validation and release procedures.

Numerical sampling can miss small geometric features or stationary points. Manufacturing compatibility depends on the surface geometry, and physical fit depends on the printing and cutting process.

## Development

Install the development tools listed in `requirements-dev.txt` and run:

```sh
python -m unittest discover -s tests
ruff check .
python -m mypy src
```

The project uses Python, Tkinter, PyVista/VTK and Matplotlib MathText. See the technical reference for packaging and release instructions.

## License

Math2STL is distributed under the [MIT License](LICENSE).
