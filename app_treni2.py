
import sys
import requests
import numpy as np

from datetime import datetime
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

class RicercaTreno(QThread):
    risultato = pyqtSignal(dict)
    errore = pyqtSignal(str)

    def __init__(self, numero):
        super().__init__()
        self.numero = numero

    def run(self):
        try:
            session = requests.Session()

            # 1. Identifica la corsa.
            url_ricerca = (
                f"{BASE_URL}/cercaNumeroTreno/{self.numero}"
            )

            response = session.get(
                url_ricerca,
                headers=HEADERS,
                timeout=15,
            )
            response.raise_for_status()

            identificativo = response.json()

            codice_stazione = identificativo.get("codLocOrig")
            timestamp = identificativo.get("millisDataPartenza")

            if not codice_stazione or not timestamp:
                raise ValueError(
                    "La risposta non contiene la stazione "
                    "di origine o il timestamp della corsa."
                )

            # 2. Recupera lo stato e le fermate.
            url_andamento = (
                f"{BASE_URL}/andamentoTreno/"
                f"{codice_stazione}/"
                f"{self.numero}/"
                f"{timestamp}"
            )

            response = session.get(
                url_andamento,
                headers=HEADERS,
                timeout=15,
            )
            response.raise_for_status()

            dati = response.json()
            fermate = estrai_fermate(dati)
            fermate2 = estrai_fermate2(dati)

            if not fermate:
                raise ValueError(
                    "La risposta non contiene fermate."
                )

            self.risultato.emit({
                "identificativo": identificativo,
                "dati": dati,
                "fermate": fermate2,
            })

        except Exception as exc:
            self.errore.emit(str(exc))

