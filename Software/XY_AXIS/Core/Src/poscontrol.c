#include "poscontrol.h"
#include "encoder.h"
#include "motion.h"
#include "datalog.h"
#include "board.h"

#include <math.h>
#include <string.h>

#define TS  (1.0f / ((float)MOTION_TICK_HZ / (float)CTRL_PERIOD_TICKS))   /* 1 ms */

typedef struct {
    int32_t kp, ki, fb_limit;       /* jak w komendzie GAINS */
    float   fkp, fki, ffb;          /* te same jako float */
    float   fslew_ts;               /* maks. zmiana u na próbkę [kroki/s] */
    float   deadband_steps;
    float   follow_steps;
    float   k_sc;                   /* kroki na impuls enkodera */
} Gains;

typedef struct {
    float    I;                     /* całka e [kroki*s] */
    float    u;                     /* ostatnia korekta [kroki/s] */
    float    e;                     /* ostatni błąd [kroki] */
    uint16_t ms_after_ref;          /* czas od końca referencji */
    uint16_t ms_in_band;            /* czas w strefie nieczułości po końcu referencji */
    uint8_t  sat;                   /* korekta w nasyceniu (dla logu) */
    volatile uint8_t fault;

    /* śledzenie ruchu MOVE/JOG/sortera (każdy tryb, też OPEN) */
    volatile uint8_t tracking;
    uint8_t  seen_busy;
    uint32_t ms;                    /* czas od startu ruchu */
    uint8_t  n_loss;                /* aktywne zdarzenia LOSE tego ruchu */
    uint32_t loss_steps[LOSE_EVENTS_MAX];
    uint32_t loss_ms[LOSE_EVENTS_MAX];
} State;

/* zaplanowane LOSE - przechodzą do State przy starcie następnego ruchu */
static struct {
    uint8_t  n;
    uint32_t steps[LOSE_EVENTS_MAX];
    uint32_t ms[LOSE_EVENTS_MAX];
} s_plan[AXIS_COUNT];

static Gains             s_g[AXIS_COUNT];
static State             s_st[AXIS_COUNT];
static volatile CtrlMode s_mode = CTRL_DEFAULT_MODE;

static const char *k_mode_names[CTRL_MODE_COUNT] = { "OL", "KOR", "FFP", "FFPI" };

static float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

static void apply_gains(AxisId ax, int32_t kp, int32_t ki, int32_t fb)
{
    Gains g = s_g[ax];
    g.kp = kp; g.ki = ki; g.fb_limit = fb;
    g.fkp = (float)kp; g.fki = (float)ki; g.ffb = (float)fb;
    s_g[ax] = g;
}

void poscontrol_init(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        const AxisConfig *c = &g_axis_cfg[i];
        Gains *g = &s_g[i];
        memset(g, 0, sizeof *g);
        g->k_sc           = (float)c->cal_steps / (float)c->cal_counts;
        g->fslew_ts       = (float)c->fb_slew * TS;
        g->deadband_steps = (float)c->deadband_counts * g->k_sc;
        g->follow_steps   = (float)c->follow_err_um * (float)c->cal_steps / (float)c->cal_um;
        apply_gains((AxisId)i, c->kp, c->ki, c->fb_limit);
        memset(&s_st[i], 0, sizeof s_st[i]);
        s_plan[i].n = 0;
    }
    s_mode = CTRL_DEFAULT_MODE;
}

void poscontrol_on_start(AxisId ax)
{
    uint32_t cs = board_enter_critical();
    State *s = &s_st[ax];
    s->I = 0.0f;
    s->u = 0.0f;
    s->e = 0.0f;
    s->sat = 0;
    s->ms_after_ref = 0;
    s->ms_in_band = 0;
    s->ms = 0;
    s->seen_busy = 0;
    s->n_loss = 0;
    if (motion_busy(ax)) {              /* ruch zerowej długości nie startuje */
        s->tracking = 1;
        for (uint8_t i = 0; i < s_plan[ax].n; i++) {
            s->loss_steps[i] = s_plan[ax].steps[i];
            s->loss_ms[i]    = s_plan[ax].ms[i];
        }
        s->n_loss = s_plan[ax].n;
        s_plan[ax].n = 0;
        datalog_begin(ax, (uint8_t)s_mode);
    }
    board_exit_critical(cs);
}

static void axis_control(AxisId ax)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    const Gains *g = &s_g[ax];
    State *s = &s_st[ax];

    float r = motion_ref_steps(ax);
    float y = (float)encoder_count(ax) * g->k_sc;
    float e = r - y;
    s->e = e;

    if (fabsf(e) > g->follow_steps) {          /* ucieczka / zły enkoder / zablokowana oś */
        motion_halt(ax);
        s->u = 0.0f;
        s->fault = 1;
        return;
    }

    bool ref_done = !motion_ref_running(ax);
    if (ref_done && s->ms_after_ref == 0) {
        /* Koniec referencji: całka zrobiła swoje (nadążanie za rampą). Obiekt jest
         * całkujący (silnik krokowy trzyma pozycję), więc do dojazdu wystarcza P -
         * całka nawinięta przy doganianiu straty tylko przeciągałaby dojazd. */
        s->I = 0.0f;
    }

    bool in_band = fabsf(e) <= g->deadband_steps;
    float e_c = in_band ? 0.0f : e;

    /* Zakres korekty: ±fb_limit, ale też tyle, ile zostało do granicy generatora
     * (|v_ref + u| <= 5000 kroków/s). Bez tego całka nawijałaby się, gdy oś jedzie
     * z maks. prędkością, i po hamowaniu oś przejechałaby cel. */
    float v   = motion_ref_speed(ax);
    float lim = motion_speed_limit();
    float hi  = fminf(g->ffb,  lim - v);
    float lo  = fmaxf(-g->ffb, -lim - v);

    float u = g->fkp * e_c;
    if (s_mode == CTRL_FFPI) {
        float u_try = u + g->fki * (s->I + e_c * TS);
        if (u_try < hi && u_try > lo) s->I += e_c * TS;    /* anti-windup: całkowanie warunkowe */
        u += g->fki * s->I;
    }
    s->sat = (u >= hi || u <= lo);
    u = clampf(u, lo, hi);
    u = clampf(u, s->u - g->fslew_ts, s->u + g->fslew_ts);   /* ograniczenie narastania */
    s->u = u;
    motion_set_correction(ax, u);

    /* koniec ruchu: referencja skończona i oś w strefie przez settle_ms */
    if (ref_done) {
        if (s->ms_after_ref < UINT16_MAX) s->ms_after_ref++;
        s->ms_in_band = in_band ? (uint16_t)(s->ms_in_band + 1u) : 0u;
        if (s->ms_in_band >= c->settle_ms || s->ms_after_ref >= c->settle_timeout_ms) {
            motion_finish(ax);
            s->u = 0.0f;
            s->I = 0.0f;
        }
    }
}

