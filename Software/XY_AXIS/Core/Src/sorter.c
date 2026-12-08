#include "sorter.h"
#include "robot.h"
#include "gripper.h"
#include "io.h"
#include "comm.h"
#include "board.h"
#include "motion.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

/* ------------------------------------------------------------------ */
/* Stan                                                                 */
/* ------------------------------------------------------------------ */

typedef enum {
    SP_OFF = 0,
    SP_START,       /* otwarcie chwytaka i dojazd nad pobranie */
    SP_WAIT,        /* czekanie na klocek na rampie */
    SP_FULL,        /* magazyn docelowy pełny - czeka na FILL */
    SP_TO_PICK,
    SP_GRIP,
    SP_LIFT,
    SP_CHECK,       /* czy klocek zniknął z rampy */
    SP_RETRY,       /* nieudany chwyt: otwórz i spróbuj jeszcze raz */
    SP_TO_PLACE,
    SP_RELEASE,
    SP_RETRACT,
    SP_COUNT
} Phase;

static const char *k_phase_names[SP_COUNT] = {
    "OFF", "START", "WAIT", "FULL", "TO_PICK", "GRIP", "LIFT",
    "CHECK", "RETRY", "TO_PLACE", "RELEASE", "RETRACT"
};

typedef enum { TR_BUSY, TR_DONE } TravelResult;

static struct {
    Phase    phase;
    bool     pause_req;
    PartType part;              /* bieżący / ostatni klocek */
    int      bin;               /* indeks magazynu bieżącego klocka */
    int32_t  slot_x, slot_y;
    uint8_t  retries;
    uint32_t t_mark;
    bool     full_reported;

    uint16_t fill[SORT_BIN_COUNT];
    uint32_t cycles;

    /* przejazd: podnieś -> przejedź na SAFE -> opuść */
    int32_t  tr_x, tr_y;
    uint8_t  tr_step;

    uint32_t t_status;
    bool     status_dirty;
} S;

bool     sorter_running(void)       { return S.phase != SP_OFF; }
uint16_t sorter_fill(int bin_idx)   { return S.fill[bin_idx]; }

static void reply_ok(uint16_t id)                 { comm_printf("#%u OK", (unsigned)id); }
static void reply_err(uint16_t id, const char *e) { comm_printf("#%u ERR %s", (unsigned)id, e); }

static void set_phase(Phase p)
{
    S.phase = p;
    S.t_mark = board_millis();
    S.status_dirty = true;
}

static void send_status(bool must)
{
    char buf[96];
    int n = snprintf(buf, sizeof buf, "SO %s %d %s", k_phase_names[S.phase],
                     S.pause_req ? 1 : 0, part_name(S.part));
    for (int b = 0; b < SORT_BIN_COUNT && n < (int)sizeof buf; b++)
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %u", (unsigned)S.fill[b]);
    if (n < (int)sizeof buf)
        snprintf(buf + n, sizeof buf - (size_t)n, " %" PRIu32, S.cycles);
    if (must) comm_printf("%s", buf);
    else      comm_try_printf("%s", buf);
}

static void stop_sorting(const char *reason)
{
    if (S.phase == SP_OFF) return;
    set_phase(SP_OFF);
    S.pause_req = false;
    comm_printf("EV STOPPED %s", reason);
}

/* Błąd, którego nie da się obejść w cyklu - zatrzymaj wszystko alarmem. */
static void fault(const char *alarm_code)
{
    stop_sorting(alarm_code);
    robot_raise_alarm(alarm_code);
}

/* ------------------------------------------------------------------ */
/* Przejazd                                                             */
/* ------------------------------------------------------------------ */

static int32_t iabs32(int32_t v) { return v < 0 ? -v : v; }

static void travel_begin(int32_t x, int32_t y)
{
    S.tr_x = x;
    S.tr_y = y;
    S.tr_step = 0;
}

