"""Jedna tabela projektu: części, połączenia, piny. Z niej powstaje i schemat, i PCB."""

# --- Nucleo: pin MCU -> numer padu na morpho (z NUCLEO-F303RE.kicad_sym użytkownika) ---
MORPHO = {
    "PA0": "CN7_28", "PA1": "CN7_30", "PA4": "CN7_32",
    "PC10": "CN7_1", "PC11": "CN7_2", "PC12": "CN7_3",
    "PA6": "CN10_13", "PA8": "CN10_23", "PA9": "CN10_21",
    "PB3": "CN10_31", "PB4": "CN10_27", "PB5": "CN10_29", "PB6": "CN10_17",
    "PB8": "CN10_3", "PB9": "CN10_5", "PB13": "CN10_30", "PB14": "CN10_28", "PB15": "CN10_26",
    "PC7": "CN10_19", "PC8": "CN10_2", "PC9": "CN10_1",
    "PA10": "CN10_33", "PA11": "CN10_14", "PA12": "CN10_12", "PC6": "CN10_4", "PB12": "CN10_16",
    "+3V3": "CN7_16", "GND_A": "CN7_8", "GND_B": "CN10_9",
}

# net MCU -> pin MCU
MCU_NETS = {
    "X_ENC_A": "PA0", "X_ENC_B": "PA1", "Y_ENC_A": "PA6", "Y_ENC_B": "PA4",
    "X_STEP": "PB3", "X_DIR": "PB5", "Y_STEP": "PB4", "Y_DIR": "PB6",
    "X_MIN": "PC12", "X_MAX": "PC10", "Y_MIN": "PC9", "Y_MAX": "PC11",
    "ENC3_A": "PA11", "ENC3_B": "PA12",                      # TIM4 (encoder) - już w .ioc
    "SERVO1": "PC6", "SERVO2": "PC7",                        # TIM8 CH1/CH2 (AF4)
    "SENS_PRESENT": "PB13", "SENS_METAL": "PB14", "SENS_AUX": "PB15",
    "I2C2_SCL": "PA9", "I2C2_SDA": "PA10",                   # I2C2 - już w .ioc
    "TCS_INT": "PC8", "TCS_LED": "PB12",
    "IO1": "PA8", "IO2": "PB8", "IO3": "PB9",                # zapas: TIM1_CH1, TIM16_CH1, TIM17_CH1
}

# --- złącza: ref, tytuł, strona, [(nazwa pinu na silk, net)] ---
CONNECTORS = [
    # lewa strona: oś X
    ("J1", "ENC X",   "L", [("A", "X_ENC_A"), ("B", "X_ENC_B"), ("GND", "GND")]),
    ("J2", "DRV X",   "L", [("PUL-", "X_STEP"), ("DIR-", "X_DIR"), ("GND", "GND")]),
    ("J3", "X MIN",   "L", [("SIG", "X_MIN_IN"), ("GND", "GND")]),
    ("J4", "X MAX",   "L", [("SIG", "X_MAX_IN"), ("GND", "GND")]),
    # dół: oś Y
    ("J5", "ENC Y",   "B", [("A", "Y_ENC_A"), ("B", "Y_ENC_B"), ("GND", "GND")]),
    ("J6", "DRV Y",   "B", [("PUL-", "Y_STEP"), ("DIR-", "Y_DIR"), ("GND", "GND")]),
    ("J7", "Y MIN",   "B", [("SIG", "Y_MIN_IN"), ("GND", "GND")]),
    ("J8", "Y MAX",   "B", [("SIG", "Y_MAX_IN"), ("GND", "GND")]),
    # prawa strona: chwytak, czujniki, kolor
    ("J9",  "SERVO 1",  "R", [("PWM", "SERVO1_OUT"), ("GND", "GND")]),
    ("J10", "SERVO 2",  "R", [("PWM", "SERVO2_OUT"), ("GND", "GND")]),
    ("J11", "PRESENT",  "R", [("IN", "SENS_PRESENT_IN"), ("GND", "GND")]),
    ("J12", "METAL",    "R", [("IN", "SENS_METAL_IN"), ("GND", "GND")]),
    ("J13", "AUX",      "R", [("IN", "SENS_AUX_IN"), ("GND", "GND")]),
    ("J14", "TCS34725", "R", [("3V3", "+3V3"), ("GND", "GND"), ("SCL", "I2C2_SCL"),
                              ("SDA", "I2C2_SDA"), ("INT", "TCS_INT"), ("LED", "TCS_LED")]),
    # dół, dalej: trzeci enkoder i zapasowe I/O
    ("J15", "ENC 3",    "B", [("A", "ENC3_A"), ("B", "ENC3_B"), ("GND", "GND")]),
    ("J16", "IO",       "B", [("IO1", "IO1_OUT"), ("IO2", "IO2_OUT"), ("IO3", "IO3_OUT"), ("GND", "GND")]),
]

