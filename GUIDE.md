# Anritsu MS2036C – Remote Control with Python (Guide)

Program: `m2036c.py` (tested on the instrument) and user interface `m2036c_gui.py`
VISA address: `USB0::0x0B5B::0xFFF9::SERIALNUMBER::0::INSTR`

> **Adjust this:** The address contains the instrument's serial number. Run `python m2036c.py list` to show your own address and enter it as `DEFAULT_ADDRESS` in `m2036c.py`, or pass `--addr "USB0::…"` on every call. In the user interface, "Search" finds the instrument.

German version: [ANLEITUNG.md](ANLEITUNG.md)

## 1. Installation (Windows)

1. Install **Python 3.9 or newer** from python.org (tick "Add Python to PATH").
2. Install a **VISA driver**; one of these is enough:
   - NI-VISA (ni.com, free, "NI-VISA Runtime" is sufficient) **or**
   - Keysight IO Libraries Suite.
   If a VISA is already installed (e.g. because `list` already shows the address), skip this step.
3. Install the Python packages (command prompt):
   ```
   pip install -r requirements.txt
   ```
   Without NI/Keysight, `pip install pyvisa-py pyusb libusb-package` also works; then pass `--backend @py` on every call. On Windows, NI-VISA is the more reliable choice.
4. Connect the instrument via USB, switch it on, then test:
   ```
   python m2036c.py list
   python m2036c.py idn
   ```
   `idn` should return something like `Anritsu,MS2036C/19,<serial number>,4.70`.

## 2. Commands

| Task | Command |
|---|---|
| List operating modes | `python m2036c.py modes` |
| Query / switch mode | `python m2036c.py mode`, or `mode MWVNA` (VNA), `mode SPA` |
| Probe commands (changes nothing) | `python m2036c.py probe` |
| VNA measurement as CSV | `python m2036c.py vna --start 1e6 --stop 6e9 --points 401 --param S11 --csv s11.csv` |
| VNA complex (Re/Im) | `python m2036c.py vna --raw --csv s11_complex.csv` |
| Spectrum as CSV | `python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spectrum.csv` |
| Screenshot | `python m2036c.py screenshot screen.jpg` |
| List internal files | `python m2036c.py ls` (subfolder: `ls "Internal/usr"`) |
| Files on USB stick | `python m2036c.py ls --usb` |
| Download a file | `python m2036c.py get "measurement.spa" C:\Data\measurement.spa` |
| Upload a file | `python m2036c.py put setup.stp` (experimental, see below) |
| Delete a file | `python m2036c.py rm "measurement.spa"` (asks first) |
| Save measurement/setup on the instrument | `python m2036c.py save trace test1` / `save setup mysetup` |
| Load a setup | `python m2036c.py load setup mysetup.stp` |
| Copy everything internal → USB | `python m2036c.py copyall USB` |
| Read traces repeatedly → Excel | `python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --sweep --xlsx log.xlsx` |
| Single measurement as Excel | `python m2036c.py spa --xlsx spectrum.xlsx` or `vna --xlsx s11.xlsx` |
| Any SCPI command | `python m2036c.py scpi ":SENSe:FREQuency:STARt?"` |
| Interactive console | `python m2036c.py shell` |

`-v` shows all SCPI traffic, e.g. `python m2036c.py -v idn`. This helps with troubleshooting.

Frequencies are given in Hz (`1e6` = 1 MHz). CSV files use `;` as separator so they open directly in a German Excel.

## 3. Use as a library in your own scripts

```python
from m2036c import M2036C, write_csv, write_xlsx

with M2036C() as vna:
    print(vna.idn())
    vna.set_mode("MWVNA")
    vna.vna_setup(start=1e6, stop=3e9, points=201, param="S11")
    vna.single_sweep()
    f, y = vna.vna_read()
    write_csv("s11.csv", f, y)
    write_xlsx("s11.xlsx", {"Tr1 S11": (f, y, "dB")})
    vna.screenshot("s11.jpg")
```

