"""Avaliação com o DeepEval, como camada complementar à avaliação principal (D50, D56).

Dois usos, com propósitos diferentes:

1. `gabarito` (determinístico, sem juiz): cada campo de cada modo vira um LLMTestCase do DeepEval
   (actual_output = valor extraído, expected_output = valor do gabarito) e é medido por duas
   métricas próprias que reaproveitam o comparador de evaluation.py:
     - CorrecaoGabarito: 1 (correto ou "não informado" correto), 0,5 (parcial), 0 (resto);
     - SemErroSilencioso: 0 se o sistema afirmou um valor errado sem aviso (errado, inventado), 1 se não.
   Os números têm de bater com os de `python -m editais.evaluation`: é a mesma régua, no formato
   do DeepEval, para rodar como teste (`deepeval test run evals/test_deepeval.py`).

2. `juiz` (LLM como juiz): roda a métrica G-Eval nos campos de texto e lista que o autor julgou à
   mão (gold/julgamentos_teste_v0.csv) e mede a concordância do juiz com o julgamento humano.
   Responde "um juiz automático poderia substituir esse julgamento manual?". Não substitui os
   resultados principais: o julgamento humano é a referência.

Uso:
  python -m editais.deepeval_eval gabarito gold/gabarito_teste_v0.tsv --judgments gold/julgamentos_teste_v0.csv
  python -m editais.deepeval_eval juiz gold/julgamentos_teste_v0.csv --judge ollama:qwen3.5:2b
  python -m editais.deepeval_eval juiz gold/julgamentos_teste_v0.csv --judge openrouter:<modelo>

O DeepEval é importado só dentro das funções que precisam dele: o resto do pacote (e os testes
unitários das funções puras) funciona sem ele instalado.
"""
import argparse
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

# Coerência com a execução local (D35): sem telemetria do DeepEval. Precisa vir antes do import dele.
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

from editais.config import NUM_CTX, OLLAMA_URL, OUTPUT_DIR, SEED  # noqa: E402
from editais.evaluation import MODES, evaluate, read_judgments, write_csv  # noqa: E402
from editais.gold import read_gold  # noqa: E402
from editais.schema import FIELDS  # noqa: E402

LABELS = ("correto", "parcial", "errado")
CORRECTNESS_SCORE = {"correto": 1.0, "nao_informado_correto": 1.0, "parcial": 0.5}
SILENT_ERRORS = {"errado", "inventado"}

# Faixas fixadas antes de rodar o juiz (D56): nota do G-Eval (0 a 1) -> categoria humana
JUDGE_CUTS = (0.25, 0.75)     # < 0,25 errado; 0,25 a 0,75 parcial; >= 0,75 correto

GEVAL_STEPS = [
    "Leia o campo pedido no 'input' e compare o 'actual output' (valor extraído pelo sistema) com o "
    "'expected output' (valor anotado por um humano no edital, que é a referência).",
    "Considere apenas se o actual output traz a mesma informação que o expected output; ignore "
    "diferenças de redação, maiúsculas, pontuação e formato de data ou de valor.",
    "Se o expected output tem vários itens separados por '|', verifique quantos deles aparecem no "
    "actual output. Todos os itens e nada a mais é correto; só uma parte é parcialmente correto.",
    "Penalize fortemente informação que contradiz o expected output ou que trata de outro assunto "
    "(por exemplo, um valor ou requisito de outra seção ou de outro financiador).",
    "Dê nota máxima só se a informação for equivalente, nota intermediária se for parcialmente "
    "correta e nota mínima se for errada ou de outro assunto.",
]


# ---------- funções puras (testáveis sem o DeepEval)

def correctness_score(category: str) -> float:
    return CORRECTNESS_SCORE.get(category, 0.0)


def silent_error_score(category: str) -> float:
    return 0.0 if category in SILENT_ERRORS else 1.0


def label_from_score(score: float, cuts: tuple[float, float] = JUDGE_CUTS) -> str:
    low, high = cuts
    return "correto" if score >= high else ("parcial" if score >= low else "errado")


def field_input(edital: str, fid: str) -> str:
    return f"Campo {fid} ({FIELDS[fid].name.replace('_', ' ')}) do edital {edital}"


