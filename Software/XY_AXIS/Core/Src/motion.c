#include "motion.h"
#include "board.h"
#include "encoder.h"

#define Q24_ONE        (1u << 24)
#define RATE_LIMIT     (Q24_ONE / 2u)   /* maks. 1 krok na 2 ticki (impuls + przerwa) = 5 kHz */
#define DIR_SETUP_TICKS 2u              /* czas DIR -> pierwszy STEP (TB6600 potrzebuje > 5 us) */

typedef struct {
    volatile int32_t  pos;          /* aktualna pozycja w krokach */
    volatile uint8_t  active;
    volatile uint8_t  halt_req;
    volatile int8_t   dir;

    uint32_t steps_total;
    uint32_t steps_done;
    uint32_t ramp_steps;            /* ile kroków zajęło rozpędzanie */
    uint32_t rate;                  /* kroki/tick, Q24 */
    uint32_t rate_max;
    uint32_t rate_min;
    uint32_t accel;                 /* przyrost rate na tick, Q24 */
    uint32_t phase;                 /* akumulator DDA, Q24 */
    uint8_t  pulse_on;
    uint8_t  setup_ticks;
} Axis;

static Axis s_axis[AXIS_COUNT];

static uint32_t speed_to_rate(uint32_t steps_per_s)
{
    uint64_t r = ((uint64_t)steps_per_s << 24) / MOTION_TICK_HZ;
    if (r > RATE_LIMIT) r = RATE_LIMIT;
    if (r == 0) r = 1;
    return (uint32_t)r;
}

static uint32_t accel_to_q24(uint32_t steps_per_s2)
{
    uint64_t a = ((uint64_t)steps_per_s2 << 24) / ((uint64_t)MOTION_TICK_HZ * MOTION_TICK_HZ);
    return a ? (uint32_t)a : 1u;
}

void motion_init(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        s_axis[i] = (Axis){0};
        board_step((AxisId)i, false);
    }
}

static void axis_tick(AxisId id, Axis *a)
{
    /* koniec impulsu z poprzedniego ticku - impuls trwa dokładnie 1 tick (100 us) */
    if (a->pulse_on) {
        board_step(id, false);
        a->pulse_on = 0;
    }

    if (!a->active) return;

    if (a->halt_req) {
        a->active = 0;
        a->halt_req = 0;
        return;
    }

    if (a->setup_ticks) {
        a->setup_ticks--;
        return;
    }

    uint32_t left = a->steps_total - a->steps_done;
    bool accelerating = false;

    if (left <= a->ramp_steps) {
        /* hamowanie */
        a->rate = (a->rate > a->rate_min + a->accel) ? a->rate - a->accel : a->rate_min;
    } else if (a->rate < a->rate_max) {
        /* rozpędzanie */
        a->rate += a->accel;
        if (a->rate > a->rate_max) a->rate = a->rate_max;
        accelerating = true;
    }

    a->phase += a->rate;
    if (a->phase >= Q24_ONE) {
        a->phase -= Q24_ONE;

        board_step(id, true);
        a->pulse_on = 1;
        a->steps_done++;
        a->pos += a->dir;
        if (accelerating) a->ramp_steps++;

        if (a->steps_done >= a->steps_total) {
            a->active = 0;
        }
    }
}

void motion_tick(void)
{
    encoder_update();
    for (int i = 0; i < AXIS_COUNT; i++) {
        axis_tick((AxisId)i, &s_axis[i]);
    }
}

void motion_start(AxisId ax, int32_t target_steps,
                  uint32_t speed, uint32_t start_speed, uint32_t accel)
{
    Axis *a = &s_axis[ax];
    uint32_t cs = board_enter_critical();

    int32_t delta = target_steps - a->pos;
    a->active = 0;
    a->halt_req = 0;

    if (delta == 0) {
        a->dir = 0;
        board_exit_critical(cs);
        return;
    }

    a->dir = (delta > 0) ? 1 : -1;
    bool positive = (delta > 0) ^ (g_axis_cfg[ax].dir_invert != 0);
    board_dir(ax, positive);

    a->steps_total = (uint32_t)(delta > 0 ? delta : -delta);
    a->steps_done  = 0;
    a->ramp_steps  = 0;
    a->rate_max    = speed_to_rate(speed);
    a->rate_min    = speed_to_rate(start_speed);
    if (a->rate_min > a->rate_max) a->rate_min = a->rate_max;
    a->rate        = a->rate_min;
    a->accel       = accel_to_q24(accel);
    a->phase       = 0;
    a->setup_ticks = DIR_SETUP_TICKS;
    a->active      = 1;

    board_exit_critical(cs);
}

void motion_halt(AxisId ax)
{
    if (s_axis[ax].active) s_axis[ax].halt_req = 1;
}

void motion_halt_all(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) motion_halt((AxisId)i);
}

bool motion_busy(AxisId ax)
{
    return s_axis[ax].active != 0;
}

bool motion_any_busy(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        if (s_axis[i].active) return true;
    }
    return false;
}

int8_t motion_direction(AxisId ax)
{
    return s_axis[ax].active ? s_axis[ax].dir : 0;
}

int32_t motion_position(AxisId ax)
{
    return s_axis[ax].pos;
}

void motion_set_position(AxisId ax, int32_t steps)
{
    uint32_t cs = board_enter_critical();
    if (!s_axis[ax].active) s_axis[ax].pos = steps;
    board_exit_critical(cs);
}
