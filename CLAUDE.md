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
python app_treni.py             # versione funzionante
```

Python 3.12. Su Windows serve `tzdata` per `zoneinfo("Europe/Rome")`. Non ci sono test automatici né linter configurati.

## File

| File | Ruolo |
|---|---|
| `app_treni2.py` | Versione più recente (in sviluppo). Orario grafico **multi-treno** con asse Y condiviso tra treni. |
| `app_treni.py` | Versione precedente: orario grafico di un solo treno (le stazioni sono indicizzate per posizione). |
| `main.py` | Primo prototipo: GUI a due pannelli, parsing testuale di `cercaNumeroTreno`. Contiene riferimenti a variabili non definite (`dati` in `mostra_risultato`). |
| `test.py`, `test2.py` | Script di prova delle due chiamate API. |

## API ViaggiaTreno

Base: `https://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno` (header `User-Agent`, `Accept`, `Referer` definiti in `HEADERS`).

1. `GET /cercaNumeroTreno/{numero}` → JSON con `codLocOrig` (codice stazione origine, es. `S01511`), `millisDataPartenza`, `descLocOrig`, `numeroTreno`.
2. `GET /andamentoTreno/{codLocOrig}/{numero}/{millisDataPartenza}` → JSON con `fermate[]` e `fermateSoppresse`.

Campi di ogni fermata: `stazione`, `id`, `progressivo`, `tipoFermata` (`P` partenza, `A` arrivo, altrimenti intermedia), `arrivo_teorico`, `partenza_teorica`, `arrivoReale`, `partenzaReale` (timestamp Unix **in millisecondi**), `ritardo`, `ritardoArrivo`, `ritardoPartenza`, binari.

## Architettura (`app_treni2.py`)

- `RicercaTreno(QThread)`: esegue le due chiamate in background ed emette `risultato(dict)` con `identificativo`, `dati` (JSON grezzo) e `fermate` (normalizzate), oppure `errore(str)`.
- `estrai_fermate()` sceglie un solo orario/ritardo per fermata in base a `tipoFermata`; `estrai_fermate2()` conserva arrivo e partenza separati, binari e soppressioni. Il thread usa `estrai_fermate2` per la GUI.
- `OraAxis(pg.AxisItem)`: asse X che mostra i timestamp (in **secondi**) come `HH:MM` ora di Roma. I millisecondi dell'API vanno divisi per 1000 prima di disegnarli.
- `Finestra(QMainWindow)`: schede *Grafico X/Y* (demo sin/cos), *Fermate* (tabella), *Grafico ritardi*, *Grafico orario*, *JSON* (risposta grezza).
- Orario grafico multi-treno: `self.stazioni_grafico` (nome normalizzato → Y), `self.ordine_stazioni` e `self.treni_grafico` persistono tra ricerche; ogni nuovo treno aggiunge le proprie stazioni in coda e viene disegnato con un colore della palette (linea continua = programmato, tratteggiata = effettivo). Asse Y invertito.

## Problemi noti

- **`app_treni2.py` non si avvia**: alla fine della classe `Finestra` (circa righe 830–878) c'è codice incollato a livello di corpo della classe (`chiave_stazione(f)`, ciclo `for f in fermate`, `timestamp(...)`) che usa `fermate` e `self` non definiti → `NameError` all'import. Sembra una bozza per usare l'`id` della stazione come chiave al posto del nome: va integrato in `aggiorna_grafico_orario` o rimosso.
- `aggiorna_grafico_orario_old` e `estrai_fermate` sono codice residuo.
- Nell'orario multi-treno le stazioni nuove vengono accodate in fondo all'asse Y: per treni con percorsi diversi l'ordine delle stazioni può non rispecchiare la geografia della linea.
- L'API ViaggiaTreno non è documentata ufficialmente: i nomi dei campi possono cambiare.
