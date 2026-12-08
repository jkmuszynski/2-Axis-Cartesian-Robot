/*
 * poscontrol.h - regulator położenia osi w trakcie ruchu.
 *
 *   f_cmd(t) = v_ref(t) + Kp*e(t) + Ki*całka(e)      e = r(t) - y(t)  [kroki]
 *              (profil)   (korekta z enkodera, co 1 ms)
 *
 * poscontrol_tick() woła motion_tick() co CTRL_PERIOD_TICKS (1 kHz), w przerwaniu.
 * Regulator działa tylko dla osi, której bieżący ruch jest w MOTION_CLOSED
 * (MOVE/JOG/sorter w trybie FFP/FFPI). Bazowanie, kalibracja i tryb serwisowy
 * zawsze jadą w układzie otwartym.
 *
 * Tryby (komenda CTRL):
 *   OL   - sterowanie otwarte, po ruchu tylko pomiar (bez korekt)
 *   KOR  - sterowanie otwarte + korekty po ruchu (XY-FW 2.2)
 *   FFP  - v_ref + Kp*e,           korekty po ruchu jako zabezpieczenie
 *   FFPI - v_ref + Kp*e + Ki*całka, korekty po ruchu jako zabezpieczenie
 *
 * Błąd nadążania |e| > follow_err_um: oś staje w przerwaniu, flagę odbiera pętla
 * główna (poscontrol_fault) i zgłasza ALARM FOLLOW_x - ten sam wzorzec co krańcówki.
 */
#ifndef POSCONTROL_H
#define POSCONTROL_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"
#include "motion.h"

typedef enum { CTRL_OL = 0, CTRL_KOR, CTRL_FFP, CTRL_FFPI, CTRL_MODE_COUNT } CtrlMode;

void        poscontrol_init(void);
void        poscontrol_tick(void);                 /* przerwanie, co CTRL_PERIOD_TICKS */
void        poscontrol_on_start(AxisId ax);        /* przed motion_start ruchu MOVE/JOG/sortera */

CtrlMode    poscontrol_mode(void);
bool        poscontrol_set_mode(CtrlMode m);       /* wołający pilnuje, że wszystko stoi */
bool        poscontrol_parse_mode(const char *word, CtrlMode *out);
const char *poscontrol_mode_name(CtrlMode m);
MotionLoop  poscontrol_loop_for_moves(void);       /* FFP/FFPI -> MOTION_CLOSED */
bool        poscontrol_corrections_enabled(void);  /* false tylko w OL */

/* Nastawy w RAM (po restarcie wracają domyślne z config.c) */
bool        poscontrol_set_gains(AxisId ax, int32_t kp, int32_t ki, int32_t fb_limit);
void        poscontrol_get_gains(AxisId ax, int32_t *kp, int32_t *ki, int32_t *fb_limit);
#define     GAIN_KP_MAX   500
#define     GAIN_KI_MAX   20000
#define     GAIN_FB_MAX   5000

bool        poscontrol_fault(AxisId ax);           /* odczyt i kasowanie flagi FOLLOW */

/* Ostatnie wartości (dla logu i testów) */
float       poscontrol_last_error(AxisId ax);      /* e [kroki] */
float       poscontrol_last_u(AxisId ax);          /* u [kroki/s] */

#endif
