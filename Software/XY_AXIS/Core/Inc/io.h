/*
 * io.h - wejścia czujników z filtrowaniem drgań styków.
 *
 * io_update() wołamy z pętli głównej. Stan wejścia zmienia się dopiero wtedy,
 * gdy surowy odczyt jest stabilny przez debounce_ms (config.c). Polaryzację
 * (aktywny niskim/wysokim) też bierzemy z config.c, więc po wyborze czujników
 * nie trzeba ruszać logiki.
 */
#ifndef IO_H
#define IO_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

void     io_init(void);
void     io_update(void);

bool     io_active(InputId id);          /* stan po filtrze */
uint32_t io_stable_ms(InputId id);       /* od ilu ms stan się nie zmienia */
uint8_t  io_mask(void);                  /* bit n = wejście n aktywne */

#endif
