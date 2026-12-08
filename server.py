"""Wrapper entry point for running the Pingr server directly."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from pingr.server import *  # noqa: F401, F403, E402
from pingr.server import main  # noqa: E402

if __name__ == "__main__":
    main()
