# CLAUDE.md

Indicazioni per Claude Code (claude.ai/code) su questo repository.

## Scopo del progetto

**OrarioGrafico**: applicazione desktop Python (PyQt6 + pyqtgraph) che interroga l'API pubblica non ufficiale di **ViaggiaTreno** (Trenitalia/RFI) e mostra l'andamento di un treno: tabella delle fermate, ritardi e soprattutto un **orario grafico** (diagramma tempo–stazione) su cui sovrapporre più treni.

Codice, commenti e interfaccia sono in **italiano**: mantenere la stessa lingua.

## Avvio

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python app_treni2.py            # versione corrente (multi-treno)
```

Python 3.12. Su Windows serve `tzdata` per `zoneinfo("Europe/Rome")`. Non ci sono test automatici né linter configurati.

## File

| File | Ruolo |
|---|---|
| `app_treni2.py` | Versione più recente (in sviluppo). Orario grafico del singolo treno + scheda *Orario linea* multi-treno (linee predefinite in `LINEE`). |
| `app_treni.py` | Versione precedente: orario grafico di un solo treno (le stazioni sono indicizzate per posizione). |
| `main.py` | Primo prototipo: GUI a due pannelli, parsing testuale di `cercaNumeroTreno`. Contiene riferimenti a variabili non definite (`dati` in `mostra_risultato`). |
| `test.py`, `test2.py` | Script di prova delle due chiamate API. |

## API ViaggiaTreno

Base: `https://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno` (header `User-Agent`, `Accept`, `Referer` definiti in `HEADERS`).

1. `GET /cercaNumeroTreno/{numero}` → JSON con `codLocOrig` (codice stazione origine, es. `S01511`), `millisDataPartenza`, `descLocOrig`, `numeroTreno`.
2. `GET /andamentoTreno/{codLocOrig}/{numero}/{millisDataPartenza}` → JSON con `fermate[]` e `fermateSoppresse`.

Campi di ogni fermata: `stazione`, `id`, `progressivo`, `tipoFermata` (`P` partenza, `A` arrivo, altrimenti intermedia), `arrivo_teorico`, `partenza_teorica`, `arrivoReale`, `partenzaReale` (timestamp Unix **in millisecondi**), `ritardo`, `ritardoArrivo`, `ritardoPartenza`, binari.

## Architettura (`app_treni2.py`)

- `scarica_treno(session, numero)`: le due chiamate API per un treno; restituisce `numero`, `identificativo`, `dati` (JSON grezzo) e `fermate` (da `estrai_fermate2`). Solleva eccezione se il treno non esiste.
- `RicercaTreno(QThread)`: un treno, segnali `risultato(dict)` / `errore(str)`.
- `RicercaLinea(QThread)`: scarica in sequenza i treni di una linea ed emette `treno_pronto` per ognuno (il grafico si costruisce progressivamente), `treno_fallito` e `progresso`. Supporta `requestInterruption()` (usato in `closeEvent`).
- `estrai_fermate2()` conserva arrivo e partenza separati, binari e soppressioni; `estrai_fermate()` è codice residuo non più usato.
- `disegna_treno(grafico, fermate, posizione_y, colore, numero, ...)`: disegna la traccia di un treno (continua = programmato, tratteggiata = effettivo) con etichetta del numero. `posizione_y` è una funzione fermata → Y.
- `OraAxis(pg.AxisItem)`: asse X in **secondi** mostrato come `HH:MM` ora di Roma, tacche su minuti/ore tonde, senza prefisso SI. I millisecondi dell'API vanno divisi per 1000 (`ms_a_secondi`).
- `Finestra(QMainWindow)`: schede *Grafico X/Y* (demo), *Fermate*, *Grafico ritardi*, *Grafico orario* (solo il treno cercato, ridisegnato a ogni ricerca), *Orario linea*, *JSON*. A destra delle schede (`setCornerWidget`) un pulsante per ogni voce di `LINEE`: avvia `carica_linea()`.

### Database locale

`scarica_treno` cerca prima in `database/AAAA-MM-GG/<numero>.json` (data odierna, ora italiana; cartella creata all'avvio da `cartella_oggi()`). Se il file manca interroga l'API e salva la risposta **solo se il treno è arrivato a destinazione** (`treno_arrivato`: flag `arrivato` dell'API oppure `arrivoReale` sull'ultima fermata). Il file contiene `{"identificativo": ..., "dati": ...}` (risposte grezze di `cercaNumeroTreno` e `andamentoTreno`); la scrittura passa da un `.tmp` + `os.replace`. Il risultato riporta `da_database: True/False`, mostrato nella barra di stato. Vale sia per la ricerca singola sia per le linee. La cartella `database/` è esclusa da git.

### Aggiungere una linea

Aggiungere una voce a `LINEE` con `treni` (numeri da scaricare) e `stazioni` (lista ordinata di `(codice, nome)`, dall'alto verso il basso nel grafico). Le fermate sono abbinate tramite il **codice stazione** (`id` della fermata, es. `S01511`): le fermate non elencate vengono ignorate. Colore per parità del numero (`COLORE_PARI` / `COLORE_DISPARI`), che di norma corrisponde alla direzione.

Carnate-Seregno (10254–10280): pari Carnate→Seregno, dispari Seregno→Carnate; stazioni Carnate Usmate `S01511`, Lesmo `S01501`, Macherio Sovico `S01500`, Seregno `S01318`.

## Problemi noti

- `estrai_fermate` è codice residuo.
- Sull'asse Y le stazioni sono equidistanti (indice), non in proporzione ai km.
- `andamentoTreno` restituisce la corsa del giorno: gli orari effettivi ci sono solo per i treni già partiti.
- L'API ViaggiaTreno non è documentata ufficialmente: i nomi dei campi possono cambiare.
