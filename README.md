# Math2SQL

Generate SQL figures from equations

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

## LICENSE

MIT
