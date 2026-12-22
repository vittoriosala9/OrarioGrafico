
import sys
import json
import os
import requests
import numpy as np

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

# Archivio locale dei treni arrivati: database/AAAA-MM-GG/<numero>.json
CARTELLA_DATABASE = Path(__file__).resolve().parent / "database"


def cartella_oggi():
    """Cartella del database per la data odierna (ora italiana)."""
    oggi = datetime.now(ROME_TZ).strftime("%Y-%m-%d")
    cartella = CARTELLA_DATABASE / oggi
    cartella.mkdir(parents=True, exist_ok=True)
    return cartella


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
    """Restituisce i dati salvati oggi per il treno, oppure None."""
    percorso = cartella_oggi() / f"{numero}.json"

    if not percorso.exists():
        return None

    try:
        with open(percorso, encoding="utf-8") as file:
            contenuto = json.load(file)
        return contenuto["identificativo"], contenuto["dati"]
    except (OSError, ValueError, KeyError) as exc:
        # File illeggibile: si ripiega sulla richiesta online.
        print(f"Database: impossibile leggere {percorso}: {exc}")
        return None


def salva_in_database(numero, identificativo, dati):
    """Salva la risposta di un treno arrivato a destinazione."""
    percorso = cartella_oggi() / f"{numero}.json"
    temporaneo = percorso.with_suffix(".tmp")

    # Scrittura su file temporaneo e poi rinomina, così un file
    # interrotto a metà non viene mai letto come valido.
    with open(temporaneo, "w", encoding="utf-8") as file:
        json.dump(
            {"identificativo": identificativo, "dati": dati},
            file,
            indent=2,
            ensure_ascii=False,
        )
    os.replace(temporaneo, percorso)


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
        "treni": list(range(10254, 10281)),
        "stazioni": [
            ("S01511", "CARNATE USMATE"),
            ("S01501", "LESMO"),
            ("S01500", "MACHERIO SOVICO"),
            ("S01318", "SEREGNO"),
        ],
    },
}

# Colori per direzione: numeri pari e dispari viaggiano
# normalmente in direzioni opposte.
COLORE_PARI = "#2878B5"
COLORE_DISPARI = "#D9534F"

