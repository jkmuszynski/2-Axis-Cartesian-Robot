#include "motion.h"
#include "board.h"
#include "encoder.h"
#include "poscontrol.h"


#define Q24_ONE        (1u << 24)
#define RATE_LIMIT     (Q24_ONE / 2u)   /* maks. 1 krok na 2 ticki (impuls + przerwa) = 5 kHz */
#define DIR_SETUP_TICKS 2u              /* czas DIR -> pierwszy STEP (TB6600 potrzebuje > 5 us) */

typedef struct {
    volatile uint8_t  active;       /* ruch trwa (referencja albo dojazd w CLOSED) */
    volatile uint8_t  ref_running;  /* referencja jeszcze się zmienia */
    volatile uint8_t  halt_req;
    int8_t   dir;                   /* kierunek referencji */
    uint8_t  loop;                  /* MotionLoop */

    /* --- referencja: generator z XY-FW 2.2 (logika rampy bez zmian) --- */
    uint32_t steps_total;
    uint32_t steps_done;
    uint32_t ramp_steps;            /* ile kroków zajęło rozpędzanie */
    uint32_t rate;                  /* kroki/tick, Q24 */
    uint32_t rate_max;
    uint32_t rate_min;
    uint32_t accel;                 /* przyrost rate na tick, Q24 */
    uint32_t phase;                 /* akumulator DDA referencji, Q24 */
    volatile int32_t ref;           /* r w krokach (część całkowita) */
    uint8_t  ref_setup_ticks;       /* start ruchu: DIR -> pierwszy krok */

    /* --- silnik --- */
    volatile int32_t pos;           /* wysłane kroki */
    uint32_t mphase;                /* akumulator DDA silnika, Q24 (tylko CLOSED) */
    volatile int8_t mdir;           /* aktualny stan pinu DIR: -1/+1 */
    volatile int32_t u_q24;         /* korekta z regulatora, kroki/tick Q24, ze znakiem */
    uint8_t  mot_setup_ticks;       /* zmiana kierunku w trakcie ruchu */
    uint8_t  pulse_on;
    volatile uint32_t lose;         /* tyle następnych impulsów nie zostanie wysłanych */
} Axis;

static Axis    s_axis[AXIS_COUNT];
static uint8_t s_ctrl_div;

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
        s_axis[i].mdir = 1;
        board_step((AxisId)i, false);
    }
}

/* Impuls silnika (albo "zgubiony" impuls, gdy trwa wstrzykiwanie strat) */
static void motor_step(AxisId id, Axis *a, int8_t d)
{
    if (a->lose) {
        a->lose--;          /* licznik pos idzie dalej, jakby impuls wyszedł */
    } else {
        board_step(id, true);
        a->pulse_on = 1;
    }
    a->pos += d;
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
        a->ref_running = 0;
        a->halt_req = 0;
        a->u_q24 = 0;
        return;
    }

    if (a->ref_setup_ticks) {
        a->ref_setup_ticks--;
        return;
    }

    /* ---- referencja ---- */
    int32_t ff = 0;                       /* prędkość referencji w tym ticku (Q24, ze znakiem) */
    if (a->ref_running) {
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
        ff = (int32_t)a->rate * a->dir;

        a->phase += a->rate;
        if (a->phase >= Q24_ONE) {
            a->phase -= Q24_ONE;
            a->ref += a->dir;
            a->steps_done++;
            if (accelerating) a->ramp_steps++;

            if (a->loop == MOTION_OPEN) motor_step(id, a, a->dir);

            if (a->steps_done >= a->steps_total) {
                a->ref_running = 0;
                a->phase = 0;
                if (a->loop == MOTION_OPEN) a->active = 0;
            }
        }
    }

    if (a->loop == MOTION_OPEN) return;

    /* ---- silnik w układzie zamkniętym ---- */
    if (a->mot_setup_ticks) {
        a->mot_setup_ticks--;
        return;
    }

    int32_t cmd = ff + a->u_q24;
    if (cmd >  (int32_t)RATE_LIMIT) cmd =  (int32_t)RATE_LIMIT;
    if (cmd < -(int32_t)RATE_LIMIT) cmd = -(int32_t)RATE_LIMIT;

    int8_t want = (int8_t)((cmd > 0) - (cmd < 0));
    if (want != 0 && want != a->mdir) {
        /* zmiana kierunku w trakcie ruchu: najpierw DIR, krok dopiero po DIR_SETUP_TICKS */
        board_dir(id, (want > 0) ^ (g_axis_cfg[id].dir_invert != 0));
        a->mdir = want;
        a->mphase = 0;
        a->mot_setup_ticks = DIR_SETUP_TICKS;
        return;
    }

    /* bez abs(): na ARM int32_t to long, abs(int) dałby -Wabsolute-value */
    a->mphase += (cmd < 0) ? (uint32_t)(-cmd) : (uint32_t)cmd;
    if (a->mphase >= Q24_ONE) {          /* |cmd| <= 1/2 -> co najmniej 2 ticki między impulsami */
        a->mphase -= Q24_ONE;
        motor_step(id, a, a->mdir);
    }
}

