"""Testes de regressão de qualidade com o DeepEval (D50, D56).

Rodar com:  deepeval test run evals/test_deepeval.py
(ou pytest evals/ -q). Precisa das extrações em output/extractions/ e do gabarito de teste;
sem elas, os testes são pulados.

O que é testado, sem LLM juiz:
  1. invariante das regras: o modo `rules` nunca produz erro silencioso (errado, inventado ou
     falso "não informado");
  2. regressão: nenhum modo pode piorar em relação à linha de base registrada em baseline.json
     (os números da avaliação de 15/11). Para gerar o arquivo de novo:
     python -m editais.deepeval_eval gabarito gold/gabarito_teste_v0.tsv --judgments gold/julgamentos_teste_v0.csv --baseline evals/baseline.json
"""
import json
from pathlib import Path

import pytest

deepeval = pytest.importorskip("deepeval")
from deepeval import assert_test  # noqa: E402

from editais.config import OUTPUT_DIR, PROJECT_ROOT  # noqa: E402
from editais.deepeval_eval import case_from_row, make_case, make_metrics, run_gold, summarize_gold  # noqa: E402
from editais.evaluation import evaluate, read_judgments  # noqa: E402
from editais.gold import read_gold  # noqa: E402

GOLD = PROJECT_ROOT / "gold" / "gabarito_teste_v0.tsv"
JUDGMENTS = PROJECT_ROOT / "gold" / "julgamentos_teste_v0.csv"
BASELINE = json.loads((Path(__file__).parent / "baseline.json").read_text(encoding="utf-8"))

if not (OUTPUT_DIR / "extractions").exists():
    pytest.skip("no output/extractions/ (run the pipeline first)", allow_module_level=True)


def rows_of(mode: str) -> list[dict]:
    rows = evaluate(read_gold(GOLD), [mode], judgments=read_judgments(JUDGMENTS))
    return [r for r in rows if r["categoria"] != "ausente"]


RULE_ROWS = rows_of("rules")


@pytest.mark.parametrize("row", RULE_ROWS, ids=lambda r: f"{r['edital_id']}-{r['field_id']}")
def test_rules_never_make_silent_errors(row):
    silent = make_metrics()[1]          # SemErroSilencioso, limiar 1
    assert_test(make_case(case_from_row(row)), [silent])


@pytest.mark.parametrize("mode", sorted(BASELINE))
def test_no_regression_against_baseline(mode):
    rows = run_gold(GOLD, [mode], JUDGMENTS)
    if not rows:
        pytest.skip(f"no extractions for {mode}")
    s = summarize_gold(rows)[0]
    base = BASELINE[mode]
    assert s["corretos"] >= base["min_corretos"], s
    assert s["erros_silenciosos"] <= base["max_erros_silenciosos"], s
