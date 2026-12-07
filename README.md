# gtfs-portale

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

## Tempi verso i servizi

Per ogni zona OMI d'Italia (circa 27.000 zone, perimetri da `omi-portale`): minuti e km **in auto** e **a piedi** verso i servizi più vicini, calcolati sui percorsi stradali reali.

| File | Contenuto |
|---|---|
| `dati/tempi/tempi_zone_omi.csv` | Per zona: codice Istat, comune, zona e fascia OMI, punto di partenza, e per ogni servizio `<servizio>_auto_min`, `<servizio>_auto_km`, `<servizio>_piedi_min`, `<servizio>_piedi_km`, `<servizio>_nome` |
| `dati/tempi/tempi_comuni.csv` | Per comune: mediana dei tempi delle sue zone e tempi dalla zona centrale (fascia B) |

Servizi: `stazione_treno`, `metro`, `ospedale`, `pronto_soccorso`, `scuola`, `asilo`, `universita`, `farmacia`, `supermercato`, `casello` (uscita autostradale), `aeroporto`, `centro_comune` (centro abitato del capoluogo comunale), `fermata` (fermata del trasporto pubblico più vicina, con mezzi e partenze feriali) e `fermata_frequente` (la più vicina con almeno 40 partenze nei giorni feriali).

Come si calcola (`tempi.py`, workflow `tempi.yml`, ogni 3 mesi):
- partenza: un punto interno di ogni zona OMI;
- destinazioni: OpenStreetMap (estratti Geofabrik per macroarea) e le fermate GTFS di questo repository;
- percorsi: motore OSRM con i profili standard auto e piedi, senza traffico. Per ogni servizio si calcolano i percorsi verso le 3 destinazioni più vicine in linea d'aria e si tiene la più rapida;
- a piedi solo entro 3 km in linea d'aria e solo se il percorso dura al massimo 90 minuti (per esempio un fiume senza ponte vicino rende il percorso inutile: il campo resta vuoto);
- isole minori: i tempi in auto sono calcolati senza traghetti (la durata delle traversate in OpenStreetMap non è affidabile); se un servizio si raggiunge solo col traghetto il tempo resta vuoto e `<servizio>_solo_via_mare` vale `si`;
- ospedali: in OpenStreetMap sono escluse le strutture con nomi da studio medico, laboratorio, dentista, poliambulatorio, RSA; `pronto_soccorso` sono gli ospedali con `emergency=yes`;
- il calcolo è fatto per macroarea (nord-ovest, nord-est, centro, sud, isole): per le zone vicine al confine tra due macroaree il servizio più vicino oltre il confine non viene considerato.

Fonti: OpenStreetMap © contributori (ODbL), zone OMI Agenzia delle Entrate, feed GTFS dei gestori.
