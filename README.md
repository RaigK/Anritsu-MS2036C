# Anritsu MS2036C – Remote Control with Python

Remote control and file access for the Anritsu MS2036C (VNA Master + Spectrum Analyzer) over USB, using PyVISA/SCPI.
Tested on a real instrument with firmware 4.70 (MS2036C/19).

- **`m2036c.py`**: library and command line tool (switch modes, read VNA and spectrum traces, change settings, Trace A/B/C control, screenshots, list/download/delete files, automatic repeated reads with Excel export).
- **`m2036c_gui.py`**: Qt6 user interface using the instrument's own terms (Center Freq, RBW, Max Hold→B …), multiple traces, reference traces, 4 markers, Auto Read, Excel/CSV export, light and dark theme.
- **`test_*_live.py`**: automated tests against a real instrument (they restore any settings they change).

![User interface](docs/spectrum_trace_abc.png)

## Quick start (Windows)

```
pip install -r requirements.txt
python m2036c.py list
```

**Important:** the VISA address contains the instrument's serial number. Enter the address shown by `list` as `DEFAULT_ADDRESS` in `m2036c.py` (it holds a placeholder), or pass `--addr "USB0::…"` on every call. The GUI searches for the instrument on first start and remembers the address in `m2036c_gui.ini` (not part of the repository).

```
python m2036c.py idn
python m2036c_gui.py
```

A VISA driver is required (e.g. NI-VISA). The full guide with all commands and the test status is in [GUIDE.md](GUIDE.md) (German version: [ANLEITUNG.md](ANLEITUNG.md)).

## Examples

```
python m2036c.py mode MWVNA
python m2036c.py vna --start 1e6 --stop 3e9 --points 201 --param S11 --xlsx s11.xlsx
python m2036c.py spa --start 100e6 --stop 3e9 --rbw 100e3 --csv spectrum.csv
python m2036c.py monitor --interval 5 --count 60 --traces 1,2 --sweep --xlsx log.xlsx
python m2036c.py screenshot screen.jpg
```

## Use as a library

```python
from m2036c import M2036C, write_xlsx

with M2036C() as vna:
    print(vna.idn())
    vna.set_mode("MWVNA")
    vna.vna_setup(start=1e6, stop=3e9, points=201, param="S11")
    vna.single_sweep()
    f, y = vna.vna_read()
    write_xlsx("s11.xlsx", {"Tr1 S11": (f, y, "dB")})
```
