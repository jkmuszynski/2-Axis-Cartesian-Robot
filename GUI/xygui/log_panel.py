"""Zakładka „Dziennik”: co wysłano do robota i co odpowiedział. Przydaje się przy szukaniu usterek."""
import time

from PyQt6.QtWidgets import QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from . import theme

COLORS = {"tx": theme.ACCENT, "rx": theme.INK, "info": theme.MUTED, "err": theme.ALARM}
PREFIXES = {"tx": "→", "rx": "←", "info": "•", "err": "!"}


class LogPanel(QWidget):
    def __init__(self, robot, parent=None):
        super().__init__(parent)
        self.robot = robot
        self.text = QPlainTextEdit()
        self.text.setObjectName("log")
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(2000)
        self.command = QLineEdit()
        self.command.setPlaceholderText("Komenda dla sterownika, np. JOG X 5000 50  (Enter wysyła; lista w docs/PROTOCOL.md)")
        self.command.returnPressed.connect(self._send_command)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.command)

    def add(self, kind, text):
        """Dopisuje linię. `kind`: tx (wysłane), rx (odebrane), info, err."""
        stamp = time.strftime("%H:%M:%S")
        safe = text.replace("&", "&amp;").replace("<", "&lt;")
        self.text.appendHtml(f'<span style="color:{theme.MUTED}">{stamp}</span> '
                             f'<span style="color:{COLORS[kind]}">{PREFIXES[kind]} {safe}</span>')

    def _send_command(self):
        text = self.command.text().strip()
        if text:
            self.robot.send(text)
            self.command.clear()

    def refresh(self):
        self.command.setEnabled(self.robot.is_connected)
