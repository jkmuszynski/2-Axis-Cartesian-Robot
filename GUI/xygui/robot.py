"""Połączenie z robotem.

Jedyne miejsce w aplikacji, które zna format linii protokołu (docs/PROTOCOL.md).
Reszta programu woła proste metody (move, jog, home, grip...) i dostaje sygnały Qt
z gotowymi danymi: Status, SortStatus, Recipe.

Wszystkie pozycje są w mikrometrach (liczby całkowite), tak jak w protokole.
"""
import time
from dataclasses import dataclass, field

import serial
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

PLACE_COUNT = 2                    # ile miejsc odkładania pokazuje aplikacja
BIN_COUNT = 3                      # ile magazynów zna firmware (SORT_BIN_COUNT)
PART_TYPES = ("METAL", "WOOD")     # rodzaje klocków rozpoznawane przez firmware
LIMIT_BITS = {"X_MIN": 0, "X_MAX": 1, "Y_MIN": 2, "Y_MAX": 3, "ESTOP": 4}
MOTION_COMMANDS = ("MOVE", "JOG", "HOME", "CAL")   # kończą się linią DONE albo FAIL


# ============================================================ dane

@dataclass
class AxisInfo:
    """Zakres ruchu jednej osi (odpowiedź na INFO)."""
    soft_min_um: int
    soft_max_um: int
    length_um: int                 # droga między krańcówkami


# Używane, dopóki robot nie odpowie na INFO (te same liczby co w config.c)
DEFAULT_AXES = {
    "X": AxisInfo(1000, 644000, 645000),
    "Y": AxisInfo(3000, 294900, 295900),
}


@dataclass
class Status:
    """Jedna linia telemetrii ST (przychodzi co 50 ms)."""
    state: str = "?"               # IDLE, MOVING, VERIFY, HOMING, CALIBRATING, ALARM, SERVICE
    homed: bool = False
    x_um: int = 0
    y_um: int = 0
    limits: int = 0                # bity jak w LIMIT_BITS
    alarm: str = "NONE"
    present: bool = False          # czujnik: klocek leży na rampie
    metal: bool = False            # czujnik: klocek jest metalowy
    grip: str = "OFF"              # OFF, OPEN, CLOSED, MANUAL
    stamp: float = field(default_factory=time.monotonic)

    def limit(self, name: str) -> bool:
        return bool(self.limits & (1 << LIMIT_BITS[name]))


@dataclass
class SortStatus:
    """Jedna linia SO: stan pracy automatycznej."""
    phase: str = "OFF"
    pausing: bool = False
    part: str = "NONE"             # ostatnio rozpoznany klocek
    fills: list = field(default_factory=lambda: [0] * BIN_COUNT)
    placed: int = 0                # ile klocków odłożono od startu

    @property
    def running(self) -> bool:
        return self.phase != "OFF"


@dataclass
class Place:
    """Miejsce odkładania: pierwszy klocek + siatka (rząd i warstwy)."""
    x_um: int = 0
    y_um: int = 0
    dx_um: int = 30000             # odstęp w rzędzie (ujemny = kolejne klocki w lewo)
    dy_um: int = 25000             # wysokość warstwy (dodatnia = kolejna warstwa wyżej)
    nx: int = 1                    # klocków w rzędzie
    ny: int = 1                    # warstw
    taught: bool = False

    @property
    def capacity(self) -> int:
        return self.nx * self.ny

    def slot(self, n: int):
        """Pozycja chwytaka przy odkładaniu klocka nr n (od 0). Tak samo liczy recipe.c."""
        column, layer = n % self.nx, n // self.nx
        return self.x_um + column * self.dx_um, self.y_um - layer * self.dy_um

    def top_y_um(self) -> int:
        """Y najwyższej warstwy (oś Y rośnie w dół, więc to najmniejsza wartość)."""
        return min(self.slot(n)[1] for n in range(self.capacity))


