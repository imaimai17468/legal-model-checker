"""Verify that statutory quotes cited by a model occur in the pinned source files (offline)."""

from __future__ import annotations

import hashlib
import re
from functools import cache
from pathlib import Path

from lmc.model.loader import Model
from lmc.source.xmltext import render_law

_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub("", text)


@cache
def _rendered(path: Path) -> str:
    return normalize(render_law(path))


def check_quotes(model: Model, sources_dir: Path) -> list[str]:
    out: list[str] = []
    for sid, s in model.sources.items():
        file = s.get("file")
        quote = s.get("quote")
        if not file:
            if s.get("kind") in ("statute", "regulation", "supplementary"):
                out.append(f"SKIP {sid}: no pinned file")
            continue
        p = sources_dir / file
        if not p.exists():
            out.append(f"MISSING {sid}: {file}")
            continue
        if s.get("sha256") and hashlib.sha256(p.read_bytes()).hexdigest() != s["sha256"]:
            out.append(f"MISMATCH {sid}: sha256 of {file} differs from the model's record")
            continue
        if not quote:
            out.append(f"SKIP {sid}: no quote")
            continue
        quotes = quote if isinstance(quote, list) else [quote]
        missing = [q for q in quotes if normalize(q) not in _rendered(p)]
        if missing:
            out.append(f"MISMATCH {sid}: quote not found in {file}: {missing[0][:60]}...")
        else:
            out.append(f"OK {sid}")
    return out
