"""Path helpers.  Results store paths relative to the working directory when possible so that
saved reports are portable and do not leak local directory names."""

from __future__ import annotations

import os
from pathlib import Path


def normalize(p: Path) -> Path:
    """Resolve '..' segments and make the path relative to the working directory if inside it."""
    absolute = Path(os.path.normpath(p.absolute()))
    try:
        return absolute.relative_to(Path.cwd())
    except ValueError:
        return absolute
