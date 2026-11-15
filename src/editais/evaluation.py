"""Step 12: compare the extractions of every mode with a gold standard.

Criteria (registro, pendência 4):
- typed single values (dates, money, months, days, percent): equality of the normalized value;
  P2 compares the date only (the hour is reported, not scored);
- single-valued text: containment either way after normalization; otherwise `verificar`
  (human judgment, see --judgments);
- lists: an item matches by normalized equality (dates) or containment (text); all gold items
  and no extra item = correto, some = parcial, none = errado;
- `nao_informado` errors and invented values are counted apart; `conflito` in the gold
  observation accepts any of the annotated values.

Categories per field: correto, parcial, errado (extraido, wrong value), inventado (extraido
where the gold says nao_informado), falso_nao_informado, nao_informado_correto, incerto, falha,
verificar, ausente (no extraction file). Silent errors = errado + inventado.

Usage:
  python -m editais.evaluation gold/gabarito_teste_v0.tsv
  python -m editais.evaluation gold/gabarito_teste_v0.tsv --modes rules hybrid agent_hybrid
  python -m editais.evaluation gold/gabarito_teste_v0.tsv --judgments output/eval/julgamentos.csv
"""
import argparse
import csv
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from editais.config import OUTPUT_DIR
from editais.schema import FIELDS

MODES = ("rules", "llm", "hybrid", "agent", "agent_hybrid")
CATEGORIES = ("correto", "parcial", "errado", "inventado", "falso_nao_informado", "nao_informado_correto",
              "incerto", "falha", "verificar", "ausente")
TYPED = {"date", "datetime", "months", "days", "money", "percent_or_money"}
GOLD_SEP = "|"
SYSTEM_NORM_SEP = ";"

ALIASES = {
    "edital": ["id_edital", "edital_id", "edital"],
    "field": ["campo", "field_id", "campo_id", "id_campo"],
    "status": ["status"],
    "value": ["value", "valor", "valor_literal"],
    "normalized": ["normalized", "valor_normalizado", "normalizado"],
    "obs": ["observacao", "observação", "obs", "observacoes"],
}
BY_NAME = {spec.name: fid for fid, spec in FIELDS.items()}


# ---------- reading

def map_columns(header: list[str]) -> dict[str, str]:
    lower = {h.strip().lower(): h for h in header}
    return {role: lower[n] for role, names in ALIASES.items() for n in names[::-1] if n in lower}


def split(cell, sep: str) -> list[str]:
    return [p.strip() for p in str(cell or "").split(sep) if p.strip()]


def read_gold(path: Path) -> dict[tuple[str, str], dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter="\t")
        cols = map_columns(reader.fieldnames or [])
        gold = {}
        for row in reader:
            g = lambda role: (row.get(cols.get(role, ""), "") or "").strip()  # noqa: E731
            field = g("field")
            fid = field.upper() if field.upper() in FIELDS else BY_NAME.get(field)
            if fid is None:
                continue
            gold[(g("edital"), fid)] = {
                "status": g("status").lower(), "values": split(g("value"), GOLD_SEP),
                "normalized": split(g("normalized"), GOLD_SEP), "obs": g("obs"),
            }
    return gold


def read_extraction(mode: str, edital: str, root: Path = OUTPUT_DIR) -> dict[str, dict] | None:
    path = root / "extractions" / mode / f"{edital}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return {f["field_id"]: f for f in data["fields"]}


def read_judgments(path: Path | None) -> dict[tuple[str, str, str], str]:
    if not path or not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {(r["mode"], r["edital_id"], r["field_id"]): r["julgamento"].strip().lower()
                for r in csv.DictReader(f) if (r.get("julgamento") or "").strip()}


# ---------- comparison

def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^\s*([a-z]|\d+(\.\d+)*)[\)\.\-]\s+", "", s)     # leading 'a)', '3.1.', '2-'
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def contains_either(a: str, b: str) -> bool:
    a, b = norm_text(a), norm_text(b)
    return bool(a and b) and (a in b or b in a)


def typed_equal(kind: str, gold: str, system: str) -> bool:
    if kind in ("date", "datetime"):
        return gold[:10] == system[:10]
    try:
        return abs(float(gold) - float(system)) < 0.005
    except ValueError:
        return gold.strip() == system.strip()


def system_items(kind: str, rec: dict) -> list[str]:
    if kind in TYPED:
        items = split(rec.get("normalized"), SYSTEM_NORM_SEP)
        if items:
            return items
    value = rec.get("value")
    return [str(v) for v in value] if isinstance(value, list) else ([str(value)] if value else [])


def gold_items(kind: str, g: dict) -> list[str]:
    return g["normalized"] if kind in TYPED and g["normalized"] else g["values"]


def item_match(kind: str, gold: str, system: str) -> bool:
    return typed_equal(kind, gold, system) if kind in TYPED else contains_either(gold, system)


def judge(fid: str, g: dict, rec: dict | None) -> str:
    """Category of one field for one mode."""
    if rec is None:
        return "ausente"
    status = rec.get("status")
    if status == "falha":
        return "falha"
    if status == "incerto":
        return "incerto"
    if status == "nao_informado":
        return "nao_informado_correto" if g["status"] == "nao_informado" else "falso_nao_informado"
    if g["status"] == "nao_informado":
        return "inventado"

    spec = FIELDS[fid]
    gold_list, sys_list = gold_items(spec.kind, g), system_items(spec.kind, rec)
    if not sys_list:
        return "errado"
    conflict = "conflito" in g["obs"].lower()

    if not spec.multivalued:
        candidates = gold_list if conflict else gold_list[:1]
        if any(item_match(spec.kind, gv, sys_list[0]) for gv in candidates):
            return "correto"
        return "errado" if spec.kind in TYPED else "verificar"

    matched = [gv for gv in gold_list if any(item_match(spec.kind, gv, sv) for sv in sys_list)]
    extras = [sv for sv in sys_list if not any(item_match(spec.kind, gv, sv) for gv in gold_list)]
    if conflict and matched and not extras:
        return "correto"
    if len(matched) == len(gold_list) and not extras:
        return "correto"
    if matched:
        return "parcial"
    return "errado" if spec.kind in TYPED else "verificar"


