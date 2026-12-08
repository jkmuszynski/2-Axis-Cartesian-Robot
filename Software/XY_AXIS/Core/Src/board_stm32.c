/*
 * board_stm32.c - warstwa sprzętowa dla STM32F3 (Nucleo-F303RE) na HAL.
 *
 * Tylko tutaj są piny, uchwyty HAL i callbacki przerwań. Callbacki nic nie
 * liczą - przekazują zdarzenia do modułów (motion, comm, limits).
 */
#include "main.h"
#include "board.h"
#include "comm.h"
#include "limits.h"
#include "motion.h"

#include <string.h>

/* Uchwyty generowane przez CubeMX w main.c */
extern TIM_HandleTypeDef  htim2;
extern TIM_HandleTypeDef  htim3;
extern TIM_HandleTypeDef  htim6;
extern UART_HandleTypeDef huart2;
extern DMA_HandleTypeDef  hdma_usart2_rx;

/* ---------------- Mapowanie pinów ---------------- */

typedef struct {
    GPIO_TypeDef *step_port; uint16_t step_pin;
    GPIO_TypeDef *dir_port;  uint16_t dir_pin;
    TIM_HandleTypeDef *enc;
} AxisPins;

static const AxisPins k_axis_pins[AXIS_COUNT] = {
    [AXIS_X] = { X_STEP_GPIO_Port, X_STEP_Pin, X_DIR_GPIO_Port, X_DIR_Pin, &htim2 },
    [AXIS_Y] = { Y_STEP_GPIO_Port, Y_STEP_Pin, Y_DIR_GPIO_Port, Y_DIR_Pin, &htim3 },
};

typedef struct {
    GPIO_TypeDef *port; uint16_t pin;
} InputPin;

static const InputPin k_limit_pins[LIM_COUNT] = {
    [LIM_X_MIN]     = { X_MIN_GPIO_Port, X_MIN_Pin },
    [LIM_X_MAX]     = { X_MAX_GPIO_Port, X_MAX_Pin },
    [LIM_Y_MIN]     = { Y_MIN_GPIO_Port, Y_MIN_Pin },
    [LIM_Y_MAX]     = { Y_MAX_GPIO_Port, Y_MAX_Pin },
    [LIM_ESTOP_BTN] = { B1_GPIO_Port,    B1_Pin    },
};

/* Krańcówki i B1 są aktywne niskim stanem (przerwanie na zboczu opadającym). */
#define LIMIT_ACTIVE_STATE  GPIO_PIN_RESET

/* Wyjścia open-drain do TB6600 (wspólna anoda): stan niski = transoptor świeci.
 * Tak jak w starym kodzie: impuls STEP = RESET, kierunek dodatni = RESET. */
#define STEP_ACTIVE_STATE   GPIO_PIN_RESET
#define STEP_IDLE_STATE     GPIO_PIN_SET
#define DIR_POSITIVE_STATE  GPIO_PIN_RESET
#define DIR_NEGATIVE_STATE  GPIO_PIN_SET

/* ---------------- Czujniki sortowania ----------------
 * Piny nadajesz w CubeMX jako GPIO_Input z etykietami SENS_PRESENT i SENS_METAL
 * (dowolne wolne piny 5V-tolerant, np. PA10 = D2; z pull-up, gdy czujnik ma wyjście NPN).
 * Dopóki etykiet nie ma, wejście czyta się jako "nieaktywne".
 * Polaryzację ustawia się w config.c (g_input_cfg), nie tutaj.
 *
 * UWAGA: czujnik indukcyjny 10-30 V w wersji PNP podaje na wyjściu napięcie
 * zasilania - nie podłączać bezpośrednio. Wersja NPN (otwarty kolektor) +
 * pull-up do 3.3 V albo transoptor. */
static bool read_pin(GPIO_TypeDef *port, uint16_t pin)
{
    return HAL_GPIO_ReadPin(port, pin) == GPIO_PIN_SET;
}

