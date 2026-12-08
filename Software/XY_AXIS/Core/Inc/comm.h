/*
 * comm.h - transport UART: odbiór do bufora cyklicznego i składanie linii,
 * nadawanie przez kolejkę + DMA (nic się już nie gubi, gdy UART jest zajęty).
 */
#ifndef COMM_H
#define COMM_H

#include <stdint.h>
#include <stdbool.h>

#define COMM_LINE_MAX  96

void comm_init(void);

/* --- wołane z przerwań przez board_*.c --- */
void comm_on_rx(const uint8_t *data, uint16_t len);
void comm_on_tx_complete(void);

/* --- pętla główna --- */
bool comm_get_line(char *out, uint16_t out_size);  /* true = kompletna linia (bez \r\n) */
bool comm_line_overflowed(void);                    /* true raz po odrzuceniu za długiej linii */

/* Odpowiedzi - gwarantowane (czekają w kolejce). */
void comm_printf(const char *fmt, ...);
/* Telemetria - wysyłana tylko, gdy w kolejce jest miejsce (może zostać pominięta). */
bool comm_try_printf(const char *fmt, ...);

void comm_poll(void);   /* uruchamia DMA, jeśli coś czeka */

#endif
