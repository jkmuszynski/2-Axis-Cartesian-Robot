"""Zakładka „Praca automatyczna”: start, pauza, czujniki i zapełnienie miejsc odkładania."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from . import theme
from .messages import PARTS, PHASES
from .robot import PLACE_COUNT
from .widgets import button, restyle


class WorkPanel(QWidget):
    def __init__(self, robot, recipe, parent=None):
        super().__init__(parent)
        self.robot = robot
        self.recipe = recipe

        # lewa strona: co robot teraz robi + Start / Pauza
        self.phase_label = QLabel(PHASES["OFF"])
        self.phase_label.setObjectName("phase")
        self.counter_label = QLabel("")
        self.counter_label.setObjectName("hint")
        self.start_button = button("▶  Start", "run", "Rozpocznij sortowanie")
        self.pause_button = button("Pauza po cyklu", tip="Robot odłoży trzymany klocek i stanie z pustym chwytakiem")
        self.pause_button.clicked.connect(self.robot.pause_sorting)
        self.block_lamp = self._lamp("Klocek na rampie")
        self.metal_lamp = self._lamp("Metal")

        buttons = QHBoxLayout()
        buttons.addWidget(self.start_button, 2)
        buttons.addWidget(self.pause_button, 1)
        lamps = QHBoxLayout()
        lamps.addWidget(QLabel("Czujniki:"))
        lamps.addWidget(self.block_lamp)
        lamps.addWidget(self.metal_lamp)
        lamps.addStretch()
        left = QVBoxLayout()
        left.addWidget(self.phase_label)
        left.addWidget(self.counter_label)
        left.addSpacing(6)
        left.addLayout(buttons)
        left.addSpacing(6)
        left.addLayout(lamps)
        left.addStretch()

        # prawa strona: zapełnienie miejsc odkładania
        right = QGridLayout()
        right.setHorizontalSpacing(8)
        right.setVerticalSpacing(10)
        right.setColumnStretch(1, 1)
        self.place_rows = []        # (opis, pasek, przycisk „Opróżniono”)
        for index in range(PLACE_COUNT):
            title = QLabel()
            bar = QProgressBar()
            emptied = button("Opróżniono", tip="Kliknij po zabraniu klocków – robot zacznie układać od pierwszego pola")
            emptied.clicked.connect(lambda _, number=index + 1: self.robot.set_fill(number, 0))
            right.addWidget(title, index, 0)
            right.addWidget(bar, index, 1)
            right.addWidget(emptied, index, 2)
            self.place_rows.append((title, bar, emptied))
        right.setRowStretch(PLACE_COUNT, 1)

        layout = QHBoxLayout(self)
        layout.setSpacing(24)
        layout.addLayout(left, 1)
        layout.addLayout(right, 1)
        self.set_recipe(recipe)

    @staticmethod
    def _lamp(text):
        lamp = QLabel(text)
        lamp.setObjectName("lamp")
        lamp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lamp

    @staticmethod
    def _light(lamp, on, color):
        lamp.setStyleSheet(f"background: {color if on else 'white'}; color: {'white' if on else theme.MUTED};")

    # ---------------- użycie ----------------

    def set_recipe(self, recipe):
        self.recipe = recipe
        self.show_sort(self.robot.sort)

    def show_status(self, status):
        self._light(self.block_lamp, status.present, theme.OK)
        self._light(self.metal_lamp, status.metal, theme.STEEL)

    def show_sort(self, sort):
        text = PHASES.get(sort.phase, sort.phase)
        if sort.running and sort.pausing:
            text += "  ·  pauza po tym cyklu"
        self.phase_label.setText(text)
        if sort.phase == "FULL":
            self.phase_label.setStyleSheet(f"background: {theme.WARNING}; padding: 2px 8px; border-radius: 5px;")
        else:
            self.phase_label.setStyleSheet(f"color: {theme.OK if sort.running else theme.INK};")
        self.counter_label.setText(f"Ostatni klocek: {PARTS.get(sort.part, sort.part)}   ·   odłożono: {sort.placed}")

        for index, (title, bar, _) in enumerate(self.place_rows):
            capacity = self.recipe.places[index].capacity
            fill = sort.fills[index]
            part = next((p for p, number in self.recipe.rules.items() if number == index + 1), None)
            title.setText(f"<b>Odkładanie {index + 1}</b>  {PARTS.get(part, '')}")
            bar.setRange(0, capacity)
            bar.setValue(min(fill, capacity))
            bar.setFormat(f"{fill} / {capacity}")
            restyle(bar, "full" if fill >= capacity else "")

    def refresh(self, can_start: bool):
        """Włącza i wyłącza przyciski. `can_start` wylicza okno główne (zna stan punktów)."""
        self.start_button.setEnabled(can_start)
        self.pause_button.setEnabled(self.robot.sorting and not self.robot.sort.pausing)
        for _, _, emptied in self.place_rows:
            emptied.setEnabled(self.robot.live)
        if not self.robot.live:
            self._light(self.block_lamp, False, theme.OK)
            self._light(self.metal_lamp, False, theme.STEEL)
