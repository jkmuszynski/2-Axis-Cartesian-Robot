/*
 * encoder.h - 32-bitowa pozycja z 16-bitowych liczników enkoderów.
 * Aktualizowane TYLKO z pętli głównej (nic w przerwaniach nie rusza licznika),
 * więc nie ma wyścigów jak przy dawnym zerowaniu TIMx->CNT w EXTI.
 * Warunek: między wywołaniami encoder_update() oś nie może przejechać
 * więcej niż 32767 impulsów - przy pętli głównej to mikrosekundy, więc z zapasem.
 */
#ifndef ENCODER_H
#define ENCODER_H

#include <stdint.h>
#include "config.h"

void    encoder_init(void);
void    encoder_update(void);
int32_t encoder_count(AxisId ax);
void    encoder_set(AxisId ax, int32_t value);

#endif
