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
