"""Render e-Gov law XML into plain text keyed by article location (offline helper)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path


def _text(el: ET.Element) -> str:
    return "".join(el.itertext()).strip()


def _render_paragraphs(article: ET.Element) -> list[str]:
    lines: list[str] = []
    for para in article.findall("Paragraph"):
        num = para.get("Num", "")
        sentence = para.find("ParagraphSentence")
        body = _text(sentence) if sentence is not None else ""
        lines.append(f"  [{num}項] {body}")
        for row in para.iter("TableRow"):
            cells = [" ".join(_text(c).split()) for c in row.findall("TableColumn")]
            lines.append("    | " + " | ".join(cells) + " |")
        for item in para.findall("Item"):
            _render_item(item, "Item", 4, lines)
    return lines


def _render_item(el: ET.Element, tag: str, indent: int, lines: list[str]) -> None:
    """Render an Item or SubitemN and, recursively, every deeper Subitem level."""
    title = el.find(f"{tag}Title")
    sent = el.find(f"{tag}Sentence")
    lines.append(
        " " * indent
        + f"({_text(title) if title is not None else ''}) "
        + f"{_text(sent) if sent is not None else ''}"
    )
    level = 1 if tag == "Item" else int(tag.removeprefix("Subitem")) + 1
    child_tag = f"Subitem{level}"
    for child in el.findall(child_tag):
        _render_item(child, child_tag, indent + 2, lines)


def render_law(path: Path) -> str:
    root = ET.parse(path).getroot()
    out: list[str] = []
    body = root.find("LawBody")
    if body is None:
        return ""
    main = body.find("MainProvision")
    if main is not None:
        out.append("=== 本則 ===")
        for art in main.iter("Article"):
            cap = art.find("ArticleCaption")
            title = art.find("ArticleTitle")
            out.append(
                f"{_text(title) if title is not None else ''} "
                f"{_text(cap) if cap is not None else ''} <Num={art.get('Num')}>"
            )
            out.extend(_render_paragraphs(art))
    for sp in body.findall("SupplProvision"):
        out.append(f"=== 附則 AmendLawNum={sp.get('AmendLawNum', '(制定時)')} ===")
        arts = sp.findall(".//Article")
        if arts:
            for art in arts:
                cap = art.find("ArticleCaption")
                title = art.find("ArticleTitle")
                out.append(
                    f"{_text(title) if title is not None else ''} "
                    f"{_text(cap) if cap is not None else ''} <Num={art.get('Num')}>"
                )
                out.extend(_render_paragraphs(art))
        else:
            out.extend(_render_paragraphs(sp))
        for tbl in sp.iter("SupplProvisionAppdxTable"):
            out.append("  [附則別表] " + _text(tbl)[:2000])
    for tbl in body.iter("AppdxTable"):
        out.append("=== 別表 === " + _text(tbl)[:4000])
    return "\n".join(out)