def case_from_row(row: dict) -> dict:
    """Linha do evaluate() -> argumentos de um LLMTestCase (e metadados para o relatório)."""
    if row["system_status"] in ("extraido", ""):
        actual = row["system_value"] or f"[{row['categoria']}]"
    else:
        actual = "não informado" if row["system_status"] == "nao_informado" else f"[{row['system_status']}]"
    return {
        "input": field_input(row["edital_id"], row["field_id"]),
        "actual_output": actual,
        "expected_output": row["gold_value"] if row["gold_status"] == "extraido" else "não informado",
        "additional_metadata": {k: row[k] for k in ("mode", "edital_id", "field_id", "categoria")},
    }


def cohen_kappa(a: list[str], b: list[str], labels=LABELS) -> float | None:
    """Kappa de Cohen (sem pesos) entre duas listas de rótulos do mesmo tamanho."""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[label] * cb[label] for label in labels) / (n * n)
    return None if expected == 1 else (observed - expected) / (1 - expected)


def agreement(human: list[str], judge: list[str]) -> dict:
    n = len(human)
    exact = sum(h == j for h, j in zip(human, judge))
    binary = sum((h == "correto") == (j == "correto") for h, j in zip(human, judge))
    kappa = cohen_kappa(human, judge)
    return {
        "casos": n,
        "concordancia_3_classes": f"{exact}/{n}",
        "concordancia_binaria": f"{binary}/{n}",
        "kappa_3_classes": "" if kappa is None else round(kappa, 2),
    }


def confusion(human: list[str], judge: list[str]) -> list[dict]:
    c = Counter(zip(human, judge))
    return [{"humano": h, **{f"juiz_{j}": c[(h, j)] for j in LABELS}} for h in LABELS]


def read_judged_rows(path: Path, exclude_modes=()) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f)
                if (r.get("julgamento") or "").strip().lower() in LABELS and r["mode"] not in exclude_modes]
    for r in rows:
        r["julgamento"] = r["julgamento"].strip().lower()
    return rows


# ---------- objetos do DeepEval

def make_case(kwargs: dict):
    from deepeval.test_case import LLMTestCase
    kwargs = dict(kwargs)
    meta = kwargs.pop("additional_metadata", None)
    if meta is None:
        return LLMTestCase(**kwargs)
    try:                                    # 4.x: 'metadata'; versões antigas: 'additional_metadata'
        return LLMTestCase(**kwargs, metadata=meta)
    except TypeError:
        return LLMTestCase(**kwargs, additional_metadata=meta)


def case_metadata(case) -> dict:
    return getattr(case, "metadata", None) or getattr(case, "additional_metadata", None) or {}


def _base_metric():
    from deepeval.metrics import BaseMetric
    return BaseMetric


def make_metrics(threshold: float = 1.0) -> list:
    """As duas métricas determinísticas. A categoria vem pronta do comparador de evaluation.py,
    nos metadados do caso de teste; aqui ela só vira nota no formato do DeepEval."""
    BaseMetric = _base_metric()

    class _CategoryMetric(BaseMetric):
        name = ""
        score_of = staticmethod(lambda category: 0.0)

        def __init__(self, threshold: float = threshold):
            self.threshold = threshold
            self.async_mode = False
            self.strict_mode = False
            self.include_reason = True
            self.evaluation_model = None
            self.error = None
            self.score = self.reason = self.success = None

        def measure(self, case, *args, **kwargs) -> float:
            category = case_metadata(case).get("categoria", "")
            self.score = self.score_of(category)
            self.reason = f"categoria do comparador: {category}"
            self.success = self.score >= self.threshold
            return self.score

        async def a_measure(self, case, *args, **kwargs) -> float:
            return self.measure(case)

        def is_successful(self) -> bool:
            return bool(self.success) and self.error is None

        @property
        def __name__(self):
            return self.name

    class CorrecaoGabarito(_CategoryMetric):
        name = "Correcao (gabarito)"
        score_of = staticmethod(correctness_score)

    class SemErroSilencioso(_CategoryMetric):
        name = "Sem erro silencioso"
        score_of = staticmethod(silent_error_score)

    return [CorrecaoGabarito(), SemErroSilencioso()]


