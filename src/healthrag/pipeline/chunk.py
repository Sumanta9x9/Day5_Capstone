"""Entity-aware semantic chunking (tiktoken cl100k_base, 500/50 from settings).

Rules: split on markdown headers; each chunk is prefixed with its header path; a markdown
table is never split (an oversize table becomes one oversize chunk); a table and an
adjacent warning/contraindication block are glued into one unit; overlap is taken from the
tail sentences of the previous chunk of the same section (never from a table).
Each chunk records ``entity_ids`` (chunk -> entities); edges carry ``chunk_id`` (edge -> chunk).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import tiktoken

from ..config import settings
from .normalize import Resolver, default_resolver

_HDR = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_WARN = re.compile(r"^(>|\*\*?\s*(warning|contraindication|caution|note|boxed)|warning|contraindication)", re.I)
_CONT = re.compile(r"^(however|therefore|this|these|it|they)\b", re.I)


@lru_cache(maxsize=1)
def _enc():
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc().encode(text))


@dataclass
class Chunk:
    id: str
    doc_id: str
    section: str          # header path, e.g. "Doc title > Warfarin (Coumadin)"
    text: str             # header-path prefix + body (what is embedded / shown)
    tokens: int
    index: int
    entity_ids: list[str] = field(default_factory=list)
    has_table: bool = False

    def as_dict(self) -> dict:
        return {"id": self.id, "doc_id": self.doc_id, "section": self.section, "text": self.text,
                "tokens": self.tokens, "entity_ids": self.entity_ids}


@dataclass
class _Block:
    kind: str  # table | quote | list | para
    text: str


def _blocks(lines: list[str]) -> list[_Block]:
    out, buf, kind = [], [], None

    def flush():
        nonlocal buf, kind
        if buf:
            out.append(_Block(kind, "\n".join(buf)))
        buf, kind = [], None

    for ln in lines:
        if not ln.strip():
            flush()
            continue
        s = ln.lstrip()
        k = "table" if s.startswith("|") else "quote" if s.startswith(">") else \
            "list" if re.match(r"([-*+]|\d+[.)])\s", s) else "para"
        if kind and k != kind and not (kind == "list" and k == "para" and ln.startswith(" ")):
            flush()
        kind = kind or k
        buf.append(ln)
    flush()
    return out


def _units(blocks: list[_Block]) -> list[tuple[str, bool]]:
    """Glue table<->warning and coreferent continuation paragraphs. Returns (text, has_table)."""
    units: list[list[_Block]] = []
    for b in blocks:
        if units:
            prev = units[-1]
            glue = False
            if b.kind == "table" and prev[-1].kind in ("quote",) or \
               prev[-1].kind == "table" and (b.kind == "quote" or _WARN.match(b.text)) or \
               any(x.kind == "table" for x in prev) and b.kind == "quote":
                glue = True
            elif b.kind == "para" and _CONT.match(b.text) and prev[-1].kind != "table":
                glue = True
            if glue:
                prev.append(b)
                continue
        units.append([b])
    return [("\n\n".join(x.text for x in u), any(x.kind == "table" for x in u)) for u in units]


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n(?=[-*+] )", text) if s.strip()]


def _tail(text: str, n: int) -> str:
    """Last whole sentences of ``text`` totalling <= n tokens ('' if text ends in a table)."""
    keep: list[str] = []
    total = 0
    for s in reversed(_sentences(text)):
        t = count_tokens(s)
        if s.lstrip().startswith("|") or total + t > n:
            break
        keep.insert(0, s)
        total += t
    return " ".join(keep)


def _split_oversize(text: str, budget: int) -> list[str]:
    parts, cur, ct = [], [], 0
    for s in _sentences(text):
        t = count_tokens(s)
        if cur and ct + t > budget:
            parts.append(" ".join(cur))
            cur, ct = [], 0
        cur.append(s)
        ct += t
    if cur:
        parts.append(" ".join(cur))
    return parts


def chunk_markdown(doc_id: str, text: str, resolver: Resolver | None = None,
                   size: int | None = None, overlap: int | None = None) -> list[Chunk]:
    size = size or settings.chunk_size_tokens
    overlap = settings.chunk_overlap_tokens if overlap is None else overlap
    resolver = resolver or default_resolver()
    # 1. sections with header paths
    sections: list[tuple[str, list[str]]] = []
    stack: list[tuple[int, str]] = []
    cur_lines: list[str] = []
    cur_path = ""
    in_fence = False
    for ln in text.splitlines():
        if ln.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else _HDR.match(ln)
        if m:
            sections.append((cur_path, cur_lines))
            lvl = len(m.group(1))
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, m.group(2)))
            cur_path, cur_lines = " > ".join(h for _, h in stack), []
        else:
            cur_lines.append(ln)
    sections.append((cur_path, cur_lines))

    chunks: list[Chunk] = []

    def emit(path: str, body: str, has_table: bool):
        full = f"[{path}]\n{body}" if path else body
        c = Chunk(id=f"{doc_id}::c{len(chunks):03d}", doc_id=doc_id, section=path, text=full,
                  tokens=count_tokens(full), index=len(chunks), has_table=has_table)
        c.entity_ids = resolver.resolve_all(full)
        chunks.append(c)

    for path, lines in sections:
        units = _units(_blocks(lines))
        if not units:
            continue
        budget = size - count_tokens(f"[{path}]\n")
        cur: list[str] = []
        cur_tok, cur_tbl, last_body = 0, False, ""
        pending: list[tuple[str, bool]] = []
        for u, tbl in units:
            ut = count_tokens(u)
            if ut > budget and not tbl:
                pending += [(p, False) for p in _split_oversize(u, budget - overlap - 4)]
            else:
                pending.append((u, tbl))
        for u, tbl in pending:
            ut = count_tokens(u) + 2
            if cur and cur_tok + ut > budget:
                last_body = "\n\n".join(cur)
                emit(path, last_body, cur_tbl)
                ov = _tail(last_body, overlap) if overlap else ""
                cur, cur_tok, cur_tbl = ([ov] if ov else []), (count_tokens(ov) if ov else 0), False
            cur.append(u)
            cur_tok += ut
            cur_tbl = cur_tbl or tbl
        if cur:
            emit(path, "\n\n".join(cur), cur_tbl)
    return chunks
