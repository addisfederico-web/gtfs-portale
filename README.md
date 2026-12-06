# gtfs-portale-immobiliare

Fermate del trasporto pubblico italiano con tipi di mezzo, numero di linee e partenze giornaliere, calcolate dai feed GTFS.

## File

| File | Contenuto |
|---|---|
| `dati/fermate/<id_feed>.csv` | `id_feed, gestore, id_fermata, nome, lat, lon, mezzi, linee, partenze_feriale, partenze_domenica` |
| `dati/feed.csv` | Feed elaborati: gestore, area, periodo di validità, numero di fermate, licenza, data |
| `fonti_extra.csv` | Feed aggiuntivi non presenti nel catalogo (id, gestore, url) |

`partenze_feriale` e `partenze_domenica` contano i passaggi alla fermata in un mercoledì e in una domenica dentro il periodo di validità del feed. `mezzi`: bus, tram, metro, treno, traghetto, filobus, funivia, funicolare.

## Aggiornamento

Ogni lunedì il workflow legge il catalogo aperto [MobilityDatabase](https://mobilitydatabase.org) (tutti i feed GTFS italiani attivi, copia aggiornata ogni giorno) e rielabora solo i feed cambiati. Ogni feed ha la licenza del proprio gestore (colonna `licenza` di `dati/feed.csv`).

## Carburanti

Costo del pieno per chi si sposta ogni giorno in auto.

| File | Contenuto |
|---|---|
| `dati/carburanti/impianti.csv` | Distributori attivi con gestore, bandiera, indirizzo, coordinate e codice Istat del comune |
| `dati/carburanti/prezzi_oggi.csv` | Prezzi comunicati nell'ultima estrazione, per impianto |
| `dati/carburanti/comuni/<AAAA-MM>.csv.gz` | Per ogni giorno, comune e carburante (benzina, gasolio, GPL, metano, HVO): prezzo medio e minimo, self service e servito, numero di impianti |
| `dati/carburanti/medie_mensili_comuni.csv` | Media mensile self service per comune e carburante |

Fonte: Ministero delle Imprese e del Made in Italy, Osservatorio prezzi carburanti (IODL 2.0). Aggiornamento giornaliero (workflow `carburanti.yml`); lo storico si accumula da quando il workflow è attivo.
