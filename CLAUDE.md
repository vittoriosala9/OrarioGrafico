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
| `app_treni2.py` | Versione più recente (in sviluppo). Orario grafico del singolo treno + scheda *Orario linee*: più linee insieme su un intervallo di stazioni a scelta (linee predefinite in `LINEE`). |
| `app_treni.py` | Versione precedente: orario grafico di un solo treno (le stazioni sono indicizzate per posizione). |
| `main.py` | Primo prototipo: GUI a due pannelli, parsing testuale di `cercaNumeroTreno`. Contiene riferimenti a variabili non definite (`dati` in `mostra_risultato`). |
| `test.py`, `test2.py` | Script di prova delle due chiamate API. |
| `progressive_km.json` | Progressive chilometriche delle stazioni per l'asse *Scala km* (versionato in git). |

## API ViaggiaTreno

Base: `https://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno` (header `User-Agent`, `Accept`, `Referer` definiti in `HEADERS`).

1. `GET /cercaNumeroTreno/{numero}` → JSON con `codLocOrig` (codice stazione origine, es. `S01511`), `millisDataPartenza`, `descLocOrig`, `numeroTreno`.
2. `GET /andamentoTreno/{codLocOrig}/{numero}/{millisDataPartenza}` → JSON con `fermate[]` e `fermateSoppresse`.

Campi di ogni fermata: `stazione`, `id`, `progressivo`, `tipoFermata` (`P` partenza, `A` arrivo, altrimenti intermedia), `arrivo_teorico`, `partenza_teorica`, `arrivoReale`, `partenzaReale` (timestamp Unix **in millisecondi**), `ritardo`, `ritardoArrivo`, `ritardoPartenza`, binari.

## Architettura (`app_treni2.py`)

- `scarica_treno(session, numero)`: le due chiamate API per un treno; restituisce `numero`, `identificativo`, `dati` (JSON grezzo) e `fermate` (da `estrai_fermate2`). Solleva eccezione se il treno non esiste.
- `RicercaTreno(QThread)`: un treno, segnali `risultato(dict)` / `errore(str)`.
- `RicercaLinea(QThread)`: riceve coppie `(linea, numero)`, scarica in sequenza ed emette `treno_pronto` per ognuno (con chiave `linea`) (il grafico si costruisce progressivamente), `treno_fallito` e `progresso`. Supporta `requestInterruption()` (usato in `closeEvent`).
- `estrai_fermate2()` conserva arrivo e partenza separati, binari e soppressioni; `estrai_fermate()` è codice residuo non più usato.
- `disegna_treno(grafico, fermate, posizione_y, colore, numero, ...)`: disegna la traccia di un treno (continua = programmato, tratteggiata = effettivo) con etichetta del numero. `posizione_y` è una funzione fermata → Y.
- `OraAxis(pg.AxisItem)`: asse X in **secondi** mostrato come `HH:MM` ora di Roma, tacche su minuti/ore tonde, senza prefisso SI. I millisecondi dell'API vanno divisi per 1000 (`ms_a_secondi`).
- `Finestra(QMainWindow)`: schede *Grafico X/Y* (demo), *Fermate*, *Grafico ritardi*, *Grafico orario* (solo il treno cercato, ridisegnato a ogni ricerca), *Orario linee*, *JSON*.

### Scheda *Orario linee*