# --- pasywy: ref, wartość, rodzaj (R/C/C8), net1, net2, opis ---
PASSIVES = [
    # enkodery: pull-up 1k do 3V3 (NPN open collector)
    ("R1", "1k", "R", "X_ENC_A", "+3V3", "pull-up enkodera X A"),
    ("R2", "1k", "R", "X_ENC_B", "+3V3", "pull-up enkodera X B"),
    ("R3", "1k", "R", "Y_ENC_A", "+3V3", "pull-up enkodera Y A"),
    ("R4", "1k", "R", "Y_ENC_B", "+3V3", "pull-up enkodera Y B"),
    # krańcówki: filtr RC 1,5k + 1uF jak w schemacie stanowiska
    ("R5", "1.5k", "R", "X_MIN_IN", "X_MIN", "filtr krańcówki"),
    ("R6", "1.5k", "R", "X_MAX_IN", "X_MAX", "filtr krańcówki"),
    ("R7", "1.5k", "R", "Y_MIN_IN", "Y_MIN", "filtr krańcówki"),
    ("R8", "1.5k", "R", "Y_MAX_IN", "Y_MAX", "filtr krańcówki"),
    ("C1", "1u", "C", "X_MIN", "GND", "filtr krańcówki"),
    ("C2", "1u", "C", "X_MAX", "GND", "filtr krańcówki"),
    ("C3", "1u", "C", "Y_MIN", "GND", "filtr krańcówki"),
    ("C4", "1u", "C", "Y_MAX", "GND", "filtr krańcówki"),
    # serwa: rezystor szeregowy
    ("R9", "220", "R", "SERVO1", "SERVO1_OUT", "ochrona wyjścia PWM"),
    ("R10", "220", "R", "SERVO2", "SERVO2_OUT", "ochrona wyjścia PWM"),
    # wejścia od styków przekaźników: pull-up, szeregowy, filtr
    ("R11", "2.2k", "R", "SENS_PRESENT_IN", "+3V3", "pull-up styku"),
    ("R12", "2.2k", "R", "SENS_METAL_IN", "+3V3", "pull-up styku"),
    ("R13", "2.2k", "R", "SENS_AUX_IN", "+3V3", "pull-up styku"),
    ("R14", "1k", "R", "SENS_PRESENT_IN", "SENS_PRESENT", "szeregowy"),
    ("R15", "1k", "R", "SENS_METAL_IN", "SENS_METAL", "szeregowy"),
    ("R16", "1k", "R", "SENS_AUX_IN", "SENS_AUX", "szeregowy"),
    ("C5", "100n", "C", "SENS_PRESENT", "GND", "filtr"),
    ("C6", "100n", "C", "SENS_METAL", "GND", "filtr"),
    ("C7", "100n", "C", "SENS_AUX", "GND", "filtr"),
    # I2C: pull-upy tylko jako opcja (moduł TCS34725 zwykle ma własne)
    ("R17", "4.7k", "R", "I2C2_SCL", "+3V3", "pull-up I2C (DNP)"),
    ("R18", "4.7k", "R", "I2C2_SDA", "+3V3", "pull-up I2C (DNP)"),
    # trzeci enkoder (TIM4): pull-upy jak X/Y
    ("R19", "1k", "R", "ENC3_A", "+3V3", "pull-up enkodera 3 A"),
    ("R20", "1k", "R", "ENC3_B", "+3V3", "pull-up enkodera 3 B"),
    # zapasowe I/O: rezystor szeregowy (0R, jeśli STEP/DIR do TB6600)
    ("R21", "220", "R", "IO1", "IO1_OUT", "ochrona zapasowego I/O"),
    ("R22", "220", "R", "IO2", "IO2_OUT", "ochrona zapasowego I/O"),
    ("R23", "220", "R", "IO3", "IO3_OUT", "ochrona zapasowego I/O"),
    # blokowanie 3V3
    ("C8", "10u", "C8", "+3V3", "GND", "blokowanie 3V3"),
    ("C9", "100n", "C", "+3V3", "GND", "blokowanie 3V3"),
]
DNP = {"R17", "R18"}

# przypisanie MCU: net -> [(pin MCU)]; wejście schematu to tabela MCU_NETS