/* Czas ruchu, zaplanowane straty i próbka logu - w każdym trybie */
static void track_move(AxisId ax)
{
    State *s = &s_st[ax];
    bool busy = motion_busy(ax);
    uint16_t flags = 0;

    if (busy) {
        s->seen_busy = 1;
        for (uint8_t i = 0; i < s->n_loss; ) {
            if (s->ms >= s->loss_ms[i]) {
                motion_inject_loss(ax, s->loss_steps[i]);
                flags |= LOGF_LOSS;
                s->n_loss--;
                s->loss_steps[i] = s->loss_steps[s->n_loss];
                s->loss_ms[i]    = s->loss_ms[s->n_loss];
            } else {
                i++;
            }
        }
    }

    bool closed = motion_is_closed(ax);
    if (!motion_ref_running(ax)) flags |= LOGF_REF_DONE;
    if (closed && s->sat) flags |= LOGF_SAT;
    bool ended = !busy && s->seen_busy;
    datalog_sample(ax, motion_ref_steps(ax), encoder_count(ax), closed ? s->u : 0.0f, flags, ended);

    if (ended) {
        s->tracking = 0;
        s->n_loss = 0;                  /* niewykorzystane LOSE przepadają razem z ruchem */
        datalog_end(ax);
    } else if (busy) {
        s->ms++;
    }
}

void poscontrol_tick(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        AxisId ax = (AxisId)i;
        State *s = &s_st[i];
        if (motion_is_closed(ax)) {
            axis_control(ax);
        } else {
            s->I = 0.0f;                /* oś nie jest regulowana - czysty stan na następny ruch */
            s->u = 0.0f;
        }
        if (s->tracking) track_move(ax);
    }
}

bool poscontrol_schedule_loss(AxisId ax, uint32_t steps, uint32_t after_ms)
{
    if (s_plan[ax].n >= LOSE_EVENTS_MAX) return false;
    uint32_t cs = board_enter_critical();
    s_plan[ax].steps[s_plan[ax].n] = steps;
    s_plan[ax].ms[s_plan[ax].n]    = after_ms;
    s_plan[ax].n++;
    board_exit_critical(cs);
    return true;
}

void poscontrol_clear_losses(void)
{
    uint32_t cs = board_enter_critical();
    for (int i = 0; i < AXIS_COUNT; i++) s_plan[i].n = 0;
    board_exit_critical(cs);
}

CtrlMode poscontrol_mode(void) { return s_mode; }

bool poscontrol_set_mode(CtrlMode m)
{
    if ((unsigned)m >= CTRL_MODE_COUNT) return false;
    s_mode = m;
    return true;
}

bool poscontrol_parse_mode(const char *word, CtrlMode *out)
{
    for (int i = 0; i < CTRL_MODE_COUNT; i++) {
        if (strcmp(word, k_mode_names[i]) == 0) { *out = (CtrlMode)i; return true; }
    }
    return false;
}

const char *poscontrol_mode_name(CtrlMode m)
{
    return ((unsigned)m < CTRL_MODE_COUNT) ? k_mode_names[m] : "?";
}

MotionLoop poscontrol_loop_for_moves(void)
{
    return (s_mode == CTRL_FFP || s_mode == CTRL_FFPI) ? MOTION_CLOSED : MOTION_OPEN;
}

bool poscontrol_corrections_enabled(void) { return s_mode != CTRL_OL; }

bool poscontrol_set_gains(AxisId ax, int32_t kp, int32_t ki, int32_t fb_limit)
{
    if (kp < 0 || kp > GAIN_KP_MAX || ki < 0 || ki > GAIN_KI_MAX ||
        fb_limit < 0 || fb_limit > GAIN_FB_MAX) return false;
    apply_gains(ax, kp, ki, fb_limit);
    return true;
}

void poscontrol_get_gains(AxisId ax, int32_t *kp, int32_t *ki, int32_t *fb_limit)
{
    *kp = s_g[ax].kp;
    *ki = s_g[ax].ki;
    *fb_limit = s_g[ax].fb_limit;
}

bool poscontrol_fault(AxisId ax)
{
    if (!s_st[ax].fault) return false;
    s_st[ax].fault = 0;
    return true;
}

float poscontrol_last_error(AxisId ax) { return s_st[ax].e; }
float poscontrol_last_u(AxisId ax)     { return s_st[ax].u; }
