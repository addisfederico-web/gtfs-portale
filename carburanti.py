"""Prezzi dei carburanti per comune, dall'Osservatorio prezzi carburanti del Ministero delle Imprese e
del Made in Italy (open data aggiornati ogni giorno: anagrafica degli impianti e prezzi comunicati).

Uscite:
  dati/carburanti/impianti.csv                 impianti attivi con coordinate, comune e codice Istat
  dati/carburanti/prezzi_oggi.csv              prezzi dell'ultima estrazione per impianto
  dati/carburanti/comuni/<AAAA-MM>.csv.gz      per ogni giorno, comune e carburante: prezzo medio e minimo
                                               (self service e servito), numero di impianti
  dati/carburanti/medie_mensili_comuni.csv     media mensile per comune e carburante (self service)
Fonte: MIMIT, licenza IODL 2.0.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import sys
import time
import unicodedata
from collections import defaultdict
from pathlib import Path
from statistics import mean

import requests

ANAGRAFICA = "https://www.mimit.gov.it/images/exportCSV/anagrafica_impianti_attivi.csv"
PREZZI = "https://www.mimit.gov.it/images/exportCSV/prezzo_alle_8.csv"
COMUNI = "https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-italiani.csv"
OUT = Path("dati/carburanti")
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) dati-comuni/1.0"}
CARBURANTI = {"benzina": "benzina", "gasolio": "gasolio", "gpl": "gpl", "metano": "metano", "hvo": "hvo"}


def get(url: str) -> str:
    for i in range(4):
        try:
            r = requests.get(url, headers=H, timeout=180)
            if r.status_code == 200 and len(r.content) > 1000:
                for enc in ("utf-8-sig", "cp1252"):
                    try:
                        return r.content.decode(enc)
                    except UnicodeDecodeError:
                        pass
            print(f"  HTTP {r.status_code} {url}")
        except requests.RequestException as e:
            print(f"  {e}")
        time.sleep(30 * (i + 1))
    raise RuntimeError(f"{url} non disponibile")


def tabella(t: str) -> tuple[str, list[dict]]:
    righe = t.splitlines()
    data = re.search(r"(\d{4}-\d{2}-\d{2})", righe[0])
    corpo = righe[1:] if data else righe
    sep = "|" if corpo[0].count("|") > corpo[0].count(";") else ";"
    rd = csv.reader(corpo, delimiter=sep)
    head = [re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_") for h in next(rd)]
    return (data.group(1) if data else ""), [dict(zip(head, r)) for r in rd if len(r) >= len(head) - 1]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s.split("/")[0])


def codici_istat() -> dict[tuple[str, str], str]:
    t = requests.get(COMUNI, headers=H, timeout=120).content.decode("cp1252", errors="replace")
    rd = csv.reader(io.StringIO(t), delimiter=";")
    h = next(rd)
    i_c = next(i for i, c in enumerate(h) if c.startswith("Codice Comune formato alfanumerico"))
    i_n = next(i for i, c in enumerate(h) if c.startswith("Denominazione in italiano"))
    i_s = next(i for i, c in enumerate(h) if c.startswith("Sigla automobilistica"))
    out = {}
    for x in rd:
        if len(x) > i_s:
            out[(norm(x[i_n]), x[i_s])] = x[i_c]
    return out


def tipo(desc: str) -> str | None:
    d = desc.lower()
    for k, v in CARBURANTI.items():
        if d.startswith(k) or f" {k}" in d:
            if "speciale" in d or "plus" in d or "premium" in d or "blue" in d or "special" in d:
                return None  # solo i carburanti base, confrontabili tra comuni
            return v
    return None


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    data_a, impianti = tabella(get(ANAGRAFICA))
    data_p, prezzi = tabella(get(PREZZI))
    print(f"anagrafica {data_a}: {len(impianti)} impianti; prezzi {data_p}: {len(prezzi)} righe")
    istat = codici_istat()
    k_id = next(k for k in impianti[0] if k.startswith("idimpianto"))
    per_id = {}
    for r in impianti:
        r["codice_istat"] = istat.get((norm(r.get("comune", "")), r.get("provincia", "").strip()), "")
        per_id[r[k_id]] = r
    senza = sum(1 for r in impianti if not r["codice_istat"])
    print(f"impianti senza codice Istat: {senza}")
    campi = list(impianti[0].keys())
    with (OUT / "impianti.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campi, extrasaction="ignore")
        w.writeheader()
        w.writerows(impianti)
    kp = list(prezzi[0].keys())
    with (OUT / "prezzi_oggi.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=kp)
        w.writeheader()
        w.writerows(prezzi)
    # aggregato per comune del giorno
    k_pid = next(k for k in kp if k.startswith("idimpianto"))
    k_desc = next(k for k in kp if "desccarburante" in k or "carburante" in k)
    k_prezzo = next(k for k in kp if k.startswith("prezzo"))
    k_self = next(k for k in kp if "self" in k)
    acc = defaultdict(list)
    for r in prezzi:
        imp = per_id.get(r[k_pid])
        t = tipo(r.get(k_desc, ""))
        try:
            p = float(r[k_prezzo].replace(",", "."))
        except ValueError:
            continue
        if imp is None or not imp["codice_istat"] or t is None or not 0.3 < p < 5:
            continue
        acc[(imp["codice_istat"], t, "self" if r[k_self].strip() == "1" else "servito")].append(p)
    giorno = data_p or data_a
    mese = giorno[:7]
    righe_giorno = [[giorno, c, t, s, f"{mean(v):.3f}", f"{min(v):.3f}", len(v)] for (c, t, s), v in sorted(acc.items())]
    pm = OUT / "comuni" / f"{mese}.csv.gz"
    pm.parent.mkdir(parents=True, exist_ok=True)
    esistenti = []
    if pm.exists():
        with gzip.open(pm, "rt", encoding="utf-8") as f:
            esistenti = [r for r in csv.reader(f)][1:]
    esistenti = [r for r in esistenti if r[0] != giorno] + righe_giorno
    with open(pm, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as g, \
            io.TextIOWrapper(g, encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["data", "codice_istat", "carburante", "servizio", "prezzo_medio", "prezzo_minimo", "impianti"])
        w.writerows(sorted(esistenti))
    # medie mensili self service da tutti i file giornalieri
    mens = defaultdict(list)
    for p in sorted((OUT / "comuni").glob("*.csv.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["servizio"] == "self":
                    mens[(r["data"][:7], r["codice_istat"], r["carburante"])].append(float(r["prezzo_medio"]))
    with (OUT / "medie_mensili_comuni.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["mese", "codice_istat", "carburante", "prezzo_medio_self", "giorni"])
        for (m, c, t), v in sorted(mens.items()):
            w.writerow([m, c, t, f"{mean(v):.3f}", len(v)])
    print(f"{giorno}: {len(righe_giorno)} righe comune/carburante")
    return 0


if __name__ == "__main__":
    sys.exit(main())
