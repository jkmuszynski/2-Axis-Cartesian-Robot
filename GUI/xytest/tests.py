"""Testy sprzętu, od najbezpieczniejszego do najbardziej wymagającego.

  1 Wejścia          krańcówki, B1, czujniki - bez ruchu
  2 Ruch osi         10 mm w obie strony, operator ocenia kierunek i płynność
  3 Oś z krańcówkami dojazd do MIN, odjazd, powtarzalność punktu zadziałania, długość MIN-MAX
  4 Enkoder          kierunek zliczania, przelicznik impulsy/krok, powrót do punktu startu
  5 Prędkość         rosnące prędkości, aż enkoder pokaże zgubione kroki
  6 Chwytak          otwórz / zamknij, strojenie położeń serwa

Każdy test zapisuje wyniki OK / UWAGA / BŁĄD z podpowiedzią, co sprawdzić albo zmienić.
Ruchy są w krokach silnika (TMOVE), więc testy działają także przed kalibracją.
"""
import time
from dataclasses import dataclass, field

from . import pins
from .link import LinkError, Rejected
from .ui import STATUS_FAIL, STATUS_OK, STATUS_SKIP, STATUS_WARN


# ====================================================================== dane

@dataclass
class AxisCfg:
    name: str
    cal_um: int
    cal_steps: int
    cal_counts: int
    max_speed: int
    start_speed: int
    accel: int
    home_fast: int
    home_slow: int
    backoff_um: int
    dir_inv: int
    enc_inv: int

    @property
    def um_per_step(self):
        return self.cal_um / self.cal_steps

    @property
    def counts_per_step(self):
        return self.cal_counts / self.cal_steps

    @property
    def um_per_count(self):
        return self.cal_um / self.cal_counts

    def steps(self, mm):
        return round(mm * 1000 / self.um_per_step)

    @property
    def backoff_steps(self):
        return self.steps(self.backoff_um / 1000)

    def drift_tolerance_counts(self):
        """Dopuszczalny błąd powrotu: 2 kroki silnika, ale nie mniej niż 3 impulsy enkodera."""
        return max(3, round(2 * self.counts_per_step))


@dataclass
class Check:
    status: str
    text: str
    hint: str = ""


@dataclass
class Report:
    title: str
    checks: list = field(default_factory=list)
    table: list = field(default_factory=list)       # wiersze (lista napisów), pierwszy = nagłówek

    @property
    def status(self):
        order = [STATUS_FAIL, STATUS_WARN, STATUS_OK, STATUS_SKIP]
        found = {c.status for c in self.checks}
        for s in order:
            if s in found:
                return s
        return STATUS_SKIP


class Abort(Exception):
    """Test nie może być kontynuowany (wynik już zapisany)."""


def _sign(v):
    return (v > 0) - (v < 0)


def _flip_hint(field_name, cfg):
    cur = cfg.dir_inv if field_name == "dir_invert" else cfg.enc_inv
    hint = f"W Core/Src/config.c dla osi {cfg.name} ustaw .{field_name} = {1 - cur} (bez przepinania kabli)."
    if field_name == "dir_invert":
        hint += "\nPo zmianie wgraj firmware i powtórz też test 4 - zmienia się wtedy znak zliczania enkodera."
    return hint


# ====================================================================== sesja

class Session:
    def __init__(self, link, ui):
        self.link = link
        self.ui = ui
        self.cfg = {}
        self.version = "?"
        self.reports = []
        self.report = None
        self.dir_ok = {}           # oś -> True/False/None (wynik testu 2)
        self.centered = {}         # oś -> oś stoi na środku (po teście 3)
        self.limits_connected = True

    # ---------------------------------------------------------------- wyniki

    def begin(self, title):
        self.report = Report(title)
        self.reports.append(self.report)
        self.ui.title(title)

    def check(self, status, text, hint=""):
        self.report.checks.append(Check(status, text, hint))
        self.ui.result(status, text, hint)

    def table(self, row):
        """Wiersz tabeli wyników: do raportu i od razu na ekran."""
        self.report.table.append(row)
        self.ui.say("   " + " | ".join(f"{v:>9}" for v in row))

    def fail(self, text, hint=""):
        self.check(STATUS_FAIL, text, hint)
        raise Abort()

    # ---------------------------------------------------------------- sterownik

    def connect(self):
        """Test 0: połączenie, wersja, parametry osi. Zwraca False, gdy dalej nie ma sensu."""
        self.begin("Połączenie ze sterownikiem")
        try:
            fields = self.link.cmd("PING")
        except LinkError as e:
            self.check(STATUS_FAIL, f"Brak odpowiedzi na PING: {e}",
                       "Sprawdź port (Menedżer urządzeń → Porty COM: STMicroelectronics STLink Virtual COM Port),\n"
                       "czy firmware jest wgrany i czy nie ma innego programu na tym porcie (GUI, terminal).")
            return False
        self.version = " ".join(fields)
        self.check(STATUS_OK, f"Sterownik odpowiada: {self.version}")
        try:
            fields = self.link.cmd("TCFG")
        except Rejected:
            self.check(STATUS_FAIL, "Firmware nie ma trybu serwisowego",
                       "Wgraj aktualny firmware z Software/XY_AXIS (wersja XY-FW 2.2 lub nowsza).")
            return False
        self._parse_cfg(fields)
        for c in self.cfg.values():
            self.ui.say(f"Oś {c.name}: {c.cal_um / 1000:g} mm = {c.cal_steps} kroków = {c.cal_counts} impulsów "
                        f"({c.um_per_step:.1f} µm/krok, {c.counts_per_step:.3f} imp./krok), "
                        f"maks. {c.max_speed} kroków/s")
        try:
            self.link.telemetry(fresh_after=time.monotonic(), timeout=1.0)
            self.check(STATUS_OK, f"Telemetria działa (stan sterownika: {self.link.st.state})")
        except LinkError:
            self.check(STATUS_FAIL, "Brak telemetrii ST", "Sterownik odpowiada, ale nie wysyła stanu - sprawdź firmware.")
            return False

        # Na schemacie sygnał krańcówki idzie przez 1,5 kΩ i 1 µF do masy, a pull-up jest na module
        # krańcówki. Bez modułu wejście czyta się jako "wciśnięta".
        st = self.link.st
        all_on = all(st.limit(n) for n in AXIS_LIMITS)
        if all_on:
            self.ui.say("Wszystkie krańcówki osi czytają się jako wciśnięte - wygląda na to, że nie są podłączone.")
        self.limits_connected = self.ui.yes_no("Czy krańcówki osi są podłączone?", "n" if all_on else "t")
        if not self.limits_connected:
            self.check(STATUS_WARN, "Praca bez krańcówek: ruch zatrzymuje tylko przycisk B1, pojedynczy ruch najwyżej 100 mm",
                       "Dostępne: test 1 (tylko B1 i czujniki), 2 (ruch osi), 4 (enkoder), 5 (prędkość), 6 (chwytak)\n"
                       "i ruch ręczny (j). Test 3 wymaga krańcówek.")
        elif all_on:
            self.check(STATUS_FAIL, "Krańcówki podłączone, ale wszystkie czytają się jako wciśnięte",
                       "Moduły krańcówek bez zasilania VCC (pull-up jest na module), krańcówki NC zamiast NO\n"
                       "albo zwarcie sygnału do masy. Sprawdź w teście 1.")
        return True

    def _parse_cfg(self, f):
        i = 0
        while i + 11 < len(f):
            n = f[i]
            v = [int(x) for x in f[i + 1:i + 12]]
            self.cfg[n] = AxisCfg(n, *v)
            i += 12

    def service_on(self):
        st = self.link.settle()
        if st.state != "SERVICE":
            try:
                self.link.cmd("SERVICE ON")
            except Rejected as e:
                self.fail(f"Nie można wejść w tryb serwisowy ({e.code})",
                          "Robot musi stać (stan Gotowy albo Alarm) i nie może sortować. Zatrzymaj go przyciskiem Stop.")
        self.link.cmd("TLIMITS " + ("ON" if self.limits_connected else "OFF"))
        self.link.settle()

    def need_limits(self):
        """Test wymaga krańcówek - przy pracy bez nich zapisz pominięcie."""
        if self.limits_connected:
            return True
        self.check(STATUS_SKIP, "Wymaga podłączonych krańcówek")
        return False

    def service_off(self):
        try:
            self.link.cmd("SERVICE OFF")
        except LinkError:
            pass

    def edges(self, reset=False):
        f = self.link.cmd("TEDGES RESET" if reset else "TEDGES")
        v = [int(x) for x in f]
        return dict(zip(pins.LIMIT_NAMES, v[:5])), dict(zip(pins.LIMIT_NAMES, v[5:10]))

    def move(self, ax, steps, speed):
        try:
            return self.link.tmove(ax, steps, speed)
        except Rejected as e:
            if e.code == "LIMIT":
                self.fail(f"Ruch {steps:+d} kroków osi {ax} odrzucony: krańcówka w tym kierunku jest wciśnięta",
                          "Odjedź osią w drugą stronę (test 2) albo sprawdź krańcówkę (test 1).")
            self.fail(f"Ruch odrzucony: {e}")
        except LinkError as e:
            self.fail(str(e))

    def report_spikes(self, ax=None, before=None):
        _, spikes = self.edges()
        names = [n for n in pins.LIMIT_NAMES if spikes[n] - (before or {}).get(n, 0) > 0]
        if names:
            txt = ", ".join(f"{n} ({spikes[n] - (before or {}).get(n, 0)})" for n in names)
            self.check(STATUS_WARN, f"Zakłócenia na wejściach krańcówek podczas ruchu: {txt}",
                       "Firmware je odfiltrował, ale to sygnał EMI od przewodów silnikowych:\n"
                       "rozdziel przewody krańcówek i silników, ekran przewodu silnika do masy po jednej stronie,\n"
                       "kondensator 100 nF przy wejściu krańcówki.")
        return spikes


# ====================================================================== 1. wejścia

AXIS_LIMITS = ("X_MIN", "X_MAX", "Y_MIN", "Y_MAX")

# Jak daleko szukać krańcówki, w długościach osi z config.c. Duży zapas, żeby testy działały
# także przy złej kalibracji (np. gdy oś robi na mm więcej kroków, niż zakłada config.c).
# Ruch i tak zatrzymuje krańcówka - test 1 musi ją wcześniej potwierdzić.
SEARCH_FACTOR = 4.0

INPUT_LABELS = {
    "X_MIN": "krańcówkę X MIN", "X_MAX": "krańcówkę X MAX",
    "Y_MIN": "krańcówkę Y MIN", "Y_MAX": "krańcówkę Y MAX",
    "ESTOP": "niebieski przycisk B1 na Nucleo",
}


