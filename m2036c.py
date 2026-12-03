#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
m2036c.py - Remote control and file access for the Anritsu VNA Master MS2036C
(vector network analyzer + spectrum analyzer) over USB/VISA with PyVISA.

Version 0.4 (2026-12-02: tested on the instrument, see GUIDE.md section 4)

Command tags in the code:
  [HB]  = as described in the Anritsu VNA Master programming manual
          (10450-00031, MS20xxB family, MMEMory chapter)
  [ANN] = assumption / usual Anritsu SCPI syntax, still to be verified on the MS2036C

Examples (Windows command prompt):
  python m2036c.py idn
  python m2036c.py modes
  python m2036c.py mode VNA
  python m2036c.py vna --start 1e6 --stop 6e9 --points 401 --param S11 --csv s11.csv
  python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spectrum.csv
  python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --xlsx log.xlsx
  python m2036c.py screenshot screen.jpg
  python m2036c.py ls
  python m2036c.py ls --usb
  python m2036c.py get "trace.spa" folder\\trace.spa
  python m2036c.py put local.stp "local.stp"          (experimental)
  python m2036c.py rm "trace.spa"
  python m2036c.py scpi "*IDN?"
  python m2036c.py shell                               (interactive SCPI console)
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
    sys.exit("PyVISA is missing. Install with:  pip install pyvisa")

# ADJUST: enter the VISA address of your own instrument. It contains the serial number
# and is shown by "python m2036c.py list" (Anritsu = 0x0B5B). Alternatively pass
# --addr "USB0::..." on every call or use "Search" in the user interface.
DEFAULT_ADDRESS = "USB0::0x0B5B::0xFFF9::SERIALNUMBER::0::INSTR"