def make_judge(spec: str):
    """Juiz para o G-Eval. spec = 'ollama:<modelo>' ou 'openrouter:<modelo>'.

    Implementado com requests (já é dependência do projeto), sem LiteLLM: as chamadas seguem os
    parâmetros fixos do sistema (temperatura 0, seed 42, think desligado no Ollama)."""
    import requests
    from deepeval.models import DeepEvalBaseLLM

    provider, _, model = spec.partition(":")
    if provider not in ("ollama", "openrouter") or not model:
        raise ValueError("use --judge ollama:<model> or openrouter:<model>")

    class Judge(DeepEvalBaseLLM):
        def __init__(self):
            self.provider, self.model_id = provider, model
            try:
                super().__init__(spec)
            except TypeError:
                super().__init__()

        def load_model(self):
            return self.model_id

        def _chat(self, prompt: str, schema=None) -> str:
            messages = [{"role": "user", "content": prompt}]
            if self.provider == "ollama":
                from editais.llm import inline_refs
                payload = {"model": self.model_id, "messages": messages, "stream": False, "think": False,
                           "options": {"temperature": 0, "seed": SEED, "num_ctx": NUM_CTX}}
                if schema is not None:
                    payload["format"] = inline_refs(schema.model_json_schema())
                r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=300)
                r.raise_for_status()
                return r.json().get("message", {}).get("content", "")
            key = os.environ.get("OPENROUTER_API_KEY")
            if not key:
                raise RuntimeError("set OPENROUTER_API_KEY to use an OpenRouter judge")
            payload = {"model": self.model_id, "messages": messages, "temperature": 0, "seed": SEED}
            if schema is not None:
                payload["response_format"] = {"type": "json_object"}
                messages[0]["content"] += ("\n\nResponda apenas com um JSON neste formato: "
                                           + json.dumps(schema.model_json_schema(), ensure_ascii=False))
            r = requests.post("https://openrouter.ai/api/v1/chat/completions", json=payload, timeout=300,
                              headers={"Authorization": f"Bearer {key}"})
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]

        def generate(self, prompt: str, schema=None, *args, **kwargs):
            raw = self._chat(prompt, schema)
            if schema is None:
                return raw
            start, end = raw.find("{"), raw.rfind("}")
            return schema.model_validate_json(raw[start:end + 1] if start >= 0 else raw)

        async def a_generate(self, prompt: str, schema=None, *args, **kwargs):
            return self.generate(prompt, schema)

        def get_model_name(self):
            return spec

    return Judge()


def make_geval(judge):
    from deepeval.metrics import GEval
    try:                                    # nome novo (4.x) e nome antigo do enum
        from deepeval.test_case import SingleTurnParams as Params
    except ImportError:
        from deepeval.test_case import LLMTestCaseParams as Params
    return GEval(
        name="Correcao (juiz)",
        evaluation_steps=GEVAL_STEPS,
        evaluation_params=[Params.INPUT, Params.ACTUAL_OUTPUT, Params.EXPECTED_OUTPUT],
        model=judge, threshold=JUDGE_CUTS[1], async_mode=False, verbose_mode=False,
    )


# ---------- comandos

def run_gold(gold_path: Path, modes, judgments_path: Path | None, root: Path = OUTPUT_DIR):
    """Casos de teste e notas de todos os campos de todos os modos (modo `gabarito`)."""
    rows = evaluate(read_gold(gold_path), modes, root=root, judgments=read_judgments(judgments_path))
    rows = [r for r in rows if r["categoria"] != "ausente"]
    metrics = make_metrics()
    out = []
    for row in rows:
        case = make_case(case_from_row(row))
        scores = {m.__name__: m.measure(case) for m in metrics}
        out.append({**{k: row[k] for k in ("mode", "edital_id", "field_id", "categoria")},
                    "expected_output": case.expected_output, "actual_output": case.actual_output,
                    "correcao": scores["Correcao (gabarito)"], "sem_erro_silencioso": scores["Sem erro silencioso"]})
    return out


def summarize_gold(rows: list[dict]) -> list[dict]:
    out = []
    for mode in dict.fromkeys(r["mode"] for r in rows):
        rs = [r for r in rows if r["mode"] == mode]
        n = len(rs)
        out.append({
            "mode": mode, "campos": n,
            "correcao_media": round(sum(r["correcao"] for r in rs) / n, 3),
            "corretos": sum(r["categoria"] == "correto" for r in rs),
            "nao_informado_correto": sum(r["categoria"] == "nao_informado_correto" for r in rs),
            "erros_silenciosos": sum(r["sem_erro_silencioso"] == 0.0 for r in rs),
        })
    return out


