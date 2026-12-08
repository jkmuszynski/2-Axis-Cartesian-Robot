/*
 * board_sim.c - implementacja board.h na PC (symulacja).
 * Ten sam firmware (motion, robot, comm, ...) działa tu bez zmian.
 */
#include "sim.h"
#include "board.h"
#include "app.h"
#include "comm.h"
#include "limits.h"
#include "motion.h"
#include "gripper.h"
#include "robot.h"

#include <math.h>
#include <string.h>

SimAxis  g_sim[AXIS_COUNT];
SimWorld g_world;
bool    g_sim_estop_pressed;
bool    g_sim_force_limit[LIM_COUNT];

static uint32_t s_ticks;
static bool     s_limit_prev[LIM_COUNT];

#define OUT_MAX (1u << 20)
static char   s_out[OUT_MAX];
static size_t s_out_len;

/* ---------------- board.h ---------------- */

void board_init(void) {}

uint32_t board_millis(void) { return s_ticks / (MOTION_TICK_HZ / 1000u); }

void board_step(AxisId ax, bool active)
{
    SimAxis *a = &g_sim[ax];
    if (active && !a->pulse_active) {
        /* zbocze aktywujące = krok */
        a->pulses++;
        uint32_t gap = s_ticks - a->last_pulse_tick;
        if (a->pulses > 1 && gap < a->min_pulse_gap) a->min_pulse_gap = gap;
        a->last_pulse_tick = s_ticks;
        if (a->dir_pending) {
            uint32_t d = s_ticks - a->last_dir_tick;
            if (d < a->min_dir_to_step) a->min_dir_to_step = d;
            a->dir_pending = false;
        }
        a->pulse_hash = a->pulse_hash * 1099511628211ull + (uint64_t)s_ticks * 2u + (a->dir_positive ? 1u : 0u);

        bool too_fast = a->max_sps && a->pulses > 1 && gap * a->max_sps < MOTION_TICK_HZ;
        if (a->stalled || too_fast) {
            /* nic: krok zgubiony */
        } else if (a->lose_steps > 0) {
            a->lose_steps--;
        } else {
            bool positive = a->dir_positive ^ (g_axis_cfg[ax].dir_invert != 0) ^ a->dir_flip;
            a->pos_um += positive ? a->um_per_step : -a->um_per_step;
        }
    }
    a->pulse_active = active;
}

void board_dir(AxisId ax, bool positive)
{
    SimAxis *a = &g_sim[ax];
    if (positive != a->dir_positive) a->dir_changes++;
    a->dir_positive = positive;
    a->last_dir_tick = s_ticks;
    a->dir_pending = true;
}

uint16_t board_encoder_raw(AxisId ax)
{
    SimAxis *a = &g_sim[ax];
    double counts = a->enc_offset + a->pos_um * a->counts_per_um;
    int64_t c = (int64_t)floor(counts);
    if (g_axis_cfg[ax].enc_invert ^ a->enc_flip) c = -c;
    return (uint16_t)(c & 0xFFFF);
}

bool board_limit_active(LimitId id)
{
    if (g_sim_force_limit[id]) return true;
    if (id == LIM_ESTOP_BTN) return g_sim_estop_pressed;
    SimAxis *a = &g_sim[LIMIT_AXIS(id)];
    if (id == LIMIT_MIN_OF(LIMIT_AXIS(id))) return a->pos_um <= a->min_switch_um;
    return a->pos_um >= a->max_switch_um;
}

static double tool_dist_to_pick(void)
{
    double dx = g_sim[AXIS_X].pos_um - g_world.pick_x_um;
    double dy = g_sim[AXIS_Y].pos_um - g_world.pick_y_um;
    return sqrt(dx * dx + dy * dy);
}

bool board_input_raw(InputId id)
{
    bool active = false;
    switch (id) {
    case IN_PRESENT:
        /* klocek trzymany w chwytaku jest widoczny, dopóki nie zostanie podniesiony */
        active = g_world.on_ramp || (g_world.in_gripper && tool_dist_to_pick() < 3000.0);
        break;
    case IN_METAL:
        active = (g_world.on_ramp && g_world.metal) ||
                 (g_world.in_gripper && g_world.held_metal && tool_dist_to_pick() < 3000.0);
        break;
    default:
        break;
    }
    return g_input_cfg[id].active_low ? !active : active;
}

void board_servo_us(uint16_t pulse_us) { g_world.servo_us = pulse_us; }

/* "flash" przeżywa sim_reset (jak prawdziwy po restarcie zasilania) */
static uint8_t s_flash[2048];
static bool    s_flash_init;

void sim_flash_erase(void) { memset(s_flash, 0xFF, sizeof s_flash); s_flash_init = true; }

bool board_store_load(void *buf, uint32_t len)
{
    if (!s_flash_init) sim_flash_erase();
    if (len > sizeof s_flash) return false;
    memcpy(buf, s_flash, len);
    return true;
}

bool board_store_save(const void *buf, uint32_t len)
{
    if (len > sizeof s_flash) return false;
    memset(s_flash, 0xFF, sizeof s_flash);
    memcpy(s_flash, buf, len);
    s_flash_init = true;
    return true;
}

