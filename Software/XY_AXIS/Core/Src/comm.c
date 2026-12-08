#include "comm.h"
#include "ringbuf.h"
#include "board.h"

#include <stdarg.h>
#include <stdio.h>

#define RX_RING_SIZE  256u
#define TX_RING_SIZE  1024u
#define TX_DMA_CHUNK  128u

static uint8_t s_rx_storage[RX_RING_SIZE];
static uint8_t s_tx_storage[TX_RING_SIZE];
static RingBuf s_rx;
static RingBuf s_tx;

static uint8_t s_tx_dma[TX_DMA_CHUNK];
static volatile uint8_t s_tx_busy;

static char     s_line[COMM_LINE_MAX];
static uint16_t s_line_len;
static bool     s_discarding;
static bool     s_overflow_flag;

void comm_init(void)
{
    ringbuf_init(&s_rx, s_rx_storage, RX_RING_SIZE);
    ringbuf_init(&s_tx, s_tx_storage, TX_RING_SIZE);
    s_tx_busy = 0;
    s_line_len = 0;
    s_discarding = false;
    s_overflow_flag = false;
}

/* ---------------- odbiór ---------------- */

void comm_on_rx(const uint8_t *data, uint16_t len)
{
    ringbuf_write(&s_rx, data, len);   /* przy przepełnieniu nadmiar przepada */
}

bool comm_get_line(char *out, uint16_t out_size)
{
    uint8_t c;
    while (ringbuf_read(&s_rx, &c, 1)) {
        if (c == '\n' || c == '\r') {
            if (s_discarding) {
                s_discarding = false;
                s_line_len = 0;
                s_overflow_flag = true;
                continue;
            }
            if (s_line_len == 0) continue;       /* pusta linia / \r\n */

            uint16_t n = (s_line_len < out_size - 1u) ? s_line_len : (uint16_t)(out_size - 1u);
            for (uint16_t i = 0; i < n; i++) out[i] = s_line[i];
            out[n] = '\0';
            s_line_len = 0;
            return true;
        }

        if (s_discarding) continue;
        if (s_line_len >= COMM_LINE_MAX - 1u) {
            s_discarding = true;                  /* za długa linia - wyrzuć do końca */
            continue;
        }
        s_line[s_line_len++] = (char)c;
    }
    return false;
}

bool comm_line_overflowed(void)
{
    bool f = s_overflow_flag;
    s_overflow_flag = false;
    return f;
}

/* ---------------- nadawanie ---------------- */

/* Wołane z przerwania TxCplt albo z pętli głównej w sekcji krytycznej. */
static void tx_kick_locked(void)
{
    if (s_tx_busy) return;
    uint16_t n = ringbuf_read(&s_tx, s_tx_dma, TX_DMA_CHUNK);
    if (n == 0) return;
    s_tx_busy = 1;
    if (!board_uart_tx_start(s_tx_dma, n)) {
        s_tx_busy = 0;      /* nie powinno się zdarzyć - stan UART pilnujemy sami */
    }
}

void comm_on_tx_complete(void)
{
    s_tx_busy = 0;
    tx_kick_locked();
}

void comm_poll(void)
{
    uint32_t cs = board_enter_critical();
    tx_kick_locked();
    board_exit_critical(cs);
}

static bool vqueue(bool must, const char *fmt, va_list ap)
{
    char tmp[128];
    int n = vsnprintf(tmp, sizeof tmp, fmt, ap);
    if (n <= 0) return false;
    if (n > (int)sizeof tmp - 2) n = (int)sizeof tmp - 2;
    tmp[n++] = '\n';

    if (!must && ringbuf_free(&s_tx) < (uint16_t)n) return false;

    /* Odpowiedź musi wyjść: jeśli kolejka pełna, czekamy aż DMA ją opróżni.
     * Przy 1 kB kolejki i 115200 bd to w praktyce się nie zdarza. */
    while (ringbuf_free(&s_tx) < (uint16_t)n) {
        comm_poll();
    }
    ringbuf_write(&s_tx, (const uint8_t *)tmp, (uint16_t)n);
    comm_poll();
    return true;
}

void comm_printf(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vqueue(true, fmt, ap);
    va_end(ap);
}

bool comm_try_printf(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    bool ok = vqueue(false, fmt, ap);
    va_end(ap);
    return ok;
}
