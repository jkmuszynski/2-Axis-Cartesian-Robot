#include "robot.h"
#include "motion.h"
#include "encoder.h"
#include "limits.h"
#include "comm.h"
#include "board.h"
#include "io.h"
#include "gripper.h"
#include "poscontrol.h"
#include "sorter.h"
#include "datalog.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

/* ------------------------------------------------------------------ */
/* Stan                                                                 */
/* ------------------------------------------------------------------ */

typedef enum {
    HP_NONE = 0,
    HP_FAST,        /* szybki dojazd do MIN */
    HP_BACKOFF,     /* odjazd od MIN */
    HP_SLOW,        /* wolny, precyzyjny dojazd do MIN -> tu ustawiamy zero */
    HP_PULLOFF,     /* odjazd na soft_min, żeby krańcówka nie była wciśnięta */
    HP_DONE
} HomePhase;

typedef enum {
    CP_NONE = 0,
    CP_SEEK,        /* jazda do MAX */
    CP_DONE
} CalPhase;

static struct {
    RobotState  state;
    bool        homed;
    const char *alarm;              /* "NONE" albo kod alarmu */

    /* aktywna komenda ruchowa (MOVE/JOG/HOME/CAL) */
    bool        cmd_active;
    uint16_t    cmd_id;

    /* ruch + weryfikacja */
    uint8_t     axis_mask;          /* które osie biorą udział w ruchu */
    int32_t     target_um[AXIS_COUNT];
    uint8_t     speed_pct;
    uint8_t     attempts[AXIS_COUNT];
    uint8_t     last_corr[AXIS_COUNT];  /* korekty VERIFY w ostatnim zakończonym ruchu */
    uint32_t    t_mark;

    /* bazowanie / kalibracja */
    HomePhase   home[AXIS_COUNT];
    CalPhase    cal[AXIS_COUNT];
    bool        cal_after_home;
    uint8_t     triggered;          /* maska oczekiwanych zdarzeń krańcówek, które nastąpiły */
    uint8_t     ignore_mask;

    uint32_t    t_telemetry;
} R;

#define AXIS_BIT(ax)  ((uint8_t)(1u << (ax)))

/* ------------------------------------------------------------------ */
/* Przeliczniki                                                         */
/* ------------------------------------------------------------------ */

static int32_t div_round(int64_t num, int64_t den)
{
    if (num >= 0) return (int32_t)((num + den / 2) / den);
    return (int32_t)(-((-num + den / 2) / den));
}

int32_t robot_um_to_steps(AxisId ax, int32_t um)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    return div_round((int64_t)um * c->cal_steps, c->cal_um);
}

int32_t robot_counts_to_um(AxisId ax, int32_t counts)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    return div_round((int64_t)counts * c->cal_um, c->cal_counts);
}

int32_t robot_counts_to_steps(AxisId ax, int32_t counts)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    return div_round((int64_t)counts * c->cal_steps, c->cal_counts);
}

int32_t robot_position_um(AxisId ax)
{
    return robot_counts_to_um(ax, encoder_count(ax));
}

/* Enkoder jest źródłem prawdy - licznik kroków silnika ustawiamy na jego podstawie
 * przed każdym ruchem. (Stary kod przypisywał virtual_X = current_X, czyli
 * kroki = impulsy, co przy X dawało błąd x1.34, a przy Y x6.) */
static void resync_motor(AxisId ax)
{
    motion_set_position(ax, robot_counts_to_steps(ax, encoder_count(ax)));
}

/* ------------------------------------------------------------------ */
/* Pomocnicze                                                           */
/* ------------------------------------------------------------------ */

static const char *k_state_names[] = {
    "IDLE", "MOVING", "VERIFY", "HOMING", "CALIBRATING", "ALARM", "SERVICE"
};

const char *robot_state_name(RobotState s)
{
    return (s <= ST_SERVICE) ? k_state_names[s] : "?";
}

RobotState robot_state(void) { return R.state; }
bool robot_homed(void) { return R.homed; }
bool robot_ready(void) { return R.state == ST_IDLE && !motion_any_busy(); }
const char *robot_alarm_code(void) { return R.alarm; }

static uint32_t speed_scaled(uint32_t speed, uint8_t pct)
{
    uint32_t v = speed * pct / 100u;
    return v ? v : 1u;
}

