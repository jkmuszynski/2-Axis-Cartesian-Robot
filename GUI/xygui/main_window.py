"""Okno główne: składa panele w całość i pilnuje, co wolno kliknąć.

Układ okna:
    góra    port i „Połącz”, stan robota, „Bazuj osie”, Stop, zatrzymanie awaryjne
    lewo    rysunek przestrzeni roboczej, pod nim zakładki:
            Praca automatyczna | Punkty | Ustawienia | Dziennik
    prawo   pozycja, ruch ręczny, jazda do pozycji, chwytak
"""
import os

import serial.tools.list_ports
from PyQt6.QtCore import QCoreApplication, QSettings, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QComboBox, QFrame, QGroupBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                             QTabWidget, QVBoxLayout, QWidget)

from . import theme
from .log_panel import LogPanel
from .manual_panel import ManualPanel
from .messages import PARTS, STATES, alarm_text, error_text, missing_text
from .points_panel import PointsPanel
from .robot import PART_TYPES, Recipe, RobotClient
from .settings_panel import SettingsPanel
from .twin import TwinView
from .widgets import button, restyle, scrollable
from .work_panel import WorkPanel

SIM_PORT = "/tmp/xy_sim"        # wirtualny robot z test/xy_sim (Linux, WSL)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        QCoreApplication.setOrganizationName("PP-AiR")
        QCoreApplication.setApplicationName("Robot-XY")
        self.setWindowTitle("Robot XY – panel operatora")
        self.settings = QSettings()

        self.robot = RobotClient(self)
        self.recipe = Recipe()      # punkty i ustawienia pokazywane w oknie
        self.unsaved = False        # True: operator coś zmienił i nie zapisał jeszcze w robocie
        self.route = []             # pozostałe odcinki dojazdu do punktu: [(x_um, y_um), ...]

        self._build_window()
        self._connect_signals()
        self._refresh_ports()
        self._recipe_changed()

    # ================================================================ budowa okna

    def _build_window(self):
        self.twin = TwinView()
        self.manual = ManualPanel(self.robot)
        self.work = WorkPanel(self.robot, self.recipe)
        self.points = PointsPanel(self.robot, self.recipe)
        self.options = SettingsPanel(self.robot, self.recipe)
        self.log = LogPanel(self.robot)

        twin_box = QGroupBox("Przestrzeń robocza (widok z przodu)")
        twin_layout = QVBoxLayout(twin_box)
        twin_layout.setContentsMargins(4, 8, 4, 4)
        twin_layout.addWidget(self.twin)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.work, "Praca automatyczna")
        self.tabs.addTab(scrollable(self.points), "Punkty")
        self.tabs.addTab(self.options, "Ustawienia")
        self.tabs.addTab(self.log, "Dziennik")

        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(twin_box, 1)
        left.addWidget(self.tabs)
        left.addLayout(self._build_save_bar())

        self.manual.setFixedWidth(350)
        body = QHBoxLayout()
        body.setSpacing(10)
        body.addLayout(left, 1)
        body.addWidget(self.manual)

        self.guide = QLabel()
        self.guide.setObjectName("guide")
        self.guide.setWordWrap(True)

        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 8, 10, 6)
        layout.setSpacing(8)
        layout.addLayout(self._build_top_bar())
        layout.addWidget(self._build_alarm_banner())
        layout.addWidget(self.guide)
        layout.addLayout(body, 1)
        self.setCentralWidget(root)
        self.resize(1420, 880)

    def _build_top_bar(self):
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(260)
        self.ports_button = button("Odśwież", tip="Poszukaj portów jeszcze raz (np. po podłączeniu kabla USB)")
        self.connect_button = button("Połącz", "primary")
        self.state_chip = QLabel()
        self.state_chip.setObjectName("chip")
        self.homed_chip = QLabel()
        self.homed_chip.setObjectName("chip")
        self.home_button = button("Bazuj osie", tip="Robot dojeżdża do krańcówek i ustala swoje zero. "
                                                    "Potrzebne po każdym włączeniu.")
        self.stop_button = button("Stop", "stop", "Zatrzymaj ruch i sortowanie (Esc)")
        self.estop_button = button("Zatrzymanie awaryjne", "estop",
                                   "Zatrzymaj i zablokuj robota do skasowania alarmu (F12)")
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Port"))
        bar.addWidget(self.port_combo)
        bar.addWidget(self.ports_button)
        bar.addWidget(self.connect_button)
        bar.addSpacing(12)
        bar.addWidget(self.state_chip)
        bar.addWidget(self.homed_chip)
        bar.addWidget(self.home_button)
        bar.addStretch()
        bar.addWidget(self.stop_button)
        bar.addWidget(self.estop_button)
        return bar

    def _build_alarm_banner(self):
        self.alarm_banner = QFrame()
        self.alarm_banner.setObjectName("alarmBanner")
        self.alarm_label = QLabel("")
        self.alarm_reset_button = button("Kasuj alarm")
        row = QHBoxLayout(self.alarm_banner)
        row.setContentsMargins(12, 6, 8, 6)
        row.addWidget(self.alarm_label, 1)
        row.addWidget(self.alarm_reset_button)
        self.alarm_banner.hide()
        return self.alarm_banner

    def _build_save_bar(self):
        """Pasek pod zakładkami: czy punkty i ustawienia są zapisane w robocie."""
        self.save_label = QLabel()
        self.revert_button = button("Cofnij zmiany", tip="Wróć do tego, co jest zapisane w robocie")
        self.save_button = button("Zapisz w robocie", tip="Robot zapamięta punkty i ustawienia także po wyłączeniu")
        bar = QHBoxLayout()
        bar.addWidget(self.save_label, 1)
        bar.addWidget(self.revert_button)
        bar.addWidget(self.save_button)
        return bar

    def _connect_signals(self):
        robot = self.robot
        robot.state_changed.connect(self._refresh)
        robot.status.connect(self._on_status)
        robot.sort_status.connect(self._on_sort_status)
        robot.sort_event.connect(self._on_sort_event)
        robot.axes_changed.connect(self._on_axes)
        robot.recipe.connect(self._on_recipe_from_robot)
        robot.done.connect(self._on_done)
        robot.failed.connect(self._on_failed)
        robot.rejected.connect(self._on_rejected)
        robot.log.connect(self.log.add)

        self.ports_button.clicked.connect(self._refresh_ports)
        self.connect_button.clicked.connect(self._toggle_connection)
        self.home_button.clicked.connect(self._home)
        self.stop_button.clicked.connect(self._stop)
        self.estop_button.clicked.connect(self._emergency_stop)
        self.alarm_reset_button.clicked.connect(robot.reset_alarm)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._stop)
        QShortcut(QKeySequence(Qt.Key.Key_F12), self, activated=self._emergency_stop)

        self.manual.jog_requested.connect(self._jog)
        self.manual.move_requested.connect(self._move_to)
        self.twin.jog_key.connect(self._jog)
        self.twin.go_here.connect(self._move_to)
        self.points.go_requested.connect(self._go_to_point)
        self.points.edited.connect(self._on_recipe_edited)
        self.options.edited.connect(self._on_recipe_edited)
        self.work.start_button.clicked.connect(self._start_sorting)
        self.save_button.clicked.connect(self._save_recipe)
        self.revert_button.clicked.connect(self._revert_recipe)

    # ================================================================ połączenie

    def _refresh_ports(self):
        """Wypełnia listę portów. Port z płytką Nucleo (ST-Link) wybiera sam."""
        remembered = self.settings.value("port", "", str)
        self.port_combo.clear()
        for port in serial.tools.list_ports.comports():
            self.port_combo.addItem(f"{port.device} – {port.description}", port.device)
            if "STLink" in port.description or "STMicro" in port.description:
                self.port_combo.setCurrentIndex(self.port_combo.count() - 1)
        if os.path.exists(SIM_PORT):
            self.port_combo.addItem(f"{SIM_PORT} – symulator", SIM_PORT)
        if self.port_combo.findData(remembered) >= 0:
            self.port_combo.setCurrentIndex(self.port_combo.findData(remembered))
        self._refresh()

    def _toggle_connection(self):
        if self.robot.is_connected:
            self.robot.disconnect()
            return
        device = self.port_combo.currentData()
        if device:
            self.settings.setValue("port", device)
            self.twin.clear_trail()
            self.robot.connect_to(device)
            if not self.robot.is_connected:
                self.statusBar().showMessage(f"Nie udało się otworzyć portu {device}. Szczegóły w zakładce Dziennik.", 8000)

    # ================================================================ dane z robota

    def _on_status(self, status):
        self.twin.show_status(status)
        self.manual.show_status(status)
        self.work.show_status(status)

    def _on_axes(self, axes):
        self.twin.set_axes(axes)
        self.manual.set_axes(axes)
        self.points.set_axes(axes)

    def _on_sort_status(self, sort):
        self.work.show_sort(sort)
        self.twin.set_fills(sort.fills)
        if sort.running:
            self.twin.set_target()

    def _on_sort_event(self, name, args):
        """Zdarzenia pracy automatycznej (linie EV) -> zdania w dzienniku i na pasku stanu."""
        text = " ".join(args)
        if name == "PART":
            self.log.add("info", f"Klocek na rampie: {PARTS.get(text, text)}")
        elif name == "PLACED" and len(args) >= 3:
            self.log.add("info", f"Odłożono klocek ({PARTS.get(args[2], args[2])}) w „Odkładanie {args[0]}”, "
                                 f"leży tam już {args[1]}")
        elif name == "BIN_FULL":
            self._say(f"„Odkładanie {text}” jest pełne. Zabierz klocki i kliknij „Opróżniono”.", kind="err")
        elif name == "GRIP_RETRY":
            self.log.add("err", "Chwytak nie zabrał klocka – ponowna próba")
        elif name == "PART_LOST":
            self.log.add("err", "Klocek zniknął z rampy przed chwytem")
        elif name == "STARTED":
            self._say("Sortowanie uruchomione.")
        elif name == "STOPPED":
            reasons = {"PAUSED": "pauza", "STOP": "Stop", "ESTOP": "zatrzymanie awaryjne", "ALARM": "alarm"}
            self._say(f"Sortowanie zatrzymane ({reasons.get(text, alarm_text(text))}).")
        elif name == "RECIPE":
            self.log.add("info", "Punkty wczytane z pamięci robota" if text == "LOADED"
                         else "W pamięci robota nie ma jeszcze zapisanych punktów")
        else:
            self.log.add("rx", f"EV {name} {text}")

    def _on_done(self, name, position):
        titles = {"MOVE": "Ruch zakończony", "JOG": "Ruch zakończony", "HOME": "Bazowanie zakończone"}
        if len(position) >= 2:
            self.statusBar().showMessage(
                f"{titles.get(name, name)}:  X {position[0] / 1000:.2f}   Y {position[1] / 1000:.2f} mm", 6000)
        if name == "HOME":
            self.twin.clear_trail()
        if name == "MOVE" and self.route:
            self._drive_next_route_step()

    def _on_failed(self, name, code):
        self.route.clear()
        self.statusBar().showMessage(f"{name} przerwane: {alarm_text(code)}", 10000)

    def _on_rejected(self, name, code):
        self.route.clear()
        self.statusBar().showMessage(f"{name}: {error_text(code)}", 8000)

    def _say(self, text, kind="info"):
        self.log.add(kind, text)
        self.statusBar().showMessage(text, 8000)

    # ================================================================ punkty i ustawienia

    def _on_recipe_from_robot(self, recipe):
        """Robot przysłał swoje punkty (po połączeniu, po zapisie albo po „Cofnij zmiany”)."""
        if self.unsaved:
            self.recipe.missing = recipe.missing    # zmian operatora nie nadpisujemy
        else:
            self.recipe = recipe
            # okno obsługuje dwa miejsca: każdy rodzaj klocka musi trafiać do miejsca 1 albo 2
            if sorted(recipe.rules.get(part, 0) for part in PART_TYPES) != [1, 2]:
                recipe.rules = {PART_TYPES[0]: 1, PART_TYPES[1]: 2}
                self.unsaved = True
            self.points.load(recipe)
            self.options.load(recipe)
        self._recipe_changed()

    def _on_recipe_edited(self):
        self.unsaved = True
        self._recipe_changed()

    def _recipe_changed(self):
        self.twin.set_recipe(self.recipe)
        self.work.set_recipe(self.recipe)
        self._refresh()

    def _save_recipe(self):
        self.robot.write_recipe(self.recipe)
        self.unsaved = False        # robot zaraz odeśle punkty i okno pokaże to, co naprawdę przyjął
        self._refresh()

    def _revert_recipe(self):
        self.unsaved = False
        self.robot.read_recipe()

    def _recipe_problem(self) -> str:
        """Czego brakuje do startu sortowania ("" = wszystko ustawione)."""
        problem = self.recipe.problem()
        if not problem and not self.unsaved and self.recipe.missing:
            problem = missing_text(self.recipe.missing)     # werdykt samego robota
        return problem

    def _start_sorting(self):
        if self.unsaved:
            self._save_recipe()
        self.robot.start_sorting()

    # ================================================================ ruch

    def _can_move(self, need_homing=False) -> bool:
        """Sprawdza, czy można teraz ruszyć robotem. Jeśli nie, pisze dlaczego."""
        robot = self.robot
        if not robot.live:
            reason = "Brak połączenia z robotem."
        elif robot.sorting:
            reason = "Trwa sortowanie. Zatrzymaj je („Pauza po cyklu” albo „Stop”), żeby sterować ręcznie."
        elif not robot.ready:
            reason = f"Robot nie jest gotowy ({STATES.get(robot.last.state, robot.last.state)})."
        elif need_homing and not robot.homed:
            reason = error_text("NOT_HOMED")
        else:
            return True
        self.statusBar().showMessage(reason, 5000)
        return False

    def _jog(self, axis, direction):
        if self._can_move():
            self.route.clear()
            self.twin.set_target()
            self.robot.jog(axis, direction * self.manual.step_um(), self.manual.speed_pct())

    def _move_to(self, x_um, y_um):
        """Ruch po prostej do podanej pozycji."""
        if self._can_move(need_homing=True):
            self.route.clear()
            self.twin.set_target(x_um, y_um)
            self.robot.move(x_um, y_um, self.manual.speed_pct())

    def _go_to_point(self, x_um, y_um):
        """Dojazd do ustawionego punktu bezpieczną drogą: w górę, bokiem, w dół.

        Tak samo jeździ robot podczas sortowania, więc nie zahaczy o rampę ani o klocki.
        """
        if not self._can_move(need_homing=True):
            return
        axis_x = self.robot.axes["X"]
        here_x = min(max(self.robot.last.x_um, axis_x.soft_min_um), axis_x.soft_max_um)
        safe_y = self.recipe.safe_y_um
        self.route = [(here_x, safe_y), (x_um, safe_y), (x_um, y_um)]
        self._drive_next_route_step()

    def _drive_next_route_step(self):
        x_um, y_um = self.route.pop(0)
        self.twin.set_target(x_um, y_um)
        self.robot.move(x_um, y_um, self.manual.speed_pct())

    def _home(self):
        self.route.clear()
        self.twin.set_target()
        self.robot.home()

    def _stop(self):
        self.route.clear()
        self.robot.stop()

    def _emergency_stop(self):
        self.route.clear()
        self.robot.estop()

    # ================================================================ stan przycisków i napisów

    def _refresh(self):
        """Ustawia całe okno według stanu robota. Wołane przy każdej istotnej zmianie."""
        robot = self.robot
        connected = robot.is_connected
        problem = self._recipe_problem()

        self.connect_button.setText("Rozłącz" if connected else "Połącz")
        restyle(self.connect_button, "" if connected else "primary")
        self.port_combo.setEnabled(not connected)
        self.ports_button.setEnabled(not connected)
        self.home_button.setEnabled(robot.ready)
        restyle(self.home_button, "primary" if robot.ready and not robot.homed else "")
        self.stop_button.setEnabled(connected)
        self.estop_button.setEnabled(connected)

        self.alarm_banner.setVisible(robot.in_alarm)
        self.alarm_label.setText(f"Alarm: {alarm_text(robot.last.alarm)}")
        self._show_chips()
        self.guide.setText(self._guide_text(problem))

        self.manual.refresh()
        self.points.refresh()
        self.options.refresh()
        self.log.refresh()
        self.work.refresh(can_start=robot.ready and robot.homed and not problem)

        can_save = connected and not robot.sorting
        self.save_button.setEnabled(can_save and self.unsaved)
        self.revert_button.setEnabled(can_save and self.unsaved)
        restyle(self.save_button, "primary" if self.unsaved else "")
        if self.unsaved:
            self.save_label.setText("● Zmiany punktów lub ustawień nie są jeszcze zapisane w robocie.")
            self.save_label.setStyleSheet(f"color: {theme.ALARM};")
        else:
            self.save_label.setText("✓ Punkty i ustawienia są zapisane w robocie." if connected else "")
            self.save_label.setStyleSheet(f"color: {theme.OK};")

    def _show_chips(self):
        robot = self.robot
        if not robot.is_connected:
            text, background, color = "Rozłączony", theme.LINE, theme.INK
        elif not robot.live:
            text, background, color = "Brak danych z robota", theme.WARNING, theme.INK
        elif robot.in_alarm:
            text, background, color = "Alarm", theme.ALARM, "white"
        elif robot.sorting:
            text, background, color = "Sortowanie", theme.OK, "white"
        elif robot.ready:
            text, background, color = "Gotowy", theme.OK, "white"
        else:
            text, background, color = STATES.get(robot.last.state, robot.last.state), theme.ACCENT, "white"
        self.state_chip.setText(text)
        self.state_chip.setStyleSheet(f"background: {background}; color: {color};")

        self.homed_chip.setVisible(robot.live)
        self.homed_chip.setText("Zbazowany" if robot.homed else "Niezbazowany")
        self.homed_chip.setStyleSheet(f"background: {'white' if robot.homed else theme.WARNING}; "
                                      f"color: {theme.INK}; border: 1px solid {theme.LINE};")

    def _guide_text(self, problem) -> str:
        """Jedno zdanie dla operatora: co zrobić teraz."""
        robot = self.robot
        if not robot.is_connected:
            if self.port_combo.count() == 0:
                return "Nie widzę żadnego portu. Podłącz płytkę Nucleo kablem USB i kliknij „Odśwież”."
            return "<b>Krok 1.</b> Wybierz port robota i kliknij „Połącz”."
        if not robot.live:
            return "Robot nie przysyła danych. Sprawdź kabel USB, zasilanie i czy wybrano właściwy port."
        if robot.in_alarm:
            return "Robot zatrzymał się z alarmem. Usuń przyczynę i kliknij „Kasuj alarm”."
        if robot.sorting:
            return ("Robot sortuje. „Pauza po cyklu” zatrzyma go po odłożeniu klocka, "
                    "„Stop” zatrzyma natychmiast.")
        if not robot.homed:
            return "<b>Krok 2.</b> Kliknij „Bazuj osie” – robot znajdzie swoje zero. Upewnij się, że nic nie stoi na drodze."
        if problem:
            return f"<b>Krok 3.</b> Ustaw punkty w zakładce „Punkty”: {problem}."
        if self.unsaved:
            return "Punkty są kompletne. Kliknij „Zapisz w robocie” albo od razu „Start” (zapisze je sam)."
        return "<b>Wszystko gotowe.</b> Kliknij „Start” w zakładce „Praca automatyczna”."

    # ================================================================ zamykanie

    def closeEvent(self, event):
        if self.unsaved and self.robot.is_connected and not self.robot.sorting:
            answer = QMessageBox.question(
                self, "Niezapisane zmiany", "Zmiany punktów nie są zapisane w robocie. Zapisać je teraz?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return
            if answer == QMessageBox.StandardButton.Save:
                self.robot.write_recipe(self.recipe)
                self.robot.port.flush()
        self.robot.disconnect()
        event.accept()