bool board_input_raw(InputId id)
{
    if (id >= IN_COUNT) return false;
    /* niepodłączone wejście zwraca poziom oznaczający "nieaktywne" */
    bool level = g_input_cfg[id].active_low != 0;

    switch (id) {
#ifdef SENS_PRESENT_Pin
    case IN_PRESENT: level = read_pin(SENS_PRESENT_GPIO_Port, SENS_PRESENT_Pin); break;
#endif
#ifdef SENS_METAL_Pin
    case IN_METAL:   level = read_pin(SENS_METAL_GPIO_Port, SENS_METAL_Pin); break;
#endif
    default:
        (void)read_pin;
        break;
    }
    return level;
}

/* ---------------- Serwo chwytaka ----------------
 * W CubeMX: wolny timer z kanałem PWM, np. TIM1 CH1 na PA8 (D7 na Nucleo).
 * Prescaler tak, żeby timer liczył 1 MHz (72 MHz -> Prescaler 71),
 * Period 19999 (= 20 ms, 50 Hz). Potem odkomentuj dwie linie poniżej.
 * Serwo zasilaj osobno 5-6 V, masa wspólna z Nucleo; sygnał 3.3 V SG90 akceptuje. */
/* #define GRIP_TIM      htim1 */
/* #define GRIP_CHANNEL  TIM_CHANNEL_1 */

#ifdef GRIP_TIM
extern TIM_HandleTypeDef GRIP_TIM;
static bool s_servo_started;
#endif

void board_servo_us(uint16_t pulse_us)
{
#ifdef GRIP_TIM
    __HAL_TIM_SET_COMPARE(&GRIP_TIM, GRIP_CHANNEL, pulse_us);
    if (pulse_us && !s_servo_started) {
        HAL_TIM_PWM_Start(&GRIP_TIM, GRIP_CHANNEL);
        s_servo_started = true;
    }
#else
    (void)pulse_us;
#endif
}

/* ---------------- Pamięć receptury (flash) ----------------
 * Ostatnia strona 2 kB flash STM32F303RE (512 kB). Program zajmuje ułamek
 * pamięci, ale dla pewności w pliku .ld można zmniejszyć FLASH LENGTH o 2K. */
#define STORE_ADDR  (0x08080000u - FLASH_PAGE_SIZE)

bool board_store_load(void *buf, uint32_t len)
{
    if (len > FLASH_PAGE_SIZE) return false;
    memcpy(buf, (const void *)STORE_ADDR, len);
    return true;
}

bool board_store_save(const void *buf, uint32_t len)
{
    if (len > FLASH_PAGE_SIZE) return false;

    HAL_FLASH_Unlock();
    FLASH_EraseInitTypeDef er = {
        .TypeErase   = FLASH_TYPEERASE_PAGES,
        .PageAddress = STORE_ADDR,
        .NbPages     = 1,
    };
    uint32_t page_err = 0;
    bool ok = HAL_FLASHEx_Erase(&er, &page_err) == HAL_OK;

    const uint8_t *p = buf;
    for (uint32_t off = 0; ok && off < len; off += 2) {
        uint16_t half = p[off];
        if (off + 1 < len) half |= (uint16_t)(p[off + 1] << 8);
        ok = HAL_FLASH_Program(FLASH_TYPEPROGRAM_HALFWORD, STORE_ADDR + off, half) == HAL_OK;
    }
    HAL_FLASH_Lock();
    return ok && memcmp((const void *)STORE_ADDR, buf, len) == 0;
}

/* ---------------- UART RX (DMA + IDLE) ---------------- */

#define UART_RX_DMA_SIZE 64u
static uint8_t  s_rx_dma[UART_RX_DMA_SIZE];
static uint16_t s_rx_old;

static bool rx_dma_circular(void)
{
    return hdma_usart2_rx.Init.Mode == DMA_CIRCULAR;
}

