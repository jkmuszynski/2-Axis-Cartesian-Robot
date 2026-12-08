#include "encoder.h"
#include "board.h"

static int32_t  s_count[AXIS_COUNT];
static uint16_t s_last[AXIS_COUNT];

void encoder_init(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        s_last[i]  = board_encoder_raw((AxisId)i);
        s_count[i] = 0;
    }
}

void encoder_update(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        uint16_t raw   = board_encoder_raw((AxisId)i);
        int16_t  delta = (int16_t)(uint16_t)(raw - s_last[i]);   /* poprawne przy przepełnieniu */
        s_last[i] = raw;
        s_count[i] += g_axis_cfg[i].enc_invert ? -delta : delta;
    }
}

int32_t encoder_count(AxisId ax)
{
    return s_count[ax];
}

void encoder_set(AxisId ax, int32_t value)
{
    encoder_update();
    s_count[ax] = value;
}