## 4. Tested on the instrument (2026-12-02, MS2036C, firmware 4.70)

| Function | Status |
|---|---|
| `idn`, `modes`, `mode` (query) | works |
| `ls` (internal file list) | works |
| `get` (download file, `:MMEMory:DATA?`) | works |
| `spa` (read spectrum, `:TRACe:DATA? 1`) | works |
| `vna` (read VNA trace, `:CALCulate1:DATA? FDATa` / `SDATa`, frequencies via `:SENSe:FREQuency:DATA?`) | works |
| `screenshot` | works in VNA, SPA and Power Meter mode (about 8 s) |
| `mode MWVNA` / `mode SPA` (switching) | works, takes 30 to 45 s. The program reconnects automatically afterwards |
| `*OPC?`, `:SYSTem:ERRor?` | not supported by the instrument. The program waits fixed times instead |
| Changing settings (frequency, points, IFBW, S-parameter, format, RBW, VBW, ref level, single sweep) | works (set and read back) |
| Trace A/B/C (View/Blank, Write/Hold, Operation, A→B, B↔C), reading traces 1 to 3 | works |
| Auto Read / `monitor` with Excel export | works |
| `put` (upload), `ls --usb` | untested |

Important VNA mode commands: `:SENSe:SWEep:POINts?`, `:SENSe:SWEep:IFBW?`, `:SENSe:TRACe1:SPARams?` (S11 …), `:CALCulate1:FORMat?` (LMAG …), `:SENSe:TRACe:TOTal?`.

## 5. Diagnostics when something fails

```
python m2036c.py -v idn
python m2036c.py -v modes
python m2036c.py -v ls
python m2036c.py -v screenshot test.jpg
python m2036c.py -v vna --points 101 --csv test.csv
```

The verbose output (especially error messages) shows which command the instrument does not accept.

## 6. Common problems

- **`VI_ERROR_RSRC_NFOUND`**: check the address with `python m2036c.py list`; pass `--addr "USB0::…"` if needed.
- **Timeout**: for long sweeps set `--timeout 60000`.
- **File not found**: give the file name with extension, mind upper/lower case, run `ls` first. For USB add `--usb`.
- **Instrument stops responding**: press "Esc/Local" on the instrument or replug USB.

## 7. Graphical user interface (Qt6)

Required packages: `pyside6` and `openpyxl` (for Excel export), both in `requirements.txt`.
Start by double-clicking `start_gui.bat` or with `python m2036c_gui.py`.

- **Remembered settings**: On exit the interface saves address, timeout, window size, VNA inputs, checked traces, Auto Read values and the last used folder in `m2036c_gui.ini` next to the program and loads them on the next start. The file is not part of the repository. If the address is still the placeholder, the interface searches for instruments automatically on start. Delete the file to reset.
- **Appearance**: "Theme" at the top right switches between Light and Dark; the choice is saved.
- **Clipboard**: In the Screen tab, "Copy to Clipboard" (or Ctrl+C) copies the screenshot; "Copy Chart to Clipboard" on the left copies the chart.
- **Clock**: The programming manual (10580-00306L) has no command to set date/time. The clock can only be set on the instrument (Shift-8 System → System Options).
- **Connection**: The address is preset, "Search" lists all VISA instruments. "Connect" reads the identification and the available modes.
- **Mode**: Choose Spectrum, Power Meter or VNA and press "Set Mode" (takes 30 to 45 s). "Read Mode" shows the current mode.

The interface uses the instrument's own English terms (Center Freq, Span, RBW, Atten Lvl, Max Hold→B, A−B→C …).

