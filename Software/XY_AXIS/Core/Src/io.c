#include "io.h"
#include "board.h"

static struct {
    bool     state;          /* stan po filtrze */
    bool     candidate;      /* ostatni surowy odczyt */
    uint32_t t_candidate;    /* od kiedy surowy odczyt jest taki sam */
    uint32_t t_state;        /* od kiedy obowiązuje stan po filtrze */
} s_in[IN_COUNT];

static bool read_logical(InputId id)
{
    bool level = board_input_raw(id);
    return g_input_cfg[id].active_low ? !level : level;
}

void io_init(void)
{
    uint32_t now = board_millis();
    for (int i = 0; i < IN_COUNT; i++) {
        bool v = read_logical((InputId)i);
        s_in[i].state = v;
        s_in[i].candidate = v;
        s_in[i].t_candidate = now;
        s_in[i].t_state = now;
    }
}

void io_update(void)
{
    uint32_t now = board_millis();
    for (int i = 0; i < IN_COUNT; i++) {
        bool v = read_logical((InputId)i);
        if (v != s_in[i].candidate) {
            s_in[i].candidate = v;
            s_in[i].t_candidate = now;
        }
        if (s_in[i].candidate != s_in[i].state &&
            now - s_in[i].t_candidate >= g_input_cfg[i].debounce_ms) {
            s_in[i].state = s_in[i].candidate;
            s_in[i].t_state = now;
        }
    }
}

bool io_active(InputId id) { return s_in[id].state; }

uint32_t io_stable_ms(InputId id) { return board_millis() - s_in[id].t_state; }

uint8_t io_mask(void)
{
    uint8_t m = 0;
    for (int i = 0; i < IN_COUNT; i++) {
        if (s_in[i].state) m |= (uint8_t)(1u << i);
    }
    return m;
}
