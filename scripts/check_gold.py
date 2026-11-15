"""Check a gold-standard TSV before committing it (format, literal quotes, normalized values).

It reads only the annotation and the extracted text of each call; no extraction mode runs,
so it can be used on the blind test set. It prints line numbers and reasons, not content.

Usage:
  python scripts/check_gold.py gold/gabarito_teste_v0.tsv
  python scripts/check_gold.py gold/gabarito_campos_v0.tsv
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict

from editais.schema import FIELDS

STATUSES = {"extraido", "nao_informado"}
SEP = " | "
MAX_EVIDENCE = 400

# accepted header names for each role (the first one found is used)
ALIASES = {
    "edital": ["edital_id", "id_edital", "edital"],
    "field": ["field_id", "campo", "campo_id", "id_campo"],
    "status": ["status"],
    "value": ["valor", "valor_literal", "value"],
    "normalized": ["valor_normalizado", "normalizado", "normalized"],
    "evidence": ["evidencia", "evidência", "evidence", "citacao", "citação"],
    "page": ["pagina", "página", "page", "paginas"],
    "obs": ["obs", "observacao", "observação", "observacoes", "notas"],
}
REQUIRED = ("edital", "field", "status", "value", "evidence")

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
    lower = {h.strip().lower(): h for h in header}
    cols = {}
    for role, names in ALIASES.items():
        for n in names:
            if n in lower:
                cols[role] = lower[n]
                break
    return cols


def split(cell: str) -> list[str]:
    return [p.strip() for p in (cell or "").split(SEP.strip())] if (cell or "").strip() else []


def check_rows(rows: list[dict], cols: dict[str, str], get_doc, check_evidence) -> list[tuple[int, str]]:
    """Problems as (line number in the file, message). Line 1 is the header."""
    problems, seen = [], defaultdict(set)
    docs = {}
    for i, row in enumerate(rows, start=2):
        g = lambda role: (row.get(cols[role]) or "").strip() if role in cols else ""  # noqa: E731
        edital, field, status = g("edital"), g("field"), g("status").lower()
        fid = field.upper() if field.upper() in FIELDS else BY_NAME.get(field)
        if fid is None:
            problems.append((i, f"unknown field '{field}'"))
            continue
        if fid in seen[edital]:
            problems.append((i, f"{edital} {fid}: duplicated line"))
        seen[edital].add(fid)
        spec = FIELDS[fid]
        tag = f"{edital} {fid}"

        if status not in STATUSES:
            problems.append((i, f"{tag}: status '{status}' (use extraido or nao_informado)"))
            continue
        values, quotes = split(g("value")), split(g("evidence"))
        pages = split(g("page"))
        if status == "nao_informado":
            if values or quotes:
                problems.append((i, f"{tag}: nao_informado must have empty value and evidence"))
            if "obs" in cols and not g("obs"):
                problems.append((i, f"{tag}: nao_informado without the searched terms in obs (warning)"))
            continue

        if not values or not quotes:
            problems.append((i, f"{tag}: extraido needs value and evidence"))
            continue
        if not spec.multivalued and (len(values) > 1 or len(quotes) > 1) and "conflito" not in g("obs").lower():
            problems.append((i, f"{tag}: single-valued field with several items (mark 'conflito' in obs if intended)"))
        if len(values) != len(quotes):
            problems.append((i, f"{tag}: {len(values)} value(s) but {len(quotes)} evidence(s)"))
        if pages and len(pages) not in (1, len(quotes)):
            problems.append((i, f"{tag}: {len(pages)} page(s) for {len(quotes)} evidence(s)"))

        norm = g("normalized")
        pattern = NORMALIZED_RE.get(spec.kind)
        if pattern and "normalized" in cols:
            for n in split(norm):
                if not re.fullmatch(pattern, n):
                    problems.append((i, f"{tag}: normalized '{n}' not in format {spec.kind}"))
            if not norm and spec.kind not in ("money", "percent_or_money"):
                problems.append((i, f"{tag}: normalized value missing ({spec.kind})"))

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

    counts = Counter(row.get(cols["edital"], "").strip() for row in rows)
    for edital, n in counts.items():
        missing = sorted(set(FIELDS) - seen[edital])
        if n != len(FIELDS) or missing:
            problems.append((0, f"{edital}: {n} line(s); missing fields: {', '.join(missing) or '-'}"))
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tsv")
    args = ap.parse_args()

    with open(args.tsv, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter="\t")
        header, rows = reader.fieldnames or [], list(reader)
    cols = map_columns(header)
    print("columns:", {role: cols.get(role, "-") for role in ALIASES})
    missing = [r for r in REQUIRED if r not in cols]
    if missing:
        sys.exit(f"missing required columns: {missing}. Header found: {header}")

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
