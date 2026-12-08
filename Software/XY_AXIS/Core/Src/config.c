/*
 * config.c - parametry osi.
 *   X: 645.0 mm = 21567 kroków = 16157 impulsów  (2026-11-09: droga między zadziałaniem X_MIN i X_MAX;
 *      kroki i impulsy z xytest test 4 "k", średnia z 3 przejazdów, mm zmierzone ręcznie do kliku;
 *      wcześniej 650 mm / 21798 / 16249 ze starego kodu)
 *   Y: 295.9 mm = 67650 kroków = 50730 impulsów  (2026-11-23: śruba T8x14, 14 mm/obr., 50730 zliczeń = 21,14 obrotu;
 *      DO POTWIERDZENIA miarą: wcześniej 291.9 mm = 67616 / 50608, z 2026-11-09: TYMCZASOWO - stare 8452 kroków x 8,
 *      bo sterownik Y ma teraz 8x drobniejszy mikrokrok niż przy starej kalibracji; potwierdzone
 *      testem 2: 0,741 imp./krok zamiast 5,988. Impulsy na mm bez zmian. Do zmierzenia testem 3 / 4 "k".)
 *      Prędkości Y w krokach/s też x8 tam, gdzie się da: generator kroków daje najwyżej 5000 kroków/s,
 *      czyli przy tym mikrokroku oś Y jedzie najwyżej ok. 21 mm/s.
 *
 * Regulator położenia (kp, ki, fb_limit...): wartości z symulacji
 * (inzynierka/07_Sterowanie_JM/obliczenia/symulacja_regulatora.py), do potwierdzenia na sprzęcie.
 *
 * Prędkości/przyspieszenia to punkt startowy - stroić na sprzęcie.
 * Stara rampa miała ok. 333..2000 kroków/s.
 */
#include "config.h"

const AxisConfig g_axis_cfg[AXIS_COUNT] = {
    [AXIS_X] = {
        .name               = "X",
        .cal_um             = 645000,
        .cal_steps          = 21567,
        .cal_counts         = 16157,
        .soft_min_um        = 1000,
        .soft_max_um        = 644000,
        .max_speed          = 2000,
        .start_speed        = 300,
        .accel              = 15000,
        .home_fast_speed    = 1200,
        .home_slow_speed    = 150,
        .home_backoff_um    = 3000,
        .home_search_um     = 680000,
        .tolerance_um       = 200,     /* enkoder X: ~40 um/impuls */
        .correction_enabled = 1,
        .max_corrections    = 3,
        .kp                 = 20,
        .ki                 = 80,
        .fb_limit           = 1500,
        .fb_slew            = 15000,   /* = accel */
        .deadband_counts    = 1,
        .follow_err_um      = 5000,
        .settle_ms          = 50,
        .settle_timeout_ms  = 500,
        .dir_invert         = 0,
        .enc_invert         = 0,
    },
    [AXIS_Y] = {
        .name               = "Y",
        .cal_um             = 295900,  /* śruba T8x14 (14 mm/obr.): 50730 zliczeń / 2400 * 14 = 295,9 mm */
        .cal_steps          = 67650,   /* z testu 4: 0,7499 imp./krok; cal_steps i cal_counts muszą zmieniać się razem */
        .cal_counts         = 50730,
        .soft_min_um        = 3000,    /* po bazowaniu oś odjeżdża tu od krańcówki; 1 mm nie wystarczało, żeby puściła */
        .soft_max_um        = 294900,
        .max_speed          = 5000,    /* granica generatora kroków = ok. 21 mm/s przy tym mikrokroku */
        .start_speed        = 300,
        .accel              = 30000,
        .home_fast_speed    = 4000,    /* ok. 17 mm/s */
        .home_slow_speed    = 600,     /* ok. 2,6 mm/s */
        .home_backoff_um    = 3000,
        .home_search_um     = 320000,
        .tolerance_um       = 60,      /* 1 krok Y to ~4,3 um, 1 impuls ~5,8 um */
        .correction_enabled = 1,
        .max_corrections    = 3,
        .kp                 = 20,
        .ki                 = 80,
        .fb_limit           = 1500,
        .fb_slew            = 30000,   /* = accel */
        .deadband_counts    = 1,
        .follow_err_um      = 2000,
        .settle_ms          = 50,
        .settle_timeout_ms  = 500,
        .dir_invert         = 0,
        .enc_invert         = 0,
    },
};

/* Czujniki jeszcze nie są wybrane. Zakładamy wyjście NPN (otwarty kolektor)
 * z pull-upem, czyli aktywne stanem niskim. Dla innych zmień active_low. */
const InputConfig g_input_cfg[IN_COUNT] = {
    [IN_PRESENT] = { .name = "PRESENT", .active_low = 1, .debounce_ms = 20 },
    [IN_METAL]   = { .name = "METAL",   .active_low = 1, .debounce_ms = 20 },
};