class M2036C:
    """Thin layer over PyVISA for the Anritsu MS2036C."""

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
        Discard old replies that were never read. Observed 2026-12-02: after an aborted
        query the instrument delivered its reply later, so all following replies were
        shifted by one (e.g. *IDN? text instead of the mode).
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
                    break  # buffer empty
        finally:
            self.inst.timeout = old

    def reconnect(self, wait_s=90):
        """
        Reopen the USB connection. Needed after a mode change or an instrument restart:
        the instrument re-registers on USB and the old VISA handle becomes invalid
        (VI_ERROR_SYSTEM_ERROR / no more replies).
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
            except Exception as exc:  # instrument not back yet
                last = exc
                try:
                    self.inst.close()
                except Exception:
                    pass
                time.sleep(3)
        raise ConnectionError(f"Instrument not reachable again after {wait_s} s: {last}")

    # ------------------------------------------------------------ Basics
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
        # The instrument puts replies such as *IDN? in quotes
        if len(ans) >= 2 and ans[0] == '"' and ans[-1] == '"' and ans.count('"') == 2:
            ans = ans[1:-1]
        if self.verbose:
            print("<<", ans[:200] + ("..." if len(ans) > 200 else ""))
        return ans

    def query_block(self, cmd):
        """Reads an IEEE 488.2 binary block (#AX...) as bytes."""
        if self.verbose:
            print(">>", cmd, "(binary)")
        data = self.inst.query_binary_values(
            cmd, datatype="B", container=bytes, header_fmt="ieee", expect_termination=False
        )
        # Discard a trailing line end after the block, if present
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
        """Query with a short timeout. On timeout: clear the interface and return None."""
        old = self.inst.timeout
        self.inst.timeout = timeout_ms
        try:
            return self.query(cmd)
        except pyvisa.errors.VisaIOError:
            if self.verbose:
                print("<< (no reply)")
            try:
                self.inst.clear()
            except Exception:
                pass
            return None
        finally:
            self.inst.timeout = old

    def opc(self, wait_s=1.0):
        """
        Wait for a command to finish. Tested 2026-12-02: the MS2036C (FW 4.70) does not
        know *OPC? or :SYSTem:ERRor? (no reply). According to the manual only *IDN? and
        *RST are supported. Therefore just a fixed pause.
        """
        time.sleep(wait_s)
        return None

    def check_errors(self):
        """
        The instrument has no queryable error queue (:SYSTem:ERRor? gives no reply).
        Substitute: check whether it still answers *IDN?.
        """
        return [] if self.try_query("*IDN?", 3000) is not None else ["instrument no longer responds"]

    def idn(self):
        return self.query("*IDN?")

    # ------------------------------------------------------------ Modes
    def modes(self):
        """Tested: list of operating modes."""
        return self.query(":INSTrument:CATalog:FULL?")

    def mode(self):
        """Tested: :INSTrument:SELect? -> SPA or MWVNA. Resynchronizes on an implausible reply."""
        for _ in range(3):
            ans = self.query(":INSTrument:SELect?").strip('"')
            if ans and "," not in ans and len(ans) < 20:
                return ans
            self.sync()
        raise RuntimeError(f"Implausible mode reply from instrument: {ans!r}")

    def mode_catalog(self):
        """
        Tested: :INSTrument:CATalog:FULL? -> "SPA"1,"HI_PM"10,"MWVNA"26
        Returns {"SPA": 1, "HI_PM": 10, "MWVNA": 26}.
        """
        import re
        for _ in range(3):
            cat = {m: int(n) for m, n in re.findall(r'"([^"]+)"\s*(\d+)', self.modes())}
            if cat:
                return cat
            self.sync()
        raise RuntimeError("Mode list (:INSTrument:CATalog:FULL?) is empty")

    def set_mode(self, name, timeout_s=60):
        """
        Select the operating mode. On the MS2036C: "SPA", "HI_PM", "MWVNA" (VNA is called MWVNA).
        :INSTrument:NSELect <number>. The switch takes 30 to 45 s and the instrument
        re-registers on USB, so the connection is reopened and the method waits up to
        timeout_s seconds until the instrument reports the new mode.
        """
        cat = self.mode_catalog()
        key = name.upper()
        if key == "VNA" and "MWVNA" in cat:
            key = "MWVNA"
        if key not in cat:
            raise ValueError(f"Unknown operating mode {name!r}. Available: {', '.join(cat)}")
        self.write(f":INSTrument:NSELect {cat[key]}")
        t0 = time.time()
        time.sleep(5)  # a mode change takes several seconds on the handheld
        # Observed: after switching, the old connection no longer answers but a new
        # one does. So reopen the connection.
        self.reconnect(wait_s=timeout_s)
        while time.time() - t0 < timeout_s + 30:
            cur = self.try_query(":INSTrument:SELect?", 3000)
            if cur and "," in cur:  # shifted reply -> resynchronize
                self.sync()
                continue
            if cur and cur.strip('"').upper() == key:
                return cur
            time.sleep(2)
        raise TimeoutError(f"Instrument does not report mode {key} after {timeout_s} s. "
                           "Please check the display or switch on the instrument.")

    # ------------------------------------------------------------ Sweep
    def single_sweep(self, wait_s=3.0):
        """
        Trigger a single sweep (tested). Since *OPC? is missing, a fixed time is waited.
        """
        self.write(":INITiate:CONTinuous OFF")
        self.write(":INITiate:IMMediate")
        self.opc(wait_s)

    def continuous(self, on=True):
        self.write(f":INITiate:CONTinuous {'ON' if on else 'OFF'}")

    # ------------------------------------------------------------ VNA
    def vna_setup(self, start=None, stop=None, points=None, param=None, ifbw=None, trace=1):
        """
        Basic VNA settings. Frequencies in Hz. Setting and reading back is tested
        (STARt, STOP, SWEep:POINts, SWEep:IFBW, TRACe1:SPARams).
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
        Reads the measured trace (tested 2026-12-02 in MWVNA mode).
        raw=False -> :CALCulate1:DATA? FDATa  (formatted as on screen, e.g. LMAG in dB)
        raw=True  -> :CALCulate1:DATA? SDATa  (complex, alternating Re/Im)
        Frequencies come directly from the instrument: :SENSe:FREQuency:DATA?
        Returns (frequencies, values).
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
        """Tested: :CALCulate1:FORMat? -> e.g. LMAG."""
        return self.query(f":CALCulate{trace}:FORMat?")

    # ------------------------------------------------------------ SPA
    def spa_setup(self, start=None, stop=None, center=None, span=None, rbw=None, vbw=None, ref=None):
        """Basic spectrum analyzer settings (tested). Frequencies in Hz, ref in dBm."""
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
        """Tested (SPA): :TRACe:DATA? 1 -> ASCII block #4..., values in dBm."""
        self.write(":FORMat:DATA ASCii")
        start = float(self.query(":SENSe:FREQuency:STARt?"))
        stop = float(self.query(":SENSe:FREQuency:STOP?"))
        txt = self.query(f":TRACe:DATA? {trace}")
        vals = _parse_numbers(txt)
        return _linspace(start, stop, len(vals)), vals

    # ------------------------------------------------------------ SPA: settings (instrument terms)
    # Commands from the Anritsu programming manual MS20xxB (10450-00031, ch. 6), [HB-B].
    # All set and read back successfully on the MS2036C (test_settings_live.py, 2026-12-02).
    SPA_SETTINGS = {
        # Name (as on the instrument) : (query/set command, type)
        "Center Freq":    (":SENSe:FREQuency:CENTer", float),
        "Span":           (":SENSe:FREQuency:SPAN", float),
        "Start Freq":     (":SENSe:FREQuency:STARt", float),     # tested
        "Stop Freq":      (":SENSe:FREQuency:STOP", float),      # tested
        "Reference Level": (":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel", float),
        "Scale":          (":DISPlay:WINDow:TRACe:Y:SCALe:PDIVision", float),
        "Atten Lvl":      (":SENSe:POWer:RF:ATTenuation", float),
        "Auto Atten":     (":SENSe:POWer:RF:ATTenuation:AUTO", bool),
        "Pre Amp":        (":SENSe:POWer:RF:GAIN:STATe", bool),
        "RBW":            (":SENSe:BANDwidth:RESolution", float),  # tested
        "Auto RBW":       (":SENSe:BANDwidth:RESolution:AUTO", bool),
        "VBW":            (":SENSe:BANDwidth:VIDeo", float),
        "Auto VBW":       (":SENSe:BANDwidth:VIDeo:AUTO", bool),
        "Detection":      (":SENSe:DETector:FUNCtion", str),     # POS|RMS|NEG|SAMP
        "# of Averages":  (":SENSe:AVERage:COUNt", int),        # tested; switches Trace A to Average!
        "Continuous":     (":INITiate:CONTinuous", bool),         # tested
    }

    def spa_get_settings(self):
        """Reads all SPA settings. Queries without a reply are missing from the result."""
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
        """Sets an SPA setting by its instrument term, e.g. spa_set("RBW", 30e3)."""
        cmd, typ = self.SPA_SETTINGS[name]
        if typ is bool:
            value = "ON" if value else "OFF"
        self.write(f"{cmd} {value}")

    # ------------------------------------------------------------ SPA: Trace A/B/C
    # Trace A = 1, B = 2, C = 3. Commands [HB-B], tested on the MS2036C (test_trace_live.py).
    TRACE_OPS = {
        1: ["NORMal", "MAXHold", "MINHold", "AVERage"],   # Normal->A, Max Hold->A, Min Hold->A, Average->A
        2: ["MAXHold", "MINHold"],                        # Max Hold->B, Min Hold->B
        3: ["MAXHold", "MINHold", "A-B", "B-A"],          # Max Hold->C, Min Hold->C, A-B->C, B-A->C
    }

    def trace_state(self, n):
        """State of trace n (1=A, 2=B, 3=C): View/Blank, Write/Hold, Operation."""
        disp = self.try_query(f":TRACe{n}:DISPlay:STATe?", 3000)
        wr = self.try_query(f":TRACe{n}:WRITe:STATe?", 3000)
        op = self.try_query(f":TRACe{n}:OPERation?", 3000)
        return {
            "view": None if disp is None else disp.strip('"') in ("1", "ON"),
            "write": None if wr is None else wr.strip('"') in ("1", "ON"),
            "operation": None if op is None else op.strip('"'),
        }

    def trace_view(self, n, on=True):
        """View (on) or Blank (off) for trace n. Also makes the trace active."""
        self.write(f":TRACe{n}:DISPlay:STATe {'ON' if on else 'OFF'}")

    def trace_write(self, n, on=True):
        """Write (on) or Hold (off) for trace n."""
        self.write(f":TRACe{n}:WRITe:STATe {'ON' if on else 'OFF'}")

    def trace_operation(self, n, op):
        """Trace operation, e.g. trace_operation(1, "MAXHold") = Max Hold->A."""
        self.write(f":TRACe{n}:OPERation {op}")

    def trace_copy(self, dst):
        """A->B (dst=2) or A->C (dst=3)."""
        self.write(f":TRACe:COPY TRACE1,TRACE{dst}")

    def trace_exchange(self):
        """B<->C."""
        self.write(":TRACe:EXCHange TRACE2,TRACE3")

    def trace_preamble(self, n=1):
        """Header data of a trace (CENTER_FREQ, RBW, TRACE_MODE ...) as dict."""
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

    # ------------------------------------------------------------ Files
    def set_storage(self, where="INTernal"):
        """[HB] :MMEMory:MSIS INTernal|USB - storage location for remote control."""
        self.write(f":MMEMory:MSIS {where}")

    def storage(self):
        """[HB] :MMEMory:MSIS? -> INT or USB."""
        return self.query(":MMEMory:MSIS?")

    def list_dir(self, directory="Internal"):
        """
        [HB] MMEM:DIR? "<directory>" - not recursive.
        Separate paths with "/", mind upper/lower case, internal starts with "Internal".
        Entries: name type timestamp(s since 1970) [size]
        Returns a list of dicts.
        """
        # Reply spans several lines (\r\n) -> read it raw (USBTMC delivers up to EOM)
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
        """[HB] :MMEMory:DATA? "<file.ext>" -> bytes. Max. about 512 kB (SPA mode: 256 kB)."""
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
        EXPERIMENTAL [ANN]: :MMEMory:DATA "<name>",#<block>
        The manual documents only the query (DATA?), not writing.
        check_errors() afterwards shows whether the instrument accepted the command.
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
        """[HB] :MMEMory:DELete "<file.ext>" (in the current storage location)."""
        self.write(f':MMEMory:DELete "{filename}"')
        self.opc()

    def copy_all(self, destination="USB"):
        """[HB] Copy everything from internal to USB (or back). Ends up on USB in folder 'usr'."""
        self.write(f":MMEMory:MSIS:DESTination {destination}")
        self.write(":MMEMory:MSIS:COPY")
        self.opc()

    def save_screenshot_on_device(self, name="screen"):
        """[HB] :MMEMory:STORe:JPEG "<name>" (without extension, .jpg is appended)."""
        self.write(f':MMEMory:STORe:JPEG "{name}"')
        time.sleep(2)  # no *OPC? here, it got no reply in the test
        return name + ".jpg"

    def wait_for_file(self, filename, directory="Internal", timeout_s=30):
        """Waits until the file appears in the directory and its size is stable."""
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
        raise TimeoutError(f"{filename} did not appear on the instrument within {timeout_s} s")

    # Variants for SPA mode, in case the standard command creates no file [ANN]
    SPA_JPEG_VARIANTS = [
        ':MMEMory:STORe:JPEG "{name}.jpg"',
        ':MMEMory:STORe:JPEG {name}',
        ':MMEM:STOR:JPEG "{name}"',
    ]

    def screenshot_bytes(self, keep_on_device=False):
        """
        Take a screenshot and return it as JPEG bytes.
        Tested: works in VNA (MWVNA), Power Meter (HI_PM) and SPA mode (about 8 s).
        If the standard command creates no file in SPA mode, other spellings are tried.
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
                raise RuntimeError("In SPA mode the instrument did not create a screenshot "
                                   "via remote control. It works in VNA and Power Meter mode.")
        data = self.read_file(devfile)
        if not keep_on_device:
            self.delete(devfile)
        return data

    def screenshot(self, local_path="screenshot.jpg", keep_on_device=False):
        """Take a screenshot and save it locally."""
        data = self.screenshot_bytes(keep_on_device)
        with open(local_path, "wb") as f:
            f.write(data)
        return local_path, len(data)

    def save_trace(self, name):
        """[HB] :MMEMory:STORe:TRACe 0,"<name>" (without extension; does NOT overwrite)."""
        self.write(f':MMEMory:STORe:TRACe 0,"{name}"')
        self.opc()

    def save_setup(self, name):
        """[HB] :MMEMory:STORe:STATe 0,"<name>" (without extension)."""
        self.write(f':MMEMory:STORe:STATe 0,"{name}"')
        self.opc()

    def load_setup(self, filename):
        """[HB] :MMEMory:LOAD:STATe 1,"<name>.stp"."""
        self.write(f':MMEMory:LOAD:STATe 1,"{filename}"')
        self.opc()

    def load_trace(self, filename, close_window=True):
        """[HB] :MMEMory:LOAD:TRACe 1,"<name>.<ext>" (instrument must be in the matching mode).
        Afterwards the instrument shows the selection window "Recall Spa Trace"; close_window closes
        it with :SYSTem:WINDow:CLOSe (manual p. 8-16, not yet confirmed on the instrument)."""
        self.write(f':MMEMory:LOAD:TRACe 1,"{filename}"')
        self.opc()
        if close_window:
            time.sleep(1.0)
            self.close_window()

    def close_window(self):
        """:SYSTem:WINDow:CLOSe - closes an open info/selection window (like Shift-Esc)."""
        self.write(":SYSTem:WINDow:CLOSe")


# ---------------------------------------------------------------- Helpers
def _parse_numbers(txt):
    txt = txt.strip()
    if txt.startswith("#"):  # in case an ASCII block with header arrives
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
    # Parse from the right so names with spaces work
    try:
        if len(parts) >= 4 and parts[-1].isdigit() and parts[-2].isdigit():
            entry.update(name=" ".join(parts[:-3]), type=parts[-3],
                         time=int(parts[-2]), size=int(parts[-1]))
        elif len(parts) >= 3 and parts[-1].isdigit():
            entry.update(name=" ".join(parts[:-2]), type=parts[-2], time=int(parts[-1]))
    except ValueError:
        pass
    # Tested: type is the file extension (e.g. "mna", "spa", "jpg") or "DIR"
    t = entry["type"]
    entry["is_dir"] = t.upper() == "DIR"
    entry["file"] = entry["name"] if (entry["is_dir"] or not t) else f"{entry['name']}.{t}"
    return entry


def write_csv(path, freqs, vals, header=("Frequency_Hz", "Value")):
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
    Reads an Anritsu measurement file (.spa etc., text with sections "# Begin TRACE A Data"
    and lines "P_n=<value> , <freq> MHz"). data: bytes or str.
    Returns: {"header": {...}, "setup": {...Trace A setup...}, "traces": {"A": (f_Hz, values), ...}}
    Tested 2026-12-02 with an .spa file from the MS2036C (Trace A and B, 551 points each).
    Background: after :MMEMory:LOAD:TRACe the instrument displays the trace, but SCPI
    (:TRACe:DATA?) keeps returning the live trace. Therefore the file itself is read.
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
    Saves traces as an Excel file (.xlsx, needs: pip install openpyxl).
    traces : {name: (freqs_Hz, values, unit)}  -> sheet "Traces" with chart
    info   : {key: value}                       -> sheet "Info" (instrument, mode, settings)
    records: [(datetime, {name: (freqs, values, unit)}), ...] from Auto Read
             -> one sheet "Rec <name>" per trace (one column per read) and sheet "Rec Peaks"
    markers: [(marker, trace, freq_MHz, value), ...] -> sheet "Markers"
    """
    try:
        from openpyxl import Workbook
        from openpyxl.chart import ScatterChart, Reference, Series
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("For Excel export please install:  pip install openpyxl") from exc
    bold = Font(bold=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Traces"
    names = list(traces)

    def _real(v):
        return abs(v) if isinstance(v, complex) else v

    # Columns: Frequency [MHz] | value ... ; traces with the same frequency grid share one column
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
        col += 2  # empty column between groups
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
    """Reads the traces of the current mode: {name: (f, y, unit)}."""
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
            raise RuntimeError(f"Mode {m}: no traces readable")
    return out


def list_resources(backend=""):
    rm = pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager()
    try:
        return rm.list_resources()
    finally:
        rm.close()


# ---------------------------------------------------------------- CLI
def _cli():
    p = argparse.ArgumentParser(description="Anritsu MS2036C remote control (PyVISA)")
    p.add_argument("--addr", default=DEFAULT_ADDRESS, help="VISA address")
    p.add_argument("--timeout", type=int, default=20000, help="Timeout in ms")
    p.add_argument("--backend", default="", help='VISA backend, e.g. "@py" for pyvisa-py')
    p.add_argument("-v", "--verbose", action="store_true", help="show SCPI traffic")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="list VISA instruments on this PC")
    sub.add_parser("idn", help="query *IDN?")
    sub.add_parser("modes", help="available operating modes")
    m = sub.add_parser("mode", help="query/set operating mode")
    m.add_argument("name", nargs="?")

    v = sub.add_parser("vna", help="set up VNA, sweep, read trace")
    v.add_argument("--start", type=float)
    v.add_argument("--stop", type=float)
    v.add_argument("--points", type=int)
    v.add_argument("--ifbw", type=float)
    v.add_argument("--param", help="S11, S21, S12, S22")
    v.add_argument("--trace", type=int, default=1)
    v.add_argument("--raw", action="store_true", help="complex data (Re/Im) instead of formatted")
    v.add_argument("--csv", help="CSV file")
    v.add_argument("--xlsx", help="Excel file (.xlsx)")
    v.add_argument("--no-sweep", action="store_true", help="do not trigger a single sweep")

    s = sub.add_parser("spa", help="set up spectrum analyzer, read trace")
    for a in ("--start", "--stop", "--center", "--span", "--rbw", "--vbw", "--ref"):
        s.add_argument(a, type=float)
    s.add_argument("--trace", type=int, default=1)
    s.add_argument("--csv")
    s.add_argument("--xlsx", help="Excel file (.xlsx)")
    s.add_argument("--no-sweep", action="store_true")

    mo = sub.add_parser("monitor", help="read traces repeatedly and save as Excel")
    mo.add_argument("--interval", type=float, default=5.0, help="seconds between reads")
    mo.add_argument("--count", type=int, default=0, help="number of reads (0 = until Ctrl+C)")
    mo.add_argument("--traces", default="1", help="trace numbers, e.g. 1,2,3 (SPA: 1=A 2=B 3=C)")
    mo.add_argument("--sweep", action="store_true", help="single sweep before each read")
    mo.add_argument("--xlsx", default=None, help="Excel file (default: monitor_DATE.xlsx)")

    sc = sub.add_parser("screenshot", help="fetch screenshot as JPG")
    sc.add_argument("file", nargs="?", default="screenshot.jpg")
    sc.add_argument("--keep", action="store_true", help="keep the JPG on the instrument")

    for name, hlp in (("ls", "list files"), ("get", "download a file"),
                      ("put", "upload a file (experimental)"), ("rm", "delete a file")):
        x = sub.add_parser(name, help=hlp)
        x.add_argument("--usb", action="store_true", help="USB stick instead of internal memory")
        if name == "ls":
            x.add_argument("dir", nargs="?", help='directory, e.g. "Internal" or "Internal/usr"')
        elif name == "get":
            x.add_argument("remote")
            x.add_argument("local", nargs="?")
        elif name == "put":
            x.add_argument("local")
            x.add_argument("remote", nargs="?")
        else:
            x.add_argument("remote")
            x.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")

    st = sub.add_parser("save", help="save measurement/setup on the instrument")
    st.add_argument("what", choices=["trace", "setup"])
    st.add_argument("name", help="name without extension")
    ld = sub.add_parser("load", help="load measurement/setup on the instrument")
    ld.add_argument("what", choices=["trace", "setup"])
    ld.add_argument("name", help="name with extension, e.g. test.stp")

    cp = sub.add_parser("copyall", help="copy all files internal->USB (or USB->internal)")
    cp.add_argument("dest", choices=["USB", "INTernal"])

    sub.add_parser("probe", help="test which query commands the instrument understands (changes nothing)")
    q = sub.add_parser("scpi", help="send any SCPI command")
    q.add_argument("command")
    sub.add_parser("shell", help="interactive SCPI console")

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
                print(f"Excel saved: {a.xlsx}")
        elif a.cmd == "spa":
            dev.spa_setup(a.start, a.stop, a.center, a.span, a.rbw, a.vbw, a.ref)
            if not a.no_sweep:
                dev.single_sweep()
            f, y = dev.spa_read(a.trace)
            _out(f, y, a.csv, ("Frequency_Hz", "Level_dBm"))
            if a.xlsx:
                write_xlsx(a.xlsx, {f"Trace {'ABC'[a.trace - 1]}": (f, y, "dBm")},
                           {"Instrument": dev.idn(), "Mode": "Spectrum"})
                print(f"Excel saved: {a.xlsx}")
        elif a.cmd == "monitor":
            path = a.xlsx or f"monitor_{_dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
            nums = [int(x) for x in a.traces.split(",") if x.strip()]
            m = dev.mode().upper()
            records = []
            print(f"Mode {m}, traces {nums}, every {a.interval} s. Stop with Ctrl+C.")
            cont = (dev.try_query(":INITiate:CONTinuous?") or "").strip('"')
            if cont in ("0", "OFF") and not a.sweep:
                print("Note: instrument is on Hold (Continuous off). Without --sweep every read "
                      "returns the same trace.")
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
                print("Stopped.")
            if records:
                write_xlsx(path, records[-1][1], {"Instrument": dev.idn(), "Mode": m,
                                                  "Reads": len(records), "Interval [s]": a.interval},
                           records)
                print(f"{len(records)} reads saved to {path}")
        elif a.cmd == "screenshot":
            path, size = dev.screenshot(a.file, a.keep)
            print(f"Saved: {path} ({size} bytes)")
        elif a.cmd in ("ls", "get", "put", "rm"):
            dev.set_storage("USB" if a.usb else "INTernal")
            if a.cmd == "ls":
                d = a.dir or ("USB" if a.usb else "Internal")  # [ANN] root name for USB
                for e in dev.list_dir(d):
                    t = (_dt.datetime.fromtimestamp(e["time"]).strftime("%Y-%m-%d %H:%M")
                         if e["time"] else "")
                    size = "" if e["size"] is None else e["size"]
                    name = e["file"] + ("/" if e["is_dir"] else "")
                    print(f"{name:<44} {t:<16} {size:>10}")
            elif a.cmd == "get":
                path, size = dev.download(a.remote, a.local)
                print(f"Saved: {path} ({size} bytes)")
            elif a.cmd == "put":
                n = dev.upload(a.local, a.remote)
                print(f"{n} bytes sent. Instrument errors: {dev.check_errors() or 'none'}")
            else:
                if not a.yes and input(f'Really delete "{a.remote}"? (y/n) ').lower() != "y":
                    print("Cancelled.")
                    return
                dev.delete(a.remote)
                print("Deleted.")
        elif a.cmd == "save":
            (dev.save_trace if a.what == "trace" else dev.save_setup)(a.name)
            print("Saved.")
        elif a.cmd == "load":
            (dev.load_trace if a.what == "trace" else dev.load_setup)(a.name)
            print("Loaded.")
        elif a.cmd == "copyall":
            dev.copy_all(a.dest)
            print("Copied.")
        elif a.cmd == "probe":
            for c in PROBE_QUERIES:
                ans = dev.try_query(c, 3000)
                shown = "-- no reply --" if ans is None else (ans[:90] + ("..." if len(ans) > 90 else ""))
                print(f"{c:<40} {shown}")
        elif a.cmd == "scpi":
            _run_scpi(dev, a.command)
        elif a.cmd == "shell":
            print("SCPI console. Commands containing '?' are queried. Quit with 'exit'.")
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
                        print("Error:", exc)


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
            print("Instrument error:", errs)


def _out(f, y, path, header=("Frequency_Hz", "Value")):
    if path:
        write_csv(path, f, y, header)
        print(f"{len(y)} points saved to {path}")
    else:
        for fr, v in list(zip(f, y))[:10]:
            print(f"{fr:>14.0f}  {v}")
        if len(y) > 10:
            print(f"... ({len(y)} points, save with --csv)")


if __name__ == "__main__":
    _cli()
