"""Tempi verso i servizi da ogni zona OMI d'Italia: minuti in auto e a piedi verso stazione, ospedale, scuole,
casello autostradale, aeroporto, farmacia, supermercato, centro del comune; fermata del trasporto pubblico più
vicina con le sue partenze giornaliere.

Uso:
  python tempi.py --area nord-ovest     calcola i tempi delle zone di una macroarea (serve OSRM in esecuzione:
                                        auto su localhost:5000, piedi su localhost:5001; file OSM in --pbf)
  python tempi.py --unisci              unisce i risultati delle macroaree in dati/tempi/

Partenza: il punto interno della zona OMI (perimetri e anagrafica da omi-portale). Destinazioni: OpenStreetMap
(estratto Geofabrik della macroarea), fermate da questo repository (dati/fermate). Percorsi su strada con OSRM
(profili auto e piedi standard, senza traffico). Per ogni zona e servizio si calcola il percorso verso le 3
destinazioni più vicine in linea d'aria e si tiene la più rapida.
"""

import argparse
import re
import csv
import glob
import gzip
import io
import json
import math
import os
import sys
import time
from collections import defaultdict

import numpy as np
import requests
import urllib3
from scipy.spatial import cKDTree
from shapely.geometry import shape

OMI = "https://raw.githubusercontent.com/addisfederico-web/omi-portale/main/dati"
CENTRI = "https://raw.githubusercontent.com/addisfederico-web/meteo-portale/main/dati/punti_comuni.csv"
AUTO, PIEDI = "http://localhost:5000", "http://localhost:5001"
USCITA = os.path.join("dati", "tempi")
CANDIDATI = 3
MAX_PIEDI_KM = 3.0
MAX_PIEDI_MIN = 90   # oltre (es. fiume senza ponte vicino) il percorso a piedi non ha senso pratico
NON_OSPEDALI = re.compile(r"dentist|odontoiatr|studio|laborator|analisi|fisioterap|veterinar|poliambulatorio|"
                          r"centro medico|ambulatorio|radiolog|riabilitaz|rsa\b|residenza", re.I)

MACROAREE = {
    "nord-ovest": "AL AT BI CN NO TO VB VC AO BG BS CO CR LC LO MB MI MN PV SO VA GE IM SP SV",
    "nord-est": "BZ TN BL PD RO TV VE VI VR GO PN TS UD BO FC FE MO PC PR RA RE RN",
    "centro": "AR FI GR LI LU MS PI PO PT SI PG TR AN AP FM MC PU FR LT RI RM VT",
    "sud": "AQ CH PE TE CB IS AV BN CE NA SA BA BR BT FG LE TA MT PZ CS CZ KR RC VV",
    "isole": "AG CL CT EN ME PA RG SR TP CA CI NU OG OR OT SS SU VS GN MD",
}
# servizio -> (mezzi calcolati)
SERVIZI = {
    "stazione_treno": ("auto", "piedi"), "metro": ("auto", "piedi"), "ospedale": ("auto",),
    "pronto_soccorso": ("auto",),
    "scuola": ("auto", "piedi"), "asilo": ("auto", "piedi"), "universita": ("auto",),
    "farmacia": ("auto", "piedi"), "supermercato": ("auto", "piedi"), "casello": ("auto",),
    "aeroporto": ("auto",), "centro_comune": ("auto", "piedi"), "fermata": ("piedi",),
    "fermata_frequente": ("piedi",),
}

s = requests.Session()
# ripete le richieste interrotte (connessione chiusa dal server, errori 5xx) prima di arrendersi
s.mount("https://", requests.adapters.HTTPAdapter(max_retries=urllib3.util.Retry(
    total=6, backoff_factor=5, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=None)))


# ---------------------------------------------------------------- dati di partenza

