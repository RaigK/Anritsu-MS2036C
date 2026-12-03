# Anritsu M2036C – Fernsteuerung mit Python (Kurzanleitung)

Programm: `m2036c.py` (Version 0.3, am Gerät getestet) und Oberfläche `m2036c_gui.py`
VISA-Adresse: `USB0::0x0B5B::0xFFF9::SERIALNUMBER::0::INSTR`

> **Anpassen:** Die Adresse enthält die Seriennummer des Geräts. Mit `python m2036c.py list` die eigene Adresse anzeigen und in `m2036c.py` bei `DEFAULT_ADDRESS` eintragen, oder bei jedem Aufruf `--addr "USB0::…"` angeben. In der Oberfläche findet „Search“ das Gerät.

## 1. Installation (Windows)

1. **Python 3.9 oder neuer** von python.org installieren („Add Python to PATH“ anhaken).
2. **VISA-Treiber** installieren, einer davon reicht:
   - NI-VISA (ni.com, kostenlos, „NI-VISA Runtime“ genügt) **oder**
   - Keysight IO Libraries Suite.
   Ist ein VISA schon installiert (z. B. weil die Adresse oben schon angezeigt wird), entfällt dieser Schritt.
3. PyVISA installieren (Eingabeaufforderung):
   ```
   pip install pyvisa
   ```
   Ohne NI/Keysight geht auch `pip install pyvisa-py pyusb libusb-package`, dann bei jedem Aufruf `--backend @py` angeben. Unter Windows ist NI-VISA aber der zuverlässigere Weg.
4. Gerät per USB anschließen, einschalten, dann testen:
   ```
   python m2036c.py list
   python m2036c.py idn
   ```
   `idn` sollte etwa `Anritsu,MS2036C/19,<Seriennummer>,4.70` liefern.

## 2. Befehle

| Aufgabe | Befehl |
|---|---|
| Betriebsarten anzeigen | `python m2036c.py modes` |
| Betriebsart abfragen / wechseln | `python m2036c.py mode` bzw. `mode MWVNA` (VNA), `mode SPA` |
| Befehle testen (ändert nichts) | `python m2036c.py probe` |
| VNA-Messung als CSV | `python m2036c.py vna --start 1e6 --stop 6e9 --points 401 --param S11 --csv s11.csv` |
| VNA komplex (Re/Im) | `python m2036c.py vna --raw --csv s11_komplex.csv` |
| Spektrum als CSV | `python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spektrum.csv` |
| Bildschirmfoto | `python m2036c.py screenshot bild.jpg` |
| Dateien intern auflisten | `python m2036c.py ls` (Unterordner: `ls "Internal/usr"`) |
| Dateien auf USB-Stick | `python m2036c.py ls --usb` |
| Datei herunterladen | `python m2036c.py get "messung.spa" C:\Daten\messung.spa` |
| Datei hochladen | `python m2036c.py put setup.stp` (experimentell, s. u.) |
| Datei löschen | `python m2036c.py rm "messung.spa"` (fragt nach) |
| Messung/Setup am Gerät speichern | `python m2036c.py save trace test1` / `save setup meinsetup` |
| Setup laden | `python m2036c.py load setup meinsetup.stp` |
| Alles intern → USB kopieren | `python m2036c.py copyall USB` |
| Spuren automatisch wiederholt lesen → Excel | `python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --sweep --xlsx verlauf.xlsx` |
| Einzelmessung als Excel | `python m2036c.py spa --xlsx spektrum.xlsx` bzw. `vna --xlsx s11.xlsx` |
| Beliebiger SCPI-Befehl | `python m2036c.py scpi ":SENSe:FREQuency:STARt?"` |
| Interaktive Konsole | `python m2036c.py shell` |

Mit `-v` wird der gesamte SCPI-Verkehr angezeigt, z. B. `python m2036c.py -v idn`. Das hilft bei der Fehlersuche.

Frequenzen werden in Hz angegeben (`1e6` = 1 MHz). CSV-Dateien nutzen `;` als Trennzeichen und öffnen sich so direkt in deutschem Excel.

## 3. Als Bibliothek in eigenen Skripten

```python
from m2036c import M2036C, write_csv

with M2036C() as vna:
    print(vna.idn())
    vna.set_mode("MWVNA")
    vna.vna_setup(start=1e6, stop=3e9, points=201, param="S11")
    vna.single_sweep()
    f, y = vna.vna_read()
    write_csv("s11.csv", f, y)
    vna.screenshot("s11.jpg")
```

## 4. Getestet am Gerät (02.12.2026, MS2036C, Firmware 4.70)

