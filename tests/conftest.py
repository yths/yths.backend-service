"""Make the repository's own modules importable.

Nothing here is a package. ``monitor.py`` runs from the repository root and finds ``jobs``
and ``shared`` on ``sys.path`` because that is where it lives; the tools under ``helper/``
put the root there themselves. The tests import them the same way rather than inventing a
packaging layout that production never uses.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

for path in (REPO_ROOT, REPO_ROOT / "helper"):
    sys.path.insert(0, str(path))