static void set_ignore(uint8_t mask)
{
    R.ignore_mask = mask;
    limits_set_ignore(mask);
}

static void reply_ok(uint16_t id)                 { comm_printf("#%u OK", (unsigned)id); }
static void reply_err(uint16_t id, const char *e) { comm_printf("#%u ERR %s", (unsigned)id, e); }

static void finish_cmd_done(void)
{
    if (!R.cmd_active) return;
    char buf[96];
    int n = snprintf(buf, sizeof buf, "#%u DONE", (unsigned)R.cmd_id);
    for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++) {
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %" PRId32, robot_position_um((AxisId)ax));
    }
    comm_printf("%s", buf);
    R.cmd_active = false;
}

static void finish_cmd_fail(const char *reason)
{
    if (!R.cmd_active) return;
    comm_printf("#%u FAIL %s", (unsigned)R.cmd_id, reason);
    R.cmd_active = false;
}

static void reset_sequences(void)
{
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        R.home[ax] = HP_NONE;
        R.cal[ax]  = CP_NONE;
        R.attempts[ax] = 0;
    }
    R.cal_after_home = false;
    R.triggered = 0;
    R.axis_mask = 0;
    set_ignore(0);
}

static void raise_alarm(const char *code)
{
    motion_halt_all();
    poscontrol_clear_losses();
    reset_sequences();
    R.state = ST_ALARM;
    R.alarm = code;
    finish_cmd_fail(code);
    comm_printf("ALARM %s", code);
}

static const char *limit_alarm_name(LimitId id)
{
    static const char *names[LIM_COUNT] = {
        "LIMIT_X_MIN", "LIMIT_X_MAX", "LIMIT_Y_MIN", "LIMIT_Y_MAX", "ESTOP"
    };
    return names[id];
}

static const char *axis_alarm(const char *prefix, AxisId ax)
{
    /* statyczne napisy - bez alokacji */
    static char buf[AXIS_COUNT][24];
    snprintf(buf[ax], sizeof buf[ax], "%s_%s", prefix, g_axis_cfg[ax].name);
    return buf[ax];
}

/* ------------------------------------------------------------------ */
/* Ruch                                                                 */
/* ------------------------------------------------------------------ */

/* Czy ruch osi z bieżącej pozycji do target_steps wjeżdża w wciśniętą krańcówkę? */
static bool blocked_by_limit(AxisId ax, int32_t target_steps, uint8_t active)
{
    int32_t delta = target_steps - motion_position(ax);
    if (delta < 0 && (active & LIMIT_BIT(LIMIT_MIN_OF(ax)))) return true;
    if (delta > 0 && (active & LIMIT_BIT(LIMIT_MAX_OF(ax)))) return true;
    return false;
}

static void start_axis_move(AxisId ax, int32_t target_um, uint8_t pct)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    /* MOVE/JOG/sorter (i korekty VERIFY): pętla wg trybu CTRL. Bazowanie, kalibracja
     * i serwis wołają motion_start bezpośrednio, zawsze w MOTION_OPEN. */
    motion_start(ax, robot_um_to_steps(ax, target_um),
                 speed_scaled(c->max_speed, pct), c->start_speed, c->accel,
                 poscontrol_loop_for_moves());
    poscontrol_on_start(ax);
}

/* Wspólny start dla MOVE, JOG i ruchów zlecanych przez sorter.
 * Zwraca NULL albo kod błędu (bez wysyłania odpowiedzi). */
static const char *start_move(uint8_t mask, const int32_t *target_um, uint8_t pct)
{
    uint8_t active = limits_active_mask();

    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (!(mask & AXIS_BIT(ax))) continue;
        resync_motor((AxisId)ax);
        if (blocked_by_limit((AxisId)ax, robot_um_to_steps((AxisId)ax, target_um[ax]), active))
            return "LIMIT";
    }

    R.axis_mask = mask;
    R.speed_pct = pct;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        R.attempts[ax] = 0;
        if (!(mask & AXIS_BIT(ax))) continue;
        R.target_um[ax] = target_um[ax];
        start_axis_move((AxisId)ax, target_um[ax], pct);
    }
    R.state = ST_MOVING;
    return NULL;
}

static void begin_move(uint16_t id, uint8_t mask, const int32_t *target_um, uint8_t pct)
{
    const char *err = start_move(mask, target_um, pct);
    if (err) { reply_err(id, err); return; }
    R.cmd_active = true;
    R.cmd_id = id;
    reply_ok(id);
}

