"""Badania regulatora położenia (XY-FW 2.3): te same ruchy w trybach OL / KOR / FFP / FFPI.

Dla każdego trybu: dojazd na start, opcjonalnie LOSE (zgubione kroki), LOG, ruch testowy, DUMP.
Każdy przebieg trafia do CSV  RRRR-MM-DD_HHMM_<oś>_<tryb>.csv  (t_ms, r_um, y_um, e_um, u, flagi),
a wskaźniki (jak w wyniki_symulacji.md) do wyniki_<oś>.md; wykresy robi tools/wskazniki.py.

Uruchomienie (w katalogu GUI):

    py -m tools.badania COM5 --axis X --start 100000 --target 250000 --lose 32 --lose-ms 300 --out ..\\..\\..\\Studia\\inzynierka\\10_Badania\\dane
    py -m tools.badania COM5 --axis Y --start 20000 --target 60000 --speed 80 --lose 64

Bufor logu: 3000 próbek, więc przy --div 1 ruch do 3 s (X 150 mm ~ 2,6 s, Y 40 mm przy 80% ~ 2,4 s).
Robot musi być zbazowany (albo --home). Druga oś stoi w bieżącym miejscu.
Na wirtualnym robocie: cd test && make xy_sim && ./xy_sim, potem port /tmp/xy_sim.
"""
import argparse
import csv
import datetime as dt
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from xytest.link import Link, LinkError, Rejected  # noqa: E402
from tools.wskazniki import Run, table_md  # noqa: E402

MODES = ("OL", "KOR", "FFP", "FFPI")


class LogLink(Link):
    """Link, który zbiera linie L z DUMP (zwykły trzyma tylko 200 ostatnich linii bez numeru)."""

    def __init__(self, *a, **kw):
        self.samples = []
        super().__init__(*a, **kw)

    def _on_line(self, line):
        if line.startswith("L "):
            try:
                self.samples.append([int(v) for v in line.split()[1:6]])
            except ValueError:
                pass
            return
        super()._on_line(line)


def move_to(link, axis, value_um, other_um, speed, timeout):
    x, y = (value_um, other_um) if axis == "X" else (other_um, value_um)
    t0 = time.monotonic()
    ok, fields, _ = link.motion(f"MOVE {x} {y} {speed}", timeout)
    if not ok:
        raise LinkError(f"MOVE {x} {y}: przerwany ({' '.join(fields)})")
    return time.monotonic() - t0, [int(v) for v in fields[:2]]


def one_mode(link, a, mode, stamp):
    link.cmd(f"CTRL {mode}")
    if a.gains:
        link.cmd(f"GAINS {a.axis} {a.gains.replace(',', ' ')}")
    st = link.settle()
    other = st.y_um if a.axis == "X" else st.x_um
    lo, hi = a.other_range
    other = min(max(other, lo), hi)          # pozycja z enkodera bywa o impuls poza soft limitem
    move_to(link, a.axis, a.start, other, a.speed, a.timeout)
    time.sleep(0.3)

    if a.lose:
        link.cmd(f"LOSE {a.axis} {a.lose} {a.lose_ms}")
    link.cmd(f"LOG {a.axis} {a.div}")
    t_done, pos = move_to(link, a.axis, a.target, other, a.speed, a.timeout)
    fields = link.cmd("CTRL")                       # tryb, korekty X, korekty Y
    corr = int(fields[1 if a.axis == "X" else 2])

    link.samples = []
    head = link.cmd("DUMP", timeout=120.0)          # OK DUMP n dziel oś tryb
    n = int(head[1])
    if len(link.samples) != n:
        raise LinkError(f"DUMP: odebrano {len(link.samples)} z {n} próbek")

    name = f"{stamp}_{a.axis}_{mode}.csv"
    path = os.path.join(a.out, name)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t_ms", "r_um", "y_um", "e_um", "u", "flagi"])
        for t, r, y, u, fl in link.samples:
            w.writerow([t, r, y, r - y, u, fl])

    final_um = pos[0] if a.axis == "X" else pos[1]
    run = Run.from_csv(path, mode=mode, axis=a.axis, target_um=a.target, final_um=final_um,
                       t_done_s=t_done, corrections=corr, tol_um=a.tol)
    print(f"  {mode:4s}: {n} próbek, DONE {final_um} um po {t_done:.2f} s, korekty {corr} -> {name}")
    return run


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("port")
    p.add_argument("--axis", choices=("X", "Y"), default="X")
    p.add_argument("--start", type=int, default=100000, help="pozycja startowa osi [um]")
    p.add_argument("--target", type=int, default=250000, help="cel ruchu testowego [um]")
    p.add_argument("--speed", type=int, default=100, help="prędkość [%%] (Y w badaniach <= 80)")
    p.add_argument("--modes", default=",".join(MODES))
    p.add_argument("--lose", type=int, default=0, help="zgubione kroki (LOSE), 0 = bez zakłócenia")
    p.add_argument("--lose-ms", type=int, default=300)
    p.add_argument("--div", type=int, default=1, help="próbka co ile ms (bufor: 3000 próbek)")
    p.add_argument("--gains", help="kp,ki[,fb] dla FFP/FFPI (domyślnie z firmware)")
    p.add_argument("--tol", type=int, help="tolerancja [um] do wskaźników (domyślnie X 200, Y 60)")
    p.add_argument("--home", action="store_true", help="najpierw HOME")
    p.add_argument("--timeout", type=float, default=60.0)
    p.add_argument("--out", default="badania")
    a = p.parse_args(argv)
    if a.tol is None:
        a.tol = 200 if a.axis == "X" else 60
    modes = [m.strip().upper() for m in a.modes.split(",") if m.strip()]
    for m in modes:
        if m not in MODES:
            p.error(f"nieznany tryb {m}")
    os.makedirs(a.out, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")

    try:
        link = LogLink(a.port)
    except LinkError as e:
        print(f"BŁĄD: {e}")
        return 1
    runs = []
    try:
        link.telemetry(fresh_after=0, timeout=2.0)
        if a.home:
            ok, fields, _ = link.motion("HOME", 120.0)
            if not ok:
                raise LinkError(f"HOME: {' '.join(fields)}")
        info = link.cmd("INFO")                 # X min max dł. Y min max dł.
        k = info.index("Y" if a.axis == "X" else "X")
        a.other_range = (int(info[k + 1]), int(info[k + 2]))
        print(f"Oś {a.axis}: {a.start} -> {a.target} um, {a.speed}%, LOSE {a.lose} po {a.lose_ms} ms")
        for m in modes:
            runs.append(one_mode(link, a, m, stamp))
    except (LinkError, Rejected) as e:
        print(f"BŁĄD: {e}")
        return 1
    except KeyboardInterrupt:
        link.stop()
        print("przerwano")
        return 1
    finally:
        try:
            link.cmd("CTRL KOR")
        except LinkError:
            pass
        link.close()

    title = (f"{a.axis}: {a.start / 1000:g} -> {a.target / 1000:g} mm, v = {a.speed}%, "
             f"LOSE {a.lose} kroków po {a.lose_ms} ms" if a.lose else
             f"{a.axis}: {a.start / 1000:g} -> {a.target / 1000:g} mm, v = {a.speed}%, bez zakłóceń")
    md = table_md(runs, title)
    path = os.path.join(a.out, f"{stamp}_{a.axis}_wyniki.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    print()
    print(md)
    print(f"Zapisano: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
