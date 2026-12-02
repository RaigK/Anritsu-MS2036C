#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
m2036c.py - Fernsteuerung und Dateizugriff fuer den Anritsu VNA Master M2036C
(Vektor-Netzwerkanalysator + Spektrumanalysator) ueber USB/VISA mit PyVISA.

Version 0.4 (02.12.2026: am Geraet getestet, siehe ANLEITUNG.md Abschnitt 4)

Befehls-Kennzeichnung im Code:
  [HB]  = so im Anritsu VNA-Master-Programmierhandbuch beschrieben
          (10450-00031, MS20xxB-Familie, MMEMory-Kapitel)
  [ANN] = Annahme / uebliche Anritsu-SCPI-Syntax, am M2036C noch zu pruefen

Beispiele (Windows-Eingabeaufforderung):
  python m2036c.py idn
  python m2036c.py modes
  python m2036c.py mode VNA
  python m2036c.py vna --start 1e6 --stop 6e9 --points 401 --param S11 --csv s11.csv
  python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spektrum.csv
  python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --xlsx verlauf.xlsx
  python m2036c.py screenshot bild.jpg
  python m2036c.py ls
  python m2036c.py ls --usb
  python m2036c.py get "trace.spa" ordner\\trace.spa
  python m2036c.py put lokal.stp "lokal.stp"          (experimentell)
  python m2036c.py rm "trace.spa"
  python m2036c.py scpi "*IDN?"
  python m2036c.py shell                               (interaktive SCPI-Konsole)
