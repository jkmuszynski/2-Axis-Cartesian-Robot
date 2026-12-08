#include "recipe.h"
#include "board.h"

#include <stddef.h>
#include <string.h>

#define RECIPE_MAGIC    0x52435850u   /* "PXCR" */
#define RECIPE_VERSION  1u

Recipe g_recipe;

static uint32_t crc32(const void *data, size_t len)
{
    const uint8_t *p = data;
    uint32_t crc = 0xFFFFFFFFu;
    while (len--) {
        crc ^= *p++;
        for (int k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

static uint32_t recipe_crc(const Recipe *r)
{
    return crc32(r, offsetof(Recipe, crc));
}

void recipe_defaults(Recipe *r)
{
    memset(r, 0, sizeof *r);      /* także wypełnienie między polami - CRC ma być powtarzalne */
    r->magic = RECIPE_MAGIC;
    r->version = RECIPE_VERSION;
    r->size = (uint16_t)sizeof *r;
    r->safe_y_um = g_axis_cfg[AXIS_Y].soft_min_um;
    r->speed_pct = 100;
    r->grip_open_us = GRIP_DEFAULT_OPEN_US;
    r->grip_close_us = GRIP_DEFAULT_CLOSE_US;
    r->grip_ms = GRIP_DEFAULT_MOVE_MS;
    for (int b = 0; b < SORT_BIN_COUNT; b++) {
        r->bin[b].nx = 1;
        r->bin[b].ny = 1;
    }
    r->rule[PART_METAL] = 1;
    r->rule[PART_WOOD] = 2;
}

bool recipe_load(void)
{
    Recipe tmp;
    if (board_store_load(&tmp, sizeof tmp) &&
        tmp.magic == RECIPE_MAGIC && tmp.version == RECIPE_VERSION &&
        tmp.size == sizeof tmp && tmp.crc == recipe_crc(&tmp)) {
        g_recipe = tmp;
        return true;
    }
    recipe_defaults(&g_recipe);
    return false;
}

bool recipe_save(void)
{
    g_recipe.magic = RECIPE_MAGIC;
    g_recipe.version = RECIPE_VERSION;
    g_recipe.size = (uint16_t)sizeof g_recipe;
    g_recipe.crc = recipe_crc(&g_recipe);
    return board_store_save(&g_recipe, sizeof g_recipe);
}

/* ---------------- geometria ---------------- */

int recipe_capacity(const Recipe *r, int bin_idx)
{
    return (int)r->bin[bin_idx].nx * (int)r->bin[bin_idx].ny;
}

void recipe_slot(const Recipe *r, int bin_idx, int n, int32_t *x_um, int32_t *y_um)
{
    const BinCfg *b = &r->bin[bin_idx];
    int nx = b->nx ? b->nx : 1;
    int col = n % nx, layer = n / nx;
    *x_um = b->x_um + col * b->dx_um;
    *y_um = b->y_um - layer * b->dy_um;
}

static bool in_range(AxisId ax, int32_t um)
{
    return um >= g_axis_cfg[ax].soft_min_um && um <= g_axis_cfg[ax].soft_max_um;
}

static const char *bin_name(int idx)
{
    static const char *names[] = { "BIN1", "BIN2", "BIN3", "BIN4", "BIN5", "BIN6" };
    return (idx >= 0 && idx < (int)(sizeof names / sizeof names[0])) ? names[idx] : "BIN";
}

static const char *check_bin(const Recipe *r, int b)
{
    const BinCfg *c = &r->bin[b];
    if (!c->taught || c->nx == 0 || c->ny == 0) return bin_name(b);

    /* Wystarczy sprawdzić narożniki siatki - pozostałe sloty leżą między nimi. */
    int last = recipe_capacity(r, b) - 1;
    int corners[4] = { 0, c->nx - 1, last - (c->nx - 1), last };
    for (int k = 0; k < 4; k++) {
        int32_t x, y;
        recipe_slot(r, b, corners[k], &x, &y);
        if (!in_range(AXIS_X, x) || !in_range(AXIS_Y, y)) return bin_name(b);
        if (y < r->safe_y_um) return bin_name(b);   /* stos wyżej niż wysokość przejazdu */
    }
    return NULL;
}

const char *recipe_check(const Recipe *r)
{
    if (!r->pick_taught || !in_range(AXIS_X, r->pick_x_um) || !in_range(AXIS_Y, r->pick_y_um))
        return "PICK";
    if (!in_range(AXIS_Y, r->safe_y_um) || r->safe_y_um > r->pick_y_um)
        return "SAFE";
    if (r->speed_pct < 1 || r->speed_pct > 100)
        return "SPEED";

    for (int t = PART_NONE + 1; t < PART_TYPES; t++) {
        int b = r->rule[t];
        if (b < 1 || b > SORT_BIN_COUNT) return (t == PART_METAL) ? "RULE_METAL" : "RULE_WOOD";
        const char *e = check_bin(r, b - 1);
        if (e) return e;
    }
    return NULL;
}

/* ---------------- nazwy ---------------- */

const char *part_name(PartType t)
{
    switch (t) {
    case PART_METAL: return "METAL";
    case PART_WOOD:  return "WOOD";
    default:         return "NONE";
    }
}

PartType part_from_name(const char *s)
{
    if (strcmp(s, "METAL") == 0) return PART_METAL;
    if (strcmp(s, "WOOD") == 0)  return PART_WOOD;
    return PART_NONE;
}
