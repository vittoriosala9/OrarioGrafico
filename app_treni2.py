
import sys
import json
import sqlite3
import requests
import numpy as np

from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QThread, pyqtSignal, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QLineEdit,
    QTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
    QTabWidget,
    QCheckBox,
    QComboBox,
)

import pyqtgraph as pg


BASE_URL = (
    "https://www.viaggiatreno.it/"
    "infomobilita/resteasy/viaggiatreno"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.viaggiatreno.it/",
}

ROME_TZ = ZoneInfo("Europe/Rome")

# Archivio locale dei treni arrivati: un file SQLite al giorno,
# database/AAAA-MM-GG.sqlite, con una riga per treno.
CARTELLA_DATABASE = Path(__file__).resolve().parent / "database"

SCHEMA_DATABASE = """
CREATE TABLE IF NOT EXISTS treni (
    numero          TEXT PRIMARY KEY,
    identificativo  TEXT NOT NULL,  -- JSON completo di cercaNumeroTreno
    dati            TEXT NOT NULL,  -- JSON completo di andamentoTreno
    salvato_il      TEXT NOT NULL   -- data e ora del salvataggio (ISO)
)
"""


def data_oggi():
    """Data odierna (ora italiana) nel formato AAAA-MM-GG."""
    return datetime.now(ROME_TZ).strftime("%Y-%m-%d")


def data_corsa(identificativo):
    """Data della corsa (AAAA-MM-GG) indicata dall'API.

    Un treno serale può arrivare dopo mezzanotte (es. 2844): va
    archiviato nel giorno in cui è partito, non in quello in cui
    è stato scaricato.
    """
    data = str(identificativo.get("dataPartenza") or "")[:10]

    if len(data) == 10 and data[4] == "-" and data[7] == "-":
        return data

    millis = identificativo.get("millisDataPartenza")
    try:
        return datetime.fromtimestamp(
            int(millis) / 1000, tz=ROME_TZ
        ).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return data_oggi()


def apri_database(data=None):
    """Apre (e se serve crea) il database di un giorno (default: oggi).

    Ogni chiamata apre una connessione propria: le connessioni
    SQLite non vanno condivise tra thread.
    """
    CARTELLA_DATABASE.mkdir(parents=True, exist_ok=True)
    percorso = CARTELLA_DATABASE / f"{data or data_oggi()}.sqlite"
    connessione = sqlite3.connect(percorso, timeout=10)
    connessione.execute(SCHEMA_DATABASE)
    return connessione


def treno_arrivato(dati):
    """True se il treno ha raggiunto la destinazione.

    Usa il flag 'arrivato' dell'API e, in alternativa, l'orario
    di arrivo reale all'ultima fermata.
    """
    if dati.get("arrivato") is True:
        return True

    fermate = dati.get("fermate") or []
    return bool(fermate) and fermate[-1].get("arrivoReale") is not None


def leggi_da_database(numero):
    """Restituisce (identificativo, dati) salvati oggi, oppure None."""
    try:
        with closing(apri_database()) as connessione:
            riga = connessione.execute(
                "SELECT identificativo, dati FROM treni WHERE numero = ?",
                (str(numero),),
            ).fetchone()

        if riga is None:
            return None

        return json.loads(riga[0]), json.loads(riga[1])
    except (sqlite3.Error, ValueError) as exc:
        # Database illeggibile: si ripiega sulla richiesta online.
        print(f"Database: impossibile leggere il treno {numero}: {exc}")
        return None


def salva_in_database(numero, identificativo, dati):
    """Salva le risposte complete di un treno arrivato a destinazione.

    Il file è quello della data della corsa, non di oggi.
    """
    with closing(apri_database(data_corsa(identificativo))) as connessione:
        # "with connessione" esegue il commit (o il rollback).
        with connessione:
            connessione.execute(
                "INSERT OR REPLACE INTO treni "
                "(numero, identificativo, dati, salvato_il) "
                "VALUES (?, ?, ?, ?)",
                (
                    str(numero),
                    json.dumps(identificativo, ensure_ascii=False),
                    json.dumps(dati, ensure_ascii=False),
                    datetime.now(ROME_TZ).isoformat(timespec="seconds"),
                ),
            )


def format_timestamp(timestamp):
    """Converte un timestamp Unix in millisecondi in HH:MM."""
    if timestamp is None or timestamp == "":
        return "--:--"

    try:
        return datetime.fromtimestamp(
            float(timestamp) / 1000,
            tz=ROME_TZ,
        ).strftime("%H:%M")
    except (ValueError, TypeError, OverflowError, OSError):
        return "--:--"


def estrai_fermate(dati):
    """Estrae gli orari e i ritardi dalla risposta andamentoTreno."""
    risultato = []

    for fermata in dati.get("fermate", []):
        # In una fermata intermedia sono disponibili sia arrivo
        # che partenza. Alla prima fermata normalmente interessa
        # la partenza, all'ultima normalmente interessa l'arrivo.
        arrivo_prog = fermata.get("arrivo_teorico")
        partenza_prog = fermata.get("partenza_teorica")
        arrivo_eff = fermata.get("arrivoReale")
        partenza_eff = fermata.get("partenzaReale")

        progressivo = fermata.get("progressivo", 0)
        tipo = fermata.get("tipoFermata")

        # Sceglie l'orario principale in base al tipo di fermata.
        if tipo == "P":
            programmata = partenza_prog or fermata.get("programmata")
            effettiva = partenza_eff or fermata.get("effettiva")
            ritardo = fermata.get(
                "ritardoPartenza",
                fermata.get("ritardo", 0),
            )
        elif tipo == "A":
            programmata = arrivo_prog or fermata.get("programmata")
            effettiva = arrivo_eff or fermata.get("effettiva")
            ritardo = fermata.get(
                "ritardoArrivo",
                fermata.get("ritardo", 0),
            )
        else:
            # Per le fermate intermedie preferiamo l'arrivo;
            # se non c'è, utilizziamo la partenza.
            programmata = (
                arrivo_prog
                if arrivo_prog is not None
                else partenza_prog
            )
            if programmata is None:
                programmata = fermata.get("programmata")

            effettiva = (
                arrivo_eff
                if arrivo_eff is not None
                else partenza_eff
            )
            if effettiva is None:
                effettiva = fermata.get("effettiva")

            ritardo = fermata.get("ritardo", 0)

        risultato.append({
            "stazione": fermata.get("stazione", ""),
            "programmata": programmata,
            "effettiva": effettiva,
            "ora_programmata": format_timestamp(programmata),
            "ora_effettiva": format_timestamp(effettiva),
            "ritardo": ritardo if ritardo is not None else 0,
            "progressivo": progressivo,
        })

    return risultato