void motion_tick(void)
{
    encoder_update();
    if (++s_ctrl_div >= CTRL_PERIOD_TICKS) {    /* regulator położenia, 1 kHz */
        s_ctrl_div = 0;
        poscontrol_tick();
    }
    for (int i = 0; i < AXIS_COUNT; i++) {
        axis_tick((AxisId)i, &s_axis[i]);
    }
}

void motion_start(AxisId ax, int32_t target_steps, uint32_t speed,
                  uint32_t start_speed, uint32_t accel, MotionLoop loop)
{
    Axis *a = &s_axis[ax];
    uint32_t cs = board_enter_critical();

    int32_t delta = target_steps - a->pos;
    a->active = 0;
    a->ref_running = 0;
    a->halt_req = 0;
    a->u_q24 = 0;
    a->ref = a->pos;
    a->phase = 0;

    if (delta == 0) {
        a->dir = 0;
        board_exit_critical(cs);
        return;
    }

    a->dir = (delta > 0) ? 1 : -1;
    bool positive = (delta > 0) ^ (g_axis_cfg[ax].dir_invert != 0);
    board_dir(ax, positive);
    a->mdir = a->dir;

    a->loop        = (uint8_t)loop;
    a->steps_total = (uint32_t)(delta > 0 ? delta : -delta);
    a->steps_done  = 0;
    a->ramp_steps  = 0;
    a->rate_max    = speed_to_rate(speed);
    a->rate_min    = speed_to_rate(start_speed);
    if (a->rate_min > a->rate_max) a->rate_min = a->rate_max;
    a->rate        = a->rate_min;
    a->accel       = accel_to_q24(accel);
    a->mphase      = 0;
    a->mot_setup_ticks = 0;
    a->ref_setup_ticks = DIR_SETUP_TICKS;
    a->ref_running = 1;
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
    const Axis *a = &s_axis[ax];
    if (!a->active) return 0;
    return (a->loop == MOTION_CLOSED) ? a->mdir : a->dir;
}

int32_t motion_position(AxisId ax)
{
    return s_axis[ax].pos;
}

void motion_set_position(AxisId ax, int32_t steps)
{
    uint32_t cs = board_enter_critical();
    if (!s_axis[ax].active) {
        s_axis[ax].pos = steps;
        s_axis[ax].ref = steps;
    }
    board_exit_critical(cs);
}

/* ---------------- regulator położenia ---------------- */

float motion_ref_steps(AxisId ax)
{
    const Axis *a = &s_axis[ax];
    float r = (float)a->ref;
    if (a->ref_running) r += (float)a->dir * ((float)a->phase * (1.0f / (float)Q24_ONE));
    return r;
}

float motion_ref_speed(AxisId ax)
{
    const Axis *a = &s_axis[ax];
    if (!a->active || !a->ref_running) return 0.0f;
    return (float)a->dir * (float)a->rate * ((float)MOTION_TICK_HZ / (float)Q24_ONE);
}

float motion_speed_limit(void) { return (float)RATE_LIMIT * ((float)MOTION_TICK_HZ / (float)Q24_ONE); }

bool motion_ref_running(AxisId ax) { return s_axis[ax].active && s_axis[ax].ref_running; }

bool motion_is_closed(AxisId ax) { return s_axis[ax].active && s_axis[ax].loop == MOTION_CLOSED; }

void motion_set_correction(AxisId ax, float steps_per_s)
{
    /* kroki/s -> kroki/tick Q24; |u| i tak jest ograniczane do RATE_LIMIT w axis_tick */
    float q = steps_per_s * ((float)Q24_ONE / (float)MOTION_TICK_HZ);
    if (q >  (float)Q24_ONE) q =  (float)Q24_ONE;
    if (q < -(float)Q24_ONE) q = -(float)Q24_ONE;
    s_axis[ax].u_q24 = (int32_t)q;
}

void motion_finish(AxisId ax)
{
    Axis *a = &s_axis[ax];
    a->active = 0;
    a->ref_running = 0;
    a->u_q24 = 0;
}

void motion_inject_loss(AxisId ax, uint32_t steps)
{
    uint32_t cs = board_enter_critical();
    s_axis[ax].lose += steps;
    board_exit_critical(cs);
}

uint32_t motion_loss_pending(AxisId ax) { return s_axis[ax].lose; }