| Funktion | Status |
|---|---|
| `idn`, `modes`, `mode` (abfragen) | funktioniert |
| `ls` (Dateiliste intern) | funktioniert |
| `get` (Datei herunterladen, `:MMEMory:DATA?`) | funktioniert |
| `spa` (Spektrum lesen, `:TRACe:DATA? 1`) | funktioniert |
| `vna` (VNA-Kurve lesen, `:CALCulate1:DATA? FDATa` / `SDATa`, Frequenzen über `:SENSe:FREQuency:DATA?`) | funktioniert |
| `screenshot` | funktioniert im VNA-, SPA- und Power-Meter-Modus (ca. 8 s) |
| `mode MWVNA` / `mode SPA` (Umschalten) | funktioniert, dauert 30 bis 45 s. Das Programm verbindet sich danach automatisch neu |
| `*OPC?`, `:SYSTem:ERRor?` | vom Gerät nicht unterstützt. Das Programm wartet stattdessen feste Zeiten |
| Einstellungen setzen (Frequenz, Punkte, IFBW, S-Parameter, Format, RBW, VBW, Ref Level, Einzelsweep) | funktioniert (Setzen und Zurücklesen) |
| Trace A/B/C (View/Blank, Write/Hold, Operation, A→B, B↔C), Spuren 1 bis 3 lesen | funktioniert |
| `put` (Hochladen), `ls --usb`, Einzelsweep | ungetestet |

Wichtige Befehle im VNA-Modus: `:SENSe:SWEep:POINts?`, `:SENSe:SWEep:IFBW?`, `:SENSe:TRACe1:SPARams?` (S11 …), `:CALCulate1:FORMat?` (LMAG …), `:SENSe:TRACe:TOTal?`.

## 5. Test bei Problemen – Ausgabe an Claude schicken

```
python m2036c.py -v idn
python m2036c.py -v modes
python m2036c.py -v ls
python m2036c.py -v screenshot test.jpg
python m2036c.py -v vna --points 101 --csv test.csv
```

Mit der Ausgabe (vor allem Fehlermeldungen) passe ich die markierten Befehle an.

## 6. Häufige Probleme

- **`VI_ERROR_RSRC_NFOUND`**: Adresse prüfen mit `python m2036c.py list`; ggf. `--addr "USB0::…"` angeben.
- **Timeout**: bei langen Sweeps `--timeout 60000` setzen.
- **Datei nicht gefunden**: Dateinamen mit Endung angeben, Groß/Kleinschreibung beachten, vorher `ls` aufrufen. Für USB `--usb` angeben.
- **Gerät reagiert nicht mehr**: Am Gerät „Esc/Local“ drücken oder USB neu stecken.

## 7. Grafische Oberfläche (Qt6)

Zusätzlich installieren:
```
pip install pyside6 openpyxl
```
(`openpyxl` wird für den Excel-Export gebraucht.)
Starten mit Doppelklick auf `start_gui.bat` oder `python m2036c_gui.py`.

- **Einstellungen merken**: Beim Beenden speichert die Oberfläche Adresse, Timeout, Fenstergröße, VNA-Eingaben, angehakte Spuren, Auto-Read-Werte und den zuletzt benutzten Ordner in `m2036c_gui.ini` neben dem Programm und lädt sie beim nächsten Start. Die Datei ist nicht im Repository. Steht noch der Platzhalter als Adresse drin, sucht die Oberfläche beim Start automatisch nach Geräten. Zum Zurücksetzen die Datei löschen.
- **Aussehen**: Oben rechts „Theme“ Light oder Dark; die Wahl wird gespeichert.
- **Zwischenablage**: Im Tab Screen „Copy to Clipboard“ (oder Strg+C) kopiert das Bildschirmfoto, „Copy Chart to Clipboard“ links kopiert das Diagramm.
- **Uhrzeit**: Das Programmierhandbuch (10580-00306L) enthält keinen Befehl zum Stellen von Datum/Uhrzeit. Die Uhr lässt sich nur am Gerät stellen (Shift-8 System → System Options).
- **Verbindung**: Adresse ist voreingestellt, „Search“ listet alle VISA-Geräte. „Connect“ liest Gerätekennung und Betriebsarten.
- **Modus**: Spectrum, Power Meter oder VNA wählen und „Set Mode“ (dauert 30 bis 45 s). „Read Mode“ zeigt den aktuellen Modus.
Die Oberfläche verwendet die englischen Begriffe des Geräts (Center Freq, Span, RBW, Atten Lvl, Max Hold→B, A−B→C …).

