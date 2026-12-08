"""Diagnostyka sprzętu robota XY.

    py -m xytest            (Windows, w katalogu GUI)
    py -m xytest COM5
    python3 -m xytest /tmp/xy_sim
"""
import argparse
import os
import sys
import time

import serial.tools.list_ports

from . import tests
from .link import Link, LinkError
from .ui import STATUS_FAIL, STATUS_OK, STATUS_SKIP, STATUS_WARN, ConsoleUI

MENU = [
    ("1", "Wejścia: krańcówki, przycisk B1, czujniki", "bez ruchu"),
    ("2", "Ruch osi: kierunek i płynność", "10 mm"),
    ("k", "Kierunek: jazda ciągła do MAX albo MIN, aż ją zatrzymasz", "bez enkodera"),
    ("3", "Oś z krańcówkami: zadziałanie, powtarzalność, długość", "cała droga"),
    ("4", "Enkoder: kierunek, przelicznik, gubienie kroków", "zadana odległość albo krańcówka-krańcówka"),
    ("5", "Prędkość graniczna", "do 2× max_speed"),
    ("6", "Chwytak (serwo)", ""),
    ("7", "Obie osie naraz: bazowanie i wzór ruchów MOVE po całej przestrzeni", "kilka minut"),
    ("d", "Długość osi: 3 wolne przejazdy krańcówka–krańcówka, mm z enkodera i mechaniki", "cała droga, kilka minut"),
    ("e", "Enkoder → mm: przelicz impulsy (600 imp./obr.) na odległość, także na żywo", "bez ruchu"),
    ("m", "Pomiar drogi: przejazd o zadane mm, kroki vs enkoder vs linijka", ""),
    ("j", "Ruch ręczny osi (np. ustawienie na środku)", ""),
    ("a", "Wszystko po kolei (1 → 6)", ""),
    ("r", "Podsumowanie i zapis raportu", ""),
    ("q", "Wyjście", ""),
]
AXIS_TESTS = {"2": tests.test_axis_motion, "3": tests.test_axis_limits,
              "4": tests.test_encoder, "5": tests.test_speed}


def choose_port(ui):
    ports = [p.device for p in serial.tools.list_ports.comports()]
    if os.path.exists("/tmp/xy_sim"):
        ports.append("/tmp/xy_sim")
    if not ports:
        ui.say("Nie znaleziono portów. Podłącz Nucleo przez USB.")
        return None
    for i, p in enumerate(ports, 1):
        ui.say(f"{i}. {p}")
    while True:
        a = ui.text(f"Numer portu [1-{len(ports)}]:")
        if a.isdigit() and 1 <= int(a) <= len(ports):
            return ports[int(a) - 1]


def ask_axes(ui):
    a = ui.ask("Która oś?", {"x": "X", "y": "Y", "o": "obie"}, "o")
    return ["X", "Y"] if a == "o" else [a.upper()]


def run_test(s, key, axes=None):
    try:
        if key == "1":
            tests.test_inputs(s)
        elif key == "6":
            tests.test_gripper(s)
        elif key == "7":
            tests.test_both_axes(s)
        else:
            for ax in axes or ask_axes(s.ui):
                try:
                    AXIS_TESTS[key](s, ax)
                except tests.Abort:
                    pass
    except tests.Abort:
        pass
    except KeyboardInterrupt:
        s.link.stop()
        if s.report:
            s.check(STATUS_SKIP, "Przerwane przez operatora (Ctrl+C)")
    except LinkError as e:
        s.link.stop()
        if s.report:
            s.check(STATUS_FAIL, f"Błąd komunikacji: {e}")


def summary(s):
    ui = s.ui
    ui.title("Podsumowanie")
    if not s.reports:
        ui.say("Brak wykonanych testów.")
    for r in s.reports:
        ui.result(r.status, r.title)
    lines = report_text(s)
    if ui.yes_no("Zapisać raport do pliku?", "t"):
        name = time.strftime("raport_diagnostyki_%Y%m%d_%H%M.txt")
        with open(name, "w", encoding="utf-8") as f:
            f.write(lines)
        ui.say(f"Zapisano: {os.path.abspath(name)}")


def report_text(s):
    out = [f"Diagnostyka robota XY - {time.strftime('%Y-%m-%d %H:%M')}",
           f"Port: {s.link.port}   Firmware: {s.version}", ""]
    for c in s.cfg.values():
        out.append(f"Oś {c.name}: cal {c.cal_um} um / {c.cal_steps} kroków / {c.cal_counts} imp., "
                   f"max_speed {c.max_speed}, accel {c.accel}, dir_invert {c.dir_inv}, enc_invert {c.enc_inv}")
    for r in s.reports:
        out += ["", f"== {r.title}  [{r.status}]"]
        for ch in r.checks:
            out.append(f"  [{ch.status}] {ch.text}")
            for h in ch.hint.splitlines():
                out.append(f"          → {h}")
        if r.table:
            widths = [max(len(row[i]) for row in r.table) for i in range(len(r.table[0]))]
            for row in r.table:
                out.append("    " + "  ".join(v.rjust(w) for v, w in zip(row, widths)))
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xytest", description="Diagnostyka sprzętu robota XY")
    ap.add_argument("port", nargs="?", help="np. COM5 albo /tmp/xy_sim")
    args = ap.parse_args(argv)
    ui = ConsoleUI()
    ui.title("Diagnostyka robota XY")
    ui.say("Testy używają trybu serwisowego firmware: osie ruszają się bez bazowania i bez soft limitów,")
    ui.say("ale każda krańcówka i przycisk B1 zatrzymują ruch. Trzymaj rękę przy wyłączniku zasilania silników.")
    port = args.port or choose_port(ui)
    if not port:
        return 1
    try:
        link = Link(port)
    except LinkError as e:
        ui.result(STATUS_FAIL, str(e))
        return 1
    s = tests.Session(link, ui)
    try:
        if not s.connect():
            return 1
        while True:
            ui.title("Menu")
            for k, name, note in MENU:
                ui.say(f"{k}  {name}" + (f"   ({note})" if note else ""))
            key = ui.text("Wybierz:").lower()
            if key == "q":
                break
            if key == "k":
                for ax in ask_axes(ui):
                    try:
                        tests.test_direction_run(s, ax)
                    except (tests.Abort, LinkError):
                        link.stop()
                continue
            if key == "d":
                for ax in ask_axes(ui):
                    try:
                        tests.test_axis_length(s, ax)
                    except (tests.Abort, LinkError, KeyboardInterrupt):
                        link.stop()
                continue
            if key == "e":
                try:
                    tests.test_encoder_mm(s)
                except (tests.Abort, LinkError, KeyboardInterrupt):
                    pass
                continue
            if key == "m":
                for ax in ask_axes(ui):
                    try:
                        tests.test_distance(s, ax)
                    except (tests.Abort, LinkError, KeyboardInterrupt):
                        link.stop()
                continue
            if key == "j":
                for ax in ask_axes(ui):
                    try:
                        tests.manual_jog(s, ax)
                    except (tests.Abort, LinkError, KeyboardInterrupt):
                        link.stop()
            if key == "r":
                summary(s)
            elif key == "a":
                axes = ask_axes(ui)
                for k in ("1", "2", "3", "4", "5", "6"):
                    run_test(s, k, axes)
                summary(s)
            elif key in ("1", "2", "3", "4", "5", "6", "7"):
                run_test(s, key)
    except KeyboardInterrupt:
        link.stop()
    finally:
        s.service_off()
        ui.say("Tryb serwisowy wyłączony. Przed pracą robota zbazuj osie.")
        link.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
