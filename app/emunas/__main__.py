"""Package entrypoint so `python3 -m emunas` executes EmuNAS cleanly."""
from pathlib import Path
import sys

_app_dir = str(Path(__file__).resolve().parent.parent)
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

from emunas_app import main  # noqa: E402

if __name__ == "__main__":
    main()
