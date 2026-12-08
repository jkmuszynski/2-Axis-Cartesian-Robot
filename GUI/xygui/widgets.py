"""Małe pomocnicze funkcje do budowania okna (żeby się nie powtarzać w panelach)."""
from PyQt6.QtWidgets import QDoubleSpinBox, QFrame, QPushButton, QScrollArea, QSpinBox


def button(text, style=None, tip=None):
    """Przycisk. `style` to nazwa wyglądu z theme.py: primary, run, stop, estop, jog, toggle."""
    b = QPushButton(text)
    if style:
        b.setObjectName(style)
    if tip:
        b.setToolTip(tip)
    return b


def scrollable(widget):
    """Opakowuje panel tak, żeby na małym ekranie dało się go przewijać."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


def restyle(widget, style):
    """Zmienia wygląd istniejącego przycisku (np. zwykły -> primary)."""
    if widget.objectName() != style:
        widget.setObjectName(style)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def mm_spin(tip=None, low=0.0, high=1000.0, unit=True):
    """Pole na wartość w milimetrach. `unit=False`: bez dopisku „mm” (węższe pole)."""
    s = QDoubleSpinBox()
    s.setDecimals(2)
    s.setRange(low, high)
    s.setSingleStep(1.0)
    if unit:
        s.setSuffix(" mm")
    s.setKeyboardTracking(False)      # sygnał dopiero po Enterze / wyjściu z pola
    s.setMinimumWidth(100 if unit else 76)
    if tip:
        s.setToolTip(tip)
    return s


def int_spin(low, high, suffix="", step=1, tip=None):
    s = QSpinBox()
    s.setRange(low, high)
    s.setSingleStep(step)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    s.setMinimumWidth(58)
    if tip:
        s.setToolTip(tip)
    return s


def to_um(spin) -> int:
    """Wartość pola w mm -> mikrometry (liczba całkowita)."""
    return round(spin.value() * 1000)


def set_um(spin, um: int):
    spin.setValue(um / 1000)


def set_axis_range(spin, axis):
    """Ogranicza pole do zakresu ruchu osi (AxisInfo)."""
    spin.setRange(axis.soft_min_um / 1000, axis.soft_max_um / 1000)
