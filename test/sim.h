/*
 * sim.h - symulowany "robot" dla firmware uruchamianego na PC.
 * Model: silnik krokowy (kroki -> pozycja mechaniczna), enkoder z własnym
 * przelicznikiem, krańcówki w zadanych miejscach, UART jako bufor tekstu.
 */
#ifndef SIM_H
#define SIM_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

typedef struct {
    double   pos_um;            /* prawdziwa pozycja mechaniczna */
    double   um_per_step;       /* prawdziwa mechanika */
    double   counts_per_um;     /* prawdziwy enkoder */
    double   enc_offset;        /* licznik enkodera w chwili startu */
    double   min_switch_um;     /* krańcówka MIN aktywna, gdy pos <= */
    double   max_switch_um;     /* krańcówka MAX aktywna, gdy pos >= */
    bool     dir_positive;
    int      lose_steps;        /* tyle następnych impulsów zostanie zgubionych */
    bool     stalled;           /* silnik nie rusza się wcale */
    /* usterki do wstrzyknięcia (testy diagnostyki) */
    bool     dir_flip;          /* silnik podłączony odwrotnie */
    bool     enc_flip;          /* enkoder podłączony odwrotnie (A/B zamienione) */
    uint32_t max_sps;           /* powyżej tej prędkości [kroki/s] silnik gubi kroki, 0 = nigdy */
    /* statystyki */
    uint64_t pulses;
    uint32_t last_pulse_tick;
    uint32_t min_pulse_gap;     /* najkrótszy odstęp między impulsami [tick] */
    uint64_t pulse_hash;        /* odcisk sekwencji impulsów (tick, kierunek) - porównanie wersji */
    bool     pulse_active;
    uint32_t last_dir_tick;     /* tick ostatniego board_dir */
    bool     dir_pending;       /* po board_dir nie było jeszcze impulsu */
    uint32_t min_dir_to_step;   /* najkrótszy czas DIR -> pierwszy STEP [tick] */
    uint32_t dir_changes;       /* ile razy zmienił się stan DIR */
} SimAxis;

/* Świat sortowania: rampa z klockiem, chwytak, odłożone klocki */
#define SIM_MAX_PLACED 128
typedef struct {
    bool     on_ramp;           /* klocek leży na końcu rampy */
    bool     metal;             /* rodzaj klocka na rampie */
    bool     in_gripper;
    bool     held_metal;
    double   pick_x_um, pick_y_um;  /* gdzie musi stać chwytak, żeby złapać klocek */
    double   grip_tol_um;
    int      grip_fail_count;   /* tyle następnych chwytów się nie uda */
    uint16_t servo_us;
    int      placed_n;
    struct { double x_um, y_um; bool metal; } placed[SIM_MAX_PLACED];
    int      dropped;           /* puszczone, gdy chwytak był pusty albo klocek spadł */
    /* automatyczny podajnik (wirtualny robot) */
    bool     auto_feed;
    uint32_t feed_delay_ms;
    uint32_t t_empty;
    uint32_t feed_seq;
} SimWorld;

extern SimWorld g_world;

extern SimAxis  g_sim[AXIS_COUNT];
extern bool     g_sim_estop_pressed;
extern bool     g_sim_force_limit[LIM_COUNT];   /* "ręcznie wciśnięta" krańcówka */

void        sim_reset(double x_um, double y_um);
void        sim_run_ticks(uint32_t ticks);
void        sim_run_ms(uint32_t ms);
uint32_t    sim_ticks(void);

void        sim_send(const char *text);                 /* wysłanie bajtów "od PC" */
const char *sim_output(void);                           /* wszystko, co firmware wysłał */
void        sim_output_clear(void);
void        sim_force_edge(LimitId id);                 /* sztuczne zbocze EXTI (np. szpilka) */
void        sim_feed(bool metal);                       /* połóż klocek na rampie */
void        sim_flash_erase(void);                      /* wyczyść "flash" receptury */
void        sim_set_tx_hook(void (*hook)(const uint8_t *, uint16_t)); /* np. zapis do pty */

#endif
