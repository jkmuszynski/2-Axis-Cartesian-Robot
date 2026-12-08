"""Zakładka „Ustawienia”: prędkość pracy automatycznej i strojenie chwytaka.

Te wartości są częścią Recipe, więc zapisują się w robocie razem z punktami.
"""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .widgets import button, int_spin


class SettingsPanel(QWidget):
    edited = pyqtSignal()       # dane w self.recipe się zmieniły

    def __init__(self, robot, recipe, parent=None):
        super().__init__(parent)
        self.robot = robot
        self.recipe = recipe
        self._loading = False

        self.speed = int_spin(1, 100, " %", 5, "Prędkość ruchów robota podczas sortowania")
        self.grip_open = int_spin(500, 2500, " µs", 25, "Szerokość impulsu serwa, gdy chwytak jest otwarty")
        self.grip_close = int_spin(500, 2500, " µs", 25, "Szerokość impulsu serwa, gdy chwytak trzyma klocek")
        self.grip_time = int_spin(50, 5000, " ms", 50, "Ile robot czeka, aż chwytak się otworzy albo zamknie")
        self.test_open = button("Sprawdź: otwórz")
        self.test_close = button("Sprawdź: zamknij")

        work = QGroupBox("Praca automatyczna")
        work_grid = QGridLayout(work)
        work_grid.addWidget(QLabel("Prędkość"), 0, 0)
        work_grid.addWidget(self.speed, 0, 1)
        work_grid.setRowStretch(1, 1)

        gripper = QGroupBox("Chwytak (serwo)")
        grid = QGridLayout(gripper)
        grid.addWidget(QLabel("Otwarty"), 0, 0)
        grid.addWidget(self.grip_open, 0, 1)
        grid.addWidget(self.test_open, 0, 2)
        grid.addWidget(QLabel("Zamknięty"), 1, 0)
        grid.addWidget(self.grip_close, 1, 1)
        grid.addWidget(self.test_close, 1, 2)
        grid.addWidget(QLabel("Czas ruchu"), 2, 0)
        grid.addWidget(self.grip_time, 2, 1)
        hint = QLabel("Zmień wartość i kliknij „Sprawdź”, żeby od razu zobaczyć efekt na chwytaku.")
        hint.setObjectName("hint")
        grid.addWidget(hint, 3, 0, 1, 3)
        grid.setRowStretch(4, 1)

        row = QHBoxLayout()
        row.addWidget(work, 1)
        row.addWidget(gripper, 2)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addStretch()

        for spin in (self.speed, self.grip_open, self.grip_close, self.grip_time):
            spin.valueChanged.connect(self._fields_edited)
        self.test_open.clicked.connect(lambda: self._test_gripper(close=False))
        self.test_close.clicked.connect(lambda: self._test_gripper(close=True))
        self.load(recipe)

    def load(self, recipe):
        """Pokazuje dane w polach (np. po odczycie z robota)."""
        self.recipe = recipe
        self._loading = True
        self.speed.setValue(recipe.speed_pct)
        self.grip_open.setValue(recipe.grip_open_us)
        self.grip_close.setValue(recipe.grip_close_us)
        self.grip_time.setValue(recipe.grip_ms)
        self._loading = False

    def _fields_edited(self):
        if self._loading:
            return
        r = self.recipe
        r.speed_pct = self.speed.value()
        r.grip_open_us, r.grip_close_us, r.grip_ms = (self.grip_open.value(), self.grip_close.value(),
                                                      self.grip_time.value())
        self.edited.emit()

    def _test_gripper(self, close: bool):
        """Wysyła bieżące ustawienia serwa (jeszcze bez zapisu w pamięci) i rusza chwytakiem."""
        r = self.recipe
        self.robot.send(f"GRIPCFG {r.grip_open_us} {r.grip_close_us} {r.grip_ms}")
        self.robot.grip(close)

    def refresh(self):
        can_edit = not self.robot.sorting
        for spin in (self.speed, self.grip_open, self.grip_close, self.grip_time):
            spin.setEnabled(can_edit)
        self.test_open.setEnabled(self.robot.live and can_edit)
        self.test_close.setEnabled(self.robot.live and can_edit)
