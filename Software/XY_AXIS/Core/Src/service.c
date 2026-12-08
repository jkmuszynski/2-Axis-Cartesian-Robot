#include "service.h"
#include "robot.h"
#include "motion.h"
#include "encoder.h"
#include "limits.h"
#include "comm.h"
#include "sorter.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#define TMOVE_DEFAULT_SPEED  300
#define TMOVE_MAX_SPEED      5000      /* ograniczenie generatora kroków (motion.c) */
#define NOLIMIT_MAX_MOVE_UM  100000    /* bez krańcówek: najdłuższy pojedynczy ruch */
#define AXIS_LIMIT_MASK      ((uint8_t)((1u << (AXIS_COUNT * 2)) - 1u))

static struct {
    bool     active;
    bool     test;          /* trwa TMOVE */
    bool     stopped;       /* przerwany komendą STOP */
    uint16_t id;
    AxisId   ax;
    int32_t  enc0;
    uint8_t  hit;           /* zdarzenia krańcówek podczas testu */
    bool     no_limits;     /* krańcówki osi niepodłączone - ignorowane (B1 działa dalej) */
} V;

static const char *k_limit_names[LIM_COUNT] = { "X_MIN", "X_MAX", "Y_MIN", "Y_MAX", "ESTOP" };

bool service_active(void) { return V.active; }

static void reply_ok(uint16_t id)                 { comm_printf("#%u OK", (unsigned)id); }
static void reply_err(uint16_t id, const char *e) { comm_printf("#%u ERR %s", (unsigned)id, e); }

static int32_t steps_of_um(AxisId ax, int32_t um)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    return (int32_t)(((int64_t)um * c->cal_steps + c->cal_um / 2) / c->cal_um);
}

static void finish_test(void)
{
    encoder_update();
    int32_t steps = motion_position(V.ax);
    int32_t enc = encoder_count(V.ax) - V.enc0;

    if (V.stopped) {
        comm_printf("#%u FAIL STOPPED", (unsigned)V.id);
    } else {
        /* która krańcówka zatrzymała ruch (najpierw ESTOP, potem krańcówki tej osi) */
        const char *lim = "NONE";
        if (V.hit & LIMIT_BIT(LIM_ESTOP_BTN))              lim = k_limit_names[LIM_ESTOP_BTN];
        else if (V.hit & LIMIT_BIT(LIMIT_MIN_OF(V.ax)))    lim = k_limit_names[LIMIT_MIN_OF(V.ax)];
        else if (V.hit & LIMIT_BIT(LIMIT_MAX_OF(V.ax)))    lim = k_limit_names[LIMIT_MAX_OF(V.ax)];
        comm_printf("#%u DONE %" PRId32 " %" PRId32 " %s", (unsigned)V.id, steps, enc, lim);
    }
    V.test = false;
    V.stopped = false;
}

static void handle_tmove(const Command *c)
{
    AxisId ax = c->axis;
    int32_t steps = c->arg[0];
    int32_t speed = (c->argc > 1) ? c->arg[1] : TMOVE_DEFAULT_SPEED;
    const AxisConfig *cfg = &g_axis_cfg[ax];

    if (V.test || motion_any_busy())             { reply_err(c->id, "BUSY"); return; }
    if (speed < 10 || speed > TMOVE_MAX_SPEED)   { reply_err(c->id, "ARGS"); return; }
    if (steps == 0)                              { reply_err(c->id, "ARGS"); return; }

    uint8_t active = V.no_limits ? 0 : limits_active_mask();
    bool min_on = active & LIMIT_BIT(LIMIT_MIN_OF(ax));
    bool max_on = active & LIMIT_BIT(LIMIT_MAX_OF(ax));
    if ((steps < 0 && min_on) || (steps > 0 && max_on)) { reply_err(c->id, "LIMIT"); return; }
    if (min_on && max_on)                               { reply_err(c->id, "LIMIT"); return; }

    /* Zjazd z wciśniętej krańcówki: przy złym kierunku (dir_invert) oś jechałaby
     * w ogranicznik, a nowego zbocza nie będzie. Droga jest więc ograniczona. */
    if (min_on || max_on) {
        int32_t cap = steps_of_um(ax, cfg->home_backoff_um);
        if (steps > cap)  steps = cap;
        if (steps < -cap) steps = -cap;
    }

    /* Bez krańcówek nic poza B1 nie zatrzyma osi - pojedynczy ruch jest krótki. */
    if (V.no_limits) {
        int32_t cap = steps_of_um(ax, NOLIMIT_MAX_MOVE_UM);
        if (steps > cap)  steps = cap;
        if (steps < -cap) steps = -cap;
    }

    limits_take_events();           /* stare zdarzenia nie dotyczą tego testu */
    encoder_update();
    V.ax = ax;
    V.id = c->id;
    V.enc0 = encoder_count(ax);
    V.hit = 0;
    V.stopped = false;
    V.test = true;

    uint32_t start = cfg->start_speed < (uint32_t)speed ? cfg->start_speed : (uint32_t)speed;
    motion_set_position(ax, 0);
    motion_start(ax, steps, (uint32_t)speed, start, cfg->accel);
    reply_ok(c->id);
}

