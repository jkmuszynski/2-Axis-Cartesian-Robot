/*
 * config.h - JEDYNE miejsce z parametrami maszyny.
 *
 * Wszystkie wartości kinematyczne i kalibracyjne siedzą tutaj (oraz w config.c).
 * PC nie zna już żadnych przeliczników - wysyła i dostaje pozycje w mikrometrach.
 */
#ifndef CONFIG_H
#define CONFIG_H

#include <stdint.h>

/* ---------------- Osie ---------------- */
/* Dodanie osi Z: dopisz AXIS_Z przed AXIS_COUNT, piny w board_stm32.c,
 * wpis w g_axis_cfg (config.c) oraz LIM_Z_MIN/LIM_Z_MAX poniżej. */
typedef enum {
    AXIS_X = 0,
    AXIS_Y,
    AXIS_COUNT
} AxisId;

/* Krańcówki + przycisk awaryjny. Kolejność: dla osi n -> MIN = 2n, MAX = 2n+1 */
typedef enum {
    LIM_X_MIN = 0,
    LIM_X_MAX,
    LIM_Y_MIN,
    LIM_Y_MAX,
    LIM_ESTOP_BTN,      /* przycisk B1 na Nucleo - działa jak E-STOP */
    LIM_COUNT
} LimitId;

#define LIMIT_MIN_OF(ax)   ((LimitId)((ax) * 2))
#define LIMIT_MAX_OF(ax)   ((LimitId)((ax) * 2 + 1))
#define LIMIT_IS_AXIS(id)  ((id) < (AXIS_COUNT * 2))
#define LIMIT_AXIS(id)     ((AxisId)((id) / 2))

/* ---------------- Parametry osi ---------------- */
typedef struct {
    const char *name;

    /* Kalibracja: zmierzona fizycznie długość + kroki silnika + impulsy enkodera
     * na tej samej drodze. Wynik komendy CAL wpisujesz tutaj. */
    int32_t  cal_um;
    int32_t  cal_steps;
    int32_t  cal_counts;

    /* Programowe ograniczenia ruchu po bazowaniu [um] */
    int32_t  soft_min_um;      /* > 0, żeby zwykły ruch nie dojeżdżał do krańcówki MIN */
    int32_t  soft_max_um;

    /* Profil ruchu */
    uint32_t max_speed;        /* kroki/s */
    uint32_t start_speed;      /* kroki/s - prędkość startowa i końcowa rampy */
    uint32_t accel;            /* kroki/s^2 */

    /* Bazowanie dwuetapowe */
    uint32_t home_fast_speed;  /* kroki/s - szybki dojazd */
    uint32_t home_slow_speed;  /* kroki/s - precyzyjny dojazd */
    int32_t  home_backoff_um;  /* odjazd od krańcówki między etapami */
    int32_t  home_search_um;   /* maks. droga szukania krańcówki */

    /* Weryfikacja enkoderem */
    int32_t  tolerance_um;
    uint8_t  correction_enabled;
    uint8_t  max_corrections;

    /* Regulator położenia w trakcie ruchu (poscontrol.c, tryby FFP/FFPI).
     * Wartości domyślne - w RAM można je zmienić komendą GAINS. */
    int32_t  kp;               /* 1/s */
    int32_t  ki;               /* 1/s^2 */
    int32_t  fb_limit;         /* maks. |korekta| [kroki/s] */
    int32_t  fb_slew;          /* maks. narastanie korekty [kroki/s^2] */
    int32_t  deadband_counts;  /* strefa nieczułości [impulsy enkodera] */
    int32_t  follow_err_um;    /* |błąd nadążania| powyżej -> ALARM FOLLOW_x */
    uint16_t settle_ms;        /* tyle ms w strefie po końcu referencji = koniec ruchu */
    uint16_t settle_timeout_ms;/* po tylu ms od końca referencji koniec i tak (decyduje VERIFY) */

    /* Odwrócenie kierunków, gdyby po przepięciu kabli coś jechało odwrotnie */
    uint8_t  dir_invert;
    uint8_t  enc_invert;
} AxisConfig;

extern const AxisConfig g_axis_cfg[AXIS_COUNT];

/* ---------------- Czujniki ---------------- */
typedef enum {
    IN_PRESENT = 0,     /* obecność klocka na końcu rampy */
    IN_METAL,           /* czujnik indukcyjny: klocek metalowy */
    IN_COUNT
} InputId;

typedef struct {
    const char *name;
    uint8_t     active_low;    /* 1 = aktywny stanem niskim (np. NPN z pull-up) */
    uint16_t    debounce_ms;   /* stan musi być stabilny tyle ms */
} InputConfig;

extern const InputConfig g_input_cfg[IN_COUNT];

/* ---------------- Chwytak (serwo modelarskie, np. SG90) ----------------
 * Wartości domyślne; właściwe ustawia się komendą GRIPCFG i zapisuje w recepturze. */
#define GRIP_DEFAULT_OPEN_US    1000u
#define GRIP_DEFAULT_CLOSE_US   2000u
#define GRIP_DEFAULT_MOVE_MS    400u     /* czas na dojechanie serwa */
#define GRIP_US_MIN             500u     /* SG90: ok. 500..2400 us */
#define GRIP_US_MAX             2500u

/* ---------------- Sortowanie ---------------- */
#define SORT_BIN_COUNT          3        /* magazyny 1..3 (np. 3 = odrzut) */
#define SORT_PRESENT_SETTLE_MS  300u     /* klocek musi leżeć spokojnie przed rozpoznaniem */
#define SORT_GRIP_CHECK_MS      200u     /* po podniesieniu: ile czekać, zanim sprawdzimy rampę */
#define SORT_GRIP_RETRIES       1u       /* ponowne próby chwytu przed alarmem */
#define SORT_SKIP_MOVE_UM       100      /* ruch krótszy niż to jest pomijany */
#define SORT_STATUS_PERIOD_MS   200u

/* ---------------- Ogólne ---------------- */
#define MOTION_TICK_HZ          10000u   /* TIM6: 72 MHz / 72 / 100 */
#define TELEMETRY_PERIOD_MS     50u
#define VERIFY_SETTLE_MS        100u     /* czas na ustanie drgań przed odczytem enkodera */
#define FW_VERSION              "XY-FW 2.3"

/* ---------------- Regulator położenia ---------------- */
#define CTRL_PERIOD_TICKS       10u      /* regulator co 10 ticków TIM6 = 1 kHz */
#ifndef CTRL_DEFAULT_MODE                /* test/: make CFLAGS_EXTRA=-DCTRL_DEFAULT_MODE=CTRL_FFPI */
#define CTRL_DEFAULT_MODE       CTRL_KOR /* po wgraniu; FFPI dopiero po uruchomieniu na sprzęcie */
#endif

#endif
