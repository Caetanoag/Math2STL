# Math2STL — Technical reference

Math2STL turns explicit, parametric, and implicit surfaces into STL solids for
3D printing. It generates DXF layouts for supported MDF bases and previews
the assembly before export. Explicit surfaces also support contour maps,
cross sections, and symbolic analysis.

## Download a binary

Open [GitHub Releases](https://github.com/Caetanoag/Math2STL/releases) and
download the archive for your system. The archives bundle Python and the app's
dependencies.

| System | Archive suffix | GUI | CLI |
| --- | --- | --- | --- |
| Linux x86-64 | `linux-x86_64.tar.gz` | `./math2stl-gui` | `./math2stl` |
| Linux ARM64 | `linux-aarch64.tar.gz` | `./math2stl-gui` | `./math2stl` |
| Windows x64 | `windows-x86_64.zip` | `math2stl-gui.exe` | `math2stl.exe` |

Extract the entire archive and keep `_internal` beside the executables. On
Linux, the GUI requires a desktop session and OpenGL drivers. Each release
includes `SHA256SUMS` for checking the downloads.

On Linux, run `./math2stl --install-desktop` from the extracted directory to
add **Math2STL** to your application menu. The shortcut is installed for your
user and exports go to `\~/equations/` when you start the app from the menu.
Run the install command again if you move the extracted directory. Use
`./math2stl --remove-desktop` to remove the shortcut.

### Publish a version

Set `[project].version` in `pyproject.toml` and push a matching tag on the
release commit, such as `v1.0.0`. The **Binary release** workflow builds on
each target platform and tests the packaged CLI export and desktop preview
before publishing all three archives. Run the workflow manually from the
Actions tab to build downloadable test artifacts without publishing a release.

## Install with Python on Linux

Use Python 3.12 or newer with Tkinter and a graphics stack for PyVista/VTK.
The package is tested on Ubuntu Linux with Python 3.12 and 3.14. On Ubuntu,
the `python3-tk` package provides Tkinter for the system Python.

From a checkout, install the app into a virtual environment.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
math2stl --help
math2stl-gui
```

To install a built distribution instead, use
`python -m pip install ./math2stl-1.0.0-py3-none-any.whl` with the downloaded
wheel. The wheel includes the default DXF logo and desktop launcher template.

Run `math2stl-desktop` from the same environment to add **Math2STL** to your
Linux application menu. The launcher uses that environment's interpreter and
starts in your home directory, so ordinary exports land in
`\~/equations/` when launched from the menu. Run `math2stl-desktop --remove`
to remove the menu entry.

## Desktop interface

Start the installed GUI with `math2stl-gui`. A checkout with the runtime
dependencies installed also supports `python -m src.gui`.

Enter an equation such as `f(x, y) = sin(x) * cos(y)` and click
**Pré-visualizar**. The assembly opens in the **Visualização 3D** tab and is
generated in memory. Drag to rotate, scroll to zoom and click
**Restaurar câmera** to restore the initial view. The checkboxes control the
model, MDF base and engravings independently.

Click **Exportar STL e DXF** to save the files under `equations/`. With the
same settings, export reuses the generated project. Use **Configuração** to
edit the inputs and click **Pré-visualizar** again to refresh the assembly.

### Desktop preview verification

1. Enable **Adicionar encaixes** and **Gravar eixos**, then preview the model.
   The application window should remain responsive during generation.
2. Rotate and zoom the assembly, then restore the camera. Toggle each
   component and check that the other two stay visible.
3. Try `f(x, y) = 1/x` with the default domain. Dismiss the evaluation error,
   correct the equation and preview again.
4. Check that previewing leaves the output directory untouched, then export
   and verify that it contains the STL and DXF.

## Project files

Use **Projeto → Salvar projeto…** to save the current configuration and
**Projeto → Abrir projeto…** to restore it. The version 2 JSON file stores
the equation, domains, resolution, scaling, height limits, dimensions, base
and engraving settings, mounting options, and the adaptive mesh settings.
Version 1 projects load with uniform meshing. STL and DXF geometry is
generated from these settings. Custom logo paths are relative to the JSON
file. Keep the DXF logo at the same relative path when moving the project.
Project files support 2 to 1,000 points per axis and up to 256 KiB of
UTF-8 JSON.

## Terminal and output files

The installed `math2stl` command takes the same options as
`python -m src.main`. Start an interactive export and press Enter at each prompt to use the
defaults. The default equation is `f(x, y) = 4 * sin(x/4) * cos(y/4)`, with
domains from −20 to 20 and 250 sample points per axis.

```sh
python -m src.main --no-preview
```

To regenerate a saved model, replace `model.json` with the path to the
file saved from the desktop app. The project file supplies the model and
manufacturing settings.

```sh
python -m src.main --project model.json --no-preview
```

Run `python -m src.main --help` to see the available options. Ordinary
exports write both files under `equations/equation-<expression>/` in the
current working directory. The STL name includes the function name, and the
DXF name starts with `base_mdf_`. Non-default axis scales, height limits, and
adaptive settings add suffixes to the directory name. Repeated exports to the same path replace
the existing files. Contour and section commands write to the DXF path
you supply.

## Domain and physical scale

The X and Y domains determine where the equation is sampled. The X, Y, and Z
scales are millimeters per mathematical unit. Set all three to the same value to
keep the surface proportions, or set them independently to change the proportions.
The default is 1 mm per unit on every axis. For example, a domain from -4 to 6
with an X scale of 3 produces a 30 mm-wide model.

Use the **Escala (mm por unidade)** fields in the desktop interface or the
`--scale-x`, `--scale-y`, and `--scale-z` command-line options. The MDF guide
follows the physical footprint. Base thickness, pin dimensions, clearances, and
pin offsets are already in millimeters and are independent of these scales.
Exports with custom scales use a scale suffix in their output directory.

## Domain errors and height limits

The exporter checks for real, finite heights at mesh nodes and cell midpoints.
It also checks denominator zero crossings, trigonometric poles, and changes in
discrete functions or `Piecewise` branches. A detected problem stops the export
and reports the mathematical coordinates when available. Branch changes are
rejected conservatively, even when two branches might meet continuously.
The checks are numerical and may miss features smaller than the probe spacing.

The optional **Recorte Z** field or `--height-limits MIN MAX` caps finite heights
in mathematical units before applying the Z scale. Invalid values and detected
discontinuities still stop the export. Clipped exports get a separate directory.
Equations support scalar arithmetic, powers, implicit multiplication, and
standard mathematical functions such as `sin`, `sqrt`, `log`, and `abs` (`Abs`).

## Mounting pins

Select **Adicionar encaixes** in the desktop interface or run the terminal
interface with `python -m src.main --fittings` to add four pins to the STL and
four circular cuts on the DXF layer `CORTE_ENCAIXES`. The defaults are a 4 mm
pin diameter, 0.2 mm diametral clearance, 3 mm MDF thickness, and a 5 mm offset
from each model edge to the nearest pin center. The resulting holes are 4.2 mm
in diameter. Leave the pin height blank to use the MDF thickness.

To override the dimensions from the terminal, use `--pin-diameter`,
`--clearance`, `--mdf-thickness`, `--edge-offset`, or `--pin-height`. All values
are in millimeters.

## Equation engraving

The DXF footer engraves the equation in mathematical notation, including
fractions, superscripts, radicals, and Greek symbols. For example,
`f(theta, phi) = sqrt(theta^2 + phi^2)/8 + pi` uses a stacked fraction, a
radical, superscripts, and Greek letters.

Math2STL renders the equation with Matplotlib's MathText and exports closed
polylines and fills on `GRAVACAO_TEXTO`. It scales the whole expression
uniformly to fit above the domain labels and logo. Notation unsupported by
MathText, such as `Piecewise`, produces a warning and uses the original
equation text as vector outlines. Rendering runs locally without external TeX.

## Coordinate axes

Enable **Gravar eixos** in the desktop form or pass `--axis-ticks 5 2` in
the terminal to engrave X and Y coordinate references on the top and left
margins. Intervals are in mathematical units. The marks follow the physical
model scale, and the labels retain the original domain values. Marks are
placed at multiples of the interval inside each domain. When a domain
contains no multiple, its lower endpoint is marked. Use intervals that
produce at most 200 marks per axis. Labels that would collide or fall outside
their engraving band are omitted. Axis engraving is off by default and uses
the `GRAVACAO_EIXOS` layer when enabled.

## Custom MDF bases

Open **Configurar base MDF…** to change the margin, footer height and corner
radius. The defaults are 12 mm, 34 mm and 4 mm. For example, on a model with
the default 40 mm by 40 mm footprint, the terminal options below select a
custom logo, place the two engraving centers and hide the domain labels:

```sh
python -m src.main --margin 8 --footer-height 24 --corner-radius 3 \\
  --equation-position 26 27 --logo-position 26 13 --logo-dxf my-logo.dxf --no-ranges
```

Positions are measured in millimeters from the lower-left corner of the
DXF. Leave them empty to use automatic footer placement. Disable the
equation, domain labels, logo and placement guide independently (terminal
options `--no-equation`, `--no-ranges`, `--no-logo` and `--no-guide`).
The footer can be zero when no automatic footer engraving is enabled.

Logos must contain planar vector geometry. Lines, polylines, arcs, circles,
ellipses, splines, hatch outlines and single-line text can be used, including
inside blocks. Logo contours are fitted to the engraving area and exported
as polylines, including when the source uses a different DXF layer. Layout
validation checks the full engraving bounds against the rounded cut outline,
mounting holes and other engravings. This can reject artwork with overlapping
bounds even when individual paths are separate.

## Contour lines

Choose **Projeto → Exportar curvas de nível…** and enter the interval between
elevations in mathematical units. Choose a separate plate or a variant of the
MDF base. The base aligns curves with the model footprint and leaves mounting
holes clear. Lift the model to see the engraving. The separate plate has a
5 mm border. Optional elevation labels are omitted where space is insufficient.

The curves approximate the sampled surface and use the project's sampling
resolution and height limits. Levels are multiples of the interval, with a
limit of 200 levels. X and Y scale independently into millimeters.
The DXF uses `GRAVACAO_CURVAS` for paths and `GRAVACAO_COTAS` for labels.
A surface with no distinct contours produces a drawing with the plate or base
geometry.

```sh
python -m src.main --project model.json --contours plate.dxf --contour-step 2 --contour-labels
```

Pass `--contours-on-base` to engrave the MDF base in the selected DXF.

## Cross sections

Open the **Seção transversal** tab to preview a cut at the midpoint of
the X domain. Choose **Configurar seção…** in the tab or
**Projeto → Seção transversal…** to enter a plane `Ax + By + Cz = D` in
mathematical coordinates. For example, enter
`1, 0, 0, 2` for the vertical slice at `x = 2` or `0, 0, 1, 3`
for the horizontal slice at `z = 3`. Choose **Visualizar** to inspect the
surface, translucent plane and profile in the **Seção transversal** tab.
Use the individual visibility controls to isolate the profile.

Choose **Exportar DXF…** to save vector profiles in the plane's own
orthogonal coordinates in millimeters. A vertical cut uses physical height
as its second coordinate. The section follows the sampled top surface.
The `SECAO_PERFIL` layer contains polylines and
`SECAO_PONTOS` contains isolated tangent contacts. Disconnected profiles stay
separate, coplanar regions are represented by their boundary, and empty
sections contain no profile entities.

The intersection uses the triangulated samples of the mathematical surface
and honors the project's height limits and axis scales. Increase resolution
when a small feature or tangent contact falls between samples.

```sh
python -m src.main --project model.json --section profile.dxf --section-plane 1 0 0 2
```

## DXF layers

Select the layers that correspond to each operation in your CAD or laser
software. Layers depend on the export and the options enabled.

| Layers | Content |
| --- | --- |
| `CORTE_EXTERNO`, `CORTE_ENCAIXES` | Outer cut and mounting holes |
| `GUIA_POSICAO` | Model placement guide |
| `GRAVACAO_TEXTO`, `GRAVACAO_LOGO`, `GRAVACAO_EIXOS` | Equation and domain labels, logo, and coordinate axes |
| `GRAVACAO_CURVAS`, `GRAVACAO_COTAS` | Contour paths and elevation labels |
| `SECAO_PERFIL`, `SECAO_PONTOS` | Section profiles and isolated tangent contacts |

## Parametric surfaces

Open **Projeto → Superfície paramétrica…** to enter expressions for `X(u,v)`,
`Y(u,v)`, and `Z(u,v)`. Configure each parameter interval and sample count
independently. Select a periodic seam when the two limits map to the same
curve. The input sample counts include both endpoints. The mesher joins the
seam and merges collapsed poles, as in a sphere.

```sh
python -m src.main --parametric '20*sin(u)*cos(v)' '20*sin(u)*sin(v)' '20*cos(u)' \\
  --periodic-v --uv-samples 65 97 --no-preview
```

Closed surfaces export directly as STL. Use **Gerar base MDF** or
`--surface-base` for an optional board sized to the physical XY bounds.
Open surfaces support a horizontal underside at the requested minimum
thickness below their lowest point. Set **Espessura mínima** or
`--surface-thickness` in millimeters. The XY projection must be a single
convex footprint without folds. In this mode the placement guide follows the
actual footprint and `--fittings` adds four pins and their matching holes.
Set the physical scales and dimensions in **Configuração** or the CLI
options. Exports go under `equations/parametric-<id>/`.

## Implicit surfaces

Open **Projeto → Superfície implícita…** and enter a scalar field such as
`x^2 + y^2 + z^2 - 225` or an equation such as `x^2 + y^2 + z^2 = 225`.
Set the three sampling intervals and counts independently. The extractor
samples the field in slices with 3 to 160 points per axis. Any surface
touching the sampling boundary requires larger intervals.

```sh
python -m src.main --implicit 'x^2 + y^2 + z^2 = 225' \\
  --implicit-x -20 20 --implicit-y -20 20 --implicit-z -20 20 \\
  --xyz-samples 64 64 64 --no-preview
```

The result is a triangulated approximation of the level-zero surface,
validated as a single closed solid before STL export. Axis scales apply
in millimeters. Optional MDF and mounting require a single convex bottom
region spanning at least a quarter of the model's width and depth.
For example, try `Max(abs(x)-15,abs(y)-15,abs(z)-6)` with `--fittings`.
The guide and holes follow the sampled support area. STL and optional DXF
files are written under `equations/implicit-<id>/`.

## Surface analysis

Open the **Análise** tab to visualize the surface and its critical points.
Choose **Analisar superfície…** in the tab or in **Projeto** to see the symbolic partial
derivatives and gradient of the original explicit equation. Enter an optional
`X, Y` point in mathematical units to display its tangent plane. The **Análise**
tab shows the mathematical surface and the points found by the analysis.
The view applies the physical axis scales and uses the original surface
before the manufacturing height limits.

The search covers stationary points in the interior of both domains. Small
polynomial systems can return exact roots. Other equations use a bounded
numerical search, which can miss roots. The Hessian classifies supported
points as local minima, maxima or saddles. Degenerate Hessians and
non-isolated stationary sets can yield inconclusive results.

```sh
python -m src.main --project model.json --analyze --tangent-at 1 1
```

## Adaptive mesh

For explicit surfaces, leave **Erro adaptativo** empty to use the uniform
baseline. To subdivide only where needed, enter a vertical tolerance in
physical millimeters and a maximum depth from 1 to 9. The adaptive sampling
grid has `2^depth + 1` points per axis. The mesher checks sampled heights
against local planes and shares edge vertices between coarse and fine
regions. It preserves the closed underside and mounting alignment.

```sh
python -m src.main --project model.json --adaptive-error 0.05 --adaptive-depth 7 --no-preview
```

The tolerance applies at the sampled points. Features between samples can
require a higher depth. The following sample run uses a 0.05 mm tolerance
and measures maximum height error on a separate 257 × 257 reference grid.

| Surface | Mesh | Triangles | Median seconds | Max error (mm) |
| --- | --- | ---: | ---: | ---: |
| Plane | Adaptive | 12 | 0.005 | 0 |
| Plane | Uniform, same sampling depth | 66,560 | 0.096 | 0 |
| Localized peak | Adaptive | 7,848 | 0.032 | 0.0162 |
| Localized peak | Uniform, same sampling depth | 66,560 | 0.087 | 0.0152 |
| Localized peak | Uniform, similar triangle budget | 7,740 | 0.015 | 0.1334 |

```sh
python -m benchmarks.adaptive_mesh
```

## Mesh validation

Before saving an STL, Math2STL checks for open and non-manifold edges,
degenerate triangles, disconnected components, and inconsistent or inward
face orientation. Faces must be connected by shared edges. The exporter
orients each generated shell and checks its signed volume before saving.

After export, the terminal and desktop interface show the STL's bounding
dimensions in millimeters and its triangulated volume in cubic millimeters.
Both measurements include the STL base and any mounting pins. Physical fit
depends on the printing and cutting process.

## Development checks

With the tools from `requirements-dev.txt` available in your Python
environment, run these checks from the repository root.

```sh
python -m unittest discover -s tests
ruff check .
python -m mypy src
```

## Distribution artifacts

Install the build frontend with `python -m pip install build` and run
`python -m build` from the repository root to produce a wheel and source
archive in `dist/`. The **Distribution** workflow also builds both files,
tests a clean wheel installation on Linux, and uploads `math2stl-dist`
in GitHub Actions for pull requests, main builds, and version tags.

## LICENSE

[MIT](../LICENSE)
