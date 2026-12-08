/*
 * motion.h - generator impulsów STEP z trapezowym profilem prędkości.
 *
 * motion_tick() woła przerwanie TIM6 (10 kHz). Każda oś ma akumulator fazy
 * (DDA): prędkość w krokach/tick w formacie Q24 jest dodawana co tick,
 * przepełnienie = jeden krok. Przyspieszenie jest stałe (prawdziwy trapez),
 * a hamowanie zaczyna się dokładnie tyle kroków przed celem, ile zajęło
 * rozpędzanie.
 *
 * Pozycja w tym module to KROKI SILNIKA. Przeliczenia na um robi robot.c.
 */
#ifndef MOTION_H
#define MOTION_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

void    motion_init(void);

/* Wywoływać wyłącznie z przerwania timera ruchu. */
void    motion_tick(void);

/* Kontekst główny. speed/start_speed w krokach/s, accel w krokach/s^2. */
void    motion_start(AxisId ax, int32_t target_steps,
                     uint32_t speed, uint32_t start_speed, uint32_t accel);

/* Bezpieczne z każdego kontekstu (także EXTI). Oś staje w następnym ticku. */
void    motion_halt(AxisId ax);
void    motion_halt_all(void);

bool    motion_busy(AxisId ax);
bool    motion_any_busy(void);
int8_t  motion_direction(AxisId ax);   /* -1 / 0 / +1: kierunek bieżącego ruchu */

int32_t motion_position(AxisId ax);
void    motion_set_position(AxisId ax, int32_t steps);   /* tylko gdy oś stoi */

#endif
