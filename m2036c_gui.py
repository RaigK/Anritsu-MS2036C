#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
m2036c_gui.py - Qt6-Oberflaeche (PySide6) fuer den Anritsu M2036C.
Benoetigt m2036c.py im selben Ordner.

Installation:  pip install pyside6 pyvisa
Start:         python m2036c_gui.py
"""

import os
import sys
import threading
import time
import traceback
import datetime as _dt

from PySide6.QtCore import Qt, QObject, QRunnable, QThreadPool, Signal, QPointF, QTimer, QSettings
from PySide6.QtGui import QPixmap, QFont, QPainter, QColor, QImage
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QTabWidget, QGroupBox, QDoubleSpinBox,
    QSpinBox, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
    QPlainTextEdit, QDockWidget, QScrollArea, QAbstractItemView, QCheckBox,
    QSplitter, QListWidget, QListWidgetItem,
)
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QScatterSeries, QValueAxis

import m2036c
from m2036c import M2036C, DEFAULT_ADDRESS, write_csv, write_xlsx, parse_trace_file, list_resources  # noqa: F401


# Anzeigenamen der Geraetemodi
MODE_NAMES = {"SPA": "Spectrum", "MWVNA": "VNA", "HI_PM": "Power Meter"}
MARKER_COLORS = ["#d62728", "#2ca02c", "#9467bd", "#ff7f0e"]
FORMAT_UNITS = {"LMAG": "dB", "PHAS": "°", "PHASE": "°", "SWR": "VSWR", "|S| DB": "dB"}


def mode_name(code):
    code = (code or "").strip('"').upper()
    return MODE_NAMES.get(code, code)


class MarkerChartView(QChartView):
    """Diagramm, das einen Klick als Frequenz (MHz) meldet."""

    def __init__(self, chart, on_click):
        super().__init__(chart)
        self._on_click = on_click

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.chart().series():
            pos = self.chart().mapToValue(ev.position(), self.chart().series()[0])
            self._on_click(pos.x())
        super().mousePressEvent(ev)


# ------------------------------------------------------------------ Hintergrund-Jobs
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class Job(QRunnable):
    """Fuehrt eine Funktion im Hintergrund aus, damit die Oberflaeche nicht einfriert."""

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw
        self.signals = _Signals()
        self.setAutoDelete(False)  # Signale muessen den Job ueberleben

    def run(self):
        try:
            res = self.fn(*self.args, **self.kw)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, (RuntimeError, TimeoutError, ValueError, ConnectionError)):
                self.signals.failed.emit(str(exc))  # verstaendliche Meldung ohne Traceback
            else:
                self.signals.failed.emit(f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}")
        else:
            self.signals.done.emit(res)


class LogBridge(QObject):
    line = Signal(str)


class GuiDevice(M2036C):
    """M2036C mit Sperre (nur ein Befehl gleichzeitig) und Protokoll in die Oberflaeche."""

    def __init__(self, address, timeout_ms, backend, log):
        self._log = log
        self.lock = threading.RLock()
        super().__init__(address, timeout_ms, backend, verbose=False)

    def write(self, cmd):
        self._log(f">> {cmd}")
        with self.lock:
            self.inst.write(cmd)

    def query(self, cmd):
        self._log(f">> {cmd}")
        with self.lock:
            ans = self.inst.query(cmd).strip()
        if len(ans) >= 2 and ans[0] == '"' and ans[-1] == '"' and ans.count('"') == 2:
            ans = ans[1:-1]
        self._log("<< " + (ans[:300] + " ..." if len(ans) > 300 else ans))
        return ans

    def query_block(self, cmd):
        self._log(f">> {cmd}  (binaer)")
        with self.lock:
            data = super().query_block(cmd)
        self._log(f"<< {len(data)} Bytes")
        return data


# ------------------------------------------------------------------ Hauptfenster
# ---------------------------------------------------------------- Aussehen
THEMES = {
    "Light": dict(bg="#f3f5f8", panel="#ffffff", border="#d9dee5", text="#1f2933", muted="#66727f",
                  accent="#0a7ea4", accent_hover="#086a8a", accent_text="#ffffff", input="#ffffff",
                  sel="#d6eef6", head="#eef1f5", chart="#ffffff", grid="#e6e9ee"),
    "Dark": dict(bg="#1b1f24", panel="#242a31", border="#363e48", text="#e3e8ee", muted="#9aa5b1",
                 accent="#2bb3d9", accent_hover="#46c3e5", accent_text="#0d1418", input="#1e2329",
                 sel="#21485a", head="#2b323a", chart="#242a31", grid="#363e48"),
}


def build_qss(t):
    return f"""
    QWidget {{ background: {t['bg']}; color: {t['text']}; font-size: 10pt; }}
    QMainWindow, QDockWidget {{ background: {t['bg']}; }}
    QGroupBox {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px;
                margin-top: 14px; padding: 8px 6px 6px 6px; font-weight: 600; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {t['muted']}; }}
    QGroupBox QGroupBox {{ background: {t['panel']}; border-radius: 6px; }}
    QGroupBox QWidget {{ background: transparent; font-weight: 400; }}
    QLabel {{ background: transparent; }}
    QPushButton {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 6px;
                  padding: 5px 12px; }}
    QPushButton:hover {{ border-color: {t['accent']}; color: {t['accent']}; }}
    QPushButton:pressed {{ background: {t['sel']}; }}
    QPushButton:disabled {{ color: {t['muted']}; border-color: {t['border']}; }}
    QPushButton[primary="true"] {{ background: {t['accent']}; color: {t['accent_text']};
                                  border: 1px solid {t['accent']}; font-weight: 600; }}
    QPushButton[primary="true"]:hover {{ background: {t['accent_hover']}; color: {t['accent_text']}; }}
    QPushButton[primary="true"]:checked {{ background: #d9534f; border-color: #d9534f; color: #ffffff; }}
    QPushButton[primary="true"]:disabled {{ background: {t['border']}; border-color: {t['border']};
                                           color: {t['muted']}; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['input']}; border: 1px solid {t['border']};
                  border-radius: 5px; padding: 3px 6px; min-height: 20px; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {t['accent']}; }}
    QComboBox QAbstractItemView {{ background: {t['input']}; selection-background-color: {t['sel']};
                                   selection-color: {t['text']}; }}
    QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 8px; top: -1px; background: {t['bg']}; }}
    QTabBar::tab {{ background: transparent; padding: 7px 16px; border: none;
                   border-bottom: 2px solid transparent; color: {t['muted']}; }}
    QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; font-weight: 600; }}
    QTabBar::tab:hover {{ color: {t['text']}; }}
    QTableWidget, QListWidget, QPlainTextEdit {{ background: {t['panel']}; border: 1px solid {t['border']};
                  border-radius: 6px; gridline-color: {t['grid']}; selection-background-color: {t['sel']};
                  selection-color: {t['text']}; }}
    QHeaderView::section {{ background: {t['head']}; border: none; border-bottom: 1px solid {t['border']};
                           padding: 4px; font-weight: 600; color: {t['muted']}; }}
    QTableCornerButton::section {{ background: {t['head']}; border: none; }}
    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 30px; }}
    QStatusBar {{ background: {t['panel']}; border-top: 1px solid {t['border']}; color: {t['muted']}; }}
    QDockWidget::title {{ background: {t['head']}; padding: 4px 8px; }}
    QSplitter::handle {{ background: {t['bg']}; }}
    QCheckBox {{ spacing: 6px; }}
    QCheckBox::indicator, QListWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {t['muted']};
                  border-radius: 4px; background: {t['input']}; }}
    QCheckBox::indicator:hover, QListWidget::indicator:hover {{ border-color: {t['accent']}; }}
    QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {t['accent']};
                  border-color: {t['accent']}; image: none; }}
    QCheckBox::indicator:disabled {{ background: {t['border']}; border-color: {t['border']}; }}
    QToolTip {{ background: {t['panel']}; color: {t['text']}; border: 1px solid {t['border']}; }}
    """


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Anritsu M2036C – Remote Control")
        self.resize(1150, 780)
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(1)  # Befehle strikt nacheinander
        self.dev = None
        self._busy = 0
        self._jobs = set()

        self.bridge = LogBridge()
        self.bridge.line.connect(self._append_log)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(self._build_connection_bar())
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_measure_tab(), "Measurement")
        self.tabs.addTab(self._build_files_tab(), "Files")
        self.tabs.addTab(self._build_screen_tab(), "Screen")
        self.tabs.addTab(self._build_console_tab(), "SCPI Console")
        lay.addWidget(self.tabs)
        self.setCentralWidget(central)

        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setFont(QFont("Consolas", 9))
        dock = QDockWidget("Log (SCPI traffic)", self)
        dock.setWidget(self.log_view)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        self.resizeDocks([dock], [110], Qt.Vertical)

        self.statusBar().showMessage("Not connected")
        self._set_connected(False)
        self._last_dir = ""
        self._theme = THEMES["Light"]
        self.load_settings()
        self.apply_theme(self.theme_box.currentText())
        if "SERIENNUMMER" in self.addr.currentText():
            QTimer.singleShot(300, self.scan)  # noch keine eigene Adresse -> Geraete suchen

    # ---------------------------------------------------------- Einstellungen (lokal)
    # Gespeichert in m2036c_gui.ini neben dem Programm (per .gitignore nicht im Repository).
    SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "m2036c_gui.ini")

    def _persist_widgets(self):
        w = {"conn/timeout": self.timeout,
             "vna/start": self.v_start, "vna/stop": self.v_stop, "vna/points": self.v_points,
             "vna/ifbw": self.v_ifbw, "vna/trace": self.v_trace, "vna/complex": self.v_raw,
             "vna/send_settings": self.v_apply, "vna/single_sweep": self.v_sweep,
             "spa/single_sweep": self.s_sweep,
             "auto/interval": self.auto_int, "auto/count": self.auto_count,
             "auto/record": self.auto_rec, "auto/sweep": self.auto_sweep,
             "window/theme": self.theme_box}
        for i, c in enumerate(self.v_tr[0]):
            w[f"vna/read_tr{i + 1}"] = c
        for n, c in self.tr_ctl.items():
            w[f"spa/read_trace{'ABC'[n - 1]}"] = c["read"]
        return w

    def load_settings(self):
        st = QSettings(self.SETTINGS_FILE, QSettings.IniFormat)
        geo = st.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        recent = st.value("conn/recent", []) or []
        if isinstance(recent, str):
            recent = [recent]
        addr = st.value("conn/address", "")
        if recent or addr:
            self.addr.clear()
            items = [a for a in [addr] + list(recent) if a]
            self.addr.addItems(list(dict.fromkeys(items)) or [DEFAULT_ADDRESS])
            self.addr.setCurrentText(addr or items[0])
        for key, wid in self._persist_widgets().items():
            val = st.value(key)
            if val is None:
                continue
            try:
                if isinstance(wid, QCheckBox):
                    wid.setChecked(str(val).lower() in ("true", "1"))
                elif isinstance(wid, QComboBox):
                    wid.setCurrentText(str(val))
                elif isinstance(wid, QSpinBox):
                    wid.setValue(int(float(val)))
                else:
                    wid.setValue(float(val))
            except (TypeError, ValueError):
                pass
        self._last_dir = st.value("files/last_dir", "") or ""
        tab = st.value("window/tab")
        if tab is not None:
            self.tabs.setCurrentIndex(int(tab))

    def save_settings(self):
        st = QSettings(self.SETTINGS_FILE, QSettings.IniFormat)
        st.setValue("window/geometry", self.saveGeometry())
        st.setValue("window/tab", self.tabs.currentIndex())
        addr = self.addr.currentText().strip()
        st.setValue("conn/address", addr)
        items = [addr] + [self.addr.itemText(i) for i in range(self.addr.count())]
        st.setValue("conn/recent", [a for a in dict.fromkeys(items) if a and "SERIENNUMMER" not in a][:8])
        for key, wid in self._persist_widgets().items():
            if isinstance(wid, QCheckBox):
                st.setValue(key, wid.isChecked())
            elif isinstance(wid, QComboBox):
                st.setValue(key, wid.currentText())
            else:
                st.setValue(key, wid.value())
        st.setValue("files/last_dir", self._last_dir)
        st.sync()

    def _save_path(self, title, name, filt):
        """Datei-Dialog im zuletzt benutzten Ordner; merkt sich den Ordner."""
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._last_dir, name), filt)
        if path:
            self._last_dir = os.path.dirname(path)
        return path

    # ---------------------------------------------------------- Bausteine
    def _build_connection_bar(self):
        box = QGroupBox("Connection")
        g = QGridLayout(box)
        self.addr = QComboBox(editable=True)
        self.addr.addItem(DEFAULT_ADDRESS)
        self.addr.setMinimumWidth(420)
        btn_scan = QPushButton("Search")
        btn_scan.clicked.connect(self.scan)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.clicked.connect(self.toggle_connect)
        self.timeout = QSpinBox(minimum=1000, maximum=600000, singleStep=1000, value=20000, suffix=" ms")
        self.idn_label = QLabel("–")
        self.idn_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.mode_box = QComboBox()
        self.btn_mode = QPushButton("Set Mode")
        self.btn_mode_read = QPushButton("Read Mode")
        self.btn_mode_read.clicked.connect(self.read_mode)
        self.btn_mode.clicked.connect(self.set_mode)

        g.addWidget(QLabel("VISA address:"), 0, 0)
        g.addWidget(self.addr, 0, 1)
        g.addWidget(btn_scan, 0, 2)
        g.addWidget(QLabel("Timeout:"), 0, 3)
        g.addWidget(self.timeout, 0, 4)
        g.addWidget(self.btn_connect, 0, 5)
        g.addWidget(QLabel("Instrument:"), 1, 0)
        g.addWidget(self.idn_label, 1, 1)
        g.addWidget(QLabel("Mode:"), 1, 3)
        g.addWidget(self.mode_box, 1, 4)
        g.addWidget(self.btn_mode, 1, 5)
        g.addWidget(self.btn_mode_read, 1, 6)
        self.theme_box = QComboBox()
        self.theme_box.addItems(list(THEMES))
        self.theme_box.currentTextChanged.connect(self.apply_theme)
        g.addWidget(QLabel("Theme:"), 0, 7)
        g.addWidget(self.theme_box, 0, 8)
        g.setColumnStretch(1, 1)
        self.btn_connect.setProperty("primary", True)
        return box

    def _freq_spin(self, value_mhz):
        s = QDoubleSpinBox(decimals=6, minimum=0.0, maximum=50000.0, value=value_mhz, suffix=" MHz")
        s.setSingleStep(1.0)
        return s

    def _build_measure_tab(self):
        w = QWidget()
        h = QHBoxLayout(w)

        left = QVBoxLayout()
        # ---- VNA
        vbox = QGroupBox("VNA")
        vg = QGridLayout(vbox)
        self.v_start = self._freq_spin(1.0)
        self.v_stop = self._freq_spin(6000.0)
        self.v_points = QSpinBox(minimum=2, maximum=4001, value=401)
        self.v_ifbw = QComboBox(editable=True)
        self.v_ifbw.addItems(["", "10", "100", "1000", "10000", "100000"])
        self.v_param = QComboBox()
        self.v_param.addItems(["", "S11", "S21", "S12", "S22"])
        self.v_trace = QSpinBox(minimum=1, maximum=4, value=1)
        self.v_raw = QCheckBox("Complex (Re/Im)")
        for r, (lbl, wid) in enumerate([("Start Freq", self.v_start), ("Stop Freq", self.v_stop),
                                        ("Data Points", self.v_points), ("IFBW [Hz]", self.v_ifbw),
                                        ("S-Parameter", self.v_param), ("… for Trace", self.v_trace)]):
            vg.addWidget(QLabel(lbl), r, 0)
            vg.addWidget(wid, r, 1)
        vg.addWidget(QLabel("Read Traces"), 6, 0)
        self.v_tr = self._trace_checks(4)
        vg.addLayout(self.v_tr[1], 6, 1)
        vg.addWidget(self.v_raw, 7, 0, 1, 2)
        self.v_apply = QCheckBox("Send settings")
        self.v_apply.setChecked(False)  # erst nur lesen, nichts am Geraet verstellen
        self.v_sweep = QCheckBox("Single Sweep before reading")
        self.v_sweep.setChecked(False)
        vg.addWidget(self.v_apply, 8, 0, 1, 2)
        vg.addWidget(self.v_sweep, 9, 0, 1, 2)
        b = QPushButton("Read Traces")
        b.setProperty("primary", True)
        b.clicked.connect(lambda: self.measure_vna())
        vg.addWidget(b, 10, 0, 1, 2)
        left.addWidget(vbox)

        # ---- Spectrum Analyzer (Begriffe wie am Geraet)
        sbox = QGroupBox("Spectrum Analyzer")
        sv = QVBoxLayout(sbox)
        self.spa_w = {}
        self._spa_dirty = set()

        def fspin(maxv=50000.0, dec=6, suffix=" MHz"):
            return QDoubleSpinBox(decimals=dec, minimum=0.0, maximum=maxv, suffix=suffix)

        def add_rows(title, rows):
            gb = QGroupBox(title)
            gl = QGridLayout(gb)
            gl.setContentsMargins(6, 4, 6, 4)
            for r, (name, wid, extra) in enumerate(rows):
                gl.addWidget(QLabel(name), r, 0)
                gl.addWidget(wid, r, 1)
                if extra is not None:
                    gl.addWidget(extra, r, 2)
                self.spa_w[name] = wid
                if extra is not None:
                    self.spa_w[extra.text()] = extra
            sv.addWidget(gb)

        rl = QDoubleSpinBox(decimals=1, minimum=-150, maximum=40, suffix=" dBm")
        scale = QDoubleSpinBox(decimals=1, minimum=1, maximum=15, suffix=" dB/div")
        att = QDoubleSpinBox(decimals=0, minimum=0, maximum=65, suffix=" dB")
        rbw = QDoubleSpinBox(decimals=0, minimum=1, maximum=10e6, suffix=" Hz")
        vbw = QDoubleSpinBox(decimals=0, minimum=1, maximum=10e6, suffix=" Hz")
        add_rows("Freq / Span", [("Center Freq", fspin(), None), ("Span", fspin(), None),
                                 ("Start Freq", fspin(), None), ("Stop Freq", fspin(), None)])
        add_rows("Amplitude", [("Reference Level", rl, None), ("Scale", scale, None),
                               ("Atten Lvl", att, QCheckBox("Auto Atten")),
                               ("Pre Amp", QCheckBox("On"), None)])
        add_rows("BW", [("RBW", rbw, QCheckBox("Auto RBW")), ("VBW", vbw, QCheckBox("Auto VBW"))])
        det = QComboBox()
        for txt, code in (("Peak", "POS"), ("RMS", "RMS"), ("Negative", "NEG"), ("Sample", "SAMP")):
            det.addItem(txt, code)
        add_rows("Sweep", [("Detection", det, None)])
        for name, wid in self.spa_w.items():
            sig = (wid.toggled if isinstance(wid, QCheckBox) else
                   wid.currentIndexChanged if isinstance(wid, QComboBox) else wid.valueChanged)
            sig.connect(lambda *_a, n=name: self._spa_dirty.add(n))
        bh = QHBoxLayout()
        b_get = QPushButton("Get from Instrument")
        b_get.clicked.connect(self.spa_get)
        b_set = QPushButton("Apply to Instrument")
        b_set.setToolTip("Sends only the fields you changed.")
        b_set.clicked.connect(self.spa_apply)
        bh.addWidget(b_get)
        bh.addWidget(b_set)
        sv.addLayout(bh)

        # ---- Trace A/B/C
        tb = QGroupBox("Trace")
        tg = QGridLayout(tb)
        tg.setContentsMargins(6, 4, 6, 4)
        tg.addWidget(QLabel(""), 0, 0)
        tg.addWidget(QLabel("View"), 0, 1)
        tg.addWidget(QLabel("Write/Hold"), 0, 2)
        tg.addWidget(QLabel("Operation"), 0, 3)
        tg.addWidget(QLabel("Read"), 0, 4)
        op_names = {1: [("Normal→A", "NORMal"), ("Max Hold→A", "MAXHold"), ("Min Hold→A", "MINHold"),
                        ("Average→A", "AVERage")],
                    2: [("—", ""), ("Max Hold→B", "MAXHold"), ("Min Hold→B", "MINHold")],
                    3: [("—", ""), ("Max Hold→C", "MAXHold"), ("Min Hold→C", "MINHold"),
                        ("A−B→C", "A-B"), ("B−A→C", "B-A")]}
        self.tr_ctl = {}
        for n, letter in ((1, "A"), (2, "B"), (3, "C")):
            view = QCheckBox()
            wr = QComboBox()
            wr.addItems(["Write", "Hold"])
            op = QComboBox()
            for txt, code in op_names[n]:
                op.addItem(txt, code)
            rd = QCheckBox()
            rd.setChecked(n == 1)
            view.toggled.connect(lambda on, n=n: self.trace_cmd(self.dev.trace_view, n, on))
            wr.currentIndexChanged.connect(
                lambda i, n=n: self.trace_cmd(self.dev.trace_write, n, i == 0))
            op.currentIndexChanged.connect(lambda _i, n=n: self._trace_op_changed(n))
            tg.addWidget(QLabel(f"Trace {letter}"), n, 0)
            tg.addWidget(view, n, 1)
            tg.addWidget(wr, n, 2)
            tg.addWidget(op, n, 3)
            tg.addWidget(rd, n, 4)
            self.tr_ctl[n] = dict(view=view, write=wr, op=op, read=rd)
        self.avg = QSpinBox(minimum=2, maximum=65535, value=10)
        self.avg.setKeyboardTracking(False)
        self.avg.valueChanged.connect(lambda v: self.trace_cmd(self.dev.spa_set, "# of Averages", v))
        tg.addWidget(QLabel("# of Averages"), 4, 0, 1, 2)
        tg.addWidget(self.avg, 4, 2, 1, 2)
        oh = QHBoxLayout()
        for txt, fn in (("A→B", lambda: self.trace_cmd(self.dev.trace_copy, 2)),
                        ("A→C", lambda: self.trace_cmd(self.dev.trace_copy, 3)),
                        ("B↔C", lambda: self.trace_cmd(self.dev.trace_exchange)),
                        ("Get State", self.trace_get)):
            bb = QPushButton(txt)
            bb.clicked.connect(fn)
            oh.addWidget(bb)
        tg.addLayout(oh, 5, 0, 1, 5)
        sv.addWidget(tb)

        self.s_sweep = QCheckBox("Single Sweep before reading")
        self.s_sweep.setChecked(False)
        sv.addWidget(self.s_sweep)
        b = QPushButton("Read Traces")
        b.setProperty("primary", True)
        b.clicked.connect(lambda: self.measure_spa())
        sv.addWidget(b)
        left.addWidget(sbox)
        self._populating = False

        # ---- Hinweis fuer Modi ohne Messfunktionen (z.B. Power Meter)
        self.other_box = QGroupBox("Current Mode")
        ol = QVBoxLayout(self.other_box)
        self.other_label = QLabel("")
        self.other_label.setWordWrap(True)
        ol.addWidget(self.other_label)
        left.addWidget(self.other_box)

        # ---- Auto Read: Spuren automatisch wiederholt lesen
        abox = QGroupBox("Auto Read")
        ag = QGridLayout(abox)
        ag.addWidget(QLabel("Interval"), 0, 0)
        self.auto_int = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=3600.0, value=2.0, suffix=" s")
        ag.addWidget(self.auto_int, 0, 1)
        ag.addWidget(QLabel("Stop after"), 1, 0)
        self.auto_count = QSpinBox(minimum=0, maximum=100000, value=0, suffix=" reads")
        self.auto_count.setSpecialValueText("endless")
        ag.addWidget(self.auto_count, 1, 1)
        self.auto_sweep = QCheckBox("Single Sweep before each read")
        self.auto_sweep.setChecked(True)
        self.auto_sweep.setToolTip("Needed when the instrument is in Hold (Continuous off), otherwise "
                                   "every read returns the same frozen trace. Adds about 3 s per read.")
        ag.addWidget(self.auto_sweep, 3, 0, 1, 2)
        self.auto_rec = QCheckBox("Record every read (for Excel)")
        self.auto_rec.setChecked(True)
        ag.addWidget(self.auto_rec, 2, 0, 1, 2)
        self.btn_auto = QPushButton("Start Auto Read")
        self.btn_auto.setProperty("primary", True)
        self.btn_auto.setCheckable(True)
        self.btn_auto.toggled.connect(self.auto_toggle)
        ag.addWidget(self.btn_auto, 4, 0, 1, 2)
        self.auto_status = QLabel("Not running")
        ag.addWidget(self.auto_status, 5, 0, 1, 2)
        left.addWidget(abox)
        self.auto_box = abox
        self._auto = QTimer(self)
        self._auto.timeout.connect(self._auto_tick)
        self._auto_n = 0
        self.records = []      # [(datetime, {Name: (f, y, unit)})]

        self.btn_csv = QPushButton("Save Traces as CSV …")
        self.btn_csv.clicked.connect(self.save_csv)
        self.btn_csv.setEnabled(False)
        left.addWidget(self.btn_csv)
        self.btn_copy_chart = QPushButton("Copy Chart to Clipboard")
        self.btn_copy_chart.clicked.connect(self.copy_chart)
        left.addWidget(self.btn_copy_chart)
        self.btn_xlsx = QPushButton("Save Traces as Excel …")
        self.btn_xlsx.setToolTip("Visible traces with chart, markers, settings and the Auto Read recording")
        self.btn_xlsx.clicked.connect(self.save_xlsx)
        self.btn_xlsx.setEnabled(False)
        left.addWidget(self.btn_xlsx)
        btn_cont = QPushButton("Continuous Sweep On")
        btn_cont.clicked.connect(lambda: self.run(self.dev.continuous, True))
        left.addWidget(btn_cont)
        left.addStretch(1)

        lw = QWidget()
        lw.setLayout(left)
        lsa = QScrollArea()
        lsa.setWidget(lw)
        lsa.setWidgetResizable(True)
        lsa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lsa.setFixedWidth(400)
        h.addWidget(lsa)

        # ---- rechts: Diagramm oben, Spuren + Marker unten
        right = QSplitter(Qt.Vertical)
        self.chart = QChart()
        self.chart.setTitle("No measurement yet")
        self.chart.legend().setAlignment(Qt.AlignBottom)
        self.chart_view = MarkerChartView(self.chart, self.chart_clicked)
        self.chart_view.setRenderHint(QPainter.Antialiasing)
        self.chart_view.setMinimumHeight(300)
        right.addWidget(self.chart_view)

        bottom = QWidget()
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)

        tbox = QGroupBox("Traces")
        tl = QVBoxLayout(tbox)
        self.trace_list = QListWidget()
        self.trace_list.itemChanged.connect(lambda _i: self.redraw())
        tl.addWidget(self.trace_list)
        th = QHBoxLayout()
        b_mem = QPushButton("Store as Reference")
        b_mem.setToolTip("Copies the current traces into the chart as fixed reference (memory) traces.")
        b_mem.clicked.connect(self.store_reference)
        b_clr = QPushButton("Clear References")
        b_clr.clicked.connect(self.clear_references)
        th.addWidget(b_mem)
        th.addWidget(b_clr)
        b_open = QPushButton("Open File …")
        b_open.setToolTip("Show the traces of an Anritsu trace file (.spa) saved on the PC")
        b_open.clicked.connect(self.open_trace_file)
        th.addWidget(b_open)
        tl.addLayout(th)
        bl.addWidget(tbox, 2)

        mbox = QGroupBox("Markers  (click into the chart to place the selected marker)")
        ml = QVBoxLayout(mbox)
        self.marker_table = QTableWidget(len(MARKER_COLORS), 6)
        self.marker_table.setHorizontalHeaderLabels(
            ["On", "Trace", "Freq [MHz]", "Value", "Δ Freq to M1 [MHz]", "Δ Value to M1"])
        self.marker_table.setVerticalHeaderLabels([f"M{i + 1}" for i in range(len(MARKER_COLORS))])
        self.marker_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.marker_table.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.marker_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.markers = []
        for i in range(len(MARKER_COLORS)):
            on = QCheckBox()
            on.toggled.connect(lambda _c: self.update_markers())
            trc = QComboBox()
            trc.currentIndexChanged.connect(lambda _x: self.update_markers())
            fr = QDoubleSpinBox(decimals=4, minimum=0.0, maximum=50000.0)
            fr.setKeyboardTracking(False)
            fr.valueChanged.connect(lambda _v: self.update_markers())
            self.marker_table.setCellWidget(i, 0, on)
            self.marker_table.setCellWidget(i, 1, trc)
            self.marker_table.setCellWidget(i, 2, fr)
            for c in (3, 4, 5):
                it = QTableWidgetItem("")
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.marker_table.setItem(i, c, it)
            self.markers.append({"on": on, "trace": trc, "freq": fr})
        self.marker_table.selectRow(0)
        self.marker_table.verticalHeader().setDefaultSectionSize(30)
        self.marker_table.setMinimumHeight(4 * 30 + 32)
        ml.addWidget(self.marker_table)
        mh = QHBoxLayout()
        for txt, fn in (("Peak Search", lambda: self.marker_search("max")),
                        ("Min Search", lambda: self.marker_search("min")),
                        ("Next Peak Right", lambda: self.marker_search("next_right")),
                        ("Next Peak Left", lambda: self.marker_search("next_left")),
                        ("All Markers Off", self.markers_off)):
            bb = QPushButton(txt)
            bb.clicked.connect(fn)
            mh.addWidget(bb)
        ml.addLayout(mh)
        bl.addWidget(mbox, 5)
        bottom.setMaximumHeight(270)
        right.addWidget(bottom)
        right.setStretchFactor(0, 4)
        right.setStretchFactor(1, 1)
        right.setSizes([600, 200])
        h.addWidget(right, 1)

        self.traces = {}       # Name -> dict(f, y, unit, ref)
        self._force_check = set()  # nach einer Messung wieder sichtbar schalten
        self._series = {}      # Name -> QLineSeries
        self._marker_series = []
        self._axes = (None, None)
        self.measure_widgets = [vbox, sbox, btn_cont, self.auto_box]
        self.vna_box, self.spa_box, self.btn_cont = vbox, sbox, btn_cont
        self.cur_mode = None
        self.update_measure_tab(None)
        return w

    @staticmethod
    def _trace_checks(n):
        lay = QHBoxLayout()
        boxes = []
        for i in range(n):
            c = QCheckBox(f"Tr{i + 1}")
            c.setChecked(i == 0)
            lay.addWidget(c)
            boxes.append(c)
        return boxes, lay

    def _build_files_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.storage = QComboBox()
        self.storage.addItems(["Internal", "USB"])
        self.dir_edit = QLineEdit("Internal")
        self.storage.currentIndexChanged.connect(
            lambda i: (self.dir_edit.setText("Internal" if i == 0 else "USB"), self.refresh_files(quiet=True)))
        b_ref = QPushButton("Refresh")
        b_ref.clicked.connect(self.refresh_files)
        b_up = QPushButton("Up")
        b_up.clicked.connect(self.dir_up)
        top.addWidget(QLabel("Storage:"))
        top.addWidget(self.storage)
        top.addWidget(QLabel("Directory:"))
        top.addWidget(self.dir_edit, 1)
        top.addWidget(b_up)
        top.addWidget(b_ref)
        v.addLayout(top)

        self.files = QTableWidget(0, 3)
        self.files.setHorizontalHeaderLabels(["Name", "Date", "Size [Bytes]"])
        hh = self.files.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.files.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.files.setSortingEnabled(True)
        self.files.cellDoubleClicked.connect(self.file_double_clicked)
        v.addWidget(self.files, 1)

        bot = QHBoxLayout()
        b_get = QPushButton("Download …")
        b_get.clicked.connect(self.download_files)
        b_put = QPushButton("Upload … (experimental)")
        b_put.clicked.connect(self.upload_file)
        b_del = QPushButton("Delete")
        b_del.clicked.connect(self.delete_files)
        b_show = QPushButton("Show in Chart")
        b_show.setToolTip("Reads the selected measurement file (.spa) and shows its traces in the "
                          "Measurement chart. Nothing changes on the instrument (also: double-click).")
        b_show.clicked.connect(self.show_selected_file)
        b_load = QPushButton("Recall on Instrument (Setup/Measurement)")
        b_load.setToolTip("Loads the file on the instrument. The 'Recall Spa Trace' selection window "
                          "that the instrument opens afterwards is closed automatically.")
        b_load.clicked.connect(self.load_on_device)
        for b in (b_show, b_get, b_put, b_del, b_load):
            bot.addWidget(b)
        bot.addStretch(1)
        v.addLayout(bot)
        self.files_widgets = [b_ref, b_up, b_get, b_put, b_del, b_load, b_show]
        return w

    def _build_screen_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        h = QHBoxLayout()
        b = QPushButton("Get Screenshot")
        b.clicked.connect(self.screenshot)
        b.setProperty("primary", True)
        self.btn_save_img = QPushButton("Save Image …")
        self.btn_save_img.clicked.connect(self.save_image)
        self.btn_save_img.setEnabled(False)
        self.btn_copy_img = QPushButton("Copy to Clipboard")
        self.btn_copy_img.setToolTip("Copies the screenshot to the clipboard (Ctrl+C)")
        self.btn_copy_img.setShortcut("Ctrl+C")
        self.btn_copy_img.clicked.connect(self.copy_image)
        self.btn_copy_img.setEnabled(False)
        h.addWidget(b)
        h.addWidget(self.btn_copy_img)
        h.addWidget(self.btn_save_img)
        h.addWidget(QLabel("Tested in VNA, Spectrum and Power Meter mode."))
        h.addStretch(1)
        v.addLayout(h)
        self.img_label = QLabel("No image yet")
        self.img_label.setAlignment(Qt.AlignCenter)
        sa = QScrollArea()
        sa.setWidget(self.img_label)
        sa.setWidgetResizable(True)
        v.addWidget(sa, 1)
        self.img_bytes = None
        self.screen_widgets = [b]
        return w

    def _build_console_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.console = QPlainTextEdit(readOnly=True)
        self.console.setFont(QFont("Consolas", 10))
        v.addWidget(self.console, 1)
        h = QHBoxLayout()
        self.cmd = QComboBox(editable=True)
        self.cmd.setInsertPolicy(QComboBox.InsertAtTop)
        self.cmd.addItems(["*IDN?", ":INSTrument:CATalog:FULL?", ":SENSe:FREQuency:STARt?",
                           ":MMEMory:MSIS?", ":SENSe:FREQuency:DATA?"])
        self.cmd.setCurrentText("")
        self.cmd.lineEdit().returnPressed.connect(self.send_cmd)
        b = QPushButton("Send")
        b.clicked.connect(self.send_cmd)
        bp = QPushButton("Probe Commands")
        bp.clicked.connect(self.probe)
        h.addWidget(self.cmd, 1)
        h.addWidget(b)
        h.addWidget(bp)
        v.addLayout(h)
        v.addWidget(QLabel("Commands with '?' are queried, others are only sent. "
                           "Enter sends."))
        self.console_widgets = [b, bp, self.cmd]
        return w

    # ---------------------------------------------------------- Hilfen
    def log(self, text):
        self.bridge.line.emit(text)  # thread-sicher

    def _append_log(self, text):
        self.log_view.appendPlainText(f"{_dt.datetime.now():%H:%M:%S}  {text}")

    def run(self, fn, *args, done=None, what="", **kw):
        """Startet fn im Hintergrund; done(result) laeuft danach im GUI-Thread."""
        if self.dev is None and fn is not list_resources:
            QMessageBox.information(self, "Note", "Please connect first.")
            return
        job = Job(fn, *args, **kw)
        self._busy += 1
        self.statusBar().showMessage(f"{what or 'Arbeite'} …")
        QApplication.setOverrideCursor(Qt.BusyCursor)

        self._jobs.add(job)

        def finish():
            self._jobs.discard(job)
            self._busy -= 1
            QApplication.restoreOverrideCursor()
            if not self._busy:
                self.statusBar().showMessage("Ready" if self.dev else "Not connected")

        def ok(res):
            finish()
            if done:
                done(res)

        def fail(msg):
            finish()
            if self.btn_auto.isChecked():
                self.btn_auto.setChecked(False)
                self.log("Auto Read stopped because of an error")
            self.log("ERROR: " + msg.splitlines()[0])
            lost = any(k in msg for k in ("VI_ERROR_SYSTEM_ERROR", "VI_ERROR_INV_OBJECT",
                                          "VI_ERROR_CONN_LOST", "VI_ERROR_RSRC_NFOUND"))
            if lost and self.dev is not None:
                if QMessageBox.question(
                        self, "Connection lost",
                        "The USB connection to the instrument is gone (e.g. after a reboot or "
                        "mode change).\n\nReconnect? The program waits up to 90 s "
                        "until the instrument is ready again.") == QMessageBox.Yes:
                    self.run(self.dev.reconnect, what="Reconnecting (up to 90 s)",
                             done=lambda _: (self.log("Reconnected"), self.refresh_files(quiet=True)))
                return
            QMessageBox.warning(self, "Error", msg)

        job.signals.done.connect(ok)
        job.signals.failed.connect(fail)
        self.pool.start(job)

    def _set_connected(self, on):
        self.btn_connect.setText("Disconnect" if on else "Connect")
        for wid in ([self.mode_box, self.btn_mode, self.btn_mode_read] + self.measure_widgets + self.files_widgets
                    + self.screen_widgets + self.console_widgets):
            wid.setEnabled(on)

    # ---------------------------------------------------------- Verbindung
    def scan(self):
        def done(res):
            cur = self.addr.currentText()
            self.addr.clear()
            self.addr.addItems(list(res) or [cur])
            self.addr.setCurrentText(cur if cur in res else (res[0] if res else cur))
            self.log(f"Instruments found: {', '.join(res) or 'none'}")
        self.run(list_resources, done=done, what="Searching VISA instruments")

    def toggle_connect(self):
        if self.dev:
            try:
                self.dev.close()
            except Exception:
                pass
            self.dev = None
            self.idn_label.setText("–")
            self.files.setRowCount(0)
            self._set_connected(False)
            self.update_measure_tab(None)
            self.statusBar().showMessage("Not connected")
            return
        addr = self.addr.currentText().strip()
        try:
            self.dev = GuiDevice(addr, self.timeout.value(), "", self.log)
        except Exception as exc:  # noqa: BLE001
            self.dev = None
            QMessageBox.critical(self, "Connection failed", str(exc))
            return
        self._set_connected(True)

        def info():
            return self.dev.idn(), self.dev.mode_catalog(), self.dev.try_query(":INSTrument:SELect?")

        def done(res):
            idn, cat, cur = res
            self.idn_label.setText(idn)
            self.mode_box.clear()
            for code in cat:
                self.mode_box.addItem(mode_name(code), code)
            self.update_measure_tab(cur)
            self.refresh_files(quiet=True)  # Dateiliste gleich mit laden
        self.run(info, done=done, what="Connecting")

    def set_mode(self):
        code = self.mode_box.currentData() or self.mode_box.currentText()
        self.run(self.dev.set_mode, code, what=f"Switching to {mode_name(code)} (up to 60 s)",
                 done=self._mode_done)

    def _mode_done(self, cur):
        self.log(f"Mode now: {mode_name(cur)} ({cur})")
        self.update_measure_tab(cur)
        self.refresh_files(quiet=True)  # nach Moduswechsel neu verbunden -> Liste auffrischen

    def update_measure_tab(self, mode):
        """Zeigt im Tab Messung nur die Funktionen des aktuellen Geraetemodus."""
        m = (mode or "").strip('"').upper()
        self.cur_mode = m or None
        if m:
            i = self.mode_box.findData(m)
            if i >= 0:
                self.mode_box.setCurrentIndex(i)
        self.vna_box.setVisible(m == "MWVNA")
        self.spa_box.setVisible(m == "SPA")
        other = m not in ("MWVNA", "SPA")
        self.other_box.setVisible(other)
        if not m:
            self.other_label.setText("Not connected. After connecting, the functions of the "
                                     "current instrument mode appear here.")
        elif other:
            self.other_label.setText(f"{mode_name(m)}: no measurement functions for this mode yet. "
                                     "Screenshot and files still work.")
        self.btn_csv.setVisible(not other)
        self.btn_xlsx.setVisible(not other)
        self.auto_box.setVisible(not other)
        self.btn_cont.setVisible(not other)
        if self.btn_auto.isChecked():
            self.btn_auto.setChecked(False)  # Modus gewechselt/getrennt -> Auto Read stoppen

    def read_mode(self):
        def done(cur):
            self.log(f"Current mode: {mode_name(cur)} ({cur})")
            self.update_measure_tab(cur)
        self.run(self.dev.mode, what="Reading mode", done=done)

    # ---------------------------------------------------------- Messung
    @staticmethod
    def _num(combo):
        t = combo.currentText().strip().replace(",", ".")
        return float(t) if t else None

    def measure_vna(self, sweep=None, apply=None):
        apply_ = self.v_apply.isChecked() if apply is None else apply
        sweep = self.v_sweep.isChecked() if sweep is None else sweep
        args = dict(start=self.v_start.value() * 1e6, stop=self.v_stop.value() * 1e6,
                    points=self.v_points.value(), ifbw=self._num(self.v_ifbw),
                    param=self.v_param.currentText() or None, trace=self.v_trace.value())
        raw = self.v_raw.isChecked()
        wanted = [i + 1 for i, c in enumerate(self.v_tr[0]) if c.isChecked()] or [1]

        def job():
            if apply_:
                self.dev.vna_setup(**args)
            if sweep:
                self.dev.single_sweep()
            out = []
            for n in wanted:
                sp = self.dev.try_query(f":SENSe:TRACe{n}:SPARams?") or ""
                fmt = self.dev.try_query(f":CALCulate{n}:FORMat?") or ""
                try:
                    f, y = self.dev.vna_read(n, raw)
                except Exception as exc:  # noqa: BLE001 - einzelne Spur fehlt, andere weiter
                    self.log(f"Trace {n} not readable: {exc}")
                    try:
                        self.dev.inst.clear()
                    except Exception:
                        pass
                    continue
                sp, fmt = sp.strip('"'), fmt.strip('"')
                sp = sp if len(sp) <= 4 else ""      # unplausible Antworten nicht anzeigen
                fmt = fmt if len(fmt) <= 6 else ""
                out.append((n, sp, fmt, f, y))
            return out

        def done(res):
            import math
            self._remove_live()
            for n, sp, fmt, f, y in res:
                if raw:
                    y = [20 * math.log10(abs(c)) if abs(c) > 0 else -200 for c in y]
                    fmt = "|S| dB"
                name = f"Tr{n} {sp} {fmt}".strip()
                self.traces[name] = dict(f=f, y=y, unit=FORMAT_UNITS.get(fmt.upper(), fmt), ref=False)
            self._force_check = {k for k, t in self.traces.items() if not t["ref"]}
            self.chart.setTitle(f"VNA – {len(res)} trace(s)")
            self._refresh_trace_list()
            self._after_read()
        self.run(job, done=done, what="Reading VNA traces")

    def measure_spa(self, sweep=None):
        sweep = self.s_sweep.isChecked() if sweep is None else sweep
        wanted = [n for n, c in self.tr_ctl.items() if c["read"].isChecked()] or [1]

        def job():
            if sweep:
                self.dev.single_sweep()
            out = []
            for n in wanted:
                try:
                    f, y = self.dev.spa_read(n)
                except Exception as exc:  # noqa: BLE001
                    self.log(f"Trace {n} not readable: {exc}")
                    try:
                        self.dev.inst.clear()
                    except Exception:
                        pass
                    continue
                out.append((n, f, y))
            return out

        def done(res):
            self._remove_live()
            for n, f, y in res:
                self.traces[f"Trace {'ABC'[n - 1]}"] = dict(f=f, y=y, unit="dBm", ref=False)
            self._force_check = {k for k, t in self.traces.items() if not t["ref"]}
            self.chart.setTitle(f"Spectrum Analyzer – {len(res)} trace(s)")
            self._refresh_trace_list()
            self._after_read()
        self.run(job, done=done, what="Reading traces")

    # ---- Spectrum: Einstellungen und Trace A/B/C
    def spa_get(self):
        def job():
            return self.dev.spa_get_settings(), {n: self.dev.trace_state(n) for n in (1, 2, 3)}
        self.run(job, done=self._spa_fill, what="Read settings")

    def _spa_fill(self, res):
        st, traces = res
        self._populating = True
        try:
            for name, val in st.items():
                wid = self.spa_w.get(name)
                if wid is None:
                    continue
                wid.blockSignals(True)
                if isinstance(wid, QCheckBox):
                    wid.setChecked(bool(val))
                elif isinstance(wid, QComboBox):
                    i = wid.findData(str(val).upper()[:4])
                    if i >= 0:
                        wid.setCurrentIndex(i)
                elif name in ("Center Freq", "Span", "Start Freq", "Stop Freq"):
                    wid.setValue(float(val) / 1e6)
                else:
                    wid.setValue(float(val))
                wid.blockSignals(False)
            if "# of Averages" in st:
                self.avg.blockSignals(True)
                self.avg.setValue(int(st["# of Averages"]))
                self.avg.blockSignals(False)
            self._trace_fill(traces)
        finally:
            self._populating = False
        self._spa_dirty.clear()
        self._spa_have = True
        missing = [n for n in self.SPA_KEYS if n not in st]
        self.log("Settings read" + (f" (no answer: {', '.join(missing)})" if missing else ""))

    SPA_KEYS = list(M2036C.SPA_SETTINGS)

    def _trace_fill(self, traces):
        for n, t in traces.items():
            c = self.tr_ctl[n]
            for w in c.values():
                w.blockSignals(True)
            if t["view"] is not None:
                c["view"].setChecked(t["view"])
            if t["write"] is not None:
                c["write"].setCurrentIndex(0 if t["write"] else 1)
            op = (t["operation"] or "").upper()
            for i in range(c["op"].count()):
                code = c["op"].itemData(i).upper()
                if (code and op and code.startswith(op[:4])) or (not code and op in ("", "NONE")):
                    c["op"].setCurrentIndex(i)
                    break
            for w in c.values():
                w.blockSignals(False)

    def spa_apply(self):
        changes = {}
        for name in list(self._spa_dirty):
            wid = self.spa_w[name]
            if isinstance(wid, QCheckBox):
                val = wid.isChecked()
            elif isinstance(wid, QComboBox):
                val = wid.currentData()
            elif name in ("Center Freq", "Span", "Start Freq", "Stop Freq"):
                val = f"{wid.value() * 1e6:.0f}"
            else:
                val = wid.value()
            changes[name] = val
        if not changes:
            self.statusBar().showMessage("Nothing changed", 3000)
            return

        def job():
            for name, val in changes.items():
                self.dev.spa_set(name, val)
                time.sleep(0.3)
            return self.dev.spa_get_settings(), {n: self.dev.trace_state(n) for n in (1, 2, 3)}
        self.log("Apply: " + ", ".join(f"{k}={v}" for k, v in changes.items()))
        self.run(job, done=self._spa_fill, what="Apply settings")

    def trace_cmd(self, fn, *args):
        if self._populating or self.dev is None:
            return
        self.run(fn, *args, what="Trace", done=lambda _r: self.trace_get(quiet=True))

    def _trace_op_changed(self, n):
        code = self.tr_ctl[n]["op"].currentData()
        if code:
            self.trace_cmd(self.dev.trace_operation, n, code)

    def trace_get(self, quiet=False):
        if self.dev is None:
            return

        def done(traces):
            self._populating = True
            try:
                self._trace_fill(traces)
            finally:
                self._populating = False
        self.run(lambda: {n: self.dev.trace_state(n) for n in (1, 2, 3)}, done=done,
                 what="Read trace state")

    # ---- Spuren
    def _remove_live(self):
        for k in [k for k, t in self.traces.items() if not t["ref"]]:
            del self.traces[k]

    def store_reference(self):
        live = [(k, t) for k, t in self.traces.items() if not t["ref"]]
        if not live:
            return
        stamp = _dt.datetime.now().strftime("%H:%M:%S")
        for k, t in live:
            self.traces[f"Ref {k} ({stamp})"] = dict(t, ref=True)
        self._refresh_trace_list()

    def clear_references(self):
        for k in [k for k, t in self.traces.items() if t["ref"]]:
            del self.traces[k]
        self._refresh_trace_list()

    def _refresh_trace_list(self):
        """Spurenliste und Marker-Auswahl an self.traces anpassen, dann neu zeichnen."""
        checked = {self.trace_list.item(i).text(): self.trace_list.item(i).checkState()
                   for i in range(self.trace_list.count())}
        self.trace_list.blockSignals(True)
        self.trace_list.clear()
        for name in self.traces:
            it = QListWidgetItem(name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            force = name in self._force_check
            it.setCheckState(Qt.Checked if force else checked.get(name, Qt.Checked))
            self.trace_list.addItem(it)
        self.trace_list.blockSignals(False)
        self._force_check = set()
        for m in self.markers:
            cur = m["trace"].currentText()
            m["trace"].blockSignals(True)
            m["trace"].clear()
            m["trace"].addItems(list(self.traces))
            if cur in self.traces:
                m["trace"].setCurrentText(cur)
            m["trace"].blockSignals(False)
        self.btn_csv.setEnabled(bool(self.traces))
        self.btn_xlsx.setEnabled(bool(self.traces) or bool(self.records))
        self.redraw()

    def _visible_traces(self):
        vis = []
        for i in range(self.trace_list.count()):
            it = self.trace_list.item(i)
            if it.checkState() == Qt.Checked and it.text() in self.traces:
                vis.append(it.text())
        return vis

    def redraw(self):
        self.chart.removeAllSeries()
        for ax in self.chart.axes():
            self.chart.removeAxis(ax)
        self._series = {}
        self._marker_series = []
        names = self._visible_traces()
        if not names:
            self._axes = (None, None)
            return
        ax = QValueAxis(titleText="Frequency [MHz]")
        units = sorted({self.traces[n]["unit"] for n in names})
        ay = QValueAxis(titleText=" / ".join(u for u in units if u) or "Value")
        self.chart.addAxis(ax, Qt.AlignBottom)
        self.chart.addAxis(ay, Qt.AlignLeft)
        fmin = fmax = ymin = ymax = None
        palette = ["#1f77b4", "#2ca02c", "#ff7f0e", "#d62728", "#9467bd", "#8c564b", "#e377c2",
                   "#17becf", "#7f7f7f", "#bcbd22"]
        for i, n in enumerate(names):
            t = self.traces[n]
            s = QLineSeries(name=n)
            s.replace([QPointF(fr / 1e6, v) for fr, v in zip(t["f"], t["y"])])
            pen = s.pen()
            pen.setColor(QColor(palette[i % len(palette)]))
            pen.setWidthF(1.5)
            if t["ref"] and not t.get("recall"):
                pen.setStyle(Qt.DashLine)
            s.setPen(pen)
            self.chart.addSeries(s)
            s.attachAxis(ax)
            s.attachAxis(ay)
            self._series[n] = s
            if t["f"]:
                fmin = min(fmin, t["f"][0]) if fmin is not None else t["f"][0]
                fmax = max(fmax, t["f"][-1]) if fmax is not None else t["f"][-1]
            if t["y"]:
                lo, hi = min(t["y"]), max(t["y"])
                ymin = lo if ymin is None else min(ymin, lo)
                ymax = hi if ymax is None else max(ymax, hi)
        t = getattr(self, "_theme", THEMES["Light"])
        for axis in (ax, ay):
            axis.setGridLineColor(QColor(t["grid"]))
            axis.setLinePenColor(QColor(t["border"]))
            axis.setLabelsColor(QColor(t["text"]))
            axis.setTitleBrush(QColor(t["text"]))
        self.chart.legend().setVisible(True)
        self.chart.legend().setLabelColor(QColor(t["text"]))
        if fmin is not None:
            ax.setRange(fmin / 1e6, fmax / 1e6)
        if ymin is not None:
            pad = (ymax - ymin) * 0.05 or 1
            ay.setRange(ymin - pad, ymax + pad)
        self._axes = (ax, ay)
        self.update_markers()

    # ---- Marker
    def _marker_value(self, m):
        """(index, freq_Hz, wert) des Markers auf seiner Spur, sonst None."""
        t = self.traces.get(m["trace"].currentText())
        if not t or not t["f"]:
            return None
        f0 = m["freq"].value() * 1e6
        i = min(range(len(t["f"])), key=lambda k: abs(t["f"][k] - f0))
        return i, t["f"][i], t["y"][i]

    def update_markers(self):
        for s in self._marker_series:
            self.chart.removeSeries(s)
        self._marker_series = []
        ax, ay = self._axes
        ref = None
        for idx, m in enumerate(self.markers):
            vals = self._marker_value(m) if m["on"].isChecked() else None
            cells = [self.marker_table.item(idx, c) for c in (3, 4, 5)]
            if not vals:
                for c in cells:
                    c.setText("")
                continue
            i, f, y = vals
            unit = self.traces[m["trace"].currentText()]["unit"]
            cells[0].setText(f"{y:.3f} {unit}")
            if idx == 0:
                ref = (f, y)
                cells[1].setText("")
                cells[2].setText("")
            elif ref:
                cells[1].setText(f"{(f - ref[0]) / 1e6:+.4f}")
                cells[2].setText(f"{y - ref[1]:+.3f}")
            if ax is not None and m["trace"].currentText() in self._series:
                sc = QScatterSeries(name=f"M{idx + 1}")
                sc.setMarkerSize(11)
                sc.setColor(QColor(MARKER_COLORS[idx]))
                sc.append(f / 1e6, y)
                sc.setPointLabelsVisible(True)
                sc.setPointLabelsFormat(f"M{idx + 1}")
                sc.setPointLabelsColor(QColor(MARKER_COLORS[idx]))
                self.chart.addSeries(sc)
                sc.attachAxis(ax)
                sc.attachAxis(ay)
                self._marker_series.append(sc)

    def _sel_marker(self):
        rows = self.marker_table.selectionModel().selectedRows()
        return rows[0].row() if rows else 0

    def _ensure_marker(self, idx):
        m = self.markers[idx]
        if not m["trace"].currentText() and self.traces:
            vis = self._visible_traces()
            m["trace"].setCurrentText(vis[0] if vis else next(iter(self.traces)))
        m["on"].blockSignals(True)
        m["on"].setChecked(True)
        m["on"].blockSignals(False)
        return m

    def chart_clicked(self, x_mhz):
        if not self.traces:
            return
        m = self._ensure_marker(self._sel_marker())
        m["freq"].setValue(x_mhz)
        self.update_markers()

    def marker_search(self, how):
        if not self.traces:
            return
        m = self._ensure_marker(self._sel_marker())
        t = self.traces.get(m["trace"].currentText())
        if not t:
            return
        y, n = t["y"], len(t["y"])
        if how == "max":
            i = max(range(n), key=lambda k: y[k])
        elif how == "min":
            i = min(range(n), key=lambda k: y[k])
        else:
            cur = self._marker_value(m)
            i0 = cur[0] if cur else 0
            peaks = [k for k in range(1, n - 1) if y[k] >= y[k - 1] and y[k] > y[k + 1]]
            cand = [k for k in peaks if (k > i0 if how == "next_right" else k < i0)]
            if not cand:
                self.statusBar().showMessage("No further peak in this direction", 3000)
                return
            i = cand[0] if how == "next_right" else cand[-1]
        m["freq"].blockSignals(True)
        m["freq"].setValue(t["f"][i] / 1e6)
        m["freq"].blockSignals(False)
        self.update_markers()

    def markers_off(self):
        for m in self.markers:
            m["on"].blockSignals(True)
            m["on"].setChecked(False)
            m["on"].blockSignals(False)
        self.update_markers()

    def save_csv(self):
        names = self._visible_traces() or list(self.traces)
        if not names:
            return
        path = self._save_path("Save CSV", f"measurement_{_dt.datetime.now():%Y%m%d_%H%M%S}.csv",
                               "CSV (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh, delimiter=";")
            base = self.traces[names[0]]["f"]
            same = all(self.traces[n]["f"] == base for n in names)
            if same:
                wr.writerow(["Frequency_Hz"] + [f"{n} [{self.traces[n]['unit']}]" for n in names])
                for i, fr in enumerate(base):
                    wr.writerow([f"{fr:.0f}"] + [f"{self.traces[n]['y'][i]:.6g}" for n in names])
            else:  # unterschiedliche Frequenzraster -> Spuren untereinander
                wr.writerow(["Trace", "Frequency_Hz", "Value"])
                for n in names:
                    for fr, v in zip(self.traces[n]["f"], self.traces[n]["y"]):
                        wr.writerow([n, f"{fr:.0f}", f"{v:.6g}"])
        self.log(f"CSV saved: {path} ({len(names)} traces)")

    # ---- Auto Read
    def auto_toggle(self, on):
        if on:
            if self.dev is None or self.cur_mode not in ("MWVNA", "SPA"):
                self.btn_auto.setChecked(False)
                return
            self.records = []
            self._auto_n = 0
            self.btn_auto.setText("Stop Auto Read")
            self._auto.start(int(self.auto_int.value() * 1000))
            self.log(f"Auto Read started: every {self.auto_int.value():g} s")
            self._auto_tick()
        else:
            self._auto.stop()
            self.btn_auto.setText("Start Auto Read")
            rec = f", {len(self.records)} recorded" if self.records else ""
            self.auto_status.setText(f"Stopped after {self._auto_n} reads{rec}")
            self.log(f"Auto Read stopped ({self._auto_n} reads{rec})")

    def _auto_tick(self):
        if not self.btn_auto.isChecked() or self._busy:
            return  # vorherige Messung laeuft noch -> diesen Takt auslassen
        self._auto.setInterval(int(self.auto_int.value() * 1000))
        sweep = True if self.auto_sweep.isChecked() else None
        (self.measure_vna if self.cur_mode == "MWVNA" else self.measure_spa)(sweep)

    def _after_read(self):
        """Nach jeder Messung: Aufzeichnung und Zaehler fuer Auto Read."""
        if self.traces:
            self.btn_xlsx.setEnabled(True)
        if not self.btn_auto.isChecked():
            return
        self._auto_n += 1
        if self.auto_rec.isChecked():
            snap = {n: (list(t["f"]), list(t["y"]), t["unit"]) for n, t in self.traces.items() if not t["ref"]}
            self.records.append((_dt.datetime.now().replace(microsecond=0), snap))
        total = self.auto_count.value()
        self.auto_status.setText(f"Read {self._auto_n}{f' of {total}' if total else ''}  "
                                 f"({_dt.datetime.now():%H:%M:%S})"
                                 + (f", {len(self.records)} recorded" if self.records else ""))
        if total and self._auto_n >= total:
            self.btn_auto.setChecked(False)

    def _settings_info(self):
        info = {"Saved": _dt.datetime.now().replace(microsecond=0),
                "Instrument": self.idn_label.text(), "Mode": mode_name(self.cur_mode or "")}
        if self.cur_mode == "SPA" and getattr(self, "_spa_have", False):
            for k, wid in self.spa_w.items():
                if isinstance(wid, QCheckBox):
                    info[k] = "On" if wid.isChecked() else "Off"
                elif isinstance(wid, QComboBox):
                    info[k] = wid.currentText()
                else:
                    info[k] = wid.text()
            for n, c in self.tr_ctl.items():
                info[f"Trace {'ABC'[n - 1]}"] = (f"{'View' if c['view'].isChecked() else 'Blank'}, "
                                                 f"{c['write'].currentText()}, {c['op'].currentText()}")
        elif self.cur_mode == "MWVNA":
            info.update({"Start Freq": self.v_start.text(), "Stop Freq": self.v_stop.text(),
                         "Data Points": self.v_points.value(), "IFBW": self.v_ifbw.currentText()})
        if self.records:
            info["Auto Read reads"] = len(self.records)
            info["Auto Read interval [s]"] = self.auto_int.value()
        return info

    def save_xlsx(self):
        names = self._visible_traces() or [n for n in self.traces]
        if not names and not self.records:
            return
        path = self._save_path("Save Excel", f"measurement_{_dt.datetime.now():%Y%m%d_%H%M%S}.xlsx",
                               "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        traces = {n: (self.traces[n]["f"], self.traces[n]["y"], self.traces[n]["unit"]) for n in names}
        markers = []
        for i, m in enumerate(self.markers):
            if m["on"].isChecked():
                val = self.marker_table.item(i, 3).text().split()
                try:
                    val = float(val[0])
                except (IndexError, ValueError):
                    val = " ".join(val)
                markers.append((f"M{i + 1}", m["trace"].currentText(), m["freq"].value(), val))
        try:
            write_xlsx(path, traces, self._settings_info(), self.records or None, markers or None)
        except Exception as exc:  # noqa: BLE001 - z.B. openpyxl fehlt, Datei in Excel geoeffnet
            QMessageBox.warning(self, "Excel", f"Could not save:\n{exc}")
            return
        self.log(f"Excel saved: {path} ({len(traces)} traces"
                 + (f", {len(self.records)} recorded reads)" if self.records else ")"))

    # ---------------------------------------------------------- Dateien
    def _storage_code(self):
        return "INTernal" if self.storage.currentIndex() == 0 else "USB"

    def refresh_files(self, quiet=False):
        """Dateiliste lesen. quiet=True (automatisch bei Connect): Fehler nur ins Log."""
        if self.dev is None:
            return
        d = self.dir_edit.text().strip() or "Internal"
        st = self._storage_code()

        def job():
            try:
                self.dev.set_storage(st)
                with self.dev.lock:
                    return self.dev.list_dir(d)
            except Exception as exc:  # noqa: BLE001
                if not quiet:
                    raise
                self.log(f"File list not read ({d}): {exc}")
                return None

        def done(entries):
            if entries is None:
                return
            self.files.setSortingEnabled(False)
            self.files.setRowCount(0)
            for e in entries:
                r = self.files.rowCount()
                self.files.insertRow(r)
                name = QTableWidgetItem(e["file"] + ("/" if e["is_dir"] else ""))
                name.setData(Qt.UserRole, e)
                t = (_dt.datetime.fromtimestamp(e["time"]).strftime("%Y-%m-%d %H:%M")
                     if e["time"] else "")
                size = QTableWidgetItem()
                if e["size"] is not None:
                    size.setData(Qt.DisplayRole, e["size"])
                self.files.setItem(r, 0, name)
                self.files.setItem(r, 1, QTableWidgetItem(t))
                self.files.setItem(r, 2, size)
            self.files.setSortingEnabled(True)
            self.log(f"{len(entries)} entries in {d}")
        self.run(job, done=done, what="Reading directory")

    def dir_up(self):
        d = self.dir_edit.text().rstrip("/")
        if "/" in d:
            self.dir_edit.setText(d.rsplit("/", 1)[0])
            self.refresh_files()

    def file_double_clicked(self, row, _col):
        e = self.files.item(row, 0).data(Qt.UserRole)
        if e and e["is_dir"]:
            self.dir_edit.setText(self.dir_edit.text().rstrip("/") + "/" + e["name"])
            self.refresh_files()
        elif e and e["file"].lower().endswith((".spa", ".vna", ".dat")):
            self.show_selected_file()

    def show_selected_file(self):
        """Messdatei vom Geraet lesen und im Diagramm zeigen, ohne Recall am Geraet."""
        names = self._selected_files()
        if len(names) != 1:
            QMessageBox.information(self, "Note", "Please select exactly one file.")
            return
        n = self._remote_path(names[0])
        st = self._storage_code()

        def job():
            self.dev.set_storage(st)
            return self.dev.read_file(n)
        self.run(job, what=f"Reading {n}", done=lambda data: self.show_trace_file(os.path.basename(n), data))

    def _selected_files(self):
        rows = sorted({i.row() for i in self.files.selectedIndexes()})
        out = []
        for r in rows:
            e = self.files.item(r, 0).data(Qt.UserRole)
            if e and not e["is_dir"]:
                out.append(e["file"])
        return out

    def _remote_path(self, fname):
        """Dateiname relativ zum Speicherort. Im Unterordner wird der Pfad vorangestellt. [ANN]"""
        d = self.dir_edit.text().strip().rstrip("/")
        parts = d.split("/", 1)
        return f"{parts[1]}/{fname}" if len(parts) > 1 else fname

    def download_files(self):
        names = self._selected_files()
        if not names:
            QMessageBox.information(self, "Note", "Please select file(s).")
            return
        folder = QFileDialog.getExistingDirectory(self, "Select target folder", self._last_dir)
        if not folder:
            return
        self._last_dir = folder
        st = self._storage_code()
        remote = [self._remote_path(n) for n in names]

        def job():
            self.dev.set_storage(st)
            return [self.dev.download(r, os.path.join(folder, os.path.basename(r))) for r in remote]

        self.run(job, what="Downloading",
                 done=lambda res: self.log("Downloaded: " +
                                           ", ".join(f"{p} ({n} B)" for p, n in res)))

    def upload_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select file to upload")
        if not path:
            return
        st = self._storage_code()

        def job():
            self.dev.set_storage(st)
            n = self.dev.upload(path, os.path.basename(path))
            return n, self.dev.check_errors()

        def done(res):
            n, errs = res
            self.log(f"{n} bytes sent. Instrument errors: {errs or 'none'}")
            self.refresh_files()
        self.run(job, done=done, what="Uploading")

    def delete_files(self):
        names = self._selected_files()
        if not names:
            return
        if QMessageBox.question(self, "Delete",
                                "Delete these files on the instrument?\n\n" + "\n".join(names)
                                ) != QMessageBox.Yes:
            return
        st = self._storage_code()
        remote = [self._remote_path(n) for n in names]

        def job():
            self.dev.set_storage(st)
            for r in remote:
                self.dev.delete(r)
        self.run(job, done=lambda _: self.refresh_files(), what="Deleting")

    def load_on_device(self):
        names = self._selected_files()
        if len(names) != 1:
            QMessageBox.information(self, "Note", "Please select exactly one file.")
            return
        n = self._remote_path(names[0])
        st = self._storage_code()
        fn = self.dev.load_setup if n.lower().endswith(".stp") else self.dev.load_trace

        if self.btn_auto.isChecked():
            self.btn_auto.setChecked(False)  # Auto Read wuerde die geladene Kurve ueberschreiben

        is_setup = n.lower().endswith(".stp")

        def job():
            self.dev.set_storage(st)
            fn(n)
            time.sleep(1.5)
            mode = self.dev.try_query(":INSTrument:SELect?")
            # Per SCPI kommt nach dem Recall weiter die Live-Kurve (getestet 02.12.2026),
            # darum die Messdatei selbst lesen und auswerten.
            data = None if is_setup else self.dev.read_file(n)
            return mode, data

        def done(res):
            mode, data = res
            self.log(f"{n} recalled on instrument")
            if data is not None:
                self.log("Selection window 'Recall Spa Trace' closed with :SYSTem:WINDow:CLOSe. "
                         "If it is still open on the instrument, press Esc there.")
            if mode:
                self.update_measure_tab(mode)
            if data is not None:
                self.show_trace_file(os.path.basename(n), data)
            elif self.cur_mode in ("MWVNA", "SPA"):
                # Setup geladen: neue Einstellungen und Kurven ohne Sweep einlesen
                self.tabs.setCurrentIndex(0)
                if self.cur_mode == "SPA":
                    self.spa_get()
                    self.measure_spa(False)
                else:
                    self.measure_vna(sweep=False, apply=False)
        self.run(job, what=f"Recalling {n}", done=done)

    def show_trace_file(self, name, data):
        """Kurven aus einer Anritsu-Messdatei als feste Spuren (gestrichelt) ins Diagramm."""
        try:
            r = parse_trace_file(data)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Trace file", f"{name}: could not read file\n{exc}")
            return
        if not r["traces"]:
            QMessageBox.information(self, "Trace file", f"{name}: no trace data (P_n lines) found.")
            return
        base = os.path.splitext(name)[0]
        new = []
        unit = "dBm" if r["header"].get("APP_NAME", "").upper() == "SPA" else ""
        for letter, (f, y) in r["traces"].items():
            if None in f:
                continue
            self.traces[f"Recall {base} Trace {letter}"] = dict(f=f, y=y, unit=unit, ref=True, recall=True)
            new.append(f"Recall {base} Trace {letter}")
        st = r["setup"]
        info = ", ".join(f"{k}={st[k]}" for k in ("CENTER_FREQ", "SPAN", "RBW", "VBW", "REFERENCE_LEVEL")
                         if k in st)
        self.log(f"Trace file {name}: traces {', '.join(r['traces'])}; {info} "
                 f"(date {r['header'].get('DATE', '?')})")
        self.chart.setTitle(f"Recall {name}")
        self.tabs.setCurrentIndex(0)
        self._refresh_trace_list()
        # nur die geladenen Kurven zeigen (andere Spuren bleiben in der Liste, abgehakt = aus)
        self.trace_list.blockSignals(True)
        for i in range(self.trace_list.count()):
            it = self.trace_list.item(i)
            it.setCheckState(Qt.Checked if it.text() in new else Qt.Unchecked)
        self.trace_list.blockSignals(False)
        self.redraw()
        self.btn_xlsx.setEnabled(True)

    def open_trace_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Anritsu trace file", self._last_dir,
                                              "Anritsu traces (*.spa *.vna *.dat);;All files (*)")
        if not path:
            return
        self._last_dir = os.path.dirname(path)
        with open(path, "rb") as fh:
            self.show_trace_file(os.path.basename(path), fh.read())

    # ---------------------------------------------------------- Bildschirm
    def screenshot(self):
        def job():
            with self.dev.lock:
                return self.dev.screenshot_bytes()

        def done(data):
            self.img_bytes = data
            pm = QPixmap()
            pm.loadFromData(data)
            self.img_label.setPixmap(pm)
            self.btn_save_img.setEnabled(True)
            self.btn_copy_img.setEnabled(True)
            self.log(f"Screenshot: {len(data)} bytes")
        self.run(job, done=done, what="Getting screenshot")

    def copy_image(self):
        if not self.img_bytes:
            return
        img = QImage.fromData(self.img_bytes)
        QApplication.clipboard().setImage(img)
        self.statusBar().showMessage("Screenshot copied to clipboard", 4000)
        self.log(f"Screenshot copied to clipboard ({img.width()}x{img.height()})")

    def copy_chart(self):
        QApplication.clipboard().setPixmap(self.chart_view.grab())
        self.statusBar().showMessage("Chart copied to clipboard", 4000)

    def apply_theme(self, name):
        t = THEMES.get(name, THEMES["Light"])
        self._theme = t
        QApplication.instance().setStyleSheet(build_qss(t))
        dark = name == "Dark"
        self.chart.setTheme(QChart.ChartThemeDark if dark else QChart.ChartThemeLight)
        self.chart.setBackgroundBrush(QColor(t["chart"]))
        self.chart.setBackgroundRoundness(8)
        self.chart.setTitleBrush(QColor(t["text"]))
        self.chart.legend().setLabelColor(QColor(t["text"]))
        self.chart_view.setStyleSheet(f"background: {t['bg']}; border: none;")
        self.redraw()

    def save_image(self):
        if not self.img_bytes:
            return
        path = self._save_path("Save image", f"m2036c_{_dt.datetime.now():%Y%m%d_%H%M%S}.jpg",
                               "JPEG (*.jpg)")
        if path:
            with open(path, "wb") as f:
                f.write(self.img_bytes)
            self.log(f"Image saved: {path}")

    # ---------------------------------------------------------- Konsole
    def send_cmd(self):
        c = self.cmd.currentText().strip()
        if not c:
            return
        self.console.appendPlainText(f"> {c}")
        self.cmd.setCurrentText("")

        def job():
            if "?" in c:
                return self.dev.query(c)
            self.dev.write(c)
            errs = self.dev.check_errors()
            return f"(Instrument errors: {errs})" if errs else "(sent)"
        self.run(job, done=lambda r: self.console.appendPlainText(r), what="Sending")

    def probe(self):
        def job():
            out = []
            for c in m2036c.PROBE_QUERIES:
                a = self.dev.try_query(c, 3000)
                out.append(f"{c:<40} {'-- no answer --' if a is None else a[:120]}")
            return "\n".join(out)
        self.run(job, done=lambda r: self.console.appendPlainText(r), what="Probing commands")

    def closeEvent(self, ev):
        try:
            self.save_settings()
        except Exception as exc:  # noqa: BLE001 - Speichern darf das Beenden nicht verhindern
            print("Settings not saved:", exc)
        if self.dev:
            try:
                self.dev.close()
            except Exception:
                pass
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("M2036C")
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
