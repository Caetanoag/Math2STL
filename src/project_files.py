import json
from dataclasses import asdict, fields
from math import isfinite
from os.path import relpath
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

from src.adaptive_mesh import AdaptiveOptions
from src.axis_engraving import coordinate_ticks
from src.base_layout import BaseOptions
from src.parser import parse_equation
from src.project_settings import DEFAULT_LOGO_PATH, FittingOptions, ProjectSettings
from src.stl_exporter import scaled_ranges

VERSION = 2
MAX_FILE_BYTES = 256 * 1024
MAX_RESOLUTION = 1000


def _object(value: object, keys: set[str], label: str) -> dict[str, object]:
    if not isinstance(value, dict) or value.keys() != keys:
        raise ValueError(f"Campos inválidos em {label}.")
    return cast(dict[str, object], value)


def _number(value: object, label: str, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} deve ser um número.")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} deve ser finito.") from error
    if not isfinite(number) or (minimum is not None and number < minimum):
        raise ValueError(f"Valor inválido em {label}.")
    return number


def _vector(value: object, length: int, label: str) -> tuple[float, ...]:
    if not isinstance(value, list) or len(value) != length:
        raise ValueError(f"{label} deve conter {length} valores.")
    return tuple(_number(item, label) for item in value)


def _pair(value: object, label: str) -> tuple[float, float]:
    a, b = _vector(value, 2, label)
    return a, b


def _optional_pair(value: object, label: str) -> tuple[float, float] | None:
    return None if value is None else _pair(value, label)


