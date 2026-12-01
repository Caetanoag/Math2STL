# Math2STL

Generate STL figures from equations

## Desktop interface

Run these commands from the repository root with a Python installation that
includes Tkinter.

```sh
python -m pip install -r requirements.txt
python -m src.gui
```

Enter an equation such as `f(x, y) = sin(x) * cos(y)` and click **Gerar STL e DXF**.
The files are saved under `equations/`. Clear **Abrir pré-visualização 3D** to
export without opening the 3D viewer.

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

## LICENSE

MIT