static void update_verify(void)
{
    if (board_millis() - R.t_mark < VERIFY_SETTLE_MS) return;

    bool corrected = false;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (!(R.axis_mask & AXIS_BIT(ax))) continue;
        const AxisConfig *c = &g_axis_cfg[ax];

        int32_t err = R.target_um[ax] - robot_position_um((AxisId)ax);
        if (err < 0) err = -err;
        /* CTRL OL: tylko pomiar - ruch kończy się z pozycją z enkodera, bez korekt */
        if (err <= c->tolerance_um || !c->correction_enabled || !poscontrol_corrections_enabled())
            continue;

        if (R.attempts[ax] >= c->max_corrections) {
            for (int a = 0; a < AXIS_COUNT; a++) R.last_corr[a] = R.attempts[a];
            raise_alarm(axis_alarm("POSITION", (AxisId)ax));
            return;
        }
        R.attempts[ax]++;

        /* Korekta = ten sam cel, ale silnik startuje z pozycji odczytanej z enkodera.
         * Cel się NIE zmienia (stary kod przesuwał target_X o korektę, przez co
         * każda kolejna weryfikacja porównywała z innym celem). */
        resync_motor((AxisId)ax);
        start_axis_move((AxisId)ax, R.target_um[ax], R.speed_pct);
        corrected = true;
    }

    if (corrected) {
        R.state = ST_MOVING;
        return;
    }

    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (R.axis_mask & AXIS_BIT(ax)) resync_motor((AxisId)ax);
        R.last_corr[ax] = R.attempts[ax];
    }
    R.axis_mask = 0;
    R.state = ST_IDLE;
    finish_cmd_done();
}

/* ------------------------------------------------------------------ */
/* Bazowanie i kalibracja                                               */
/* ------------------------------------------------------------------ */

static void home_start_axis(AxisId ax)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    int32_t pos = motion_position(ax);
    R.triggered &= (uint8_t)~LIMIT_BIT(LIMIT_MIN_OF(ax));

    if (board_limit_active(LIMIT_MIN_OF(ax))) {
        /* stoimy na krańcówce - od razu odjazd */
        R.home[ax] = HP_BACKOFF;
        set_ignore(R.ignore_mask | LIMIT_BIT(LIMIT_MIN_OF(ax)));
        motion_start(ax, pos + robot_um_to_steps(ax, c->home_backoff_um),
                     c->home_fast_speed, c->start_speed, c->accel, MOTION_OPEN);
    } else {
        R.home[ax] = HP_FAST;
        motion_start(ax, pos - robot_um_to_steps(ax, c->home_search_um),
                     c->home_fast_speed, c->start_speed, c->accel, MOTION_OPEN);
    }
}

static void begin_homing(uint16_t id, bool calibrate_after)
{
    reset_sequences();
    R.homed = false;
    R.cal_after_home = calibrate_after;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        resync_motor((AxisId)ax);
        home_start_axis((AxisId)ax);
    }
    R.cmd_active = true;
    R.cmd_id = id;
    R.state = ST_HOMING;
    reply_ok(id);
}

