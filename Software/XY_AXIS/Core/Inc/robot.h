/*
 * robot.h - maszyna stanów robota: komendy, bazowanie, kalibracja,
 * weryfikacja enkoderem, alarmy, telemetria.
 *
 * Jednostki na zewnątrz: mikrometry. Kroki silnika i impulsy enkodera
 * są wyłącznie wewnętrzną sprawą firmware.
 */
#ifndef ROBOT_H
#define ROBOT_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"
#include "protocol.h"

typedef enum {
    ST_IDLE = 0,
    ST_MOVING,
    ST_VERIFY,
    ST_HOMING,
    ST_CALIBRATING,
    ST_ALARM,
    ST_SERVICE          /* tryb serwisowy: ruchami steruje service.c */
} RobotState;

void        robot_init(void);
void        robot_handle(const Command *cmd);
void        robot_update(void);      /* wołać w każdym obiegu pętli głównej */

RobotState  robot_state(void);
const char *robot_state_name(RobotState s);
bool        robot_homed(void);
int32_t     robot_position_um(AxisId ax);

/* Dla sorter.c: ruch absolutny bez numeru komendy (bez odpowiedzi do PC).
 * Zwraca NULL albo kod błędu jak w ERR. Koniec ruchu = robot_ready(). */
bool        robot_ready(void);
const char *robot_move_internal(const int32_t target_um[AXIS_COUNT], uint8_t pct);
void        robot_raise_alarm(const char *code);
const char *robot_alarm_code(void);

/* Ile korekt VERIFY było w ostatnim zakończonym ruchu (komenda CTRL, testy) */
uint8_t     robot_last_corrections(AxisId ax);

/* Dla service.c. Wejście tylko z IDLE albo ALARM (np. żeby zdiagnozować alarm).
 * Wyjście zawsze kasuje bazowanie - w serwisie osie ruszają się bez kontroli pozycji. */
bool        robot_enter_service(void);
void        robot_exit_service(void);

/* Przeliczniki (publiczne, przydatne w testach) */
int32_t     robot_um_to_steps(AxisId ax, int32_t um);
int32_t     robot_counts_to_um(AxisId ax, int32_t counts);
int32_t     robot_counts_to_steps(AxisId ax, int32_t counts);

#endif