- Barra: una casella per ogni voce di `LINEE`, elenchi *Da* / *A*, pulsanti *Disegna* e *Aggiorna dati* (riscarica le linee selezionate; i treni arrivati arrivano comunque dal database).
- `ordina_stazioni(linee)` unisce gli elenchi di stazioni delle linee selezionate con un ordinamento topologico (le stazioni comuni fanno da raccordo; a parità resta l'ordine di comparsa, così i rami restano compatti) e restituisce anche il grafo dei successori.
- `stazioni_intervallo()` prende le stazioni tra *Da* e *A*; se due stazioni consecutive non sono collegate lungo una linea (`raggiungibile`) l'intervallo mescola rami diversi (es. Seregno/Osnago, Sesto/Milano C.le) e viene rifiutato con un avviso. *Da* va in alto.
- I treni scaricati restano in memoria in `self.treni_linee[linea][numero]` (svuotata al cambio di data): cambiare intervallo o linee già scaricate ridisegna senza richieste; si scaricano solo le linee mancanti.
- Colore per linea (`LINEE[...]["colore"]`), legenda costruita a mano (una voce programmato + effettivo per linea).
- Asse Y: con la casella *Scala km* (attiva di default) e **tutte** le stazioni dell'intervallo presenti in `PROGRESSIVE_KM`, le stazioni sono alla distanza reale; altrimenti equidistanti (indice) e la barra di stato elenca le progressive mancanti. In scala km `y_stazioni_linea` contiene *tutte* le stazioni con progressiva, anche fuori intervallo: così un treno che attraversa l'intervallo senza fermarsi (es. RE8 su Arcore-Airuno) viene disegnato e tagliato dai bordi; `intervallo_y` serve a mettere l'etichetta del numero dentro la parte visibile. La stazione *Da* resta in alto (`invertY` in base al verso dei km).
- `PROGRESSIVE_KM`: {codice: km} caricato all'avvio da **`progressive_km.json`** (`carica_progressive`; voci con `codice: null` ignorate, file mancante → asse equidistante). Origine unica Monza = 0 (linea Monza-Lecco, valori forniti dall'utente). Per aggiungere stazioni si modifica il JSON, non il codice. Per estendere oltre Monza usare valori negativi (Milano C.le = -11.934); i rami (es. Carnate-Seregno) richiedono un riferimento coerente con il tronco comune.

### Database locale

Un file SQLite al giorno: `database/AAAA-MM-GG.sqlite`. La **ricerca** avviene nel file di oggi (ora italiana); il **salvataggio** nel file della **data della corsa** (`data_corsa(identificativo)`, da `dataPartenza`), perché i treni serali possono arrivare dopo mezzanotte (es. RE8 2844: parte 22:19, arriva 00:20). Tabella `treni(numero PRIMARY KEY, identificativo, dati, salvato_il)`: `identificativo` e `dati` sono i **JSON completi** di `cercaNumeroTreno` e `andamentoTreno` salvati come testo (interrogabili con `json_extract(dati, '$.ritardo')`).

`scarica_treno` cerca prima nel database del giorno (`leggi_da_database`); se il treno manca interroga l'API e salva **solo se il treno è arrivato a destinazione** (`treno_arrivato`: flag `arrivato` dell'API oppure `arrivoReale` sull'ultima fermata). `apri_database()` apre una connessione nuova a ogni chiamata (le connessioni SQLite non si condividono tra thread; `timeout=10` per le scritture concorrenti di ricerca singola e linea). Il risultato riporta `da_database: True/False`, mostrato nella barra di stato. La cartella `database/` è esclusa da git.

### Aggiungere una linea

Aggiungere una voce a `LINEE` con `colore`, `treni` (numeri da scaricare) e `stazioni` (lista ordinata di `(codice, nome)`, dall'alto verso il basso nel grafico). Le fermate sono abbinate tramite il **codice stazione** (`id` della fermata, es. `S01511`): le fermate non elencate vengono ignorate. Le stazioni comuni a più linee devono avere lo stesso codice e un ordine coerente, altrimenti `ordina_stazioni` segnala linee incompatibili.

Carnate-Seregno (10254–10280): pari Carnate→Seregno, dispari Seregno→Carnate; stazioni Carnate Usmate `S01511`, Lesmo `S01501`, Macherio Sovico `S01500`, Seregno `S01318`.

RE8 Milano-Tirano (2811–2845): pari da Milano Centrale, dispari verso Milano; percorsi variabili (alcuni fanno capolinea a Sondrio o Colico, il 2813 passa da Carnate, il 2817 ferma in tutta la Valtellina), quindi l'elenco stazioni è l'unione di tutte le fermate.

S8 Milano-Lecco (24814–24872): pari Milano P. Garibaldi→Lecco, dispari Lecco→Milano, 13 fermate; il 24815 non esiste e viene segnalato come non disponibile.

## Problemi noti

- `estrai_fermate` è codice residuo.
- Sull'asse Y le stazioni sono equidistanti (indice), non in proporzione ai km.
- `andamentoTreno` restituisce la corsa del giorno: gli orari effettivi ci sono solo per i treni già partiti.
- L'API ViaggiaTreno non è documentata ufficialmente: i nomi dei campi possono cambiare.
