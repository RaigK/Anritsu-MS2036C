#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automatischer Test der Oberflaeche am echten Geraet (ohne Fenster, offscreen).
Aufruf:  python test_gui_live.py            (nur lesen, Bildschirmfoto)
         python test_gui_live.py --switch   (zusaetzlich Moduswechsel hin und zurueck)
Ergebnisse: Ordner test_out\\ (Bilder der Oberflaeche, CSV, Bildschirmfotos, log.txt)
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
import m2036c_gui as g  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_out")
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "log.txt"), "w", encoding="utf-8")
DIALOGS = []


def log(*a):
    line = " ".join(str(x) for x in a)
    print(line)
    LOG.write(line + "\n")
    LOG.flush()


def _dlg(kind):
    def f(parent, title, text, *a, **k):
        DIALOGS.append((kind, title, text))
        log(f"  [Dialog {kind}] {title}: {text.splitlines()[0] if text else ''}")
        return QMessageBox.Yes if kind == "question" else QMessageBox.Ok
    return f


for k in ("warning", "information", "critical", "question"):
    setattr(QMessageBox, k, staticmethod(_dlg(k)))

app = QApplication(sys.argv)
w = g.MainWindow()
w.resize(1150, 780)
w.show()


def wait_idle(timeout=150):
    t0 = time.time()
    time.sleep(0.2)
    while time.time() - t0 < timeout:
        app.processEvents()
        if w._busy == 0:
            app.processEvents()
            return True
        time.sleep(0.05)
    log("  !! Zeitueberschreitung beim Warten")
    return False


def step(name, fn):
    n = len(DIALOGS)
    t0 = time.time()
    log(f"\n=== {name}")
    fn()
    wait_idle()
    ok = len(DIALOGS) == n
    log(f"  -> {'OK' if ok else 'FEHLER'} ({time.time() - t0:.1f} s)")
    return ok


def grab(name):
    w.grab().save(os.path.join(OUT, name + ".png"))


def check_tab(mode):
    m = (mode or "").upper()
    # isHidden statt isVisible: isVisible ist auf nicht aktiven Tabs immer False
    v, s, o = (not w.vna_box.isHidden(), not w.spa_box.isHidden(), not w.other_box.isHidden())
    exp = (m == "MWVNA", m == "SPA", m not in ("MWVNA", "SPA"))
    log(f"  Tab Messung bei {m}: VNA={v} SPA={s} Hinweis={o} -> "
        f"{'OK' if (v, s, o) == exp else 'FALSCH, erwartet ' + str(exp)}")


