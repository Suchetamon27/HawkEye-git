"""HawkEye-git triage engine: classifier, review policy, urgency, missing information, duplicates."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
_CLEANING = str(ROOT / "ml" / "data")
if _CLEANING not in sys.path:
    sys.path.insert(0, _CLEANING)
