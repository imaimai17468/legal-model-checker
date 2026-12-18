from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_site_builds_from_artifacts(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "tools/build_site.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = mod.build(tmp_path).read_text(encoding="utf-8")
    # Numbers come from the evaluator, not from hand-written text.
    assert "24,420" in page and "18,740" in page and "83,880" in page
    assert "{" not in page.split("<script>")[0].split("</style>")[1]  # no unfilled placeholders
    assert "/Users/" not in page and "/private/" not in page
    assert (tmp_path / "og-image.png").is_file()
    assert 'property="og:image" content="https://' in page
