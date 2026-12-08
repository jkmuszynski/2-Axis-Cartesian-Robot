"""Uruchomienie panelu operatora:  py -m xygui   (w katalogu GUI)"""
import sys

from PyQt6.QtWidgets import QApplication

from . import theme
from .main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.QSS)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