static bool request_move(int32_t x, int32_t y)
{
    int32_t t[AXIS_COUNT] = { [AXIS_X] = x, [AXIS_Y] = y };
    const char *err = robot_move_internal(t, g_recipe.speed_pct);
    if (err) {
        comm_printf("EV MOVE_ERR %s", err);
        fault("SORT_MOVE");
        return false;
    }
    return true;
}

static TravelResult travel_update(void)
{
    if (!robot_ready()) return TR_BUSY;

    while (S.tr_step < 3) {
        int32_t cx = robot_position_um(AXIS_X);
        int32_t cy = robot_position_um(AXIS_Y);
        bool x_differs = iabs32(cx - S.tr_x) > SORT_SKIP_MOVE_UM;
        int32_t safe = g_recipe.safe_y_um;

        switch (S.tr_step++) {
        case 0:   /* podnieś, jeśli trzeba jechać w X, a jesteśmy poniżej SAFE */
            if (x_differs && cy > safe + SORT_SKIP_MOVE_UM) {
                request_move(cx, safe);
                return TR_BUSY;
            }
            break;
        case 1:   /* przejazd w X na wysokości SAFE */
            if (x_differs) {
                request_move(S.tr_x, safe);
                return TR_BUSY;
            }
            break;
        case 2:   /* do celu (zwykle pionowo) */
            if (x_differs || iabs32(cy - S.tr_y) > SORT_SKIP_MOVE_UM) {
                request_move(S.tr_x, S.tr_y);
                return TR_BUSY;
            }
            break;
        }
    }
    return TR_DONE;
}

/* ------------------------------------------------------------------ */
/* Cykl                                                                 */
/* ------------------------------------------------------------------ */

static bool bin_full(int b)
{
    return S.fill[b] >= recipe_capacity(&g_recipe, b);
}

static void go_wait_position(void)
{
    travel_begin(g_recipe.pick_x_um, g_recipe.safe_y_um);
    set_phase(SP_START);
}

/* Na rampie leży klocek: rozpoznaj i zdecyduj, co dalej. */
static void classify(void)
{
    S.part = io_active(IN_METAL) ? PART_METAL : PART_WOOD;
    S.bin = g_recipe.rule[S.part] - 1;

    if (bin_full(S.bin)) {
        if (!S.full_reported) {
            comm_printf("EV PART %s", part_name(S.part));
            comm_printf("EV BIN_FULL %d", S.bin + 1);
            S.full_reported = true;
        }
        set_phase(SP_FULL);
        return;
    }
    S.full_reported = false;
    comm_printf("EV PART %s", part_name(S.part));
    recipe_slot(&g_recipe, S.bin, S.fill[S.bin], &S.slot_x, &S.slot_y);
    S.retries = 0;
    travel_begin(g_recipe.pick_x_um, g_recipe.pick_y_um);
    set_phase(SP_TO_PICK);
}