static void send_cfg(uint16_t id)
{
    char buf[128];
    int n = snprintf(buf, sizeof buf, "#%u OK", (unsigned)id);
    for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++) {
        const AxisConfig *c = &g_axis_cfg[ax];
        n += snprintf(buf + n, sizeof buf - (size_t)n,
                      " %s %" PRId32 " %" PRId32 " %" PRId32 " %" PRIu32 " %" PRIu32 " %" PRIu32
                      " %" PRIu32 " %" PRIu32 " %" PRId32 " %u %u",
                      c->name, c->cal_um, c->cal_steps, c->cal_counts,
                      c->max_speed, c->start_speed, c->accel,
                      c->home_fast_speed, c->home_slow_speed, c->home_backoff_um,
                      (unsigned)c->dir_invert, (unsigned)c->enc_invert);
    }
    comm_printf("%s", buf);
}

static void send_edges(uint16_t id)
{
    char buf[96];
    int n = snprintf(buf, sizeof buf, "#%u OK", (unsigned)id);
    for (int i = 0; i < LIM_COUNT && n < (int)sizeof buf; i++)
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %u", (unsigned)limits_edge_count((LimitId)i));
    for (int i = 0; i < LIM_COUNT && n < (int)sizeof buf; i++)
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %u", (unsigned)limits_spike_count((LimitId)i));
    comm_printf("%s", buf);
}

static void leave(const char *why)
{
    if (V.test) {
        motion_halt_all();
        comm_printf("#%u FAIL %s", (unsigned)V.id, why);
        V.test = false;
    }
    V.active = false;
    V.no_limits = false;
    limits_set_ignore(0);
    comm_printf("EV SERVICE OFF %s", why);
}

bool service_handle(const Command *c)
{
    switch (c->type) {
    case CMD_SERVICE:
        if (strcmp(c->word, "ON") == 0) {
            if (V.active)          { reply_ok(c->id); return true; }
            if (sorter_running())  { reply_err(c->id, "BUSY"); return true; }
            if (!robot_enter_service()) {
                reply_err(c->id, robot_state() == ST_ALARM ? "ALARM" : "BUSY");
                return true;
            }
            memset(&V, 0, sizeof V);
            V.active = true;
            limits_take_events();
            limits_reset_counters();
            reply_ok(c->id);
            comm_printf("EV SERVICE ON");
        } else if (strcmp(c->word, "OFF") == 0) {
            if (V.active) {
                leave("EXIT");
                robot_exit_service();
            }
            reply_ok(c->id);
        } else {
            reply_err(c->id, "ARGS");
        }
        return true;

    case CMD_TCFG:
        send_cfg(c->id);
        return true;

    case CMD_TLIMITS:
        if (!V.active)    { reply_err(c->id, "NOT_SERVICE"); return true; }
        if (V.test)       { reply_err(c->id, "BUSY"); return true; }
        if (strcmp(c->word, "OFF") == 0)      V.no_limits = true;
        else if (strcmp(c->word, "ON") == 0)  V.no_limits = false;
        else              { reply_err(c->id, "ARGS"); return true; }
        limits_set_ignore(V.no_limits ? AXIS_LIMIT_MASK : 0);
        limits_take_events();
        reply_ok(c->id);
        return true;

    case CMD_TEDGES:
        if (c->word[0] && strcmp(c->word, "RESET") != 0) { reply_err(c->id, "ARGS"); return true; }
        if (c->word[0]) limits_reset_counters();
        send_edges(c->id);
        return true;

    case CMD_TMOVE:
        if (!V.active) { reply_err(c->id, "NOT_SERVICE"); return true; }
        handle_tmove(c);
        return true;

    case CMD_STOP:
        if (V.test) {
            motion_halt_all();
            V.stopped = true;
        }
        return false;          /* robot.c też zatrzymuje (w serwisie bez zmiany stanu) */

    default:
        return false;
    }
}

void service_update(void)
{
    if (!V.active) return;

    /* ESTOP z PC albo inny alarm wyrzuca z serwisu */
    if (robot_state() != ST_SERVICE) {
        leave("ALARM");
        return;
    }

    V.hit |= limits_take_events();   /* krańcówki już zatrzymały oś w przerwaniu */

    if (V.test && !motion_busy(V.ax)) finish_test();
}

void service_init(void)
{
    memset(&V, 0, sizeof V);
}
