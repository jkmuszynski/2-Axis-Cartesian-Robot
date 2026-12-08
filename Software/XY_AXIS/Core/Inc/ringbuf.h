/*
 * ringbuf.h - bufor cykliczny bajtów, jeden producent / jeden konsument.
 * Bezpieczny między przerwaniem a pętlą główną bez blokowania przerwań,
 * o ile każda strona tylko pisze albo tylko czyta.
 */
#ifndef RINGBUF_H
#define RINGBUF_H

#include <stdint.h>

typedef struct {
    uint8_t *buf;
    uint16_t size;              /* musi być potęgą 2 */
    volatile uint16_t head;     /* zapisuje producent */
    volatile uint16_t tail;     /* zapisuje konsument */
} RingBuf;

void     ringbuf_init(RingBuf *rb, uint8_t *storage, uint16_t size);
uint16_t ringbuf_used(const RingBuf *rb);
uint16_t ringbuf_free(const RingBuf *rb);
uint16_t ringbuf_write(RingBuf *rb, const uint8_t *data, uint16_t len); /* zwraca ile zapisano */
uint16_t ringbuf_read(RingBuf *rb, uint8_t *out, uint16_t max);          /* zwraca ile odczytano */
void     ringbuf_clear(RingBuf *rb);

#endif