def _wait_for(link, cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = link.st
        if cond(st):
            return st
        time.sleep(0.02)
    return None


def test_inputs(s: Session):
    s.begin("1. Wejścia: krańcówki, przycisk B1, czujniki")
    s.service_on()
    s.edges(reset=True)
    st = s.link.settle()

    names = list(pins.LIMIT_NAMES) if s.limits_connected else ["ESTOP"]
    if not s.limits_connected:
        s.check(STATUS_SKIP, "Krańcówki osi niepodłączone - sprawdzam tylko przycisk B1 i czujniki")
    stuck = [n for n in names if st.limit(n)]
    for n in stuck:
        s.check(STATUS_FAIL, f"{n} jest aktywne bez naciskania (pin {pins.INPUTS[n]})",
                "Możliwe przyczyny: krańcówka NC zamiast NO (zamień styk), brak rezystora pull-up\n"
                "(wejście wisi w powietrzu), zwarcie przewodu do masy albo oś stoi na krańcówce.")

    s.ui.say("Za chwilę po kolei: naciśnij wskazany element, przytrzymaj ok. 1 s i puść.")
    s.ui.say("Ctrl+C pomija bieżący element.")
    ignore = 0 if s.limits_connected else sum(1 << pins.LIMIT_BITS[n] for n in AXIS_LIMITS)
    for name in names:
        if name in stuck:
            continue
        bit = 1 << pins.LIMIT_BITS[name]
        try:
            s.ui.say(f"Naciśnij {INPUT_LABELS[name]} (pin {pins.INPUTS[name]}) - czekam 20 s...")
            pressed = _wait_for(s.link, lambda t: t.limits & ~ignore != 0, 20)
            if pressed is None:
                s.check(STATUS_FAIL, f"{name}: nie wykryto naciśnięcia",
                        f"Sprawdź przewód do pinu {pins.INPUTS[name]}, masę krańcówki i zasilanie pull-up.")
                continue
            if pressed.limits & ~ignore != bit:
                other = [n for n in pins.LIMIT_NAMES if pressed.limits & (1 << pins.LIMIT_BITS[n])]
                s.check(STATUS_FAIL, f"{name}: zareagowało {', '.join(other)} zamiast {name}",
                        "Zamienione przewody krańcówek albo zamienione etykiety pinów.")
                _wait_for(s.link, lambda t: t.limits & ~ignore == 0, 15)
                continue
            released = _wait_for(s.link, lambda t: t.limits & ~ignore == 0, 15)
            if released is None:
                s.check(STATUS_FAIL, f"{name}: nie puszcza po zwolnieniu", "Krańcówka się zacina albo przewód zwiera do masy.")
                continue
            s.check(STATUS_OK, f"{name}: działa (pin {pins.INPUTS[name]})")
        except KeyboardInterrupt:
            s.check(STATUS_SKIP, f"{name}: pominięte")

    edges, spikes = s.edges()
    for name in names:
        ok = any(c.status == STATUS_OK and c.text.startswith(f"{name}:") for c in s.report.checks)
        if not ok:
            continue
        if edges[name] == 0:
            s.check(STATUS_FAIL, f"{name}: stan wejścia widać, ale przerwanie EXTI nie zadziałało",
                    "W CubeMX: pin w trybie GPIO_EXTI (zbocze opadające) i włączone przerwania\n"
                    "EXTI line[9:5] oraz EXTI line[15:10] w zakładce NVIC.")
        elif edges[name] > 2:
            s.check(STATUS_WARN, f"{name}: {edges[name]} zboczy na jedno naciśnięcie (drgania styków)",
                    "Firmware to toleruje (zatrzymanie jest jednorazowe), ale kondensator 100 nF przy styku je wytłumi.")
        if spikes[name]:
            s.check(STATUS_WARN, f"{name}: {spikes[name]} krótkich szpilek (odfiltrowane)",
                    "Zakłócenia na przewodzie - sprawdź prowadzenie kabli.")

    if s.ui.yes_no("Czy czujniki klocka (obecność, metal) są już podłączone?", "n"):
        _test_sensors(s)
    else:
        s.check(STATUS_SKIP, "Czujniki klocka: niepodłączone")


def _test_sensors(s: Session):
    st = s.link.settle()
    if st.present or st.metal:
        s.check(STATUS_FAIL, "Czujnik zgłasza klocek, choć rampa powinna być pusta",
                "Odwrotna polaryzacja: zmień active_low w g_input_cfg (config.c) albo ustaw czułość czujnika.")
        return
    try:
        s.ui.say("Połóż na rampie klocek NIEMETALOWY (drewno, PLA) - czekam 20 s...")
        t = _wait_for(s.link, lambda x: x.present, 20)
        if t is None:
            s.check(STATUS_FAIL, "Czujnik obecności nie wykrył klocka",
                    "Etykieta pinu SENS_PRESENT w CubeMX, zasilanie czujnika, polaryzacja (active_low) i czułość.")
        else:
            time.sleep(0.4)
            if s.link.st.metal:
                s.check(STATUS_FAIL, "Czujnik metalu reaguje na klocek niemetalowy", "Polaryzacja albo zbyt duża czułość.")
            else:
                s.check(STATUS_OK, "Obecność klocka niemetalowego wykryta, metal: nie")
        s.ui.enter("Zdejmij klocek i połóż klocek METALOWY")
        t = _wait_for(s.link, lambda x: x.present, 20)
        if t is None:
            s.check(STATUS_FAIL, "Czujnik obecności nie wykrył klocka metalowego")
        else:
            m = _wait_for(s.link, lambda x: x.metal, 2)
            if m is None:
                s.check(STATUS_FAIL, "Czujnik metalu nie wykrył metalu",
                        "Odległość od czoła czujnika (dla aluminium zasięg jest ok. 3x mniejszy niż dla stali),\n"
                        "etykieta pinu SENS_METAL, polaryzacja (active_low).")
            else:
                s.check(STATUS_OK, "Klocek metalowy: obecność i metal wykryte")
        s.ui.enter("Zdejmij klocek z rampy")
    except KeyboardInterrupt:
        s.check(STATUS_SKIP, "Czujniki: przerwane")


# ====================================================================== 2. ruch osi

# Pierwszy ruch silnika: bardzo wolno i bez rampy (start_speed = prędkość), żeby było
# czas zareagować i dobrze zobaczyć kierunek. X: ok. 1,5 mm/s, Y: ok. 1,7 mm/s.
FIRST_MOVE_SPEED = 50       # kroków/s (minimum firmware: 10)

def test_axis_motion(s: Session, ax: str):
    c = s.cfg[ax]
    p = pins.AXIS[ax]
    s.begin(f"2. Ruch osi {ax} bez sprzężenia (kierunek, płynność)")
    s.service_on()
    _, spikes0 = s.edges()
    st = s.link.settle()

    sign = 1
    if not s.limits_connected:
        s.ui.say("Krańcówki niepodłączone: ruch zatrzyma tylko przycisk B1. Oś nie może stać przy końcu drogi.")
    elif st.limit(f"{ax}_MAX"):
        sign = -1
        s.ui.say(f"Krańcówka {ax}_MAX jest wciśnięta - pierwszy ruch będzie w stronę MIN.")
    steps = sign * c.steps(10)
    toward = "MAX" if sign > 0 else "MIN"

    secs = abs(steps) / FIRST_MOVE_SPEED
    s.ui.say(f"Oś {ax} przejedzie ok. 10 mm ({abs(steps)} kroków) bardzo wolno, ok. {secs:.0f} s, "
             f"w stronę krańcówki {toward}. Obserwuj ją. Ctrl+C albo B1 zatrzymuje.")
    s.ui.enter("Gotowe? Ręka przy wyłączniku zasilania silników")
    r1 = s.move(ax, steps, FIRST_MOVE_SPEED)
    if r1.limit != "NONE":
        s.check(STATUS_WARN, f"Ruch zatrzymała krańcówka {r1.limit} po {abs(r1.steps)} krokach")

    ans = s.ui.ask(f"Jak ruszyła się oś {ax}?",
                   {"t": f"w stronę {toward}, ok. 10 mm", "o": "w przeciwną stronę",
                    "n": "wcale", "i": "inaczej (mniej/więcej, szarpnięcie)"})
    if ans == "t":
        s.check(STATUS_OK, f"Kierunek osi {ax} zgodny z konfiguracją")
        s.dir_ok[ax] = True
    elif ans == "o":
        s.dir_ok[ax] = False
        s.check(STATUS_FAIL, f"Oś {ax} jedzie w przeciwną stronę", _flip_hint("dir_invert", c))
    elif ans == "n":
        s.dir_ok[ax] = None
        s.fail(f"Oś {ax} nie ruszyła się",
               f"Zasilanie 24 V sterownika TB6600 i jego diody, przewody PUL ({p['STEP']}) i DIR ({p['DIR']}),\n"
               f"wspólny plus 5 V na PUL+/DIR+, wejście ENA (odłączone = silnik włączony),\n"
               f"przełączniki DIP prądu i mikrokroku, przewody faz silnika.")
    else:
        s.dir_ok[ax] = None
        s.check(STATUS_WARN, f"Ruch osi {ax} nieprawidłowy",
                "Za krótki ruch = gubienie kroków albo inny mikrokrok niż przy kalibracji (DIP TB6600).\n"
                "Szarpanie = za mały prąd, luźne sprzęgło / koło pasowe albo zbyt duże start_speed.")

    r2 = s.move(ax, -r1.steps, FIRST_MOVE_SPEED) if r1.steps else None
    if r2 is not None:
        smooth = s.ui.yes_no("Wróciła na miejsce płynnie, bez stukania i buczenia?", "t")
        if smooth:
            s.check(STATUS_OK, "Ruch płynny w obie strony")
        else:
            s.check(STATUS_WARN, "Stuki / drgania przy ruchu",
                    "Zmniejsz start_speed i accel w config.c, sprawdź prąd na TB6600 (DIP) i mocowanie silnika.")

    if r1.enc == 0 and (r2 is None or r2.enc == 0):
        s.check(STATUS_WARN, f"Enkoder osi {ax} nie zliczył żadnych impulsów (szczegóły w teście 4)")
    else:
        s.ui.say(f"Enkoder: {r1.enc:+d} impulsów przy {r1.steps:+d} krokach (dokładnie w teście 4).")
    s.report_spikes(before=spikes0)
    s.centered[ax] = False


# ====================================================================== 3. oś z krańcówkami

def test_axis_limits(s: Session, ax: str):
    c = s.cfg[ax]
    s.begin(f"3. Oś {ax} z krańcówkami (zadziałanie, powtarzalność, długość drogi)")
    if not s.need_limits():
        return
    if s.dir_ok.get(ax) is False:
        s.fail("Najpierw popraw kierunek osi (wynik testu 2)", _flip_hint("dir_invert", c))
    if s.dir_ok.get(ax) is None:
        if not s.ui.yes_no(f"Kierunek osi {ax} nie był sprawdzony w tym przebiegu (test 2). Kontynuować?", "n"):
            s.check(STATUS_SKIP, "Przerwane przed ruchem")
            return
    s.service_on()
    _, spikes0 = s.edges()
    st = s.link.settle()
    if st.limit(f"{ax}_MIN") and st.limit(f"{ax}_MAX"):
        s.fail(f"Obie krańcówki osi {ax} aktywne naraz", "Sprawdź test 1 (zwarcie albo wspólny przewód).")

    fast, slow, back = c.home_fast, c.home_slow, c.backoff_steps
    travel_max = round(c.cal_steps * SEARCH_FACTOR)
    s.ui.say(f"Oś {ax} pojedzie do krańcówki MIN ({fast} kroków/s), potem kilka razy podjedzie wolno ({slow} kroków/s).")
    s.ui.enter("Droga wolna?")

    if st.limit(f"{ax}_MIN"):
        s.move(ax, back, fast)

    # --- dojazd do MIN
    r = s.move(ax, -travel_max, fast)
    if r.limit == f"{ax}_MAX":
        s.fail(f"Przy jeździe do MIN zadziałała krańcówka {ax}_MAX",
               "Kierunek osi jest odwrotny albo krańcówki MIN/MAX są zamienione.\n" + _flip_hint("dir_invert", c))
    if r.limit == "ESTOP":
        s.fail("Przerwane przyciskiem B1")
    if r.limit != f"{ax}_MIN":
        s.fail(f"Nie znaleziono krańcówki {ax}_MIN na drodze {abs(r.steps)} kroków (~{abs(r.steps) * c.um_per_step / 1000:.0f} mm)",
               f"Krańcówka nie działa (test 1), jest poza zasięgiem osi albo oś gubi kroki. Pin {pins.AXIS[ax]['MIN']}.")
    s.check(STATUS_OK, f"Krańcówka {ax}_MIN zatrzymała oś")

    # --- odjazd i powtarzalność
    trig_steps, trig_counts = [], []
    pos_s, pos_c = 0, 0                 # pozycja względem pierwszego zadziałania MIN
    for i in range(4):
        rb = s.move(ax, back, fast)
        pos_s += rb.steps
        pos_c += rb.enc
        st = s.link.settle()
        if st.limit(f"{ax}_MIN"):
            s.fail(f"Krańcówka {ax}_MIN nie puszcza po odjeździe o {c.backoff_um / 1000:g} mm",
                   "Krańcówka zamontowana za blisko końca drogi, zacina się albo zwiera przewód.")
        if i == 3:
            break
        ra = s.move(ax, -2 * back, slow)
        if ra.limit != f"{ax}_MIN":
            s.fail(f"Przy wolnym podjeździe krańcówka {ax}_MIN nie zadziałała (próba {i + 1})",
                   "Punkt zadziałania się przesuwa - luźna krańcówka albo oś gubi kroki.")
        pos_s += ra.steps
        pos_c += ra.enc
        trig_steps.append(pos_s)
        trig_counts.append(pos_c)

    spread_steps_um = (max(trig_steps) - min(trig_steps)) * c.um_per_step
    spread_counts_um = (max(trig_counts) - min(trig_counts)) * c.um_per_count
    enc_alive = any(trig_counts) or pos_c != 0
    spread = spread_counts_um if enc_alive else spread_steps_um
    txt = f"Powtarzalność punktu zadziałania {ax}_MIN (3 podjazdy): {spread / 1000:.3f} mm"
    if spread <= 150:
        s.check(STATUS_OK, txt)
    elif spread <= 500:
        s.check(STATUS_WARN, txt, "Na granicy - przy zwykłym przycisku to normalne; zero maszyny będzie pływać o tyle.")
    else:
        s.check(STATUS_FAIL, txt, "Krańcówka luźna albo styk niepowtarzalny. Wymień na mikrołącznik z dźwignią.")

    # --- długość drogi MIN -> MAX
    s.ui.say(f"Teraz jazda do krańcówki {ax}_MAX i pomiar drogi.")
    rm = s.move(ax, travel_max, fast)
    if rm.limit != f"{ax}_MAX":
        s.fail(f"Nie znaleziono krańcówki {ax}_MAX (zatrzymanie: {rm.limit})",
               f"Krańcówka MAX nie działa albo jest dalej niż {SEARCH_FACTOR:g}x droga z config.c. Pin {pins.AXIS[ax]['MAX']}.")
    s.check(STATUS_OK, f"Krańcówka {ax}_MAX zatrzymała oś")
    travel_s = pos_s + rm.steps - trig_steps[-1]
    travel_c = pos_c + rm.enc - trig_counts[-1]
    ds = (travel_s - c.cal_steps) / c.cal_steps * 100
    s.ui.say(f"Droga MIN→MAX: {travel_s} kroków, {travel_c} impulsów  (config.c: {c.cal_steps} / {c.cal_counts})")
    hint_cal = (f"Zmierz tę drogę fizycznie (suwmiarką / miarą) i wpisz w config.c:\n"
                f".cal_um = <zmierzone µm>, .cal_steps = {travel_s}, .cal_counts = {abs(travel_c)}")
    if abs(ds) <= 1.5:
        s.check(STATUS_OK, f"Droga w krokach zgodna z kalibracją ({ds:+.2f} %)")
    elif abs(ds) <= 5:
        s.check(STATUS_WARN, f"Droga w krokach różni się od kalibracji o {ds:+.1f} %", hint_cal)
    else:
        s.check(STATUS_FAIL, f"Droga w krokach różni się od kalibracji o {ds:+.1f} %",
                "Inny mikrokrok na TB6600 niż przy kalibracji, przesunięta krańcówka albo gubienie kroków.\n" + hint_cal)
    if enc_alive and _sign(travel_c) != _sign(travel_s):
        s.check(STATUS_FAIL, f"Enkoder osi {ax} liczy w przeciwną stronę niż silnik "
                             f"({travel_c:+d} impulsów przy {travel_s:+d} krokach)", _flip_hint("enc_invert", c))
    elif enc_alive and c.cal_counts:
        dc = (travel_c - c.cal_counts) / c.cal_counts * 100
        if abs(dc) <= 1.5:
            s.check(STATUS_OK, f"Droga w impulsach enkodera zgodna z kalibracją ({dc:+.2f} %)")
        else:
            s.check(STATUS_WARN, f"Droga w impulsach różni się od kalibracji o {dc:+.1f} %", hint_cal)

    # --- odjazd od MAX i powrót na środek
    rb = s.move(ax, -back, fast)
    st = s.link.settle()
    if st.limit(f"{ax}_MAX"):
        s.fail(f"Krańcówka {ax}_MAX nie puszcza po odjeździe")
    s.move(ax, -(travel_s // 2 - abs(rb.steps)), fast)
    s.centered[ax] = True
    s.ui.say(f"Oś {ax} stoi na środku drogi.")
    s.report_spikes(before=spikes0)


# ====================================================================== 4. enkoder

def _ensure_center(s: Session, ax):
    if s.centered.get(ax):
        return True
    if not s.limits_connected:
        s.ui.say("Bez krańcówek ustaw oś na środku ruchem ręcznym (menu: j) albo ręką przy wyłączonym zasilaniu 24 V.")
    return s.ui.yes_no(f"Oś {ax} powinna stać mniej więcej na środku (zostawia ją tam test 3). Stoi?", "n")


ENC_DEFAULT_SWING = 0.7     # tryb "zadana odległość": domyślnie 70 % długości osi
ENC_MAX_SWING = 0.85        # i najwyżej 85 % (ruch symetryczny wokół środka)
NOLIMIT_MAX_MOVE_MM = 100   # firmware bez krańcówek nie zrobi dłuższego ruchu
ENC_CYCLES = 3


def _enc_no_pulses(s, ax):
    p = pins.AXIS[ax]
    s.fail(f"Enkoder osi {ax} nie daje impulsów",
           f"Zasilanie enkodera (5 V i masa), przewody A/B do {p['ENC']},\n"
           f"w CubeMX timer w trybie Encoder Mode TI1 and TI2, sprzęgło enkodera z osią.")


def _enc_ratio_checks(s, c, ax, ratios):
    """Kierunek zliczania i przelicznik impulsy/krok w porównaniu z config.c."""
    ratio = sum(ratios) / len(ratios)
    if _sign(ratio) < 0:
        s.check(STATUS_FAIL, f"Enkoder osi {ax} liczy w przeciwną stronę niż silnik", _flip_hint("enc_invert", c))
        ratio = -ratio
    else:
        s.check(STATUS_OK, "Kierunek zliczania zgodny z kierunkiem ruchu")
    err = (ratio - c.counts_per_step) / c.counts_per_step * 100
    txt = f"Przelicznik {ratio:.3f} imp./krok (config.c: {c.counts_per_step:.3f}, różnica {err:+.1f} %)"
    if abs(err) <= 2:
        s.check(STATUS_OK, txt)
    elif abs(err) <= 10:
        s.check(STATUS_WARN, txt, "Kalibracja w config.c jest nieaktualna - zrób test 3 albo CAL z panelu.")
    else:
        s.check(STATUS_FAIL, txt,
                "Inna rozdzielczość enkodera / inny mikrokrok niż przy kalibracji, poślizg sprzęgła enkodera,\n"
                "albo zgubione impulsy (zakłócenia na przewodzie enkodera - użyj ekranowanego).")


ENC_DEFAULT_MM_S = 20.0     # domyślna prędkość testu enkodera; z tą prędkością dojazd do krańcówek
APPROACH_MM = 15.0          # ostatnie mm przed krańcówką zawsze wolno


TMOVE_MAX_SPS = 5000        # granica generatora kroków w firmware


def _ask_speed(s, c, default_mm_s=ENC_DEFAULT_MM_S):
    """Pyta o prędkość w mm/s; zwraca (kroki/s, mm/s). Górna granica: generator kroków (5000 kroków/s)."""
    cfg_mm_s = c.max_speed * c.um_per_step / 1000
    max_mm_s = TMOVE_MAX_SPS * c.um_per_step / 1000
    txt = s.ui.text(f"Prędkość w mm/s (Enter = {default_mm_s:g}; max_speed z config.c = {cfg_mm_s:.0f}, "
                    f"najwyżej {max_mm_s:.0f}):").replace(",", ".")
    try:
        mm_s = min(max_mm_s, max(1.0, float(txt))) if txt else default_mm_s
    except ValueError:
        mm_s = default_mm_s
    if mm_s > cfg_mm_s:
        s.ui.say(f"Uwaga: {mm_s:.0f} mm/s to więcej niż max_speed z config.c ({cfg_mm_s:.0f} mm/s) - "
                 f"w normalnej pracy robot tak szybko nie jeździ.")
    sps = max(10, round(mm_s * 1000 / c.um_per_step))
    return sps, round(sps * c.um_per_step / 1000, 1)


def test_encoder(s: Session, ax: str):
    s.begin(f"4. Enkoder osi {ax} (kierunek, przelicznik, powrót do startu)")
    modes = {"d": "zadana odległość wokół środka osi"}
    if s.limits_connected:
        modes["k"] = "od krańcówki do krańcówki (cała oś)"
    mode = s.ui.ask("Jak testować?", modes, "k" if s.limits_connected else "d")
    if mode == "k":
        _encoder_limit_to_limit(s, ax)
    else:
        _encoder_distance(s, ax)


def _encoder_distance(s: Session, ax: str):
    """Ruchy tam i z powrotem o zadaną długość, symetrycznie wokół środka osi."""
    c = s.cfg[ax]
    if not _ensure_center(s, ax):
        s.check(STATUS_SKIP, "Najpierw ustaw oś na środku (test 3 albo ruch ręczny j)")
        return
    length_mm = c.cal_um / 1000
    max_mm = length_mm * ENC_MAX_SWING
    default_mm = round(length_mm * ENC_DEFAULT_SWING)
    if not s.limits_connected:
        max_mm = min(max_mm, NOLIMIT_MAX_MOVE_MM)
        default_mm = min(default_mm, NOLIMIT_MAX_MOVE_MM)
    txt = s.ui.text(f"Długość ruchu w mm (Enter = {default_mm:g}, najwyżej {max_mm:.0f}):").replace(",", ".")
    try:
        mm = min(max_mm, max(5.0, float(txt))) if txt else default_mm
    except ValueError:
        mm = default_mm
    speed, mm_s = _ask_speed(s, c)
    s.service_on()
    _, spikes0 = s.edges()
    amp = c.steps(mm)
    tol = c.drift_tolerance_counts()
    secs = (2 * ENC_CYCLES + 1) * amp / speed
    s.ui.say(f"{ENC_CYCLES} cykle po {mm:.0f} mm tam i z powrotem wokół środka, {mm_s:g} mm/s ({speed} kroków/s) "
             f"(ok. {secs:.0f} s). Ctrl+C przerywa.")

    r0 = s.move(ax, -(amp // 2), speed)               # na początek odcinka
    if r0.limit != "NONE":
        s.fail(f"Ruch zatrzymała krańcówka {r0.limit}", "Oś nie stała na środku albo odcinek jest za długi.")
    cum = 0
    ratios, drifts = [], []
    s.table(["cykl", "kroki", "impulsy", "imp./krok", "błąd powrotu [imp.]", "[µm]"])
    for i in range(ENC_CYCLES):
        r1 = s.move(ax, amp, speed)
        r2 = s.move(ax, -r1.steps, speed)
        for r in (r1, r2):
            if r.limit != "NONE":
                s.fail(f"Ruch zatrzymała krańcówka {r.limit}", "Oś nie stała na środku albo odcinek jest za długi.")
        if r1.enc == 0 and r2.enc == 0:
            _enc_no_pulses(s, ax)
        ratios.append(r1.enc / r1.steps)
        cum += r1.enc + r2.enc
        drifts.append(cum)
        s.table([str(i + 1), f"{r1.steps:+d}", f"{r1.enc:+d}", f"{ratios[-1]:.3f}",
                               f"{cum:+d}", f"{cum * c.um_per_count:+.0f}"])
    s.move(ax, -r0.steps, speed)                       # z powrotem na środek

    _enc_ratio_checks(s, c, ax, ratios)
    worst = max(abs(d) for d in drifts)
    txt = (f"Powrót do punktu startu po {ENC_CYCLES} cyklach po {mm:.0f} mm: "
           f"{drifts[-1]:+d} impulsów ({drifts[-1] * c.um_per_count:+.0f} µm)")
    if worst <= tol:
        s.check(STATUS_OK, txt)
    else:
        s.check(STATUS_FAIL if worst > 4 * tol else STATUS_WARN, txt,
                "Oś nie wraca w to samo miejsce: gubienie kroków (za duża prędkość/przyspieszenie, za mały prąd),\n"
                "luźne koło pasowe / sprzęgło, albo zakłócenia zliczania enkodera.")
    s.report_spikes(before=spikes0)


def _encoder_limit_to_limit(s: Session, ax: str):
    """Pełne przejazdy MIN -> MAX -> MIN. Krańcówka MIN jest fizycznym punktem odniesienia:
    - impulsy enkodera przy kolejnych zadziałaniach MIN pokazują, czy enkoder nie gubi impulsów,
    - kroki silnika przy kolejnych zadziałaniach MIN pokazują, czy silnik nie gubi kroków."""
    c = s.cfg[ax]
    s.service_on()
    _, spikes0 = s.edges()
    st = s.link.settle()
    if st.limit(f"{ax}_MIN") and st.limit(f"{ax}_MAX"):
        s.fail(f"Obie krańcówki osi {ax} aktywne naraz", "Sprawdź test 1.")
    speed, mm_s = _ask_speed(s, c)
    back = c.backoff_steps
    travel_max = round(c.cal_steps * SEARCH_FACTOR)
    slow = min(speed, max(10, round(ENC_DEFAULT_MM_S * 1000 / c.um_per_step)))
    margin = c.steps(APPROACH_MM)
    # dojazd do MIN wolno (pozycja nieznana) + przejazdy: szybka część i wolna końcówka z odjazdem
    secs = c.cal_steps / slow + 2 * ENC_CYCLES * ((c.cal_steps - margin - back) / speed + (margin + 2 * back) / slow)
    s.ui.say(f"Oś {ax}: dojazd do {ax}_MIN, potem {ENC_CYCLES} pełne przejazdy MIN → MAX → MIN "
             f"z prędkością {mm_s:g} mm/s ({speed} kroków/s, ok. {secs:.0f} s). Ctrl+C przerywa.")
    if speed > slow:
        s.ui.say(f"Ostatnie {APPROACH_MM:g} mm przed każdą krańcówką oś pojedzie wolno ({ENC_DEFAULT_MM_S:g} mm/s), "
                 f"żeby nie uderzyć w nią z pełną prędkością.")
    s.ui.enter("Droga wolna? Ręka przy wyłączniku zasilania silników")

    def go(steps, want, v=None):
        r = s.move(ax, steps, v or slow)
        if r.limit == "ESTOP":
            s.fail("Przerwane przyciskiem B1")
        if r.limit != want:
            other = "odwrotny kierunek albo zamienione krańcówki" if r.limit != "NONE" else \
                    "krańcówka nie zadziałała albo oś gubi kroki"
            s.fail(f"Oczekiwano krańcówki {want}, a ruch zakończył się: {r.limit} ({other})",
                   "Najpierw test 2 (kierunek) i test 3 (krańcówki).")
        return r

    def approach(sign, want):
        """Od krańcówki (już po zjeździe) do przeciwnej: szybko, a końcówkę wolno. Zwraca (kroki, impulsy)."""
        tot_s = tot_c = 0
        fast_len = c.cal_steps - back - margin
        if speed > slow and fast_len > 0:
            r = s.move(ax, sign * fast_len, speed)
            if r.limit == "ESTOP":
                s.fail("Przerwane przyciskiem B1")
            if r.limit != "NONE":
                s.fail(f"Krańcówka {r.limit} zadziałała już w szybkiej części ruchu ({abs(r.steps)} kroków)",
                       "Kalibracja długości osi w config.c jest za duża - zrób test 3 albo zmniejsz cal_steps.")
            tot_s, tot_c = r.steps, r.enc
        r = go(sign * travel_max, want)
        return tot_s + r.steps, tot_c + r.enc

    if st.limit(f"{ax}_MIN"):
        s.move(ax, back, slow)
    go(-travel_max, f"{ax}_MIN")
    s.check(STATUS_OK, f"Punkt startu: krańcówka {ax}_MIN")

    cum_s = cum_c = 0                       # pozycja względem pierwszego zadziałania MIN
    ratios, enc_at_min, steps_at_min, passes = [], [], [], []
    s.table(["przejazd", "kroki", "impulsy", "imp./krok",
                           "przy MIN: impulsy", "przy MIN: kroki"])
    for i in range(ENC_CYCLES):
        rb = s.move(ax, back, slow)                  # zjazd z MIN (ruch ze wciśniętej krańcówki jest skracany)
        fs, fc = approach(+1, f"{ax}_MAX")
        fwd_s, fwd_c = rb.steps + fs, rb.enc + fc
        rb2 = s.move(ax, -back, slow)
        bs, bc = approach(-1, f"{ax}_MIN")
        bwd_s, bwd_c = rb2.steps + bs, rb2.enc + bc
        if fwd_c == 0 and bwd_c == 0:
            _enc_no_pulses(s, ax)
        ratios.append(fwd_c / fwd_s)
        passes.append((fwd_s, fwd_c))
        cum_s += fwd_s + bwd_s
        cum_c += fwd_c + bwd_c
        enc_at_min.append(cum_c)
        steps_at_min.append(cum_s)
        s.table([f"{i + 1} MIN→MAX", f"{fwd_s:+d}", f"{fwd_c:+d}", f"{fwd_c / fwd_s:.3f}", "", ""])
        s.table([f"{i + 1} MAX→MIN", f"{bwd_s:+d}", f"{bwd_c:+d}", f"{bwd_c / bwd_s:.3f}",
                               f"{cum_c:+d}", f"{cum_s:+d}"])

    _enc_ratio_checks(s, c, ax, ratios)

    avg_s = sum(p[0] for p in passes) / len(passes)
    avg_c = sum(abs(p[1]) for p in passes) / len(passes)
    s.ui.say(f"Średnia droga MIN→MAX: {avg_s:.0f} kroków, {avg_c:.0f} impulsów "
             f"(config.c: {c.cal_steps} / {c.cal_counts}).")

    # Krańcówka zwykle trafia z powtarzalnością ok. 0,1-0,3 mm - stąd szerszy margines niż w trybie odległości.
    tol_c = max(c.drift_tolerance_counts(), round(300 / c.um_per_count))
    tol_s = max(2, round(300 / c.um_per_step))
    worst_c = max(abs(v) for v in enc_at_min)
    worst_s = max(abs(v) for v in steps_at_min)
    txt = (f"Enkoder przy kolejnych zadziałaniach {ax}_MIN: najwyżej {worst_c} impulsów "
           f"({worst_c * c.um_per_count:.0f} µm) od pierwszego")
    if worst_c <= tol_c:
        s.check(STATUS_OK, txt)
    else:
        s.check(STATUS_FAIL if worst_c > 4 * tol_c else STATUS_WARN, txt,
                "Enkoder gubi albo dodaje impulsy (zakłócenia, za szybkie zbocza bez filtra, luźne sprzęgło enkodera),\n"
                "albo krańcówka MIN jest niepowtarzalna (test 3).")
    txt = (f"Silnik przy kolejnych zadziałaniach {ax}_MIN: najwyżej {worst_s} kroków "
           f"({worst_s * c.um_per_step:.0f} µm) od pierwszego")
    if worst_s <= tol_s:
        s.check(STATUS_OK, txt)
    else:
        s.check(STATUS_FAIL if worst_s > 4 * tol_s else STATUS_WARN, txt,
                "Silnik gubi kroki na pełnej drodze: zmniejsz max_speed / accel, zwiększ prąd TB6600,\n"
                "sprawdź opory mechaniczne (prowadnice, naciąg paska, śruba).")

    # na koniec na środek osi
    s.move(ax, back, speed)
    s.move(ax, round(avg_s / 2) - back, speed)
    s.centered[ax] = True
    s.ui.say(f"Oś {ax} stoi na środku drogi.")
    s.report_spikes(before=spikes0)


# ====================================================================== 5. prędkość graniczna

def test_speed(s: Session, ax: str):
    c = s.cfg[ax]
    s.begin(f"5. Prędkość graniczna osi {ax}")
    if not _ensure_center(s, ax):
        s.check(STATUS_SKIP, "Najpierw ustaw oś na środku (test 3)")
        return
    s.service_on()
    _, spikes0 = s.edges()
    mults = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
    speeds = sorted({min(5000, max(100, round(c.max_speed * m))) for m in mults})
    amp = round(c.cal_steps * 0.3)
    if not s.limits_connected:
        amp = min(amp, c.steps(100))       # firmware i tak ogranicza ruch bez krańcówek do 100 mm
    tol = c.drift_tolerance_counts()
    s.ui.say(f"Ruchy ±{amp * c.um_per_step / 1000:.0f} mm przy prędkościach {', '.join(map(str, speeds))} kroków/s "
             f"(obecnie maks. {c.max_speed}).")
    s.ui.say("Przy przekroczeniu granicy silnik może głośno stukać - to gubienie kroków, test wtedy kończy się sam.")
    if not s.ui.yes_no("Kontynuować?", "t"):
        s.check(STATUS_SKIP, "Przerwane przed ruchem")
        return

    # Zgubione kroki widać na dwa sposoby: oś nie wraca w to samo miejsce, albo w jednym ruchu
    # enkoder pokazuje mniej drogi, niż wynika z kroków. Kroki potrafią ginąć tak samo w obie
    # strony - wtedy powrót wygląda dobrze, dlatego sprawdzamy też każdy ruch osobno.
    # Wzorcem jest przelicznik zmierzony przy najmniejszej prędkości.
    s.table(["kroki/s", "mm/s", "odchyłka ruchu [imp.]", "błąd powrotu [imp.]", "[µm]", "wynik"])
    good, ref = None, None
    for v in speeds:
        r1 = s.move(ax, amp, v)
        r2 = s.move(ax, -r1.steps, v)
        if r1.limit != "NONE" or r2.limit != "NONE":
            s.fail(f"Przy {v} kroków/s zadziałała krańcówka", "Oś nie stała na środku albo zgubiła dużo kroków.")
        if r1.enc == 0:
            s.fail(f"Enkoder osi {ax} nie daje impulsów - ten test go wymaga (zob. test 4)")
        if ref is None:
            ref = r1.enc / r1.steps
            err = (abs(ref) - c.counts_per_step) / c.counts_per_step * 100
            if abs(err) > 3:
                s.check(STATUS_WARN, f"Przy {v} kroków/s przelicznik {abs(ref):.3f} imp./krok różni się od config.c "
                                     f"o {err:+.1f} %", "Kalibracja nieaktualna albo oś gubi kroki już na starcie testu (test 4).")
        dev = max(abs(r1.enc - r1.steps * ref), abs(r2.enc - r2.steps * ref))
        drift = r1.enc + r2.enc
        ok = abs(drift) <= tol and dev <= tol + 0.003 * abs(r1.enc)
        s.table([str(v), f"{v * c.um_per_step / 1000:.0f}", f"{dev:.0f}", f"{drift:+d}",
                               f"{max(dev, abs(drift)) * c.um_per_count:.0f}", "OK" if ok else "gubi kroki"])
        if not ok:
            break
        good = v

    if good is None:
        s.check(STATUS_FAIL, f"Oś gubi kroki już przy {speeds[0]} kroków/s",
                "Sprawdź prąd TB6600, mechanikę (opór, zakleszczenie) i accel w config.c.")
        return
    rec = int(good * 0.8 // 50 * 50)
    txt = f"Najwyższa prędkość bez gubienia kroków: {good} kroków/s ({good * c.um_per_step / 1000:.0f} mm/s)"
    if c.max_speed > good:
        s.check(STATUS_FAIL, txt, f"Obecne max_speed = {c.max_speed} jest za duże. Ustaw w config.c .max_speed = {rec}.")
    elif good == speeds[-1]:
        s.check(STATUS_OK, txt + " (nie znaleziono granicy w zakresie testu)",
                f"Z zapasem 20 % można ustawić .max_speed do ok. {rec}.")
    else:
        s.check(STATUS_OK, txt, f"Zalecane .max_speed = {rec} (80 % granicy). Obecnie {c.max_speed}.")
    s.report_spikes(before=spikes0)


# ====================================================================== 6. chwytak

def test_gripper(s: Session):
    s.begin("6. Chwytak (serwo)")
    s.service_on()
    try:
        _, lines = s.link.cmd_lines("RECIPE", "RCP GRIP")
        o, z, ms = (int(v) for v in lines[0].split()[2:5])
    except (LinkError, IndexError, ValueError):
        o, z, ms = 1000, 2000, 400
    s.ui.say(f"Obecne ustawienia: otwarty {o} µs, zamknięty {z} µs, czas ruchu {ms} ms.")

    s.link.cmd("GRIP OPEN")
    opened = s.ui.yes_no("Chwytak się otworzył?", "t")
    s.link.cmd("GRIP CLOSE")
    closed = s.ui.yes_no("Chwytak się zamknął?", "t")
    if not opened and not closed:
        s.check(STATUS_FAIL, "Serwo nie reaguje",
                "W board_stm32.c odkomentuj GRIP_TIM / GRIP_CHANNEL i skonfiguruj timer PWM w CubeMX\n"
                "(1 MHz, okres 20 ms). Zasilanie serwa 5-6 V z osobnej przetwornicy, wspólna masa z Nucleo.")
    elif opened and closed:
        s.check(STATUS_OK, "Otwieranie i zamykanie działa")
    else:
        s.check(STATUS_WARN, "Działa tylko jeden ruch", "Ustaw położenia poniżej.")

    if not s.ui.yes_no("Dostroić położenia otwarty/zamknięty?", "n"):
        s.link.cmd("GRIP OPEN")
        return
    s.ui.say("Wpisuj szerokość impulsu w µs (500-2500), serwo od razu tam pojedzie.")
    s.ui.say("o = zapamiętaj jako otwarty, z = jako zamknięty, k = koniec.")
    cur = (o + z) // 2
    while True:
        ans = s.ui.text(f"[{cur} µs] >").lower()
        if ans == "k" or ans == "":
            break
        if ans == "o":
            o = cur
            s.ui.say(f"Otwarty = {o} µs")
        elif ans == "z":
            z = cur
            s.ui.say(f"Zamknięty = {z} µs")
        elif ans.isdigit() and 500 <= int(ans) <= 2500:
            cur = int(ans)
            s.link.cmd(f"GRIP {cur}")
        else:
            s.ui.say("Podaj liczbę 500-2500 albo o / z / k.")
    s.link.cmd(f"GRIPCFG {o} {z} {ms}")
    s.link.cmd("GRIP OPEN")
    s.check(STATUS_OK, f"Ustawiono: otwarty {o} µs, zamknięty {z} µs",
            "Ustaw „zamknięty” tylko trochę za punktem, w którym szczęki dotykają klocka - serwo nie będzie się grzać.")
    if s.ui.yes_no("Zapisać w pamięci sterownika (flash)?", "t"):
        s.link.cmd("SAVE")
        s.ui.say("Zapisane.")


# ====================================================================== ruch ręczny

JOG_DEFAULT_MM_S = 2.0      # domyślna prędkość ruchu ręcznego
JOG_MAX_MM_S = 20.0


def manual_jog(s: Session, ax: str):
    """Ruch o zadaną liczbę mm - np. ustawienie osi na środku przed testem 4 i 5."""
    c = s.cfg[ax]
    s.begin(f"Ruch ręczny osi {ax}")
    s.service_on()
    s.ui.say("Wpisz przesunięcie w mm (dodatnie = w stronę MAX, ujemne = w stronę MIN),")
    s.ui.say(f"opcjonalnie po spacji prędkość w mm/s, np. „20” albo „-20 5”. "
             f"Domyślnie {JOG_DEFAULT_MM_S:g} mm/s, najwyżej {JOG_MAX_MM_S:g}. Pusta linia kończy.")
    if not s.limits_connected:
        s.ui.say("Krańcówki niepodłączone: najwyżej 100 mm naraz, zatrzymuje tylko B1.")
    speed_mm_s = JOG_DEFAULT_MM_S
    moved = False
    while True:
        txt = s.ui.text(f"[{ax}, {speed_mm_s:g} mm/s] mm >").replace(",", ".")
        if not txt:
            break
        try:
            parts = txt.split()
            mm = float(parts[0])
            if len(parts) > 1:
                speed_mm_s = min(JOG_MAX_MM_S, max(0.5, float(parts[1])))
        except (ValueError, IndexError):
            s.ui.say("Podaj liczbę, np. 20, -20 albo -20 5.")
            continue
        steps = c.steps(mm)
        if steps == 0:
            continue
        sps = max(10, round(speed_mm_s * 1000 / c.um_per_step))
        s.ui.say(f"Jadę {mm:+g} mm z prędkością {speed_mm_s:g} mm/s (ok. {abs(mm) / speed_mm_s:.0f} s). "
                 f"Ctrl+C albo B1 zatrzymuje.")
        try:
            r = s.link.tmove(ax, steps, sps)
        except Rejected as e:
            s.ui.say(f"Odrzucone: {e.code}" + (" (krańcówka w tym kierunku wciśnięta)" if e.code == "LIMIT" else ""))
            continue
        except KeyboardInterrupt:
            s.ui.say("Zatrzymano.")
            continue
        moved = True
        s.ui.say(f"Przejechano {r.steps * c.um_per_step / 1000:+.1f} mm ({r.steps:+d} kroków, {r.enc:+d} imp.)"
                 + (f", zatrzymała {r.limit}" if r.limit != "NONE" else ""))
    if moved:
        s.centered[ax] = s.ui.yes_no(f"Czy oś {ax} stoi teraz mniej więcej na środku?", "n")
    s.check(STATUS_OK, "Ruch ręczny zakończony")


# ====================================================================== kierunek: jazda ciągła

def test_direction_run(s: Session, ax: str):
    """Oś jedzie wolno w wybraną stronę, aż operator ją zatrzyma (Enter / Ctrl+C / B1) albo zadziała
    krańcówka. Enkodery nie są sprawdzane - chodzi tylko o kierunek i to, czy silnik w ogóle jedzie."""
    c = s.cfg[ax]
    s.begin(f"Kierunek osi {ax}: jazda ciągła")
    s.service_on()
    ans = s.ui.ask("W którą stronę?", {"+": "do krańcówki MAX", "-": "do krańcówki MIN"}, "+")
    sign = 1 if ans == "+" else -1
    target = "MAX" if sign > 0 else "MIN"
    txt = s.ui.text(f"Prędkość w mm/s (Enter = {JOG_DEFAULT_MM_S:g}, najwyżej {JOG_MAX_MM_S:g}):").replace(",", ".")
    try:
        speed_mm_s = min(JOG_MAX_MM_S, max(0.5, float(txt))) if txt else JOG_DEFAULT_MM_S
    except ValueError:
        speed_mm_s = JOG_DEFAULT_MM_S
    sps = max(10, round(speed_mm_s * 1000 / c.um_per_step))
    steps = sign * round(c.cal_steps * SEARCH_FACTOR)  # dużo dłużej niż oś - zatrzymanie robi operator/krańcówka

    s.ui.say(f"Oś {ax} pojedzie w stronę krańcówki {target} z prędkością {speed_mm_s:g} mm/s, bez końca.")
    s.ui.say("Zatrzymanie: Enter (albo Ctrl+C, przycisk B1, krańcówka).")
    if not s.limits_connected:
        s.ui.say("Krańcówki niepodłączone: firmware i tak zatrzyma oś po 100 mm.")
    s.ui.enter("Start? Ręka przy wyłączniku zasilania silników")

    try:
        cid = s.link.tmove_start(ax, steps, sps)
    except Rejected as e:
        if e.code == "LIMIT":
            s.fail(f"Krańcówka {ax}_{target} jest wciśnięta - w tę stronę nie można jechać",
                   "Wybierz drugi kierunek albo zjedź z krańcówki ruchem ręcznym (j).")
        s.fail(f"Ruch odrzucony: {e}")

    t0 = time.monotonic()
    by_operator = False
    res = None
    try:
        while res is None:
            res = s.link.tmove_poll(cid, 0.1)
            if res is not None:
                break
            el = time.monotonic() - t0
            s.ui.progress(f"jadę {el:4.0f} s, ok. {el * speed_mm_s:5.0f} mm   (Enter = stop)")
            if s.ui.key_pressed():
                by_operator = True
                s.link.stop()
                res = s.link.tmove_poll(cid, 3.0)
    except KeyboardInterrupt:
        by_operator = True
        s.link.stop()
        res = s.link.tmove_poll(cid, 3.0)
    s.ui.progress_end()

    el = time.monotonic() - t0
    if res is None:
        s.link.stop()
        s.fail("Sterownik nie potwierdził zatrzymania - sprawdź połączenie")
    if by_operator or res.limit == "STOPPED":
        how = f"zatrzymana przez operatora po ok. {el:.0f} s (ok. {el * speed_mm_s:.0f} mm)"
    elif res.limit in ("NONE",):
        how = f"przejechała zadaną drogę ({abs(res.steps) * c.um_per_step / 1000:.0f} mm)"
    else:
        how = f"zatrzymana przez krańcówkę {res.limit} po {abs(res.steps) * c.um_per_step / 1000:.0f} mm"
    s.ui.say(f"Oś {how}.")
    if res.steps:
        s.ui.say(f"Liczone z kroków silnika: {abs(res.steps) * c.um_per_step / 1000:.1f} mm ({abs(res.steps)} kroków, kalibracja z config.c).")
        s.ui.say(f"Liczone z enkodera: {abs(res.enc) * c.um_per_count / 1000:.1f} mm ({abs(res.enc)} zliczeń, "
                 f"{abs(res.enc) / ENC_COUNTS_PER_REV:.2f} obrotu; ta sama kalibracja, więc różnica = gubienie kroków albo poślizg sprzęgła).")
        s.ui.say("Rzeczywistą odległość zmierz miarą; do przeliczenia z impulsów użyj pozycji e w menu.")
    if res.limit not in ("NONE", "STOPPED", "ESTOP", f"{ax}_{target}") and s.limits_connected:
        s.check(STATUS_FAIL, f"Jadąc do {target} zadziałała krańcówka {res.limit}",
                "Kierunek osi jest odwrotny albo krańcówki MIN/MAX są zamienione.\n" + _flip_hint("dir_invert", c))
        s.dir_ok[ax] = False
        return

    ans = s.ui.ask(f"W którą stronę pojechała oś {ax}?",
                   {"t": f"do {target} (dobrze)", "o": "w przeciwną stronę", "n": "nie ruszyła się"})
    if ans == "t":
        s.dir_ok[ax] = True
        s.check(STATUS_OK, f"Kierunek osi {ax} zgodny z konfiguracją ({how})")
    elif ans == "o":
        s.dir_ok[ax] = False
        s.check(STATUS_FAIL, f"Oś {ax} jedzie w przeciwną stronę", _flip_hint("dir_invert", c))
    else:
        s.dir_ok[ax] = None
        p = pins.AXIS[ax]
        s.check(STATUS_FAIL, f"Oś {ax} nie ruszyła się",
                f"Zasilanie 24 V sterownika TB6600, przewody PUL ({p['STEP']}) i DIR ({p['DIR']}),\n"
                f"5 V na PUL+/DIR+, wejście ENA, przełączniki DIP prądu i mikrokroku, przewody faz silnika.")
    s.centered[ax] = False


# ====================================================================== pomiar drogi

def test_distance(s: Session, ax: str):
    """Przejazd o zadaną odległość: ile zrobił silnik, ile policzył enkoder i ile wyszło na linijce."""
    c = s.cfg[ax]
    s.begin(f"Pomiar drogi osi {ax}")
    s.service_on()
    txt = s.ui.text("Odległość w mm, ze znakiem: + w stronę MAX, - w stronę MIN (Enter = 100):").replace(",", ".")
    try:
        mm = float(txt) if txt else 100.0
    except ValueError:
        mm = 100.0
    if mm == 0:
        s.check(STATUS_SKIP, "Odległość 0 mm")
        return
    steps = c.steps(mm)
    speed_mm_s = 10.0
    sps = max(10, round(speed_mm_s * 1000 / c.um_per_step))
    s.ui.say(f"Oś {ax} przejedzie {mm:+g} mm = {steps:+d} kroków (z config.c), {speed_mm_s:g} mm/s.")
    s.ui.enter("Zaznacz położenie wózka (np. taśma przy linijce) i naciśnij Enter")
    r = s.move(ax, steps, sps)
    if r.limit != "NONE":
        s.check(STATUS_WARN, f"Ruch zatrzymała krańcówka {r.limit} po {r.steps:+d} krokach - wynik dotyczy krótszej drogi")

    mm_steps = r.steps * c.um_per_step / 1000
    mm_enc = r.enc * c.um_per_count / 1000
    exp_enc = r.steps * c.counts_per_step
    s.table(["", "kroki", "impulsy", "mm wg kroków", "mm wg enkodera"])
    s.table(["zadane", f"{steps:+d}", f"{round(steps * c.counts_per_step):+d}", f"{mm:+.2f}", f"{mm:+.2f}"])
    s.table(["wykonane", f"{r.steps:+d}", f"{r.enc:+d}", f"{mm_steps:+.2f}", f"{mm_enc:+.2f}"])

    if r.enc == 0:
        s.check(STATUS_FAIL, "Enkoder nie zliczył żadnych impulsów (test 4)")
    else:
        d = (r.enc - exp_enc) / abs(exp_enc) * 100 if exp_enc else 0.0
        txt = (f"Enkoder: {r.enc:+d} impulsów, oczekiwane {exp_enc:+.0f} z kroków "
               f"(różnica {d:+.2f} %, {mm_enc - mm_steps:+.2f} mm)")
        if abs(d) <= 1:
            s.check(STATUS_OK, txt)
        elif abs(d) <= 5:
            s.check(STATUS_WARN, txt, "Kroki i enkoder rozjeżdżają się: kalibracja w config.c albo gubienie kroków.")
        else:
            s.check(STATUS_FAIL, txt, "Duża różnica: zgubione kroki, zakłócenia enkodera albo zła kalibracja (test 4).")

    meas = s.ui.text("Zmierzona linijką droga w mm (Enter = pomiń):").replace(",", ".")
    if meas:
        try:
            real = abs(float(meas))
        except ValueError:
            real = 0.0
        if real > 0:
            e_mot = (abs(mm_steps) - real) / real * 100
            e_enc = (abs(mm_enc) - real) / real * 100
            s.ui.say(f"Linijka: {real:.2f} mm.  Wg kroków: {abs(mm_steps):.2f} mm ({e_mot:+.2f} %),  "
                     f"wg enkodera: {abs(mm_enc):.2f} mm ({e_enc:+.2f} %).")
            new_steps = round(c.cal_um * abs(r.steps) / (real * 1000))
            new_counts = round(c.cal_um * abs(r.enc) / (real * 1000)) if r.enc else c.cal_counts
            hint = (f"Przy .cal_um = {c.cal_um} ustaw .cal_steps = {new_steps}, .cal_counts = {new_counts}\n"
                    f"(dokładniej wyjdzie z dłuższej drogi - pomyłka 0,5 mm na 100 mm to 0,5 %).")
            worst = max(abs(e_mot), abs(e_enc))
            txt = f"Porównanie z linijką: kroki {e_mot:+.2f} %, enkoder {e_enc:+.2f} %"
            if worst <= 0.5:
                s.check(STATUS_OK, txt)
            else:
                s.check(STATUS_WARN if worst <= 3 else STATUS_FAIL, txt, hint)

    if s.ui.yes_no("Wrócić na miejsce startu?", "t"):
        s.move(ax, -r.steps, sps)
    s.centered[ax] = False


# ====================================================================== 7. obie osie naraz

# Ten test działa w zwykłej pracy robota (bazowanie, MOVE z korektą enkoderową), a nie w trybie
# serwisowym - obie osie jadą jednocześnie, tak jak przy sortowaniu. Sprawdza:
#   - czy przy pracy dwóch silników naraz któryś gubi kroki (korekty po odczycie enkodera, alarm POSITION),
#   - czy pasek / koło pasowe / śruba nie ślizga się względem silnika. Enkoder siedzi na wałku silnika,
#     więc tego nie widzi - dlatego przed i po wzorze ruchów test wolno dojeżdża do krańcówek MIN
#     i porównuje, gdzie zadziałały (wg enkodera, w układzie robota po bazowaniu),
#   - zakłócenia na wejściach krańcówek przy dwóch pracujących silnikach.

BOTH_MARGIN_UM = 5000          # odstęp punktów wzoru od soft limitów
BOTH_ZIGZAG_UM = 5000          # krótkie ruchy na środku: ±5 mm w obu osiach
BOTH_SLIP_OK_UM = 150          # przesunięcie punktu zadziałania MIN po wzorze
BOTH_SLIP_WARN_UM = 500
BOTH_PROBE_SEARCH_UM = 20000   # jak daleko za punktem startu szukać krańcówki MIN
BOTH_MOVE_TIMEOUT_S = 90
BOTH_HOME_TIMEOUT_S = 180

BOTH_ALARM_HINTS = {
    "POSITION": "Silnik gubi kroki przy ruchu obu osi naraz i 3 korekty nie wystarczyły.\n"
                "Porównaj z testem 5 tej osi (pojedynczo): jeśli tam jest dobrze, sprawdź zasilacz 24 V\n"
                "(czy napięcie nie siada, gdy oba TB6600 pracują naraz), prąd na TB6600 i accel w config.c.",
    "LIMIT": "Nieoczekiwane zadziałanie krańcówki w trakcie ruchu: zakłócenia od dwóch silników naraz\n"
             "albo soft limit (config.c) za blisko krańcówki.",
    "ESTOP": "Przerwane przyciskiem B1 albo komendą ESTOP.",
}


def _both_parse_info(fields):
    """INFO: X <soft_min> <soft_max> <długość> Y ... -> {oś: (soft_min, soft_max)}."""
    out, i = {}, 0
    while i + 3 < len(fields):
        out[fields[i]] = (int(fields[i + 1]), int(fields[i + 2]))
        i += 4
    return out


def _both_pattern(lim):
    """Punkty wzoru [um]: przekątne, czysty X, czysty Y, krótki zygzak na środku."""
    x0, x1 = lim["X"][0] + BOTH_MARGIN_UM, lim["X"][1] - BOTH_MARGIN_UM
    y0, y1 = lim["Y"][0] + BOTH_MARGIN_UM, lim["Y"][1] - BOTH_MARGIN_UM
    cx, cy, z = (x0 + x1) // 2, (y0 + y1) // 2, BOTH_ZIGZAG_UM
    return [
        (x1, y1),                       # przekątna
        (x0, y1),                       # sam X
        (x1, y0),                       # druga przekątna
        (x0, y0),                       # sam X
        (x0, y1), (x0, y0),             # sam Y w dół i w górę
        (cx, cy),                       # pół przekątnej
        (cx + z, cy - z), (cx - z, cy + z), (cx + z, cy + z), (cx - z, cy - z),   # zygzak
        (cx, cy),
        (x0, y0),
    ]


def _both_motion(s, text, timeout):
    """MOVE / HOME z obsługą alarmu. Zwraca (pola DONE, korekty)."""
    try:
        ok, fields, corr = s.link.motion(text, timeout)
    except Rejected as e:
        s.fail(f"{text}: sterownik odrzucił komendę ({e.code})",
               "Robot musi stać w stanie Gotowy (bez alarmu). Gdy robot jest w alarmie, skasuj go (RESET w GUI).")
    except LinkError as e:
        s.fail(str(e))
    if not ok:
        code = " ".join(fields)
        hint = next((h for k, h in BOTH_ALARM_HINTS.items() if code.startswith(k)), "")
        s.fail(f"{text}: przerwane, alarm {code}",
               hint + ("\n" if hint else "") + "Robot jest w alarmie - skasuj go (RESET w GUI) przed dalszą pracą.")
    return fields, corr


def _both_home(s):
    s.ui.say("Bazowanie obu osi...")
    _both_motion(s, "HOME", BOTH_HOME_TIMEOUT_S)


def _both_probe(s):
    """Wolny dojazd do krańcówek MIN (tryb serwisowy). Zwraca {oś: położenie zadziałania [um] wg enkodera}.

    Robot musi być zbazowany i stać. Po pomiarze bazowanie jest skasowane (tryb serwisowy)."""
    st = s.link.settle()
    start = {"X": st.x_um, "Y": st.y_um}
    s.service_on()
    trig = {}
    for ax in ("X", "Y"):
        c = s.cfg[ax]
        search = c.steps((max(start[ax], 0) + BOTH_PROBE_SEARCH_UM) / 1000)
        r = s.move(ax, -search, c.home_slow)
        if r.limit != f"{ax}_MIN":
            s.service_off()
            s.fail(f"Krańcówka {ax}_MIN nie zadziałała w odległości {BOTH_PROBE_SEARCH_UM / 1000:g} mm "
                   f"od miejsca, w którym robot ją zakładał (zatrzymanie: {r.limit})",
                   "Oś przesunęła się względem silnika: poślizg paska / koła pasowego / sprzęgła śruby\n"
                   "(enkoder na wałku silnika tego nie widzi). Sprawdź śrubki i naciąg paska.")
        trig[ax] = start[ax] - abs(r.enc) * c.um_per_count
    s.service_off()
    s.link.settle()
    return trig


def _ask_int_list(s, question, default, lo, hi):
    while True:
        a = s.ui.text(f"{question} [Enter = {' '.join(map(str, default))}]:")
        if not a:
            return list(default)
        try:
            v = [int(x) for x in a.replace(",", " ").split()]
        except ValueError:
            continue
        if v and all(lo <= x <= hi for x in v):
            return v


# Tolerancje z Core/Src/config.c (.tolerance_um) - tylko do rozpoznania, która oś wywołała korektę.
BOTH_TOL_UM = {"X": 200, "Y": 60}


def _both_explain_corrections(s, events):
    """Z błędów tuż przed korektami: która oś, w którą stronę i czy błąd rośnie z odległością od zera
    (wtedy przelicznik w config.c jest nieaktualny, a silnik wcale nie gubi kroków)."""
    if not events:
        return
    for idx, ax in enumerate(("X", "Y")):
        c = s.cfg[ax]
        mine = [(e[idx], e[2 + idx]) for e in events if abs(e[2 + idx]) > BOTH_TOL_UM[ax]]
        if not mine:
            continue
        errs = [m[1] for m in mine]
        mean = sum(errs) / len(errs)
        txt = (f"Oś {ax}: {len(mine)} korekt, błąd przed korektą średnio {mean:+.0f} µm "
               f"(od {min(errs):+.0f} do {max(errs):+.0f} µm, tolerancja {BOTH_TOL_UM[ax]} µm)")
        rel = [e / t for t, e in mine if t > 20000]
        hint = ""
        if len(rel) >= 3:
            m = sum(rel) / len(rel)
            spread = max(abs(r - m) for r in rel)
            if abs(m) > 1e-4 and spread < abs(m) * 0.5:
                new_counts = round(c.cal_counts * (1 + m))
                hint = (f"Błąd jest stały względem odległości od zera ({m * 100:+.3f} %) i ma zawsze ten sam znak: "
                        f"to nie gubienie kroków, tylko przelicznik.\n"
                        f"Przy .cal_um = {c.cal_um}, .cal_steps = {c.cal_steps} ustaw .cal_counts = {new_counts} "
                        f"(było {c.cal_counts}); potem sprawdź .cal_um linijką (test m).")
        if not hint:
            hint = ("Błąd nie rośnie równo z odległością od zera: wygląda na gubienie kroków albo luz,\n"
                    "sprawdź zasilanie silnika tej osi, sprzęgło enkodera i napięcie 24 V przy dwóch pracujących silnikach.")
        s.check(STATUS_WARN, txt, hint)


def test_both_axes(s: Session):
    s.begin("7. Obie osie naraz (bazowanie, ruchy MOVE z korektą enkoderową)")
    if not s.need_limits():
        return
    lim = _both_parse_info(s.link.cmd("INFO"))
    pts = _both_pattern(lim)
    speeds = _ask_int_list(s, "Prędkości w % max_speed (kilka po spacji)", [50, 100], 1, 100)
    cycles = _ask_int_list(s, "Ile razy powtórzyć wzór przy każdej prędkości", [2], 1, 20)[0]

    s.ui.say("Robot zbazuje osie, zmierzy położenie krańcówek MIN, a potem obie osie naraz przejadą")
    s.ui.say(f"{len(pts)} punktów po całej przestrzeni roboczej (przekątne, sam X, sam Y, zygzak ±5 mm na środku),")
    s.ui.say(f"{cycles}× przy każdej prędkości: {', '.join(f'{p} %' for p in speeds)}. Na koniec znowu krańcówki MIN")
    s.ui.say("i bazowanie. To potrwa kilka minut. Ctrl+C albo B1 zatrzymuje robota.")
    s.ui.enter("Cała przestrzeń robocza wolna (chwytak nic nie zahaczy przy zjeździe w dół)?")

    s.service_off()
    if s.link.settle().state == "ALARM":
        s.link.cmd("RESET")

    _both_home(s)
    s.ui.say("Pomiar położenia krańcówek MIN przed testem...")
    ref = _both_probe(s)
    _both_home(s)

    _, spikes0 = s.edges()
    events = []            # (cel_x, cel_y, błąd_x, błąd_y) tuż przed każdym dojazdem poprawkowym
    s.table(["prędkość", "ruchy", "z korektą", "korekty", "maks. błąd X", "maks. błąd Y", "śr. czas"])
    totals = []
    for pct in speeds:
        n = n_corr_moves = n_corr = 0
        err_x = err_y = 0
        t_sum = 0.0
        for cyc in range(cycles):
            for i, (x, y) in enumerate(pts):
                s.ui.progress(f"{pct} %: powtórzenie {cyc + 1}/{cycles}, ruch {i + 1}/{len(pts)}")
                t0 = time.monotonic()
                fields, corr = _both_motion(s, f"MOVE {x} {y} {pct}", BOTH_MOVE_TIMEOUT_S)
                t_sum += time.monotonic() - t0
                n += 1
                n_corr += len(corr)
                n_corr_moves += len(corr) > 0
                events += [(x, y, b[0] - x, b[1] - y) for b in corr if b]
                err_x = max(err_x, abs(int(fields[0]) - x))
                err_y = max(err_y, abs(int(fields[1]) - y))
        s.ui.progress_end()
        s.table([f"{pct} %", str(n), str(n_corr_moves), str(n_corr), f"{err_x} µm", f"{err_y} µm",
                 f"{t_sum / n:.1f} s"])
        totals.append((pct, n, n_corr_moves))

    # --- korekty: silnik zgubił kroki (albo przelicznik enkodera w config.c jest nieaktualny)
    corr_hint = ("Korekta oznacza, że po ruchu enkoder pokazał inną pozycję niż zadana.\n"
                 "Najczęściej: silnik gubi kroki, gdy obie osie jadą naraz - sprawdź zasilacz 24 V, prąd TB6600, accel,\n"
                 "albo nieaktualny przelicznik .cal_counts w config.c (porównaj imp./krok z testem 4).")
    for pct, n, nc in totals:
        if nc == 0:
            s.check(STATUS_OK, f"{pct} %: wszystkie {n} ruchów bez korekty enkoderowej")
        elif nc <= max(1, n // 10):
            s.check(STATUS_WARN, f"{pct} %: {nc} z {n} ruchów wymagało korekty", corr_hint)
        else:
            s.check(STATUS_FAIL, f"{pct} %: {nc} z {n} ruchów wymagało korekty", corr_hint)

    _both_explain_corrections(s, events)
    s.report_spikes(before=spikes0)

    # --- poślizg mechaniki względem silnika
    s.ui.say("Pomiar położenia krańcówek MIN po teście...")
    _both_motion(s, f"MOVE {lim['X'][0]} {lim['Y'][0]} 30", BOTH_MOVE_TIMEOUT_S)
    end = _both_probe(s)
    for ax in ("X", "Y"):
        d = end[ax] - ref[ax]
        txt = (f"Oś {ax}: krańcówka MIN po teście w tym samym miejscu co przed nim "
               f"(różnica {d / 1000:+.3f} mm)")
        if abs(d) <= BOTH_SLIP_OK_UM:
            s.check(STATUS_OK, txt)
        else:
            txt = f"Oś {ax}: krańcówka MIN po teście przesunięta o {d / 1000:+.3f} mm względem pomiaru przed nim"
            hint = ("Silnik (wg enkodera) wrócił na miejsce, a wózek nie: poślizg paska na kole pasowym,\n"
                    "koło pasowe / sprzęgło śruby luźne na wałku albo przeskakujące zęby paska.\n"
                    "Sprawdź śrubki dociskowe (na płaskim szlifie wałka) i naciąg paska.\n"
                    f"Dla porównania: powtarzalność samej krańcówki to zwykle < 0.1 mm (test 3).")
            s.check(STATUS_WARN if abs(d) <= BOTH_SLIP_WARN_UM else STATUS_FAIL, txt, hint)

    _both_home(s)
    s.ui.say("Robot zbazowany i gotowy do pracy.")


# ====================================================================== e. enkoder -> milimetry

# Enkoder na wałku silnika: 600 impulsów na kanał na obrót, a timer STM32 w trybie kwadraturowym liczy
# oba zbocza obu kanałów, więc 4 zliczenia na impuls. Zgadza się to z testem 4 (0,749 zlicz./krok przy
# 3200 krokach na obrót silnika, 1/16 mikrokroku).
ENC_PPR = 600
ENC_COUNTS_PER_REV = ENC_PPR * 4


def _parse_mm_per_rev(text, default):
    """'z20' = koło GT2 o 20 zębach (2 mm skoku paska), 's8' = skok śruby 8 mm/obr, liczba = mm na obrót."""
    t = text.strip().lower().replace(",", ".")
    if not t:
        return default
    try:
        if t[0] == "z":
            return float(t[1:]) * 2.0
        if t[0] == "s":
            return float(t[1:])
        return float(t)
    except ValueError:
        return default


def counts_to_mm(counts, mm_per_rev):
    return counts / ENC_COUNTS_PER_REV * mm_per_rev


def test_encoder_mm(s: Session):
    """Przelicza impulsy enkodera na odległość z danych katalogowych (600 imp./obr.) i mechaniki,
    niezależnie od kalibracji w config.c. Porównanie z kalibracją pokazuje, czy .cal_um jest sensowne."""
    s.ui.title("e. Enkoder → milimetry (600 imp./obr., 2400 zliczeń na obrót)")
    ax = s.ui.ask("Która oś?", {"x": "X", "y": "Y"}, "x").upper()
    c = s.cfg[ax]
    implied = c.cal_um / 1000 / (c.cal_counts / ENC_COUNTS_PER_REV)
    s.ui.say(f"Kalibracja z config.c: {c.cal_um / 1000:g} mm = {c.cal_counts} zliczeń = "
             f"{c.cal_counts / ENC_COUNTS_PER_REV:.3f} obrotu silnika,")
    s.ui.say(f"czyli kalibracja zakłada {implied:.2f} mm na jeden obrót silnika. Porównaj z mechaniką:")
    s.ui.say("  oś X: koło GT2 o z zębach daje 2·z mm na obrót (20 zębów = 40 mm, 48 zębów = 96 mm)")
    s.ui.say("  oś Y: śruba T8 daje tyle mm na obrót, ile wynosi jej skok wielokrotny (np. 8 mm), nie sam skok gwintu")
    known = MECH_MM_PER_REV[ax]
    txt = s.ui.text(f"Ile mm na obrót silnika? [Enter = {known:g} (tests.py); albo z20 (zęby koła), s8 (skok śruby), albo liczba]:")
    mm_rev = _parse_mm_per_rev(txt, known)
    s.ui.say(f"Przyjmuję {mm_rev:.3f} mm na obrót: 1 zliczenie = {mm_rev / ENC_COUNTS_PER_REV * 1000:.2f} µm.")
    if abs(mm_rev - implied) / implied > 0.01:
        s.ui.say(f"Uwaga: to inaczej niż w config.c ({implied:.2f} mm/obr.), czyli różnica w .cal_um "
                 f"o {(mm_rev / implied - 1) * 100:+.1f} %.")

    while True:
        a = s.ui.text("Liczba zliczeń do przeliczenia [Enter = pomiar na żywo, q = koniec]:").replace(",", ".")
        if a.lower() == "q":
            return
        if a:
            try:
                n = float(a)
            except ValueError:
                continue
            s.ui.say(f"{n:g} zliczeń = {n / ENC_COUNTS_PER_REV:.4f} obrotu = {counts_to_mm(n, mm_rev):.3f} mm")
            continue

        s.ui.say(f"Pomiar na żywo: poruszaj osią {ax} (ręką przy wyłączonych silnikach albo ruchem ręcznym z drugiego okna),")
        s.ui.say("zatrzymaj się i wciśnij Enter. Liczy się zmiana od teraz.")
        st = s.link.settle()
        key = "enc_x" if ax == "X" else "enc_y"
        start = getattr(st, key)
        s.ui.enter("Start pomiaru")
        start = getattr(s.link.settle(), key)
        while not s.ui.key_pressed():
            now = getattr(s.link.st, key)
            d = now - start
            s.ui.progress(f"{d:+8d} zliczeń   {d / ENC_COUNTS_PER_REV:+8.3f} obr.   {counts_to_mm(d, mm_rev):+9.2f} mm   (Enter = koniec)")
            time.sleep(0.05)
        s.ui.progress_end()
        d = getattr(s.link.settle(), key) - start
        enc_mm = counts_to_mm(abs(d), mm_rev)
        s.ui.say(f"Wynik: {d:+d} zliczeń = {d / ENC_COUNTS_PER_REV:+.4f} obrotu = {counts_to_mm(d, mm_rev):+.3f} mm "
                 f"(wg kalibracji z config.c: {d * c.um_per_count / 1000:+.3f} mm)")
        real = s.ui.text("Ile faktycznie wyszło linijką / miarą w mm? [Enter = pomiń]:").replace(",", ".")
        if not real or abs(d) < 1000:
            if real:
                s.ui.say("Za krótki odcinek (poniżej 1000 zliczeń), pomiar nie da wiarygodnej kalibracji.")
            continue
        try:
            real_mm = float(real)
        except ValueError:
            continue
        err = (enc_mm / real_mm - 1) * 100
        new_cal_um = round(real_mm * 1000 * c.cal_counts / abs(d))
        s.ui.say(f"Enkoder z przyjętym {mm_rev:.3f} mm/obr. pokazuje {enc_mm:.2f} mm, a naprawdę {real_mm:g} mm ({err:+.2f} %).")
        s.ui.say(f"Wychodzi {real_mm * ENC_COUNTS_PER_REV / abs(d):.3f} mm na obrót silnika.")
        s.ui.say(f"Jeśli to dokładny pomiar: .cal_um = {new_cal_um} (było {c.cal_um}), .cal_steps i .cal_counts bez zmian.")


# ====================================================================== d. długość osi z enkodera

# Mechanika: ile mm przypada na jeden obrót silnika (enkoder siedzi na wałku silnika).
#   X: koło GT2 o 48 zębach, pasek o podziałce 2 mm  -> 48 * 2 = 96 mm
#   Y: śruba T8x14 (skok wielokrotny 14 mm), sprzęgło bezpośrednie
# Zmień tutaj, jeśli zmienisz koło albo śrubę.
MECH_MM_PER_REV = {"X": 96.0, "Y": 14.0}

LENGTH_CYCLES = 3


def test_axis_length(s: Session, ax: str):
    """Wolny przejazd krańcówka-krańcówka (3 razy w obie strony). Każdy koniec jest mierzony wolnym
    podjazdem, więc opóźnienie krańcówki nie zależy od prędkości szybkiego dojazdu. Długość w mm
    liczona jest z zliczeń enkodera i mechaniki (mm na obrót), nie z kalibracji w config.c."""
    c = s.cfg[ax]
    mm_rev = MECH_MM_PER_REV[ax]
    s.begin(f"d. Długość osi {ax}: wolny przejazd krańcówka–krańcówka ({mm_rev:g} mm na obrót silnika)")
    if not s.need_limits():
        return
    s.service_on()
    st = s.link.settle()
    if st.limit(f"{ax}_MIN") and st.limit(f"{ax}_MAX"):
        s.fail(f"Obie krańcówki osi {ax} aktywne naraz", "Sprawdź test 1 (zwarcie albo wspólny przewód).")

    fast, slow, back = c.home_fast, c.home_slow, c.backoff_steps
    travel = round(c.cal_steps * SEARCH_FACTOR)
    one_way = c.cal_steps / fast
    s.ui.say(f"Oś {ax} przejedzie {2 * LENGTH_CYCLES} razy między krańcówkami (po {one_way:.0f} s każdy przejazd) "
             f"z dokładnym, wolnym podjazdem do każdego końca ({slow} kroków/s).")
    s.ui.enter("Droga wolna?")

    def seek(direction):
        """Do krańcówki MAX (direction=+1) albo MIN (-1). Zwraca (kroki, zliczenia) od zadziałania krańcówki
        na poprzednim końcu (wolny podjazd) do zadziałania tej."""
        name = f"{ax}_{'MAX' if direction > 0 else 'MIN'}"
        tot_s = tot_c = 0
        st = s.link.settle()
        if st.limit(f"{ax}_MIN") or st.limit(f"{ax}_MAX"):        # zjazd z krańcówki poprzedniego końca
            away = 1 if st.limit(f"{ax}_MIN") else -1             # od wciśniętej krańcówki
            r = s.move(ax, away * back, fast)
            tot_s, tot_c = tot_s + r.steps, tot_c + r.enc
            if s.link.settle().limit(f"{ax}_MIN") or s.link.st.limit(f"{ax}_MAX"):
                s.fail(f"Krańcówka osi {ax} nie puszcza po odjeździe o {c.backoff_um / 1000:g} mm",
                       "Krańcówka zamontowana za blisko końca drogi, zacina się albo zwiera przewód.")
        r = s.move(ax, direction * travel, fast)
        if r.limit != name:
            s.fail(f"Przy jeździe do {name} zatrzymanie: {r.limit}",
                   "Kierunek osi odwrotny, krańcówka nie działa albo jest dalej niż " f"{SEARCH_FACTOR:g}x droga z config.c.")
        tot_s, tot_c = tot_s + r.steps, tot_c + r.enc
        r = s.move(ax, -direction * back, fast)
        tot_s, tot_c = tot_s + r.steps, tot_c + r.enc
        if s.link.settle().limit(name):
            s.fail(f"Krańcówka {name} nie puszcza po odjeździe o {c.backoff_um / 1000:g} mm")
        r = s.move(ax, direction * 2 * back, slow)
        if r.limit != name:
            s.fail(f"Wolny podjazd do {name}: krańcówka nie zadziałała (zatrzymanie: {r.limit})",
                   "Punkt zadziałania się przesuwa - luźna krańcówka albo oś gubi kroki.")
        return tot_s + r.steps, tot_c + r.enc

    s.ui.say("Dojazd do krańcówki MIN (punkt odniesienia)...")
    seek(-1)
    s.table(["przejazd", "kroki", "zliczenia", "mm enk.", "mm kroki"])
    rows = []
    for i in range(1, LENGTH_CYCLES + 1):
        for direction, label in ((+1, "MIN→MAX"), (-1, "MAX→MIN")):
            s.ui.progress(f"przejazd {i}/{LENGTH_CYCLES} {label}")
            ds, dc = seek(direction)
            s.ui.progress_end()
            rows.append((abs(ds), abs(dc), _sign(ds) == _sign(dc)))
            s.table([f"{i} {label}", str(abs(ds)), str(abs(dc)),
                     f"{counts_to_mm(abs(dc), mm_rev):.2f}", f"{abs(ds) * c.um_per_step / 1000:.2f}"])

    if not all(r[2] for r in rows):
        s.check(STATUS_FAIL, f"Enkoder osi {ax} liczy w przeciwną stronę niż silnik", _flip_hint("enc_invert", c))
        return
    n = len(rows)
    mean_s = sum(r[0] for r in rows) / n
    mean_c = sum(r[1] for r in rows) / n
    spread_um = (max(r[1] for r in rows) - min(r[1] for r in rows)) * mm_rev * 1000 / ENC_COUNTS_PER_REV
    mm_enc = counts_to_mm(mean_c, mm_rev)
    mm_steps = mean_s * c.um_per_step / 1000
    txt = (f"Droga {ax} z enkodera: {mm_enc:.2f} mm ({mean_c:.0f} zliczeń = {mean_c / ENC_COUNTS_PER_REV:.3f} obrotu), "
           f"rozrzut {n} przejazdów {spread_um / 1000:.3f} mm")
    s.check(STATUS_OK if spread_um <= 300 else STATUS_WARN, txt,
            "" if spread_um <= 300 else "Duży rozrzut: krańcówka luźna albo enkoder gubi zliczenia (test 4).")

    diff = (mm_enc * 1000 - c.cal_um) / c.cal_um * 100
    cfg_txt = f"Kalibracja w config.c ({c.cal_um / 1000:g} mm) różni się od drogi z enkodera o {diff:+.2f} %"
    hint = (f"Wpisz w config.c dla osi {ax}:\n"
            f".cal_um = {round(mm_enc * 1000)}, .cal_steps = {round(mean_s)}, .cal_counts = {round(mean_c)}, "
            f".soft_max_um = {round(mm_enc * 1000) - 1000}\n"
            f"(cal_steps i cal_counts zawsze razem; mm na obrót = {mm_rev:g} - sprawdź miarą, patrz niżej)")
    if abs(diff) <= 0.3:
        s.check(STATUS_OK, f"Kalibracja w config.c zgodna z drogą z enkodera ({diff:+.2f} %)")
    elif abs(diff) <= 1.0:
        s.check(STATUS_WARN, cfg_txt, hint)
    else:
        s.check(STATUS_FAIL, cfg_txt, hint)
    sd = (mean_s - c.cal_steps) / c.cal_steps * 100
    dcnt = (mean_c - c.cal_counts) / c.cal_counts * 100
    if abs(sd) > 0.3 or abs(dcnt) > 0.3:
        s.check(STATUS_WARN, f"Kroki: {mean_s:.0f} ({sd:+.2f} %), zliczenia: {mean_c:.0f} ({dcnt:+.2f} %) względem config.c", hint)
    ratio = mean_c / mean_s
    s.ui.say(f"Stosunek zliczeń do kroków: {ratio:.4f} (config.c: {c.counts_per_step:.4f}).")
    s.ui.say(f"Droga z kroków wg obecnej kalibracji: {mm_steps:.2f} mm.")

    real = s.ui.text("Zmierzona miarą droga karety od krańcówki do krańcówki w mm [Enter = pomiń]:").replace(",", ".")
    if real:
        try:
            real_mm = float(real)
            err = (mm_enc / real_mm - 1) * 100
            s.ui.say(f"Enkoder ({mm_rev:g} mm/obr.) pokazuje {mm_enc:.2f} mm, miara {real_mm:g} mm ({err:+.2f} %).")
            if abs(err) > 0.5:
                s.ui.say(f"Wychodzi {real_mm * ENC_COUNTS_PER_REV / mean_c:.3f} mm na obrót silnika zamiast {mm_rev:g}: "
                         f"sprawdź liczbę zębów koła / skok śruby (MECH_MM_PER_REV w tests.py).")
        except ValueError:
            pass

    # Oś stoi na krańcówce MIN. Zjazd z niej i jazda na środek drogi.
    s.move(ax, back, fast)
    s.move(ax, round(mean_s / 2 - back), fast)
    s.centered[ax] = True
    s.ui.say(f"Oś {ax} stoi na środku drogi.")
