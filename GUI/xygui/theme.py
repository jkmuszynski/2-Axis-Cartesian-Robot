"""Kolory i wygląd okna.

Paleta wzięta z samej maszyny: jasne aluminium profili, grafit, niebieski dla
zwykłych akcji, zielony dla startu, żółty dla ostrzeżeń, czerwony tylko dla
zatrzymania awaryjnego i alarmu.
"""

BACKGROUND = "#E9ECEF"   # tło okna
CARD = "#FFFFFF"         # panele
INK = "#1F2A33"          # tekst
MUTED = "#66727D"        # opisy, podpowiedzi
LINE = "#C5CCD3"         # obramowania
ACCENT = "#2D6CB5"       # zwykłe akcje, cel ruchu
WARNING = "#E8B923"      # ostrzeżenia, strefy poza zakresem
ALARM = "#C8312B"        # zatrzymanie awaryjne, alarm
OK = "#2E7D4F"           # gotowy, start
STEEL = "#7D8791"        # klocek metalowy
WOOD = "#B98A57"         # klocek drewniany

PART_COLORS = {"METAL": STEEL, "WOOD": WOOD}

QSS = f"""
QMainWindow, QWidget#root {{ background: {BACKGROUND}; }}
QWidget {{ color: {INK}; font-size: 10pt; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 4px; }}

QGroupBox {{
    background: {CARD}; border: 1px solid {LINE}; border-radius: 8px;
    margin-top: 16px; padding: 12px 10px 10px 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 10px; padding: 0 4px;
    color: {MUTED}; font-weight: 600;
}}

QPushButton {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 6px;
    padding: 7px 12px; min-height: 18px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #DDE6F1; }}
QPushButton:disabled {{ color: #9AA4AD; background: #F1F3F5; border-color: #DADFE4; }}

QPushButton#primary {{ background: {ACCENT}; color: white; border-color: {ACCENT}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #245A99; }}
QPushButton#primary:disabled {{ background: #A9BFDA; border-color: #A9BFDA; color: #F2F6FA; }}

QPushButton#run {{ background: {OK}; color: white; border-color: {OK}; font-weight: 700;
                  font-size: 12pt; padding: 10px 14px; }}
QPushButton#run:hover {{ background: #25693F; }}
QPushButton#run:disabled {{ background: #B3CDBE; border-color: #B3CDBE; color: #F1F6F3; }}

QPushButton#stop {{ background: {INK}; color: white; border-color: {INK}; font-weight: 700; padding: 9px 20px; }}
QPushButton#stop:disabled {{ background: #9AA4AD; border-color: #9AA4AD; color: #EEF0F2; }}
QPushButton#estop {{ background: {ALARM}; color: white; border: 2px solid #8E1F1A; font-weight: 700;
                    padding: 8px 20px; }}
QPushButton#estop:hover {{ background: #B02822; }}
QPushButton#estop:disabled {{ background: #DDA9A6; border-color: #DDA9A6; }}

QPushButton#jog {{ font-size: 15pt; min-width: 54px; min-height: 36px; }}
QPushButton#toggle {{ padding: 6px 4px; }}
QPushButton#toggle:checked {{ background: {INK}; color: white; border-color: {INK}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: white; border: 1px solid {LINE}; border-radius: 5px; padding: 5px 6px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background: #F1F3F5; color: #9AA4AD;
}}

QTabWidget::pane {{ border: 1px solid {LINE}; background: {CARD}; border-radius: 8px; top: -1px; }}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QTabBar::tab {{
    background: transparent; border: none; border-bottom: 3px solid transparent;
    padding: 8px 18px; color: {MUTED}; font-weight: 600;
}}
QTabBar::tab:selected {{ color: {INK}; border-bottom-color: {ACCENT}; }}
QTabBar::tab:hover {{ color: {INK}; }}

QProgressBar {{ border: 1px solid {LINE}; border-radius: 5px; background: white; text-align: center;
               min-height: 22px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QProgressBar#full::chunk {{ background: {WARNING}; }}

QPlainTextEdit#log {{
    background: #FBFCFC; border: 1px solid {LINE}; border-radius: 5px;
    font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 9pt;
}}
QStatusBar {{ background: {CARD}; border-top: 1px solid {LINE}; color: {MUTED}; }}

QLabel#position {{ font-size: 22pt; font-weight: 600; }}
QLabel#axisName {{ font-size: 14pt; color: {MUTED}; font-weight: 600; }}
QLabel#hint {{ color: {MUTED}; }}
QLabel#chip {{ border-radius: 12px; padding: 5px 14px; font-weight: 600; }}
QLabel#guide {{ background: {CARD}; border: 1px solid {LINE}; border-left: 5px solid {ACCENT};
               border-radius: 6px; padding: 8px 12px; font-size: 11pt; }}
QLabel#phase {{ font-size: 16pt; font-weight: 600; }}
QLabel#lamp {{ border-radius: 5px; padding: 5px 10px; font-weight: 600; border: 1px solid {LINE}; }}
QFrame#alarmBanner {{ background: {ALARM}; border-radius: 6px; }}
QFrame#alarmBanner QLabel {{ color: white; font-weight: 600; font-size: 11pt; }}
"""
