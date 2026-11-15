import importlib.util
from pathlib import Path

from editais.evidence import check_evidence, index_lines
from editais.schema import FIELDS

spec = importlib.util.spec_from_file_location("check_gold", Path(__file__).parents[1] / "scripts" / "check_gold.py")
cg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cg)

DOC = index_lines([
    (1, "3.1. Recursos no valor global de até R$ 2.000.000,00 (dois milhões de reais)."),
    (2, "O prazo de execução do projeto deverá ser de até 24 meses."),
    (3, "Serão apoiados projetos nas temáticas: a) Agronegócio; b) Biotecnologia."),
])
HEADER = ["edital_id", "field_id", "status", "valor", "valor_normalizado", "evidencia", "pagina", "obs"]
COLS = cg.map_columns(HEADER)


def row(field, status="nao_informado", valor="", norm="", evid="", pag="", obs="procurei: x"):
    return dict(zip(HEADER, ["X-1", field, status, valor, norm, evid, pag, obs]))


def full(**overrides):
    rows = {f: row(f) for f in FIELDS}
    rows.update(overrides)
    return list(rows.values())


def run(rows):
    return cg.check_rows(rows, COLS, lambda e: DOC, check_evidence)


def test_clean_file_has_no_problems():
    rows = full(
        L1=row("L1", "extraido", "R$ 2.000.000,00", "2000000.00",
               "Recursos no valor global de até R$ 2.000.000,00", "1"),
        P4=row("P4", "extraido", "24 meses", "24", "deverá ser de até 24 meses", "2"),
        E2=row("E2", "extraido", "Agronegócio | Biotecnologia", "", "a) Agronegócio | b) Biotecnologia", "3"),
    )
    assert run(rows) == []


def test_paraphrase_wrong_page_and_bad_format_are_reported():
    rows = full(
        L1=row("L1", "extraido", "R$ 2.000.000,00", "2.000.000", "valor total de R$ 2.000.000,00", "1"),
        P4=row("P4", "extraido", "24 meses", "24", "deverá ser de até 24 meses", "5"),
    )
    msgs = [m for _, m in run(rows)]
    assert any("not found literally" in m for m in msgs)
    assert any("not in format money" in m for m in msgs)
    assert any("page 5" in m and "(warning)" in m for m in msgs)


def test_missing_and_duplicated_fields_and_bad_status():
    rows = full(T1=row("T1", "incerto"))
    rows = [r for r in rows if r["field_id"] != "E6"] + [row("P1")]
    msgs = [m for _, m in run(rows)]
    assert any("status 'incerto'" in m for m in msgs)
    assert any("duplicated" in m for m in msgs)
    assert any("missing fields: E6" in m for m in msgs)


def test_field_names_are_accepted_and_items_must_pair():
    rows = full(E2=row("E2", "extraido", "Agronegócio | Biotecnologia", "", "a) Agronegócio", "3"))
    rows[[r["field_id"] for r in rows].index("P1")]["field_id"] = "inicio_submissao"
    msgs = [m for _, m in run(rows)]
    assert any("2 value(s) but 1 evidence(s)" in m for m in msgs)
    assert not any("unknown field" in m for m in msgs)