def estrai_fermate2(dati):
    """Estrae gli orari programmati ed effettivi di ogni fermata."""

    risultato = []

    for fermata in dati.get("fermate", []):
        arrivo_prog = fermata.get("arrivo_teorico")
        partenza_prog = fermata.get("partenza_teorica")

        arrivo_eff = fermata.get("arrivoReale")
        partenza_eff = fermata.get("partenzaReale")

        # Fallback ai campi generici, se disponibili.
        if arrivo_prog is None and fermata.get("tipoFermata") == "A":
            arrivo_prog = fermata.get("programmata")

        if partenza_prog is None and fermata.get("tipoFermata") == "P":
            partenza_prog = fermata.get("programmata")

        if arrivo_eff is None and fermata.get("tipoFermata") == "A":
            arrivo_eff = fermata.get("effettiva")

        if partenza_eff is None and fermata.get("tipoFermata") == "P":
            partenza_eff = fermata.get("effettiva")

        risultato.append({
            "stazione": fermata.get("stazione", ""),
            "id": fermata.get("id"),
            "codLocOrig": fermata.get("codLocOrig"),
            "progressivo": fermata.get("progressivo", 0),
            "tipoFermata": fermata.get("tipoFermata"),

            # Timestamp Unix in millisecondi
            "arrivo_prog": arrivo_prog,
            "partenza_prog": partenza_prog,
            "arrivo_eff": arrivo_eff,
            "partenza_eff": partenza_eff,

            # Orari leggibili
            "ora_arrivo_prog": format_timestamp(arrivo_prog),
            "ora_partenza_prog": format_timestamp(partenza_prog),
            "ora_arrivo_eff": format_timestamp(arrivo_eff),
            "ora_partenza_eff": format_timestamp(partenza_eff),

            # Ritardi separati
            "ritardo_arrivo": fermata.get("ritardoArrivo"),
            "ritardo_partenza": fermata.get("ritardoPartenza"),
            "ritardo": fermata.get("ritardo"),

            # Binari
            "binario_arrivo_prog":
                fermata.get("binarioProgrammatoArrivoDescrizione"),
            "binario_arrivo_eff":
                fermata.get("binarioEffettivoArrivoDescrizione"),
            "binario_partenza_prog":
                fermata.get("binarioProgrammatoPartenzaDescrizione"),
            "binario_partenza_eff":
                fermata.get("binarioEffettivoPartenzaDescrizione"),

            # Stato e dati aggiuntivi
            "visualizzaPrevista": fermata.get("visualizzaPrevista"),
            "fermata_soppressa": False,
            "dati_originali": fermata,
        })

    # Contrassegna le fermate soppresse, se indicate dall'API.
    soppresse = set(dati.get("fermateSoppresse", []))

    for fermata in risultato:
        if fermata["id"] in soppresse:
            fermata["fermata_soppressa"] = True

    return risultato

# Linee predefinite per l'orario grafico multi-treno.
# Le stazioni sono elencate nell'ordine geografico della linea
# (dall'alto verso il basso nel grafico) e identificate dal codice
# ViaggiaTreno, più affidabile del nome.
LINEE = {
    "Carnate-Seregno": {
        "colore": "#2E8B57",
        "treni": list(range(10254, 10281)),
        "stazioni": [
            ("S01511", "CARNATE USMATE"),
            ("S01501", "LESMO"),
            ("S01500", "MACHERIO SOVICO"),
            ("S01318", "SEREGNO"),
        ],
    },
    "S8 Milano-Lecco": {
        # Pari: Milano P. Garibaldi -> Lecco; dispari: Lecco -> Milano.
        "colore": "#2878B5",
        "treni": list(range(24814, 24873)),
        "stazioni": [
            ("S01645", "MILANO PORTA GARIBALDI"),
            ("S01326", "MILANO GRECO PIRELLI"),
            ("S01325", "SESTO S.GIOVANNI"),
            ("S01322", "MONZA"),
            ("S01510", "ARCORE"),
            ("S01511", "CARNATE USMATE"),
            ("S01512", "OSNAGO"),
            ("S01513", "CERNUSCO-MERATE"),
            ("S01514", "OLGIATE-CALCO-BRIVIO"),
            ("S01515", "AIRUNO"),
            ("S01524", "CALOLZIOCORTE OLGINATE"),
            ("S01522", "LECCO MAGGIANICO"),
            ("S01520", "LECCO"),
        ],
    },
    "RE8 Milano-Tirano": {
        # Pari: Milano C.le -> Valtellina; dispari: verso Milano.
        # Alcune fermate sono servite solo da pochi treni (es. 2817
        # omnibus in Valtellina, 2813 via Carnate, 2811 a Dervio).
        "colore": "#D9534F",
        "treni": list(range(2811, 2846)),
        "stazioni": [
            ("S01700", "MILANO CENTRALE"),
            ("S01322", "MONZA"),
            ("S01511", "CARNATE USMATE"),
            ("S01524", "CALOLZIOCORTE OLGINATE"),
            ("S01520", "LECCO"),
            ("S01415", "MANDELLO DEL LARIO"),
            ("S01411", "VARENNA ESINO"),
            ("S01409", "BELLANO TARTAVALLE TERME"),
            ("S01408", "DERVIO"),
            ("S01420", "COLICO"),
            ("S01425", "MORBEGNO"),
            ("S01430", "SONDRIO"),
            ("S01433", "POGGIRIDENTI-TRESIVIO-PIATEDA"),
            ("S01434", "PONTE IN VALTELLINA"),
            ("S01435", "CHIURO"),
            ("S01436", "S.GIACOMO DI TEGLIO"),
            ("S01437", "TRESENDA-APRICA-TEGLIO"),
            ("S01438", "BIANZONE"),
            ("S01439", "VILLA DI TIRANO"),
            ("S01440", "TIRANO"),
        ],
    },
}

