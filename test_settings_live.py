#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Checks on a real instrument whether measurement settings can be changed via SCPI.
Each setting is saved, set to a test value, read back and finally restored to
its original value.

Usage:   python test_settings_live.py            (current mode only)
         python test_settings_live.py --both     (also the other mode, then back)
Result:  test_out\\settings_log.txt
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m2036c import M2036C, DEFAULT_ADDRESS  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_out")
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "settings_log.txt"), "w", encoding="utf-8")
RESULTS = []


def log(*a):
    line = " ".join(str(x) for x in a)
    print(line)
    LOG.write(line + "\n")
    LOG.flush()


def num(x):
    try:
        return float(str(x).strip('"'))
    except (TypeError, ValueError):
        return None


def same(a, b, tol):
    na, nb = num(a), num(b)
    if na is not None and nb is not None:
        return abs(na - nb) <= tol * max(1.0, abs(nb))
    sa, sb = str(a).strip('"').upper(), str(b).strip('"').upper()
    return sa == sb or (min(len(sa), len(sb)) >= 4 and (sa.startswith(sb) or sb.startswith(sa)))


def check(dev, label, setcmd, test_value, tol=1e-6, settle=1.5):
    """Save -> set test value -> check -> restore -> check."""
    query = setcmd + "?"
    orig = dev.try_query(query, 4000)
    if orig is None:
        log(f"[--] {label}: query {query} got no reply, skipped")
        RESULTS.append((label, "no query"))
        return
    dev.write(f"{setcmd} {test_value}")
    time.sleep(settle)
    got = dev.try_query(query, 4000)
    ok = got is not None and same(got, test_value, tol)
    dev.write(f"{setcmd} {orig.strip(chr(34))}")
    time.sleep(settle)
    back = dev.try_query(query, 4000)
    restored = back is not None and same(back, orig, 1e-6)
    status = "OK" if ok else "NOT APPLIED"
    log(f"[{'OK' if ok else '!!'}] {label}: original={orig}  set={test_value}  read={got}"
        f"  -> {status}; back={back} {'(restored)' if restored else '(!! NOT restored)'}")
    RESULTS.append((label, status + ("" if restored else ", original NOT restored")))


def sweep_test(dev):
    orig = dev.try_query(":INITiate:CONTinuous?")
    log(f"Sweep: :INITiate:CONTinuous? = {orig}")
    dev.write(":INITiate:CONTinuous OFF")
    time.sleep(1)
    off = dev.try_query(":INITiate:CONTinuous?")
    dev.write(":INITiate:IMMediate")
    time.sleep(3)
    alive = dev.try_query("*IDN?") is not None
    dev.write(f":INITiate:CONTinuous {'ON' if (orig or '1').strip() in ('1', 'ON') else 'OFF'}")
    time.sleep(1)
    back = dev.try_query(":INITiate:CONTinuous?")
    ok = (off or "").strip() in ("0", "OFF") and alive
    log(f"[{'OK' if ok else '!!'}] Single sweep: CONT OFF -> {off}, INIT:IMM, instrument responds={alive}, "
        f"back CONT -> {back}")
    RESULTS.append(("Single sweep (INIT:CONT OFF + INIT:IMM)", "OK" if ok else "ERROR"))


def test_vna(dev):
    log("\n=== VNA mode (MWVNA)")
    start = num(dev.query(":SENSe:FREQuency:STARt?"))
    stop = num(dev.query(":SENSe:FREQuency:STOP?"))
    span = stop - start
    check(dev, "VNA start frequency", ":SENSe:FREQuency:STARt", f"{start + span * 0.1:.0f}", tol=1e-4)
    check(dev, "VNA stop frequency", ":SENSe:FREQuency:STOP", f"{stop - span * 0.1:.0f}", tol=1e-4)
    pts = int(num(dev.query(":SENSe:SWEep:POINts?")))
    check(dev, "VNA points", ":SENSe:SWEep:POINts", "101" if pts != 101 else "201", tol=0)
    ifbw = num(dev.query(":SENSe:SWEep:IFBW?"))
    check(dev, "VNA IF bandwidth", ":SENSe:SWEep:IFBW", "1000" if ifbw != 1000 else "10000", tol=0)
    sp = dev.query(":SENSe:TRACe1:SPARams?").strip('"')
    check(dev, "VNA S-parameter trace 1", ":SENSe:TRACe1:SPARams", "S21" if sp != "S21" else "S11")
    fmt = dev.query(":CALCulate1:FORMat?").strip('"')
    check(dev, "VNA display format", ":CALCulate1:FORMat", "PHASe" if fmt.upper() != "PHAS" else "LMAG")
    sweep_test(dev)
    # Via the library function vna_setup (as the GUI does), then restore
    o = {k: dev.query(q) for k, q in (("start", ":SENSe:FREQuency:STARt?"),
                                       ("stop", ":SENSe:FREQuency:STOP?"),
                                       ("points", ":SENSe:SWEep:POINts?"))}
    dev.vna_setup(start=100e6, stop=1e9, points=101)
    time.sleep(2)
    f, y = dev.vna_read()
    ok = len(y) == 101 and abs(f[0] - 100e6) < 1e3 and abs(f[-1] - 1e9) < 1e3
    log(f"[{'OK' if ok else '!!'}] vna_setup(100 MHz..1 GHz, 101 pts) -> {len(y)} points, "
        f"{f[0]/1e6:.3f}..{f[-1]/1e6:.3f} MHz")
    RESULTS.append(("vna_setup + vna_read", "OK" if ok else "ERROR"))
    dev.vna_setup(start=num(o["start"]), stop=num(o["stop"]), points=int(num(o["points"])))
    log(f"  restored to {o}")