/* Zwraca false, jeśli podniesiono alarm */
static bool home_step_axis(AxisId ax)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    LimitId min = LIMIT_MIN_OF(ax);
    bool busy = motion_busy(ax);
    bool hit  = (R.triggered & LIMIT_BIT(min)) || board_limit_active(min);
    int32_t pos = motion_position(ax);

    switch (R.home[ax]) {
    case HP_FAST:
        if (busy) break;
        if (!hit) { raise_alarm(axis_alarm("HOMING_FAILED", ax)); return false; }
        R.triggered &= (uint8_t)~LIMIT_BIT(min);
        R.home[ax] = HP_BACKOFF;
        set_ignore(R.ignore_mask | LIMIT_BIT(min));
        motion_start(ax, pos + robot_um_to_steps(ax, c->home_backoff_um),
                     c->home_fast_speed, c->start_speed, c->accel, MOTION_OPEN);
        break;

    case HP_BACKOFF:
        if (busy) break;
        set_ignore(R.ignore_mask & (uint8_t)~LIMIT_BIT(min));
        if (board_limit_active(min)) { raise_alarm(axis_alarm("SWITCH_STUCK", ax)); return false; }
        R.triggered &= (uint8_t)~LIMIT_BIT(min);
        R.home[ax] = HP_SLOW;
        motion_start(ax, pos - 2 * robot_um_to_steps(ax, c->home_backoff_um),
                     c->home_slow_speed, c->home_slow_speed, c->accel, MOTION_OPEN);
        break;

    case HP_SLOW:
        if (busy) break;
        if (!hit) { raise_alarm(axis_alarm("HOMING_FAILED", ax)); return false; }
        /* ZERO MASZYNY */
        encoder_set(ax, 0);
        motion_set_position(ax, 0);
        R.triggered &= (uint8_t)~LIMIT_BIT(min);
        R.home[ax] = HP_PULLOFF;
        set_ignore(R.ignore_mask | LIMIT_BIT(min));
        motion_start(ax, robot_um_to_steps(ax, c->soft_min_um),
                     c->home_fast_speed, c->start_speed, c->accel, MOTION_OPEN);
        break;

    case HP_PULLOFF:
        if (busy) break;
        set_ignore(R.ignore_mask & (uint8_t)~LIMIT_BIT(min));
        if (board_limit_active(min)) { raise_alarm(axis_alarm("SWITCH_STUCK", ax)); return false; }
        R.home[ax] = HP_DONE;
        break;

    default:
        break;
    }
    return true;
}

static void begin_cal_measure(void)
{
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        const AxisConfig *c = &g_axis_cfg[ax];
        R.cal[ax] = CP_SEEK;
        R.triggered &= (uint8_t)~LIMIT_BIT(LIMIT_MAX_OF(ax));
        /* szukamy MAX dalej niż obecna kalibracja, na wypadek gdyby była zaniżona */
        int32_t target = motion_position((AxisId)ax) +
                         robot_um_to_steps((AxisId)ax, c->cal_um + c->cal_um / 10);
        motion_start((AxisId)ax, target, c->home_fast_speed, c->start_speed, c->accel, MOTION_OPEN);
    }
    R.state = ST_CALIBRATING;
}

static void update_homing(void)
{
    bool all_done = true;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (!home_step_axis((AxisId)ax)) return;
        if (R.home[ax] != HP_DONE) all_done = false;
    }
    if (!all_done) return;

    R.homed = true;
    for (int ax = 0; ax < AXIS_COUNT; ax++) R.home[ax] = HP_NONE;

    if (R.cal_after_home) {
        R.cal_after_home = false;
        begin_cal_measure();
    } else {
        R.state = ST_IDLE;
        finish_cmd_done();
    }
}

static void update_calibration(void)
{
    bool all_done = true;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (R.cal[ax] == CP_SEEK) {
            if (motion_busy((AxisId)ax)) { all_done = false; continue; }
            LimitId max = LIMIT_MAX_OF(ax);
            bool hit = (R.triggered & LIMIT_BIT(max)) || board_limit_active(max);
            if (!hit) { raise_alarm(axis_alarm("CAL_FAILED", (AxisId)ax)); return; }

                    int32_t steps  = motion_position((AxisId)ax);
            int32_t counts = encoder_count((AxisId)ax);
            /* CAL <oś> <kroki> <impulsy> <um wg kroków> <um wg enkodera> (wg obecnej kalibracji) */
            comm_printf("CAL %s %" PRId32 " %" PRId32 " %" PRId32 " %" PRId32,
                        g_axis_cfg[ax].name, steps, counts,
                        div_round((int64_t)steps * g_axis_cfg[ax].cal_um, g_axis_cfg[ax].cal_steps),
                        robot_counts_to_um((AxisId)ax, counts));
            R.cal[ax] = CP_DONE;
        }
    }
    if (!all_done) return;

    /* oś stoi na MAX - zwykły ruch w stronę MIN jest dozwolony */
    reset_sequences();
    R.state = ST_IDLE;
    finish_cmd_done();
}

/* ------------------------------------------------------------------ */
/* Krańcówki                                                            */
/* ------------------------------------------------------------------ */

static bool limit_expected(LimitId id)
{
    if (!LIMIT_IS_AXIS(id)) return false;
    AxisId ax = LIMIT_AXIS(id);
    bool is_min = (id == LIMIT_MIN_OF(ax));

    if (is_min && R.state == ST_HOMING &&
        (R.home[ax] == HP_FAST || R.home[ax] == HP_SLOW)) return true;
    if (!is_min && R.state == ST_CALIBRATING && R.cal[ax] == CP_SEEK) return true;
    return false;
}