@dataclass
class Recipe:
    """Wszystko, co robot musi wiedzieć, żeby sortować (firmware nazywa to recepturą)."""
    pick_x_um: int = 0
    pick_y_um: int = 0
    pick_taught: bool = False
    safe_y_um: int = 1000          # wysokość przejazdu: tylko na niej robot jedzie w X
    speed_pct: int = 100
    grip_open_us: int = 1000       # impuls serwa: chwytak otwarty
    grip_close_us: int = 2000      # impuls serwa: chwytak zamknięty
    grip_ms: int = 400             # czas na ruch serwa
    places: list = field(default_factory=lambda: [Place() for _ in range(BIN_COUNT)])
    rules: dict = field(default_factory=lambda: {"METAL": 1, "WOOD": 2})   # rodzaj -> nr miejsca
    missing: str = ""              # czego brakuje według robota ("" = komplet)

    def commands(self):
        """Komendy, które ustawiają te dane w robocie."""
        out = []
        if self.pick_taught:
            out.append(f"PICK {self.pick_x_um} {self.pick_y_um}")
        out.append(f"SAFE {self.safe_y_um}")
        out.append(f"SORTSPEED {self.speed_pct}")
        out.append(f"GRIPCFG {self.grip_open_us} {self.grip_close_us} {self.grip_ms}")
        for number, p in enumerate(self.places[:PLACE_COUNT], start=1):
            if p.taught:
                out.append(f"BIN {number} {p.x_um} {p.y_um} {p.dx_um} {p.dy_um} {p.nx} {p.ny}")
        for part in PART_TYPES:
            out.append(f"RULE {part} {self.rules.get(part, 0)}")
        return out

    def problem(self) -> str:
        """Co operator musi jeszcze ustawić ("" = można startować).

        To tylko szybka podpowiedź. Robot i tak sprawdza wszystko sam przed startem.
        """
        if not self.pick_taught:
            return "ustaw punkt poboru"
        if self.safe_y_um > self.pick_y_um:
            return "wysokość przejazdu musi być nad punktem poboru"
        for part in PART_TYPES:
            number = self.rules.get(part, 0)
            if not 1 <= number <= PLACE_COUNT:
                return "każdy rodzaj klocka musi mieć swoje miejsce odkładania"
            place = self.places[number - 1]
            if not place.taught:
                return f"ustaw punkt „Odkładanie {number}”"
            if place.nx > 1 and place.dx_um == 0:
                return f"w „Odkładanie {number}” podaj odstęp między klockami w rzędzie"
            if place.ny > 1 and place.dy_um == 0:
                return f"w „Odkładanie {number}” podaj wysokość warstwy"
            if place.top_y_um() < self.safe_y_um:
                return f"stos w „Odkładanie {number}” sięga ponad wysokość przejazdu"
        return ""


# ============================================================ odbiór w tle

class _Reader(QThread):
    """Czyta port w osobnym wątku, żeby okno się nie zacinało."""
    line = pyqtSignal(str)
    lost = pyqtSignal(str)

    def __init__(self, port: serial.Serial):
        super().__init__()
        self.port = port
        self.running = True

    def run(self):
        buffer = b""
        while self.running:
            try:
                chunk = self.port.read(self.port.in_waiting or 1)
            except Exception as error:      # np. wyjęty kabel USB
                if self.running:
                    self.lost.emit(str(error))
                return
            buffer += chunk
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    self.line.emit(text)


# ============================================================ klient

