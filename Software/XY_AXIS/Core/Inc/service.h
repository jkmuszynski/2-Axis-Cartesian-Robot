/*
 * service.h - tryb serwisowy do testów sprzętu (narzędzie PC: GUI/xytest).
 *
 * Działa na tym samym firmware i tych samych sterownikach (board_stm32.c),
 * więc piny są z definicji te same co w pracy robota. Nie trzeba wgrywać
 * osobnych programów testowych.
 *
 *   SERVICE ON          wejście (z IDLE albo ALARM); bazowanie zostaje skasowane
 *   TMOVE X|Y n [v]     n kroków silnika (znak = kierunek), v kroków/s (dom. 300)
 *                       -> #id OK, potem #id DONE <kroki> <impulsy_enkodera> <krańcówka|NONE>
 *   TEDGES [RESET]      zbocza przyjęte i odrzucone (szpilki) dla każdej krańcówki i B1
 *   TCFG                parametry osi z config.c
 *   TLIMITS OFF|ON      krańcówki osi niepodłączone: ignoruj je (B1 dalej zatrzymuje),
 *                       pojedynczy ruch najwyżej 100 mm; SERVICE OFF przywraca ON
 *   SERVICE OFF         wyjście; robot wymaga ponownego bazowania
 *
 * Bezpieczeństwo w serwisie:
 *   - każda krańcówka danej osi zatrzymuje ją od razu (jak zawsze, w przerwaniu EXTI),
 *   - ruch w stronę wciśniętej krańcówki jest odrzucany (ERR LIMIT),
 *   - jeśli na starcie wciśnięta jest krańcówka tej osi, ruch jest skracany do drogi
 *     odjazdu (home_backoff_um) - przy złym kierunku nie wjedzie głęboko w ogranicznik,
 *   - STOP przerywa test, ESTOP i przycisk B1 zatrzymują osie natychmiast.
 */
#ifndef SERVICE_H
#define SERVICE_H

#include <stdbool.h>
#include "protocol.h"

void service_init(void);
bool service_handle(const Command *cmd);   /* true = komenda obsłużona tutaj */
void service_update(void);
bool service_active(void);

#endif