def _flag(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{label} deve ser verdadeiro ou falso.")
    return value


def _read_base(value: object) -> BaseOptions:
    data = _object(value, {field.name for field in fields(BaseOptions)}, "base_options")
    return BaseOptions(
        margin_mm=_number(data["margin_mm"], "margin_mm", 0),
        footer_height_mm=_number(data["footer_height_mm"], "footer_height_mm", 0),
        corner_radius_mm=_number(data["corner_radius_mm"], "corner_radius_mm", 0),
        equation_center_mm=_optional_pair(
            data["equation_center_mm"], "equation_center_mm"
        ),
        logo_center_mm=_optional_pair(data["logo_center_mm"], "logo_center_mm"),
        draw_equation=_flag(data["draw_equation"], "draw_equation"),
        draw_ranges=_flag(data["draw_ranges"], "draw_ranges"),
        draw_logo=_flag(data["draw_logo"], "draw_logo"),
        draw_model_guide=_flag(data["draw_model_guide"], "draw_model_guide"),
    )


def _read_fittings(value: object) -> FittingOptions | None:
    if value is None:
        return None
    data = _object(value, {field.name for field in fields(FittingOptions)}, "fittings")
    height = data["pin_height"]
    return FittingOptions(
        pin_diameter=_number(data["pin_diameter"], "pin_diameter", 0),
        diametral_clearance=_number(
            data["diametral_clearance"], "diametral_clearance", 0
        ),
        pin_height=None if height is None else _number(height, "pin_height", 0),
        edge_offset=_number(data["edge_offset"], "edge_offset", 0),
    )


def _logo_path(value: object, directory: Path, *, enabled: bool) -> str | None:
    if value is None:
        return None
    if (
        isinstance(value, dict)
        and value.keys() == {"bundled"}
        and value["bundled"] is True
    ):
        path = Path(DEFAULT_LOGO_PATH)
    else:
        data = _object(value, {"file"}, "logo_dxf_path")
        name = data["file"]
        if not isinstance(name, str) or not name.strip() or "\0" in name:
            raise ValueError("Caminho da logo DXF inválido.")
        path = (directory / name).resolve()
    if enabled and not path.is_file():
        raise ValueError(f"Logo DXF não encontrada: {path}")
    return str(path)


def _validate_settings(settings: ProjectSettings) -> None:
    _, variables, _, _, _ = parse_equation(settings.equation)
    if len(variables) != 2:
        raise ValueError("O projeto requer uma equação de duas variáveis.")
    scaled_ranges(settings.x_range, settings.y_range, settings.scale)
    if min(settings.base_thickness, settings.mdf_thickness) <= 0:
        raise ValueError("As espessuras devem ser positivas.")
    if (
        settings.height_limits is not None
        and settings.height_limits[0] >= settings.height_limits[1]
    ):
        raise ValueError("Os limites de altura devem estar em ordem crescente.")
    if settings.axis_intervals is not None:
        coordinate_ticks(settings.x_range, settings.axis_intervals[0])
        coordinate_ticks(settings.y_range, settings.axis_intervals[1])
    fittings = settings.fittings
    if (
        fittings is not None
        and min(
            fittings.pin_diameter,
            fittings.edge_offset,
            fittings.pin_height
            if fittings.pin_height is not None
            else settings.mdf_thickness,
        )
        <= 0
    ):
        raise ValueError("As dimensões dos pinos devem ser positivas.")


def _read_adaptive(value: object) -> AdaptiveOptions | None:
    if value is None:
        return None
    options = _object(value, {"error_mm", "max_depth"}, "adaptive")
    depth = options["max_depth"]
    if type(depth) is not int:
        raise ValueError("A profundidade adaptativa deve ser um número inteiro.")
    return AdaptiveOptions(_number(options["error_mm"], "error_mm"), depth)


def _decode(data: object, directory: Path) -> ProjectSettings:
    envelope = _object(data, {"version", "settings"}, "projeto")
    version = envelope["version"]
    if type(version) is not int or version not in (1, VERSION):
        raise ValueError(f"Versão de projeto não suportada: {version!r}.")
    keys = {field.name for field in fields(ProjectSettings)}
    if version == 1:
        keys.remove("adaptive")
    values = _object(envelope["settings"], keys, "settings")
    equation, resolution = values["equation"], values["num_points"]
    if not isinstance(equation, str) or not equation.strip():
        raise ValueError("Informe uma equação no projeto.")
    if type(resolution) is not int or not 2 <= resolution <= MAX_RESOLUTION:
        raise ValueError(
            f"A resolução do projeto deve estar entre 2 e {MAX_RESOLUTION}."
        )
    sx, sy, sz = _vector(values["scale"], 3, "scale")
    options = _read_base(values["base_options"])
    settings = ProjectSettings(
        equation=equation,
        num_points=resolution,
        x_range=_pair(values["x_range"], "x_range"),
        y_range=_pair(values["y_range"], "y_range"),
        scale=(sx, sy, sz),
        base_thickness=_number(values["base_thickness"], "base_thickness"),
        mdf_thickness=_number(values["mdf_thickness"], "mdf_thickness"),
        height_limits=_optional_pair(values["height_limits"], "height_limits"),
        axis_intervals=_optional_pair(values["axis_intervals"], "axis_intervals"),
        base_options=options,
        adaptive=_read_adaptive(values.get("adaptive")),
        fittings=_read_fittings(values["fittings"]),
        logo_dxf_path=_logo_path(
            values["logo_dxf_path"], directory, enabled=options.draw_logo
        ),
    )
    _validate_settings(settings)
    return settings


def load_project_file(path: Path) -> ProjectSettings:
    try:
        if not path.is_file():
            raise ValueError(f"Arquivo de projeto não encontrado: {path}")
        with path.open("rb") as file:
            raw = file.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("O arquivo de projeto excede 256 KiB.")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"Não foi possível abrir o projeto: {error}") from error
    return _decode(data, path.parent.resolve())


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("O projeto contém campos JSON duplicados.")
    return values


def save_project_file(path: Path, settings: ProjectSettings) -> None:
    directory = path.parent.resolve()
    values = asdict(settings)
    if settings.logo_dxf_path is not None:
        logo = Path(settings.logo_dxf_path).resolve()
        values["logo_dxf_path"] = (
            {"bundled": True}
            if logo == Path(DEFAULT_LOGO_PATH)
            else {"file": relpath(logo, directory)}
        )
    data = json.dumps(
        {"version": VERSION, "settings": values},
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )
    if len(data.encode("utf-8")) + 1 > MAX_FILE_BYTES:
        raise ValueError("O arquivo de projeto excede 256 KiB.")
    _decode(json.loads(data), directory)

    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=directory, delete=False
    ) as file:
        temporary = Path(file.name)
    try:
        temporary.write_text(data + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