static void handle_limit_events(void)
{
    uint8_t ev = limits_take_events();
    if (!ev) return;
    if (R.state == ST_ALARM) return;     /* już stoimy */

    for (int id = 0; id < LIM_COUNT; id++) {
        if (!(ev & LIMIT_BIT(id))) continue;
        if (limit_expected((LimitId)id)) {
            R.triggered |= LIMIT_BIT(id);
        } else {
            raise_alarm(limit_alarm_name((LimitId)id));
            return;
        }
    }
}

void robot_raise_alarm(const char *code) { raise_alarm(code); }

uint8_t robot_last_corrections(AxisId ax) { return R.last_corr[ax]; }

/* Błąd nadążania: przerwanie (poscontrol) już zatrzymało oś, tu tylko alarm.
 * Zwraca true, jeśli podniesiono alarm. */
static bool check_follow(void)
{
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (!poscontrol_fault((AxisId)ax)) continue;
        if (R.state == ST_ALARM) continue;          /* już stoimy z innego powodu */
        raise_alarm(axis_alarm("FOLLOW", (AxisId)ax));
        return true;
    }
    return false;
}

bool robot_enter_service(void)
{
    if (motion_any_busy()) return false;
    if (R.state != ST_IDLE && R.state != ST_ALARM) return false;
    reset_sequences();
    R.state = ST_SERVICE;
    R.alarm = "NONE";
    R.homed = false;
    return true;
}

void robot_exit_service(void)
{
    if (R.state != ST_SERVICE) return;
    motion_halt_all();
    reset_sequences();
    R.state = ST_IDLE;
    R.homed = false;
    for (int ax = 0; ax < AXIS_COUNT; ax++) resync_motor((AxisId)ax);
}

static bool target_in_range(const int32_t *target_um)
{
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        const AxisConfig *c = &g_axis_cfg[ax];
        if (target_um[ax] < c->soft_min_um || target_um[ax] > c->soft_max_um) return false;
    }
    return true;
}

const char *robot_move_internal(const int32_t target_um[AXIS_COUNT], uint8_t pct)
{
    if (R.state == ST_ALARM) return "ALARM";
    if (!robot_ready())      return "BUSY";
    if (!R.homed)            return "NOT_HOMED";
    if (!target_in_range(target_um)) return "RANGE";
    if (pct < 1 || pct > 100) return "ARGS";
    return start_move((uint8_t)((1u << AXIS_COUNT) - 1u), target_um, pct);
}

/* ------------------------------------------------------------------ */
/* Telemetria                                                           */
/* ------------------------------------------------------------------ */

static void send_status(bool must)
{
    char buf[128];
    int n = snprintf(buf, sizeof buf, "ST %s %d", robot_state_name(R.state), R.homed ? 1 : 0);
    for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++)
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %" PRId32, robot_position_um((AxisId)ax));
    for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++)
        n += snprintf(buf + n, sizeof buf - (size_t)n, " %" PRId32, encoder_count((AxisId)ax));
    if (n < (int)sizeof buf)
        snprintf(buf + n, sizeof buf - (size_t)n, " %02X %s %02X %s", limits_active_mask(), R.alarm,
                 io_mask(), gripper_state_name(gripper_state()));

    if (must) comm_printf("%s", buf);
    else      comm_try_printf("%s", buf);
}

/* ------------------------------------------------------------------ */
/* API                                                                  */
/* ------------------------------------------------------------------ */

void robot_init(void)
{
    memset(&R, 0, sizeof R);
    R.state = ST_IDLE;
    R.alarm = "NONE";
    R.speed_pct = 100;
    reset_sequences();
    comm_printf("BOOT %s", FW_VERSION);
}

/* ------------------------------------------------------------------ */
/* Regulator położenia: CTRL, GAINS                                     */
/* ------------------------------------------------------------------ */

/* Zmiana trybu/nastaw tylko, gdy nic się nie rusza i sorter nie pracuje */
static bool robot_still(void)
{
    return !motion_any_busy() && !sorter_running() &&
           (R.state == ST_IDLE || R.state == ST_ALARM);
}