- **Measurement / Spectrum**: "Get from Instrument" reads Freq/Span, Amplitude (Reference Level, Scale, Atten Lvl, Pre Amp), BW (RBW/VBW with Auto) and Detection. "Apply to Instrument" sends only the fields that were changed. The **Trace** block offers for Trace A, B and C, as on the instrument: View/Blank, Write/Hold and Operation (Normal→A, Max Hold→A, Min Hold→A, Average→A, Max/Min Hold→B, Max/Min Hold→C, A−B→C, B−A→C), plus # of Averages, A→B, A→C, B↔C. These commands are sent immediately. "Get State" reads the state again. Tested on the instrument: all trace commands and all settings. Notes: setting "# of Averages" switches Trace A to "Average→A" automatically. A mode change (Spectrum → VNA → Spectrum) resets the Spectrum settings on the instrument; to keep them, save a setup on the instrument first (`save setup name`) and load it afterwards.
- **Measurement**: shows only the functions of the current mode. Under "Read" or "Read Traces", choose which traces to fetch (VNA Tr1 to Tr4, Spectrum Trace A to C). All traces appear together in the chart and can be shown or hidden in the trace list. "Store as Reference" freezes the current traces as dashed lines. CSV saves all visible traces.
- **Auto Read**: reads the checked traces again at the set interval until "Stop Auto Read" or until the count under "Stop after" is reached ("endless" = no limit). If a measurement has not finished, the next tick is skipped. "Single Sweep before each read" (on by default) triggers a sweep before each read. This is required when the instrument is on Hold (Continuous off), otherwise every read returns the same frozen trace. It costs about 3 s per read. On the command line this is `--sweep`. "Record every read" records each read for Excel. Auto Read stops on an error or a mode change.
- **Save Traces as Excel**: saves an .xlsx file with the sheets *Traces* (visible traces with chart), *Markers* (active markers), *Info* (instrument, mode, settings) and, after Auto Read, *Rec Peaks* (time, maximum and its frequency per read) and *Rec Trace …* (one column per read).
- **Markers**: 4 markers (M1 to M4). Select a row, then click in the chart or use "Peak Search", "Min Search", "Next Peak Right/Left". The table shows the value and the frequency and value difference to M1. The markers are computed on the PC from the data read; the instrument's markers are not changed.
- **Show in Chart**: In the Files tab, select a measurement file (.spa) and press "Show in Chart" (or double-click). Its traces appear in the chart and nothing changes on the instrument. This is the recommended way.
- **Recall**: "Recall on Instrument" loads the file on the instrument. The instrument then opens the window "Recall Spa Trace" (Recall to trace A/B/C). The interface closes it with `:SYSTem:WINDow:CLOSe` (command from the programming manual, not yet confirmed on the instrument). If it stays open, press Esc on the instrument. The instrument loads and displays the file, but via SCPI it keeps returning the live trace (tested). Therefore the interface reads the file itself and shows its traces as "Recall <file> Trace A/B" in the chart; the other traces are hidden. "Open File …" under Traces shows .spa files stored on the PC the same way. A loaded setup (.stp), on the other hand, changes the live state; afterwards settings and traces are read again without a sweep.
- **Files**: The list is read automatically on connect, after a mode change and when switching Internal/USB (without an error message, e.g. if no USB stick is inserted). It lists internal memory or the USB stick; double-click opens a folder. Select several files to download or delete them.
- **Screen**: fetch, display and save a screenshot.
- **SCPI console**: send single commands; "Probe Commands" runs the `probe` test.
- The log at the bottom records every SCPI command with its reply.

## 8. Connection lost / instrument restarts

On a mode change and on a restart, the instrument re-registers on USB. The old connection becomes invalid; typical message: `VI_ERROR_SYSTEM_ERROR`. The program reopens the connection automatically after a mode change. In the interface, a lost connection brings up a "Reconnect?" prompt. After a restart, wait about 1 minute until the instrument has fully booted.

## 9. Automated tests

`python test_gui_live.py` drives the interface without a window: connect, file list, read a trace, screenshot, Auto Read and Excel export. With `--switch` it also switches mode and back. Results go to the `test_out` folder.

`python test_settings_live.py --both` and `python test_trace_live.py` test changing settings and the Trace A/B/C commands; both restore the previous state afterwards.