static void run_cycle(void)
{
    uint32_t elapsed = board_millis() - S.t_mark;

    switch (S.phase) {
    case SP_START:
        if (!gripper_settled()) break;
        if (travel_update() == TR_DONE) set_phase(SP_WAIT);
        break;

    case SP_WAIT:
        if (S.pause_req) { stop_sorting("PAUSED"); break; }
        if (io_active(IN_PRESENT) && io_stable_ms(IN_PRESENT) >= SORT_PRESENT_SETTLE_MS)
            classify();
        break;

    case SP_FULL:
        if (S.pause_req) { stop_sorting("PAUSED"); break; }
        if (!io_active(IN_PRESENT)) { S.full_reported = false; set_phase(SP_WAIT); break; }
        if (!bin_full(S.bin)) classify();        /* operator opróżnił magazyn (FILL) */
        break;

    case SP_TO_PICK:
        if (travel_update() != TR_DONE) break;
        if (!io_active(IN_PRESENT)) {
            /* ktoś zabrał klocek, zanim dojechaliśmy */
            comm_printf("EV PART_LOST");
            go_wait_position();
            break;
        }
        gripper_close();
        set_phase(SP_GRIP);
        break;

    case SP_GRIP:
        if (!gripper_settled()) break;
        travel_begin(g_recipe.pick_x_um, g_recipe.safe_y_um);
        set_phase(SP_LIFT);
        break;

    case SP_LIFT:
        if (travel_update() == TR_DONE) set_phase(SP_CHECK);
        break;

    case SP_CHECK:
        if (elapsed < SORT_GRIP_CHECK_MS) break;
        if (!io_active(IN_PRESENT)) {
            travel_begin(S.slot_x, S.slot_y);
            set_phase(SP_TO_PLACE);
            break;
        }
        /* klocek nadal leży na rampie: chwytak go nie złapał */
        if (S.retries >= SORT_GRIP_RETRIES) {
            comm_printf("EV GRIP_FAILED");
            fault("GRIP_FAILED");
            break;
        }
        S.retries++;
        comm_printf("EV GRIP_RETRY %u", (unsigned)S.retries);
        gripper_open();
        set_phase(SP_RETRY);
        break;

    case SP_RETRY:
        if (!gripper_settled()) break;
        travel_begin(g_recipe.pick_x_um, g_recipe.pick_y_um);
        set_phase(SP_TO_PICK);
        break;

    case SP_TO_PLACE:
        if (travel_update() != TR_DONE) break;
        gripper_open();
        set_phase(SP_RELEASE);
        break;

    case SP_RELEASE:
        if (!gripper_settled()) break;
        S.fill[S.bin]++;
        S.cycles++;
        comm_printf("EV PLACED %d %u %s", S.bin + 1, (unsigned)S.fill[S.bin], part_name(S.part));
        travel_begin(S.slot_x, g_recipe.safe_y_um);
        set_phase(SP_RETRACT);
        break;

    case SP_RETRACT:
        if (travel_update() != TR_DONE) break;
        if (S.pause_req) { stop_sorting("PAUSED"); break; }
        go_wait_position();
        break;

    default:
        break;
    }
}

/* ------------------------------------------------------------------ */
/* Komendy                                                              */
/* ------------------------------------------------------------------ */

static bool in_range(AxisId ax, int32_t um)
{
    return um >= g_axis_cfg[ax].soft_min_um && um <= g_axis_cfg[ax].soft_max_um;
}

static void apply_gripper_cfg(void)
{
    gripper_configure(g_recipe.grip_open_us, g_recipe.grip_close_us, g_recipe.grip_ms);
}

static void dump_recipe(uint16_t id)
{
    const Recipe *r = &g_recipe;
    comm_printf("RCP PICK %" PRId32 " %" PRId32 " %u", r->pick_x_um, r->pick_y_um, (unsigned)r->pick_taught);
    comm_printf("RCP SAFE %" PRId32, r->safe_y_um);
    comm_printf("RCP SPEED %u", (unsigned)r->speed_pct);
    comm_printf("RCP GRIP %u %u %u", (unsigned)r->grip_open_us, (unsigned)r->grip_close_us, (unsigned)r->grip_ms);
    for (int b = 0; b < SORT_BIN_COUNT; b++) {
        const BinCfg *c = &r->bin[b];
        comm_printf("RCP BIN %d %" PRId32 " %" PRId32 " %" PRId32 " %" PRId32 " %u %u %u",
                    b + 1, c->x_um, c->y_um, c->dx_um, c->dy_um,
                    (unsigned)c->nx, (unsigned)c->ny, (unsigned)c->taught);
    }
    for (int t = PART_NONE + 1; t < PART_TYPES; t++)
        comm_printf("RCP RULE %s %u", part_name((PartType)t), (unsigned)r->rule[t]);

    const char *missing = recipe_check(r);
    if (missing) comm_printf("#%u OK MISSING %s", (unsigned)id, missing);
    else         comm_printf("#%u OK READY", (unsigned)id);
}

