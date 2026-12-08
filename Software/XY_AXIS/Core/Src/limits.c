#include "limits.h"
#include "board.h"
#include "motion.h"

static volatile uint8_t  s_events;
static volatile uint8_t  s_ignore;
static volatile uint16_t s_edges[LIM_COUNT];    /* diagnostyka: zbocza przyjęte */
static volatile uint16_t s_spikes[LIM_COUNT];   /* diagnostyka: odrzucone szpilki */

void limits_init(void)
{
    s_events = 0;
    s_ignore = 0;
    limits_reset_counters();
}

void limits_reset_counters(void)
{
    for (int i = 0; i < LIM_COUNT; i++) { s_edges[i] = 0; s_spikes[i] = 0; }
}

uint16_t limits_edge_count(LimitId id)  { return s_edges[id]; }
uint16_t limits_spike_count(LimitId id) { return s_spikes[id]; }

void limits_on_edge(LimitId id)
{
    if (id >= LIM_COUNT) return;

    /* szpilka EMI: zbocze było, ale wejście już nieaktywne -> ignoruj */
    if (!board_limit_active(id)) { s_spikes[id]++; return; }
    s_edges[id]++;
    if (s_ignore & LIMIT_BIT(id)) return;

    if (LIMIT_IS_AXIS(id)) {
        motion_halt(LIMIT_AXIS(id));
    } else {
        motion_halt_all();
    }
    s_events |= LIMIT_BIT(id);
}

uint8_t limits_take_events(void)
{
    uint32_t cs = board_enter_critical();
    uint8_t ev = s_events;
    s_events = 0;
    board_exit_critical(cs);
    return ev;
}

void limits_set_ignore(uint8_t mask)
{
    s_ignore = mask;
}

uint8_t limits_active_mask(void)
{
    uint8_t m = 0;
    for (int i = 0; i < LIM_COUNT; i++) {
        if (board_limit_active((LimitId)i)) m |= LIMIT_BIT(i);
    }
    return m;
}