static void uart_rx_start(void)
{
    s_rx_old = 0;
    HAL_UARTEx_ReceiveToIdle_DMA(&huart2, s_rx_dma, UART_RX_DMA_SIZE);
    if (!rx_dma_circular()) {
        /* w trybie Normal zdarzenie "połowa bufora" tylko przeszkadza */
        __HAL_DMA_DISABLE_IT(&hdma_usart2_rx, DMA_IT_HT);
    }
}

void HAL_UARTEx_RxEventCallback(UART_HandleTypeDef *huart, uint16_t pos)
{
    if (huart->Instance != USART2) return;

    if (rx_dma_circular()) {
        /* Zalecane: DMA RX w trybie Circular. Odbiór nigdy się nie zatrzymuje,
         * czytamy tylko to, co przybyło od ostatniego razu. */
        if (pos != s_rx_old) {
            if (pos > s_rx_old) {
                comm_on_rx(&s_rx_dma[s_rx_old], (uint16_t)(pos - s_rx_old));
            } else {
                comm_on_rx(&s_rx_dma[s_rx_old], (uint16_t)(UART_RX_DMA_SIZE - s_rx_old));
                comm_on_rx(&s_rx_dma[0], pos);
            }
        }
        s_rx_old = (pos >= UART_RX_DMA_SIZE) ? 0 : pos;
    } else {
        /* Tryb Normal (jak w starym projekcie): skopiuj i uruchom ponownie. */
        comm_on_rx(s_rx_dma, pos);
        uart_rx_start();
    }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance != USART2) return;
    /* Overrun/szum/ramka - HAL przerywa odbiór. Bez restartu robot "głuchnie". */
    HAL_UART_AbortReceive(huart);
    uart_rx_start();
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance != USART2) return;
    comm_on_tx_complete();
}

/* ---------------- Przerwania timera i EXTI ---------------- */

void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)
{
    if (htim->Instance == TIM6) {
        motion_tick();
    }
}

void HAL_GPIO_EXTI_Callback(uint16_t GPIO_Pin)
{
    for (int i = 0; i < LIM_COUNT; i++) {
        if (k_limit_pins[i].pin == GPIO_Pin) {
            limits_on_edge((LimitId)i);
            return;
        }
    }
}

/* ---------------- API board.h ---------------- */

void board_init(void)
{
    for (int i = 0; i < AXIS_COUNT; i++) {
        HAL_GPIO_WritePin(k_axis_pins[i].step_port, k_axis_pins[i].step_pin, STEP_IDLE_STATE);
        HAL_TIM_Encoder_Start(k_axis_pins[i].enc, TIM_CHANNEL_ALL);
    }
    uart_rx_start();
    HAL_TIM_Base_Start_IT(&htim6);
}

uint32_t board_millis(void)
{
    return HAL_GetTick();
}

void board_step(AxisId ax, bool active)
{
    HAL_GPIO_WritePin(k_axis_pins[ax].step_port, k_axis_pins[ax].step_pin,
                      active ? STEP_ACTIVE_STATE : STEP_IDLE_STATE);
}

void board_dir(AxisId ax, bool positive)
{
    HAL_GPIO_WritePin(k_axis_pins[ax].dir_port, k_axis_pins[ax].dir_pin,
                      positive ? DIR_POSITIVE_STATE : DIR_NEGATIVE_STATE);
}

uint16_t board_encoder_raw(AxisId ax)
{
    return (uint16_t)__HAL_TIM_GET_COUNTER(k_axis_pins[ax].enc);
}

bool board_limit_active(LimitId id)
{
    return HAL_GPIO_ReadPin(k_limit_pins[id].port, k_limit_pins[id].pin) == LIMIT_ACTIVE_STATE;
}

bool board_uart_tx_start(const uint8_t *buf, uint16_t len)
{
    return HAL_UART_Transmit_DMA(&huart2, (uint8_t *)buf, len) == HAL_OK;
}

void board_led_toggle(void)
{
    HAL_GPIO_TogglePin(LD2_GPIO_Port, LD2_Pin);
}

uint32_t board_enter_critical(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    return primask;
}

void board_exit_critical(uint32_t state)
{
    if (!state) __enable_irq();
}
