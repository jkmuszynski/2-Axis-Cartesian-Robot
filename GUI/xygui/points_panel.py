"""Zakładka „Punkty”: punkt poboru, dwa miejsca odkładania i wysokość przejazdu.

Punkt ustawia się tak: dojedź chwytakiem ruchem ręcznym na miejsce i kliknij
„Ustaw tutaj”. Liczby można potem poprawić ręcznie. Panel tylko edytuje obiekt
Recipe; o zapis do robota dba okno główne.
"""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .messages import PARTS
from .robot import PART_TYPES, PLACE_COUNT
from .widgets import button, int_spin, mm_spin, set_axis_range, set_um, to_um

TEACH_TIP = "Zapisz miejsce, w którym teraz stoi chwytak"
GO_TIP = "Dojedź do tego punktu bezpieczną drogą: w górę, bokiem, w dół"


class PointCard(QGroupBox):
    """Ramka jednego punktu: X, Y, „Ustaw tutaj”, „Jedź”. Baza dla miejsca odkładania."""
    position_edited = pyqtSignal()  # operator wpisał X albo Y ręcznie
    teach_clicked = pyqtSignal()
    go_clicked = pyqtSignal()

    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.grid = QGridLayout(self)
        self.grid.setHorizontalSpacing(6)
        self.state_label = QLabel()
        self.x = mm_spin(unit=False)
        self.y = mm_spin(unit=False)
        self.teach_button = button("Ustaw tutaj", "primary", TEACH_TIP)
        self.go_button = button("Jedź", tip=GO_TIP)
        self.grid.addWidget(self.state_label, 0, 0, 1, 4)
        self.grid.addWidget(QLabel("X"), 1, 0)
        self.grid.addWidget(self.x, 1, 1)
        self.grid.addWidget(QLabel("Y"), 1, 2)
        self.grid.addWidget(self.y, 1, 3)
        self.grid.addWidget(self.teach_button, 2, 0, 1, 2)
        self.grid.addWidget(self.go_button, 2, 2, 1, 2)
        self.grid.setRowStretch(9, 1)

        self.x.valueChanged.connect(self.position_edited)
        self.y.valueChanged.connect(self.position_edited)
        self.teach_button.clicked.connect(self.teach_clicked)
        self.go_button.clicked.connect(self.go_clicked)

    def show_taught(self, taught: bool):
        self.state_label.setText("✓ ustawiony" if taught else "✗ jeszcze nieustawiony")
        self.state_label.setStyleSheet(f"color: {theme.OK if taught else theme.ALARM}; font-weight: 600;")


class PlaceCard(PointCard):
    """Miejsce odkładania: punkt pierwszego klocka + rodzaj klocka + siatka."""
    grid_edited = pyqtSignal()      # zmieniono liczbę klocków, warstw albo odstępy

    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.part = QComboBox()
        self.part.setToolTip("Który rodzaj klocka robot odkłada w tym miejscu")
        for part in PART_TYPES:
            self.part.addItem(PARTS[part], part)
        self.nx = int_spin(1, 50, tip="Ile klocków leży obok siebie w jednej warstwie")
        self.dx = mm_spin("Odstęp między klockami w rzędzie [mm]. Ujemny = kolejne klocki w lewo.", -500, 500, unit=False)
        self.ny = int_spin(1, 50, tip="Ile warstw klocków, jedna na drugiej")
        self.dy = mm_spin("Wysokość jednej warstwy [mm], zwykle wysokość klocka", 0, 500, unit=False)
        self.capacity_label = QLabel()
        self.capacity_label.setObjectName("hint")

        rows = (("Klocek", self.part, None, None),
                ("W rzędzie", self.nx, "co", self.dx),
                ("Warstw", self.ny, "co", self.dy))
        for row, (title, first, between, second) in enumerate(rows, start=3):
            self.grid.addWidget(QLabel(title), row, 0)
            if second is None:
                self.grid.addWidget(first, row, 1, 1, 3)
            else:
                self.grid.addWidget(first, row, 1)
                self.grid.addWidget(QLabel(between), row, 2)
                self.grid.addWidget(second, row, 3)
        self.grid.addWidget(self.capacity_label, 6, 0, 1, 4)

        for spin in (self.nx, self.dx, self.ny, self.dy):
            spin.valueChanged.connect(self.grid_edited)


