"""Checagem literal da evidência: a barreira contra valores inventados (D11, D38).

Uma citação só é aceita se:
  1. aparece literalmente no documento;
  2. contém o valor extraído;
  3. é curta o bastante para apontar para ele (até 400 caracteres).

A comparação ignora quebras de linha e espaços repetidos, e corrige os caracteres
que o PDF extrai errado (ligaduras).
"""
import bisect
import re
from dataclasses import dataclass

from editais import structure
from editais.textnorm import fix_glyphs

MAX_EVIDENCE_CHARS = 400


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", fix_glyphs(text)).strip()


@dataclass
class LocatedText:
    """Linhas do documento juntas numa string só, guardando onde cada linha começa."""
    text: str
    starts: list[int]
    pages: list[int]
    annex_start: int | None   # índice da primeira linha de anexo (vem do structure.py), se houver


def index_lines(lines: list[tuple[int, str]], annex_start: int | None = None) -> LocatedText:
    """Recebe [(página, linha)], no formato do textnorm.clean_lines."""
    parts, starts, pages, pos = [], [], [], 0
    for page, line in lines:
        line = normalize(line)
        starts.append(pos)
        pages.append(page)
        parts.append(line)
        pos += len(line) + 1
    return LocatedText(" ".join(parts), starts, pages, annex_start)


def index_document(doc: dict) -> LocatedText:
    """Indexa um PDF extraído (data/extracted/*.json), marcando onde começam os anexos."""
    lines, _, _, _, (_, first_annex) = structure.parse(doc)
    pairs = [(line["page"], line["t"]) for line in lines]
    return index_lines(pairs, annex_start=first_annex if first_annex < len(lines) else None)


@dataclass
class EvidenceCheck:
    ok: bool
    reason: str
    page: int | None = None
    region: str | None = None


def check_evidence(quote: str, value: str | None, doc: LocatedText,
                   max_chars: int = MAX_EVIDENCE_CHARS) -> EvidenceCheck:
    q = normalize(quote)
    if not q:
        return EvidenceCheck(False, "empty evidence")
    if len(q) > max_chars:
        return EvidenceCheck(False, f"evidence longer than {max_chars} chars")
    if value is not None and normalize(value) not in q:
        return EvidenceCheck(False, "value not contained in evidence")
    pos = doc.text.find(q)
    if pos < 0:
        return EvidenceCheck(False, "evidence not found literally in the document")
    line = bisect.bisect_right(doc.starts, pos) - 1
    in_annex = doc.annex_start is not None and line >= doc.annex_start
    return EvidenceCheck(True, "ok", doc.pages[line], "anexo" if in_annex else "corpo")
