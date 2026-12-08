"""Prawa kolumna okna: pozycja, ruch ręczny, jazda do pozycji i chwytak."""
from PyQt6.QtCore import QSettings, Qt, pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .messages import GRIP_STATES
from .widgets import button, mm_spin, set_axis_range, to_um

JOG_STEPS_MM = (0.1, 1.0, 10.0, 50.0)
SPEEDS_PCT = (10, 25, 50, 100)


class ManualPanel(QWidget):
    jog_requested = pyqtSignal(str, int)        # oś ("X"/"Y"), kierunek (+1 / -1)
    move_requested = pyqtSignal(int, int)       # pozycja docelowa [um]

    def __init__(self, robot, parent=None):
        super().__init__(parent)
        self.robot = robot
        self.settings = QSettings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self._build_position())
        layout.addWidget(self._build_jog())
        layout.addWidget(self._build_goto())
        layout.addWidget(self._build_gripper())
        layout.addStretch()

    # ---------------- budowa ----------------

    def _build_position(self):
        box = QGroupBox("Pozycja chwytaka")
        grid = QGridLayout(box)
        grid.setColumnStretch(1, 1)
        self.position_labels = {}
        for row, axis in enumerate(("X", "Y")):
            name = QLabel(axis)
            name.setObjectName("axisName")
            value = QLabel("—")
            value.setObjectName("position")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            unit = QLabel("mm")
            unit.setObjectName("hint")
            grid.addWidget(name, row, 0)
            grid.addWidget(value, row, 1)
            grid.addWidget(unit, row, 2)
            self.position_labels[axis] = value
        return box

    def _build_jog(self):
        box = QGroupBox("Ruch ręczny")
        layout = QVBoxLayout(box)

        # strzałki ułożone tak jak na rysunku: w górę ekranu = Y maleje
        arrows = {"▲": ("Y", -1, 0, 1), "◀": ("X", -1, 1, 0), "▶": ("X", 1, 1, 2), "▼": ("Y", 1, 2, 1)}
        cross = QGridLayout()
        cross.setSpacing(4)
        self.jog_buttons = []
        for symbol, (axis, direction, row, column) in arrows.items():
            b = button(symbol, "jog", f"{axis}{'+' if direction > 0 else '−'}")
            b.clicked.connect(lambda _, a=axis, d=direction: self.jog_requested.emit(a, d))
            cross.addWidget(b, row, column)
            self.jog_buttons.append(b)
        centered = QHBoxLayout()
        centered.addStretch()
        centered.addLayout(cross)
        centered.addStretch()
        layout.addLayout(centered)

        options = QGridLayout()
        options.setHorizontalSpacing(4)
        self.step_group = self._toggle_row(options, 0, "Krok", [f"{s:g} mm" for s in JOG_STEPS_MM], "jog_step")
        self.speed_group = self._toggle_row(options, 1, "Prędkość", [f"{s} %" for s in SPEEDS_PCT], "jog_speed")
        layout.addLayout(options)
        return box

    def _toggle_row(self, grid, row, title, labels, setting_name):
        """Rząd przycisków, z których wciśnięty jest zawsze jeden. Wybór jest zapamiętywany."""
        grid.addWidget(QLabel(title), row, 0)
        group = QButtonGroup(self)
        for i, text in enumerate(labels):
            b = button(text, "toggle")
            b.setCheckable(True)
            group.addButton(b, i)
            grid.addWidget(b, row, i + 1)
        saved = int(self.settings.value(setting_name, 1))
        group.button(saved if 0 <= saved < len(labels) else 1).setChecked(True)
        group.idClicked.connect(lambda i: self.settings.setValue(setting_name, i))
        return group

    def _build_goto(self):
        box = QGroupBox("Jedź do pozycji")
        row = QHBoxLayout(box)
        self.goto_x = mm_spin()
        self.goto_y = mm_spin()
        self.goto_button = button("Jedź", "primary", "Ruch po prostej do wpisanej pozycji")
        self.goto_button.clicked.connect(
            lambda: self.move_requested.emit(to_um(self.goto_x), to_um(self.goto_y)))
        row.addWidget(QLabel("X"))
        row.addWidget(self.goto_x, 1)
        row.addWidget(QLabel("Y"))
        row.addWidget(self.goto_y, 1)
        row.addWidget(self.goto_button)
        self.set_axes(self.robot.axes)
        return box

    def _build_gripper(self):
        box = QGroupBox("Chwytak")
        row = QHBoxLayout(box)
        self.grip_label = QLabel("—")
        self.open_button = button("Otwórz")
        self.close_button = button("Zamknij")
        self.open_button.clicked.connect(lambda: self.robot.grip(close=False))
        self.close_button.clicked.connect(lambda: self.robot.grip(close=True))
        row.addWidget(self.grip_label, 1)
        row.addWidget(self.open_button)
        row.addWidget(self.close_button)
        return box

    # ---------------- użycie ----------------

    def step_um(self) -> int:
        return round(JOG_STEPS_MM[self.step_group.checkedId()] * 1000)

    def speed_pct(self) -> int:
        return SPEEDS_PCT[self.speed_group.checkedId()]

    def set_axes(self, axes):
        set_axis_range(self.goto_x, axes["X"])
        set_axis_range(self.goto_y, axes["Y"])

    def show_status(self, status):
        self.position_labels["X"].setText(f"{status.x_um / 1000:.2f}")
        self.position_labels["Y"].setText(f"{status.y_um / 1000:.2f}")
        self.grip_label.setText(GRIP_STATES.get(status.grip, status.grip).capitalize())

    def refresh(self):
        """Włącza i wyłącza przyciski według stanu robota."""
        ready = self.robot.ready
        for b in self.jog_buttons:
            b.setEnabled(ready)
        self.goto_button.setEnabled(ready and self.robot.homed)
        self.open_button.setEnabled(self.robot.live and not self.robot.sorting)
        self.close_button.setEnabled(self.robot.live and not self.robot.sorting)
        if not self.robot.live:
            for label in self.position_labels.values():
                label.setText("—")
            self.grip_label.setText("—")
