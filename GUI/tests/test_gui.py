"""Test całego GUI na wirtualnym robocie (prawdziwy firmware + symulowana mechanika).

Uruchomienie (Linux albo WSL, bo symulator potrzebuje pseudo-terminala):

    cd test && make xy_sim            # raz: zbuduj symulator
    cd ../GUI && python tests/test_gui.py [ścieżka do xy_sim] [katalog na zrzuty ekranu]

Test sam uruchamia symulator (czas x6, podajnik kładzie klocek co 0,3 s; rampa
w X=50, Y=250 mm), klika w GUI tak jak operator i sprawdza, co się stało.
"""
import os
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from PyQt6.QtCore import QEvent, Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from xygui import theme  # noqa: E402
from xygui.main_window import SIM_PORT, MainWindow  # noqa: E402

SIMULATOR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "..", "test", "xy_sim")
SHOTS = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()

simulator = subprocess.Popen([SIMULATOR, "-s", "6", "-f", "300"], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL)
time.sleep(0.5)

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(theme.QSS)
window = MainWindow()
window.unsaved = False
window.show()
robot = window.robot
failures = 0


def check(condition, text):
    global failures
    print("OK  " if condition else "FAIL", text)
    failures += not condition


def pump(seconds):
    """Pozwala oknu pracować przez podany czas (odbiór telemetrii, rysowanie)."""
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait(condition, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end and not condition():
        pump(0.05)
    return condition()


def wait_ready(timeout=40.0):
    pump(0.3)
    return wait(lambda: robot.ready and not window.route, timeout)


def near(x_um, y_um):
    return abs(robot.last.x_um - x_um) <= 250 and abs(robot.last.y_um - y_um) <= 100


def shot(name):
    pump(0.2)
    window.grab().save(os.path.join(SHOTS, name + ".png"))


# ---------------------------------------------------------------- połączenie
check("Krok 1" in window.guide.text(), "bez połączenia: podpowiedź „Krok 1”")
check(not window.manual.jog_buttons[0].isEnabled() and not window.work.start_button.isEnabled(),
      "bez połączenia przyciski ruchu i Start są wyłączone")
window.port_combo.setCurrentIndex(window.port_combo.findData(SIM_PORT))
window.connect_button.click()
pump(0.8)
check(robot.live and window.state_chip.text() == "Gotowy", "połączenie i telemetria")
check(abs(window.manual.goto_x.maximum() - robot.axes["X"].soft_max_um / 1000) < 1e-6, "zakres pól z INFO")
check("Krok 2" in window.guide.text(), "po połączeniu: podpowiedź „Krok 2” (bazowanie)")

# ---------------------------------------------------------------- ruch ręczny przed bazowaniem
window.manual.step_group.button(2).click()      # krok 10 mm
window.manual.speed_group.button(3).click()     # 100 %
y0 = robot.last.y_um
window.twin.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
wait_ready()
check(9500 < robot.last.y_um - y0 < 10500, "strzałka w dół na klawiaturze: Y +10 mm")
x0 = robot.last.x_um
window.manual.jog_buttons[1].click()            # ◀
wait_ready()
check(-10500 < robot.last.x_um - x0 < -9500, "przycisk ◀: X -10 mm")
check(not window.manual.goto_button.isEnabled() and not window.points.pick.teach_button.isEnabled(),
      "przed bazowaniem: „Jedź” i „Ustaw tutaj” wyłączone")
window._move_to(200000, 100000)
check("bazuj" in window.statusBar().currentMessage().lower(), "ruch do pozycji przed bazowaniem: komunikat")

# ---------------------------------------------------------------- bazowanie, jazda do pozycji, chwytak
window.home_button.click()
wait_ready(60)
check(robot.homed and window.homed_chip.text() == "Zbazowany", "bazowanie")
check("Krok 3" in window.guide.text() and "punkt poboru" in window.guide.text(), "podpowiedź „Krok 3”: punkt poboru")

window.manual.goto_x.setValue(120.0)
window.manual.goto_y.setValue(60.0)
window.manual.goto_button.click()
wait_ready()
check(near(120000, 60000), "„Jedź do pozycji” 120 / 60 mm")
window.twin.go_here.emit(150000, 80000)
wait_ready()
check(near(150000, 80000), "„Jedź tutaj” z rysunku")

window.manual.close_button.click()
pump(0.4)
check(robot.last.grip == "CLOSED" and window.manual.grip_label.text() == "Zamknięty", "chwytak: zamknij")
window.manual.open_button.click()
pump(0.4)
check(robot.last.grip == "OPEN", "chwytak: otwórz")

# ---------------------------------------------------------------- ustawianie punktów
points = window.points
window.tabs.setCurrentIndex(1)


def teach(card, x_um, y_um):
    window._move_to(x_um, y_um)
    wait_ready()
    card.teach_button.click()


teach(points.pick, 50000, 250000)
check(window.recipe.pick_taught and abs(window.recipe.pick_x_um - 50000) <= 250, "„Ustaw tutaj”: punkt poboru")
check(window.unsaved and window.save_button.isEnabled(), "po zmianie: „Zapisz w robocie” aktywne")
check("Odkładanie 1" in window.guide.text(), "podpowiedź: teraz punkt „Odkładanie 1”")

window._move_to(50000, 150000)
wait_ready()
points.safe_teach.click()
check(abs(window.recipe.safe_y_um - 150000) <= 100, "„Ustaw tutaj”: wysokość przejazdu")

teach(points.places[0], 200000, 280000)
points.places[0].nx.setValue(3)
points.places[0].ny.setValue(2)
teach(points.places[1], 450000, 280000)
points.places[1].nx.setValue(3)
points.places[1].dx.setValue(-30.0)
check(window.recipe.places[0].capacity == 6 and window.recipe.places[1].capacity == 3, "siatki: 3x2 i 3x1")
check(len(window.twin.slots) == 9, "rysunek pokazuje 9 pól odkładania")
check("kompletne" in window.guide.text(), "podpowiedź: punkty kompletne")

points.places[0].ny.setValue(8)
check("ponad wysokość przejazdu" in window.guide.text() and not window.work.start_button.isEnabled(),
      "za wysoki stos: podpowiedź i Start wyłączony")
points.places[0].ny.setValue(2)

points.places[0].part.setCurrentIndex(1)
check(window.recipe.rules == {"WOOD": 1, "METAL": 2} and points.places[1].part.currentIndex() == 0,
      "zmiana rodzaju w miejscu 1 przestawia miejsce 2")
points.places[0].part.setCurrentIndex(0)
check(window.recipe.rules == {"METAL": 1, "WOOD": 2}, "rodzaje z powrotem: metal -> 1, drewno -> 2")
shot("punkty")

window.save_button.click()
check(wait(lambda: not window.unsaved and window.recipe.missing == "" and window.recipe.places[0].ny == 2, 5),
      "zapis w robocie i odczyt zwrotny: komplet")
check("Wszystko gotowe" in window.guide.text() and window.work.start_button.isEnabled(), "podpowiedź: gotowe, Start aktywny")

points.pick.x.setValue(77.0)
window.revert_button.click()
check(wait(lambda: abs(points.pick.x.value() - 50.0) < 0.3 and not window.unsaved, 5), "„Cofnij zmiany” przywraca punkt z robota")

points.places[0].go_button.click()
wait_ready(90)
check(near(200000, 280000), "„Jedź” do miejsca odkładania (droga: w górę, bokiem, w dół)")
ys = window.twin.trail_y
check(min(ys[-200:]) <= 151.0, "dojazd do punktu prowadził przez wysokość przejazdu")

# ---------------------------------------------------------------- praca automatyczna
work = window.work
window.tabs.setCurrentIndex(0)
work.start_button.click()
check(wait(lambda: robot.sorting, 5), "Start: sortowanie ruszyło")
check(window.state_chip.text() == "Sortowanie", "stan: Sortowanie")
check(not window.manual.jog_buttons[0].isEnabled() and not points.pick.x.isEnabled()
      and not window.save_button.isEnabled(), "podczas sortowania ruch ręczny i punkty są zablokowane")
check(work.pause_button.isEnabled() and not work.start_button.isEnabled(), "aktywna pauza, nieaktywny Start")
window._jog("X", 1)
check("sortowanie" in window.statusBar().currentMessage().lower(), "ruch ręczny w trakcie sortowania: komunikat")

check(wait(lambda: robot.sort.placed >= 2, 240), f"odłożono {robot.sort.placed} klocki")
taken = sum(1 for (_, _, rect, _) in window.twin.slots if rect.brush().style() != Qt.BrushStyle.NoBrush)
check(taken == sum(robot.sort.fills[:2]) == robot.sort.placed, "rysunek i liczniki zgadzają się z liczbą odłożonych")
shot("sortowanie")

if wait(lambda: robot.sort.phase == "FULL", 400):
    check("pełne" in window.statusBar().currentMessage().lower(), "pełne miejsce: komunikat")
    shot("pelne")
    full = 0 if robot.sort.fills[0] >= window.recipe.places[0].capacity else 1
    work.place_rows[full][2].click()
    check(wait(lambda: robot.sort.phase != "FULL", 5), "„Opróżniono” wznawia pracę")
else:
    check(False, "żadne miejsce odkładania nie zapełniło się w czasie testu")

work.pause_button.click()
check(wait(lambda: not robot.sorting, 120), "„Pauza po cyklu” zatrzymuje po odłożeniu klocka")
pump(0.5)
check(robot.last.grip == "OPEN" and window.manual.jog_buttons[0].isEnabled(), "po pauzie chwytak pusty, ruch ręczny wraca")

# ---------------------------------------------------------------- zatrzymanie awaryjne i utrata łączności
work.start_button.click()
wait(lambda: robot.sorting, 5)
window.estop_button.click()
check(wait(lambda: robot.in_alarm and not robot.sorting, 5) and window.alarm_banner.isVisible(),
      "zatrzymanie awaryjne: alarm na pasku")
shot("alarm")
window.alarm_reset_button.click()
check(wait(lambda: not robot.in_alarm, 5) and not window.alarm_banner.isVisible(), "„Kasuj alarm”")

simulator.send_signal(19)       # SIGSTOP: robot milknie, jakby zawiesił się albo wypadł kabel
pump(1.2)
check(not robot.live and window.state_chip.text() == "Brak danych z robota"
      and not window.home_button.isEnabled(), "brak telemetrii blokuje przyciski")
simulator.send_signal(18)       # SIGCONT
pump(1.0)
check(robot.live and window.home_button.isEnabled(), "powrót telemetrii")

window.connect_button.click()
pump(0.3)
check(window.connect_button.text() == "Połącz" and not window.stop_button.isEnabled(), "rozłączenie")
window.close()
simulator.terminate()
print(f"\nZrzuty ekranu: {SHOTS}\nBłędów: {failures}")
sys.exit(1 if failures else 0)
