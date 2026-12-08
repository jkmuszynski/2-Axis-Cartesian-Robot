/*
 * encoder.h - 32-bitowa pozycja z 16-bitowych liczników enkoderów.
 * encoder_update() woła WYŁĄCZNIE motion_tick() (przerwanie TIM6, 10 kHz), żeby
 * regulator położenia miał świeży pomiar. Pętla główna tylko czyta encoder_count()
 * (32-bit, atomowo) albo ustawia licznik przez encoder_set() (sekcja krytyczna).
 * Liczniki sprzętowe TIMx->CNT nie są nigdzie zerowane.
 * Warunek: między wywołaniami (100 us) oś nie może przejechać więcej niż
 * 32767 impulsów - w praktyce kilka impulsów, zapas ogromny.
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
