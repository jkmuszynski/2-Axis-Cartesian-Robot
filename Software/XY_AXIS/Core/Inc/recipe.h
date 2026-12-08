/*
 * recipe.h - receptura sortowania: nauczone punkty, magazyny, reguły.
 *
 * Wszystko w mikrometrach, w układzie maszyny (Y rośnie w dół).
 * Receptura żyje w RAM; SAVE zapisuje ją do flash, a po starcie jest
 * wczytywana automatycznie, więc robot może sortować bez PC.
 *
 * Magazyn (paletyzacja):
 *   (x, y)   - miejsce PIERWSZEGO klocka (pozycja chwytaka przy odkładaniu)
 *   dx       - przesunięcie do następnego klocka w rzędzie (może być ujemne)
 *   dy       - wysokość warstwy; dodatnie = kolejna warstwa WYŻEJ
 *   nx, ny   - liczba klocków w rzędzie i liczba warstw
 * Klocek n (od 0): kolumna = n % nx, warstwa = n / nx
 *   X = x + kolumna*dx,  Y = y - warstwa*dy
 */
#ifndef RECIPE_H
#define RECIPE_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

typedef enum {
    PART_NONE = 0,
    PART_METAL,
    PART_WOOD,
    PART_TYPES
} PartType;

typedef struct {
    int32_t x_um, y_um;
    int32_t dx_um, dy_um;
    uint8_t nx, ny;
    uint8_t taught;
    uint8_t reserved;
} BinCfg;

typedef struct {
    uint32_t magic;
    uint16_t version;
    uint16_t size;

    int32_t  pick_x_um, pick_y_um;
    int32_t  safe_y_um;            /* wysokość przejazdu: X wolno zmieniać tylko tutaj */
    uint8_t  pick_taught;
    uint8_t  speed_pct;            /* prędkość ruchów w cyklu */
    uint8_t  rule[PART_TYPES];     /* rule[PART_METAL] = numer magazynu 1..SORT_BIN_COUNT, 0 = brak */
    uint16_t grip_open_us;
    uint16_t grip_close_us;
    uint16_t grip_ms;
    BinCfg   bin[SORT_BIN_COUNT];  /* bin[0] = magazyn 1 */

    uint32_t crc;
} Recipe;

extern Recipe g_recipe;

void        recipe_defaults(Recipe *r);
bool        recipe_load(void);                 /* false = brak/uszkodzona, wczytano domyślną */
bool        recipe_save(void);

/* NULL = gotowa do pracy, inaczej krótki opis braku (np. "PICK", "BIN2", "RULE_WOOD") */
const char *recipe_check(const Recipe *r);

void        recipe_slot(const Recipe *r, int bin_idx, int n, int32_t *x_um, int32_t *y_um);
int         recipe_capacity(const Recipe *r, int bin_idx);

const char *part_name(PartType t);
PartType    part_from_name(const char *s);    /* PART_NONE, gdy nieznana */

#endif
