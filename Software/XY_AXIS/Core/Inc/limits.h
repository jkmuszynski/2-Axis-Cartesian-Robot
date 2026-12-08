/*
 * limits.h - krańcówki i przycisk E-STOP.
 *
 * Przerwanie EXTI robi tylko trzy rzeczy: sprawdza, czy wejście naprawdę jest
 * aktywne (odfiltrowanie szpilek z kabli silnikowych), natychmiast zatrzymuje
 * oś (albo wszystkie osie dla E-STOP) i zapisuje zdarzenie. O tym, czy to był
 * oczekiwany dojazd przy bazowaniu, czy alarm, decyduje robot.c w pętli głównej.
 */
#ifndef LIMITS_H
#define LIMITS_H

#include <stdint.h>
#include "config.h"

#define LIMIT_BIT(id)  ((uint8_t)(1u << (id)))

void    limits_init(void);
void    limits_on_edge(LimitId id);          /* z HAL_GPIO_EXTI_Callback */
uint8_t limits_take_events(void);           /* zwraca i kasuje maskę zdarzeń */
void    limits_set_ignore(uint8_t mask);    /* krańcówki ignorowane (np. przy odjeździe od MIN) */
uint8_t limits_active_mask(void);           /* bieżący stan wejść */

/* Diagnostyka (tryb serwisowy): ile zboczy przyjęto, ile odrzucono jako szpilki EMI */
void     limits_reset_counters(void);
uint16_t limits_edge_count(LimitId id);
uint16_t limits_spike_count(LimitId id);

#endif
