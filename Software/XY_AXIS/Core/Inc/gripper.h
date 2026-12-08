/*
 * gripper.h - chwytak na serwie modelarskim (PWM 50 Hz, impuls ~0.5-2.5 ms).
 *
 * Serwo nie daje informacji zwrotnej, więc "gotowe" oznacza tylko, że minął
 * czas move_ms od ostatniej zmiany. Czy klocek naprawdę jest w chwytaku,
 * sprawdza sorter.c czujnikiem obecności na rampie.
 */
#ifndef GRIPPER_H
#define GRIPPER_H

#include <stdint.h>
#include <stdbool.h>

typedef enum {
    GRIP_OFF = 0,       /* PWM wyłączone (po starcie) */
    GRIP_OPEN,
    GRIP_CLOSED,
    GRIP_MANUAL         /* ustawione ręcznie na zadany impuls (strojenie) */
} GripState;

void        gripper_init(void);
void        gripper_configure(uint16_t open_us, uint16_t close_us, uint16_t move_ms);

void        gripper_open(void);
void        gripper_close(void);
void        gripper_set_us(uint16_t us);

GripState   gripper_state(void);
const char *gripper_state_name(GripState s);
bool        gripper_settled(void);      /* minął czas ruchu serwa */

#endif
