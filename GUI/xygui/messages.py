"""Komunikaty dla operatora: kody z protokołu -> zrozumiały tekst."""

ERRORS = {
    "BUSY": "Robot wykonuje inną komendę. Poczekaj na jej koniec albo zatrzymaj.",
    "ALARM": "Robot jest w alarmie. Usuń przyczynę i skasuj alarm.",
    "NOT_HOMED": "Pozycja nieznana. Najpierw bazuj osie.",
    "RANGE": "Cel leży poza zakresem ruchu.",
    "LIMIT": "Krańcówka w kierunku ruchu jest wciśnięta. Odjedź w drugą stronę.",
    "ARGS": "Sterownik nie zrozumiał argumentów komendy.",
    "UNKNOWN": "Sterownik nie zna tej komendy (inna wersja firmware?).",
    "RECIPE": "Punkty są niekompletne",
    "FLASH": "Zapis do pamięci flash sterownika się nie udał.",
    "EMPTY": "W pamięci sterownika nie ma zapisanych punktów.",
    "NOT_SERVICE": "Komenda testowa działa tylko w trybie serwisowym (narzędzie xytest).",
    "FULL": "Zaplanowano już 4 zdarzenia LOSE dla tej osi (wykonają się przy następnym ruchu).",
}

# czego brakuje w recepturze (odpowiedź RECIPE / ERR RECIPE)
MISSING = {
    "PICK": "punkt poboru nie jest ustawiony",
    "SAFE": "wysokość przejazdu musi być nad punktem poboru",
    "SPEED": "prędkość poza zakresem 1–100 %",
    "RULE_METAL": "klocki metalowe nie mają miejsca odkładania",
    "RULE_WOOD": "klocki drewniane nie mają miejsca odkładania",
}

PHASES = {
    "OFF": "Zatrzymane",
    "START": "Dojazd nad punkt poboru",
    "WAIT": "Czeka na klocek",
    "FULL": "Miejsce odkładania pełne – opróżnij je",
    "TO_PICK": "Jedzie po klocek",
    "GRIP": "Chwytanie",
    "LIFT": "Podnoszenie",
    "CHECK": "Sprawdzanie chwytu",
    "RETRY": "Ponowny chwyt",
    "TO_PLACE": "Przenoszenie",
    "RELEASE": "Odkładanie",
    "RETRACT": "Powrót",
}

# Rodzaje klocków. Nowy rodzaj (np. kolor) dopisuje się tutaj i w robot.PART_TYPES.
PARTS = {"METAL": "metal", "WOOD": "drewno", "NONE": "—"}
GRIP_STATES = {"OPEN": "otwarty", "CLOSED": "zamknięty", "MANUAL": "ręcznie", "OFF": "wyłączony"}


def missing_text(code: str) -> str:
    if code.startswith("BIN") and code[3:].isdigit():
        return (f"„Odkładanie {code[3:]}”: punkt nieustawiony albo stos wychodzi poza zakres ruchu "
                f"lub ponad wysokość przejazdu")
    return MISSING.get(code, code)

STATES = {
    "IDLE": "Gotowy",
    "MOVING": "W ruchu",
    "VERIFY": "Sprawdzanie pozycji",
    "HOMING": "Bazowanie",
    "CALIBRATING": "Kalibracja",
    "ALARM": "Alarm",
    "SERVICE": "Tryb serwisowy",
    "?": "Brak danych",
}


def alarm_text(code: str) -> str:
    axis = code.rsplit("_", 1)[-1] if "_" in code else ""
    if code == "ESTOP":
        return "Zatrzymanie awaryjne."
    if code.startswith("LIMIT_"):
        _, ax, side = code.split("_")
        return f"Najechano krańcówkę {ax} {side} poza bazowaniem."
    if code.startswith("POSITION_"):
        return f"Enkoder osi {axis} nie potwierdził pozycji po korektach (zgubione kroki lub blokada)."
    if code.startswith("FOLLOW_"):
        return (f"Oś {axis} nie nadąża za zadaną pozycją – sprawdź enkoder (kierunek, podłączenie) "
                f"i nastawy regulatora (komendy CTRL, GAINS).")
    if code.startswith("HOMING_FAILED_"):
        return f"Nie znaleziono krańcówki MIN osi {axis} podczas bazowania."
    if code.startswith("SWITCH_STUCK_"):
        return f"Krańcówka MIN osi {axis} nie puszcza po odjeździe."
    if code.startswith("CAL_FAILED_"):
        return f"Nie znaleziono krańcówki MAX osi {axis} podczas kalibracji."
    if code == "STOPPED":
        return "Przerwano komendą STOP."
    if code == "GRIP_FAILED":
        return "Chwytak dwa razy nie zabrał klocka z rampy. Sprawdź chwytak i punkt poboru."
    if code == "SORT_MOVE":
        return "Sortowanie nie mogło wykonać ruchu (punkt poza zakresem albo wciśnięta krańcówka)."
    return code


def error_text(code: str) -> str:
    head, _, detail = code.partition(" ")
    text = ERRORS.get(head, code)
    if head == "RECIPE" and detail:
        text += ": " + missing_text(detail) + "."
    return text
