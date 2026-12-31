"""Heading-based chunking of the Knowledge Base PDF."""
import re
from dataclasses import dataclass, field

import pymupdf

MAX_TOKENS = 400
MIN_TOKENS = 60


@dataclass
class Section:
    level: int
    path: list[str]
    page: int
    # Units are never cut: a paragraph, a bullet, a success story or a table row.
    units: list[str] = field(default_factory=list)
    # Table header to repeat when a table is split, by unit index.
    headers: dict[int, str] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return " > ".join(self.path)


@dataclass
class Chunk:
    section: str
    page: int
    content: str


def tokens(text: str) -> int:
    return len(text) // 4


def _norm(text: str) -> str:
    return re.sub(r"\W", "", text).lower()


def _clean(text: str) -> str:
    return " ".join(text.replace("\u200b", "").split())


def _cells(row: list) -> str:
    return "| " + " | ".join(_clean(c or "") for c in row) + " |"


def _page_items(page):
    """Yields (y, kind, value) in reading order, without page headers and footers."""
    tables = page.find_tables().tables
    boxes = [pymupdf.Rect(t.bbox) for t in tables]
    items = [(b.y0, "table", t.extract()) for b, t in zip(boxes, tables)]
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = _clean("".join(s["text"] for s in line["spans"]))
            rect = pymupdf.Rect(line["bbox"])
            center = (rect.tl + rect.br) / 2
            if not text or any(center in b for b in boxes):
                continue
            if "Company and Program Overview" in text or text.startswith("alumnx.com · support@") or re.fullmatch(r"Page \d+", text):
                continue
            first = line["spans"][0]
            starts_unit = text[0] in "•●" or bool(re.fullmatch(r"\d+\.", text)) or (first["size"] >= 11.9 and "Bold" in first["font"])
            items.append((rect.y0, "start" if starts_unit else "line", text))
    # Lines on the same row can differ by a fraction of a point.
    return sorted(items, key=lambda i: round(i[0]))


def read_sections(path: str) -> list[Section]:
    doc = pymupdf.open(path)
    toc = [(level, _clean(title), page) for level, title, page in doc.get_toc()]
    if not toc:
        raise ValueError("The PDF has no bookmarks, so headings cannot be found.")
    sections: list[Section] = []
    stack: list[str] = []
    upcoming = 0

    def open_if_heading(text: str, page: int) -> bool:
        nonlocal upcoming, stack
        if upcoming >= len(toc) or toc[upcoming][2] != page:
            return False
        level, title, _ = toc[upcoming]
        if _norm(text) != _norm(title):
            # A heading can start on the line before. That line stays in the previous section, and this one is the title.
            before = sections[-1].units[-1] if sections and sections[-1].units else ""
            if _norm(before + text) != _norm(title):
                return False
            title = text
        stack = stack[: level - 1] + [title]
        sections.append(Section(level, list(stack), page))
        upcoming += 1
        return True

    for number, page in enumerate(doc, start=1):
        for _, kind, value in _page_items(page):
            if kind == "table":
                # Some headings are drawn as the first cell of their table.
                open_if_heading(value[0][0] or "", number)
                if not sections:
                    continue
                current, header = sections[-1], _cells(value[0])
                current.units.append(header)
                for table_row in value[1:]:
                    current.headers[len(current.units)] = header
                    current.units.append(_cells(table_row))
            elif not open_if_heading(value, number) and sections:
                units = sections[-1].units
                if kind == "start" or not units or units[-1].startswith("|"):
                    units.append(value)
                else:
                    units[-1] += " " + value
    if upcoming != len(toc):
        raise ValueError(f"Heading not found in the text: {toc[upcoming][1]}")
    return sections


def chunk_pdf(path: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    carry = ""  # A tiny parent section goes in front of its first child.
    sections = read_sections(path)
    for i, section in enumerate(sections):
        body = "\n".join(section.units)
        child_next = i + 1 < len(sections) and sections[i + 1].level > section.level
        if tokens(body) < MIN_TOKENS and child_next:
            carry += f"{section.path[-1]}\n{body}\n"
            continue
        if tokens(body) < MIN_TOKENS and chunks and not carry:
            chunks[-1].content += f"\n{section.path[-1]}\n{body}"
            continue
        part = carry
        carry = ""
        for index, unit in enumerate(section.units):
            if part and tokens(part + unit) > MAX_TOKENS:
                chunks.append(Chunk(section.title, section.page, part.strip()))
                part = section.headers.get(index, "") + "\n" if index in section.headers else ""
            part += unit + "\n"
        if part.strip():
            chunks.append(Chunk(section.title, section.page, part.strip()))
    return chunks
