#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Checks the Trace A/B/C commands on a real instrument in Spectrum mode.
The state is saved first and restored at the end.
Usage: python test_trace_live.py     Result: test_out\\trace_log.txt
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
log("Instrument:", dev.idn())
m = dev.mode().upper()
log("Mode:", m)
if m != "SPA":
    log("Not in Spectrum mode, test skipped.")
    sys.exit(0)

log("\nSettings (spa_get_settings):")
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
    log(f"[{'OK' if ok else '!!'}] {label}: expected {expect}, read {got}")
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
    log("A->B sent, instrument responds:", dev.try_query("*IDN?") is not None)
    dev.trace_exchange()
    time.sleep(1)
    log("B<->C sent, instrument responds:", dev.try_query("*IDN?") is not None)
    for n in (1, 2, 3):
        f, y = dev.spa_read(n)
        log(f"  :TRACe:DATA? {n} -> {len(y)} points")
finally:
    log("\nRestoring ...")
    for n in (1, 2, 3):
        o = orig[n]
        if orig_op_raw[n]:
            dev.trace_operation(n, orig_op_raw[n].strip('"'))
        if o["write"] is not None:
            dev.trace_write(n, o["write"])
        if o["view"] is not None:
            dev.trace_view(n, o["view"])
        time.sleep(0.5)
    dev.trace_view(1, True)  # make Trace A active again
    if orig[1]["view"] is False:
        dev.trace_view(1, False)
    back = {n: dev.trace_state(n) for n in (1, 2, 3)}
    log("After:", back, "-> restored" if back == orig else "-> !! DIFFERENCE")
log("\nSummary:")
for k, ok in res:
    log(f"  {k:<16} {'OK' if ok else 'ERROR'}")
dev.close()
LOG.close()