def evaluate(gold: dict, modes, root: Path = OUTPUT_DIR, judgments: dict | None = None) -> list[dict]:
    judgments = judgments or {}
    editais = sorted({e for e, _ in gold})
    rows = []
    for mode in modes:
        for edital in editais:
            extraction = read_extraction(mode, edital, root)
            for fid in FIELDS:
                g = gold.get((edital, fid))
                if g is None:
                    continue
                rec = extraction.get(fid) if extraction is not None else None
                auto = judge(fid, g, rec)
                final = judgments.get((mode, edital, fid), auto) if auto in ("verificar", "parcial") else auto
                rows.append({
                    "mode": mode, "edital_id": edital, "field_id": fid, "gold_status": g["status"],
                    "gold_value": " | ".join(g["values"]),
                    "system_status": rec.get("status") if rec else "",
                    "system_value": (" | ".join(rec["value"]) if isinstance(rec.get("value"), list)
                                     else rec.get("value") or "") if rec else "",
                    "method": (rec.get("method") or "") if rec else "",
                    "auto": auto, "categoria": final,
                })
    return rows


# ---------- run logs (TSE, latency)

def run_stats(modes, editais, root: Path = OUTPUT_DIR) -> dict[str, dict]:
    """Latest run of each (mode, call) among output/runs/run_*.csv."""
    latest: dict[tuple[str, str], dict] = {}
    for path in sorted((root / "runs").glob("run_*.csv")):
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r.get("mode") in modes and r.get("edital_id") in editais:
                    latest[(r["mode"], r["edital_id"])] = r
    stats = {}
    for mode in modes:
        runs = [r for (m, _), r in latest.items() if m == mode]
        times = [float(r["t_total"]) for r in runs if r.get("t_total")]
        groups = sum(int(r["groups"]) for r in runs if r.get("groups"))
        failed = sum(int(r["groups_failed"]) for r in runs if r.get("groups_failed"))
        stats[mode] = {
            "runs": len(runs), "tse": sum(r.get("ok") == "True" for r in runs),
            "latency_median_s": round(statistics.median(times), 1) if times else None,
            "groups_failed": f"{failed}/{groups}" if groups else "",
        }
    return stats


def summarize(rows: list[dict], stats: dict) -> list[dict]:
    by_mode = defaultdict(Counter)
    for r in rows:
        by_mode[r["mode"]][r["categoria"]] += 1
    out = []
    for mode, c in by_mode.items():
        total = sum(c.values())
        extracted = c["correto"] + c["parcial"] + c["errado"] + c["inventado"] + c["verificar"]
        s = stats.get(mode, {})
        out.append({
            "mode": mode, "campos": total, **{k: c[k] for k in CATEGORIES},
            "acerto_total": f"{(c['correto'] + c['nao_informado_correto']) / total:.0%}" if total else "",
            "erros_silenciosos": c["errado"] + c["inventado"],
            "precisao_extraidos": f"{c['correto'] / extracted:.0%}" if extracted else "",
            "tse": f"{s.get('tse', '')}/{s.get('runs', '')}" if s.get("runs") else "",
            "latencia_mediana_s": s.get("latency_median_s") or "",
            "grupos_com_falha": s.get("groups_failed", ""),
        })
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gold")
    ap.add_argument("--modes", nargs="+", default=list(MODES))
    ap.add_argument("--judgments", type=Path, help="CSV with mode,edital_id,field_id,julgamento")
    args = ap.parse_args()

    gold = read_gold(Path(args.gold))
    editais = sorted({e for e, _ in gold})
    rows = evaluate(gold, args.modes, judgments=read_judgments(args.judgments))
    summary = summarize(rows, run_stats(args.modes, editais))

    stamp = f"{datetime.now():%Y%m%dT%H%M%S}"
    out_dir = OUTPUT_DIR / "eval"
    write_csv(out_dir / f"detalhe_{stamp}.csv", rows)
    write_csv(out_dir / f"resumo_{stamp}.csv", summary)
    pending = [r for r in rows if r["categoria"] in ("verificar", "parcial")]
    if pending:
        write_csv(out_dir / f"julgar_{stamp}.csv",
                  [{k: r[k] for k in ("mode", "edital_id", "field_id", "gold_value", "system_value", "auto")}
                   | {"julgamento": ""} for r in pending])

    print(f"gold: {len(gold)} field(s), calls: {', '.join(editais)}")
    cols = ["mode", "correto", "parcial", "errado", "inventado", "falso_nao_informado", "nao_informado_correto",
            "incerto", "falha", "verificar", "erros_silenciosos", "tse", "latencia_mediana_s"]
    print("\t".join(cols))
    for s in summary:
        print("\t".join(str(s[c]) for c in cols))
    print(f"\ndetail: {out_dir / f'detalhe_{stamp}.csv'}")
    if pending:
        print(f"to judge by hand ({len(pending)}): {out_dir / f'julgar_{stamp}.csv'} "
              "-> fill 'julgamento' (correto/parcial/errado) and rerun with --judgments")


if __name__ == "__main__":
    main()
