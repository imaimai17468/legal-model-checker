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
        for item in para.iter("Item"):
            title = item.find("ItemTitle")
            isent = item.find("ItemSentence")
            lines.append(
                f"    ({_text(title) if title is not None else ''}) "
                f"{_text(isent) if isent is not None else ''}"
            )
            for sub in item.iter("Subitem1"):
                st = sub.find("Subitem1Title")
                ss = sub.find("Subitem1Sentence")
                lines.append(
                    f"      ({_text(st) if st is not None else ''}) "
                    f"{_text(ss) if ss is not None else ''}"
                )
    return lines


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
