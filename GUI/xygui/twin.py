"""Rysunek przestrzeni roboczej („cyfrowy bliźniak”): widok z przodu, skala 1:1.

X rośnie w prawo. Zero osi Y jest na górze (tam robot się bazuje), Y rośnie w dół,
czyli tak, jak naprawdę porusza się chwytak.

Na rysunku: rama i strefy poza zakresem, chwytak ze śladem ruchu, krańcówki,
punkt poboru, wysokość przejazdu i miejsca odkładania z zajętymi polami.
"""
import pyqtgraph as pg
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPen
from PyQt6.QtWidgets import QGraphicsRectItem, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

from . import theme
from .messages import PARTS
from .robot import DEFAULT_AXES, PLACE_COUNT

TRAIL_POINTS = 600      # ile punktów śladu pamiętamy
BLOCK_MM = 20.0         # rozmiar rysowanego klocka, gdy odstęp w siatce jest zerowy


def _pen(color, width=1.0, style=Qt.PenStyle.SolidLine):
    pen = QPen(QColor(color), width)
    pen.setCosmetic(True)           # grubość w pikselach, niezależnie od skali
    pen.setStyle(style)
    return pen


class TwinView(QWidget):
    go_here = pyqtSignal(int, int)      # „Jedź tutaj” z menu pod prawym przyciskiem [um]
    jog_key = pyqtSignal(str, int)      # strzałka na klawiaturze: oś, kierunek (+1 / -1)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.axes = dict(DEFAULT_AXES)
        self.homed = False
        self.recipe = None
        self.fills = []
        self.trail_x, self.trail_y = [], []
        self.frame_items = []           # rama, krańcówki (rysowane od nowa po INFO)
        self.recipe_items = []          # punkty (rysowane od nowa po każdej zmianie)
        self.slots = []                 # (nr miejsca od 0, nr pola, prostokąt, kolor)
        self.limit_marks = {}
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        pg.setConfigOptions(antialias=True)
        self.plot = pg.PlotWidget(background=theme.CARD)
        self.plot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plot.hideButtons()
        self.view = self.plot.getViewBox()
        self.view.invertY(True)
        self.view.setAspectLocked(True)
        self.view.setMouseEnabled(False, False)
        self.view.setMenuEnabled(False)
        plot_item = self.plot.getPlotItem()
        plot_item.showGrid(x=True, y=True, alpha=0.12)
        plot_item.setLabel("bottom", "X [mm]", color=theme.MUTED)
        plot_item.setLabel("left", "Y [mm]", color=theme.MUTED)
        for side in ("left", "bottom"):
            plot_item.getAxis(side).setPen(_pen(theme.LINE))
            plot_item.getAxis(side).setTextPen(_pen(theme.MUTED))

        # elementy ruchome (im większe Z, tym bliżej wierzchu)
        self.trail = pg.PlotDataItem(pen=_pen(QColor(45, 108, 181, 110), 1.5))
        self.column = pg.PlotDataItem(pen=_pen("#8C969F", 5))          # pionowa oś Y robota
        self.ramp_block = pg.ScatterPlotItem(symbol="s", size=18, pen=_pen(theme.INK, 1))
        self.target = pg.ScatterPlotItem(symbol="+", size=22, pen=_pen(theme.ACCENT, 2.5))
        self.gripper = pg.ScatterPlotItem(symbol="s", size=18, pen=_pen(theme.INK, 2), brush=pg.mkBrush("white"))
        for z, item in enumerate((self.trail, self.column, self.ramp_block, self.target, self.gripper), start=5):
            item.setZValue(z)
            self.plot.addItem(item)

        self.cursor_label = QLabel("")
        self.cursor_label.setObjectName("hint")
        hint = QLabel("Prawy przycisk myszy: „Jedź tutaj”.   Strzałki na klawiaturze: ruch ręczny (najpierw kliknij rysunek).")
        hint.setObjectName("hint")
        footer = QHBoxLayout()
        footer.setContentsMargins(6, 0, 6, 0)
        footer.addWidget(hint)
        footer.addStretch()
        footer.addWidget(self.cursor_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.plot, 1)
        layout.addLayout(footer)

        self.plot.scene().sigMouseMoved.connect(self._on_mouse_move)
        self.plot.scene().sigMouseClicked.connect(self._on_click)
        self._draw_frame()

    # ---------------- rama (stała część rysunku) ----------------

    def set_axes(self, axes):
        self.axes = dict(axes)
        self._draw_frame()
        self.set_recipe(self.recipe)

    def _draw_frame(self):
        for item in self.frame_items:
            self.plot.removeItem(item)
        self.frame_items.clear()

        ax, ay = self.axes["X"], self.axes["Y"]
        length_x, length_y = ax.length_um / 1000, ay.length_um / 1000
        x0, x1 = ax.soft_min_um / 1000, ax.soft_max_um / 1000
        y0, y1 = ay.soft_min_um / 1000, ay.soft_max_um / 1000

        # żółte kreskowanie: pas między krańcówką a granicą dozwolonego ruchu
        hatch = QBrush(QColor(theme.WARNING), Qt.BrushStyle.BDiagPattern)
        for rect in (QRectF(0, 0, x0, length_y), QRectF(x1, 0, length_x - x1, length_y),
                     QRectF(x0, 0, x1 - x0, y0), QRectF(x0, y1, x1 - x0, length_y - y1)):
            strip = QGraphicsRectItem(rect)
            strip.setBrush(hatch)
            strip.setPen(QPen(Qt.PenStyle.NoPen))
            self._add_frame_item(strip)

        frame = QGraphicsRectItem(QRectF(0, 0, length_x, length_y))
        frame.setPen(_pen(theme.INK, 1.5))
        self._add_frame_item(frame)
        self._add_frame_item(pg.PlotDataItem([0, length_x], [0, 0], pen=_pen("#8C969F", 7)))   # prowadnica X

        # krańcówki: kwadraciki na krawędziach, czerwone po wciśnięciu
        self.limit_marks = {}
        places = {"X_MIN": (0, length_y / 2, (1.2, 0.5)), "X_MAX": (length_x, length_y / 2, (-0.2, 0.5)),
                  "Y_MIN": (length_x / 2, 0, (0.5, 1.4)), "Y_MAX": (length_x / 2, length_y, (0.5, -0.4))}
        for name, (x, y, anchor) in places.items():
            mark = pg.ScatterPlotItem([x], [y], symbol="s", size=11, pen=_pen(theme.INK, 1),
                                      brush=pg.mkBrush(theme.CARD))
            mark.setZValue(4)
            self.limit_marks[name] = mark
            self._add_frame_item(mark)
            label = pg.TextItem(name.replace("_", " "), color=theme.MUTED, anchor=anchor)
            label.setPos(x, y)
            self._add_frame_item(label)

        margin = 45     # mm wolnego miejsca dookoła ramy (na opisy krańcówek)
        self.view.setRange(QRectF(-margin, -margin, length_x + 2 * margin, length_y + 2 * margin), padding=0)

    def _add_frame_item(self, item):
        self.plot.addItem(item)
        self.frame_items.append(item)

    # ---------------- robot ----------------

    def show_status(self, status):
        x, y = status.x_um / 1000, status.y_um / 1000
        self.homed = status.homed
        self.gripper.setData([x], [y])
        self.gripper.setBrush(pg.mkBrush(theme.INK if status.grip == "CLOSED" else "white"))
        self.column.setData([x, x], [0, y])
        for name, mark in self.limit_marks.items():
            mark.setBrush(pg.mkBrush(theme.ALARM if status.limit(name) else theme.CARD))

        if status.state != "IDLE":
            self._extend_trail(x, y)

        # klocek czekający na rampie (kolor według czujnika metalu)
        if self.recipe is not None and self.recipe.pick_taught and status.present:
            color = theme.PART_COLORS["METAL" if status.metal else "WOOD"]
            self.ramp_block.setData([self.recipe.pick_x_um / 1000], [self.recipe.pick_y_um / 1000],
                                    brush=pg.mkBrush(color))
        else:
            self.ramp_block.setData([], [])

    def _extend_trail(self, x, y):
        if self.trail_x and abs(self.trail_x[-1] - x) < 0.05 and abs(self.trail_y[-1] - y) < 0.05:
            return
        self.trail_x.append(x)
        self.trail_y.append(y)
        del self.trail_x[:-TRAIL_POINTS]
        del self.trail_y[:-TRAIL_POINTS]
        self.trail.setData(self.trail_x, self.trail_y)

    def clear_trail(self):
        self.trail_x.clear()
        self.trail_y.clear()
        self.trail.setData([], [])

    def set_target(self, x_um=None, y_um=None):
        """Krzyżyk w miejscu, do którego robot jedzie. Bez argumentów: schowaj."""
        if x_um is None:
            self.target.setData([], [])
        else:
            self.target.setData([x_um / 1000], [y_um / 1000])

    # ---------------- punkty ----------------

    def set_recipe(self, recipe):
        for item in self.recipe_items:
            self.plot.removeItem(item)
        self.recipe_items.clear()
        self.slots.clear()
        self.recipe = recipe
        if recipe is None:
            return

        length_x = self.axes["X"].length_um / 1000
        safe_y = recipe.safe_y_um / 1000
        self._add_recipe_item(pg.PlotDataItem([0, length_x], [safe_y, safe_y],
                                              pen=_pen(theme.ACCENT, 1.2, Qt.PenStyle.DashLine)), z=3)
        self._add_label("wysokość przejazdu", length_x * 0.02, safe_y, theme.ACCENT, anchor=(0.0, 1.0))

        if recipe.pick_taught:
            x, y = recipe.pick_x_um / 1000, recipe.pick_y_um / 1000
            mark = pg.ScatterPlotItem([x], [y], symbol="t1", size=16, pen=_pen(theme.INK, 1.5),
                                      brush=pg.mkBrush(theme.WARNING))
            self._add_recipe_item(mark, z=4)
            self._add_label("Pobór", x, y, theme.INK, anchor=(0.5, 1.7))

        for index, place in enumerate(recipe.places[:PLACE_COUNT]):
            if not place.taught:
                continue
            part = next((p for p, number in recipe.rules.items() if number == index + 1), None)
            color = theme.PART_COLORS.get(part, theme.MUTED)
            width = abs(place.dx_um) / 1000 * 0.85 or BLOCK_MM
            height = abs(place.dy_um) / 1000 * 0.85 or BLOCK_MM
            for n in range(place.capacity):
                x, y = place.slot(n)
                rect = QGraphicsRectItem(QRectF(x / 1000 - width / 2, y / 1000 - height / 2, width, height))
                self._add_recipe_item(rect, z=2)
                self.slots.append((index, n, rect, color))
            text = f"Odkładanie {index + 1}" + (f"<br>{PARTS[part]}" if part else "")
            middle_x = (place.x_um + (place.nx - 1) * place.dx_um / 2) / 1000
            self._add_label(text, middle_x, place.top_y_um() / 1000 - height / 2, theme.INK, anchor=(0.5, 1.1))
        self._paint_slots()

    def set_fills(self, fills):
        """Ile klocków leży w każdym miejscu odkładania."""
        if list(fills) != self.fills:
            self.fills = list(fills)
            self._paint_slots()

    def _paint_slots(self):
        for index, n, rect, color in self.slots:
            taken = index < len(self.fills) and n < self.fills[index]
            rect.setPen(_pen(color, 1.2, Qt.PenStyle.SolidLine if taken else Qt.PenStyle.DotLine))
            rect.setBrush(QBrush(QColor(color)) if taken else QBrush(Qt.BrushStyle.NoBrush))

    def _add_recipe_item(self, item, z):
        item.setZValue(z)
        self.plot.addItem(item)
        self.recipe_items.append(item)

    def _add_label(self, text, x, y, color, anchor):
        label = pg.TextItem(html=f'<center style="color:{color}">{text}</center>', anchor=anchor)
        label.setPos(x, y)
        self._add_recipe_item(label, z=4)

    # ---------------- mysz i klawiatura ----------------

    def _mouse_to_um(self, scene_pos):
        point = self.view.mapSceneToView(scene_pos)
        return round(point.x() * 1000), round(point.y() * 1000)

    def _in_range(self, x_um, y_um):
        ax, ay = self.axes["X"], self.axes["Y"]
        return ax.soft_min_um <= x_um <= ax.soft_max_um and ay.soft_min_um <= y_um <= ay.soft_max_um

    def _on_mouse_move(self, scene_pos):
        if not self.view.sceneBoundingRect().contains(scene_pos):
            self.cursor_label.setText("")
            return
        x, y = self._mouse_to_um(scene_pos)
        text = f"Kursor:  X {x / 1000:.1f}   Y {y / 1000:.1f} mm"
        if not self._in_range(x, y):
            text += "   (poza zakresem)"
        self.cursor_label.setText(text)

    def _on_click(self, event):
        self.setFocus()                 # od teraz strzałki na klawiaturze ruszają robotem
        if event.button() != Qt.MouseButton.RightButton:
            return
        if not self.view.sceneBoundingRect().contains(event.scenePos()):
            return
        x, y = self._mouse_to_um(event.scenePos())
        menu = QMenu(self)
        go = menu.addAction(f"Jedź tutaj  (X {x / 1000:.1f}, Y {y / 1000:.1f} mm)")
        if not self.homed:
            go.setText("Jedź tutaj – najpierw zbazuj osie")
        go.setEnabled(self.homed and self._in_range(x, y))
        if menu.exec(event.screenPos().toPoint()) is go:
            self.go_here.emit(x, y)

    def keyPressEvent(self, event):
        arrows = {Qt.Key.Key_Left: ("X", -1), Qt.Key.Key_Right: ("X", 1),
                  Qt.Key.Key_Up: ("Y", -1), Qt.Key.Key_Down: ("Y", 1)}     # w górę ekranu = Y maleje
        if event.key() in arrows and not event.isAutoRepeat():
            self.jog_key.emit(*arrows[event.key()])
            event.accept()
        else:
            super().keyPressEvent(event)
