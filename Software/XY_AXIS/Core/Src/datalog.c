#include "datalog.h"
#include "board.h"
#include "comm.h"
#include "robot.h"
#include "poscontrol.h"

#include <inttypes.h>

typedef struct {
    int32_t  r_q4;      /* r w 1/16 kroku */
    int32_t  y_cnt;     /* enkoder [impulsy] */
    int16_t  u;         /* korekta [kroki/s] */
    uint16_t flags;
} LogSample;

static LogSample s_buf[LOG_SAMPLES];

static struct {
    volatile uint8_t armed;
    volatile uint8_t recording;
    AxisId   ax;
    uint16_t div;
    uint8_t  mode;
    uint16_t phase;             /* licznik ms do następnej próbki */
    uint16_t pend_flags;        /* flagi zebrane między próbkami */
    volatile uint16_t n;
    /* zrzut */
    bool     dumping;
    uint16_t dump_id;
    uint16_t dump_i;
} D;

void datalog_init(void)
{
    D.armed = 0;
    D.recording = 0;
    D.ax = AXIS_X;
    D.div = 1;
    D.mode = 0;
    D.n = 0;
    D.dumping = false;
}

bool datalog_arm(AxisId ax, uint16_t div_ms, uint8_t mode)
{
    if (D.recording || D.dumping) return false;
    uint32_t cs = board_enter_critical();
    D.ax = ax;
    D.div = div_ms ? div_ms : 1u;
    D.mode = mode;
    D.n = 0;
    D.armed = 1;
    board_exit_critical(cs);
    return true;
}

void datalog_disarm(void)
{
    uint32_t cs = board_enter_critical();
    D.armed = 0;
    D.recording = 0;
    board_exit_critical(cs);
}

bool     datalog_recording(void) { return D.recording != 0; }
bool     datalog_busy(void)      { return D.recording || D.dumping; }
uint16_t datalog_count(void)     { return D.n; }

void datalog_begin(AxisId ax, uint8_t mode)
{
    if (!D.armed || ax != D.ax) return;
    D.armed = 0;
    D.mode = mode;
    D.n = 0;
    D.phase = 0;
    D.pend_flags = 0;
    D.recording = 1;
}

static void store(float r_steps, int32_t y_cnt, float u, uint16_t flags)
{
    if (u >  32767.0f) u =  32767.0f;
    if (u < -32767.0f) u = -32767.0f;
    LogSample *s = &s_buf[D.n];
    s->r_q4  = (int32_t)(r_steps * 16.0f + (r_steps >= 0 ? 0.5f : -0.5f));
    s->y_cnt = y_cnt;
    s->u     = (int16_t)u;
    s->flags = flags;
    D.n++;
    if (D.n >= LOG_SAMPLES) D.recording = 0;      /* bufor pełny */
}

void datalog_sample(AxisId ax, float r_steps, int32_t y_cnt, float u, uint16_t flags, bool force)
{
    if (!D.recording || ax != D.ax) return;
    D.pend_flags |= flags & LOGF_LOSS;
    if (D.phase == 0 || force) {
        store(r_steps, y_cnt, u, (uint16_t)(flags | D.pend_flags));
        D.pend_flags = 0;
    }
    if (++D.phase >= D.div) D.phase = 0;
}

void datalog_end(AxisId ax)
{
    if (ax == D.ax) D.recording = 0;
}

bool datalog_start_dump(uint16_t id)
{
    if (D.recording || D.dumping) return false;
    D.dumping = true;
    D.dump_id = id;
    D.dump_i = 0;
    return true;
}

static int32_t q4_to_um(AxisId ax, int32_t r_q4)
{
    const AxisConfig *c = &g_axis_cfg[ax];
    int64_t num = (int64_t)r_q4 * c->cal_um;
    int64_t den = (int64_t)c->cal_steps * 16;
    return (int32_t)(num >= 0 ? (num + den / 2) / den : -((-num + den / 2) / den));
}

void datalog_update(void)
{
    if (!D.dumping) return;
    for (int k = 0; k < 4 && D.dump_i < D.n; k++) {     /* kilka linii na obieg pętli */
        const LogSample *s = &s_buf[D.dump_i];
        if (!comm_try_printf("L %" PRIu32 " %" PRId32 " %" PRId32 " %d %u",
                             (uint32_t)D.dump_i * D.div, q4_to_um(D.ax, s->r_q4),
                             robot_counts_to_um(D.ax, s->y_cnt), (int)s->u, (unsigned)s->flags))
            return;                                     /* kolejka pełna - spróbujemy później */
        D.dump_i++;
    }
    if (D.dump_i >= D.n) {
        comm_printf("#%u OK DUMP %u %u %s %s", (unsigned)D.dump_id, (unsigned)D.n, (unsigned)D.div,
                    g_axis_cfg[D.ax].name, poscontrol_mode_name((CtrlMode)D.mode));
        D.dumping = false;
    }
}
