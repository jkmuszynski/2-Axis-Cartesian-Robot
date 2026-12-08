#include "app.h"
#include "board.h"
#include "comm.h"
#include "encoder.h"
#include "limits.h"
#include "motion.h"
#include "protocol.h"
#include "robot.h"
#include "io.h"
#include "gripper.h"
#include "sorter.h"
#include "service.h"
#include "poscontrol.h"
#include "datalog.h"

void app_init(void)
{
    comm_init();
    limits_init();
    poscontrol_init();
    datalog_init();
    motion_init();
    board_init();       /* startuje timery i UART - moduły muszą być już gotowe */
    encoder_init();
    io_init();
    gripper_init();
    robot_init();
    sorter_init();      /* wczytuje recepturę z flash */
    service_init();
}

void app_loop(void)
{
    char line[COMM_LINE_MAX];

    while (comm_get_line(line, sizeof line)) {
        Command cmd;
        protocol_parse(line, &cmd);
        board_led_toggle();
        if (!service_handle(&cmd) && !sorter_handle(&cmd)) robot_handle(&cmd);
    }
    if (comm_line_overflowed()) {
        comm_printf("#0 ERR LINE_TOO_LONG");
    }

    io_update();
    robot_update();
    sorter_update();
    service_update();
    datalog_update();
    comm_poll();
}
