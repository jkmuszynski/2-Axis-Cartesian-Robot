/*
 * motion.h - generator impulsów STEP z trapezowym profilem prędkości.
 *
 * motion_tick() woła przerwanie TIM6 (10 kHz). Każda oś ma dwa akumulatory fazy (DDA):
 *
 *  - REFERENCJA r(t): prędkość w krokach/tick (Q24) dodawana co tick, przepełnienie =
 *    r przesuwa się o jeden krok. Przyspieszenie jest stałe (prawdziwy trapez),
 *    hamowanie zaczyna się dokładnie tyle kroków przed celem, ile zajęło rozpędzanie.
 *  - SILNIK:
 *      MOTION_OPEN   - przepełnienie referencji = impuls STEP (dokładnie jak w XY-FW 2.2),
 *      MOTION_CLOSED - osobny DDA z prędkością v_ref + u, gdzie u to korekta z regulatora
 *                      położenia (poscontrol.c), ze znakiem - silnik może zawrócić.
 *                      Ruch kończy wtedy regulator (motion_finish), nie generator.
 *
 * Pozycja w tym module to KROKI SILNIKA. Przeliczenia na um robi robot.c.
 */
#ifndef MOTION_H
#define MOTION_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

typedef enum { MOTION_OPEN = 0, MOTION_CLOSED } MotionLoop;

void    motion_init(void);

/* Wywoływać wyłącznie z przerwania timera ruchu. */
void    motion_tick(void);

/* Kontekst główny. speed/start_speed w krokach/s, accel w krokach/s^2.
 * Referencja startuje z bieżącej pozycji silnika (po resync z enkodera). */
void    motion_start(AxisId ax, int32_t target_steps, uint32_t speed,
                     uint32_t start_speed, uint32_t accel, MotionLoop loop);

/* Bezpieczne z każdego kontekstu (także EXTI). Oś staje w następnym ticku. */
void    motion_halt(AxisId ax);
void    motion_halt_all(void);

bool    motion_busy(AxisId ax);
bool    motion_any_busy(void);
int8_t  motion_direction(AxisId ax);   /* -1 / 0 / +1: kierunek, w którym teraz kręci silnik */

int32_t motion_position(AxisId ax);    /* wysłane kroki */
void    motion_set_position(AxisId ax, int32_t steps);   /* tylko gdy oś stoi */

/* --- dla regulatora położenia (tylko z przerwania, poscontrol_tick) --- */
float   motion_ref_steps(AxisId ax);         /* r = ref + dir * phase / 2^24 [kroki] */
bool    motion_ref_running(AxisId ax);       /* referencja jeszcze się zmienia */
float   motion_ref_speed(AxisId ax);         /* v_ref [kroki/s] ze znakiem, 0 po końcu referencji */
float   motion_speed_limit(void);            /* maks. prędkość silnika [kroki/s] (5000) */
bool    motion_is_closed(AxisId ax);         /* bieżący ruch w MOTION_CLOSED */
void    motion_set_correction(AxisId ax, float steps_per_s);
void    motion_finish(AxisId ax);            /* koniec ruchu CLOSED */

/* Wstrzyknięcie zgubionych kroków (komenda LOSE): następne `steps` impulsów silnika
 * tej osi zostanie policzonych, ale NIE wysłanych. Dla enkodera i regulatora
 * wygląda to jak zgubione kroki, a sprzęt nic nie ryzykuje. Z dowolnego kontekstu. */
void    motion_inject_loss(AxisId ax, uint32_t steps);
uint32_t motion_loss_pending(AxisId ax);

#endif