def measure_current():
    m = w.cur_mode
    w.tabs.setCurrentIndex(0)
    if m == "MWVNA":
        step("VNA-Kurve lesen (keine Einstellungen senden)", w.measure_vna)
    elif m == "SPA":
        step("SPA-Einstellungen lesen (Get from Instrument)", w.spa_get)
        log("  " + ", ".join(f"{k}={(v.currentText() if hasattr(v, 'currentText') else v.isChecked() if hasattr(v, 'isChecked') else v.text())}"
                              for k, v in w.spa_w.items()))
        step("Trace A/B/C Zustand lesen", w.trace_get)
        for n, c in w.tr_ctl.items():
            log(f"  Trace {'ABC'[n-1]}: View={c['view'].isChecked()} {c['write'].currentText()} {c['op'].currentText()}")
        step("Spektrum lesen (keine Einstellungen senden)", w.measure_spa)
    else:
        log(f"  (Modus {m}: keine Messfunktion)")
        return
    for name, t in w.traces.items():
        f, y = t["f"], t["y"]
        log(f"  {name}: {len(y)} Punkte, {f[0]/1e6:.3f} .. {f[-1]/1e6:.3f} MHz, erster Wert {y[0]} {t['unit']}")
        g.write_csv(os.path.join(OUT, f"kurve_{m}_{name.split()[0]}.csv"), f, y, ("Frequenz_Hz", t["unit"]))
    if w.traces:
        w.marker_table.selectRow(0)
        w.marker_search("max")
        w.marker_table.selectRow(1)
        w.marker_search("min")
        log(f"  Marker: M1 {w.marker_table.item(0, 3).text()} bei {w.markers[0]['freq'].value():.4f} MHz, "
            f"M2 {w.marker_table.item(1, 3).text()}, Delta {w.marker_table.item(1, 5).text()}")
    grab(f"gui_messung_{m}")
    # Auto Read: 3 Messungen im Abstand 2 s, danach Excel
    w.auto_int.setValue(2.0)
    w.auto_count.setValue(3)
    w.auto_rec.setChecked(True)
    t0 = time.time()
    w.auto_sweep.setChecked(True)
    log("\n=== Auto Read (3 x, 2 s, Single Sweep)")
    n0 = len(DIALOGS)
    w.btn_auto.setChecked(True)
    while w.btn_auto.isChecked() and time.time() - t0 < 120:
        app.processEvents()
        time.sleep(0.05)
    wait_idle()
    if len(w.records) >= 2:
        k = next(iter(w.records[0][1]))
        a_, b_ = w.records[0][1][k][1], w.records[-1][1][k][1]
        log(f"  {k}: {sum(x != y for x, y in zip(a_, b_))} von {len(a_)} Punkten zwischen 1. und letzter Messung verschieden")
    log(f"  {w.auto_status.text()}  -> {'OK' if len(w.records) == 3 and len(DIALOGS) == n0 else 'FEHLER'}"
        f" ({time.time() - t0:.1f} s)")
    xp = os.path.join(OUT, f"messung_{m}.xlsx")
    g.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (xp, ""))
    w.save_xlsx()
    try:
        import openpyxl
        wb = openpyxl.load_workbook(xp)
        log(f"  Excel {xp}: Blaetter {wb.sheetnames}")
    except Exception as exc:  # noqa: BLE001
        log(f"  !! Excel nicht lesbar: {exc}")


def screenshot_current():
    m = w.cur_mode
    w.img_bytes = None
    w.tabs.setCurrentIndex(2)
    step(f"Bildschirmfoto im Modus {m}", w.screenshot)
    if w.img_bytes:
        p = os.path.join(OUT, f"geraet_{m}_{time.strftime('%H%M%S')}.jpg")
        open(p, "wb").write(w.img_bytes)
        log(f"  {len(w.img_bytes)} Bytes -> {p}")
    grab(f"gui_bildschirm_{m}")


grab("gui_00_start")
step("Verbinden", w.toggle_connect)
log(f"  Geraet: {w.idn_label.text()}  Modus: {w.cur_mode}")
start_mode = w.cur_mode
check_tab(start_mode)
grab("gui_01_verbunden")

w.tabs.setCurrentIndex(1)
step("Dateiliste intern", w.refresh_files)
log(f"  {w.files.rowCount()} Eintraege")
grab("gui_02_dateien")

measure_current()
screenshot_current()

if "--switch" in sys.argv:
    other = "SPA" if start_mode != "SPA" else "MWVNA"
    for target in (other, start_mode):
        w.mode_box.setCurrentIndex(w.mode_box.findData(target))
        step(f"Modus setzen -> {target}", w.set_mode)
        log(f"  Modus laut Programm: {w.cur_mode}")
        check_tab(target)
        measure_current()
        screenshot_current()

w.tabs.setCurrentIndex(3)
step("SCPI-Konsole *IDN?", lambda: (w.cmd.setCurrentText("*IDN?"), w.send_cmd()))
log("  Konsole: " + w.console.toPlainText().strip().splitlines()[-1])

if w.dev:
    w.toggle_connect()
log(f"\nDialoge/Fehler insgesamt: {len(DIALOGS)}")
for d in DIALOGS:
    log("  ", d[0], d[1], "|", d[2].replace("\n", " ")[:300])
open(os.path.join(OUT, "scpi_protokoll.txt"), "w", encoding="utf-8").write(w.log_view.toPlainText())
LOG.close()
