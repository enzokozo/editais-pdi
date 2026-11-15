"""Leitura e conferência dos gabaritos (arquivos TSV em gold/).

Aqui ficam as duas coisas que mexem diretamente com o gabarito:
  - read_gold: lê o TSV para a avaliação (evaluation.py);
  - check_rows: confere o TSV antes do commit, sem rodar nenhum modo de extração.

A conferência só olha a anotação e o texto já extraído de cada edital, então pode ser usada
no conjunto de teste sem quebrar o "às cegas". Ela mostra o número da linha e o motivo,
sem imprimir o conteúdo do gabarito. As regras de anotação estão em docs/guia_anotacao.md.

Uso:
  python -m editais.gold gold/gabarito_teste_v0.tsv
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from editais.schema import FIELDS

STATUSES = {"extraido", "nao_informado"}
SEP = "|"              # separador de itens nas células de lista
MAX_EVIDENCE = 400     # mesmo limite da checagem do sistema

# Nomes de coluna aceitos para cada papel; vale o primeiro que aparecer no cabeçalho
ALIASES = {
    "edital": ["id_edital", "edital_id", "edital"],
    "field": ["campo", "field_id", "campo_id", "id_campo"],
    "status": ["status"],
    "value": ["value", "valor", "valor_literal"],
    "normalized": ["normalized", "valor_normalizado", "normalizado"],
    "evidence": ["evidence", "evidencia", "evidência", "citacao", "citação"],
    "page": ["pagina", "página", "page", "paginas"],
    "obs": ["observacao", "observação", "obs", "observacoes", "notas"],
}
REQUIRED = ("edital", "field", "status", "value", "evidence")

# Formato esperado do valor normalizado, por tipo de campo
NORMALIZED_RE = {
    "date": r"\d{4}-\d{2}-\d{2}",
    "datetime": r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?",
    "months": r"\d+",
    "days": r"\d+",
    "money": r"\d+(\.\d{1,2})?",
    "percent_or_money": r"\d+(\.\d{1,2})?",
}
BY_NAME = {spec.name: fid for fid, spec in FIELDS.items()}


def map_columns(header: list[str]) -> dict[str, str]:
    """Descobre qual coluna do cabeçalho faz cada papel (edital, campo, status...)."""
    lower = {h.strip().lower(): h for h in header}
    cols = {}
    for role, names in ALIASES.items():
        for name in names:
            if name in lower:
                cols[role] = lower[name]
                break
    return cols


def split(cell, sep: str = SEP) -> list[str]:
    """'a | b | c' -> ['a', 'b', 'c'] (célula vazia vira lista vazia)."""
    return [p.strip() for p in str(cell or "").split(sep) if p.strip()]


def field_id(name: str) -> str | None:
    """Aceita o código do campo (T1) ou o nome (tipo_proponente)."""
    name = name.strip()
    return name.upper() if name.upper() in FIELDS else BY_NAME.get(name)


def read_tsv(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return reader.fieldnames or [], list(reader)


def read_gold(path: Path) -> dict[tuple[str, str], dict]:
    """Gabarito como {(edital, campo): {status, values, normalized, obs}}."""
    header, rows = read_tsv(path)
    cols = map_columns(header)
    gold = {}
    for row in rows:
        g = lambda role: (row.get(cols.get(role, ""), "") or "").strip()  # noqa: E731
        fid = field_id(g("field"))
        if fid is None:
            continue
        gold[(g("edital"), fid)] = {
            "status": g("status").lower(), "values": split(g("value")),
            "normalized": split(g("normalized")), "obs": g("obs"),
        }
    return gold


def check_rows(rows: list[dict], cols: dict[str, str], get_doc, check_evidence) -> list[tuple[int, str]]:
    """Problemas encontrados, como (linha do arquivo, mensagem). A linha 1 é o cabeçalho."""
    problems, seen = [], defaultdict(set)
    docs = {}
    for i, row in enumerate(rows, start=2):
        g = lambda role: (row.get(cols[role]) or "").strip() if role in cols else ""  # noqa: E731
        edital, status = g("edital"), g("status").lower()
        fid = field_id(g("field"))
        if fid is None:
            problems.append((i, f"unknown field '{g('field')}'"))
            continue
        if fid in seen[edital]:
            problems.append((i, f"{edital} {fid}: duplicated line"))
        seen[edital].add(fid)
        spec = FIELDS[fid]
        tag = f"{edital} {fid}"

        # Status e campos vazios
        if status not in STATUSES:
            problems.append((i, f"{tag}: status '{status}' (use extraido or nao_informado)"))
            continue
        values, quotes, pages = split(g("value")), split(g("evidence")), split(g("page"))
        if status == "nao_informado":
            if values or quotes:
                problems.append((i, f"{tag}: nao_informado must have empty value and evidence"))
            if "obs" in cols and not g("obs"):
                problems.append((i, f"{tag}: nao_informado without the searched terms in obs (warning)"))
            continue
        if not values or not quotes:
            problems.append((i, f"{tag}: extraido needs value and evidence"))
            continue

        # Quantidade de itens
        if not spec.multivalued and (len(values) > 1 or len(quotes) > 1) and "conflito" not in g("obs").lower():
            problems.append((i, f"{tag}: single-valued field with several items (mark 'conflito' in obs if intended)"))
        if len(values) != len(quotes):
            problems.append((i, f"{tag}: {len(values)} value(s) but {len(quotes)} evidence(s)"))
        if pages and len(pages) not in (1, len(quotes)):
            problems.append((i, f"{tag}: {len(pages)} page(s) for {len(quotes)} evidence(s)"))

        # Formato do valor normalizado
        norm = g("normalized")
        pattern = NORMALIZED_RE.get(spec.kind)
        if pattern and "normalized" in cols:
            for n in split(norm):
                if not re.fullmatch(pattern, n):
                    problems.append((i, f"{tag}: normalized '{n}' not in format {spec.kind}"))
            if not norm and spec.kind not in ("money", "percent_or_money"):
                problems.append((i, f"{tag}: normalized value missing ({spec.kind})"))

        # Cada citação precisa existir no PDF e conter o valor
        if edital not in docs:
            try:
                docs[edital] = get_doc(edital)
            except Exception as e:
                docs[edital] = None
                problems.append((i, f"{edital}: cannot load the call ({e.__class__.__name__}: {e})"))
        doc = docs[edital]
        if doc is None:
            continue
        for k, (value, quote) in enumerate(zip(values, quotes), start=1):
            item = f"{tag} item {k}" if len(quotes) > 1 else tag
            if len(quote) > MAX_EVIDENCE:
                problems.append((i, f"{item}: evidence has {len(quote)} chars (max {MAX_EVIDENCE})"))
                continue
            res = check_evidence(quote, value, doc)
            if not res.ok:
                problems.append((i, f"{item}: {res.reason}"))
                continue
            page = pages[k - 1] if len(pages) == len(quotes) else (pages[0] if pages else "")
            if page and page.isdigit() and res.page is not None and int(page) != res.page:
                problems.append((i, f"{item}: page {page} in the file, quote found on page {res.page} (warning)"))

    # Todo edital precisa ter os 18 campos
    counts = Counter(row.get(cols["edital"], "").strip() for row in rows)
    for edital, n in counts.items():
        missing = sorted(set(FIELDS) - seen[edital])
        if n != len(FIELDS) or missing:
            problems.append((0, f"{edital}: {n} line(s); missing fields: {', '.join(missing) or '-'}"))
    return problems


def main():
    ap = argparse.ArgumentParser(description="Confere um gabarito TSV antes do commit.")
    ap.add_argument("tsv")
    args = ap.parse_args()

    header, rows = read_tsv(Path(args.tsv))
    cols = map_columns(header)
    print("columns:", {role: cols.get(role, "-") for role in ALIASES})
    missing = [r for r in REQUIRED if r not in cols]
    if missing:
        sys.exit(f"missing required columns: {missing}. Header found: {header}")

    # Importados aqui para a leitura do gabarito não depender do texto extraído
    from editais.corpus import load_call
    from editais.evidence import check_evidence, index_document

    problems = check_rows(rows, cols, lambda e: index_document(load_call(e)[1]), check_evidence)
    editais = sorted({r.get(cols["edital"], "").strip() for r in rows})
    print(f"{len(rows)} line(s), {len(editais)} call(s): {', '.join(editais)}")
    for line, msg in sorted(problems):
        print(f"  line {line or '-'}: {msg}")
    warnings = sum("(warning)" in m for _, m in problems)
    errors = len(problems) - warnings
    print(f"\n{errors} error(s), {warnings} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
