"""Emit PDF (reportlab) and DOCX (python-docx) copies of four SYNTHETIC markdown documents into
data/synthetic_binary/ so the PDF/DOCX loaders can be tested without touching the main corpus.
Run: python scripts/gen_binary_docs.py
DOCX uses real Heading/Quote styles and real tables; PDF is plain rendered text (bold headings, grid tables),
i.e. the same information a scanned-free, text-layer PDF would carry.  No PHI: synthetic only.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "synthetic"
OUT = ROOT / "data" / "synthetic_binary"
DOCS = ["hipaa_privacy_sop", "breach_response_sop", "renal_dosing_policy", "cyp450_inhibition_table"]


def parse_md(text: str) -> list[tuple[str, object]]:
    """-> [('h', (level, text)) | ('table', rows) | ('quote', text) | ('para', text)]"""
    out: list[tuple[str, object]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
        elif m := re.match(r"^(#{1,6})\s+(.*\S)", s):
            out.append(("h", (len(m.group(1)), m.group(2))))
            i += 1
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            out.append(("table", rows))
        elif s.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append(("quote", " ".join(buf)))
        else:
            buf = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||>)", lines[i].strip()):
                buf.append(lines[i].strip())
                i += 1
            out.append(("para", " ".join(buf)))
    return out


def _bold_split(t: str) -> list[tuple[str, bool]]:
    parts = re.split(r"\*\*(.+?)\*\*", t)
    return [(p, k % 2 == 1) for k, p in enumerate(parts) if p]


def write_docx(blocks, path: Path) -> None:
    from docx import Document
    d = Document()
    for kind, v in blocks:
        if kind == "h":
            d.add_heading(v[1], level=v[0])
        elif kind in ("para", "quote"):
            p = d.add_paragraph(style="Quote" if kind == "quote" else None)
            for txt, b in _bold_split(v):
                p.add_run(txt).bold = b
        else:
            t = d.add_table(rows=len(v), cols=len(v[0]))
            t.style = "Table Grid"
            for r, row in enumerate(v):
                for c, cell in enumerate(row):
                    t.cell(r, c).text = cell
            d.add_paragraph("")
    d.save(path)


def write_pdf(blocks, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    body = ss["BodyText"]
    sizes = {1: 18, 2: 14, 3: 12}
    page = landscape(A4)
    doc = SimpleDocTemplate(str(path), pagesize=page, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)

    def rich(t: str) -> str:
        return "".join(f"<b>{escape(x)}</b>" if b else escape(x) for x, b in _bold_split(t))

    story = []
    for kind, v in blocks:
        if kind == "h":
            st = ParagraphStyle(f"h{v[0]}", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=sizes.get(v[0], 11),
                                spaceBefore=10, spaceAfter=6)
            story.append(Paragraph(escape(v[1]), st))
        elif kind == "para":
            story.append(Paragraph(rich(v), body))
            story.append(Spacer(1, 6))
        elif kind == "quote":
            q = ParagraphStyle("q", parent=body, leftIndent=18, fontName="Helvetica-Oblique")
            story.append(Paragraph(rich(v), q))
            story.append(Spacer(1, 6))
        else:
            fs = 9
            ncol = len(v[0])
            widths = [max(stringWidth(r[c] if c < len(r) else "", "Helvetica", fs) for r in v) + 16 for c in range(ncol)]
            t = Table([[x for x in r] for r in v], colWidths=widths)  # plain strings: no wrapping
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), fs),
                                   ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]))
            t.hAlign = "LEFT"
            story += [t, Spacer(1, 10)]
    doc.build(story)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for n in DOCS:
        blocks = parse_md((SRC / f"{n}.md").read_text())
        write_docx(blocks, OUT / f"{n}.docx")
        write_pdf(blocks, OUT / f"{n}.pdf")
    print(f"wrote {len(DOCS)} PDF + {len(DOCS)} DOCX copies to {OUT}")


if __name__ == "__main__":
    sys.exit(main())