static void handle_grip(const Command *c)
{
    if (c->word[0] == '\0') {
        if (c->argc != 1 || c->arg[0] < (int32_t)GRIP_US_MIN || c->arg[0] > (int32_t)GRIP_US_MAX) {
            reply_err(c->id, "ARGS");
            return;
        }
        gripper_set_us((uint16_t)c->arg[0]);
    } else if (c->argc != 0) {
        reply_err(c->id, "ARGS");
        return;
    } else if (strcmp(c->word, "OPEN") == 0) {
        gripper_open();
    } else if (strcmp(c->word, "CLOSE") == 0) {
        gripper_close();
    } else {
        reply_err(c->id, "ARGS");
        return;
    }
    reply_ok(c->id);
}

static void handle_run(uint16_t id)
{
    if (robot_state() == ST_ALARM) { reply_err(id, "ALARM"); return; }
    if (!robot_ready())            { reply_err(id, "BUSY"); return; }
    if (!robot_homed())            { reply_err(id, "NOT_HOMED"); return; }
    const char *missing = recipe_check(&g_recipe);
    if (missing) { comm_printf("#%u ERR RECIPE %s", (unsigned)id, missing); return; }

    S.pause_req = false;
    S.full_reported = false;
    S.part = PART_NONE;
    reply_ok(id);
    gripper_open();
    go_wait_position();
    comm_printf("EV STARTED");
}