# Progressive chilometriche (km) per l'asse "Scala km" dell'orario
# grafico delle linee, lette da progressive_km.json (stessa cartella
# dello script). Tutte le stazioni si riferiscono alla stessa origine.
FILE_PROGRESSIVE = Path(__file__).resolve().parent / "progressive_km.json"


def carica_progressive(percorso=FILE_PROGRESSIVE):
    """Legge le progressive km: restituisce {codice stazione: km}.

    Le voci senza codice (es. fermate soppresse) vengono ignorate.
    Se il file manca o non è valido restituisce un dizionario vuoto:
    l'asse dell'orario grafico resta allora a stazioni equidistanti.
    """
    try:
        with open(percorso, encoding="utf-8") as file:
            contenuto = json.load(file)

        progressive = {}
        for stazione in contenuto.get("stazioni", []):
            codice = stazione.get("codice")
            if codice:
                progressive[codice] = float(stazione["km"])
        return progressive

    except FileNotFoundError:
        print(f"Progressive km: file {percorso.name} non trovato.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"Progressive km: impossibile leggere {percorso.name}: {exc}")

    return {}


PROGRESSIVE_KM = carica_progressive()


# Colore della traccia nell'orario grafico del treno singolo.
COLORE_TRENO_SINGOLO = "#2878B5"


def ordina_stazioni(nomi_linee):
    """Unisce gli elenchi di stazioni di più linee in un unico ordine.

    Ogni linea impone l'ordine delle proprie stazioni; le stazioni
    comuni (es. Monza, Lecco) fanno da raccordo. Restituisce
    (ordine, successori): ordine è la lista di (codice, nome),
    successori il grafo stazione -> stazioni seguenti, usato per
    riconoscere i rami diversi. Solleva ValueError se le linee
    elencano le stazioni comuni in ordini contraddittori.
    """
    nomi = {}
    successori = {}
    prima_comparsa = {}

    for nome_linea in nomi_linee:
        stazioni = LINEE[nome_linea]["stazioni"]
        for codice, nome in stazioni:
            nomi.setdefault(codice, nome)
            successori.setdefault(codice, set())
            prima_comparsa.setdefault(codice, len(prima_comparsa))
        for (precedente, _), (seguente, _) in zip(stazioni, stazioni[1:]):
            successori[precedente].add(seguente)

    # Ordinamento topologico; a parità si mantiene l'ordine in cui
    # le stazioni compaiono, così le stazioni di un ramo restano vicine.
    entranti = {codice: 0 for codice in nomi}
    for seguenti in successori.values():
        for codice in seguenti:
            entranti[codice] += 1

    pronte = [codice for codice in nomi if entranti[codice] == 0]
    ordine = []

    while pronte:
        pronte.sort(key=prima_comparsa.get)
        codice = pronte.pop(0)
        ordine.append(codice)
        for seguente in successori[codice]:
            entranti[seguente] -= 1
            if entranti[seguente] == 0:
                pronte.append(seguente)

    if len(ordine) != len(nomi):
        raise ValueError(
            "Le linee selezionate elencano le stazioni in ordini "
            "contraddittori."
        )

    return [(codice, nomi[codice]) for codice in ordine], successori


def raggiungibile(successori, partenza, arrivo):
    """True se 'arrivo' segue 'partenza' lungo almeno una linea."""
    da_visitare = [partenza]
    visitate = set()

    while da_visitare:
        codice = da_visitare.pop()
        if codice == arrivo:
            return True
        if codice in visitate:
            continue
        visitate.add(codice)
        da_visitare.extend(successori.get(codice, ()))

    return False

# Spazio (pixel) riservato ai nomi delle stazioni sull'asse Y.
LARGHEZZA_ASSE_STAZIONI = 240


def scarica_treno(session, numero):
    """Restituisce i dati di un treno, dal database locale o online.

    Se il treno è già stato salvato oggi viene letto dal file;
    altrimenti si interroga ViaggiaTreno (cercaNumeroTreno e poi
    andamentoTreno) e, se il treno è arrivato a destinazione, la
    risposta viene salvata nel database. Solleva un'eccezione se
    il treno non viene trovato.
    """
    locale = leggi_da_database(numero)
    if locale is not None:
        identificativo, dati = locale
        return componi_risultato(numero, identificativo, dati, True)

    # 1. Identifica la corsa.
    response = session.get(
        f"{BASE_URL}/cercaNumeroTreno/{numero}",
        headers=HEADERS,
        timeout=15,
    )
    response.raise_for_status()

    if not response.text.strip():
        raise ValueError(f"Treno {numero} non trovato.")

    identificativo = response.json()

    codice_stazione = identificativo.get("codLocOrig")
    timestamp = identificativo.get("millisDataPartenza")

    if not codice_stazione or not timestamp:
        raise ValueError(
            "La risposta non contiene la stazione "
            "di origine o il timestamp della corsa."
        )

    # 2. Recupera lo stato e le fermate.
    response = session.get(
        f"{BASE_URL}/andamentoTreno/"
        f"{codice_stazione}/{numero}/{timestamp}",
        headers=HEADERS,
        timeout=15,
    )
    response.raise_for_status()

    if not response.text.strip():
        raise ValueError(f"Nessun andamento per il treno {numero}.")

    dati = response.json()
    risultato = componi_risultato(numero, identificativo, dati, False)

    if treno_arrivato(dati):
        try:
            salva_in_database(numero, identificativo, dati)
        except (OSError, sqlite3.Error) as exc:
            print(f"Database: impossibile salvare il treno {numero}: {exc}")

    return risultato


def componi_risultato(numero, identificativo, dati, da_database):
    fermate = estrai_fermate2(dati)

    if not fermate:
        raise ValueError("La risposta non contiene fermate.")

    return {
        "numero": str(numero),
        "identificativo": identificativo,
        "dati": dati,
        "fermate": fermate,
        "da_database": da_database,
    }


class RicercaTreno(QThread):
    """Scarica un singolo treno senza bloccare la GUI."""

    risultato = pyqtSignal(dict)
    errore = pyqtSignal(str)

    def __init__(self, numero):
        super().__init__()
        self.numero = numero

    def run(self):
        try:
            self.risultato.emit(
                scarica_treno(requests.Session(), self.numero)
            )
        except Exception as exc:
            self.errore.emit(str(exc))


class RicercaLinea(QThread):
    """Scarica in sequenza i treni di una o più linee.

    Riceve coppie (linea, numero). Ogni treno viene emesso appena
    disponibile (con la chiave "linea"), così il grafico si
    costruisce progressivamente. Un treno non trovato non
    interrompe la ricerca degli altri.
    """

    treno_pronto = pyqtSignal(dict)
    treno_fallito = pyqtSignal(str, str)
    progresso = pyqtSignal(int, int)

    def __init__(self, treni):
        super().__init__()
        self.treni = [(linea, str(numero)) for linea, numero in treni]

    def run(self):
        session = requests.Session()
        totale = len(self.treni)

        for indice, (linea, numero) in enumerate(self.treni, start=1):
            if self.isInterruptionRequested():
                break

            try:
                risultato = scarica_treno(session, numero)
                risultato["linea"] = linea
                self.treno_pronto.emit(risultato)
            except Exception as exc:
                self.treno_fallito.emit(numero, str(exc))

            self.progresso.emit(indice, totale)


def ms_a_secondi(valore):
    """Converte un timestamp ViaggiaTreno (ms) in secondi."""
    if valore is None or valore == "":
        return None
    try:
        return float(valore) / 1000.0
    except (TypeError, ValueError):
        return None


def disegna_treno(grafico, fermate, posizione_y, colore,
                  numero, nome_prog=None, nome_eff=None,
                  intervallo_y=None):
    """Disegna la traccia di un treno su un orario grafico.

    posizione_y: funzione che, data una fermata, restituisce la
    coordinata Y della stazione (o None per ignorarla).
    intervallo_y: (min, max) della parte visibile, usato per
    posizionare l'etichetta del numero dentro il grafico.
    Linea continua = orario programmato, tratteggiata = effettivo.
    """
    punti_prog = []
    punti_eff = []

    # Le fermate vanno percorse nell'ordine ricevuto dall'API;
    # per ogni stazione si uniscono arrivo e partenza.
    for f in fermate:
        y = posizione_y(f)
        if y is None:
            continue

        for campi, punti in (
                (("arrivo_prog", "partenza_prog"), punti_prog),
                (("arrivo_eff", "partenza_eff"), punti_eff),
        ):
            for campo in campi:
                t = ms_a_secondi(f.get(campo))
                if t is not None and (t, y) not in punti[-1:]:
                    punti.append((t, y))

    if punti_prog:
        xp, yp = zip(*punti_prog)
        grafico.plot(
            xp, yp,
            pen=pg.mkPen(colore, width=2),
            symbol="o",
            symbolSize=5,
            symbolBrush=colore,
            name=nome_prog,
        )

    if punti_eff:
        xe, ye = zip(*punti_eff)
        grafico.plot(
            xe, ye,
            pen=pg.mkPen(colore, width=2, style=Qt.PenStyle.DashLine),
            symbol="t",
            symbolSize=6,
            symbolBrush=colore,
            name=nome_eff,
        )

    # Etichetta con il numero del treno all'inizio della traccia.
    punti = punti_prog or punti_eff
    if intervallo_y is not None:
        y_min, y_max = intervallo_y
        punti = [p for p in punti if y_min <= p[1] <= y_max]
    inizio = punti[0] if punti else None
    if inizio is not None:
        etichetta = pg.TextItem(str(numero), color=colore, anchor=(0, 1))
        etichetta.setPos(*inizio)
        grafico.addItem(etichetta)


class OraAxis(pg.AxisItem):
    """Asse X con timestamp Unix visualizzati come HH:MM."""

    # Intervalli "da orologio" tra le tacche, in secondi.
    INTERVALLI = [60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Evita la scritta "(x1e+09)" accanto all'etichetta.
        self.enableAutoSIPrefix(False)

    def tickSpacing(self, minVal, maxVal, size):
        """Tacche su minuti/ore tonde invece che su valori decimali."""
        durata = maxVal - minVal
        if durata <= 0 or size <= 0:
            return super().tickSpacing(minVal, maxVal, size)

        # Al massimo una tacca principale ogni ~80 pixel.
        tacche_max = max(2, size / 80)
        indice = len(self.INTERVALLI) - 1
        for i, passo in enumerate(self.INTERVALLI):
            if durata / passo <= tacche_max:
                indice = i
                break

        principale = self.INTERVALLI[indice]
        secondaria = self.INTERVALLI[indice - 1] if indice > 0 else 30
        return [(principale, 0), (secondaria, 0)]

    def tickStrings(self, values, scale, spacing):
        return [
            datetime.fromtimestamp(
                valore, ZoneInfo("Europe/Rome")
            ).strftime("%H:%M")
            for valore in values
        ]

class Finestra(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            "PyQtGraph - Monitoraggio treni ViaggiaTreno"
        )
        self.resize(1250, 800)

        # Crea subito il database del giorno.
        apri_database().close()

        self.thread = None
        self.thread_linea = None
        self.fermate_correnti = []

        # Orario grafico delle linee.
        # Treni scaricati, per linea: {linea: {numero: risultato}}.
        # Restano in memoria per ridisegnare senza nuove richieste.
        self.treni_linee = {}
        self.data_treni_linee = data_oggi()
        self.linee_visualizzate = []
        self.y_stazioni_linea = {}
        self.intervallo_y_linea = None
        self.nota_asse_linea = ""
        self.ordine_stazioni_linee = []
        self.successori_stazioni = {}
        self.treni_falliti = []
        self.treni_da_database = 0

        centrale = QWidget()
        self.setCentralWidget(centrale)

        layout = QVBoxLayout(centrale)

        # Barra di ricerca
        barra = QHBoxLayout()

        barra.addWidget(QLabel("Numero treno:"))

        self.input_treno = QLineEdit()
        self.input_treno.setPlaceholderText("Es. 10278")
        self.input_treno.setText("10278")
        barra.addWidget(self.input_treno)

        self.btn_cerca = QPushButton("Cerca treno")
        self.btn_cerca.clicked.connect(self.cerca_treno)
        barra.addWidget(self.btn_cerca)

        layout.addLayout(barra)

        self.stato = QLabel("Inserisci un numero di treno.")
        layout.addWidget(self.stato)

        # Schede dell'interfaccia
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        # Scheda 1: grafico di esempio X/Y
        pagina_xy = QWidget()
        layout_xy = QVBoxLayout(pagina_xy)

        self.grafico_xy = pg.PlotWidget()
        self.grafico_xy.setBackground("w")
        self.grafico_xy.showGrid(x=True, y=True, alpha=0.3)
        self.grafico_xy.setLabel("bottom", "X")
        self.grafico_xy.setLabel("left", "Y")
        self.grafico_xy.setTitle("Serie X e Y")

        layout_xy.addWidget(self.grafico_xy)

        self.btn_aggiorna = QPushButton("Aggiorna grafico X/Y")
        self.btn_aggiorna.clicked.connect(self.aggiorna_grafico_xy)
        layout_xy.addWidget(self.btn_aggiorna)

        self.tabs.addTab(pagina_xy, "Grafico X/Y")

        # Scheda 2: tabella delle fermate
        pagina_tabella = QWidget()
        layout_tabella = QVBoxLayout(pagina_tabella)

        self.tabella = QTableWidget(0, 7)
        self.tabella.setHorizontalHeaderLabels([
            "Stazione",
            "Arrivo prog.",
            "Arrivo",
            "Partenza prog.",
            "Partenza",
            "Ritardo (min)",
            "Progressivo",
        ])
        self.tabella.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tabella.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.ResizeToContents
        )
        layout_tabella.addWidget(self.tabella)
        self.tabs.addTab(pagina_tabella, "Fermate")

        # Scheda 3: grafico dei ritardi
        pagina_ritardi = QWidget()
        layout_ritardi = QVBoxLayout(pagina_ritardi)

        self.grafico_ritardi = pg.PlotWidget()
        self.grafico_ritardi.setBackground("w")
        self.grafico_ritardi.showGrid(x=True, y=True, alpha=0.3)
        self.grafico_ritardi.setLabel("bottom", "Stazione")
        self.grafico_ritardi.setLabel("left", "Ritardo", units="min")
        self.grafico_ritardi.setTitle("Ritardo lungo il percorso")

        layout_ritardi.addWidget(self.grafico_ritardi)
        self.tabs.addTab(pagina_ritardi, "Grafico ritardi")

        # Scheda 4: grafico orario
        pagina_orario = QWidget()
        layout_orario = QVBoxLayout(pagina_orario)

        self.grafico_orario = pg.PlotWidget(
            axisItems={
                "bottom": OraAxis(orientation="bottom")
            }
        )

        self.grafico_orario.setBackground("w")
        self.grafico_orario.showGrid(x=True, y=True, alpha=0.3)
        self.grafico_orario.setLabel("bottom", "Orario")
        self.grafico_orario.setLabel("left", "Stazione")
        self.grafico_orario.setTitle("Orario grafico del treno cercato")
        self.grafico_orario.getAxis("left").setWidth(LARGHEZZA_ASSE_STAZIONI)
        self.grafico_orario.addLegend(brush=pg.mkBrush(255, 255, 255, 220))

        layout_orario.addWidget(self.grafico_orario)
        self.tabs.addTab(pagina_orario, "Grafico orario")

        # Scheda 5: orario grafico di più linee su un intervallo
        pagina_linea = QWidget()
        layout_linea = QVBoxLayout(pagina_linea)

        barra_linee = QHBoxLayout()
        barra_linee.addWidget(QLabel("Linee:"))

        self.caselle_linee = {}
        for nome_linea in LINEE:
            casella = QCheckBox(nome_linea)
            casella.toggled.connect(self.aggiorna_elenco_stazioni)
            barra_linee.addWidget(casella)
            self.caselle_linee[nome_linea] = casella

        barra_linee.addStretch()

        barra_linee.addWidget(QLabel("Da:"))
        self.combo_da = QComboBox()
        barra_linee.addWidget(self.combo_da)

        barra_linee.addWidget(QLabel("A:"))
        self.combo_a = QComboBox()
        barra_linee.addWidget(self.combo_a)

        self.casella_km = QCheckBox("Scala km")
        self.casella_km.setChecked(True)
        self.casella_km.setToolTip(
            "Stazioni alla distanza reale (progressive chilometriche). "
            "Se manca la progressiva di una stazione dell'intervallo "
            "si usano stazioni equidistanti."
        )
        barra_linee.addWidget(self.casella_km)

        self.btn_disegna = QPushButton("Disegna")
        self.btn_disegna.clicked.connect(lambda: self.disegna_linee())
        barra_linee.addWidget(self.btn_disegna)

        self.btn_aggiorna_linee = QPushButton("Aggiorna dati")
        self.btn_aggiorna_linee.setToolTip(
            "Scarica di nuovo i treni delle linee selezionate "
            "(i treni arrivati vengono letti dal database)."
        )
        self.btn_aggiorna_linee.clicked.connect(
            lambda: self.disegna_linee(forza_scaricamento=True)
        )
        barra_linee.addWidget(self.btn_aggiorna_linee)

        layout_linea.addLayout(barra_linee)

        # Controlli disattivati durante lo scaricamento.
        self.controlli_linee = [
            *self.caselle_linee.values(),
            self.combo_da,
            self.combo_a,
            self.casella_km,
            self.btn_disegna,
            self.btn_aggiorna_linee,
        ]

        self.grafico_linea = pg.PlotWidget(
            axisItems={
                "bottom": OraAxis(orientation="bottom")
            }
        )
        self.grafico_linea.setBackground("w")
        self.grafico_linea.showGrid(x=True, y=True, alpha=0.3)
        self.grafico_linea.setLabel("bottom", "Orario")
        self.grafico_linea.setLabel("left", "Stazione")
        self.grafico_linea.setTitle(
            "Seleziona una o più linee e l'intervallo di stazioni"
        )
        self.grafico_linea.addLegend(brush=pg.mkBrush(255, 255, 255, 220))
        self.grafico_linea.invertY(True)
        self.grafico_linea.getAxis("left").setWidth(LARGHEZZA_ASSE_STAZIONI)

        layout_linea.addWidget(self.grafico_linea)
        self.indice_tab_linea = self.tabs.addTab(
            pagina_linea, "Orario linee"
        )

        # Scheda 5: risposta completa per diagnostica
        pagina_json = QWidget()
        layout_json = QVBoxLayout(pagina_json)

        self.output_json = QTextEdit()
        self.output_json.setReadOnly(True)
        layout_json.addWidget(self.output_json)

        self.tabs.addTab(pagina_json, "JSON")

        self.aggiorna_grafico_xy()

    def aggiorna_grafico_xy(self):
        x = np.linspace(0, 10, 200)
        y = np.sin(x)

        self.grafico_xy.clear()
        self.grafico_xy.plot(
            x, y,
            pen=pg.mkPen("b", width=2),
            name="sin(x)",
        )
        self.grafico_xy.plot(
            x, np.cos(x),
            pen=pg.mkPen("r", width=2),
            name="cos(x)",
        )

    def cerca_treno(self):
        numero = self.input_treno.text().strip()

        if not numero.isdigit():
            QMessageBox.warning(
                self,
                "Numero non valido",
                "Inserisci un numero di treno numerico.",
            )
            return

        if self.thread is not None and self.thread.isRunning():
            return

        self.btn_cerca.setEnabled(False)
        self.stato.setText(
            f"Ricerca del treno {numero} in corso..."
        )
        self.output_json.clear()

        self.thread = RicercaTreno(numero)
        self.thread.risultato.connect(self.mostra_risultato)
        self.thread.errore.connect(self.mostra_errore)
        self.thread.finished.connect(self.ricerca_terminata)
        self.thread.start()

    def ricerca_terminata(self):
        self.btn_cerca.setEnabled(True)

    def mostra_risultato(self, risultato):
        identificativo = risultato["identificativo"]
        dati = risultato["dati"]
        fermate = risultato["fermate"]
        print("fermate:", fermate)

        self.fermate_correnti = fermate

        origine = identificativo.get("descLocOrig", "")
        numero = identificativo.get("numeroTreno", "")

        provenienza = (
            "database locale" if risultato.get("da_database")
            else "ViaggiaTreno"
        )
        self.stato.setText(
            f"Treno {numero} | Origine: {origine} | "
            f"Fermate: {len(fermate)} | Dati da: {provenienza}"
        )

        self.aggiorna_tabella(fermate)
        self.aggiorna_grafico_ritardi(fermate)
        self.aggiorna_grafico_orario(fermate, numero)

        self.output_json.setPlainText(
            json.dumps(dati, indent=2, ensure_ascii=False)
        )

        self.tabs.setCurrentIndex(1)

    def aggiorna_tabella(self, fermate):
        self.tabella.setRowCount(len(fermate))

        for riga, fermata in enumerate(fermate):
            valori = [
                str(fermata.get("stazione", "")),
                str(fermata.get("ora_arrivo_prog", "--:--")),
                str(fermata.get("ora_arrivo_eff", "--:--")),
                str(fermata.get("ora_partenza_prog", "--:--")),
                str(fermata.get("ora_partenza_eff", "--:--")),
                str(fermata.get("ritardo", 0)),
                str(fermata.get("progressivo", "")),
            ]

            for colonna, valore in enumerate(valori):
                item = QTableWidgetItem(valore)
                self.tabella.setItem(riga, colonna, item)

    def aggiorna_grafico_ritardi(self, fermate):
        self.grafico_ritardi.clear()

        # Mantiene solo le fermate con un ritardo numerico valido.
        punti = []

        for indice, fermata in enumerate(fermate):
            ritardo = fermata.get("ritardo")

            try:
                if ritardo is None or ritardo == "":
                    continue

                ritardo = float(ritardo)
                punti.append((
                    indice,
                    ritardo,
                    fermata.get("stazione", "Sconosciuta")
                ))
            except (TypeError, ValueError):
                continue

        if not punti:
            self.grafico_ritardi.setTitle("Nessun dato sui ritardi disponibile")
            return

        x = [p[0] for p in punti]
        y = [p[1] for p in punti]
        nomi = [p[2] for p in punti]

        self.grafico_ritardi.setTitle("Ritardo per stazione")
        self.grafico_ritardi.setLabel("left", "Ritardo", units="min")
        self.grafico_ritardi.setLabel("bottom", "Stazione")

        self.grafico_ritardi.plot(
            x,
            y,
            pen=pg.mkPen("b", width=2),
            symbol="o",
            symbolSize=8,
            symbolBrush="r",
        )

        asse_x = self.grafico_ritardi.getAxis("bottom")
        asse_x.setTicks([list(zip(x, nomi))])

        # La linea dello zero aiuta a distinguere ritardi e anticipi.
        self.grafico_ritardi.addLine(
            y=0,
            pen=pg.mkPen("gray", style=Qt.PenStyle.DashLine)
        )

        self.grafico_ritardi.enableAutoRange()

    def aggiorna_grafico_orario(self, fermate, numero_treno):
        """Orario grafico del solo treno cercato."""
        self.grafico_orario.clear()

        if not fermate:
            return

        # Ogni fermata occupa una riga, nell'ordine del percorso.
        posizioni = {id(f): i for i, f in enumerate(fermate)}

        disegna_treno(
            self.grafico_orario,
            fermate,
            lambda f: posizioni.get(id(f)),
            COLORE_TRENO_SINGOLO,
            numero_treno,
            nome_prog="Programmato",
            nome_eff="Effettivo",
        )

        self.grafico_orario.getAxis("left").setTicks([[
            (i, f.get("stazione", "")) for i, f in enumerate(fermate)
        ]])
        self.grafico_orario.setTitle(
            f"Orario grafico del treno {numero_treno}"
        )
        self.grafico_orario.setYRange(
            -0.5, len(fermate) - 0.5, padding=0.02
        )
        self.grafico_orario.invertY(True)
        self.grafico_orario.enableAutoRange(axis="x", enable=True)

    # ---------- Orario grafico di una linea ----------

    def linee_selezionate(self):
        return [
            nome for nome, casella in self.caselle_linee.items()
            if casella.isChecked()
        ]

    def aggiorna_elenco_stazioni(self):
        """Ricostruisce gli elenchi Da/A per le linee selezionate."""
        codice_da = self.combo_da.currentData()
        codice_a = self.combo_a.currentData()

        self.combo_da.clear()
        self.combo_a.clear()
        self.ordine_stazioni_linee = []
        self.successori_stazioni = {}

        linee = self.linee_selezionate()
        if not linee:
            return

        try:
            ordine, successori = ordina_stazioni(linee)
        except ValueError as exc:
            QMessageBox.warning(self, "Linee incompatibili", str(exc))
            return

        self.ordine_stazioni_linee = ordine
        self.successori_stazioni = successori

        for codice, nome in ordine:
            self.combo_da.addItem(nome, codice)
            self.combo_a.addItem(nome, codice)

        # Mantiene la scelta precedente, se ancora disponibile;
        # altrimenti propone l'intero percorso.
        indice_da = self.combo_da.findData(codice_da)
        indice_a = self.combo_a.findData(codice_a)
        self.combo_da.setCurrentIndex(indice_da if indice_da >= 0 else 0)
        self.combo_a.setCurrentIndex(
            indice_a if indice_a >= 0 else len(ordine) - 1
        )

    def stazioni_intervallo(self):
        """Stazioni tra Da e A, nell'ordine di visualizzazione.

        Restituisce None (dopo aver avvisato) se l'intervallo non è
        valido, per esempio se attraversa due rami diversi.
        """
        codici = [codice for codice, _ in self.ordine_stazioni_linee]
        codice_da = self.combo_da.currentData()
        codice_a = self.combo_a.currentData()

        if codice_da is None or codice_a is None:
            return None

        if codice_da == codice_a:
            QMessageBox.warning(
                self, "Intervallo non valido",
                "Scegli due stazioni diverse.",
            )
            return None

        i, j = codici.index(codice_da), codici.index(codice_a)
        intervallo = self.ordine_stazioni_linee[min(i, j):max(i, j) + 1]

        # Ogni stazione deve seguire la precedente lungo una linea:
        # altrimenti l'intervallo mescola rami diversi.
        for (codice1, nome1), (codice2, nome2) in zip(
                intervallo, intervallo[1:]):
            if not raggiungibile(self.successori_stazioni, codice1, codice2):
                QMessageBox.warning(
                    self, "Rami diversi",
                    f"{nome1} e {nome2} si trovano su rami diversi "
                    "delle linee selezionate.\n\n"
                    "Restringi l'intervallo al tratto comune "
                    "(es. Monza - Lecco).",
                )
                return None

        # La stazione 'Da' va in alto.
        if i > j:
            intervallo.reverse()

        return intervallo

    def disegna_linee(self, forza_scaricamento=False):
        """Disegna le linee selezionate sull'intervallo Da-A.

        Usa i treni già in memoria e scarica solo le linee mancanti
        (o tutte quelle selezionate, con forza_scaricamento).
        """
        if self.thread_linea is not None and self.thread_linea.isRunning():
            return

        linee = self.linee_selezionate()
        if not linee:
            QMessageBox.warning(
                self, "Nessuna linea",
                "Seleziona almeno una linea.",
            )
            return

        intervallo = self.stazioni_intervallo()
        if intervallo is None:
            return

        # Cambiato giorno: i treni in memoria sono di ieri.
        if data_oggi() != self.data_treni_linee:
            self.treni_linee.clear()
            self.data_treni_linee = data_oggi()

        da_scaricare = [
            linea for linea in linee
            if forza_scaricamento or linea not in self.treni_linee
        ]
        for linea in da_scaricare:
            self.treni_linee[linea] = {}

        self.linee_visualizzate = linee

        senza_km = [
            nome for codice, nome in intervallo
            if codice not in PROGRESSIVE_KM
        ]
        usa_km = self.casella_km.isChecked() and not senza_km

        if usa_km:
            # Tutte le stazioni con progressiva, anche fuori
            # dall'intervallo: così un treno che attraversa
            # l'intervallo senza fermarsi viene comunque disegnato
            # (la traccia è tagliata dai bordi del grafico).
            self.y_stazioni_linea = dict(PROGRESSIVE_KM)
            y_da = PROGRESSIVE_KM[intervallo[0][0]]
            y_a = PROGRESSIVE_KM[intervallo[-1][0]]
            ticks = [
                (PROGRESSIVE_KM[codice], nome)
                for codice, nome in intervallo
            ]
            # La stazione 'Da' resta in alto.
            inverti = y_da < y_a
            self.nota_asse_linea = "Asse in km."
        else:
            self.y_stazioni_linea = {
                codice: y for y, (codice, _) in enumerate(intervallo)
            }
            y_da, y_a = 0, len(intervallo) - 1
            ticks = [(y, nome) for y, (_, nome) in enumerate(intervallo)]
            inverti = True
            self.nota_asse_linea = "Stazioni equidistanti."
            if self.casella_km.isChecked():
                self.nota_asse_linea += (
                    " Progressive km mancanti per: "
                    + ", ".join(senza_km)
                )

        self.intervallo_y_linea = (min(y_da, y_a), max(y_da, y_a))

        # Grafico vuoto con le stazioni dell'intervallo.
        self.grafico_linea.clear()
        legenda = self.grafico_linea.plotItem.legend
        legenda.clear()

        self.grafico_linea.getAxis("left").setTicks([ticks])
        self.grafico_linea.invertY(inverti)
        margine = 0.5 if not usa_km else 0.03 * abs(y_a - y_da)
        self.grafico_linea.setYRange(
            self.intervallo_y_linea[0] - margine,
            self.intervallo_y_linea[1] + margine,
            padding=0,
        )
        self.grafico_linea.setTitle(
            f"{' + '.join(linee)}  |  "
            f"{intervallo[0][1]} - {intervallo[-1][1]}"
        )

        # Legenda: una voce per linea e tipo di orario.
        for linea in linee:
            colore = LINEE[linea]["colore"]
            legenda.addItem(
                pg.PlotDataItem(pen=pg.mkPen(colore, width=2)),
                f"{linea} programmato",
            )
            legenda.addItem(
                pg.PlotDataItem(
                    pen=pg.mkPen(colore, width=2,
                                 style=Qt.PenStyle.DashLine)
                ),
                f"{linea} effettivo",
            )

        # Treni già in memoria.
        for linea in linee:
            for risultato in self.treni_linee[linea].values():
                self.disegna_treno_linea(risultato)
        self.grafico_linea.enableAutoRange(axis="x", enable=True)

        if not da_scaricare:
            totale = sum(len(self.treni_linee[l]) for l in linee)
            self.stato.setText(
                f"Grafico disegnato con {totale} treni in memoria. "
                f"{self.nota_asse_linea}"
            )
            return

        treni = [
            (linea, numero)
            for linea in da_scaricare
            for numero in LINEE[linea]["treni"]
        ]

        self.treni_falliti = []
        self.treni_da_database = 0
        for controllo in self.controlli_linee:
            controllo.setEnabled(False)

        self.stato.setText(
            f"{', '.join(da_scaricare)}: scaricamento di "
            f"{len(treni)} treni..."
        )

        self.thread_linea = RicercaLinea(treni)
        self.thread_linea.treno_pronto.connect(self.aggiungi_treno_linea)
        self.thread_linea.treno_fallito.connect(self.treno_linea_fallito)
        self.thread_linea.progresso.connect(self.progresso_linea)
        self.thread_linea.finished.connect(self.linea_terminata)
        self.thread_linea.start()

    def disegna_treno_linea(self, risultato):
        """Disegna un treno sull'intervallo corrente (se lo tocca)."""
        linea = risultato["linea"]
        disegna_treno(
            self.grafico_linea,
            risultato["fermate"],
            lambda f: self.y_stazioni_linea.get(f.get("id")),
            LINEE[linea]["colore"],
            risultato["numero"],
            intervallo_y=self.intervallo_y_linea,
        )

    def aggiungi_treno_linea(self, risultato):
        linea = risultato["linea"]
        self.treni_linee.setdefault(linea, {})[risultato["numero"]] = risultato

        if risultato.get("da_database"):
            self.treni_da_database += 1

        if linea in self.linee_visualizzate:
            self.disegna_treno_linea(risultato)
            self.grafico_linea.enableAutoRange(axis="x", enable=True)

    def treno_linea_fallito(self, numero, messaggio):
        self.treni_falliti.append(numero)
        print(f"Treno {numero} non disponibile: {messaggio}")

    def progresso_linea(self, fatti, totale):
        self.stato.setText(f"Scaricamento: {fatti}/{totale} treni")

    def linea_terminata(self):
        for controllo in self.controlli_linee:
            controllo.setEnabled(True)

        testo = (
            "Grafico completato "
            f"({self.treni_da_database} treni dal database locale). "
            f"{self.nota_asse_linea}"
        )
        if self.treni_falliti:
            testo += (
                " Treni non disponibili: "
                + ", ".join(self.treni_falliti)
            )
        self.stato.setText(testo)

    def closeEvent(self, event):
        # Interrompe lo scaricamento della linea prima di chiudere.
        if self.thread_linea is not None and self.thread_linea.isRunning():
            self.thread_linea.requestInterruption()
            self.thread_linea.wait()
        super().closeEvent(event)

    def mostra_errore(self, messaggio):
        self.stato.setText("Errore durante la ricerca.")
        self.output_json.setPlainText(messaggio)

        QMessageBox.warning(
            self,
            "Errore ViaggiaTreno",
            messaggio,
        )


if __name__ == "__main__":
    app = QApplication(sys.argv)

    pg.setConfigOptions(antialias=True)

    finestra = Finestra()
    finestra.show()

    sys.exit(app.exec())
