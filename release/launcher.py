import sys
from pathlib import Path


def main() -> None:
    if Path(sys.executable).stem != "math2stl-gui":
        from src.main import cli

        cli()
        return

    from src.gui import main as gui_main

    if sys.argv[1:] == ["--smoke-gui"]:
        from scripts.smoke_distribution import verify_gui_preview

        verify_gui_preview(gui_main)
    else:
        gui_main()


if __name__ == "__main__":
    main()
