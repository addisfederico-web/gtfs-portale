"""Fermate e frequenza del trasporto pubblico in Italia (feed GTFS).

Fonti: tutti i feed GTFS italiani attivi del catalogo aperto MobilityDatabase
(https://mobilitydatabase.org, che conserva una copia aggiornata ogni giorno dei feed
pubblicati dalle aziende di trasporto) più eventuali feed elencati in fonti_extra.csv.

Per ogni feed si calcola, per ogni fermata:
  - i tipi di mezzo che la servono (bus, tram, metro, treno, traghetto, funivia...)
  - il numero di linee
  - il numero di partenze in un giorno feriale tipo (un mercoledì dentro il periodo di
    validità del feed) e in una domenica tipo
Un feed viene rielaborato solo se il file è cambiato (impronta SHA-256 in dati/stato.json).

Uscita:
  dati/fermate/<id_feed>.csv  una riga per fermata: id_feed, gestore, id_fermata, nome, lat, lon,
                              mezzi, linee, partenze_feriale, partenze_domenica
  dati/feed.csv               elenco dei feed: gestore, area, validità, n. fermate, licenza, data
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

CATALOGO = "https://files.mobilitydatabase.org/feeds_v2.csv"
DATI = Path("dati")
STATO_PATH = DATI / "stato.json"
MINUTI_MASSIMI = float(os.environ.get("MINUTI_MASSIMI", "300"))
INIZIO = time.time()
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) dati-trasporti/1.0"

MEZZI = {0: "tram", 1: "metro", 2: "treno", 3: "bus", 4: "traghetto", 5: "tram a fune", 6: "funivia",
         7: "funicolare", 11: "filobus", 12: "monorotaia"}


def mezzo(route_type: str) -> str:
    try:
        t = int(route_type)
    except ValueError:
        return "altro"
    if t in MEZZI:
        return MEZZI[t]
    # tipi estesi (100-1700)
    gruppi = {1: "treno", 2: "bus", 4: "metro", 7: "bus", 8: "filobus", 9: "tram", 10: "traghetto",
              12: "traghetto", 13: "funivia", 14: "funicolare", 4: "metro"}
    return gruppi.get(t // 100, "altro")


def leggi(z: zipfile.ZipFile, nome: str):
    n = next((x for x in z.namelist() if x.split("/")[-1].lower() == nome), None)
    if n is None:
        return iter(())
    return csv.DictReader(io.TextIOWrapper(z.open(n), encoding="utf-8-sig", errors="replace"))


def giorni_attivi(z: zipfile.ZipFile) -> tuple[dict[str, set], date | None, date | None]:
    """service_id -> insieme di date attive (solo nel periodo che interessa)."""
    servizi: dict[str, set] = defaultdict(set)
    regole = list(leggi(z, "calendar.txt"))
    eccezioni = list(leggi(z, "calendar_dates.txt"))
    d_min, d_max = None, None

    def d(s):
        return datetime.strptime(s.strip(), "%Y%m%d").date()
    for r in regole:
        try:
            a, b = d(r["start_date"]), d(r["end_date"])
        except (KeyError, ValueError):
            continue
        d_min = a if d_min is None or a < d_min else d_min
        d_max = b if d_max is None or b > d_max else d_max
    for e in eccezioni:
        try:
            x = d(e["date"])
        except (KeyError, ValueError):
            continue
        d_min = x if d_min is None or x < d_min else d_min
        d_max = x if d_max is None or x > d_max else d_max
    return regole, eccezioni, d_min, d_max


def giorno_tipo(d_min: date, d_max: date, weekday: int) -> date:
    """Il primo giorno della settimana voluto a partire da oggi (o dall'inizio validità)."""
    base = max(date.today(), d_min)
    if base > d_max:
        base = d_min
    x = base + timedelta(days=(weekday - base.weekday()) % 7)
    if x > d_max:
        x = base - timedelta(days=(base.weekday() - weekday) % 7)
    return x


def servizi_del_giorno(regole, eccezioni, giorno: date) -> set[str]:
    nomi = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    g = giorno.strftime("%Y%m%d")
    attivi = set()
    for r in regole:
        if r.get("start_date", "").strip() <= g <= r.get("end_date", "").strip() and r.get(nomi[giorno.weekday()], "0").strip() == "1":
            attivi.add(r["service_id"])
    for e in eccezioni:
        if e.get("date", "").strip() == g:
            if e.get("exception_type", "").strip() == "1":
                attivi.add(e["service_id"])
            elif e.get("exception_type", "").strip() == "2":
                attivi.discard(e["service_id"])
    return attivi


def elabora(feed_id: str, gestore: str, contenuto: bytes) -> tuple[list[list], dict]:
    z = zipfile.ZipFile(io.BytesIO(contenuto))
    fermate = {}
    padre = {}
    for s in leggi(z, "stops.txt"):
        try:
            lat, lon = float(s["stop_lat"]), float(s["stop_lon"])
        except (KeyError, ValueError):
            continue
        fermate[s["stop_id"]] = [s.get("stop_name", "").strip(), round(lat, 6), round(lon, 6), s.get("location_type", "0").strip() or "0"]
        if s.get("parent_station"):
            padre[s["stop_id"]] = s["parent_station"]
    tipo_linea = {r["route_id"]: mezzo(r.get("route_type", "")) for r in leggi(z, "routes.txt")}
    corse = {t["trip_id"]: (t["service_id"], t["route_id"]) for t in leggi(z, "trips.txt")}
    regole, eccezioni, d_min, d_max = giorni_attivi(z)
    feriale, domenica = set(), set()
    if d_min and d_max:
        mer = giorno_tipo(d_min, d_max, 2)
        dom = giorno_tipo(d_min, d_max, 6)
        feriale = servizi_del_giorno(regole, eccezioni, mer)
        domenica = servizi_del_giorno(regole, eccezioni, dom)
    linee = defaultdict(set)
    mezzi = defaultdict(set)
    p_fer = defaultdict(int)
    p_dom = defaultdict(int)
    for st in leggi(z, "stop_times.txt"):
        c = corse.get(st.get("trip_id"))
        sid = st.get("stop_id")
        if c is None or sid not in fermate:
            continue
        servizio, linea = c
        linee[sid].add(linea)
        mezzi[sid].add(tipo_linea.get(linea, "altro"))
        if servizio in feriale:
            p_fer[sid] += 1
        if servizio in domenica:
            p_dom[sid] += 1
    righe = []
    for sid, (nome, lat, lon, tipo) in fermate.items():
        if tipo not in ("0", "") or sid not in linee:
            continue  # solo fermate effettivamente servite (no ingressi/stazioni contenitore)
        righe.append([feed_id, gestore, sid, nome, lat, lon, "|".join(sorted(mezzi[sid])), len(linee[sid]),
                      p_fer[sid], p_dom[sid]])
    info = {"validita_da": str(d_min or ""), "validita_a": str(d_max or ""), "fermate": len(righe)}
    return sorted(righe, key=lambda r: r[2]), info


def main() -> int:
    stato = json.loads(STATO_PATH.read_text(encoding="utf-8")) if STATO_PATH.exists() else {}
    r = S.get(CATALOGO, timeout=120)
    r.raise_for_status()
    feed = []
    for x in csv.DictReader(io.StringIO(r.text)):
        if x["location.country_code"] == "IT" and x["data_type"] == "gtfs" and x.get("status", "") in ("active", ""):
            if x.get("urls.latest"):
                feed.append({"id": x["id"], "gestore": x["provider"], "area": " / ".join(filter(None, [x["location.subdivision_name"], x["location.municipality"]])),
                             "url": x["urls.latest"], "licenza": x.get("urls.license", "")})
    extra = Path("fonti_extra.csv")
    if extra.exists():
        for x in csv.DictReader(extra.open(encoding="utf-8")):
            if x.get("url"):
                feed.append({"id": x["id"], "gestore": x["gestore"], "area": "", "url": x["url"], "licenza": ""})
    print(f"feed GTFS italiani attivi: {len(feed)}", flush=True)
    ids = {f["id"] for f in feed}
    # feed non più attivi: si eliminano le loro fermate
    for p in (DATI / "fermate").glob("*.csv") if (DATI / "fermate").exists() else []:
        if p.stem not in ids:
            p.unlink()
            stato.pop(p.stem, None)
    for f in feed:
        if (time.time() - INIZIO) / 60 > MINUTI_MASSIMI:
            print("tempo massimo raggiunto: i feed rimanenti al prossimo giro")
            break
        try:
            g = S.get(f["url"], timeout=600)
            g.raise_for_status()
        except requests.RequestException as e:
            print(f"  {f['id']} {f['gestore']}: download fallito ({str(e)[:100]})")
            continue
        impronta = hashlib.sha256(g.content).hexdigest()
        if stato.get(f["id"], {}).get("sha256") == impronta and (DATI / "fermate" / f"{f['id']}.csv").exists():
            continue
        try:
            righe, info = elabora(f["id"], f["gestore"], g.content)
        except Exception as e:
            print(f"  {f['id']} {f['gestore']}: feed non leggibile ({str(e)[:100]})")
            continue
        out = DATI / "fermate" / f"{f['id']}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id_feed", "gestore", "id_fermata", "nome", "lat", "lon", "mezzi", "linee",
                        "partenze_feriale", "partenze_domenica"])
            w.writerows(righe)
        stato[f["id"]] = {"sha256": impronta, "gestore": f["gestore"], "area": f["area"], "licenza": f["licenza"],
                          "aggiornato": str(date.today()), **info}
        print(f"  {f['id']} {f['gestore'][:40]}: {info['fermate']} fermate ({info['validita_da']} / {info['validita_a']})", flush=True)
        DATI.mkdir(exist_ok=True)
        STATO_PATH.write_text(json.dumps(stato, indent=1, ensure_ascii=False), encoding="utf-8")
    with (DATI / "feed.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id_feed", "gestore", "area", "validita_da", "validita_a", "fermate", "licenza", "aggiornato"])
        for k, v in sorted(stato.items()):
            w.writerow([k, v["gestore"], v.get("area", ""), v.get("validita_da", ""), v.get("validita_a", ""),
                        v.get("fermate", ""), v.get("licenza", ""), v.get("aggiornato", "")])
    STATO_PATH.write_text(json.dumps(stato, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
