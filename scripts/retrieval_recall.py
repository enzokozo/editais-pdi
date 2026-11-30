"""Diagnóstico da busca de trechos: o trecho do gabarito chega ao modelo?

Não chama o LLM nem muda o sistema. Refaz a busca por palavras-chave (retrieve) exatamente
como no pipeline e verifica, para cada campo `extraido` do gabarito, se as evidências do
gabarito estão dentro dos trechos enviados ao modelo.

Separa os erros do LLM em dois tipos:
  - trecho certo não chegou ao modelo  -> problema da busca
  - trecho certo chegou e o modelo errou -> problema do modelo

Uso:
  python scripts/retrieval_recall.py gold/gabarito_teste_v0.tsv \
      --detail output/eval/detalhe_20261118T133138.csv
"""
import argparse
import csv
from collections import Counter
from pathlib import Path

from editais.config import OUTPUT_DIR
from editais.corpus import load_call
from editais.evidence import index_document, normalize
from editais.gold import field_id, map_columns, read_tsv, split
from editais.llm_extraction import retrieve
from editais.rules import extract_with_rules
from editais.schema import FIELDS, Status


def norm(text: str) -> str:
    return normalize(text).lower()


def groups_for(field_ids: list[str]) -> dict[str, list[str]]:
    """Mesmo agrupamento de extract_with_llm: os trechos são buscados por grupo."""
    groups: dict[str, list[str]] = {}
    for fid in field_ids:
        groups.setdefault(FIELDS[fid].group, []).append(fid)
    return groups


def passages_by_field(located, field_ids: list[str]) -> dict[str, str]:
    out = {}
    for group_fields in groups_for(field_ids).values():
        text = norm(" ".join(retrieve(located, group_fields)))
        out.update({f: text for f in group_fields})
    return out


def coverage(items: list[str], text: str) -> str:
    if not items:
        return "na"
    hits = sum(norm(i) in text for i in items)
    return "sim" if hits == len(items) else ("parcial" if hits else "nao")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gold", type=Path)
    ap.add_argument("--detail", type=Path, help="detalhe_*.csv da avaliação, para cruzar com as categorias")
    args = ap.parse_args()

    header, rows = read_tsv(args.gold)
    cols = map_columns(header)
    g = lambda row, role: (row.get(cols.get(role, ""), "") or "").strip()  # noqa: E731

    gold = {}
    for row in rows:
        fid = field_id(g(row, "field"))
        if fid:
            gold[(g(row, "edital"), fid)] = {
                "status": g(row, "status").lower(),
                "evidence": split(g(row, "evidence")), "values": split(g(row, "value")),
            }

    categories = {}
    if args.detail:
        with args.detail.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                categories[(r["mode"], r["edital_id"], r["field_id"])] = r["categoria"]

    out = []
    for edital in sorted({e for e, _ in gold}):
        _, doc = load_call(edital)
        located = index_document(doc)
        rule_done = {r.field_id for r in extract_with_rules(located) if r.status == Status.EXTRAIDO}
        by_mode = {
            "llm": passages_by_field(located, list(FIELDS)),
            "hybrid": passages_by_field(located, [f for f in FIELDS if f not in rule_done]),
        }
        for fid in FIELDS:
            gd = gold.get((edital, fid))
            if gd is None:
                continue
            for mode, texts in by_mode.items():
                if fid not in texts:          # resolvido por regra no híbrido: o LLM não vê o campo
                    continue
                row = {"edital_id": edital, "field_id": fid, "busca": mode, "gold_status": gd["status"],
                       "evidencia_no_trecho": coverage(gd["evidence"], texts[fid]) if gd["status"] == "extraido" else "na",
                       "valor_no_trecho": coverage(gd["values"], texts[fid]) if gd["status"] == "extraido" else "na"}
                for suffix in ("", "_gpt4omini"):
                    row[f"cat{suffix or '_q4'}"] = categories.get((mode + suffix, edital, fid), "")
                out.append(row)

    dst = OUTPUT_DIR / "eval" / "busca_trechos.csv"
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)

    print(f"detalhe: {dst}\n")
    for mode in ("llm", "hybrid"):
        rows_m = [r for r in out if r["busca"] == mode and r["gold_status"] == "extraido"]
        c = Counter(r["evidencia_no_trecho"] for r in rows_m)
        print(f"[{mode}] campos extraido no gabarito que o LLM vê: {len(rows_m)} | evidência no trecho: "
              f"sim {c['sim']}, parcial {c['parcial']}, nao {c['nao']}")
        if categories:
            for cat_col in ("cat_q4", "cat_gpt4omini"):
                wrong = [r for r in rows_m if r[cat_col] in ("errado", "falso_nao_informado", "incerto", "falha")]
                cw = Counter(r["evidencia_no_trecho"] for r in wrong)
                print(f"   {cat_col}: {len(wrong)} sem acerto (errado/falso n.i./incerto/falha) -> "
                      f"trecho chegou {cw['sim']}, parcial {cw['parcial']}, não chegou {cw['nao']}")
        print()


if __name__ == "__main__":
    main()
