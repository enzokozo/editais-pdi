"""Funções puras da camada DeepEval. Não precisam do DeepEval instalado."""
import json

import pytest

from editais import deepeval_eval as de


def test_scores_follow_the_categories_of_the_comparator():
    assert de.correctness_score("correto") == 1.0
    assert de.correctness_score("nao_informado_correto") == 1.0
    assert de.correctness_score("parcial") == 0.5
    for cat in ("errado", "inventado", "falso_nao_informado", "incerto", "falha"):
        assert de.correctness_score(cat) == 0.0
    for cat in ("errado", "inventado", "falso_nao_informado"):
        assert de.silent_error_score(cat) == 0.0
    for cat in ("correto", "nao_informado_correto", "incerto", "falha"):   # certos ou visíveis
        assert de.silent_error_score(cat) == 1.0


@pytest.mark.parametrize("score,label", [(0.0, "errado"), (0.24, "errado"), (0.25, "parcial"),
                                         (0.74, "parcial"), (0.75, "correto"), (1.0, "correto")])
def test_label_from_score_uses_fixed_cuts(score, label):
    assert de.label_from_score(score) == label


def test_cohen_kappa():
    assert de.cohen_kappa(["correto", "errado"], ["correto", "errado"]) == 1.0
    # concordância igual à esperada pelo acaso -> 0
    assert de.cohen_kappa(["correto", "errado", "correto", "errado"],
                          ["correto", "correto", "errado", "errado"]) == pytest.approx(0.0)
    assert de.cohen_kappa([], []) is None
    assert de.cohen_kappa(["correto"], ["correto"]) is None     # só uma classe: kappa indefinido


def test_agreement_and_confusion():
    human = ["correto", "parcial", "errado", "parcial"]
    judge = ["correto", "correto", "errado", "parcial"]
    a = de.agreement(human, judge)
    assert a["concordancia_3_classes"] == "3/4"
    assert a["concordancia_binaria"] == "3/4"
    conf = {c["humano"]: c for c in de.confusion(human, judge)}
    assert conf["parcial"]["juiz_correto"] == 1 and conf["parcial"]["juiz_parcial"] == 1


def row(**kw):
    base = {"mode": "hybrid", "edital_id": "X-1", "field_id": "L2", "gold_status": "extraido",
            "gold_value": "R$ 100.000,00", "system_status": "extraido", "system_value": "R$ 100.000,00",
            "categoria": "correto"}
    return base | kw


def test_case_from_row():
    c = de.case_from_row(row())
    assert c["input"].startswith("Campo L2 (valor min proposta) do edital X-1")
    assert c["actual_output"] == c["expected_output"] == "R$ 100.000,00"
    assert c["additional_metadata"]["categoria"] == "correto"
    c = de.case_from_row(row(gold_status="nao_informado", gold_value="", system_status="incerto",
                             system_value="", categoria="incerto"))
    assert c["expected_output"] == "não informado"
    assert c["actual_output"] == "[incerto]"
    c = de.case_from_row(row(system_status="nao_informado", system_value="", categoria="falso_nao_informado"))
    assert c["actual_output"] == "não informado"


def test_read_judged_rows_filters_labels_and_modes(tmp_path):
    p = tmp_path / "j.csv"
    p.write_text("mode,edital_id,field_id,gold_value,system_value,auto,julgamento,justificativa\n"
                 "llm,X-1,E1,a,b,verificar,Correto ,ok\n"
                 "hybrid,X-1,E2,a,b,verificar,,\n"
                 "llm_gpt4omini,X-1,E3,a,b,verificar,errado,x\n", encoding="utf-8")
    rows = de.read_judged_rows(p, exclude_modes=["llm_gpt4omini"])
    assert [(r["field_id"], r["julgamento"]) for r in rows] == [("E1", "correto")]


def test_run_gold_matches_the_main_evaluation(tmp_path, monkeypatch):
    """A camada DeepEval usa as categorias do evaluation.py: as contagens precisam bater."""
    pytest.importorskip("deepeval")
    gold = tmp_path / "gold.tsv"
    gold.write_text("ID_edital\tcampo\tstatus\tvalue\tnormalized\tevidence\tobservacao\n"
                    "X-1\tL2\textraido\tR$ 100.000,00\t100000.00\tR$ 100.000,00\t\n"
                    "X-1\tT2\tnao_informado\t\t\t\tprocurei\n", encoding="utf-8")
    ext = tmp_path / "extractions" / "hybrid"
    ext.mkdir(parents=True)
    (ext / "X-1.json").write_text(json.dumps({"fields": [
        {"field_id": "L2", "status": "extraido", "value": "R$ 600.000,00", "normalized": "600000.00"},
        {"field_id": "T2", "status": "extraido", "value": "doutorado", "normalized": None},
    ]}), encoding="utf-8")
    rows = de.run_gold(gold, ["hybrid"], None, root=tmp_path)
    s = de.summarize_gold(rows)[0]
    assert {r["field_id"]: r["categoria"] for r in rows} == {"L2": "errado", "T2": "inventado"}
    assert s["erros_silenciosos"] == 2 and s["corretos"] == 0
