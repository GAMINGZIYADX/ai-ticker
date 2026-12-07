"""Entry point for PyInstaller (it needs a script, not `-m desktop`)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from desktop.app import main  # noqa: E402

raise SystemExit(main())