bool sorter_handle(const Command *c)
{
    uint16_t id = c->id;
    bool running = sorter_running();

    switch (c->type) {
    /* --- zawsze dostępne --- */
    case CMD_IO:
        comm_printf("#%u OK %d %d", (unsigned)id, io_active(IN_PRESENT) ? 1 : 0, io_active(IN_METAL) ? 1 : 0);
        return true;

    case CMD_RECIPE:
        dump_recipe(id);
        return true;

    case CMD_FILL: {
        int b = (int)c->arg[0] - 1;
        if (b < 0 || b >= SORT_BIN_COUNT || c->arg[1] < 0 || c->arg[1] > recipe_capacity(&g_recipe, b)) {
            reply_err(id, "ARGS");
            return true;
        }
        S.fill[b] = (uint16_t)c->arg[1];
        S.status_dirty = true;
        reply_ok(id);
        return true;
    }

    case CMD_PAUSE:
        if (running) { S.pause_req = true; S.status_dirty = true; }
        reply_ok(id);
        return true;

    case CMD_STOP:
    case CMD_ESTOP:
        stop_sorting(c->type == CMD_STOP ? "STOP" : "ESTOP");
        return false;          /* robot.c też musi to obsłużyć */

    case CMD_RUN:
        if (running) { reply_err(id, "BUSY"); return true; }
        handle_run(id);
        return true;

    /* --- ruchy ręczne są zablokowane, gdy sortujemy --- */
    case CMD_MOVE:
    case CMD_JOG:
    case CMD_HOME:
    case CMD_CAL:
        if (running) { reply_err(id, "BUSY"); return true; }
        return false;

    default:
        break;
    }

    /* --- edycja receptury i chwytak: tylko gdy sorter stoi --- */
    switch (c->type) {
    case CMD_GRIP: case CMD_GRIPCFG: case CMD_PICK: case CMD_SAFE: case CMD_BIN:
    case CMD_RULE: case CMD_SORTSPEED: case CMD_SAVE: case CMD_LOAD:
        if (running) { reply_err(id, "BUSY"); return true; }
        break;
    default:
        return false;
    }

    Recipe *r = &g_recipe;
    switch (c->type) {
    case CMD_GRIP:
        handle_grip(c);
        break;

    case CMD_GRIPCFG:
        if (c->arg[0] < (int32_t)GRIP_US_MIN || c->arg[0] > (int32_t)GRIP_US_MAX ||
            c->arg[1] < (int32_t)GRIP_US_MIN || c->arg[1] > (int32_t)GRIP_US_MAX ||
            c->arg[2] < 50 || c->arg[2] > 5000) { reply_err(id, "ARGS"); break; }
        r->grip_open_us = (uint16_t)c->arg[0];
        r->grip_close_us = (uint16_t)c->arg[1];
        r->grip_ms = (uint16_t)c->arg[2];
        apply_gripper_cfg();
        reply_ok(id);
        break;

    case CMD_PICK:
        if (!in_range(AXIS_X, c->arg[0]) || !in_range(AXIS_Y, c->arg[1])) { reply_err(id, "RANGE"); break; }
        r->pick_x_um = c->arg[0];
        r->pick_y_um = c->arg[1];
        r->pick_taught = 1;
        reply_ok(id);
        break;

    case CMD_SAFE:
        if (!in_range(AXIS_Y, c->arg[0])) { reply_err(id, "RANGE"); break; }
        r->safe_y_um = c->arg[0];
        reply_ok(id);
        break;

    case CMD_BIN: {
        int b = (int)c->arg[0] - 1;
        int32_t nx = c->arg[5], ny = c->arg[6];
        if (b < 0 || b >= SORT_BIN_COUNT || nx < 1 || nx > 50 || ny < 1 || ny > 50) {
            reply_err(id, "ARGS");
            break;
        }
        if (!in_range(AXIS_X, c->arg[1]) || !in_range(AXIS_Y, c->arg[2])) { reply_err(id, "RANGE"); break; }
        BinCfg *bc = &r->bin[b];
        bc->x_um = c->arg[1];
        bc->y_um = c->arg[2];
        bc->dx_um = c->arg[3];
        bc->dy_um = c->arg[4];
        bc->nx = (uint8_t)nx;
        bc->ny = (uint8_t)ny;
        bc->taught = 1;
        if (S.fill[b] > recipe_capacity(r, b)) S.fill[b] = (uint16_t)recipe_capacity(r, b);
        reply_ok(id);
        break;
    }

    case CMD_RULE: {
        PartType t = part_from_name(c->word);
        if (t == PART_NONE || c->arg[0] < 0 || c->arg[0] > SORT_BIN_COUNT) { reply_err(id, "ARGS"); break; }
        r->rule[t] = (uint8_t)c->arg[0];
        reply_ok(id);
        break;
    }

    case CMD_SORTSPEED:
        if (c->arg[0] < 1 || c->arg[0] > 100) { reply_err(id, "ARGS"); break; }
        r->speed_pct = (uint8_t)c->arg[0];
        reply_ok(id);
        break;

    case CMD_SAVE:
        /* Kasowanie flash zatrzymuje procesor (także przerwanie kroków) - tylko na postoju. */
        if (motion_any_busy()) { reply_err(id, "BUSY"); break; }
        if (recipe_save()) reply_ok(id);
        else               reply_err(id, "FLASH");
        break;

    case CMD_LOAD:
        if (recipe_load()) { apply_gripper_cfg(); reply_ok(id); }
        else               { apply_gripper_cfg(); reply_err(id, "EMPTY"); }
        break;

    default:
        break;
    }
    return true;
}

/* ------------------------------------------------------------------ */
/* API                                                                  */
/* ------------------------------------------------------------------ */

void sorter_init(void)
{
    memset(&S, 0, sizeof S);
    bool loaded = recipe_load();
    apply_gripper_cfg();
    comm_printf("EV RECIPE %s", loaded ? "LOADED" : "DEFAULT");
}

void sorter_update(void)
{
    if (S.phase != SP_OFF) {
        if (robot_state() == ST_ALARM) {
            stop_sorting("ALARM");
        } else {
            run_cycle();
        }
    }

    uint32_t now = board_millis();
    if (S.status_dirty) {
        S.status_dirty = false;
        S.t_status = now;
        send_status(true);
    } else if (now - S.t_status >= SORT_STATUS_PERIOD_MS) {
        S.t_status = now;
        send_status(false);
    }
}
