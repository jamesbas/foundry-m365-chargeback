"""Make the agent's src/ modules importable as they are inside the container."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