# Spazio (pixel) riservato ai nomi delle stazioni sull'asse Y.
LARGHEZZA_ASSE_STAZIONI = 150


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
        except OSError as exc:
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
    """Scarica in sequenza tutti i treni di una linea.

    Ogni treno viene emesso appena disponibile, così il grafico
    si costruisce progressivamente. Un treno non trovato non
    interrompe la ricerca degli altri.
    """

    treno_pronto = pyqtSignal(dict)
    treno_fallito = pyqtSignal(str, str)
    progresso = pyqtSignal(int, int)

    def __init__(self, numeri):
        super().__init__()
        self.numeri = [str(n) for n in numeri]

    def run(self):
        session = requests.Session()
        totale = len(self.numeri)

        for indice, numero in enumerate(self.numeri, start=1):
            if self.isInterruptionRequested():
                break

            try:
                self.treno_pronto.emit(scarica_treno(session, numero))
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
                  numero, nome_prog=None, nome_eff=None):
    """Disegna la traccia di un treno su un orario grafico.

    posizione_y: funzione che, data una fermata, restituisce la
    coordinata Y della stazione (o None per ignorarla).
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
    inizio = punti_prog[0] if punti_prog else (
        punti_eff[0] if punti_eff else None
    )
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

        cartella_oggi()

        self.thread = None
        self.thread_linea = None
        self.fermate_correnti = []

        # Stato del grafico della linea in costruzione.
        self.linea_corrente = None
        self.y_stazioni_linea = {}
        self.direzioni_in_legenda = set()
        self.treni_falliti = []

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

        # Scheda 5: orario grafico di una linea (più treni)
        pagina_linea = QWidget()
        layout_linea = QVBoxLayout(pagina_linea)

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
            "Scegli una linea con il pulsante in alto a destra"
        )
        self.grafico_linea.addLegend(brush=pg.mkBrush(255, 255, 255, 220))
        self.grafico_linea.invertY(True)
        self.grafico_linea.getAxis("left").setWidth(LARGHEZZA_ASSE_STAZIONI)

        layout_linea.addWidget(self.grafico_linea)
        self.indice_tab_linea = self.tabs.addTab(
            pagina_linea, "Orario linea"
        )

        # Pulsanti delle linee, a fianco delle schede.
        pulsanti_linee = QWidget()
        layout_pulsanti = QHBoxLayout(pulsanti_linee)
        layout_pulsanti.setContentsMargins(0, 0, 0, 0)

        self.pulsanti_linea = []
        for nome_linea in LINEE:
            pulsante = QPushButton(nome_linea)
            pulsante.clicked.connect(
                lambda _, nome=nome_linea: self.carica_linea(nome)
            )
            layout_pulsanti.addWidget(pulsante)
            self.pulsanti_linea.append(pulsante)

        self.tabs.setCornerWidget(
            pulsanti_linee, Qt.Corner.TopRightCorner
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
            COLORE_PARI,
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

    def carica_linea(self, nome_linea):
        """Scarica tutti i treni della linea e ne costruisce il grafico."""
        if self.thread_linea is not None and self.thread_linea.isRunning():
            return

        linea = LINEE[nome_linea]

        self.linea_corrente = nome_linea
        self.y_stazioni_linea = {
            codice: i for i, (codice, _) in enumerate(linea["stazioni"])
        }
        self.direzioni_in_legenda = set()
        self.treni_falliti = []
        self.treni_da_database = 0

        # Prepara un grafico vuoto con le stazioni della linea.
        self.grafico_linea.clear()
        self.grafico_linea.getAxis("left").setTicks([[
            (i, nome) for i, (_, nome) in enumerate(linea["stazioni"])
        ]])
        self.grafico_linea.setYRange(
            -0.5, len(linea["stazioni"]) - 0.5, padding=0.02
        )
        self.grafico_linea.setTitle(f"Orario grafico {nome_linea}")
        self.tabs.setCurrentIndex(self.indice_tab_linea)

        for pulsante in self.pulsanti_linea:
            pulsante.setEnabled(False)

        numeri = linea["treni"]
        self.stato.setText(
            f"{nome_linea}: scaricamento di {len(numeri)} treni..."
        )

        self.thread_linea = RicercaLinea(numeri)
        self.thread_linea.treno_pronto.connect(self.aggiungi_treno_linea)
        self.thread_linea.treno_fallito.connect(self.treno_linea_fallito)
        self.thread_linea.progresso.connect(self.progresso_linea)
        self.thread_linea.finished.connect(self.linea_terminata)
        self.thread_linea.start()

    def aggiungi_treno_linea(self, risultato):
        numero = risultato["numero"]
        if risultato.get("da_database"):
            self.treni_da_database += 1
        pari = int(numero) % 2 == 0
        colore = COLORE_PARI if pari else COLORE_DISPARI

        # In legenda una sola voce per direzione e tipo di orario.
        direzione = "pari" if pari else "dispari"
        nome_prog = nome_eff = None
        if direzione not in self.direzioni_in_legenda:
            self.direzioni_in_legenda.add(direzione)
            nome_prog = f"Treni {direzione} programmato"
            nome_eff = f"Treni {direzione} effettivo"

        disegna_treno(
            self.grafico_linea,
            risultato["fermate"],
            lambda f: self.y_stazioni_linea.get(f.get("id")),
            colore,
            numero,
            nome_prog=nome_prog,
            nome_eff=nome_eff,
        )
        self.grafico_linea.enableAutoRange(axis="x", enable=True)

    def treno_linea_fallito(self, numero, messaggio):
        self.treni_falliti.append(numero)
        print(f"Treno {numero} non disponibile: {messaggio}")

    def progresso_linea(self, fatti, totale):
        self.stato.setText(
            f"{self.linea_corrente}: {fatti}/{totale} treni scaricati"
        )

    def linea_terminata(self):
        for pulsante in self.pulsanti_linea:
            pulsante.setEnabled(True)

        testo = (
            f"{self.linea_corrente}: grafico completato "
            f"({self.treni_da_database} treni dal database locale)."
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
