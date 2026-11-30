"""Pipeline completo: uma execução do CrewAI Flow por edital (D13, D24).

    Agente de Varredura      -> carrega o documento principal indicado no documentos_principais.csv
    Agente de Extração       -> os 18 campos, pela cascata de regras e LLM
    Agente de Consolidação   -> consistência, JSON e linhas da planilha de revisão

Os editais são processados um depois do outro (só há uma GPU, D13). O tempo de cada
etapa é registrado, e o resumo mostra a taxa de sucesso (TSE) e a latência mediana.

Modos (D16, D45):
  hybrid  regras primeiro e LLM nos campos que elas não acharam (padrão; alimenta a planilha)
  rules   só regras
  llm     LLM nos 18 campos, com a mesma busca de trechos

Uso:
  python -m editais.pipeline FAPEMIG-192 FAPEMIG-116 FAPEMIG-132
  python -m editais.pipeline FAPEMIG-116 --mode rules
  python -m editais.pipeline FAPEMIG-116 --model hf.co/unsloth/Qwen3.5-2B-GGUF:Q4_K_M
"""
import argparse
import csv
import statistics
import time
from datetime import datetime

from crewai.flow.flow import Flow, listen, start
from pydantic import BaseModel

from editais.config import DEFAULT_MODEL, OUTPUT_DIR
from editais.consolidation import check_consistency, review_rows, save_json, write_review_sheet
from editais.corpus import load_call
from editais.evidence import index_document
from editais.llm_extraction import CallStats, combine, extract_with_llm
from editais.rules import extract_with_rules
from editais.schema import FIELDS, EditalExtraction, FieldRecord, Status

MODES = ("hybrid", "rules", "llm")


# ----------------------------------------------------------------------------- etapas (funções simples)
def scan_step(edital_id: str) -> tuple[dict, dict]:
    """Varredura: carrega o documento principal do edital (escolhido no documentos_principais.csv)."""
    return load_call(edital_id)


def extraction_step(doc: dict, mode: str = "hybrid", model: str = DEFAULT_MODEL
                    ) -> tuple[list[FieldRecord], list[CallStats]]:
    """Extração: a cascata de regras e LLM, conforme o modo."""
    located = index_document(doc)
    if mode == "rules":
        return extract_with_rules(located), []
    if mode == "llm":
        records, calls = extract_with_llm(located, list(FIELDS), model)
        return [records[f] for f in FIELDS], calls
    rule_records = extract_with_rules(located)
    todo = [r.field_id for r in rule_records if r.status != Status.EXTRAIDO]
    records, calls = extract_with_llm(located, todo, model) if todo else ({}, [])
    return combine(rule_records, records), calls


def consolidation_step(edital_id: str, row: dict, doc: dict, fields: list[FieldRecord], mode: str = "hybrid"):
    """Consolidação: monta o registro do edital, confere, salva o JSON e prepara a revisão."""
    ext = EditalExtraction(edital_id=edital_id, source=edital_id.split("-")[0].lower(),
                           document_id=row["id_anexo"], document_hash=doc["sha256"], fields=fields)
    issues = check_consistency(ext)
    save_json(ext, issues, OUTPUT_DIR / "extractions" / mode)
    return ext, issues, review_rows(ext, issues)


# ----------------------------------------------------------------------------- flow
class CallState(BaseModel):
    edital_id: str = ""
    mode: str = "hybrid"
    model: str = DEFAULT_MODEL
    llm_calls: int = 0
    llm_seconds: float = 0.0
    timings: dict[str, float] = {}
    error: str | None = None
    n_extracted: int = 0
    n_pending: int = 0
    rows: list[dict] = []


class CallFlow(Flow[CallState]):
    """Varredura -> Extração -> Consolidação de um edital. Se uma etapa falha, as seguintes são puladas."""

    def _timed(self, name: str, fn, *args):
        if self.state.error:
            return None
        t0 = time.perf_counter()
        try:
            return fn(*args)
        except Exception as e:  # fica registrado para a TSE, sem parar a execução inteira
            self.state.error = f"{name}: {e.__class__.__name__}: {e}"
            return None
        finally:
            self.state.timings[name] = round(time.perf_counter() - t0, 3)

    # Cada etapa recebe o retorno da etapa anterior (é assim que o CrewAI Flow liga os passos)
    @start()
    def scan(self):
        return self._timed("scan", scan_step, self.state.edital_id)

    @listen(scan)
    def extract(self, loaded):
        result = (self._timed("extract", extraction_step, loaded[1], self.state.mode, self.state.model)
                  if loaded else None)
        if not result:
            return loaded, None
        fields, calls = result
        self.state.llm_calls = sum(c.attempts for c in calls)
        self.state.llm_seconds = round(sum(c.seconds for c in calls), 2)
        return loaded, fields

    @listen(extract)
    def consolidate(self, previous):
        loaded, fields = previous
        if self.state.error:
            return self.state
        row, doc = loaded
        result = self._timed("consolidate", consolidation_step, self.state.edital_id, row, doc, fields,
                             self.state.mode)
        if result:
            _, _, rows = result
            self.state.rows = rows
            self.state.n_extracted = sum(r["Status"] == Status.EXTRAIDO for r in rows)
            self.state.n_pending = sum(bool(r["Pendencia"]) for r in rows)
        return self.state


# ----------------------------------------------------------------------------- run
def run(ids: list[str], mode: str = "hybrid", model: str = DEFAULT_MODEL) -> list[CallState]:
    results = []
    for edital_id in ids:
        t0 = time.perf_counter()
        flow = CallFlow()
        flow.kickoff(inputs={"edital_id": edital_id, "mode": mode, "model": model})
        state = flow.state
        state.timings["total"] = round(time.perf_counter() - t0, 3)
        results.append(state)
    return results


def write_run_log(results: list[CallState]) -> str:
    out = OUTPUT_DIR / "runs" / f"run_{datetime.now():%Y%m%dT%H%M%S}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["edital_id", "mode", "model", "ok", "error", "t_scan", "t_extract", "t_consolidate", "t_total",
            "llm_calls", "llm_seconds", "n_extracted", "n_pending"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for s in results:
            t = s.timings
            w.writerow([s.edital_id, s.mode, s.model if s.mode != "rules" else "", s.error is None, s.error or "",
                        t.get("scan"), t.get("extract"), t.get("consolidate"), t.get("total"),
                        s.llm_calls, s.llm_seconds, s.n_extracted, s.n_pending])
    return str(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--mode", choices=MODES, default="hybrid")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    results = run(args.ids, args.mode, args.model)
    ok = [s for s in results if s.error is None]
    if args.mode == "hybrid":   # a planilha de revisão só reflete o modo de uso real
        write_review_sheet([r for s in ok for r in s.rows], OUTPUT_DIR / "revisao_campos.xlsx")
    else:
        print(f"mode {args.mode}: evaluation run, review sheet not updated")
    log = write_run_log(results)

    print("\n===== run summary")
    for s in results:
        status = "OK  " if s.error is None else "FAIL"
        print(f"{status} {s.edital_id}: {s.n_extracted} extracted, {s.n_pending} pending, "
              f"{s.timings.get('total')} s ({s.llm_calls} LLM calls, {s.llm_seconds} s in the LLM)"
              + (f" | {s.error}" if s.error else ""))
    tse = 100 * len(ok) / len(results)
    median = statistics.median(s.timings["total"] for s in results)
    print(f"TSE = {len(ok)}/{len(results)} = {tse:.0f}% | median latency = {median:.2f} s")
    print(f"run log: {log}")


if __name__ == "__main__":
    main()