static bool axis_by_name(const char *w, AxisId *out)
{
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        if (strcmp(w, g_axis_cfg[ax].name) == 0) { *out = (AxisId)ax; return true; }
    }
    return false;
}

static void handle_ctrl_cmd(const Command *cmd)
{
    uint16_t id = cmd->id;
    char buf[112];

    if (cmd->type == CMD_CTRL) {
        if (cmd->word[0] == '\0') {
            int n = snprintf(buf, sizeof buf, "#%u OK %s", (unsigned)id, poscontrol_mode_name(poscontrol_mode()));
            for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++)
                n += snprintf(buf + n, sizeof buf - (size_t)n, " %u", (unsigned)R.last_corr[ax]);
            comm_printf("%s", buf);
            return;
        }
        CtrlMode m;
        if (!poscontrol_parse_mode(cmd->word, &m)) { reply_err(id, "ARGS"); return; }
        if (!robot_still())                         { reply_err(id, "BUSY"); return; }
        poscontrol_set_mode(m);
        comm_printf("#%u OK %s", (unsigned)id, poscontrol_mode_name(m));
        return;
    }

    if (cmd->type == CMD_LOG) {
        if (strcmp(cmd->word, "OFF") == 0 && cmd->argc == 0) {
            datalog_disarm();
            reply_ok(id);
            return;
        }
        AxisId ax;
        if (!axis_by_name(cmd->word, &ax) || cmd->argc != 1 ||
            cmd->arg[0] < 1 || cmd->arg[0] > 1000)        { reply_err(id, "ARGS"); return; }
        if (!datalog_arm(ax, (uint16_t)cmd->arg[0], (uint8_t)poscontrol_mode())) {
            reply_err(id, "BUSY");
            return;
        }
        reply_ok(id);
        return;
    }

    if (cmd->type == CMD_DUMP) {
        /* odpowiedź #id OK DUMP ... wysyła datalog_update() po ostatniej linii L */
        if (!datalog_start_dump(id)) reply_err(id, "BUSY");
        return;
    }

    if (cmd->type == CMD_LOSE) {
        int32_t steps = cmd->arg[0], after = cmd->arg[1];
        if (steps < 1 || steps > 20000 || after < 0 || after > 60000) { reply_err(id, "ARGS"); return; }
        if (!robot_still())                                            { reply_err(id, "BUSY"); return; }
        if (!poscontrol_schedule_loss(cmd->axis, (uint32_t)steps, (uint32_t)after)) {
            reply_err(id, "FULL");
            return;
        }
        reply_ok(id);
        return;
    }

    /* GAINS */
    if (cmd->word[0] == '\0') {
        if (cmd->argc != 0) { reply_err(id, "ARGS"); return; }
        int n = snprintf(buf, sizeof buf, "#%u OK", (unsigned)id);
        for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++) {
            int32_t kp, ki, fb;
            poscontrol_get_gains((AxisId)ax, &kp, &ki, &fb);
            n += snprintf(buf + n, sizeof buf - (size_t)n, " %s %" PRId32 " %" PRId32 " %" PRId32,
                          g_axis_cfg[ax].name, kp, ki, fb);
        }
        comm_printf("%s", buf);
        return;
    }
    AxisId ax;
    if (!axis_by_name(cmd->word, &ax) || cmd->argc < 2) { reply_err(id, "ARGS"); return; }
    if (!robot_still())                                  { reply_err(id, "BUSY"); return; }
    int32_t kp, ki, fb;
    poscontrol_get_gains(ax, &kp, &ki, &fb);
    if (cmd->argc > 2) fb = cmd->arg[2];
    if (!poscontrol_set_gains(ax, cmd->arg[0], cmd->arg[1], fb)) { reply_err(id, "ARGS"); return; }
    reply_ok(id);
}

