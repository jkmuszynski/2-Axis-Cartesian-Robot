#include "gripper.h"
#include "board.h"
#include "config.h"

static struct {
    GripState state;
    uint16_t  open_us, close_us, move_ms;
    uint32_t  t_change;
} G;

void gripper_init(void)
{
    G.state = GRIP_OFF;
    G.open_us = GRIP_DEFAULT_OPEN_US;
    G.close_us = GRIP_DEFAULT_CLOSE_US;
    G.move_ms = GRIP_DEFAULT_MOVE_MS;
    G.t_change = board_millis();
    board_servo_us(0);
}

void gripper_configure(uint16_t open_us, uint16_t close_us, uint16_t move_ms)
{
    G.open_us = open_us;
    G.close_us = close_us;
    G.move_ms = move_ms;
    /* nowe położenia od razu obowiązują */
    if (G.state == GRIP_OPEN)   board_servo_us(open_us);
    if (G.state == GRIP_CLOSED) board_servo_us(close_us);
}

static void set(GripState st, uint16_t us)
{
    G.state = st;
    G.t_change = board_millis();
    board_servo_us(us);
}

void gripper_open(void)          { set(GRIP_OPEN, G.open_us); }
void gripper_close(void)         { set(GRIP_CLOSED, G.close_us); }
void gripper_set_us(uint16_t us) { set(GRIP_MANUAL, us); }

GripState gripper_state(void) { return G.state; }

const char *gripper_state_name(GripState s)
{
    switch (s) {
    case GRIP_OPEN:   return "OPEN";
    case GRIP_CLOSED: return "CLOSED";
    case GRIP_MANUAL: return "MANUAL";
    default:          return "OFF";
    }
}

bool gripper_settled(void) { return board_millis() - G.t_change >= G.move_ms; }
