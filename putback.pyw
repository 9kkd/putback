"""Double-click to open putback. Needs Python 3.9 or newer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import app  # noqa: E402

sys.exit(app.main())
