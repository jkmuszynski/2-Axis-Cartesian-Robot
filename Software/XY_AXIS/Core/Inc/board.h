/*
 * board.h - jedyna warstwa, która dotyka sprzętu (HAL).
 *
 * Wszystkie pozostałe moduły (motion, robot, comm, ...) używają tylko tych funkcji,
 * dzięki czemu kompilują się też na PC (test/board_sim.c) i można je testować
 * bez robota.
 */
#ifndef BOARD_H
#define BOARD_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

void     board_init(void);              /* po MX_*_Init: stany spoczynkowe, start timerów i UART */
uint32_t board_millis(void);

void     board_step(AxisId ax, bool active);   /* active = impuls STEP aktywny */
void     board_dir(AxisId ax, bool positive);
uint16_t board_encoder_raw(AxisId ax);         /* surowy 16-bitowy licznik timera enkodera */
bool     board_limit_active(LimitId id);       /* aktualny stan wejścia (true = wciśnięta) */

bool     board_input_raw(InputId id);          /* surowy poziom pinu czujnika (true = wysoki) */
void     board_servo_us(uint16_t pulse_us);    /* szerokość impulsu serwa chwytaka, 0 = wyłącz */

/* Pamięć nieulotna na recepturę (STM32: ostatnia strona flash).
 * save wołać tylko, gdy osie stoją - kasowanie flash wstrzymuje procesor na ~20-40 ms. */
bool     board_store_load(void *buf, uint32_t len);
bool     board_store_save(const void *buf, uint32_t len);

bool     board_uart_tx_start(const uint8_t *buf, uint16_t len);
void     board_led_toggle(void);

uint32_t board_enter_critical(void);
void     board_exit_critical(uint32_t state);

#endif
