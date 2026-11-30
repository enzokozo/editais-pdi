"""Acrescenta os julgamentos do gpt-4o-mini ao CSV de julgamentos do teste.

Aceita um .xlsx de verdade ou um CSV (vírgula ou ponto e vírgula), mesmo com extensão trocada."""
import csv
import io
import sys
import zipfile
from pathlib import Path

COLS = ["mode", "edital_id", "field_id", "gold_value", "system_value", "auto", "julgamento", "justificativa"]
src = Path(sys.argv[1] if len(sys.argv) > 1 else "gold/julgamentos_gpt4omini.xlsx")
dst = Path("gold/julgamentos_teste_v0.csv")


def read_any(path: Path) -> list[dict]:
    if zipfile.is_zipfile(path):
        from openpyxl import load_workbook
        rows = list(load_workbook(path, read_only=True).active.values)
        header = [str(h).strip() for h in rows[0]]
        return [dict(zip(header, r)) for r in rows[1:] if any(r)]
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    delim = ";" if text.splitlines()[0].count(";") > text.splitlines()[0].count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    reader.fieldnames = [h.strip() for h in reader.fieldnames]
    return [r for r in reader if any((v or "").strip() for v in r.values())]


new = [{c: ("" if r.get(c) is None else str(r[c]).strip()) for c in COLS} for r in read_any(src)]
new = [r for r in new if r["mode"] in ("llm_gpt4omini", "hybrid_gpt4omini")]   # ignora linhas da Q4
print(f"lidas {len(new)} linha(s) dos modos gpt4omini em {src}")

bad = [r for r in new if r["julgamento"].lower() not in ("correto", "parcial", "errado")]
assert not bad, f"{len(bad)} linha(s) sem julgamento válido, ex.: {bad[0]['mode']} {bad[0]['edital_id']} {bad[0]['field_id']}"

with dst.open(encoding="utf-8-sig", newline="") as f:
    old = list(csv.DictReader(f))
keys = {(r["mode"], r["edital_id"], r["field_id"]) for r in old}
dup = [r for r in new if (r["mode"], r["edital_id"], r["field_id"]) in keys]
assert not dup, f"{len(dup)} linha(s) já existem no CSV (rodou duas vezes?)"

with dst.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=COLS)
    w.writeheader()
    w.writerows(old + new)
print(f"{len(old)} + {len(new)} = {len(old) + len(new)} julgamentos em {dst}")