class OraAxis(pg.AxisItem):
    """Asse X con timestamp Unix visualizzati come HH:MM."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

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

        self.thread = None
        self.fermate_correnti = []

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

        # Mappa: nome normalizzato della stazione -> coordinata Y
        self.stazioni_grafico = {}

        # Elenco delle stazioni nell'ordine in cui vengono scoperte
        self.ordine_stazioni = []

        # Treni già aggiunti al grafico
        self.treni_grafico = set()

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
        self.grafico_orario.addLegend()

        layout_orario.addWidget(self.grafico_orario)
        self.tabs.addTab(pagina_orario, "Grafico orario")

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

        self.stato.setText(
            f"Treno {numero} | Origine: {origine} | "
            f"Fermate: {len(fermate)}"
        )

        self.aggiorna_tabella(fermate)
        self.aggiorna_grafico_ritardi(fermate)
        self.aggiorna_grafico_orario(fermate,numero)

        import json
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

    def aggiorna_grafico_orario(self, fermate, numero_treno=None):
        if not fermate:
            return

        # Se il numero non viene passato, proviamo a ricavarlo
        # dalla finestra o usiamo un identificatore progressivo.
        if numero_treno is None:
            numero_treno = getattr(self, "numero_treno_corrente", None)

        if numero_treno is None:
            numero_treno = f"treno_{len(self.treni_grafico) + 1}"

        numero_treno = str(numero_treno)

        # Evita di disegnare due volte lo stesso treno.
        if numero_treno in self.treni_grafico:
            return

        def chiave_stazione(nome):
            return " ".join(str(nome or "").strip().casefold().split())

        def converti_timestamp(valore):
            if valore is None or valore == "":
                return None
            try:
                return float(valore) / 1000.0
            except (TypeError, ValueError):
                return None

        # Prima fase: impariamo le stazioni nuove.
        for f in fermate:
            nome = f.get("stazione", "").strip()
            chiave = chiave_stazione(nome)

            if not chiave:
                continue

            if chiave not in self.stazioni_grafico:
                self.stazioni_grafico[chiave] = len(self.ordine_stazioni)
                self.ordine_stazioni.append(nome)

        # Seconda fase: raccogliamo i punti del treno corrente.
        punti_prog = []
        punti_eff = []

        for f in fermate:
            chiave = chiave_stazione(f.get("stazione", ""))

            if chiave not in self.stazioni_grafico:
                continue

            y = self.stazioni_grafico[chiave]

            for chiavi, punti in (
                    (("arrivo_prog", "partenza_prog"), punti_prog),
                    (("arrivo_eff", "partenza_eff"), punti_eff),
            ):
                orari = []

                for campo in chiavi:
                    timestamp = converti_timestamp(f.get(campo))
                    if timestamp is not None:
                        orari.append(timestamp)

                # Unisce arrivo e partenza, in ordine temporale.
                for timestamp in sorted(set(orari)):
                    punti.append((timestamp, y))

        # Ordina i punti secondo l'ordine temporale del treno.
        # Le coordinate Y restano quelle delle stazioni già apprese.
        # punti_prog.sort(key=lambda p: p[0])
        # punti_eff.sort(key=lambda p: p[0])

        # Assegna un colore al treno, così ogni ricerca è distinguibile.
        palette = [
            "#2878B5", "#D9534F", "#2E8B57",
            "#8A56AC", "#D18B20", "#008C95",
            "#CC6699", "#666666"
        ]
        colore = palette[len(self.treni_grafico) % len(palette)]

        # Disegna una linea continua per il programmato.
        if punti_prog:
            xp, yp = zip(*punti_prog)
            self.grafico_orario.plot(
                xp, yp,
                pen=pg.mkPen(colore, width=2),
                symbol="o",
                symbolSize=5,
                symbolBrush=colore,
                name=f"{numero_treno} programmato",
                connect="all",
            )

        # Disegna una linea tratteggiata per l'effettivo.
        if punti_eff:
            xe, ye = zip(*punti_eff)
            self.grafico_orario.plot(
                xe, ye,
                pen=pg.mkPen(colore, width=2, style=Qt.PenStyle.DashLine),
                symbol="t",
                symbolSize=6,
                symbolBrush=colore,
                name=f"{numero_treno} effettivo",
                connect="all",
            )

        self.treni_grafico.add(numero_treno)

        # Aggiorna tutte le etichette, mantenendo le vecchie linee.
        asse_y = self.grafico_orario.getAxis("left")
        ticks = [
            (i, nome)
            for i, nome in enumerate(self.ordine_stazioni)
        ]
        asse_y.setTicks([ticks])

        self.grafico_orario.setLabel("bottom", "Orario")
        self.grafico_orario.setLabel("left", "Stazione")
        self.grafico_orario.setTitle("Confronto degli orari dei treni")

        # L'asse Y deve comprendere anche le nuove stazioni.
        self.grafico_orario.setYRange(
            -0.5,
            max(0.5, len(self.ordine_stazioni) - 0.5),
            padding=0.02,
        )
        self.grafico_orario.invertY(True)

        # Mantiene la vista temporale su tutti i treni.
        self.grafico_orario.enableAutoRange(axis="x", enable=True)

    def aggiorna_grafico_orario_old(self, fermate):
        # self.grafico_orario.clear()

        print("aggiorna grafico orario")
        if not fermate:
            return

        # In PyQtGraph i timestamp sono espressi in secondi.
        # L'API ViaggiaTreno li fornisce in millisecondi.
        y = list(range(len(fermate)))
        nomi = [f["stazione"] for f in fermate]

        print(nomi)
        pen_prog = pg.mkPen("#2878B5", width=3)
        pen_eff = pg.mkPen("#D9534F", width=3)

        simbolo_prog = pg.mkPen("#2878B5", width=2)
        simbolo_eff = pg.mkPen("#D9534F", width=2)

        # Ogni fermata viene disegnata sulla propria riga.
        for i, f in enumerate(fermate):
            arr_p = f.get("arrivo_prog")
            par_p = f.get("partenza_prog")
            arr_e = f.get("arrivo_eff")
            par_e = f.get("partenza_eff")
            print(arr_p, par_p, arr_e, par_e)
            # Orari programmati: segmento orizzontale arrivo-partenza.
            if arr_p is not None and par_p is not None:
                x1, x2 = arr_p / 1000, par_p / 1000

                self.grafico_orario.plot(
                    [x1, x2], [i, i],
                    pen=pen_prog,
                    name="Programmato" if i == 0 else None,
                )

                self.grafico_orario.plot(
                    [x1, x2], [i, i],
                    pen=None,
                    symbol="o",
                    symbolSize=6,
                    symbolPen=simbolo_prog,
                    symbolBrush="w",
                )

            else:
                # Se è disponibile un solo orario programmato,
                # visualizza almeno quel punto.
                timestamp = arr_p if arr_p is not None else par_p

                if timestamp is not None:
                    self.grafico_orario.plot(
                        [timestamp / 1000], [i],
                        pen=None,
                        symbol="o",
                        symbolSize=7,
                        symbolPen=simbolo_prog,
                        symbolBrush="w",
                        name="Programmato" if i == 0 else None,
                    )

            # Orari effettivi: segmento distinto.
            if arr_e is not None and par_e is not None:
                x1, x2 = arr_e / 1000, par_e / 1000

                self.grafico_orario.plot(
                    [x1, x2], [i, i],
                    pen=pen_eff,
                    name="Effettivo" if i == 0 else None,
                )

                self.grafico_orario.plot(
                    [x1, x2], [i, i],
                    pen=None,
                    symbol="o",
                    symbolSize=6,
                    symbolPen=simbolo_eff,
                    symbolBrush="w",
                )

            else:
                timestamp = arr_e if arr_e is not None else par_e

                if timestamp is not None:
                    self.grafico_orario.plot(
                        [timestamp / 1000], [i],
                        pen=None,
                        symbol="o",
                        symbolSize=7,
                        symbolPen=simbolo_eff,
                        symbolBrush="w",
                        name="Effettivo" if i == 0 else None,
                    )

        # Le stazioni vengono mostrate dall'alto verso il basso
        # nell'ordine del percorso.
        asse_y = self.grafico_orario.getAxis("left")
        asse_y.setTicks([list(zip(y, nomi))])

        self.grafico_orario.setLabel("bottom", "Orario")
        self.grafico_orario.setLabel("left", "Stazione")
        self.grafico_orario.setTitle("Orari programmati ed effettivi")

        self.grafico_orario.setYRange(
            -0.5, len(fermate) - 0.5,
            padding=0.02,
        )

        # Inverte l'asse verticale per mettere la prima stazione in alto.
        self.grafico_orario.invertY(True)

        # L'asse X viene adattato agli orari presenti.
        self.grafico_orario.enableAutoRange(axis="x", enable=True)

    def mostra_errore(self, messaggio):
        self.stato.setText("Errore durante la ricerca.")
        self.output_json.setPlainText(messaggio)

        QMessageBox.warning(
            self,
            "Errore ViaggiaTreno",
            messaggio,
        )


    def chiave_stazione(f):
        # L'ID della stazione è preferibile al nome.
        return str(f.get("id") or f.get("stazione", "")).strip().casefold()


    # Impara le stazioni nuove, mantenendo quelle già presenti.
    for f in fermate:
        chiave = chiave_stazione(f)

        if not chiave:
            continue

        if chiave not in self.stazioni_grafico:
            self.stazioni_grafico[chiave] = len(self.ordine_stazioni)
            self.ordine_stazioni.append(f.get("stazione", chiave))


    def timestamp(valore):
        try:
            return float(valore) / 1000.0 if valore not in (None, "") else None
        except (TypeError, ValueError):
            return None


    punti_prog = []
    punti_eff = []

    # IMPORTANTISSIMO: percorriamo le fermate nell'ordine ricevuto dall'API.
    for f in fermate:
        chiave = chiave_stazione(f)

        if chiave not in self.stazioni_grafico:
            continue

        y = self.stazioni_grafico[chiave]

        for campo, punti in (
            ("arrivo_prog", punti_prog),
            ("partenza_prog", punti_prog),
            ("arrivo_eff", punti_eff),
            ("partenza_eff", punti_eff),
        ):
            t = timestamp(f.get(campo))

            if t is not None:
                if campo.endswith("_prog"):
                    punti_prog.append((t, y))
                else:
                    punti_eff.append((t, y))
if __name__ == "__main__":
    app = QApplication(sys.argv)

    pg.setConfigOptions(antialias=True)

    finestra = Finestra()
    finestra.show()

    sys.exit(app.exec())