def run_judge(judged_path: Path, judge_spec: str, exclude_modes=(), limit: int | None = None):
    """G-Eval em cada campo julgado à mão (modo `juiz`)."""
    rows = read_judged_rows(judged_path, exclude_modes)[:limit]
    metric = make_geval(make_judge(judge_spec))
    out = []
    for i, r in enumerate(rows, start=1):
        case = make_case({
            "input": field_input(r["edital_id"], r["field_id"]),
            "actual_output": r["system_value"] or "não informado",
            "expected_output": r["gold_value"] or "não informado",
        })
        try:
            score, reason, error = metric.measure(case), metric.reason, ""
        except Exception as e:  # um caso com erro do juiz não derruba os outros
            score, reason, error = None, "", f"{e.__class__.__name__}: {e}"[:500]
            if i == 1:
                import traceback
                traceback.print_exc()
        label = label_from_score(score) if score is not None else ""
        out.append({**{k: r[k] for k in ("mode", "edital_id", "field_id")},
                    "humano": r["julgamento"], "juiz": label,
                    "nota_juiz": "" if score is None else round(score, 3), "razao_juiz": reason, "erro": error})
        print(f"[{i}/{len(rows)}] {r['mode']} {r['edital_id']} {r['field_id']}: "
              f"humano={r['julgamento']} juiz={label or 'erro'}" + (f"  [{error[:200]}]" if error else ""),
              flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="DeepEval como camada complementar de avaliação.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gabarito", help="metricas deterministicas contra o gabarito (sem juiz)")
    g.add_argument("gold")
    g.add_argument("--modes", nargs="+", default=list(MODES))
    g.add_argument("--judgments", type=Path)
    j = sub.add_parser("juiz", help="G-Eval nos campos julgados a mao e concordancia com o humano")
    j.add_argument("judged", type=Path)
    j.add_argument("--judge", required=True, help="ollama:<model> or openrouter:<model>")
    j.add_argument("--exclude-modes", nargs="*", default=[],
                   help="modes produced by the judge's own model family (self-preference bias)")
    j.add_argument("--limit", type=int, help="only the first N cases (smoke test)")
    args = ap.parse_args()

    stamp = f"{datetime.now():%Y%m%dT%H%M%S}"
    out_dir = OUTPUT_DIR / "eval"
    if args.cmd == "gabarito":
        rows = run_gold(Path(args.gold), args.modes, args.judgments)
        if not rows:
            raise SystemExit("no extraction found in output/extractions/<mode>/")
        summary = summarize_gold(rows)
        write_csv(out_dir / f"deepeval_gabarito_{stamp}.csv", rows)
        print("\t".join(summary[0]))
        for s in summary:
            print("\t".join(str(v) for v in s.values()))
        print(f"\ndetail: {out_dir / f'deepeval_gabarito_{stamp}.csv'}")
        print("check: corretos, nao_informado_correto and erros_silenciosos must match `python -m editais.evaluation`.")
        return

    rows = run_judge(args.judged, args.judge, args.exclude_modes, args.limit)
    write_csv(out_dir / f"deepeval_juiz_{stamp}.csv", rows)     # gravado antes, para ver os erros
    ok = [r for r in rows if r["juiz"]]
    if not ok:
        raise SystemExit(f"the judge failed on every case; see the 'erro' column in "
                         f"{out_dir / f'deepeval_juiz_{stamp}.csv'}")
    human, judge = [r["humano"] for r in ok], [r["juiz"] for r in ok]
    summary = {"juiz": args.judge, "cortes": f"{JUDGE_CUTS[0]}/{JUDGE_CUTS[1]}",
               "falhas_do_juiz": len(rows) - len(ok), **agreement(human, judge)}
    write_csv(out_dir / f"deepeval_juiz_resumo_{stamp}.csv", [summary])
    write_csv(out_dir / f"deepeval_juiz_confusao_{stamp}.csv", confusion(human, judge))
    print("\n" + "\n".join(f"{k}: {v}" for k, v in summary.items()))
    print("\nconfusion (rows = human, columns = judge):")
    for c in confusion(human, judge):
        print(f"  {c['humano']:<8} " + "  ".join(f"{k[5:]}={v}" for k, v in c.items() if k != "humano"))
    print(f"\ndetail: {out_dir / f'deepeval_juiz_{stamp}.csv'}")


if __name__ == "__main__":
    main()
