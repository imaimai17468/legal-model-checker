"""e-Gov 法令API Version 2 client and source manifest management.

Fetching is the only part of lmc that touches the network.  ``check``/``diff``/``replay``
never call this module.  Every fetched file is pinned in ``sources/manifest.json`` with its
revision id, enforcement date, retrieval time and SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

API_BASE = "https://laws.e-gov.go.jp/api/2"
USER_AGENT = "legal-model-checker/0.1 (+source-fetch)"


class SourceError(RuntimeError):
    pass


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https host
        data: bytes = resp.read()
        return data


def list_revisions(law_id: str) -> dict[str, Any]:
    raw = _get(f"{API_BASE}/law_revisions/{law_id}")
    result: dict[str, Any] = json.loads(raw)
    return result


@dataclass(frozen=True)
class RevisionChoice:
    revision: dict[str, Any]
    ties: list[str]


def select_revision(revisions: list[dict[str, Any]], as_of: date) -> RevisionChoice:
    """Select the revision in force on ``as_of``.

    The revision in force is the one with the latest ``amendment_enforcement_date`` that is
    not after ``as_of``.  Revisions with status ``UnEnforced`` are ignored.  When several
    revisions share the same enforcement date, the API lists the cumulative (last applied)
    revision first; we take the first one and report the others as ``ties`` so that the
    choice is reviewed by a human rather than silently assumed.
    """
    candidates = [
        r
        for r in revisions
        if r.get("current_revision_status") != "UnEnforced"
        and r.get("amendment_enforcement_date")
        and date.fromisoformat(r["amendment_enforcement_date"]) <= as_of
    ]
    if not candidates:
        raise SourceError(f"no revision in force on {as_of}")
    best_date = max(date.fromisoformat(r["amendment_enforcement_date"]) for r in candidates)
    same = [r for r in candidates if date.fromisoformat(r["amendment_enforcement_date"]) == best_date]
    chosen = same[0]
    ties = [r["law_revision_id"] for r in same[1:]]
    return RevisionChoice(chosen, ties)


def fetch_revision_xml(law_revision_id: str) -> bytes:
    return _get(f"{API_BASE}/law_file/xml/{law_revision_id}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest(path: Path) -> dict[str, Any]:
    if path.exists():
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    return {"schema_version": 1, "snapshots": {}}


def save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fetch_into_snapshot(
    *,
    law_id: str,
    as_of: date | None,
    revision_id: str | None,
    snapshot: str,
    sources_dir: Path,
    manifest_path: Path,
    group: str,
) -> dict[str, Any]:
    """Fetch one law revision and record it in the manifest under ``snapshot``."""
    info = list_revisions(law_id)
    revisions: list[dict[str, Any]] = info["revisions"]
    ties: list[str] = []
    if revision_id:
        matches = [r for r in revisions if r["law_revision_id"] == revision_id]
        if not matches:
            raise SourceError(f"revision {revision_id} not listed for {law_id}")
        rev = matches[0]
    else:
        if as_of is None:
            raise SourceError("either as_of or revision_id is required")
        choice = select_revision(revisions, as_of)
        rev, ties = choice.revision, choice.ties
    xml = fetch_revision_xml(rev["law_revision_id"])
    digest = sha256_bytes(xml)
    rel = Path(group) / snapshot / f"{rev['law_revision_id']}.xml"
    out = sources_dir / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(xml)
    entry = {
        "law_id": law_id,
        "law_title": rev.get("law_title"),
        "law_num": info["law_info"].get("law_num"),
        "law_revision_id": rev["law_revision_id"],
        "amendment_law_title": rev.get("amendment_law_title"),
        "amendment_law_num": rev.get("amendment_law_num"),
        "amendment_promulgate_date": rev.get("amendment_promulgate_date"),
        "amendment_enforcement_date": rev.get("amendment_enforcement_date"),
        "as_of": as_of.isoformat() if as_of else None,
        "same_date_revisions_not_chosen": ties,
        "url": f"{API_BASE}/law_file/xml/{rev['law_revision_id']}",
        "html_url": "https://laws.e-gov.go.jp/law/" + rev["law_revision_id"].replace("_", "/", 1),
        "path": rel.as_posix(),
        "sha256": digest,
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "api_updated": rev.get("updated"),
    }
    manifest = load_manifest(manifest_path)
    snap = manifest["snapshots"].setdefault(snapshot, {"group": group, "laws": []})
    snap["laws"] = [e for e in snap["laws"] if e["law_id"] != law_id] + [entry]
    snap["laws"].sort(key=lambda e: e["law_id"])
    save_manifest(manifest_path, manifest)
    return entry


def verify_manifest(manifest_path: Path, sources_dir: Path) -> list[str]:
    """Return a list of problems (missing files or hash mismatches). Offline."""
    problems: list[str] = []
    manifest = load_manifest(manifest_path)
    for name, snap in manifest["snapshots"].items():
        for e in snap["laws"]:
            p = sources_dir / e["path"]
            if not p.exists():
                problems.append(f"{name}: missing {e['path']}")
            elif sha256_bytes(p.read_bytes()) != e["sha256"]:
                problems.append(f"{name}: sha256 mismatch for {e['path']}")
    return problems