class RobotClient(QObject):
    state_changed = pyqtSignal()           # zmieniło się coś, od czego zależą przyciski
    status = pyqtSignal(object)            # Status (20 razy na sekundę)
    sort_status = pyqtSignal(object)       # SortStatus
    sort_event = pyqtSignal(str, list)     # EV <nazwa> <argumenty>
    axes_changed = pyqtSignal(dict)        # nazwa osi -> AxisInfo
    recipe = pyqtSignal(object)            # Recipe odczytana z robota
    done = pyqtSignal(str, list)           # komenda ruchu zakończona: nazwa, [x_um, y_um]
    failed = pyqtSignal(str, str)          # komenda ruchu przerwana: nazwa, kod
    rejected = pyqtSignal(str, str)        # komenda odrzucona: nazwa, kod
    alarm = pyqtSignal(str)
    log = pyqtSignal(str, str)             # rodzaj ("tx", "rx", "info", "err"), tekst
    log_sample = pyqtSignal(list)          # linia L z DUMP: [t_ms, r_um, y_um, u, flagi]

    TELEMETRY_TIMEOUT_S = 0.5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.port = None
        self.reader = None
        self.next_id = 0
        self.pending = {}                  # numer komendy -> jej tekst
        self.last = Status()               # ostatnia telemetria
        self.sort = SortStatus()
        self.axes = dict(DEFAULT_AXES)
        self._telemetry_ok = False
        self._recipe_in_progress = None    # składana z kolejnych linii RCP
        self._last_state_key = None
        self._watchdog = QTimer(self)
        self._watchdog.timeout.connect(self._check_telemetry)
        self._watchdog.start(200)

    # ---------------- stan (z tego korzystają panele) ----------------

    @property
    def is_connected(self) -> bool:
        return self.port is not None and self.port.is_open

    @property
    def live(self) -> bool:
        """Połączony i telemetria przychodzi na bieżąco."""
        return self.is_connected and self._telemetry_ok

    @property
    def sorting(self) -> bool:
        return self.live and self.sort.running

    @property
    def ready(self) -> bool:
        """Robot stoi i czeka na polecenie (można nim sterować ręcznie)."""
        return self.live and self.last.state == "IDLE" and not self.sort.running

    @property
    def homed(self) -> bool:
        return self.live and self.last.homed

    @property
    def in_alarm(self) -> bool:
        return self.live and self.last.state == "ALARM"

    def _notify_if_state_changed(self):
        key = (self.is_connected, self._telemetry_ok, self.last.state, self.last.homed,
               self.last.alarm, self.sort.running, self.sort.pausing)
        if key != self._last_state_key:
            self._last_state_key = key
            self.state_changed.emit()

    # ---------------- połączenie ----------------

    def connect_to(self, device: str):
        self.disconnect()
        try:
            self.port = serial.Serial(device, 115200, timeout=0.05)
        except Exception as error:
            self.port = None
            self.log.emit("err", f"Nie można otworzyć {device}: {error}")
            self._notify_if_state_changed()
            return
        self.reader = _Reader(self.port)
        self.reader.line.connect(self._on_line)
        self.reader.lost.connect(self._on_lost)
        self.reader.start()
        self.log.emit("info", f"Połączono z {device}")
        self._notify_if_state_changed()
        self._ask_for_setup()

    def disconnect(self):
        if self.reader:
            self.reader.running = False
            self.reader.wait(500)
            self.reader = None
        if self.port:
            try:
                self.port.close()
            except Exception:
                pass
            self.port = None
            self.log.emit("info", "Rozłączono")
        self.pending.clear()
        self._telemetry_ok = False
        self.last = Status()
        self.sort = SortStatus()
        self.sort_status.emit(self.sort)
        self._notify_if_state_changed()

    def _on_lost(self, why: str):
        self.log.emit("err", f"Utracono połączenie: {why}")
        self.disconnect()

    def _ask_for_setup(self):
        self.send("PING")
        self.send("INFO")       # wymiary przestrzeni roboczej
        self.send("RECIPE")     # punkty zapisane w robocie

    # ---------------- wysyłanie ----------------

    def send(self, text: str) -> int:
        """Wysyła komendę. Zwraca jej numer (0, gdy nie ma połączenia)."""
        if not self.is_connected:
            return 0
        self.next_id = self.next_id % 65535 + 1
        self.pending[self.next_id] = text
        try:
            self.port.write(f"#{self.next_id} {text}\n".encode())
        except Exception as error:
            self._on_lost(str(error))
            return 0
        if text != "RECIPE":
            self.log.emit("tx", text)
        return self.next_id

    def move(self, x_um: int, y_um: int, speed_pct: int = 100):
        self.send(f"MOVE {int(x_um)} {int(y_um)} {int(speed_pct)}")

    def jog(self, axis: str, delta_um: int, speed_pct: int = 100):
        self.send(f"JOG {axis} {int(delta_um)} {int(speed_pct)}")

    def home(self):
        self.send("HOME")

    def stop(self):
        self.send("STOP")

    def estop(self):
        self.send("ESTOP")

    def reset_alarm(self):
        self.send("RESET")

    def grip(self, close: bool):
        self.send("GRIP CLOSE" if close else "GRIP OPEN")

    def start_sorting(self):
        self.send("RUN")

    def pause_sorting(self):
        self.send("PAUSE")

    def set_fill(self, place_number: int, count: int):
        self.send(f"FILL {place_number} {count}")

    def read_recipe(self):
        self.send("RECIPE")

    def write_recipe(self, recipe: Recipe):
        """Ustawia punkty w robocie i zapisuje je w jego pamięci flash."""
        for command in recipe.commands():
            self.send(command)
        self.send("SAVE")
        self.send("RECIPE")     # odczyt zwrotny: robot odpowiada, czy komplet

    # ---------------- odbiór ----------------

    def _on_line(self, line: str):
        parts = line.split()
        head = parts[0]
        if head == "ST":
            self._parse_status(parts)
        elif head == "SO":
            self._parse_sort(parts)
        elif head == "RCP":
            self._parse_recipe_line(parts)
        elif head == "EV" and len(parts) >= 2:
            self.sort_event.emit(parts[1], parts[2:])
        elif head == "L":
            # próbki przebiegu z DUMP (tysiące linii) - nie do dziennika
            try:
                self.log_sample.emit([int(v) for v in parts[1:6]])
            except ValueError:
                pass
        elif head.startswith("#"):
            self._parse_reply(line, parts)
        elif head == "ALARM":
            code = parts[1] if len(parts) > 1 else "?"
            self.log.emit("err", f"Alarm: {code}")
            self.alarm.emit(code)
        elif head == "BOOT":
            self.log.emit("info", f"Sterownik uruchomiony ({' '.join(parts[1:])})")
            self._ask_for_setup()
        else:
            self.log.emit("rx", line)

    def _parse_status(self, p):
        # ST <stan> <homed> <x_um> <y_um> <enc_x> <enc_y> <krańcówki_hex> <alarm> <czujniki_hex> <chwytak>
        if len(p) < 11:
            return
        try:
            sensors = int(p[9], 16)
            self.last = Status(state=p[1], homed=p[2] == "1", x_um=int(p[3]), y_um=int(p[4]),
                               limits=int(p[7], 16), alarm=p[8],
                               present=bool(sensors & 1), metal=bool(sensors & 2), grip=p[10])
        except ValueError:
            return
        self._telemetry_ok = True
        self.status.emit(self.last)
        self._notify_if_state_changed()

    def _parse_sort(self, p):
        # SO <faza> <pauza> <ostatni_klocek> <zapełnienie 1..3> <odłożone_razem>
        if len(p) < 5 + BIN_COUNT:
            return
        try:
            self.sort = SortStatus(phase=p[1], pausing=p[2] == "1", part=p[3],
                                   fills=[int(v) for v in p[4:4 + BIN_COUNT]],
                                   placed=int(p[4 + BIN_COUNT]))
        except ValueError:
            return
        self.sort_status.emit(self.sort)
        self._notify_if_state_changed()

    def _parse_recipe_line(self, p):
        if self._recipe_in_progress is None:
            self._recipe_in_progress = Recipe()
        r = self._recipe_in_progress
        try:
            key, v = p[1], p[2:]
            if key == "PICK":
                r.pick_x_um, r.pick_y_um, r.pick_taught = int(v[0]), int(v[1]), v[2] == "1"
            elif key == "SAFE":
                r.safe_y_um = int(v[0])
            elif key == "SPEED":
                r.speed_pct = int(v[0])
            elif key == "GRIP":
                r.grip_open_us, r.grip_close_us, r.grip_ms = int(v[0]), int(v[1]), int(v[2])
            elif key == "BIN":
                index = int(v[0]) - 1
                taught = v[7] == "1"
                if 0 <= index < BIN_COUNT and taught:       # nieustawione miejsce zostaje z domyślną siatką
                    r.places[index] = Place(int(v[1]), int(v[2]), int(v[3]), int(v[4]),
                                            max(int(v[5]), 1), max(int(v[6]), 1), taught)
            elif key == "RULE":
                r.rules[v[0]] = int(v[1])
        except (IndexError, ValueError):
            pass

    def _parse_reply(self, line, p):
        # #id OK [info] | #id ERR <kod> | #id DONE <x> <y> | #id FAIL <kod>
        try:
            command_id = int(p[0][1:])
        except ValueError:
            return
        kind = p[1] if len(p) > 1 else ""
        command = self.pending.get(command_id, "")
        name = command.split()[0].upper() if command else ""

        if kind == "OK":
            if name not in MOTION_COMMANDS:         # komendy ruchu czekają jeszcze na DONE
                self.pending.pop(command_id, None)
            if name == "INFO":
                self._parse_info(p[2:])
            elif name == "RECIPE":
                recipe, self._recipe_in_progress = self._recipe_in_progress or Recipe(), None
                recipe.missing = p[3] if len(p) > 3 and p[2] == "MISSING" else ""
                self.recipe.emit(recipe)
            elif len(p) > 2:
                self.log.emit("rx", line)
        elif kind == "ERR":
            code = " ".join(p[2:]) or "?"           # np. "RECIPE BIN2"
            self.pending.pop(command_id, None)
            self.log.emit("err", f"{command or 'komenda'}: odrzucona ({code})")
            self.rejected.emit(name, code)
        elif kind == "DONE":
            position = [int(v) for v in p[2:] if v.lstrip("-").isdigit()]
            self.pending.pop(command_id, None)
            self.log.emit("rx", f"{command}: gotowe")
            self.done.emit(name, position)
        elif kind == "FAIL":
            code = p[2] if len(p) > 2 else "?"
            self.pending.pop(command_id, None)
            self.log.emit("err", f"{command}: przerwana ({code})")
            self.failed.emit(name, code)

    def _parse_info(self, fields):
        # X <soft_min> <soft_max> <długość> Y <soft_min> <soft_max> <długość>
        try:
            for i in range(0, len(fields) - 3, 4):
                self.axes[fields[i]] = AxisInfo(int(fields[i + 1]), int(fields[i + 2]), int(fields[i + 3]))
        except ValueError:
            return
        self.axes_changed.emit(dict(self.axes))

    # ---------------- nadzór telemetrii ----------------

    def _check_telemetry(self):
        silent_for = time.monotonic() - self.last.stamp
        if self.is_connected and self._telemetry_ok and silent_for > self.TELEMETRY_TIMEOUT_S:
            self._telemetry_ok = False
            self._notify_if_state_changed()
