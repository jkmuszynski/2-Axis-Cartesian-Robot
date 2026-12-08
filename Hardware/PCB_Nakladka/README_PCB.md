# Nakładka na NUCLEO-F303RE (wersja 2) — tylko sygnały

Płytka 2-warstwowa 113 x 107 mm, wylewki GND na obu warstwach zszyte przelotkami.
Nucleo wpina się w dwa żeńskie gniazda 2x19 (CN7, CN10) i można je wyjąć. Pod Nucleo nie ma elementów, są tylko 3 opcjonalne otwory M3 na dystanse (H5-H7, pozycje z footprintu ST_NUCLEO-F303RE).
Złącza: stałe listwy śrubowe 5,08 mm, wejście przewodu od krawędzi płytki. SMD 0805.

## Przypisanie pinów
| Złącze | Pin listwy | Sieć | Pin STM | Morpho | Układ na płytce | Stan w .ioc |
|---|---|---|---|---|---|---|
| J1 ENC X | A / B / GND | X_ENC_A/B | PA0 / PA1 | CN7_28 / CN7_30 | pull-up 1k do 3V3 | TIM2 enkoder ✔ |
| J2 DRV X | PUL- / DIR- / GND | X_STEP / X_DIR | PB3 / PB5 | CN10_31 / CN10_29 | bezpośrednio | GPIO_Output ✔ |
| J3 X MIN | SIG / GND | X_MIN | PC12 | CN7_3 | RC 1,5k + 1µF | EXTI12 ✔ |
| J4 X MAX | SIG / GND | X_MAX | PC10 | CN7_1 | RC 1,5k + 1µF | EXTI10 ✔ |
| J5 ENC Y | A / B / GND | Y_ENC_A/B | PA6 / PA4 | CN10_13 / CN7_32 | pull-up 1k | TIM3 enkoder ✔ |
| J6 DRV Y | PUL- / DIR- / GND | Y_STEP / Y_DIR | PB4 / PB6 | CN10_27 / CN10_17 | bezpośrednio | GPIO_Output ✔ |
| J7 Y MIN | SIG / GND | Y_MIN | PC9 | CN10_1 | RC 1,5k + 1µF | EXTI9 ✔ |
| J8 Y MAX | SIG / GND | Y_MAX | PC11 | CN7_2 | RC 1,5k + 1µF | EXTI11 ✔ |
| J15 ENC 3 | A / B / GND | ENC3_A/B | PA11 / PA12 | CN10_14 / CN10_12 | pull-up 1k | TIM4 enkoder ✔ |
| J9 SERVO 1 | PWM / GND | SERVO1 | PC6 | CN10_4 | 220 Ω | do dodania: TIM8_CH1 |
| J10 SERVO 2 | PWM / GND | SERVO2 | PC7 | CN10_19 | 220 Ω | do dodania: TIM8_CH2 |
| J11 PRESENT | IN / GND | SENS_PRESENT | PB13 | CN10_30 | pull-up 2,2k, 1k, 100n | do dodania: GPIO_Input |
| J12 METAL | IN / GND | SENS_METAL | PB14 | CN10_28 | jw. | do dodania: GPIO_Input |
| J13 AUX | IN / GND | SENS_AUX | PB15 | CN10_26 | jw. | do dodania: GPIO_Input |
| J14 TCS34725 | 3V3 / GND / SCL / SDA / INT / LED | I2C2 + TCS | PA9 / PA10 / PC8 / PB12 | CN10_21 / CN10_33 / CN10_2 / CN10_16 | pull-upy I2C 4,7k nielutowane (R17/R18) | I2C2 ✔; PC8 GPIO_Input/EXTI8, PB12 GPIO_Output do dodania |
| J16 IO | IO1 / IO2 / IO3 / GND | zapas | PA8 / PB8 / PB9 | CN10_23 / CN10_3 / CN10_5 | 220 Ω (0 Ω, jeśli STEP/DIR do TB6600) | wolne; PWM: TIM1_CH1 / TIM16_CH1 / TIM17_CH1 |
| zasilanie | — | +3V3, GND | — | CN7_16; CN7_8, CN10_9 | C 10µ + 100n | — |

Nieużywane na płytce, bo zajęte na Nucleo: PA2/PA3 (USART2 do ST-LINK), PA5 (LD2), PC13 (B1), PA13/PA14 (SWD), PF0/PF1, PC14/PC15.

## Zmiany względem wersji 1
- TCS34725 przeniesiony na I2C2 (PA9/PA10), tak jak jest w aktualnym .ioc; wersja 1 miała SERVO2 na PA9 (konflikt).
- Serwa na TIM8 CH1/CH2 (PC6/PC7), jeden timer dla obu.
- Nowe J15 ENC 3 pod TIM4 (PA11/PA12, już w .ioc) i J16 z 3 zapasowymi I/O.
- Otwory dystansowe pod Nucleo; naprawiona dolna wylewka GND (w wersji 1 generator stawiał obie strefy na F.Cu).

## Uwagi
- Serwa: 50 Hz z TIM8, np. Prescaler 71, Period 19999 przy 72 MHz.
- IL5012 jest NC: logika odwrócona; zasięg dla aluminium ok. 0,6 mm. CX-493-P to czujnik fotoelektryczny z reflektorem.
- Enkodery NPN OC: pull-up 3,3 V; PA0/PA1/PA4/PA6 tylko 3,3 V.
- Wysokość dystansów pod Nucleo dobrać po wpięciu (zależy od gniazd).
