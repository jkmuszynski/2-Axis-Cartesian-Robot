/*
 * sorter.h - automatyczny cykl sortowania + komendy chwytaka, czujników i receptury.
 *
 * Cykl (robot.c robi ruchy z weryfikacją enkoderem, sorter tylko je zleca):
 *   czekaj na klocek -> rozpoznaj (METAL/WOOD) -> wybierz magazyn wg reguły
 *   -> nad pobranie na wysokości SAFE -> w dół -> chwyć -> w górę
 *   -> sprawdź, czy klocek zniknął z rampy (inaczej ponów / alarm GRIP_FAILED)
 *   -> nad slot magazynu -> w dół -> puść -> w górę -> licznik++ -> od nowa
 *
 * Oś X porusza się tylko na wysokości SAFE, więc chwytak nie zahacza o stosy.
 */
#ifndef SORTER_H
#define SORTER_H

#include <stdint.h>
#include <stdbool.h>
#include "protocol.h"
#include "recipe.h"

void     sorter_init(void);
bool     sorter_handle(const Command *cmd);   /* true = komenda obsłużona tutaj */
void     sorter_update(void);

bool     sorter_running(void);
uint16_t sorter_fill(int bin_idx);

#endif
