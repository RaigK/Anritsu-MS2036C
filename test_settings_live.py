#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Prueft am echten Geraet, ob sich Messeinstellungen per SCPI setzen lassen.
Jede Einstellung wird gesichert, auf einen Testwert gesetzt, zurueckgelesen
und am Ende wieder auf den Originalwert gestellt.

Aufruf:  python test_settings_live.py            (nur aktueller Modus)
         python test_settings_live.py --both     (auch anderen Modus, danach zurueck)
Ergebnis: test_out\\settings_log.txt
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
    """Sichern -> Testwert setzen -> pruefen -> zuruecksetzen -> pruefen."""
    query = setcmd + "?"
    orig = dev.try_query(query, 4000)
    if orig is None:
        log(f"[--] {label}: Abfrage {query} ohne Antwort, uebersprungen")
        RESULTS.append((label, "keine Abfrage"))
        return
    dev.write(f"{setcmd} {test_value}")
    time.sleep(settle)
    got = dev.try_query(query, 4000)
    ok = got is not None and same(got, test_value, tol)
    dev.write(f"{setcmd} {orig.strip(chr(34))}")
    time.sleep(settle)
    back = dev.try_query(query, 4000)
    restored = back is not None and same(back, orig, 1e-6)
    status = "OK" if ok else "NICHT UEBERNOMMEN"
    log(f"[{'OK' if ok else '!!'}] {label}: original={orig}  gesetzt={test_value}  gelesen={got}"
        f"  -> {status}; zurueck={back} {'(wiederhergestellt)' if restored else '(!! NICHT wiederhergestellt)'}")
    RESULTS.append((label, status + ("" if restored else ", Original NICHT wiederhergestellt")))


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
    log(f"[{'OK' if ok else '!!'}] Einzelsweep: CONT OFF -> {off}, INIT:IMM, Geraet antwortet={alive}, "
        f"zurueck CONT -> {back}")
    RESULTS.append(("Einzelsweep (INIT:CONT OFF + INIT:IMM)", "OK" if ok else "FEHLER"))


def test_vna(dev):
    log("\n=== VNA-Modus (MWVNA)")
    start = num(dev.query(":SENSe:FREQuency:STARt?"))
    stop = num(dev.query(":SENSe:FREQuency:STOP?"))
    span = stop - start
    check(dev, "VNA Startfrequenz", ":SENSe:FREQuency:STARt", f"{start + span * 0.1:.0f}", tol=1e-4)
    check(dev, "VNA Stoppfrequenz", ":SENSe:FREQuency:STOP", f"{stop - span * 0.1:.0f}", tol=1e-4)
    pts = int(num(dev.query(":SENSe:SWEep:POINts?")))
    check(dev, "VNA Punkte", ":SENSe:SWEep:POINts", "101" if pts != 101 else "201", tol=0)
    ifbw = num(dev.query(":SENSe:SWEep:IFBW?"))
    check(dev, "VNA IF-Bandbreite", ":SENSe:SWEep:IFBW", "1000" if ifbw != 1000 else "10000", tol=0)
    sp = dev.query(":SENSe:TRACe1:SPARams?").strip('"')
    check(dev, "VNA S-Parameter Spur 1", ":SENSe:TRACe1:SPARams", "S21" if sp != "S21" else "S11")
    fmt = dev.query(":CALCulate1:FORMat?").strip('"')
    check(dev, "VNA Darstellung (Format)", ":CALCulate1:FORMat", "PHASe" if fmt.upper() != "PHAS" else "LMAG")
    sweep_test(dev)
    # Ueber die Programmfunktion vna_setup (wie Oberflaeche), danach zurueck
    o = {k: dev.query(q) for k, q in (("start", ":SENSe:FREQuency:STARt?"),
                                       ("stop", ":SENSe:FREQuency:STOP?"),
                                       ("points", ":SENSe:SWEep:POINts?"))}
    dev.vna_setup(start=100e6, stop=1e9, points=101)
    time.sleep(2)
    f, y = dev.vna_read()
    ok = len(y) == 101 and abs(f[0] - 100e6) < 1e3 and abs(f[-1] - 1e9) < 1e3
    log(f"[{'OK' if ok else '!!'}] vna_setup(100 MHz..1 GHz, 101 Pkt) -> {len(y)} Punkte, "
        f"{f[0]/1e6:.3f}..{f[-1]/1e6:.3f} MHz")
    RESULTS.append(("vna_setup + vna_read", "OK" if ok else "FEHLER"))
    dev.vna_setup(start=num(o["start"]), stop=num(o["stop"]), points=int(num(o["points"])))
    log(f"  zurueckgesetzt auf {o}")


