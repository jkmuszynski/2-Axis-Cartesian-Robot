"""Połączenie ze sterownikiem: numerowane komendy, odpowiedzi i telemetria ST."""
import threading
import time
from dataclasses import dataclass

import serial

from .pins import LIMIT_BITS


class LinkError(Exception):
    pass


class Rejected(LinkError):
    """Sterownik odpowiedział ERR."""
    def __init__(self, cmd, code):
        super().__init__(f"{cmd}: ERR {code}")
        self.cmd, self.code = cmd, code


@dataclass
class Telemetry:
    state: str = "?"
    homed: bool = False
    x_um: int = 0
    y_um: int = 0
    enc_x: int = 0
    enc_y: int = 0
    limits: int = 0
    alarm: str = "NONE"
    io: int = 0
    grip: str = "OFF"
    stamp: float = 0.0

    def limit(self, name):
        return bool(self.limits & (1 << LIMIT_BITS[name]))

    @property
    def present(self):
        return bool(self.io & 1)

    @property
    def metal(self):
        return bool(self.io & 2)


@dataclass
class MoveResult:
    steps: int
    enc: int
    limit: str          # NONE, X_MIN, ... ESTOP


class Link:
    def __init__(self, port, baud=115200):
        try:
            self.ser = serial.Serial(port, baud, timeout=0.05)
        except Exception as e:
            raise LinkError(f"Nie można otworzyć {port}: {e}") from e
        self.port = port
        self.st = Telemetry()
        self._next = 0
        self._replies = {}          # id -> lista (rodzaj, pola)
        self._extra = []            # linie bez numeru (RCP, EV, ...)
        self._cv = threading.Condition()
        self._run = True
        self._thr = threading.Thread(target=self._reader, daemon=True)
        self._thr.start()

    def close(self):
        self._run = False
        self._thr.join(0.5)
        try:
            self.ser.close()
        except Exception:
            pass

    # ------------------------------------------------------------ odbiór

    def _reader(self):
        buf = b""
        while self._run:
            try:
                chunk = self.ser.read(self.ser.in_waiting or 1)
            except Exception:
                return
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._on_line(line)

    def _on_line(self, line):
        p = line.split()
        with self._cv:
            if p[0] == "ST" and len(p) >= 9:
                try:
                    self.st = Telemetry(p[1], p[2] == "1", int(p[3]), int(p[4]), int(p[5]), int(p[6]),
                                        int(p[7], 16), p[8],
                                        int(p[9], 16) if len(p) > 9 else 0,
                                        p[10] if len(p) > 10 else "OFF", time.monotonic())
                except ValueError:
                    pass
            elif p[0].startswith("#") and len(p) >= 2:
                try:
                    cid = int(p[0][1:])
                except ValueError:
                    return
                self._replies.setdefault(cid, []).append((p[1], p[2:]))
            else:
                self._extra.append(line)
                del self._extra[:-200]
            self._cv.notify_all()

    # ------------------------------------------------------------ wysyłanie

    def _send(self, text):
        with self._cv:
            self._next = self._next % 65535 + 1
            cid = self._next
            self._replies.pop(cid, None)
        self.ser.write(f"#{cid} {text}\n".encode())
        return cid

    def _wait(self, cid, kinds, timeout):
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                for i, (kind, fields) in enumerate(self._replies.get(cid, [])):
                    if kind in kinds:
                        del self._replies[cid][i]
                        return kind, fields
                left = end - time.monotonic()
                if left <= 0:
                    return None, []
                self._cv.wait(left)

    def cmd(self, text, timeout=2.0):
        """Komenda z odpowiedzią OK/ERR. Zwraca pola po OK, przy ERR rzuca Rejected."""
        cid = self._send(text)
        kind, fields = self._wait(cid, ("OK", "ERR"), timeout)
        if kind is None:
            raise LinkError(f"{text}: brak odpowiedzi sterownika")
        if kind == "ERR":
            raise Rejected(text, " ".join(fields))
        return fields

    def cmd_lines(self, text, prefix, timeout=2.0):
        """Komenda, po której sterownik wysyła linie z danym prefiksem (np. RCP), a potem OK."""
        with self._cv:
            self._extra.clear()
        fields = self.cmd(text, timeout)
        with self._cv:
            lines = [l for l in self._extra if l.startswith(prefix)]
        return fields, lines

    def tmove(self, axis, steps, speed, timeout=None):
        """TMOVE w trybie serwisowym. Czeka na koniec ruchu."""
        if timeout is None:
            timeout = abs(steps) / max(speed, 1) * 1.5 + 5.0
        text = f"TMOVE {axis} {int(steps)} {int(speed)}"
        cid = self._send(text)
        kind, fields = self._wait(cid, ("OK", "ERR"), 2.0)
        if kind is None:
            raise LinkError(f"{text}: brak odpowiedzi sterownika")
        if kind == "ERR":
            raise Rejected(text, " ".join(fields))
        try:
            kind, fields = self._wait(cid, ("DONE", "FAIL"), timeout)
        except KeyboardInterrupt:
            self.stop()
            raise
        if kind is None:
            self.stop()
            raise LinkError(f"{text}: ruch nie skończył się w {timeout:.0f} s (zatrzymano)")
        if kind == "FAIL":
            raise LinkError(f"{text}: przerwany ({' '.join(fields)})")
        return MoveResult(int(fields[0]), int(fields[1]), fields[2])

    def tmove_start(self, axis, steps, speed):
        """TMOVE bez czekania na koniec; zwraca numer komendy do tmove_poll."""
        text = f"TMOVE {axis} {int(steps)} {int(speed)}"
        cid = self._send(text)
        kind, fields = self._wait(cid, ("OK", "ERR"), 2.0)
        if kind is None:
            raise LinkError(f"{text}: brak odpowiedzi sterownika")
        if kind == "ERR":
            raise Rejected(text, " ".join(fields))
        return cid

    def tmove_poll(self, cid, timeout):
        """None = ruch trwa; MoveResult po DONE; limit 'STOPPED' po przerwaniu komendą STOP."""
        kind, fields = self._wait(cid, ("DONE", "FAIL"), timeout)
        if kind is None:
            return None
        if kind == "FAIL":
            return MoveResult(0, 0, "STOPPED" if fields and fields[0] == "STOPPED" else " ".join(fields))
        return MoveResult(int(fields[0]), int(fields[1]), fields[2])

    def motion(self, text, timeout):
        """Komenda ruchu w zwykłej pracy (MOVE, HOME). Czeka na DONE albo FAIL.

        Zwraca (udało_się, pola_odpowiedzi, korekty). Korekty to lista (x_um, y_um): pozycja z enkoderów
        tuż przed dojazdem poprawkowym. Wykrywane z telemetrii: przejście VERIFY -> MOVING w trakcie komendy.
        """
        cid = self._send(text)
        kind, fields = self._wait(cid, ("OK", "ERR"), 2.0)
        if kind is None:
            raise LinkError(f"{text}: brak odpowiedzi sterownika")
        if kind == "ERR":
            raise Rejected(text, " ".join(fields))
        end = time.monotonic() + timeout
        corrections, prev, seen, before = [], None, 0.0, None
        try:
            while True:
                kind, fields = self._wait(cid, ("DONE", "FAIL"), 0.02)
                st = self.st
                if st.stamp != seen:
                    seen = st.stamp
                    if prev == "VERIFY" and st.state == "MOVING":
                        corrections.append(before)
                    if st.state == "VERIFY":
                        before = (st.x_um, st.y_um)
                    prev = st.state
                if kind is not None:
                    return kind == "DONE", fields, corrections
                if time.monotonic() > end:
                    self.stop()
                    raise LinkError(f"{text}: ruch nie skończył się w {timeout:.0f} s (zatrzymano)")
        except KeyboardInterrupt:
            self.stop()
            raise

    def stop(self):
        try:
            self.ser.write(b"#0 STOP\n")
        except Exception:
            pass

    def telemetry(self, fresh_after=None, timeout=1.0):
        """Ostatnia telemetria; z fresh_after czeka na ramkę nowszą niż ten czas."""
        end = time.monotonic() + timeout
        with self._cv:
            while fresh_after is not None and self.st.stamp <= fresh_after:
                left = end - time.monotonic()
                if left <= 0:
                    raise LinkError("brak telemetrii ze sterownika")
                self._cv.wait(left)
            return self.st

    def settle(self):
        """Telemetria odczytana już po zakończeniu poprzedniej operacji."""
        return self.telemetry(fresh_after=time.monotonic() + 0.06, timeout=1.5)