static void (*s_tx_hook)(const uint8_t *, uint16_t);
void sim_set_tx_hook(void (*hook)(const uint8_t *, uint16_t)) { s_tx_hook = hook; }

bool board_uart_tx_start(const uint8_t *buf, uint16_t len)
{
    if (s_tx_hook) s_tx_hook(buf, len);
    if (s_out_len + len < OUT_MAX) {
        memcpy(&s_out[s_out_len], buf, len);
        s_out_len += len;
        s_out[s_out_len] = '\0';
    }
    comm_on_tx_complete();      /* "DMA" kończy natychmiast */
    return true;
}

void board_led_toggle(void) {}
uint32_t board_enter_critical(void) { return 0; }
void board_exit_critical(uint32_t s) { (void)s; }

/* ---------------- symulacja ---------------- */

void sim_reset(double x_um, double y_um)
{
    s_ticks = 0;
    s_out_len = 0;
    s_out[0] = '\0';
    g_sim_estop_pressed = false;
    for (int i = 0; i < LIM_COUNT; i++) g_sim_force_limit[i] = false;

    double start[AXIS_COUNT] = { x_um, y_um };
    for (int i = 0; i < AXIS_COUNT; i++) {
        const AxisConfig *c = &g_axis_cfg[i];
        g_sim[i] = (SimAxis){
            .pos_um        = start[i],
            .um_per_step   = (double)c->cal_um / c->cal_steps,
            .counts_per_um = (double)c->cal_counts / c->cal_um,
            .enc_offset    = 12345.5,          /* losowy stan licznika po starcie */
            .min_switch_um = 0.0,
            .max_switch_um = (double)c->cal_um,
            .min_pulse_gap = UINT32_MAX,
            .min_dir_to_step = UINT32_MAX,
        };
    }
    for (int i = 0; i < LIM_COUNT; i++) s_limit_prev[i] = board_limit_active((LimitId)i);

    g_world = (SimWorld){
        .pick_x_um   = 50000.0,
        .pick_y_um   = 250000.0,
        .grip_tol_um = 1500.0,
        .feed_delay_ms = 1500,
    };

    app_init();
}

static void check_edges(void)
{
    for (int i = 0; i < LIM_COUNT; i++) {
        bool now = board_limit_active((LimitId)i);
        if (now && !s_limit_prev[i]) limits_on_edge((LimitId)i);
        s_limit_prev[i] = now;
    }
}

void sim_feed(bool metal)
{
    g_world.on_ramp = true;
    g_world.metal = metal;
}

/* Mechanika chwytaka: reaguje na zmianę stanu serwa */
static void world_step(void)
{
    static GripState prev = GRIP_OFF;
    GripState now = gripper_state();

    if (now == GRIP_CLOSED && prev != GRIP_CLOSED) {
        if (g_world.on_ramp && tool_dist_to_pick() <= g_world.grip_tol_um) {
            if (g_world.grip_fail_count > 0) {
                g_world.grip_fail_count--;          /* ześlizgnął się */
            } else {
                g_world.on_ramp = false;
                g_world.in_gripper = true;
                g_world.held_metal = g_world.metal;
            }
        }
    }
    if (now != GRIP_CLOSED && prev == GRIP_CLOSED && g_world.in_gripper) {
        g_world.in_gripper = false;
        if (g_world.placed_n < SIM_MAX_PLACED) {
            g_world.placed[g_world.placed_n].x_um = g_sim[AXIS_X].pos_um;
            g_world.placed[g_world.placed_n].y_um = g_sim[AXIS_Y].pos_um;
            g_world.placed[g_world.placed_n].metal = g_world.held_metal;
            g_world.placed_n++;
        }
    }
    prev = now;

    /* podajnik: co jakiś czas nowy klocek, rodzaj pseudolosowy */
    if (g_world.auto_feed) {
        uint32_t ms = board_millis();
        if (g_world.on_ramp || g_world.in_gripper) {
            g_world.t_empty = ms;
        } else if (ms - g_world.t_empty >= g_world.feed_delay_ms) {
            g_world.feed_seq = g_world.feed_seq * 1103515245u + 12345u;
            sim_feed(((g_world.feed_seq >> 16) & 1u) != 0);
        }
    }
}

void sim_run_ticks(uint32_t ticks)
{
    for (uint32_t t = 0; t < ticks; t++) {
        s_ticks++;
        motion_tick();          /* "przerwanie" TIM6 */
        check_edges();          /* "przerwanie" EXTI */
        app_loop();             /* pętla główna */
        world_step();
    }
}

void sim_run_ms(uint32_t ms) { sim_run_ticks(ms * (MOTION_TICK_HZ / 1000u)); }
uint32_t sim_ticks(void) { return s_ticks; }

void sim_send(const char *text) { comm_on_rx((const uint8_t *)text, (uint16_t)strlen(text)); }
const char *sim_output(void) { return s_out; }
void sim_output_clear(void) { s_out_len = 0; s_out[0] = '\0'; }
void sim_force_edge(LimitId id) { limits_on_edge(id); }
