#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Prueft im Spectrum-Modus die Trace-A/B/C-Befehle am echten Geraet.
Zustand wird vorher gesichert und am Ende wiederhergestellt.
Aufruf: python test_trace_live.py     Ergebnis: test_out\\trace_log.txt
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m2036c import M2036C, DEFAULT_ADDRESS  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_out")
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "trace_log.txt"), "w", encoding="utf-8")


def log(*a):
    line = " ".join(str(x) for x in a)
    print(line)
    LOG.write(line + "\n")
    LOG.flush()


dev = M2036C(DEFAULT_ADDRESS, 20000)
log("Geraet:", dev.idn())
m = dev.mode().upper()
log("Modus:", m)
if m != "SPA":
    log("Nicht im Spectrum-Modus, Test uebersprungen.")
    sys.exit(0)

log("\nEinstellungen (spa_get_settings):")
for k, v in dev.spa_get_settings().items():
    log(f"  {k:<16} {v}")
orig = {n: dev.trace_state(n) for n in (1, 2, 3)}
orig_op_raw = {n: dev.try_query(f":TRACe{n}:OPERation?", 3000) for n in (1, 2, 3)}
log("\nOriginal:", orig, orig_op_raw)
for n in (1, 2, 3):
    log(f"  Preamble {n}:", dict(list(dev.trace_preamble(n).items())[:8]))

res = []


def chk(label, fn, n, key, expect):
    fn()
    time.sleep(1.0)
    st = dev.trace_state(n)
    got = st[key]
    ok = (got == expect) if not isinstance(expect, str) else (got or "").upper().startswith(expect.upper()[:4])
    log(f"[{'OK' if ok else '!!'}] {label}: erwartet {expect}, gelesen {got}")
    res.append((label, ok))


try:
    chk("Trace B View", lambda: dev.trace_view(2, True), 2, "view", True)
    chk("Trace B Hold", lambda: dev.trace_write(2, False), 2, "write", False)
    chk("Trace B Write", lambda: dev.trace_write(2, True), 2, "write", True)
    chk("Max Hold->B", lambda: dev.trace_operation(2, "MAXHold"), 2, "operation", "MAXH")
    chk("Min Hold->B", lambda: dev.trace_operation(2, "MINHold"), 2, "operation", "MINH")
    chk("Trace C View", lambda: dev.trace_view(3, True), 3, "view", True)
    chk("A-B->C", lambda: dev.trace_operation(3, "A-B"), 3, "operation", "A-B")
    chk("Max Hold->A", lambda: dev.trace_operation(1, "MAXHold"), 1, "operation", "MAXH")
    chk("Normal->A", lambda: dev.trace_operation(1, "NORMal"), 1, "operation", "NORM")
    dev.trace_copy(2)
    time.sleep(1)
    log("A->B gesendet, Geraet antwortet:", dev.try_query("*IDN?") is not None)
    dev.trace_exchange()
    time.sleep(1)
    log("B<->C gesendet, Geraet antwortet:", dev.try_query("*IDN?") is not None)
    for n in (1, 2, 3):
        f, y = dev.spa_read(n)
        log(f"  :TRACe:DATA? {n} -> {len(y)} Punkte")
finally:
    log("\nZuruecksetzen ...")
    for n in (1, 2, 3):
        o = orig[n]
        if orig_op_raw[n]:
            dev.trace_operation(n, orig_op_raw[n].strip('"'))
        if o["write"] is not None:
            dev.trace_write(n, o["write"])
        if o["view"] is not None:
            dev.trace_view(n, o["view"])
        time.sleep(0.5)
    dev.trace_view(1, True)  # Trace A wieder aktiv
    if orig[1]["view"] is False:
        dev.trace_view(1, False)
    back = {n: dev.trace_state(n) for n in (1, 2, 3)}
    log("Nachher:", back, "-> wiederhergestellt" if back == orig else "-> !! ABWEICHUNG")
log("\nZusammenfassung:")
for k, ok in res:
    log(f"  {k:<16} {'OK' if ok else 'FEHLER'}")
dev.close()
LOG.close()