void robot_handle(const Command *cmd)
{
    uint16_t id = cmd->id;
    bool idle = (R.state == ST_IDLE) && !motion_any_busy();

    switch (cmd->type) {
    case CMD_NONE:
        return;

    case CMD_UNKNOWN:  reply_err(id, "UNKNOWN"); return;
    case CMD_BAD_ARGS: reply_err(id, "ARGS");    return;

    case CMD_PING:
        comm_printf("#%u OK %s", (unsigned)id, FW_VERSION);
        return;

    case CMD_STATUS:
        reply_ok(id);
        send_status(true);
        return;

    case CMD_INFO: {
        /* #id OK <oś> <soft_min> <soft_max> <długość_między_krańcówkami> ... */
        char buf[120];
        int n = snprintf(buf, sizeof buf, "#%u OK", (unsigned)id);
        for (int ax = 0; ax < AXIS_COUNT && n < (int)sizeof buf; ax++) {
            const AxisConfig *c = &g_axis_cfg[ax];
            n += snprintf(buf + n, sizeof buf - (size_t)n, " %s %" PRId32 " %" PRId32 " %" PRId32,
                          c->name, c->soft_min_um, c->soft_max_um, c->cal_um);
        }
        comm_printf("%s", buf);
        return;
    }

    case CMD_STOP:
        motion_halt_all();
        if (R.state != ST_ALARM && R.state != ST_SERVICE) {
            reset_sequences();
            if (R.state == ST_HOMING || R.state == ST_CALIBRATING) R.homed = false;
            R.state = ST_IDLE;
            finish_cmd_fail("STOPPED");
        }
        reply_ok(id);
        return;

    case CMD_ESTOP:
        raise_alarm("ESTOP");
        reply_ok(id);
        return;

    case CMD_RESET:
        if (R.state == ST_ALARM) {
            motion_halt_all();
            R.state = ST_IDLE;
            R.alarm = "NONE";
        }
        reply_ok(id);
        return;

    case CMD_CTRL:
    case CMD_GAINS:
    case CMD_LOG:
    case CMD_DUMP:
    case CMD_LOSE:
        handle_ctrl_cmd(cmd);
        return;

    default:
        break;
    }

    /* --- komendy ruchowe --- */
    if (R.state == ST_ALARM) { reply_err(id, "ALARM"); return; }
    if (!idle)               { reply_err(id, "BUSY");  return; }

    switch (cmd->type) {
    case CMD_MOVE: {
        if (!R.homed) { reply_err(id, "NOT_HOMED"); return; }
        int32_t pct = (cmd->argc > AXIS_COUNT) ? cmd->arg[AXIS_COUNT] : 100;
        if (pct < 1 || pct > 100) { reply_err(id, "ARGS"); return; }

        int32_t target[AXIS_COUNT];
        for (int ax = 0; ax < AXIS_COUNT; ax++) target[ax] = cmd->arg[ax];
        if (!target_in_range(target)) { reply_err(id, "RANGE"); return; }
        begin_move(id, (uint8_t)((1u << AXIS_COUNT) - 1u), target, (uint8_t)pct);
        return;
    }

    case CMD_JOG: {
        AxisId ax = cmd->axis;
        int32_t pct = (cmd->argc > 1) ? cmd->arg[1] : 100;
        if (pct < 1 || pct > 100) { reply_err(id, "ARGS"); return; }

        int32_t target[AXIS_COUNT] = {0};
        target[ax] = robot_position_um(ax) + cmd->arg[0];
        if (R.homed) {   /* przed bazowaniem nie znamy granic - jog bez ograniczeń */
            const AxisConfig *c = &g_axis_cfg[ax];
            if (target[ax] < c->soft_min_um) target[ax] = c->soft_min_um;
            if (target[ax] > c->soft_max_um) target[ax] = c->soft_max_um;
        }
        begin_move(id, AXIS_BIT(ax), target, (uint8_t)pct);
        return;
    }

    case CMD_HOME:
        begin_homing(id, false);
        return;

    case CMD_CAL:
        begin_homing(id, true);
        return;

    default:
        reply_err(id, "UNKNOWN");
        return;
    }
}

void robot_update(void)
{
    check_follow();
    if (R.state != ST_SERVICE) handle_limit_events();   /* w serwisie zdarzenia odbiera service.c */

    switch (R.state) {
    case ST_MOVING:
        if (!motion_any_busy()) {
            if (check_follow()) break;      /* flaga mogła przyjść tuż przed zatrzymaniem */
            R.state = ST_VERIFY;
            R.t_mark = board_millis();
        }
        break;
    case ST_VERIFY:      update_verify();      break;
    case ST_HOMING:      update_homing();      break;
    case ST_CALIBRATING: update_calibration(); break;
    default: break;
    }

    uint32_t now = board_millis();
    if (now - R.t_telemetry >= TELEMETRY_PERIOD_MS) {
        R.t_telemetry = now;
        send_status(false);
    }
}