def spa_snapshot(dev):
    return dev.spa_get_settings(), {n: dev.trace_state(n) for n in (1, 2, 3)}


def spa_restore(dev, snap):
    """Stellt den kompletten SPA-Zustand wieder her (Span-Aenderungen verschieben sonst Center)."""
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
        # Reihenfolge: View, Write, dann Operation (# of Averages ist schon gesetzt,
        # das Setzen der Mittelungszahl schaltet Trace A sonst auf Average)
        if t["view"] is not None:
            dev.trace_view(n, t["view"])
            time.sleep(1.5)
        if t["write"] is not None:
            dev.trace_write(n, t["write"])
            time.sleep(1.5)
        if t["operation"] and t["operation"].upper() != "NONE":
            dev.trace_operation(n, t["operation"])
        time.sleep(1.5)  # Geraet braucht Zeit, schnelle Folgebefehle gehen sonst verloren
    time.sleep(1)
    now = spa_snapshot(dev)
    diff = [k for k in st if k in now[0] and not same(now[0][k], st[k], 1e-4)]
    log("SPA-Zustand wiederhergestellt" if not diff else f"!! SPA-Zustand weicht ab bei: {diff}")


def test_spa(dev):
    log("\n=== SPA-Modus")
    start = num(dev.query(":SENSe:FREQuency:STARt?"))
    stop = num(dev.query(":SENSe:FREQuency:STOP?"))
    span = stop - start
    check(dev, "SPA Startfrequenz", ":SENSe:FREQuency:STARt", f"{start + span * 0.1:.0f}", tol=1e-4)
    check(dev, "SPA Stoppfrequenz", ":SENSe:FREQuency:STOP", f"{stop - span * 0.1:.0f}", tol=1e-4)
    cen = dev.try_query(":SENSe:FREQuency:CENTer?")
    if cen:
        check(dev, "SPA Mittenfrequenz", ":SENSe:FREQuency:CENTer", f"{num(cen) + 1e6:.0f}", tol=1e-4)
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
        check(dev, "SPA Referenzpegel", ":DISPlay:WINDow:TRACe:Y:SCALe:RLEVel",
              f"{num(ref) - 10:.1f}", tol=1e-3)
    else:
        log("[--] SPA Referenzpegel: Abfrage ohne Antwort")
        RESULTS.append(("SPA Referenzpegel", "keine Abfrage"))
    sweep_test(dev)
    o = {k: dev.query(q) for k, q in (("start", ":SENSe:FREQuency:STARt?"),
                                       ("stop", ":SENSe:FREQuency:STOP?"))}
    dev.spa_setup(start=num(o["start"]) + 1e6, stop=num(o["stop"]) - 1e6)
    time.sleep(2)
    f, y = dev.spa_read()
    ok = abs(f[0] - (num(o["start"]) + 1e6)) < 1e3 and abs(f[-1] - (num(o["stop"]) - 1e6)) < 1e3
    log(f"[{'OK' if ok else '!!'}] spa_setup(Start+1 MHz, Stopp-1 MHz) -> {len(y)} Punkte, "
        f"{f[0]/1e6:.3f}..{f[-1]/1e6:.3f} MHz")
    RESULTS.append(("spa_setup + spa_read", "OK" if ok else "FEHLER"))
    dev.spa_setup(start=num(o["start"]), stop=num(o["stop"]))
    log(f"  zurueckgesetzt auf {o}")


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
        log(f"Modus {m}: keine Einstellungstests")


dev = M2036C(DEFAULT_ADDRESS, 20000)
log("Geraet:", dev.idn())
first = dev.mode().strip('"').upper()
log("Startmodus:", first)
SNAP = None
run_for_mode(dev, first)
if "--both" in sys.argv:
    other = "SPA" if first == "MWVNA" else "MWVNA"
    log(f"\nWechsle nach {other} ...")
    if first == "SPA":
        SNAP = spa_snapshot(dev)  # Stand nach eigenem Test, wird nach Rueckwechsel wieder gesetzt
    dev.set_mode(other)
    run_for_mode(dev, other)
    log(f"\nWechsle zurueck nach {first} ...")
    dev.set_mode(first)
    if SNAP:
        spa_restore(dev, SNAP)
log("Endmodus:", dev.mode())
log("\n=== Zusammenfassung")
for k, v in RESULTS:
    log(f"  {k:<42} {v}")
dev.close()
LOG.close()
