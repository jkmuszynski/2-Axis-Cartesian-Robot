"""Pinout robota - przepisany z Software/XY_AXIS/XY_AXIS.ioc (Nucleo-F303RE).

Tylko do podpowiedzi w komunikatach. Tryb serwisowy działa na tym samym firmware,
więc piny są zawsze te same co w pracy robota.
"""

AXIS = {
    "X": {"STEP": "PB3 (D3)", "DIR": "PB5 (D4)", "ENC": "PA0/PA1 (A0/A1, TIM2)",
          "MIN": "PC12", "MAX": "PC10"},
    "Y": {"STEP": "PB4 (D5)", "DIR": "PB6 (D10)", "ENC": "PA6/PA4 (D12/A2, TIM3)",
          "MIN": "PC9", "MAX": "PC11"},
}

INPUTS = {
    "X_MIN": "PC12", "X_MAX": "PC10", "Y_MIN": "PC9", "Y_MAX": "PC11",
    "ESTOP": "PC13 (niebieski przycisk B1 na Nucleo)",
}

# bity w polu krańcówek telemetrii ST
LIMIT_BITS = {"X_MIN": 0, "X_MAX": 1, "Y_MIN": 2, "Y_MAX": 3, "ESTOP": 4}
LIMIT_NAMES = ["X_MIN", "X_MAX", "Y_MIN", "Y_MAX", "ESTOP"]