def zone_omi():
    anag = {}
    t = s.get(f"{OMI}/zone_omi.csv", timeout=120)
    t.raise_for_status()
    t.encoding = "utf-8"
    for r in csv.DictReader(io.StringIO(t.text)):
        anag[(r["codice_catastale"], r["zona"])] = r
    zone = []
    elenco = s.get("https://api.github.com/repos/addisfederico-web/omi-portale/contents/dati/perimetri",
                   timeout=120).json()
    for f in elenco:
        if not f["name"].endswith(".geojson.gz"):
            continue
        sigla = f["name"].split(".")[0]
        d = json.loads(gzip.decompress(s.get(f["download_url"], timeout=300).content))
        for ft in d["features"]:
            p = ft["properties"]
            try:
                g = shape(ft["geometry"])
                pt = g.representative_point()
            except Exception:
                continue
            a = anag.get((p["codice_catastale"], p["zona"]), {})
            zone.append({"sigla": sigla, "codice_catastale": p["codice_catastale"], "zona": p["zona"],
                         "codice_istat": a.get("codice_istat", ""), "comune": a.get("comune", ""),
                         "fascia": a.get("fascia", ""), "lat": pt.y, "lon": pt.x})
    print(f"{len(zone)} zone OMI")
    return zone


def fermate():
    out = []
    for f in glob.glob(os.path.join("dati", "fermate", "*.csv")):
        with open(f, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    out.append({"nome": r["nome"], "lat": float(r["lat"]), "lon": float(r["lon"]),
                                "mezzi": r["mezzi"], "partenze": int(float(r["partenze_feriale"] or 0)),
                                "gestore": r["gestore"]})
                except (ValueError, KeyError):
                    continue
    print(f"{len(out)} fermate GTFS")
    return out


def destinazioni_osm(pbf):
    import osmium

    trovati = defaultdict(list)

    def categoria(t):
        rw, am = t.get("railway"), t.get("amenity")
        if rw in ("station", "halt"):
            st = t.get("station", "")
            if st == "subway" or t.get("subway") == "yes":
                return "metro"
            if st in ("light_rail", "tram", "funicular", "monorail", "miniature") or t.get("tourism"):
                return None
            return "stazione_treno"
        if am == "hospital":
            if NON_OSPEDALI.search(t.get("name", "")):
                return None
            return "ospedale"
        if am == "school":
            return "scuola"
        if am in ("kindergarten", "childcare"):
            return "asilo"
        if am == "university":
            return "universita"
        if am == "pharmacy":
            return "farmacia"
        if t.get("shop") == "supermarket":
            return "supermercato"
        if t.get("highway") == "motorway_junction":
            return "casello"
        if t.get("aeroway") == "aerodrome" and (t.get("iata") or t.get("aerodrome:type") in ("international", "public")):
            return "aeroporto"
        return None

    def pronto_soccorso(t):
        return t.get("amenity") == "hospital" and t.get("emergency") == "yes" and not NON_OSPEDALI.search(t.get("name", ""))

    class H(osmium.SimpleHandler):
        def node(self, n):
            c = categoria(n.tags)
            if c:
                trovati[c].append({"nome": n.tags.get("name", ""), "lat": n.location.lat, "lon": n.location.lon})
            if pronto_soccorso(n.tags):
                trovati["pronto_soccorso"].append({"nome": n.tags.get("name", ""), "lat": n.location.lat,
                                                   "lon": n.location.lon})

        def way(self, w):
            c = categoria(w.tags)
            if c and c != "casello":
                try:
                    xs = [nd.lon for nd in w.nodes]
                    ys = [nd.lat for nd in w.nodes]
                except osmium.InvalidLocationError:
                    return
                if xs:
                    punto = {"nome": w.tags.get("name", ""), "lat": sum(ys) / len(ys), "lon": sum(xs) / len(xs)}
                    trovati[c].append(punto)
                    if pronto_soccorso(w.tags):
                        trovati["pronto_soccorso"].append(punto)

    H().apply_file(pbf, locations=True, idx="flex_mem")
    for c, v in trovati.items():
        print(f"  {c}: {len(v)}")
    return trovati


# ---------------------------------------------------------------- routing

def xyz(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def tabella(server, origini, destinazioni, escludi=None):
    """Durate (s) e distanze (m) da OSRM: matrice origini x destinazioni (escludi="ferry": senza traghetti)."""
    coord = ";".join(f"{p['lon']:.6f},{p['lat']:.6f}" for p in origini + destinazioni)
    n = len(origini)
    sorg = ";".join(str(i) for i in range(n))
    dest = ";".join(str(i) for i in range(n, n + len(destinazioni)))
    url = f"{server}/table/v1/x/{coord}"
    for tentativo in range(3):
        try:
            parametri = {"sources": sorg, "destinations": dest, "annotations": "duration,distance"}
            if escludi:
                parametri["exclude"] = escludi
            r = s.get(url, params=parametri, timeout=600)
            j = r.json()
            if j.get("code") == "Ok":
                return np.array(j["durations"], dtype=float), np.array(j["distances"], dtype=float)
            print(f"  OSRM: {j.get('code')} {j.get('message', '')[:200]}")
        except Exception as e:
            print(f"  OSRM errore: {e}")
        time.sleep(3)
    return None, None


def calcola(zone, dest, mezzo, servizio, lotto=40):
    """Per ogni zona: (minuti, km, nome) verso la destinazione più rapida tra le più vicine in linea d'aria."""
    risultati = [None] * len(zone)
    if not dest:
        return risultati
    albero = cKDTree(xyz(np.array([d["lat"] for d in dest]), np.array([d["lon"] for d in dest])))
    zl = xyz(np.array([z["lat"] for z in zone]), np.array([z["lon"] for z in zone]))
    k = min(CANDIDATI, len(dest))
    dist, idx = albero.query(zl, k=k)
    if k == 1:
        dist, idx = dist[:, None], idx[:, None]
    km_aria = dist * 6371
    server = AUTO if mezzo == "auto" else PIEDI
    for inizio in range(0, len(zone), lotto):
        blocco = list(range(inizio, min(inizio + lotto, len(zone))))
        if mezzo == "piedi":
            blocco = [i for i in blocco if km_aria[i, 0] <= MAX_PIEDI_KM]
        if not blocco:
            continue
        cand = sorted({int(j) for i in blocco for j in idx[i]})
        posizione = {j: n for n, j in enumerate(cand)}
        dur, dis = tabella(server, [zone[i] for i in blocco], [dest[j] for j in cand])
        if dur is None:
            continue
        # in auto: percorsi senza traghetti (la durata dei traghetti in OSM non è affidabile); se un servizio
        # si raggiunge solo col traghetto (isole minori) viene segnalato come "via_mare" senza minuti
        dur_t, dis_t = (tabella(server, [zone[i] for i in blocco], [dest[j] for j in cand], "ferry")
                        if mezzo == "auto" else (None, None))
        if mezzo == "auto" and dur_t is None:
            continue

        def piu_vicino(r, i, durate, distanze):
            migliore = None
            for j in idx[i]:
                d = durate[r, posizione[int(j)]]
                if d is None or math.isnan(d):
                    continue
                if migliore is None or d < migliore[0]:
                    migliore = (d, distanze[r, posizione[int(j)]], dest[int(j)])
            return migliore

        for r, i in enumerate(blocco):
            migliore = piu_vicino(r, i, dur_t, dis_t) if mezzo == "auto" else piu_vicino(r, i, dur, dis)
            if migliore is None and mezzo == "auto":
                via_mare = piu_vicino(r, i, dur, dis)
                if via_mare:
                    risultati[i] = ("via_mare", round(via_mare[1] / 1000, 2), via_mare[2])
                continue
            if migliore:
                minuti, km = migliore[0] / 60, migliore[1] / 1000
                if mezzo == "piedi" and minuti > MAX_PIEDI_MIN:
                    continue
                risultati[i] = (round(minuti, 1), round(km, 2), migliore[2])
    return risultati


# ---------------------------------------------------------------- fasi

def area(nome, pbf):
    sigle = set(MACROAREE[nome].split())
    zone = [z for z in zone_omi() if z["sigla"] in sigle]
    print(f"Macroarea {nome}: {len(zone)} zone")
    dest = destinazioni_osm(pbf)
    f = fermate()
    dest["fermata"] = f
    dest["fermata_frequente"] = [x for x in f if x["partenze"] >= 40]
    t = s.get(CENTRI, timeout=120)
    t.encoding = "utf-8"
    centri = {r["codice_istat"]: {"nome": r["comune"], "lat": float(r["lat"]), "lon": float(r["lon"])}
              for r in csv.DictReader(io.StringIO(t.text))}

    righe = [dict(z) for z in zone]
    for servizio, mezzi in SERVIZI.items():
        for mezzo in mezzi:
            t0 = time.time()
            if servizio == "centro_comune":
                ris = [None] * len(zone)
                per_comune = defaultdict(list)
                for i, z in enumerate(zone):
                    per_comune[z["codice_istat"]].append(i)
                for cod, indici in per_comune.items():
                    if cod in centri:
                        parz = calcola([zone[i] for i in indici], [centri[cod]], mezzo, servizio)
                        for i, v in zip(indici, parz):
                            ris[i] = v
            else:
                ris = calcola(zone, dest.get(servizio, []), mezzo, servizio)
            for r, v in zip(righe, ris):
                r[f"{servizio}_{mezzo}_min"] = v[0] if v and v[0] != "via_mare" else ""
                if mezzo == "auto":
                    r[f"{servizio}_solo_via_mare"] = "si" if v and v[0] == "via_mare" else ""
                r[f"{servizio}_{mezzo}_km"] = v[1] if v else ""
                if mezzo == mezzi[0]:
                    r[f"{servizio}_nome"] = v[2].get("nome", "") if v else ""
                    if servizio.startswith("fermata") and v:
                        r[f"{servizio}_mezzi"] = v[2].get("mezzi", "")
                        r[f"{servizio}_partenze_feriali"] = v[2].get("partenze", "")
            fatte = sum(1 for v in ris if v)
            print(f"  {servizio} {mezzo}: {fatte}/{len(zone)} zone in {time.time() - t0:.0f} s")

    os.makedirs("risultati", exist_ok=True)
    campi = list(righe[0].keys()) if righe else []
    for r in righe:
        for c in r:
            if c not in campi:
                campi.append(c)
    with gzip.open(os.path.join("risultati", f"tempi_{nome}.csv.gz"), "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campi)
        w.writeheader()
        w.writerows(righe)


def unisci():
    righe, campi = [], []
    for f in sorted(glob.glob(os.path.join("risultati", "**", "tempi_*.csv.gz"), recursive=True)):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            r = csv.DictReader(fh)
            for c in r.fieldnames:
                if c not in campi:
                    campi.append(c)
            righe.extend(r)
        print(f"{f}: {len(righe)} righe finora")
    if len(righe) < 20000:
        sys.exit(f"Solo {len(righe)} zone: risultati incompleti, non pubblico")
    righe.sort(key=lambda r: (r["codice_istat"], r["zona"]))
    os.makedirs(USCITA, exist_ok=True)
    for c in ("lat", "lon"):
        for r in righe:
            r[c] = round(float(r[c]), 6)
    with open(os.path.join(USCITA, "tempi_zone_omi.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campi)
        w.writeheader()
        w.writerows(righe)
    # riepilogo per comune: valore della zona centrale (fascia B, se c'è) e mediana delle zone
    per_comune = defaultdict(list)
    for r in righe:
        per_comune[r["codice_istat"]].append(r)
    numerici = [c for c in campi if c.endswith("_min")]
    with open(os.path.join(USCITA, "tempi_comuni.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["codice_istat", "comune", "zone"] + [f"{c}_mediana" for c in numerici]
                   + [f"{c}_centro" for c in numerici])
        for cod, zz in sorted(per_comune.items()):
            centro = next((z for z in zz if z["fascia"] == "B"), zz[0])
            mediane = []
            for c in numerici:
                v = [float(z[c]) for z in zz if z[c] not in ("", None)]
                mediane.append(round(float(np.median(v)), 1) if v else "")
            w.writerow([cod, zz[0]["comune"], len(zz)] + mediane + [centro[c] for c in numerici])
    print(f"{len(righe)} zone, {len(per_comune)} comuni")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--area")
    ap.add_argument("--pbf")
    ap.add_argument("--unisci", action="store_true")
    a = ap.parse_args()
    if a.unisci:
        unisci()
    else:
        area(a.area, a.pbf)