"""

import argparse
import csv
import datetime as _dt
import os
import sys
import time

try:
    import pyvisa
except ImportError:  # pragma: no cover
    sys.exit("PyVISA fehlt. Installieren mit:  pip install pyvisa")

# ANPASSEN: VISA-Adresse des eigenen Geraets eintragen. Sie enthaelt die Seriennummer
# und wird mit "python m2036c.py list" angezeigt (Anritsu = 0x0B5B). Alternativ beim Aufruf
# --addr "USB0::..." angeben oder in der Oberflaeche "Search" verwenden.
DEFAULT_ADDRESS = "USB0::0x0B5B::0xFFF9::SERIENNUMMER::0::INSTR"


class M2036C:
    """Duenne Schicht ueber PyVISA fuer den Anritsu M2036C."""

    def __init__(self, address=DEFAULT_ADDRESS, timeout_ms=20000, backend="", verbose=False):
        self.verbose = verbose
        self.address = address
        self.timeout_ms = timeout_ms
        self.rm = pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager()
        self._open()

    def _open(self):
        self.inst = self.rm.open_resource(self.address)
        self.inst.timeout = self.timeout_ms
        self.inst.read_termination = "\n"
        self.inst.write_termination = "\n"
        self.inst.chunk_size = 1024 * 1024
        self.sync()

    def sync(self):
        """
        Alte, nicht abgeholte Antworten verwerfen. Beobachtet 02.12.2026: Nach einer
        abgebrochenen Abfrage lieferte das Geraet spaeter deren Antwort aus, so dass alle
        folgenden Antworten um eins verschoben waren (z.B. *IDN?-Text statt Modus).
        """
        try:
            self.inst.clear()
        except Exception:
            pass
        old = self.inst.timeout
        self.inst.timeout = 300
        try:
            for _ in range(20):
                try:
                    self.inst.read_raw()
                except Exception:
                    break  # Puffer leer
        finally:
            self.inst.timeout = old

    def reconnect(self, wait_s=90):
        """
        USB-Verbindung neu oeffnen. Noetig nach Moduswechsel oder Neustart des Geraets:
        Das Geraet meldet sich dabei am USB neu an, der alte VISA-Handle wird ungueltig
        (VI_ERROR_SYSTEM_ERROR / keine Antworten mehr).
        """
        try:
            self.inst.close()
        except Exception:
            pass
        t0 = time.time()
        last = None
        while time.time() - t0 < wait_s:
            try:
                self._open()
                old = self.inst.timeout
                self.inst.timeout = 3000
                self.inst.query("*IDN?")
                self.inst.timeout = old
                self.sync()
                return True
            except Exception as exc:  # Geraet noch nicht wieder da
                last = exc
                try:
                    self.inst.close()
                except Exception:
                    pass
                time.sleep(3)
        raise ConnectionError(f"Geraet nach {wait_s} s nicht wieder erreichbar: {last}")

    # ------------------------------------------------------------ Basis
    def close(self):
        try:
            self.inst.close()
        finally:
            self.rm.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def write(self, cmd):
        if self.verbose:
            print(">>", cmd)
        self.inst.write(cmd)

    def query(self, cmd):
        if self.verbose:
            print(">>", cmd)
        ans = self.inst.query(cmd).strip()
        # Das Geraet setzt Antworten wie *IDN? in Anfuehrungszeichen
        if len(ans) >= 2 and ans[0] == '"' and ans[-1] == '"' and ans.count('"') == 2:
            ans = ans[1:-1]
        if self.verbose:
            print("<<", ans[:200] + ("..." if len(ans) > 200 else ""))
        return ans

    def query_block(self, cmd):
        """Liest einen IEEE-488.2-Binaerblock (#AX...) als bytes."""
        if self.verbose:
            print(">>", cmd, "(binaer)")
        data = self.inst.query_binary_values(
            cmd, datatype="B", container=bytes, header_fmt="ieee", expect_termination=False
        )
        # Restliches Zeilenende nach dem Block verwerfen, falls vorhanden
        try:
            old = self.inst.timeout
            self.inst.timeout = 200
            self.inst.read_raw(1)
        except Exception:
            pass
        finally:
            self.inst.timeout = old
        return data

    def try_query(self, cmd, timeout_ms=3000):
        """Abfrage mit kurzem Timeout. Bei Timeout: Schnittstelle leeren, None zurueck."""
        old = self.inst.timeout
        self.inst.timeout = timeout_ms
        try:
            return self.query(cmd)
        except pyvisa.errors.VisaIOError:
            if self.verbose:
                print("<< (keine Antwort)")
            try:
                self.inst.clear()
            except Exception:
                pass
            return None
        finally:
            self.inst.timeout = old

    def opc(self, wait_s=1.0):
        """
        Auf Befehlsende warten. Getestet 02.12.2026: Das M2036C (FW 4.70) kennt
        *OPC? und :SYSTem:ERRor? nicht (keine Antwort). Laut Handbuch werden nur
        *IDN? und *RST unterstuetzt. Darum nur eine feste Pause.
        """
        time.sleep(wait_s)
        return None

    def check_errors(self):
        """
        Das Geraet hat keine abfragbare Fehlerwarteschlange (:SYSTem:ERRor? ohne Antwort).
        Ersatz: pruefen, ob es noch auf *IDN? antwortet.
        """
        return [] if self.try_query("*IDN?", 3000) is not None else ["Geraet antwortet nicht mehr"]

    def idn(self):
        return self.query("*IDN?")

    # ------------------------------------------------------------ Modi
    def modes(self):
        """Getestet: Liste der Betriebsarten."""
        return self.query(":INSTrument:CATalog:FULL?")

    def mode(self):
        """Getestet: :INSTrument:SELect? -> SPA bzw. MWVNA. Bei unplausibler Antwort neu synchronisieren."""
        for _ in range(3):
            ans = self.query(":INSTrument:SELect?").strip('"')
            if ans and "," not in ans and len(ans) < 20:
                return ans
            self.sync()
        raise RuntimeError(f"Unplausible Modus-Antwort vom Geraet: {ans!r}")

    def mode_catalog(self):
        """
        Getestet: :INSTrument:CATalog:FULL? -> "SPA"1,"HI_PM"10,"MWVNA"26
        Gibt {"SPA": 1, "HI_PM": 10, "MWVNA": 26} zurueck.
        """
        import re
        for _ in range(3):
            cat = {m: int(n) for m, n in re.findall(r'"([^"]+)"\s*(\d+)', self.modes())}
            if cat:
                return cat
            self.sync()
        raise RuntimeError("Modusliste (:INSTrument:CATalog:FULL?) ist leer")

    def set_mode(self, name, timeout_s=60):
        """
        Betriebsart waehlen. Am M2036C: "SPA", "HI_PM", "MWVNA" (VNA heisst MWVNA).
        :INSTrument:NSELect <nummer>. Am 02.12.2026 hat das Umschalten ueber die
        Qt-Oberflaeche funktioniert, in einem anderen Test nicht. Darum wird danach
        bis zu timeout_s Sekunden gewartet, bis das Geraet den neuen Modus meldet.
        """
        cat = self.mode_catalog()
        key = name.upper()
        if key == "VNA" and "MWVNA" in cat:
            key = "MWVNA"
        if key not in cat:
            raise ValueError(f"Unbekannte Betriebsart {name!r}. Vorhanden: {', '.join(cat)}")
        self.write(f":INSTrument:NSELect {cat[key]}")
        t0 = time.time()
        time.sleep(5)  # Moduswechsel dauert am Handgeraet einige Sekunden
        # Beobachtet: nach dem Umschalten antwortet die alte Verbindung nicht mehr,
        # eine neue schon. Darum Verbindung neu oeffnen.
        self.reconnect(wait_s=timeout_s)
        while time.time() - t0 < timeout_s + 30:
            cur = self.try_query(":INSTrument:SELect?", 3000)
            if cur and "," in cur:  # verschobene Antwort -> neu synchronisieren
                self.sync()
                continue
            if cur and cur.strip('"').upper() == key:
                return cur
            time.sleep(2)
        raise TimeoutError(f"Geraet meldet nach {timeout_s} s nicht den Modus {key}. "
                           "Bitte Display pruefen oder am Geraet umschalten.")

    # ------------------------------------------------------------ Sweep
    def single_sweep(self, wait_s=3.0):
        """
        [ANN] Einzelsweep ausloesen. :INITiate:CONTinuous? antwortet (1), das Setzen ist
        noch ungetestet. Da *OPC? fehlt, wird eine feste Zeit gewartet.
        """
        self.write(":INITiate:CONTinuous OFF")
        self.write(":INITiate:IMMediate")
        self.opc(wait_s)

    def continuous(self, on=True):
        self.write(f":INITiate:CONTinuous {'ON' if on else 'OFF'}")

    # ------------------------------------------------------------ VNA
    def vna_setup(self, start=None, stop=None, points=None, param=None, ifbw=None, trace=1):
        """
        VNA-Grundeinstellungen. Frequenzen in Hz. Die Abfrageformen sind getestet
        (STARt?, STOP?, SWEep:POINts?, SWEep:IFBW?, TRACe1:SPARams?), das Setzen noch nicht.
        """
        if start is not None:
            self.write(f":SENSe:FREQuency:STARt {start}")
        if stop is not None:
            self.write(f":SENSe:FREQuency:STOP {stop}")
        if points is not None:
            self.write(f":SENSe:SWEep:POINts {int(points)}")
        if ifbw is not None:
            self.write(f":SENSe:SWEep:IFBW {ifbw}")
        if param is not None:
            self.write(f":SENSe:TRACe{trace}:SPARams {param}")
        self.opc()

    def vna_read(self, trace=1, raw=False):
        """
        Liest die Messkurve (getestet 02.12.2026 im Modus MWVNA).
        raw=False -> :CALCulate1:DATA? FDATa  (formatiert wie am Schirm, z.B. LMAG in dB)
        raw=True  -> :CALCulate1:DATA? SDATa  (komplex, Re/Im im Wechsel)
        Frequenzen kommen direkt vom Geraet: :SENSe:FREQuency:DATA?
        Gibt (frequenzen, werte) zurueck.
        """
        self.write(":FORMat:DATA ASCii")
        kind = "SDATa" if raw else "FDATa"
        vals = _parse_numbers(self.query(f":CALCulate{trace}:DATA? {kind}"))
        try:
            freqs = _parse_numbers(self.query(":SENSe:FREQuency:DATA?"))
        except pyvisa.errors.VisaIOError:
            self.inst.clear()
            freqs = []
        if raw:
            vals = [complex(vals[i], vals[i + 1]) for i in range(0, len(vals) - 1, 2)]
        if len(freqs) != len(vals):
            start = float(self.query(":SENSe:FREQuency:STARt?"))
            stop = float(self.query(":SENSe:FREQuency:STOP?"))
            freqs = _linspace(start, stop, len(vals))
        return freqs, vals

    def vna_format(self, trace=1):
        """Getestet: :CALCulate1:FORMat? -> z.B. LMAG."""
        return self.query(f":CALCulate{trace}:FORMat?")

    # ------------------------------------------------------------ SPA
    def spa_setup(self, start=None, stop=None, center=None, span=None, rbw=None, vbw=None, ref=None):
        """[ANN] Spektrumanalysator-Grundeinstellungen. Frequenzen in Hz, ref in dBm."""
        if center is not None:
            self.write(f":SENSe:FREQuency:CENTer {center}")
        if span is not None:
            self.write(f":SENSe:FREQuency:SPAN {span}")
        if start is not None:
            self.write(f":SENSe:FREQuency:STARt {start}")
        if stop is not None:
            self.write(f":SENSe:FREQuency:STOP {stop}")
        if rbw is not None:
            self.write(f":SENSe:BANDwidth:RESolution {rbw}")
        if vbw is not None:
            self.write(f":SENSe:BANDwidth:VIDeo {vbw}")
        if ref is not None:
            self.write(f":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel {ref}")
        self.opc()

    def spa_read(self, trace=1):
        """Getestet (SPA): :TRACe:DATA? 1 -> ASCII-Block #4..., Werte in dBm."""
        self.write(":FORMat:DATA ASCii")
        start = float(self.query(":SENSe:FREQuency:STARt?"))
        stop = float(self.query(":SENSe:FREQuency:STOP?"))
        txt = self.query(f":TRACe:DATA? {trace}")
        vals = _parse_numbers(txt)
        return _linspace(start, stop, len(vals)), vals

    # ------------------------------------------------------------ SPA: Einstellungen (Geraetebegriffe)
    # Befehle aus dem Anritsu-Programmierhandbuch MS20xxB (10450-00031, Kap. 6), [HB-B].
    # Am M2036C noch zu pruefen, ausser wo "getestet" steht.
    SPA_SETTINGS = {
        # Name (wie am Geraet)   : (Abfrage/Setzbefehl, Typ)
        "Center Freq":    (":SENSe:FREQuency:CENTer", float),
        "Span":           (":SENSe:FREQuency:SPAN", float),
        "Start Freq":     (":SENSe:FREQuency:STARt", float),     # getestet
        "Stop Freq":      (":SENSe:FREQuency:STOP", float),      # getestet
        "Reference Level": (":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel", float),
        "Scale":          (":DISPlay:WINDow:TRACe:Y:SCALe:PDIVision", float),
        "Atten Lvl":      (":SENSe:POWer:RF:ATTenuation", float),
        "Auto Atten":     (":SENSe:POWer:RF:ATTenuation:AUTO", bool),
        "Pre Amp":        (":SENSe:POWer:RF:GAIN:STATe", bool),
        "RBW":            (":SENSe:BANDwidth:RESolution", float),  # Abfrage getestet
        "Auto RBW":       (":SENSe:BANDwidth:RESolution:AUTO", bool),
        "VBW":            (":SENSe:BANDwidth:VIDeo", float),
        "Auto VBW":       (":SENSe:BANDwidth:VIDeo:AUTO", bool),
        "Detection":      (":SENSe:DETector:FUNCtion", str),     # POS|RMS|NEG|SAMP
        "# of Averages":  (":SENSe:AVERage:COUNt", int),        # getestet; schaltet Trace A auf Average!
        "Continuous":     (":INITiate:CONTinuous", bool),         # Abfrage getestet
    }

    def spa_get_settings(self):
        """Liest alle SPA-Einstellungen. Nicht beantwortete Abfragen fehlen im Ergebnis."""
        out = {}
        for name, (cmd, typ) in self.SPA_SETTINGS.items():
            ans = self.try_query(cmd + "?", 3000)
            if ans is None:
                continue
            ans = ans.strip('"')
            try:
                if typ is bool:
                    out[name] = ans.upper() in ("1", "ON")
                elif typ is int:
                    out[name] = int(float(ans))
                elif typ is float:
                    out[name] = float(ans)
                else:
                    out[name] = ans
            except ValueError:
                out[name] = ans
        return out

    def spa_set(self, name, value):
        """Setzt eine SPA-Einstellung nach Geraetebegriff, z.B. spa_set("RBW", 30e3)."""
        cmd, typ = self.SPA_SETTINGS[name]
        if typ is bool:
            value = "ON" if value else "OFF"
        self.write(f"{cmd} {value}")

    # ------------------------------------------------------------ SPA: Trace A/B/C
    # Trace A = 1, B = 2, C = 3. Befehle [HB-B], am M2036C noch zu pruefen.
    TRACE_OPS = {
        1: ["NORMal", "MAXHold", "MINHold", "AVERage"],   # Normal->A, Max Hold->A, Min Hold->A, Average->A
        2: ["MAXHold", "MINHold"],                        # Max Hold->B, Min Hold->B
        3: ["MAXHold", "MINHold", "A-B", "B-A"],          # Max Hold->C, Min Hold->C, A-B->C, B-A->C
    }

    def trace_state(self, n):
        """Zustand von Trace n (1=A, 2=B, 3=C): View/Blank, Write/Hold, Operation."""
        disp = self.try_query(f":TRACe{n}:DISPlay:STATe?", 3000)
        wr = self.try_query(f":TRACe{n}:WRITe:STATe?", 3000)
        op = self.try_query(f":TRACe{n}:OPERation?", 3000)
        return {
            "view": None if disp is None else disp.strip('"') in ("1", "ON"),
            "write": None if wr is None else wr.strip('"') in ("1", "ON"),
            "operation": None if op is None else op.strip('"'),
        }

    def trace_view(self, n, on=True):
        """View (on) bzw. Blank (off) fuer Trace n. Macht die Spur auch aktiv."""
        self.write(f":TRACe{n}:DISPlay:STATe {'ON' if on else 'OFF'}")

    def trace_write(self, n, on=True):
        """Write (on) bzw. Hold (off) fuer Trace n."""
        self.write(f":TRACe{n}:WRITe:STATe {'ON' if on else 'OFF'}")

    def trace_operation(self, n, op):
        """Trace-Operation, z.B. trace_operation(1, "MAXHold") = Max Hold->A."""
        self.write(f":TRACe{n}:OPERation {op}")

    def trace_copy(self, dst):
        """A->B (dst=2) bzw. A->C (dst=3)."""
        self.write(f":TRACe:COPY TRACE1,TRACE{dst}")

    def trace_exchange(self):
        """B<->C."""
        self.write(":TRACe:EXCHange TRACE2,TRACE3")

    def trace_preamble(self, n=1):
        """Kopfdaten einer Spur (CENTER_FREQ, RBW, TRACE_MODE ...) als dict."""
        txt = self.try_query(f":TRACe:PREamble? {n}", 5000) or ""
        if txt.startswith("#"):
            nd = int(txt[1])
            txt = txt[2 + nd:]
        out = {}
        for part in txt.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    # ------------------------------------------------------------ Dateien
    def set_storage(self, where="INTernal"):
        """[HB] :MMEMory:MSIS INTernal|USB - Speicherort fuer Fernsteuerung."""
        self.write(f":MMEMory:MSIS {where}")

    def storage(self):
        """[HB] :MMEMory:MSIS? -> INT oder USB."""
        return self.query(":MMEMory:MSIS?")

    def list_dir(self, directory="Internal"):
        """
        [HB] MMEM:DIR? "<verzeichnis>" - nicht rekursiv.
        Pfad mit "/" trennen, Gross/Klein beachten, intern beginnt mit "Internal".
        Eintraege: name typ zeitstempel(s seit 1970) [groesse]
        Gibt Liste von dicts zurueck.
        """
        # Antwort ist mehrzeilig (\r\n) -> komplett roh lesen (USBTMC liefert bis EOM)
        self.write(f':MMEMory:DIRectory? "{directory}"')
        txt = self.inst.read_raw().decode("latin-1", errors="replace")
        entries = []
        for line in txt.replace("\r", "").split("\n"):
            line = line.strip()
            if not line:
                continue
            entries.append(_parse_dir_line(line))
        return entries

    def read_file(self, filename):
        """[HB] :MMEMory:DATA? "<datei.ext>" -> bytes. Max. ca. 512 kB (SPA-Modus: 256 kB)."""
        return self.query_block(f':MMEMory:DATA? "{filename}"')

    def download(self, filename, local_path=None):
        data = self.read_file(filename)
        local_path = local_path or os.path.basename(filename)
        d = os.path.dirname(local_path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(local_path, "wb") as f:
            f.write(data)
        return local_path, len(data)

    def upload(self, local_path, filename=None):
        """
        EXPERIMENTELL [ANN]: :MMEMory:DATA "<name>",#<block>
        Das Handbuch dokumentiert nur die Abfrage (DATA?), nicht das Schreiben.
        Ob das Geraet den Befehl annimmt, zeigt check_errors() danach.
        """
        filename = filename or os.path.basename(local_path)
        with open(local_path, "rb") as f:
            data = f.read()
        self.inst.write_binary_values(
            f':MMEMory:DATA "{filename}",', data, datatype="B", header_fmt="ieee"
        )
        self.opc()
        return len(data)

    def delete(self, filename):
        """[HB] :MMEMory:DELete "<datei.ext>" (im aktuellen Speicherort)."""
        self.write(f':MMEMory:DELete "{filename}"')
        self.opc()

    def copy_all(self, destination="USB"):
        """[HB] Alles von intern nach USB (oder umgekehrt) kopieren. Landet auf USB im Ordner 'usr'."""
        self.write(f":MMEMory:MSIS:DESTination {destination}")
        self.write(":MMEMory:MSIS:COPY")
        self.opc()

    def save_screenshot_on_device(self, name="screen"):
        """[HB] :MMEMory:STORe:JPEG "<name>" (ohne Endung, .jpg wird angehaengt)."""
        self.write(f':MMEMory:STORe:JPEG "{name}"')
        time.sleep(2)  # kein *OPC? hier, das blieb im Test ohne Antwort
        return name + ".jpg"

    def wait_for_file(self, filename, directory="Internal", timeout_s=30):
        """Wartet, bis die Datei im Verzeichnis auftaucht und ihre Groesse stabil ist."""
        last = None
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            try:
                sizes = {e["file"]: e["size"] for e in self.list_dir(directory)}
            except pyvisa.errors.VisaIOError:
                self.inst.clear()
                sizes = {}
            size = sizes.get(filename)
            if size and size == last:
                return size
            last = size
            time.sleep(1)
        raise TimeoutError(f"{filename} ist nach {timeout_s} s nicht auf dem Geraet erschienen")

    # Varianten fuer den SPA-Modus, in dem der Standardbefehl keine Datei anlegt [ANN]
    SPA_JPEG_VARIANTS = [
        ':MMEMory:STORe:JPEG "{name}.jpg"',
        ':MMEMory:STORe:JPEG {name}',
        ':MMEM:STOR:JPEG "{name}"',
    ]

    def screenshot_bytes(self, keep_on_device=False):
        """
        Bildschirmfoto holen und als JPEG-Bytes zurueckgeben.
        Getestet: funktioniert im VNA-Modus (MWVNA) und im Power-Meter-Modus (HI_PM).
        Im SPA-Modus legte :MMEMory:STORe:JPEG "name" keine Datei an; dort werden
        weitere Schreibweisen probiert.
        """
        self.set_storage("INTernal")
        name = "pc_" + _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        devfile = name + ".jpg"
        self.save_screenshot_on_device(name)
        try:
            self.wait_for_file(devfile, timeout_s=8)
        except TimeoutError:
            if "SPA" not in (self.try_query(":INSTrument:SELect?") or "").upper():
                raise
            for v in self.SPA_JPEG_VARIANTS:
                self.write(v.format(name=name))
                try:
                    self.wait_for_file(devfile, timeout_s=6)
                    break
                except TimeoutError:
                    continue
            else:
                raise RuntimeError("Im SPA-Modus legt das Geraet per Fernsteuerung kein "
                                   "Bildschirmfoto an. Im VNA- und Power-Meter-Modus geht es.")
        data = self.read_file(devfile)
        if not keep_on_device:
            self.delete(devfile)
        return data

    def screenshot(self, local_path="screenshot.jpg", keep_on_device=False):
        """Bildschirmfoto holen und lokal speichern."""
        data = self.screenshot_bytes(keep_on_device)
        with open(local_path, "wb") as f:
            f.write(data)
        return local_path, len(data)

    def save_trace(self, name):
        """[HB] :MMEMory:STORe:TRACe 0,"<name>" (ohne Endung; ueberschreibt NICHT)."""
        self.write(f':MMEMory:STORe:TRACe 0,"{name}"')
        self.opc()

    def save_setup(self, name):
        """[HB] :MMEMory:STORe:STATe 0,"<name>" (ohne Endung)."""
        self.write(f':MMEMory:STORe:STATe 0,"{name}"')
        self.opc()

    def load_setup(self, filename):
        """[HB] :MMEMory:LOAD:STATe 1,"<name>.stp"."""
        self.write(f':MMEMory:LOAD:STATe 1,"{filename}"')
        self.opc()

    def load_trace(self, filename, close_window=True):
        """[HB] :MMEMory:LOAD:TRACe 1,"<name>.<ext>" (Geraet muss im passenden Modus sein).
        Danach zeigt das Geraet das Auswahlfenster "Recall Spa Trace"; close_window schliesst es
        mit :SYSTem:WINDow:CLOSe (laut Handbuch S. 8-16, am Geraet noch ungetestet)."""
        self.write(f':MMEMory:LOAD:TRACe 1,"{filename}"')
        self.opc()
        if close_window:
            time.sleep(1.0)
            self.close_window()

    def close_window(self):
        """:SYSTem:WINDow:CLOSe - schliesst ein offenes Info-/Auswahlfenster (wie Shift-Esc)."""
        self.write(":SYSTem:WINDow:CLOSe")


# ---------------------------------------------------------------- Hilfen
def _parse_numbers(txt):
    txt = txt.strip()
    if txt.startswith("#"):  # Falls doch ein ASCII-Block mit Header kommt
        nd = int(txt[1])
        txt = txt[2 + nd:]
    return [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]


def _linspace(a, b, n):
    if n <= 1:
        return [a]
    step = (b - a) / (n - 1)
    return [a + i * step for i in range(n)]


def _parse_dir_line(line):
    parts = line.split(" ")
    entry = {"raw": line, "name": line, "type": "", "time": None, "size": None}
    # Von rechts parsen, damit Namen mit Leerzeichen funktionieren
    try:
        if len(parts) >= 4 and parts[-1].isdigit() and parts[-2].isdigit():
            entry.update(name=" ".join(parts[:-3]), type=parts[-3],
                         time=int(parts[-2]), size=int(parts[-1]))
        elif len(parts) >= 3 and parts[-1].isdigit():
            entry.update(name=" ".join(parts[:-2]), type=parts[-2], time=int(parts[-1]))
    except ValueError:
        pass
    # Getestet: Typ ist die Dateiendung (z.B. "mna", "spa", "jpg") oder "DIR"
    t = entry["type"]
    entry["is_dir"] = t.upper() == "DIR"
    entry["file"] = entry["name"] if (entry["is_dir"] or not t) else f"{entry['name']}.{t}"
    return entry


def write_csv(path, freqs, vals, header=("Frequenz_Hz", "Wert")):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if vals and isinstance(vals[0], complex):
            w.writerow((header[0], "Re", "Im"))
            for fr, v in zip(freqs, vals):
                w.writerow((f"{fr:.0f}", f"{v.real:.6g}", f"{v.imag:.6g}"))
        else:
            w.writerow(header)
            for fr, v in zip(freqs, vals):
                w.writerow((f"{fr:.0f}", f"{v:.6g}"))


def parse_trace_file(data):
    """
    Liest eine Anritsu-Messdatei (.spa u.a., Text mit Abschnitten "# Begin TRACE A Data"
    und Zeilen "P_n=<Wert> , <Freq> MHz"). data: bytes oder str.
    Rueckgabe: {"header": {...}, "setup": {...Trace A Setup...}, "traces": {"A": (f_Hz, werte), ...}}
    Getestet 02.12.2026 mit einer .spa-Datei vom MS2036C (Trace A und B, je 551 Punkte).
    Hintergrund: Nach :MMEMory:LOAD:TRACe zeigt das Geraet die Kurve an, per SCPI
    (:TRACe:DATA?) kommt aber weiter die Live-Kurve. Darum wird die Datei selbst gelesen.
    """
    import re
    if isinstance(data, bytes):
        data = data.decode("latin-1")
    mult = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}
    header, setup, traces = {}, {}, {}
    section, cur = "header", None
    for line in data.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = re.match(r"#\s*Begin TRACE (\w+) (Setup|Data)", line, re.I)
            if m:
                section, cur = m.group(2).lower(), m.group(1).upper()
                if section == "data":
                    traces[cur] = ([], [])
            elif re.match(r"#\s*(Setup Done|Data Done|End)", line, re.I):
                section = "other"
            elif line.lower().startswith("# begin"):
                section = "other"
            continue
        if line.startswith("<"):
            continue
        key, _, val = line.partition("=")
        if section == "data" and key.startswith("P_"):
            parts = [x.strip() for x in val.split(",")]
            try:
                y = float(parts[0])
                fv = parts[1].split() if len(parts) > 1 else []
                f = float(fv[0]) * mult.get(fv[1].upper() if len(fv) > 1 else "HZ", 1.0) if fv else None
            except (ValueError, IndexError):
                continue
            traces[cur][0].append(f)
            traces[cur][1].append(y)
        elif section == "header":
            header[key] = val
        elif section == "setup" and cur == "A":
            setup[key] = val
    traces = {k: v for k, v in traces.items() if v[1]}
    return {"header": header, "setup": setup, "traces": traces}


def write_xlsx(path, traces, info=None, records=None, markers=None):
    """
    Speichert Spuren als Excel-Datei (.xlsx, braucht: pip install openpyxl).
    traces : {Name: (freqs_Hz, values, unit)}  -> Blatt "Traces" mit Diagramm
    info   : {Schluessel: Wert}                 -> Blatt "Info" (Geraet, Modus, Einstellungen)
    records: [(datetime, {Name: (freqs, values, unit)}), ...] aus Auto Read
             -> je Spur ein Blatt "Rec <Name>" (eine Spalte pro Messung) und Blatt "Rec Peaks"
    markers: [(Marker, Spur, Freq_MHz, Wert), ...] -> Blatt "Markers"
    """
    try:
        from openpyxl import Workbook
        from openpyxl.chart import ScatterChart, Reference, Series
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("Fuer Excel bitte installieren:  pip install openpyxl") from exc
    bold = Font(bold=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Traces"
    names = list(traces)

    def _real(v):
        return abs(v) if isinstance(v, complex) else v

    # Spalten: Frequenz [MHz] | Wert ... ; gleiche Frequenzraster teilen sich eine Frequenzspalte
    col = 1
    series_refs = []
    groups = []
    for n in names:
        f = list(traces[n][0])
        for g in groups:
            if g[0] == f:
                g[1].append(n)
                break
        else:
            groups.append((f, [n]))
    for f, members in groups:
        ws.cell(1, col, "Frequency [MHz]").font = bold
        for i, fr in enumerate(f):
            ws.cell(i + 2, col, fr / 1e6)
        fcol = col
        for n in members:
            col += 1
            unit = traces[n][2] if len(traces[n]) > 2 else ""
            ws.cell(1, col, f"{n} [{unit}]" if unit else n).font = bold
            for i, v in enumerate(traces[n][1]):
                ws.cell(i + 2, col, _real(v))
            series_refs.append((fcol, col, len(f), n))
        col += 2  # Leerspalte zwischen Gruppen
    ws.freeze_panes = "A2"
    for c in ws.columns:
        ws.column_dimensions[c[0].column_letter].width = 16
    if series_refs:
        ch = ScatterChart()
        ch.title = (info or {}).get("Mode", "Traces")
        ch.style = 13
        ch.x_axis.title = "Frequency [MHz]"
        units = sorted({traces[n][2] for n in names if len(traces[n]) > 2 and traces[n][2]})
        ch.y_axis.title = ", ".join(units)
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        ch.height, ch.width = 12, 24
        allf = [fr for f, _m in groups for fr in f]
        if allf:
            ch.x_axis.scaling.min = min(allf) / 1e6
            ch.x_axis.scaling.max = max(allf) / 1e6
        for fcol, vcol, npts, n in series_refs:
            xs = Reference(ws, min_col=fcol, min_row=2, max_row=npts + 1)
            ys = Reference(ws, min_col=vcol, min_row=1, max_row=npts + 1)
            se = Series(ys, xs, title_from_data=True)
            se.marker.symbol = "none"
            se.smooth = False
            ch.series.append(se)
        ws.add_chart(ch, ws.cell(2, col + 1).coordinate)

    if markers:
        wm = wb.create_sheet("Markers")
        wm.append(["Marker", "Trace", "Frequency [MHz]", "Value"])
        for c in wm[1]:
            c.font = bold
        for row in markers:
            wm.append(list(row))

    if records:
        rec_names = []
        for _t, tr in records:
            for n in tr:
                if n not in rec_names:
                    rec_names.append(n)
        wp = wb.create_sheet("Rec Peaks")
        head = ["Time"]
        for n in rec_names:
            head += [f"{n} Peak", f"{n} Peak Freq [MHz]"]
        wp.append(head)
        for c in wp[1]:
            c.font = bold
        for t, tr in records:
            row = [t]
            for n in rec_names:
                if n in tr and len(tr[n][1]):
                    vals = [_real(v) for v in tr[n][1]]
                    i = max(range(len(vals)), key=vals.__getitem__)
                    row += [vals[i], tr[n][0][i] / 1e6]
                else:
                    row += [None, None]
            wp.append(row)
        wp.column_dimensions["A"].width = 20
        for n in rec_names:
            wr = wb.create_sheet(("Rec " + n)[:31].replace("/", "_").replace(":", "_"))
            first = next(tr[n] for _t, tr in records if n in tr)
            wr.cell(1, 1, "Frequency [MHz]").font = bold
            for i, fr in enumerate(first[0]):
                wr.cell(i + 2, 1, fr / 1e6)
            c = 2
            for t, tr in records:
                if n not in tr:
                    continue
                wr.cell(1, c, t).font = bold
                wr.cell(1, c).number_format = "hh:mm:ss"
                for i, v in enumerate(tr[n][1]):
                    wr.cell(i + 2, c, _real(v))
                c += 1
            wr.freeze_panes = "B2"
            wr.column_dimensions["A"].width = 16

    if info:
        wi = wb.create_sheet("Info")
        for k, v in info.items():
            wi.append([k, v if isinstance(v, (int, float, str, _dt.datetime)) or v is None else str(v)])
            wi.cell(wi.max_row, 1).font = bold
        wi.column_dimensions["A"].width = 24
        wi.column_dimensions["B"].width = 50
    wb.save(path)
    return path


def read_current_traces(dev, mode=None, traces=(1,)):
    """Liest die Spuren des aktuellen Modus: {Name: (f, y, unit)}."""
    m = (mode or dev.mode()).upper()
    out = {}
    for n in traces:
        if m == "MWVNA":
            fmt = (dev.try_query(f":CALCulate{n}:FORMat?") or "").strip('"')
            sp = (dev.try_query(f":SENSe:TRACe{n}:SPARams?") or "").strip('"')
            f, y = dev.vna_read(n)
            out[f"Tr{n} {sp} {fmt}".strip()] = (f, y, "dB" if fmt.upper().startswith("LMAG") else fmt)
        elif m == "SPA":
            f, y = dev.spa_read(n)
            out[f"Trace {'ABC'[n - 1]}"] = (f, y, "dBm")
        else:
            raise RuntimeError(f"Modus {m}: keine Spuren lesbar")
    return out


def list_resources(backend=""):
    rm = pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager()
    try:
        return rm.list_resources()
    finally:
        rm.close()


# ---------------------------------------------------------------- CLI
def _cli():
    p = argparse.ArgumentParser(description="Anritsu M2036C Fernsteuerung (PyVISA)")
    p.add_argument("--addr", default=DEFAULT_ADDRESS, help="VISA-Adresse")
    p.add_argument("--timeout", type=int, default=20000, help="Timeout in ms")
    p.add_argument("--backend", default="", help='VISA-Backend, z.B. "@py" fuer pyvisa-py')
    p.add_argument("-v", "--verbose", action="store_true", help="SCPI-Verkehr anzeigen")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="VISA-Geraete am PC auflisten")
    sub.add_parser("idn", help="*IDN? abfragen")
    sub.add_parser("modes", help="Verfuegbare Betriebsarten")
    m = sub.add_parser("mode", help="Betriebsart abfragen/setzen")
    m.add_argument("name", nargs="?")

    v = sub.add_parser("vna", help="VNA einstellen, Sweep, Kurve lesen")
    v.add_argument("--start", type=float)
    v.add_argument("--stop", type=float)
    v.add_argument("--points", type=int)
    v.add_argument("--ifbw", type=float)
    v.add_argument("--param", help="S11, S21, S12, S22")
    v.add_argument("--trace", type=int, default=1)
    v.add_argument("--raw", action="store_true", help="komplexe Daten (Re/Im) statt formatiert")
    v.add_argument("--csv", help="CSV-Datei")
    v.add_argument("--xlsx", help="Excel-Datei (.xlsx)")
    v.add_argument("--no-sweep", action="store_true", help="keinen Einzelsweep ausloesen")

    s = sub.add_parser("spa", help="Spektrumanalysator einstellen, Spur lesen")
    for a in ("--start", "--stop", "--center", "--span", "--rbw", "--vbw", "--ref"):
        s.add_argument(a, type=float)
    s.add_argument("--trace", type=int, default=1)
    s.add_argument("--csv")
    s.add_argument("--xlsx", help="Excel-Datei (.xlsx)")
    s.add_argument("--no-sweep", action="store_true")

    mo = sub.add_parser("monitor", help="Spuren automatisch wiederholt lesen und als Excel speichern")
    mo.add_argument("--interval", type=float, default=5.0, help="Sekunden zwischen den Messungen")
    mo.add_argument("--count", type=int, default=0, help="Anzahl Messungen (0 = bis Strg+C)")
    mo.add_argument("--traces", default="1", help="Spurnummern, z.B. 1,2,3 (SPA: 1=A 2=B 3=C)")
    mo.add_argument("--sweep", action="store_true", help="vor jeder Messung Einzelsweep")
    mo.add_argument("--xlsx", default=None, help="Excel-Datei (Standard: monitor_DATUM.xlsx)")

    sc = sub.add_parser("screenshot", help="Bildschirmfoto als JPG holen")
    sc.add_argument("file", nargs="?", default="screenshot.jpg")
    sc.add_argument("--keep", action="store_true", help="JPG auf dem Geraet behalten")

    for name, hlp in (("ls", "Dateien auflisten"), ("get", "Datei herunterladen"),
                      ("put", "Datei hochladen (experimentell)"), ("rm", "Datei loeschen")):
        x = sub.add_parser(name, help=hlp)
        x.add_argument("--usb", action="store_true", help="USB-Stick statt internem Speicher")
        if name == "ls":
            x.add_argument("dir", nargs="?", help='Verzeichnis, z.B. "Internal" oder "Internal/usr"')
        elif name == "get":
            x.add_argument("remote")
            x.add_argument("local", nargs="?")
        elif name == "put":
            x.add_argument("local")
            x.add_argument("remote", nargs="?")
        else:
            x.add_argument("remote")
            x.add_argument("-y", "--yes", action="store_true", help="ohne Rueckfrage")

    st = sub.add_parser("save", help="Messung/Setup auf dem Geraet speichern")
    st.add_argument("what", choices=["trace", "setup"])
    st.add_argument("name", help="Name ohne Endung")
    ld = sub.add_parser("load", help="Messung/Setup auf dem Geraet laden")
    ld.add_argument("what", choices=["trace", "setup"])
    ld.add_argument("name", help="Name mit Endung, z.B. test.stp")

    cp = sub.add_parser("copyall", help="Alle Dateien intern->USB (oder USB->intern) kopieren")
    cp.add_argument("dest", choices=["USB", "INTernal"])

    sub.add_parser("probe", help="Testet, welche Abfragebefehle das Geraet versteht (aendert nichts)")
    q = sub.add_parser("scpi", help="Beliebigen SCPI-Befehl senden")
    q.add_argument("command")
    sub.add_parser("shell", help="Interaktive SCPI-Konsole")

    a = p.parse_args()

    if a.cmd == "list":
        for r in list_resources(a.backend):
            print(r)
        return

    with M2036C(a.addr, a.timeout, a.backend, a.verbose) as dev:
        if a.cmd == "idn":
            print(dev.idn())
        elif a.cmd == "modes":
            print(dev.modes())
        elif a.cmd == "mode":
            if a.name:
                dev.set_mode(a.name)
            print(dev.mode())
        elif a.cmd == "vna":
            dev.vna_setup(a.start, a.stop, a.points, a.param, a.ifbw, a.trace)
            if not a.no_sweep:
                dev.single_sweep()
            f, y = dev.vna_read(a.trace, a.raw)
            _out(f, y, a.csv)
            if a.xlsx:
                write_xlsx(a.xlsx, {f"Tr{a.trace}": (f, y, "")}, {"Instrument": dev.idn(), "Mode": "VNA"})
                print(f"Excel gespeichert: {a.xlsx}")
        elif a.cmd == "spa":
            dev.spa_setup(a.start, a.stop, a.center, a.span, a.rbw, a.vbw, a.ref)
            if not a.no_sweep:
                dev.single_sweep()
            f, y = dev.spa_read(a.trace)
            _out(f, y, a.csv, ("Frequenz_Hz", "Pegel_dBm"))
            if a.xlsx:
                write_xlsx(a.xlsx, {f"Trace {'ABC'[a.trace - 1]}": (f, y, "dBm")},
                           {"Instrument": dev.idn(), "Mode": "Spectrum"})
                print(f"Excel gespeichert: {a.xlsx}")
        elif a.cmd == "monitor":
            path = a.xlsx or f"monitor_{_dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
            nums = [int(x) for x in a.traces.split(",") if x.strip()]
            m = dev.mode().upper()
            records = []
            print(f"Modus {m}, Spuren {nums}, alle {a.interval} s. Ende mit Strg+C.")
            cont = (dev.try_query(":INITiate:CONTinuous?") or "").strip('"')
            if cont in ("0", "OFF") and not a.sweep:
                print("Hinweis: Geraet steht auf Hold (Continuous aus). Ohne --sweep liefert jede "
                      "Messung dieselbe Kurve.")
            try:
                while not a.count or len(records) < a.count:
                    t0 = time.time()
                    if a.sweep:
                        dev.single_sweep()
                    tr = read_current_traces(dev, m, nums)
                    now = _dt.datetime.now().replace(microsecond=0)
                    records.append((now, tr))
                    peaks = ", ".join(f"{n}: {max(v[1]):.2f} {v[2]}" for n, v in tr.items())
                    print(f"{now:%H:%M:%S}  #{len(records)}  {peaks}")
                    time.sleep(max(0.0, a.interval - (time.time() - t0)))
            except KeyboardInterrupt:
                print("Gestoppt.")
            if records:
                write_xlsx(path, records[-1][1], {"Instrument": dev.idn(), "Mode": m,
                                                  "Reads": len(records), "Interval [s]": a.interval},
                           records)
                print(f"{len(records)} Messungen gespeichert in {path}")
        elif a.cmd == "screenshot":
            path, size = dev.screenshot(a.file, a.keep)
            print(f"Gespeichert: {path} ({size} Bytes)")
        elif a.cmd in ("ls", "get", "put", "rm"):
            dev.set_storage("USB" if a.usb else "INTernal")
            if a.cmd == "ls":
                d = a.dir or ("USB" if a.usb else "Internal")  # [ANN] Wurzelname fuer USB
                for e in dev.list_dir(d):
                    t = (_dt.datetime.fromtimestamp(e["time"]).strftime("%Y-%m-%d %H:%M")
                         if e["time"] else "")
                    size = "" if e["size"] is None else e["size"]
                    name = e["file"] + ("/" if e["is_dir"] else "")
                    print(f"{name:<44} {t:<16} {size:>10}")
            elif a.cmd == "get":
                path, size = dev.download(a.remote, a.local)
                print(f"Gespeichert: {path} ({size} Bytes)")
            elif a.cmd == "put":
                n = dev.upload(a.local, a.remote)
                print(f"{n} Bytes gesendet. Fehler laut Geraet: {dev.check_errors() or 'keine'}")
            else:
                if not a.yes and input(f'"{a.remote}" wirklich loeschen? (j/n) ').lower() != "j":
                    print("Abgebrochen.")
                    return
                dev.delete(a.remote)
                print("Geloescht.")
        elif a.cmd == "save":
            (dev.save_trace if a.what == "trace" else dev.save_setup)(a.name)
            print("Gespeichert.")
        elif a.cmd == "load":
            (dev.load_trace if a.what == "trace" else dev.load_setup)(a.name)
            print("Geladen.")
        elif a.cmd == "copyall":
            dev.copy_all(a.dest)
            print("Kopiert.")
        elif a.cmd == "probe":
            for c in PROBE_QUERIES:
                ans = dev.try_query(c, 3000)
                shown = "-- keine Antwort --" if ans is None else (ans[:90] + ("..." if len(ans) > 90 else ""))
                print(f"{c:<40} {shown}")
        elif a.cmd == "scpi":
            _run_scpi(dev, a.command)
        elif a.cmd == "shell":
            print("SCPI-Konsole. Befehle mit '?' werden abgefragt. Ende mit 'exit'.")
            print(dev.idn())
            while True:
                try:
                    c = input("M2036C> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if c.lower() in ("exit", "quit"):
                    break
                if c:
                    try:
                        _run_scpi(dev, c)
                    except Exception as exc:
                        print("Fehler:", exc)


PROBE_QUERIES = [
    "*IDN?",
    ":INSTrument:SELect?", ":INSTrument:NSELect?",
    ":MMEMory:MSIS?", ":SYSTem:MSIS? USB",
    ":SENSe:FREQuency:STARt?", ":SENSe:FREQuency:STOP?",
    ":SENSe:SWEep:POINts?", ":SENSe:SWEep:IFBW?",
    ":SENSe:BANDwidth:RESolution?",
    ":SENSe:TRACe:TOTal?", ":SENSe:TRACe1:SPARams?", ":CALCulate1:FORMat?",
    ":FORMat:DATA?",
    ":CALCulate1:DATA? FDATa", ":CALCulate1:DATA? SDATa", ":SENSe:FREQuency:DATA?",
    ":TRACe:DATA? 1",
]


def _run_scpi(dev, c):
    if "?" in c:
        print(dev.query(c))
    else:
        dev.write(c)
        errs = dev.check_errors()
        if errs:
            print("Geraetefehler:", errs)


def _out(f, y, path, header=("Frequenz_Hz", "Wert")):
    if path:
        write_csv(path, f, y, header)
        print(f"{len(y)} Punkte gespeichert in {path}")
    else:
        for fr, v in list(zip(f, y))[:10]:
            print(f"{fr:>14.0f}  {v}")
        if len(y) > 10:
            print(f"... ({len(y)} Punkte, mit --csv speichern)")


if __name__ == "__main__":
    _cli()