def spa_snapshot(dev):
    return dev.spa_get_settings(), {n: dev.trace_state(n) for n in (1, 2, 3)}


def spa_restore(dev, snap):
    """Restores the complete SPA state (span changes would otherwise shift the center)."""
    st, tr = snap
    order = ["Start Freq", "Stop Freq", "Reference Level", "Scale", "Auto Atten", "Atten Lvl", "Pre Amp",
             "Auto RBW", "RBW", "Auto VBW", "VBW", "Detection", "# of Averages", "Continuous"]
    for k in order:
        if k not in st:
            continue
        if (k == "Atten Lvl" and st.get("Auto Atten")) or (k == "RBW" and st.get("Auto RBW")) \
                or (k == "VBW" and st.get("Auto VBW")):
            continue
        v = st[k]
        if k in ("Start Freq", "Stop Freq"):
            v = f"{v:.0f}"
        dev.spa_set(k, v)
        time.sleep(0.4)
    for n, t in tr.items():
        # Order: View, Write, then Operation (# of Averages is already set;
        # setting the average count switches Trace A to Average otherwise)
        if t["view"] is not None:
            dev.trace_view(n, t["view"])
            time.sleep(1.5)
        if t["write"] is not None:
            dev.trace_write(n, t["write"])
            time.sleep(1.5)
        if t["operation"] and t["operation"].upper() != "NONE":
            dev.trace_operation(n, t["operation"])
        time.sleep(1.5)  # instrument needs time, fast follow-up commands get lost otherwise
    time.sleep(1)
    now = spa_snapshot(dev)
    diff = [k for k in st if k in now[0] and not same(now[0][k], st[k], 1e-4)]
    log("SPA state restored" if not diff else f"!! SPA state differs in: {diff}")


def test_spa(dev):
    log("\n=== SPA mode")
    start = num(dev.query(":SENSe:FREQuency:STARt?"))
    stop = num(dev.query(":SENSe:FREQuency:STOP?"))
    span = stop - start
    check(dev, "SPA start frequency", ":SENSe:FREQuency:STARt", f"{start + span * 0.1:.0f}", tol=1e-4)
    check(dev, "SPA stop frequency", ":SENSe:FREQuency:STOP", f"{stop - span * 0.1:.0f}", tol=1e-4)
    cen = dev.try_query(":SENSe:FREQuency:CENTer?")
    if cen:
        check(dev, "SPA center frequency", ":SENSe:FREQuency:CENTer", f"{num(cen) + 1e6:.0f}", tol=1e-4)
    spn = dev.try_query(":SENSe:FREQuency:SPAN?")
    if spn:
        check(dev, "SPA Span", ":SENSe:FREQuency:SPAN", f"{num(spn) * 0.5:.0f}", tol=1e-3)
    rbw = num(dev.query(":SENSe:BANDwidth:RESolution?"))
    check(dev, "SPA RBW", ":SENSe:BANDwidth:RESolution", "30000" if rbw != 30000 else "10000", tol=0)
    vbw = dev.try_query(":SENSe:BANDwidth:VIDeo?")
    if vbw:
        check(dev, "SPA VBW", ":SENSe:BANDwidth:VIDeo", "3000" if num(vbw) != 3000 else "10000", tol=0)
    ref = dev.try_query(":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel?")
    if ref:
        check(dev, "SPA reference level", ":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel",
              f"{num(ref) - 10:.1f}", tol=1e-3)
    else:
        log("[--] SPA reference level: query got no reply")
        RESULTS.append(("SPA reference level", "no query"))
    sweep_test(dev)
    o = {k: dev.query(q) for k, q in (("start", ":SENSe:FREQuency:STARt?"),
                                       ("stop", ":SENSe:FREQuency:STOP?"))}
    dev.spa_setup(start=num(o["start"]) + 1e6, stop=num(o["stop"]) - 1e6)
    time.sleep(2)
    f, y = dev.spa_read()
    ok = abs(f[0] - (num(o["start"]) + 1e6)) < 1e3 and abs(f[-1] - (num(o["stop"]) - 1e6)) < 1e3
    log(f"[{'OK' if ok else '!!'}] spa_setup(start+1 MHz, stop-1 MHz) -> {len(y)} points, "
        f"{f[0]/1e6:.3f}..{f[-1]/1e6:.3f} MHz")
    RESULTS.append(("spa_setup + spa_read", "OK" if ok else "ERROR"))
    dev.spa_setup(start=num(o["start"]), stop=num(o["stop"]))
    log(f"  restored to {o}")


def run_for_mode(dev, m):
    if m == "MWVNA":
        test_vna(dev)
    elif m == "SPA":
        snap = spa_snapshot(dev)
        try:
            test_spa(dev)
        finally:
            spa_restore(dev, snap)
    else:
        log(f"Mode {m}: no settings tests")


dev = M2036C(DEFAULT_ADDRESS, 20000)
log("Instrument:", dev.idn())
first = dev.mode().strip('"').upper()
log("Start mode:", first)
SNAP = None
run_for_mode(dev, first)
if "--both" in sys.argv:
    other = "SPA" if first == "MWVNA" else "MWVNA"
    log(f"\nSwitching to {other} ...")
    if first == "SPA":
        SNAP = spa_snapshot(dev)  # state after own test, restored after switching back
    dev.set_mode(other)
    run_for_mode(dev, other)
    log(f"\nSwitching back to {first} ...")
    dev.set_mode(first)
    if SNAP:
        spa_restore(dev, SNAP)
log("End mode:", dev.mode())
log("\n=== Summary")
for k, v in RESULTS:
    log(f"  {k:<42} {v}")
dev.close()
LOG.close()
