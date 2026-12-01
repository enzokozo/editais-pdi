import json

from editais import evaluation as ev
from editais.schema import FIELDS

HEADER = "ID_edital\tid_anexo\tcampo\tnome\tstatus\tvalue\tnormalized\tpagina\tregiao\tevidence\tobservacao\tverificado"


def gold_tsv(tmp_path, lines):
    p = tmp_path / "gold.tsv"
    p.write_text(HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return ev.read_gold(p)


def line(field, status, value="", norm="", obs=""):
    return "\t".join(["X-1", "1", field, FIELDS[field].name, status, value, norm, "1", "corpo", value, obs, ""])


def g(status="extraido", values=(), normalized=(), obs=""):
    return {"status": status, "values": list(values), "normalized": list(normalized), "obs": obs}


def rec(status="extraido", value=None, normalized=None):
    return {"status": status, "value": value, "normalized": normalized}


def test_read_gold_uses_the_real_header(tmp_path):
    gold = gold_tsv(tmp_path, [
        line("T1", "extraido", "empresas brasileiras de qualquer porte"),
        line("E2", "extraido", "Agronegócio | Biotecnologia"),
        line("T2", "nao_informado", obs="sem titulação"),
    ])
    assert gold[("X-1", "T1")]["values"] == ["empresas brasileiras de qualquer porte"]
    assert gold[("X-1", "E2")]["values"] == ["Agronegócio", "Biotecnologia"]
    assert gold[("X-1", "T2")]["status"] == "nao_informado"


def test_typed_values_compare_normalized():
    assert ev.judge("L1", g(normalized=["2000000.00"]), rec(value="R$ 2.000.000,00", normalized="2000000.00")) == "correto"
    assert ev.judge("L2", g(normalized=["100000.00"]), rec(value="R$ 600.000,00", normalized="600000.00")) == "errado"
    assert ev.judge("P2", g(normalized=["2021-07-23 17:00"]),
                    rec(value=["23/7/2021"], normalized="2021-07-23")) == "correto"   # date only


def test_status_categories():
    assert ev.judge("T2", g("nao_informado"), rec("nao_informado")) == "nao_informado_correto"
    assert ev.judge("T2", g(values=["doutor"]), rec("nao_informado")) == "falso_nao_informado"
    assert ev.judge("T2", g("nao_informado"), rec(value="doutor")) == "inventado"
    assert ev.judge("T2", g(values=["doutor"]), rec("incerto", value="x")) == "incerto"
    assert ev.judge("T2", g(values=["doutor"]), rec("falha")) == "falha"
    assert ev.judge("T2", g(values=["doutor"]), None) == "ausente"


def test_text_containment_or_human_check():
    gold = g(values=["empresas brasileiras de qualquer porte, sediadas no Estado de Minas Gerais"])
    assert ev.judge("T1", gold, rec(value="Empresas brasileiras de qualquer porte")) == "correto"
    assert ev.judge("T1", gold, rec(value="pessoa jurídica com sede em MG")) == "verificar"


def test_lists_full_partial_wrong():
    gold = g(values=["Agronegócio", "Biotecnologia"])
    assert ev.judge("E2", gold, rec(value=["a) Agronegócio", "Biotecnologia"])) == "correto"
    assert ev.judge("E2", gold, rec(value=["Agronegócio"])) == "parcial"
    assert ev.judge("E2", gold, rec(value=["Agronegócio", "Biotecnologia", "Saúde"])) == "parcial"
    dates = g(normalized=["2021-05-20"])
    assert ev.judge("P1", dates, rec(value=["x"], normalized="2021-07-23; 2021-08-27")) == "errado"


def test_conflict_accepts_any_annotated_value():
    gold = g(normalized=["2021-05-20", "2021-07-23"], obs="conflito: texto x cronograma")
    assert ev.judge("P2", gold, rec(value=["23/7/2021"], normalized="2021-07-23")) == "correto"


def test_evaluate_and_summary_end_to_end(tmp_path):
    gold = {("X-1", "L1"): g(normalized=["2000000.00"]), ("X-1", "T2"): g("nao_informado"),
            ("X-1", "E2"): g(values=["Agronegócio", "Biotecnologia"]), ("X-1", "L2"): g(normalized=["100000.00"])}
    out = tmp_path / "extractions" / "hybrid"
    out.mkdir(parents=True)
    (out / "X-1.json").write_text(json.dumps({"fields": [
        {"field_id": "L1", "status": "extraido", "value": "R$ 2.000.000,00", "normalized": "2000000.00"},
        {"field_id": "T2", "status": "extraido", "value": "mestre", "normalized": None},
        {"field_id": "E2", "status": "extraido", "value": ["Agronegócio"], "normalized": None},
        {"field_id": "L2", "status": "nao_informado", "value": None, "normalized": None},
    ]}), encoding="utf-8")
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "run_1.csv").write_text("edital_id,mode,ok,t_total\nX-1,hybrid,True,70.5\n", encoding="utf-8")

    rows = ev.evaluate(gold, ["hybrid", "agent"], root=tmp_path,
                       judgments={("hybrid", "X-1", "E2"): "correto"})
    cats = {(r["mode"], r["field_id"]): r["categoria"] for r in rows}
    assert cats[("hybrid", "L1")] == "correto"
    assert cats[("hybrid", "T2")] == "inventado"
    assert cats[("hybrid", "E2")] == "correto"          # human judgment overrides 'parcial'
    assert cats[("hybrid", "L2")] == "falso_nao_informado"
    assert cats[("agent", "L1")] == "ausente"

    summary = {s["mode"]: s for s in ev.summarize(rows, ev.run_stats(["hybrid", "agent"], {"X-1"}, tmp_path))}
    assert summary["hybrid"]["erros_silenciosos"] == 2       # inventado + falso "não informado"
    assert summary["hybrid"]["tse"] == "1/1" and summary["hybrid"]["latencia_mediana_s"] == 70.5
