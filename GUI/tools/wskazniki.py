"""Wskaźniki i wykresy z przebiegów zapisanych przez tools/badania.py.

Wskaźniki jak w inzynierka/07_Sterowanie_JM/obliczenia/wyniki_symulacji.md:
max|e| i RMS e w trakcie profilu, błąd końcowy, czas do DONE, czas profilu, korekty VERIFY.

    py -m tools.wskazniki plik1.csv plik2.csv ... [--png wykres.png]

Uwaga: log obejmuje jeden ruch (od startu do końca, w FFP/FFPI z dojazdem regulatora).
Korekty VERIFY w trybie KOR to osobne ruchy - widać je w kolumnach "błąd końcowy" (z DONE) i "czas do DONE".
"""
import argparse
import csv
import math
import os
import sys
from dataclasses import dataclass, field

FLAG_REF_DONE, FLAG_SAT, FLAG_LOSS = 1, 2, 4


@dataclass
class Run:
    mode: str
    axis: str
    t: list = field(default_factory=list)
    r: list = field(default_factory=list)
    y: list = field(default_factory=list)
    u: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    target_um: int = None
    final_um: int = None            # z DONE (po VERIFY i ewentualnych korektach)
    t_done_s: float = None          # od wysłania MOVE do DONE (po stronie PC)
    corrections: int = None
    tol_um: int = None

    @classmethod
    def from_csv(cls, path, **meta):
        name = os.path.splitext(os.path.basename(path))[0].split("_")
        run = cls(mode=meta.pop("mode", name[-1]), axis=meta.pop("axis", name[-2]))
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                run.t.append(int(row["t_ms"]))
                run.r.append(int(row["r_um"]))
                run.y.append(int(row["y_um"]))
                run.u.append(int(row["u"]))
                run.flags.append(int(row["flagi"]))
        for k, v in meta.items():
            setattr(run, k, v)
        return run

    @property
    def e(self):
        return [r - y for r, y in zip(self.r, self.y)]

    def in_profile(self):
        return [i for i, f in enumerate(self.flags) if not f & FLAG_REF_DONE]

    def stats(self):
        e = self.e
        idx = self.in_profile() or list(range(len(e)))
        ep = [e[i] for i in idx]
        t_prof = next((self.t[i] for i, f in enumerate(self.flags) if f & FLAG_REF_DONE), self.t[-1])
        final_log = e[-1] if e else 0
        final = (self.target_um - self.final_um) if self.target_um is not None and self.final_um is not None \
            else final_log
        return {
            "max_e": max(abs(v) for v in ep) if ep else 0,
            "rms_e": math.sqrt(sum(v * v for v in ep) / len(ep)) if ep else 0.0,
            "final_log": final_log,
            "final": final,
            "t_prof": t_prof / 1000.0,
            "t_log": self.t[-1] / 1000.0 if self.t else 0.0,
            "t_done": self.t_done_s,
            "corr": self.corrections,
            "max_u": max((abs(v) for v in self.u), default=0),
        }


def _fmt(v, nd=2):
    if v is None:
        return "–"
    return f"{v:.{nd}f}" if isinstance(v, float) else str(v)


def table_md(runs, title=""):
    out = []
    if title:
        out.append(f"## {title}\n")
    out.append("| strategia | max|e| w ruchu [µm] | RMS e w ruchu [µm] | błąd na końcu logu [µm] | "
               "błąd końcowy (DONE) [µm] | T profilu [s] | koniec ruchu [s] | czas do DONE [s] | "
               "korekty VERIFY | max|u| [kroki/s] |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for run in runs:
        s = run.stats()
        out.append(f"| {run.mode} | {s['max_e']} | {s['rms_e']:.0f} | {s['final_log']} | {s['final']} | "
                   f"{s['t_prof']:.2f} | {s['t_log']:.2f} | {_fmt(s['t_done'])} | {_fmt(s['corr'])} | {s['max_u']} |")
    out.append("")
    out.append("Czas do DONE liczy PC (od wysłania MOVE): zawiera VERIFY (100 ms) i korekty; "
               "w ruchach Y bez zapasu prędkości (100%) regulator nadrabia stratę dopiero na hamowaniu.")
    return "\n".join(out) + "\n"


def plot(runs, path, title=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax_e, ax_u) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    for run in runs:
        t = [v / 1000.0 for v in run.t]
        ax_e.plot(t, run.e, label=run.mode, linewidth=1)
        ax_u.plot(t, run.u, label=run.mode, linewidth=1)
        for i, f in enumerate(run.flags):
            if f & FLAG_LOSS:
                ax_e.axvline(t[i], color="0.6", linestyle=":", linewidth=0.8)
    ax_e.set_ylabel("e = r − y [µm]")
    ax_u.set_ylabel("u [kroki/s]")
    ax_u.set_xlabel("t [s]")
    for a in (ax_e, ax_u):
        a.grid(True, alpha=0.3)
    ax_e.legend()
    if title:
        fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="+")
    p.add_argument("--png", help="zapisz wykres e(t) i u(t)")
    p.add_argument("--title", default="")
    a = p.parse_args(argv)
    runs = [Run.from_csv(f) for f in a.csv]
    print(table_md(runs, a.title))
    if a.png:
        plot(runs, a.png, a.title)
        print(f"Wykres: {a.png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
