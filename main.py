import sys
import requests
import numpy as np
import pyqtgraph as pg

from zoneinfo import ZoneInfo
from datetime import datetime
from urllib.parse import quote

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QLineEdit, QTextEdit, QMessageBox
)

BASE_URL = (
    "https://www.viaggiatreno.it/"
    "infomobilita/resteasy/viaggiatreno"
)


# Thread per interrogare ViaggiaTreno senza bloccare la GUI
class RicercaTreno(QThread):
    risultato = pyqtSignal(str)
    errore = pyqtSignal(str)

    def __init__(self, numero):
        super().__init__()
        self.numero = numero

    def run(self):
        try:
            url = f"{BASE_URL}/cercaNumeroTreno/{self.numero}"

            r = requests.get(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Accept": "application/json, text/plain, */*",
                    "Referer": "https://www.viaggiatreno.it/",
                },
                timeout=15,
            )
            print("HTTP:", r.status_code)
            print("URL:", r.url)
            print("Content-Type:", r.headers.get("Content-Type"))
            print("Risposta:", r.text[:2000])

            r.raise_for_status()
            print("JSON:", r.json())

            righe = [
                r.strip()
                for r in r.text.splitlines()
                if r.strip()
            ]

            if not righe:
                self.errore.emit(
                    "Nessun treno trovato. Verifica il numero."
                )
                return

            # Se esistono più corse con lo stesso numero,
            # visualizza tutte le corse restituite dal servizio.
            risultati = []

            for riga in righe:
                parti = riga.split("|", 1)
                descrizione = parti[0]

                if len(parti) == 2:
                    identificativo = parti[1].split("-")

                    if len(identificativo) >= 3:
                        codice_stazione = identificativo[1]
                        timestamp = identificativo[2]

                        risultati.append(
                            self.leggi_dettaglio(
                                descrizione,
                                codice_stazione,
                                timestamp
                            )
                        )
                        continue

                risultati.append(descrizione)

            self.risultato.emit("\n\n".join(risultati))

        except Exception as e:
            self.errore.emit(f"Errore nella richiesta: {e}")

    def leggi_dettaglio(self, descrizione, stazione, timestamp):
        url = (
            f"{BASE_URL}/andamentoTreno/"
            f"{quote(stazione, safe='')}/"
            f"{quote(self.numero, safe='')}/"
            f"{quote(timestamp, safe='')}"
        )

        response = requests.get(url, timeout=15)
        response.raise_for_status()
        dati = response.json()

        # I nomi dei campi dipendono dalla risposta API.
        # Mostriamo i campi principali se disponibili.
        campi = [
            ("origine", "Origine"),
            ("destinazione", "Destinazione"),
            ("oraPartenza", "Partenza prevista"),
            ("oraArrivo", "Arrivo previsto"),
            ("ritardo", "Ritardo"),
            ("stazioneUltimoRilevamento", "Ultimo rilevamento"),
            ("provvedimento", "Provvedimento"),
        ]

        testo = [descrizione]

        for chiave, etichetta in campi:
            valore = dati.get(chiave)
            if valore is not None:
                testo.append(f"{etichetta}: {valore}")

        # In alcune risposte gli orari sono dentro le fermate.
        fermate = dati.get("fermate", [])

        if isinstance(fermate, list) and fermate:
            testo.append("\nFermate:")

            for fermata in fermate:
                if not isinstance(fermata, dict):
                    continue

                nome = (
                    fermata.get("stazione")
                    or fermata.get("nomeStazione")
                    or fermata.get("id")
                    or "Stazione"
                )

                orario = (
                    fermata.get("arrivoReale")
                    or fermata.get("arrivo_teorico")
                    or fermata.get("partenzaReale")
                    or fermata.get("partenza_teorica")
                    or fermata.get("ora")
                    or ""
                )

                testo.append(f"  {nome}: {orario}")

        return "\n".join(testo)


class Finestra(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Grafico PyQtGraph e ViaggiaTreno")
        self.resize(1100, 650)

        centrale = QWidget()
        self.setCentralWidget(centrale)

        layout_principale = QHBoxLayout(centrale)

        # -------- Grafico --------
        pannello_grafico = QVBoxLayout()

        self.grafico = pg.PlotWidget()
        self.grafico.setBackground("w")
        self.grafico.showGrid(x=True, y=True, alpha=0.3)
        self.grafico.setLabel("bottom", "X")
        self.grafico.setLabel("left", "Y")
        self.grafico.setTitle("Grafico delle serie X e Y")

        pannello_grafico.addWidget(self.grafico)

        self.pulsante_grafico = QPushButton("Aggiorna grafico")
        self.pulsante_grafico.clicked.connect(self.aggiorna_grafico)
        pannello_grafico.addWidget(self.pulsante_grafico)

        layout_principale.addLayout(pannello_grafico, 3)

        # -------- Ricerca treno --------
        pannello_treno = QVBoxLayout()

        pannello_treno.addWidget(QLabel("Numero del treno:"))

        self.input_treno = QLineEdit()
        self.input_treno.setPlaceholderText("Es. 2031")
        pannello_treno.addWidget(self.input_treno)

        self.pulsante_treno = QPushButton("Cerca treno")
        self.pulsante_treno.clicked.connect(self.cerca_treno)
        pannello_treno.addWidget(self.pulsante_treno)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        pannello_treno.addWidget(self.output)

        layout_principale.addLayout(pannello_treno, 2)

        self.aggiorna_grafico()

    def aggiorna_grafico(self):
        # Esempio di dati: sostituiscili con i tuoi.
        x = np.linspace(0, 10, 200)
        y = np.sin(x)

        self.grafico.clear()
        self.grafico.plot(
            x, y,
            pen=pg.mkPen("b", width=2),
            name="Serie Y"
        )
        self.grafico.plot(
            x, np.cos(x),
            pen=pg.mkPen("r", width=2),
            name="Coseno"
        )

    def cerca_treno(self):
        numero = self.input_treno.text().strip()

        if not numero.isdigit():
            QMessageBox.warning(
                self, "Attenzione",
                "Inserisci un numero di treno valido."
            )
            return

        self.pulsante_treno.setEnabled(False)
        self.output.setPlainText("Ricerca in corso...")

        self.thread = RicercaTreno(numero)
        self.thread.risultato.connect(self.mostra_risultato)
        self.thread.errore.connect(self.mostra_errore)
        self.thread.finished.connect(
            lambda: self.pulsante_treno.setEnabled(True)
        )
        self.thread.start()

    def mostra_risultato(self, testo):
        self.output.setPlainText(testo)
        fermate = estrai_fermate(dati)
        aggiorna_grafico_ritardi(self.grafico, fermate)

    def mostra_errore(self, testo):
        self.output.setPlainText(testo)

def format_timestamp(timestamp):
    """Converte un timestamp Unix in orario italiano."""
    if timestamp is None:
        return "--:--"

    return datetime.fromtimestamp(
        timestamp / 1000,
        tz=ZoneInfo("Europe/Rome")
    ).strftime("%H:%M")


def estrai_fermate(dati):
    fermate = []

    for fermata in dati.get("fermate", []):
        programmata = (
            fermata.get("arrivo_teorico")
            or fermata.get("partenza_teorica")
            or fermata.get("programmata")
        )

        effettiva = (
            fermata.get("arrivoReale")
            or fermata.get("partenzaReale")
            or fermata.get("effettiva")
        )

        fermate.append({
            "stazione": fermata.get("stazione", ""),
            "programmata": format_timestamp(programmata),
            "effettiva": format_timestamp(effettiva),
            "ritardo": fermata.get("ritardo", 0),
            "progressivo": fermata.get("progressivo", 0),
        })

    return fermate

def aggiorna_grafico_ritardi(grafico, fermate):
    grafico.clear()

    x = list(range(len(fermate)))
    y = [f["ritardo"] for f in fermate]
    nomi = [f["stazione"] for f in fermate]

    grafico.showGrid(x=True, y=True, alpha=0.3)
    grafico.setLabel("bottom", "Stazione")
    grafico.setLabel("left", "Ritardo", units="min")
    grafico.setTitle("Ritardo del treno lungo il percorso")

    grafico.plot(
        x,
        y,
        pen=pg.mkPen("b", width=2),
        symbol="o",
        symbolSize=8,
        symbolBrush="r",
    )

    asse_x = grafico.getAxis("bottom")
    asse_x.setTicks([list(zip(x, nomi))])

if __name__ == "__main__":
    app = QApplication(sys.argv)
    finestra = Finestra()
    finestra.show()
    sys.exit(app.exec())