class PointsPanel(QWidget):
    edited = pyqtSignal()                   # dane w self.recipe się zmieniły
    go_requested = pyqtSignal(int, int)     # „Jedź” do punktu [um]

    def __init__(self, robot, recipe, parent=None):
        super().__init__(parent)
        self.robot = robot
        self.recipe = recipe
        self._loading = False               # True, gdy pola wypełnia program, a nie operator

        self.pick = PointCard("Punkt poboru")
        self.places = [PlaceCard(f"Odkładanie {n}") for n in range(1, PLACE_COUNT + 1)]
        safe_box = self._build_safe_height()

        cards = QHBoxLayout()
        cards.addWidget(self.pick)
        for card in self.places:
            cards.addWidget(card)
        cards.addWidget(safe_box)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addLayout(cards, 1)
        layout.addWidget(self.hint)

        self.pick.position_edited.connect(lambda: self._fields_edited(taught=self.pick))
        self.pick.teach_clicked.connect(lambda: self._teach(self.pick))
        self.pick.go_clicked.connect(lambda: self.go_requested.emit(self.recipe.pick_x_um, self.recipe.pick_y_um))
        for index, card in enumerate(self.places):
            card.position_edited.connect(lambda c=card: self._fields_edited(taught=c))
            card.grid_edited.connect(lambda: self._fields_edited())
            card.part.currentIndexChanged.connect(lambda _, i=index: self._part_chosen(i))
            card.teach_clicked.connect(lambda c=card: self._teach(c))
            card.go_clicked.connect(lambda i=index: self._go_to_place(i))
        self.load(recipe)

    def _build_safe_height(self):
        box = QGroupBox("Wysokość przejazdu")
        box.setMaximumWidth(210)
        layout = QVBoxLayout(box)
        text = QLabel("Na tej wysokości robot przenosi klocek w bok. Musi być nad rampą "
                      "i nad najwyższą warstwą klocków.")
        text.setWordWrap(True)
        text.setObjectName("hint")
        self.safe_y = mm_spin(unit=False)
        self.safe_teach = button("Ustaw tutaj", "primary", "Ustaw wysokość przejazdu na obecną wysokość chwytaka")
        row = QHBoxLayout()
        row.addWidget(QLabel("Y"))
        row.addWidget(self.safe_y, 1)
        layout.addWidget(text)
        layout.addLayout(row)
        layout.addWidget(self.safe_teach)
        layout.addStretch()
        self.safe_y.valueChanged.connect(lambda _: self._fields_edited())
        self.safe_teach.clicked.connect(self._teach_safe_height)
        return box

    # ---------------- dane <-> pola ----------------

    def load(self, recipe):
        """Pokazuje dane w polach (np. po odczycie z robota)."""
        self.recipe = recipe
        self._loading = True
        set_um(self.pick.x, recipe.pick_x_um)
        set_um(self.pick.y, recipe.pick_y_um)
        set_um(self.safe_y, recipe.safe_y_um)
        for index, card in enumerate(self.places):
            place = recipe.places[index]
            set_um(card.x, place.x_um)
            set_um(card.y, place.y_um)
            set_um(card.dx, place.dx_um)
            set_um(card.dy, place.dy_um)
            card.nx.setValue(place.nx)
            card.ny.setValue(place.ny)
        # rodzaje klocków: miejsce 2 dostaje zawsze ten rodzaj, którego nie ma miejsce 1
        first = 1 if recipe.rules.get(PART_TYPES[0]) == 2 else 0
        self.places[0].part.setCurrentIndex(first)
        self.places[1].part.setCurrentIndex(1 - first)
        self._loading = False
        self._show_labels()

    def _store(self):
        """Przepisuje pola do self.recipe."""
        r = self.recipe
        r.pick_x_um, r.pick_y_um = to_um(self.pick.x), to_um(self.pick.y)
        r.safe_y_um = to_um(self.safe_y)
        for index, card in enumerate(self.places):
            place = r.places[index]
            place.x_um, place.y_um = to_um(card.x), to_um(card.y)
            place.dx_um, place.dy_um = to_um(card.dx), to_um(card.dy)
            place.nx, place.ny = card.nx.value(), card.ny.value()
            r.rules[card.part.currentData()] = index + 1

    def _fields_edited(self, taught=None):
        """Operator zmienił pole. `taught` to ramka, której X/Y wpisano ręcznie."""
        if self._loading:
            return
        self._store()
        if taught is self.pick:
            self.recipe.pick_taught = True
        elif taught is not None:
            self.recipe.places[self.places.index(taught)].taught = True
        self._show_labels()
        self.edited.emit()

    def _part_chosen(self, index):
        """Dwa miejsca nie mogą zbierać tego samego rodzaju: drugie dostaje ten drugi rodzaj."""
        if self._loading:
            return
        chosen = self.places[index].part.currentIndex()
        self._loading = True
        self.places[1 - index].part.setCurrentIndex(1 - chosen)
        self._loading = False
        self._fields_edited()

    def _show_labels(self):
        self.pick.show_taught(self.recipe.pick_taught)
        for index, card in enumerate(self.places):
            place = self.recipe.places[index]
            card.show_taught(place.taught)
            card.capacity_label.setText(f"Mieści {place.capacity} klocków")

    # ---------------- przyciski ----------------

    def _teach(self, card):
        """„Ustaw tutaj”: wpisuje do ramki obecną pozycję robota."""
        self._loading = True
        set_um(card.x, self.robot.last.x_um)
        set_um(card.y, self.robot.last.y_um)
        self._loading = False
        self._fields_edited(taught=card)

    def _teach_safe_height(self):
        set_um(self.safe_y, self.robot.last.y_um)       # zmiana pola sama wywoła _fields_edited

    def _go_to_place(self, index):
        place = self.recipe.places[index]
        self.go_requested.emit(place.x_um, place.y_um)

    def set_axes(self, axes):
        self._loading = True
        for spin in [self.pick.x] + [card.x for card in self.places]:
            set_axis_range(spin, axes["X"])
        for spin in [self.pick.y, self.safe_y] + [card.y for card in self.places]:
            set_axis_range(spin, axes["Y"])
        self._loading = False
        self.load(self.recipe)

    def refresh(self):
        """Włącza i wyłącza pola według stanu robota."""
        can_edit = not self.robot.sorting
        can_teach = self.robot.ready and self.robot.homed
        for card in [self.pick] + self.places:
            card.setEnabled(can_edit)
            card.teach_button.setEnabled(can_teach)
        self.safe_y.setEnabled(can_edit)
        self.safe_teach.setEnabled(can_teach)
        self.pick.go_button.setEnabled(can_teach and self.recipe.pick_taught)
        for index, card in enumerate(self.places):
            card.go_button.setEnabled(can_teach and self.recipe.places[index].taught)
        if can_teach:
            self.hint.setText("Dojedź chwytakiem na miejsce (ruch ręczny) i kliknij „Ustaw tutaj”. Wymiary w milimetrach.")
        elif self.robot.sorting:
            self.hint.setText("Punkty można zmieniać po zatrzymaniu sortowania.")
        elif self.robot.live and not self.robot.homed:
            self.hint.setText("„Ustaw tutaj” działa po zbazowaniu osi – pozycje są liczone od zera maszyny.")
        else:
            self.hint.setText("Aby ustawiać punkty, połącz się z robotem i zbazuj osie.")
