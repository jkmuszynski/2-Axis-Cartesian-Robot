/*
 * datalog.h - rejestracja przebiegów ruchu jednej osi (komendy LOG, DUMP).
 *
 * LOG X|Y <dziel_ms> uzbraja zapis NASTĘPNEGO ruchu MOVE/JOG/sortera tej osi,
 * w każdym trybie CTRL (też OL/KOR - do porównań i identyfikacji). Próbki zapisuje
 * poscontrol_tick() (przerwanie, 1 kHz) co dziel_ms ms, od startu ruchu do jego
 * końca albo zapełnienia bufora. DUMP wysyła je z pętli głównej:
 *     L <t_ms> <r_um> <y_um> <u_kroki_s> <flagi>
 *     ...
 *     #id OK DUMP <n> <dziel_ms> <oś> <tryb>
 * Linia L idzie przez comm_try_printf i indeks rośnie tylko po udanym wysłaniu,
 * więc nic nie ginie, a telemetria nie jest blokowana.
 */
#ifndef DATALOG_H
#define DATALOG_H

#include <stdint.h>
#include <stdbool.h>
#include "config.h"

#ifndef LOG_SAMPLES
#define LOG_SAMPLES 3000u        /* 12 B na próbkę = 36 kB RAM */
#endif

#define LOGF_REF_DONE   0x01u    /* referencja skończona */
#define LOGF_SAT        0x02u    /* korekta w nasyceniu */
#define LOGF_LOSS       0x04u    /* wstrzyknięte zgubione kroki (LOSE) */

void     datalog_init(void);

/* pętla główna */
bool     datalog_arm(AxisId ax, uint16_t div_ms, uint8_t mode);   /* false = trwa zapis/zrzut */
void     datalog_disarm(void);
bool     datalog_busy(void);                          /* zapis albo zrzut w toku */
bool     datalog_recording(void);
bool     datalog_start_dump(uint16_t id);             /* false = zapis w toku albo zrzut już trwa */
void     datalog_update(void);                        /* wysyła linie DUMP */
uint16_t datalog_count(void);

/* kontekst ruchu (poscontrol) */
void     datalog_begin(AxisId ax, uint8_t mode);      /* start ruchu: jeśli uzbrojony dla osi */
void     datalog_sample(AxisId ax, float r_steps, int32_t y_cnt, float u, uint16_t flags, bool force);
void     datalog_end(AxisId ax);                      /* koniec ruchu */

#endif
