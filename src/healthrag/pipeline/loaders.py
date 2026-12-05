"""Document loaders: raw bytes -> markdown-ish text that the header-preserving, table-never-split chunker consumes.

Dispatch by extension:
* ``.md``    unchanged (utf-8 decode)
* ``.json``  FHIR-style JSON rendered to headed sections of sentences (previous behaviour, moved here)
* ``.docx``  python-docx. Title/Heading N styles -> ``#`` headers, Quote styles -> ``>`` blocks, list styles -> ``-``/``1.``,
             bold runs -> ``**bold**``, real tables -> markdown tables. Body order (paragraph/table interleave) is preserved.
* ``.pdf``   pypdf layout-mode text. Everything is heuristic because a PDF has no structure, only positioned glyphs:
             - headings: a short (<= 12 words) line standing alone between blank lines, no terminal punctuation, mostly
               Title-Case or ALL-CAPS. The first heading becomes ``#``, later ones ``##`` (nesting depth is NOT recovered).
             - tables: runs of >= 2 lines whose cells are separated by 2+ spaces; column boundaries come from the header
               line's cell start offsets, so empty cells survive. A row with an empty first cell is treated as the wrapped
               continuation of the previous row.
             - warning blocks: a paragraph that starts with Warning/Contraindication/Caution/Note becomes a ``>`` block.
             Known limits: scanned/image-only PDFs yield no text (no OCR); multi-column page layouts, rotated text, merged
             cells, borderless tables whose cells are separated by a single space, and headings that look like sentences
             are not recovered correctly; page headers/footers other than bare page numbers are not stripped.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

SUPPORTED = (".md", ".json", ".pdf", ".docx")


def render_json_doc(name: str, raw: bytes) -> str:
    """FHIR-style JSON -> markdown text (headed sections of sentences) so it chunks like other docs."""
    obj = json.loads(raw)
    lines = [f"# {Path(name).stem.replace('_', ' ').title()}", ""]

    def strings(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("resourceType", "id", "system"):
                    continue
                yield from strings(v, k)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v, key)
        elif isinstance(o, str):
            yield key, o

    for ent in obj.get("entry", [obj]):
        res = ent.get("resource", ent)
        items = list(strings(res))
        title = next((v for k, v in items if k in ("title", "display")), res.get("id", "resource"))
        lines += [f"## {res.get('resourceType', 'Resource')}: {title}", ""]
        for k, v in items:
            lines.append(v if v.endswith(".") else f"{k}: {v}.")
        lines.append("")
    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------- DOCX
def _md_table(rows: list[list[str]]) -> str:
    rows = [[re.sub(r"\s+", " ", c.replace("|", "/")).strip() for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return ""
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    return "\n".join(["| " + " | ".join(rows[0]) + " |", "|" + "---|" * n] + ["| " + " | ".join(r) + " |" for r in rows[1:]])


def _runs_md(par) -> str:
    out: list[tuple[str, bool]] = []
    for r in par.runs:
        if not r.text:
            continue
        b = bool(r.bold)
        if out and out[-1][1] == b:
            out[-1] = (out[-1][0] + r.text, b)
        else:
            out.append((r.text, b))
    return "".join(f"**{t.strip()}**" + (" " if t.endswith(" ") else "") if b and t.strip() else t for t, b in out).strip()


def docx_to_markdown(raw: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(raw))
    out: list[str] = []
    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "tbl":
            t = Table(el, doc)
            md = _md_table([[c.text for c in row.cells] for row in t.rows])
            if md:
                out += [md, ""]
        elif tag == "p":
            p = Paragraph(el, doc)
            txt = _runs_md(p) or p.text.strip()
            if not txt:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            low = style.lower()
            if low == "title":
                out += [f"# {p.text.strip()}", ""]
            elif m := re.match(r"heading\s*(\d)", low):
                out += [f"{'#' * max(1, min(6, int(m.group(1))))} {p.text.strip()}", ""]
            elif "quote" in low:
                out += [f"> {txt}", ""]
            elif low.startswith("list bullet"):
                out.append(f"- {txt}")
            elif low.startswith("list number"):
                out.append(f"1. {txt}")
            else:
                out += [txt, ""]
    return "\n".join(out).strip() + "\n"


# ------------------------------------------------------------------------------------------------ PDF
_PAGE_NO = re.compile(r"^\s*(page\s+)?\d+(\s*(of|/)\s*\d+)?\s*$", re.I)
_QUOTE_LABEL = re.compile(r"^(warning|contraindication|caution|note|boxed warning)\b", re.I)
_SEG = re.compile(r"\S+(?: \S+)*")  # words separated by single spaces; 2+ spaces split segments


def _segments(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in _SEG.finditer(line)]


def _is_heading(line: str) -> bool:
    s = line.strip()
    words = s.split()
    if not words or len(words) > 12 or s[-1] in ".:;,?!" or len(_segments(line)) > 1:
        return False
    alpha = [w for w in words if re.search(r"[A-Za-z]", w)]
    if not alpha:
        return False
    if s.upper() == s:
        return True
    small = {"of", "and", "the", "for", "to", "in", "on", "a", "an", "or", "by", "with", "before", "after"}
    caps = [w for w in alpha if w[0].isupper() or w[0] in "([" or w.lower() in small or not w[0].isalpha()]
    return len(caps) / len(alpha) >= 0.75 and not _QUOTE_LABEL.match(s) and (len(words) > 1 or words[0][0].isupper())


def pdf_text_to_markdown(pages: list[str], styled: dict[str, int] | None = None) -> str:
    """``styled`` (optional) maps a text line -> heading level taken from PDF font metadata (bigger/bold than body text);
    lines found there are headings with that level. Without it (or for lines absent from it) the text heuristic is used."""
    styled = styled or {}
    lines: list[str] = []
    for p in pages:
        lines += p.splitlines() + [""]
    lines = [ln.rstrip() for ln in lines if not _PAGE_NO.match(ln)]
    out: list[str] = []
    para: list[str] = []
    seen_heading = False

    def flush_para():
        nonlocal para
        if para:
            txt = " ".join(x.strip() for x in para)
            out.extend([("> " + txt) if _QUOTE_LABEL.match(txt) else txt, ""])
        para = []

    def is_cand(ln: str) -> bool:
        return len(_segments(ln)) >= 2

    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        if not ln.strip():
            flush_para()
            i += 1
            continue
        # table: this line and the next non-blank line both have >= 2 cells
        j = i + 1
        while j < n and not lines[j].strip():
            j += 1
        if is_cand(ln) and j < n and is_cand(lines[j]):
            flush_para()
            starts = [s for s, _ in _segments(ln)]
            rows = [[t for _, t in _segments(ln)]]
            k = i + 1
            while k < n:
                if not lines[k].strip():
                    k += 1
                    continue
                segs = _segments(lines[k])
                lead = segs[0][0]
                if len(segs) < 2 and lead < starts[1] - 2:
                    break  # a lone left-aligned line: paragraph text after the table
                row = [""] * len(starts)
                for s, t in segs:
                    c = max(ci for ci, st in enumerate(starts) if st <= s + 2) if any(st <= s + 2 for st in starts) else 0
                    row[c] = (row[c] + " " + t).strip()
                if not row[0] and len(rows) > 1:
                    rows[-1] = [(a + " " + b).strip() for a, b in zip(rows[-1], row)]  # wrapped-cell continuation
                else:
                    rows.append(row)
                k += 1
            out += [_md_table(rows), ""]
            i = k
            continue
        prev_blank = i == 0 or not lines[i - 1].strip()
        next_blank = j > i + 1 or j >= n
        lvl = styled.get(ln.strip())
        if prev_blank and next_blank and (lvl or _is_heading(ln)):
            flush_para()
            out += [f"{'#' * (lvl or (2 if seen_heading else 1))} {ln.strip()}", ""]
            seen_heading = True
        else:
            para.append(ln)
        i += 1
    flush_para()
    return "\n".join(out).strip() + "\n"


def _font_headings(reader) -> dict[str, int]:
    """Text fragments set in a bold font or a size above the body size (body = most common size by characters)
    -> heading level (largest size = 1). Best effort: returns {} if font metadata is unavailable."""
    frags: list[tuple[str, float, bool]] = []

    def visit(text, cm, tm, font_dict, font_size):
        t = re.sub(r"\s+", " ", text or "").strip()
        if t:
            base = str((font_dict or {}).get("/BaseFont", ""))
            size = round(float(font_size) * abs(float(tm[3]) or 1.0), 1) if tm else float(font_size or 0)
            frags.append((t, size, "bold" in base.lower() or "black" in base.lower()))

    try:
        for p in reader.pages:
            p.extract_text(visitor_text=visit)
    except Exception:
        return {}
    if not frags:
        return {}
    weight: dict[float, int] = {}
    for t, sz, _ in frags:
        if len(t.split()) >= 6:  # prose-like fragments define the body size (table cells are short)
            weight[sz] = weight.get(sz, 0) + len(t)
    if not weight:
        return {}
    body = max(weight, key=weight.get)
    short = lambda t: len(t.split()) <= 12 and t[-1] not in ".:;,?!"  # a heading is not a sentence
    heads = {t: sz for t, sz, b in frags if short(t) and (sz > body + 0.4 or (b and sz >= body))}
    sizes = sorted({sz for sz in heads.values()}, reverse=True)
    return {t: min(6, sizes.index(sz) + 1) for t, sz in heads.items()}


def pdf_to_markdown(raw: bytes) -> str:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(raw))
    return pdf_text_to_markdown([p.extract_text(extraction_mode="layout") or "" for p in r.pages], _font_headings(r))


# ------------------------------------------------------------------------------------------- dispatch
def load_document(name: str, raw: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext == ".md":
        return raw.decode()
    if ext == ".json":
        return render_json_doc(name, raw)
    if ext == ".docx":
        return docx_to_markdown(raw)
    if ext == ".pdf":
        return pdf_to_markdown(raw)
    raise ValueError(f"unsupported document type: {name}")
