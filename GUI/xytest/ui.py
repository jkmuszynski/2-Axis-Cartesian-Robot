"""Rozmowa z operatorem w terminalu (Windows / Linux) i wersja skryptowa do testów."""
import os
import sys

STATUS_OK, STATUS_WARN, STATUS_FAIL, STATUS_SKIP = "OK", "UWAGA", "BŁĄD", "POMINIĘTO"

_COLORS = {STATUS_OK: "\033[32m", STATUS_WARN: "\033[33m", STATUS_FAIL: "\033[31m",
           STATUS_SKIP: "\033[90m", "title": "\033[1;36m", "hint": "\033[36m", "end": "\033[0m"}


class ConsoleUI:
    def __init__(self, color=True):
        if os.name == "nt":
            os.system("")          # włącza kody ANSI w konsoli Windows 10+
        self.color = color and sys.stdout.isatty()

    def _c(self, key, text):
        return f"{_COLORS[key]}{text}{_COLORS['end']}" if self.color else text

    def title(self, text):
        print()
        print(self._c("title", f"── {text} " + "─" * max(0, 60 - len(text))))

    def say(self, text):
        print(f"  {text}")

    def result(self, status, text, hint=""):
        tag = self._c(status, f"[{status}]")
        print(f"  {tag} {text}")
        if hint:
            for line in hint.splitlines():
                print(self._c("hint", f"        → {line}"))

    def ask(self, question, choices, default=None):
        """choices: dict klawisz -> opis. Zwraca klawisz."""
        opts = " / ".join(f"{k} = {v}" for k, v in choices.items())
        while True:
            ans = input(f"  {question}  [{opts}] ").strip().lower()
            if not ans and default:
                return default
            if ans in choices:
                return ans

    def yes_no(self, question, default=None):
        return self.ask(question, {"t": "tak", "n": "nie"}, default) == "t"

    def enter(self, text):
        input(f"  {text}  [Enter] ")

    def text(self, question):
        return input(f"  {question} ").strip()

    def key_pressed(self):
        """True, gdy operator nacisnął klawisz (Enter) - bez czekania."""
        if os.name == "nt":
            import msvcrt
            hit = False
            while msvcrt.kbhit():
                msvcrt.getwch()
                hit = True
            return hit
        import select
        if select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.readline()
            return True
        return False

    def progress(self, text):
        print(f"\r  {text}   ", end="", flush=True)

    def progress_end(self):
        print()


class ScriptedUI(ConsoleUI):
    """Odpowiedzi z listy - do sprawdzania testów na wirtualnym robocie bez człowieka."""

    def __init__(self, answers=None, on_enter=None, echo=True):
        super().__init__(color=False)
        self.answers = list(answers or [])
        self.on_enter = on_enter            # wywoływane przy enter() i text() zamiast czekania
        self.echo = echo
        self.log = []

    def say(self, text):
        self.log.append(text)
        if self.echo:
            super().say(text)

    def result(self, status, text, hint=""):
        self.log.append(f"[{status}] {text} {hint}")
        if self.echo:
            super().result(status, text, hint)

    def ask(self, question, choices, default=None):
        ans = self.answers.pop(0) if self.answers else (default or next(iter(choices)))
        if self.echo:
            print(f"  {question} -> {ans}")
        return ans

    def enter(self, text):
        if self.echo:
            print(f"  {text} -> [Enter]")
        if self.on_enter:
            self.on_enter(text)

    def text(self, question):
        ans = self.answers.pop(0) if self.answers else ""
        if self.echo:
            print(f"  {question} -> {ans}")
        return ans

    stop_after_s = 2.0              # "operator" naciska Enter po tylu sekundach

    def key_pressed(self):
        import time
        if not hasattr(self, "_t_key"):
            self._t_key = time.monotonic()
        if time.monotonic() - self._t_key >= self.stop_after_s:
            del self._t_key
            return True
        return False

    def progress(self, text):
        pass

    def progress_end(self):
        pass