- **Measurement / Spectrum**: „Get from Instrument“ liest Freq/Span, Amplitude (Reference Level, Scale, Atten Lvl, Pre Amp), BW (RBW/VBW mit Auto) und Detection. Geänderte Felder sendet „Apply to Instrument“ (nur die geänderten). Im Block **Trace** gibt es für Trace A, B und C wie am Gerät: View/Blank, Write/Hold und Operation (Normal→A, Max Hold→A, Min Hold→A, Average→A, Max/Min Hold→B, Max/Min Hold→C, A−B→C, B−A→C), dazu # of Averages, A→B, A→C, B↔C. Diese Befehle gehen sofort ans Gerät. „Get State“ liest den Zustand neu. Am Gerät getestet (02.12.2026): alle Trace-Befehle und alle Einstellungen. Hinweise: Das Setzen von „# of Averages“ schaltet Trace A automatisch auf „Average→A“. Ein Moduswechsel (Spectrum → VNA → Spectrum) setzt die Spectrum-Einstellungen am Gerät zurück; wer sie behalten will, vorher ein Setup am Gerät speichern (`save setup name`) und danach laden.
- **Messung**: zeigt nur die Funktionen des aktuellen Modus. Unter „Read“ bzw. „Read Traces“ wählen, welche Spuren geholt werden (VNA Tr1 bis Tr4, Spectrum Trace A bis C). Alle Spuren erscheinen gemeinsam im Diagramm und lassen sich in der Liste „Spuren“ ein- und ausblenden. „Store as Reference“ friert die aktuellen Spuren gestrichelt ein. CSV speichert alle sichtbaren Spuren.
- **Auto Read**: liest die angehakten Spuren automatisch im eingestellten Abstand (Interval) neu, bis „Stop Auto Read“ oder bis die Anzahl unter „Stop after“ erreicht ist („endless“ = ohne Ende). Ist eine Messung noch nicht fertig, wird der nächste Takt ausgelassen. „Single Sweep before each read“ (voreingestellt) löst vor jeder Messung einen Sweep aus. Das ist nötig, wenn das Gerät auf Hold steht (Continuous aus), sonst liefert jede Messung dieselbe eingefrorene Kurve. Es kostet etwa 3 s pro Messung. In der Kommandozeile entspricht das `--sweep`. Mit „Record every read“ wird jede Messung für Excel aufgezeichnet. Bei einem Fehler oder Moduswechsel stoppt Auto Read.
- **Save Traces as Excel**: speichert eine .xlsx-Datei mit den Blättern *Traces* (sichtbare Spuren mit Diagramm), *Markers* (aktive Marker), *Info* (Gerät, Modus, Einstellungen) und, nach Auto Read, *Rec Peaks* (Zeit, Maximum und Frequenz je Messung) sowie *Rec Trace …* (eine Spalte pro Messung).
- **Marker**: 4 Marker (M1 bis M4). Zeile wählen, dann ins Diagramm klicken oder „Peak Search“, „Min Search“, „Next Peak Right/Left“. Die Tabelle zeigt Wert sowie Abstand in Frequenz und Wert zu M1. Die Marker rechnet das Programm am PC aus den gelesenen Daten; die Marker am Gerät bleiben unverändert.
- **Show in Chart**: Im Tab Files eine Messdatei (.spa) wählen und „Show in Chart“ (oder Doppelklick): Die Kurven erscheinen im Diagramm, am Gerät ändert sich nichts. Das ist der empfohlene Weg.
- **Recall**: „Recall on Instrument“ lädt die Datei am Gerät. Danach öffnet das Gerät das Fenster „Recall Spa Trace“ (Recall to trace A/B/C). Die Oberfläche schließt es anschließend mit `:SYSTem:WINDow:CLOSe` (Befehl aus dem Programmierhandbuch, am Gerät noch nicht bestätigt). Bleibt es offen, am Gerät Esc drücken. Das Gerät lädt die Datei und zeigt sie an. Per SCPI liefert das Gerät danach aber weiter die Live-Kurve (getestet). Deshalb liest die Oberfläche die Datei selbst und zeigt ihre Kurven als „Recall <Datei> Trace A/B“ im Diagramm; die übrigen Spuren werden dabei ausgeblendet. Mit „Open File …“ unter Traces lassen sich auf dem PC gespeicherte .spa-Dateien genauso anzeigen. Ein geladenes Setup (.stp) ändert dagegen den Live-Zustand; danach werden Einstellungen und Kurven ohne Sweep neu gelesen.
- **Dateien**: Die Liste wird beim Verbinden, nach einem Moduswechsel und beim Umschalten Internal/USB automatisch gelesen (ohne Fehlermeldung, falls z. B. kein USB-Stick steckt). Liste des internen Speichers oder USB-Sticks, Doppelklick öffnet Ordner. Mehrere Dateien markieren und herunterladen oder löschen.
- **Bildschirm**: Bildschirmfoto holen, anzeigen und speichern .
- **SCPI-Konsole**: Einzelne Befehle senden, „Probe Commands“ führt den `probe`-Test aus.
- Unten protokolliert das Programm jeden SCPI-Befehl mit Antwort.

## 8. Verbindung verloren / Gerät startet neu

Beim Moduswechsel und beim Neustart meldet sich das Gerät am USB neu an. Die alte Verbindung ist dann ungültig, typische Meldung: `VI_ERROR_SYSTEM_ERROR`. Das Programm öffnet die Verbindung nach einem Moduswechsel jetzt automatisch neu. In der Oberfläche erscheint bei Verbindungsverlust die Frage „Neu verbinden?“. Nach einem Neustart des Geräts etwa 1 Minute warten, bis es fertig hochgefahren ist.

## 9. Automatischer Test

`python test_gui_live.py` bedient die Oberfläche ohne Fenster: Verbinden, Dateiliste, Kurve lesen, Bildschirmfoto. Mit `--switch` zusätzlich Moduswechsel hin und zurück. Ergebnisse im Ordner `test_out`.
