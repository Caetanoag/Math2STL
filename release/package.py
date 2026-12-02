import argparse
import json
import re
import shutil
import sys
from importlib.metadata import distributions
from pathlib import Path
from sysconfig import get_path


def _python_notice(destination: Path) -> None:
    for directory in (Path(sys.base_prefix), Path(get_path("stdlib"))):
        for name in ("LICENSE.txt", "LICENSE"):
            source = directory / name
            if source.is_file():
                destination.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination / "LICENSE")
                return


def _wheel_notices(destination: Path) -> None:
    for distribution in distributions():
        name = distribution.metadata["Name"]
        for item in distribution.files or ():
            if not any(part.endswith(".dist-info") for part in item.parts):
                continue
            if "licenses" not in item.parts and not item.name.lower().startswith(
                ("license", "copying", "notice")
            ):
                continue
            source = distribution.locate_file(item)
            if isinstance(source, Path) and source.is_file():
                relative = next(
                    i
                    for i, part in enumerate(item.parts)
                    if part.endswith(".dist-info")
                )
                target = destination / name / Path(*item.parts[relative + 1 :])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)


def _conda_notices(destination: Path) -> None:
    for metadata in (Path(sys.prefix) / "conda-meta").glob("*.json"):
        record = json.loads(metadata.read_text(encoding="utf-8"))
        source = record.get("link", {}).get("source")
        if not source:
            continue
        licenses = Path(source) / "info" / "licenses"
        if licenses.is_dir():
            shutil.copytree(licenses, destination / record["name"], dirs_exist_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Archive a built Math2STL bundle.")
    parser.add_argument(
        "target", choices=("linux-x86_64", "linux-aarch64", "windows-x86_64")
    )
    parser.add_argument("version")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        parser.error("version must have the form major.minor.patch")

    root = Path(__file__).resolve().parents[1]
    bundle = root / "dist" / "Math2STL"
    for file in ("LICENSE", "README.md"):
        shutil.copyfile(root / file, bundle / file)
    notices = bundle / "third-party-notices"
    _wheel_notices(notices)
    _conda_notices(notices)
    _python_notice(notices / "python")

    archive_format = "zip" if args.target.startswith("windows") else "gztar"
    out = root / "dist" / "archives"
    out.mkdir(exist_ok=True)
    archive = out / f"Math2STL-{args.version}-{args.target}"
    print(shutil.make_archive(str(archive), archive_format, bundle.parent, bundle.name))


if __name__ == "__main__":
    main()
