#include "ringbuf.h"

void ringbuf_init(RingBuf *rb, uint8_t *storage, uint16_t size)
{
    rb->buf = storage;
    rb->size = size;
    rb->head = 0;
    rb->tail = 0;
}

uint16_t ringbuf_used(const RingBuf *rb)
{
    return (uint16_t)((rb->head - rb->tail) & (rb->size - 1u));
}

uint16_t ringbuf_free(const RingBuf *rb)
{
    /* jeden bajt zawsze wolny, żeby odróżnić pełny od pustego */
    return (uint16_t)(rb->size - 1u - ringbuf_used(rb));
}

uint16_t ringbuf_write(RingBuf *rb, const uint8_t *data, uint16_t len)
{
    uint16_t free_space = ringbuf_free(rb);
    if (len > free_space) len = free_space;

    uint16_t head = rb->head;
    for (uint16_t i = 0; i < len; i++) {
        rb->buf[head] = data[i];
        head = (uint16_t)((head + 1u) & (rb->size - 1u));
    }
    rb->head = head;    /* publikacja dopiero po zapisaniu danych */
    return len;
}

uint16_t ringbuf_read(RingBuf *rb, uint8_t *out, uint16_t max)
{
    uint16_t n = ringbuf_used(rb);
    if (n > max) n = max;

    uint16_t tail = rb->tail;
    for (uint16_t i = 0; i < n; i++) {
        out[i] = rb->buf[tail];
        tail = (uint16_t)((tail + 1u) & (rb->size - 1u));
    }
    rb->tail = tail;
    return n;
}

void ringbuf_clear(RingBuf *rb)
{
    rb->tail = rb->head;
}
