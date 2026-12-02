# Anritsu MS2036C – Fernsteuerung mit Python

Fernsteuerung und Dateizugriff für den Anritsu MS2036C (VNA Master + Spectrum Analyzer) über USB mit PyVISA/SCPI.
Getestet am Gerät mit Firmware 4.70 (MS2036C/19).

- **`m2036c.py`**: Bibliothek und Kommandozeile (Modus wechseln, VNA- und Spektrum-Kurven lesen, Einstellungen setzen, Trace A/B/C, Bildschirmfoto, Dateien auflisten/herunterladen/löschen, automatisches Lesen mit Excel-Export).
- **`m2036c_gui.py`**: Qt6-Oberfläche mit Gerätebegriffen (Center Freq, RBW, Max Hold→B …), Mehrfachspuren, Referenzspuren, 4 Markern, Auto Read und Excel-/CSV-Export.
- **`test_*_live.py`**: automatische Tests am echten Gerät (stellen geänderte Einstellungen wieder her).

![Oberfläche](docs/spectrum_trace_abc.png)

## Schnellstart (Windows)

```
pip install -r requirements.txt
python m2036c.py list
```

**Wichtig:** Die VISA-Adresse enthält die Seriennummer des Geräts. Die von `list` angezeigte Adresse in `m2036c.py` bei `DEFAULT_ADDRESS` eintragen (dort steht ein Platzhalter) oder jedes Mal `--addr "USB0::…"` angeben. Die Oberfläche sucht das Gerät beim ersten Start selbst und merkt sich die Adresse in `m2036c_gui.ini` (nicht im Repository).

```
python m2036c.py idn
python m2036c_gui.py
```

Dazu wird ein VISA-Treiber gebraucht (z. B. NI-VISA). Die ausführliche Anleitung mit allen Befehlen und dem Teststand steht in [ANLEITUNG.md](ANLEITUNG.md).

## Beispiele

```
python m2036c.py mode MWVNA
python m2036c.py vna --start 1e6 --stop 3e9 --points 201 --param S11 --xlsx s11.xlsx
python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spektrum.csv
python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --sweep --xlsx verlauf.xlsx
python m2036c.py screenshot bild.jpg
```
