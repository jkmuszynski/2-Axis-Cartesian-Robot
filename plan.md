# plan.md – implementacja regulatora położenia FF+PI w firmware STM32

Firmware: `Software/XY_AXIS` (XY-FW 2.2 → **2.3**). Wersja planu: 2026-12-07.
Uzasadnienie i nastawy: `inzynierka/07_Sterowanie_JM/obliczenia/symulacja_regulatora.py` i `wyniki_symulacji.md`.

---

## Stan realizacji (2026-12-08)

Etapy 1–9 zrobione na gałęzi `feature/regulator` (340 testów symulatora, 0 FAIL). Etap 10 (sprzęt) czeka.
Build w STM32CubeIDE **nie był jeszcze sprawdzony** (brak arm-none-eabi-gcc w środowisku, w którym powstał kod).

Odstępstwa od planu (świadome):
- **LOSE** nie przesuwa licznika `pos`, tylko **pomija N następnych impulsów** (`motion_inject_loss`). Przesunięcie `pos`
  w trybie OPEN nic by nie dało: liczbę impulsów wyznacza referencja (`steps_done`), nie `pos`.
- **Anti-windup** liczony względem rzeczywistego zakresu korekty: ±`fb_limit` i zapas do 5000 kroków/s (`|v_ref + u| ≤ 5000`).
  Z samym `fb_limit` oś Y przy 100% (już na granicy generatora) nawijała całkę i przejeżdżała cel (+0,45 s).
- **Po końcu referencji całka jest zerowana**, dojazd robi P (obiekt całkujący – silnik krokowy). Wcześniej wolne
  „odwijanie” całki przedłużało dojazd o ~0,4 s.
- `poscontrol_on_start()` wołane **po** `motion_start()` (ruch zerowej długości nie uruchamia logu/LOSE); stan regulatora
  osi, która nie jest regulowana, jest zerowany w każdym `poscontrol_tick()`.
- Linia `L` ma piąte pole `flagi`. Nowy kod błędu `ERR FULL` (LOSE, 4 zdarzenia).
- Etapy 6 i 7 w jednym commicie (wspólne śledzenie ruchu w `poscontrol.c`).
- Commit bazy na `main` objął cały niezacommitowany refaktor 2.2 (nie tylko zmiany CubeMX); `Debug/` i kopie KiCada poza repo.

---

## 0. Cel i zasady

**Cel:** w trakcie ruchu MOVE/JOG/sortera położenie osi jest regulowane na bieżąco:

```
f_cmd(t) = v_ref(t) + Kp·e(t) + Ki·∫e dt        e = r(t) − y(t)   [kroki]
           └ profil trapezowy ┘  └ korekta z enkodera, co 1 ms ┘
```

Strategię da się przełączać komendą, żeby porównać je w badaniach na tych samych ruchach:

| tryb | w trakcie ruchu | po ruchu (VERIFY) |
|---|---|---|
| `OL`   | sterowanie otwarte | tylko pomiar, **bez** korekt |
| `KOR`  | sterowanie otwarte | korekty jak w 2.2 (zachowanie obecne) |
| `FFP`  | v_ref + Kp·e | korekty jako zabezpieczenie |
| `FFPI` | v_ref + Kp·e + Ki·∫e | korekty jako zabezpieczenie |

**Zasady:**
1. `OL` i `KOR` mają dawać **identyczne impulsy** jak dziś (ten sam generator). Istniejące testy (`test/`, ponad 200) muszą przechodzić po każdym etapie.
2. Bazowanie, kalibracja (`HOME`, `CAL`) i tryb serwisowy (`TMOVE`) **zawsze** w układzie otwartym. Przy złym enkoderze lub krańcówkach nie może dojść do „ucieczki" osi.
3. Tylko `board_stm32.c` zna HAL. Nowy kod idzie przez `board.h`, więc działa też w symulatorze.
4. Każdy etap = osobny commit na gałęzi `feature/regulator`, po każdym `make` w `test/` i build w CubeIDE bez ostrzeżeń.
5. Domyślny tryb po wgraniu: `KOR`. Na `FFPI` przełączamy dopiero po uruchomieniu na sprzęcie (etap 10).

**Przed startem:** w repo są niezacommitowane zmiany (CubeMX: `main.c`, `.cproject`, `stm32f3xx_it.c`…, usunięty `GUI/XY.py`). Najpierw je przejrzeć i zacommitować na `main`, potem `git checkout -b feature/regulator`.

---

## 1. Stan wyjściowy (co jest w kodzie)

| plik | dziś |
|---|---|
| `motion.c` | DDA Q24 w przerwaniu TIM6 10 kHz, stałe przyspieszenie, **jeden kierunek na ruch**, `pos` = wysłane kroki, `RATE_LIMIT` = 0,5 kroku/tick (5 kHz), impuls 1 tick, `DIR_SETUP_TICKS` = 2 |
| `encoder.c` | `encoder_update()` tylko z pętli głównej (`robot_update`, `update_verify`, `service.c` ×2, wewnątrz `encoder_set`) |
| `robot.c` | MOVING → VERIFY (100 ms) → korekta = nowy ruch do tego samego celu, maks. `max_corrections`, potem `ALARM POSITION_x`; `resync_motor()` przed każdym ruchem |
| `config.h/.c` | `g_axis_cfg` jest `const` (we flash), nie ma parametrów regulatora |
| `limits.c` | EXTI tylko zatrzymuje (`motion_halt`) i ustawia flagę, alarm zgłasza pętla główna. **Ten sam wzorzec stosujemy dla błędu nadążania.** |
| `test/board_sim.c` | mechanika bez dynamiki: `pos_um` zmienia się o krok, `lose_steps`, `stalled`, `enc_flip`, `max_sps`, `min_pulse_gap` |
| RAM | używane ok. 3 kB z 64 kB → jest miejsce na bufor logu (36 kB) |
| FPU | włączone (`-mfpu=fpv4-sp-d16 -mfloat-abi=hard`) → `float` w przerwaniu jest w porządku |

---

## 2. Architektura docelowa

```
TIM6 10 kHz  ──► motion_tick()
                   ├─ encoder_update()                 (każdy tick: 2 odczyty CNT)
                   ├─ co 10. tick: poscontrol_tick()    (1 kHz)
                   │     dla osi w trybie zamkniętym:
                   │       r = motion_ref_steps(ax)   y = enc·cal_steps/cal_counts
                   │       e → strefa nieczułości → P(+I) → nasycenie, ograniczenie narastania
                   │       motion_set_correction(ax, u)        [kroki/s, ze znakiem]
                   │       |e| > follow_err → motion_halt + flaga FOLLOW
                   │       referencja skończona i |e| ≤ strefa przez settle_ms → motion_finish(ax)
                   │       zapis próbki do datalog (jeśli uzbrojony)
                   └─ axis_tick() dla X, Y
                         referencja: dotychczasowy DDA z rampą → r (kroki)
                         OPEN:   przepełnienie referencji = impuls (jak dziś)
                         CLOSED: osobny DDA silnika z prędkością v_ref·dir + u (ze znakiem)
Pętla główna:  robot_update()  → sprawdza poscontrol_fault(ax) → ALARM FOLLOW_X / FOLLOW_Y
               datalog_update()→ wysyła linie DUMP, gdy jest miejsce w kolejce TX
```

Nowe pliki: `poscontrol.c/.h` (prawo sterowania, tryby, nastawy w RAM), `datalog.c/.h` (bufor próbek i zrzut).

---

## 3. Etapy

### Etap 1. Enkoder odczytywany w przerwaniu
**Pliki:** `encoder.c/.h`, `motion.c`, `robot.c`, `service.c`
- `motion_tick()`: na początku `encoder_update();`.
- Usunąć wywołania `encoder_update()` z `robot.c` (linie ~250, ~427, ~667) i `service.c` (~44, ~95).
- `encoder_set()`: zamiast `encoder_update()` w środku → sekcja krytyczna:
  ```c
  void encoder_set(AxisId ax, int32_t value) {
      uint32_t cs = board_enter_critical();
      s_last[ax]  = board_encoder_raw(ax);
      s_count[ax] = value;
      board_exit_critical(cs);
  }
  ```
- `s_count` → `volatile int32_t` (odczyt 32-bit z pętli głównej jest atomowy na Cortex-M4).
- Poprawić komentarz w `encoder.h` (teraz: aktualizacja w przerwaniu 10 kHz, warunek |Δ| < 32768 na 100 µs, zapas ogromny).

**Testy:** wszystkie istniejące przechodzą bez zmian.
**Gotowe, gdy:** `make` zielone, build bez ostrzeżeń, na sprzęcie telemetria i `CAL` jak przed zmianą.

---

### Etap 2. `motion.c`: referencja oddzielona od silnika (bez zmiany zachowania)
**Pliki:** `motion.c/.h`, `robot.c`, `service.c`

Struktura osi (szkic):
```c
typedef enum { MOTION_OPEN = 0, MOTION_CLOSED } MotionLoop;

typedef struct {
    volatile uint8_t active;        /* ruch trwa (referencja albo dojazd w CLOSED) */
    volatile uint8_t ref_running;   /* referencja jeszcze się zmienia */
    volatile uint8_t halt_req;
    int8_t   dir;                   /* kierunek referencji */
    uint8_t  loop;                  /* MotionLoop */

    /* --- referencja: DOTYCHCZASOWY generator (bez zmian w logice rampy) --- */
    uint32_t steps_total, steps_done, ramp_steps;
    uint32_t rate, rate_max, rate_min, accel, phase;   /* Q24 */
    volatile int32_t ref;           /* r w krokach (część całkowita) */

    /* --- silnik --- */
    volatile int32_t pos;           /* wysłane kroki (jak dziś) */
    uint32_t mphase;                /* akumulator DDA silnika, Q24 (tylko CLOSED) */
    int8_t   mdir;                  /* aktualny stan pinu DIR: -1/+1 */
    volatile int32_t u_q24;         /* korekta z regulatora, kroki/tick Q24, ze znakiem */
    uint8_t  pulse_on, setup_ticks;
} Axis;
```

`axis_tick()`:
1. Koniec impulsu, `halt_req`, `setup_ticks` jak dziś.
2. Referencja (gdy `ref_running`): **dokładnie dzisiejsza rampa**. Na przepełnieniu `phase`:
   - `ref += dir; steps_done++` (i `ramp_steps++` przy rozpędzaniu),
   - `OPEN`: dodatkowo **impuls** jak dziś (`board_step`, `pos += dir`, `pulse_on = 1`),
   - `steps_done >= steps_total` → `ref_running = 0`; w `OPEN` także `active = 0`.
3. `CLOSED` (dopóki `active`):
   ```c
   int32_t ff  = a->ref_running ? (int32_t)a->rate * a->dir : 0;   /* rate z tego ticku */
   int32_t cmd = ff + a->u_q24;
   cmd = clamp(cmd, -RATE_LIMIT, RATE_LIMIT);
   int8_t want = (cmd > 0) - (cmd < 0);
   if (want != 0 && want != a->mdir) {          /* zmiana kierunku w trakcie ruchu */
       board_dir(ax, (want > 0) ^ (g_axis_cfg[ax].dir_invert != 0));
       a->mdir = want; a->mphase = 0; a->setup_ticks = DIR_SETUP_TICKS;
       return;                                   /* referencja w tym ticku już policzona */
   }
   a->mphase += (uint32_t)abs(cmd);
   if (a->mphase >= Q24_ONE && !a->pulse_on) {
       a->mphase -= Q24_ONE;
       board_step(ax, true); a->pulse_on = 1; a->pos += a->mdir;
   }
   ```
   Uwaga: `setup_ticks` przy zmianie kierunku blokuje tylko silnik, nie referencję. Trzeba to rozdzielić: `ref_setup_ticks` (start ruchu, jak dziś) i `mot_setup_ticks`.
4. Koniec ruchu w `CLOSED` **nie** następuje w `axis_tick`, tylko przez `motion_finish(ax)` z regulatora (etap 4).

Nowe/zmienione API (`motion.h`):
```c
void    motion_start(AxisId ax, int32_t target_steps, uint32_t speed,
                     uint32_t start_speed, uint32_t accel, MotionLoop loop);
float   motion_ref_steps(AxisId ax);        /* ref + dir·phase/2^24 – tylko z przerwania */
bool    motion_ref_running(AxisId ax);
bool    motion_is_closed(AxisId ax);
void    motion_set_correction(AxisId ax, float steps_per_s);   /* tylko z przerwania */
void    motion_finish(AxisId ax);           /* koniec ruchu CLOSED */
void    motion_inject_loss(AxisId ax, int32_t steps);          /* etap 7 */
```
- `motion_start`: `ref = pos` (po `resync_motor`), `mdir = dir`, `mphase = 0`, `u_q24 = 0`, `ref_running = active = 1`.
- `motion_halt`: zatrzymuje referencję i silnik, zeruje `u_q24`.
- Wywołania: `robot.c` homing/kalibracja i `service.c` → `MOTION_OPEN`. `start_axis_move()` → `poscontrol_loop_for_moves()` (w tym etapie zawsze `MOTION_OPEN`).

**Testy:** wszystkie istniejące przechodzą. Dodać `test_open_loop_unchanged`: przed zmianą zapisać (z obecnego kodu) liczbę ticków od `MOVE` do `DONE` i `min_pulse_gap` dla 3 ruchów, po zmianie porównać – muszą być identyczne.

---

### Etap 3. Moduł `poscontrol` – prawo sterowania i tryby
**Pliki:** nowe `poscontrol.c/.h`, `motion.c` (wywołanie co 10 ticków), `config.h/.c`, `test/Makefile` (dopisać nowe pliki do `FW_SRC`)

Parametry w `AxisConfig` (wartości domyślne, kopiowane do RAM przy starcie):

| pole | X | Y | opis |
|---|---|---|---|
| `kp` | 20 | 20 | 1/s |
| `ki` | 80 | 80 | 1/s² |
| `fb_limit` | 1500 | 1500 | maks. |korekta| [kroki/s] |
| `fb_slew` | 15000 | 30000 | maks. narastanie korekty [kroki/s²] (= `accel`) |
| `deadband_counts` | 1 | 1 | strefa nieczułości [impulsy] |
| `follow_err_um` | 5000 | 2000 | błąd nadążania → alarm |
| `settle_ms` | 50 | 50 | czas w strefie po końcu referencji |
| `settle_timeout_ms` | 500 | 500 | potem i tak kończymy, decyduje VERIFY |

Oraz w `config.h`: `#define CTRL_PERIOD_TICKS 10u` (1 kHz), `#define CTRL_DEFAULT_MODE CTRL_KOR`.

`poscontrol.h`:
```c
typedef enum { CTRL_OL = 0, CTRL_KOR, CTRL_FFP, CTRL_FFPI } CtrlMode;
void        poscontrol_init(void);
void        poscontrol_tick(void);                 /* z motion_tick, co CTRL_PERIOD_TICKS */
void        poscontrol_on_start(AxisId ax);        /* zerowanie całki, liczników */
CtrlMode    poscontrol_mode(void);
bool        poscontrol_set_mode(CtrlMode m);       /* tylko gdy wszystko stoi */
MotionLoop  poscontrol_loop_for_moves(void);       /* FFP/FFPI → CLOSED */
bool        poscontrol_set_gains(AxisId ax, int32_t kp, int32_t ki, int32_t fb_limit);
void        poscontrol_get_gains(AxisId ax, int32_t *kp, int32_t *ki, int32_t *fb_limit);
bool        poscontrol_fault(AxisId ax);           /* odczyt i kasowanie flagi FOLLOW */
const char *poscontrol_mode_name(CtrlMode m);
```

`poscontrol_tick()` (szkic, dla każdej osi z `motion_is_closed(ax) && motion_busy(ax)`):
```c
const float TS = 0.001f;
float k_sc = (float)c->cal_steps / (float)c->cal_counts;      /* kroki na impuls */
float r = motion_ref_steps(ax);
float y = (float)encoder_count(ax) * k_sc;
float e = r - y;

if (fabsf(e) * um_per_step > c->follow_err_um) {               /* ucieczka / zły enkoder */
    motion_halt(ax); s_fault[ax] = 1; return;
}
float e_c = (fabsf(e) <= P->deadband_counts * k_sc) ? 0.0f : e;

float u = P->kp * e_c;
if (mode == CTRL_FFPI) {
    float u_try = u + P->ki * (s_I[ax] + e_c * TS);
    if (fabsf(u_try) < P->fb_limit) s_I[ax] += e_c * TS;      /* anti-windup: całkowanie warunkowe */
    u += P->ki * s_I[ax];
}
u = clampf(u, -P->fb_limit, P->fb_limit);
float du = P->fb_slew * TS;                                    /* ograniczenie narastania */
u = clampf(u, s_u[ax] - du, s_u[ax] + du);
s_u[ax] = u;
motion_set_correction(ax, u);                                  /* → u_q24 = u·2^24/10000 */
```
- Opóźnienie 1 próbki z modelu jest automatyczne: korekta działa od następnego ticku.
- Pozycja startowa: `resync_motor()` ustawia `pos` z enkodera, a `ref = pos`, więc na starcie e ≈ błąd zaokrąglenia (< 1 krok, mieści się w strefie).

**Testy (nowe w `test_main.c`):**
- `test_ctrl_modes`: dla OL, KOR, FFP, FFPI: `MOVE 300000 150000` → `DONE`, pozycja w tolerancji, w FFP/FFPI **zero korekt VERIFY** (`robot_last_corrections()`).
- `test_ctrl_homing_open`: w FFPI `HOME` i `CAL` działają, także przy `enc_flip = true` (bo jadą w OPEN).

---

### Etap 4. Koniec ruchu, VERIFY i alarm błędu nadążania
**Pliki:** `poscontrol.c`, `robot.c`
- W `poscontrol_tick()`: gdy `!motion_ref_running(ax)`, licz czas z |e| ≤ strefa. Po `settle_ms` → `motion_finish(ax)`, `s_u = s_I = 0`. Po `settle_timeout_ms` od końca referencji → `motion_finish(ax)` (VERIFY zdecyduje).
- `robot.c / update_verify()`:
  - `CTRL_OL`: pomiar bez korekt (traktować jak w tolerancji, `DONE` z pozycją z enkodera),
  - pozostałe tryby: jak dziś (w FFP/FFPI korekta zwykle niepotrzebna, ale zostaje jako zabezpieczenie),
  - zapamiętać `R.last_corr[ax] = R.attempts[ax]` → `robot_last_corrections(ax)`.
- `robot_update()`: na początku
  ```c
  for (ax...) if (poscontrol_fault(ax)) { raise_alarm(axis_alarm("FOLLOW", ax)); break; }
  ```
- `raise_alarm()` / `STOP` / `ESTOP`: `motion_halt_all()` już jest, zeruje też korektę.

**Testy:**
- `test_ctrl_lost_steps`: FFPI, w trakcie `MOVE` (po 300 ms) `g_sim[X].lose_steps = 32`, `g_sim[Y].lose_steps = 64` → `DONE`, |pos − cel| ≤ tolerancja, **0 korekt VERIFY**, czas do `DONE` ≤ czas tego samego ruchu w KOR bez zakłóceń + 300 ms.
- `test_ctrl_follow_alarm`: FFPI, `g_sim[X].enc_flip = true` → `ALARM FOLLOW_X` i `#id FAIL FOLLOW_X`, oś nie przejechała więcej niż `follow_err_um` + 2 mm.
- `test_ctrl_stalled`: FFPI, `stalled = true` → `ALARM FOLLOW_X` (zamiast 3 korekt).
- `test_ctrl_reversal`: FFPI, duża strata (`lose_steps = 300`) pod koniec ruchu → regulator musi zawrócić. Sprawdzić `min_pulse_gap ≥ 2` i nowy licznik w symulatorze: odstęp `board_dir` → pierwszy impuls ≥ `DIR_SETUP_TICKS` (dopisać w `board_sim.c`: `last_dir_tick`, `min_dir_to_step`).
- Istniejące: `test_correction` (KOR) bez zmian.

---

### Etap 5. Komendy `CTRL` i `GAINS` (protokół 2.3)
**Pliki:** `protocol.c/.h`, `robot.c` (albo nowy handler w `poscontrol.c`), `docs/PROTOCOL.md`, `config.h` (`FW_VERSION "XY-FW 2.3"`)

| komenda | kiedy | odpowiedź |
|---|---|---|
| `CTRL` | zawsze | `#id OK <tryb> <korekty_X> <korekty_Y>` (korekty z ostatniego ruchu) |
| `CTRL OL\|KOR\|FFP\|FFPI` | robot stoi, sorter nie pracuje | `#id OK <tryb>` / `ERR BUSY` / `ERR ARGS` |
| `GAINS` | zawsze | `#id OK X <kp> <ki> <fb_limit> Y <kp> <ki> <fb_limit>` |
| `GAINS X\|Y kp ki [fb_limit]` | robot stoi | `#id OK` / `ERR ARGS` (zakresy: kp 0–500, ki 0–20000, fb 0–5000) |

- Parser: wpis w tabeli wzorem `JOG` (oś) i `RULE` (słowo).
- Nowy alarm w tabeli `PROTOCOL.md`: `FOLLOW_X` / `FOLLOW_Y` – błąd nadążania większy niż `follow_err_um` (zły enkoder, zablokowana oś, za duże wzmocnienie).
- Nastawy są w RAM (po restarcie wracają domyślne z `config.c`). Zapis do flash nie jest potrzebny – docelowe wartości wpisuje się do `config.c`.

**Testy:** `test_ctrl_commands`: poprawne i błędne argumenty, `ERR BUSY` w trakcie ruchu i sortowania, odczyt po zapisie.

---

### Etap 6. Rejestracja przebiegów (`LOG` / `DUMP`)
**Pliki:** nowe `datalog.c/.h`, `poscontrol.c` (zapis próbki), `app.c` (`datalog_update()` w pętli), `protocol.c`

- Bufor: `#define LOG_SAMPLES 3000`, próbka 12 B:
  ```c
  typedef struct { int32_t r_q4; int32_t y_cnt; int16_t u; uint16_t flags; } LogSample;  /* r w 1/16 kroku */
  ```
  (36 kB RAM; jeśli linker zgłosi brak miejsca → 2000).
- `LOG X|Y <dziel_ms>`: uzbraja zapis **następnego ruchu** tej osi (od `motion_start` do `motion_finish` / zapełnienia), co `dziel_ms` ms. Działa w każdym trybie (też OL/KOR – do porównań i identyfikacji). `LOG OFF` rozbraja.
- Zapis w `poscontrol_tick()` (w trybie OPEN też liczyć `r`, `y`, `u = 0`).
- `DUMP`: `datalog_update()` w pętli głównej wysyła po kolei
  `L <t_ms> <r_um> <y_um> <u_kroki_s>` przez `comm_try_printf` (indeks rośnie tylko po udanym wysłaniu, więc nic nie ginie, a telemetria nie jest blokowana), na końcu `#id OK DUMP <n> <dziel_ms> <oś> <tryb>`. Przeliczenie na µm w pętli głównej (`robot_counts_to_um`, r przez `cal_um/cal_steps`).
- `flags`: bit 0 – referencja skończona, bit 1 – nasycenie korekty, bit 2 – zakłócenie wstrzyknięte (etap 7).

**Testy:** `test_datalog`: `LOG X 1` → `MOVE` → `DUMP` → liczba linii = czas ruchu w ms (±5), r monotoniczne, ostatnie r = cel, `#id OK DUMP`.

---

### Etap 7. Wstrzykiwanie zgubionych kroków (`LOSE`)
**Pliki:** `motion.c` (`motion_inject_loss`), `protocol.c`, `robot.c`

- `LOSE X|Y <kroki> <po_ms>`: przy następnym ruchu osi, `po_ms` ms od startu, licznik `pos` zostaje przesunięty o `kroki` w kierunku ruchu **bez wysłania impulsów**. Dla sterownika i enkodera wygląda to dokładnie jak zgubione kroki, a sprzęt jest bezpieczny. Maks. 4 zaplanowane zdarzenia na oś.
- Zalecane wartości: 4 pełne kroki = X 32, Y 64 mikrokroków.
- Dozwolone tylko, gdy robot stoi (planowanie), zdarzenie wykonuje przerwanie.

**Testy:** `test_lose_cmd`: OL + `LOSE X 32 300` → błąd końcowy ≈ 32 kroki (≈0,96 mm); FFPI + to samo → w tolerancji, 0 korekt.

---

### Etap 8. Symulator i dokumentacja
- `test/board_sim.c`: liczniki `min_dir_to_step` (etap 4). Opcjonalnie prosta dynamika wirnika (II rząd, jak w `symulacja_regulatora.py`), żeby testy łapały oscylacje – nie jest konieczna do testów logiki.
- `test/xy_sim.c`: bez zmian (ten sam firmware).
- `docs/FIRMWARE.md`: sekcja „Regulator położenia" (tryby, parametry, uruchomienie), lista plików + `poscontrol.c`, `datalog.c`.
- `docs/PROTOCOL.md`: wersja 2.3, komendy `CTRL`, `GAINS`, `LOG`, `DUMP`, `LOSE`, alarm `FOLLOW_x`.

---

### Etap 9. Aplikacja (GUI)
**Pliki:** `GUI/xygui/messages.py`, `GUI/xygui/robot.py`, nowy panel albo skrypt
- `messages.py`: teksty dla `FOLLOW_X/Y` („oś nie nadąża za zadaną pozycją – sprawdź enkoder i nastawy") i `ERR` nowych komend.
- `robot.py`: obsługa linii `L ...` (nie traktować jako nieznanych).
- Zakładka „Badania" (albo osobny skrypt `GUI/tools/badania.py`, prostszy): wybór trybu, nastawy, `LOSE`, ruch testowy, `LOG` + `DUMP` → CSV `RRRR-MM-DD_HHMM_<oś>_<tryb>.csv` z kolumnami `t_ms, r_um, y_um, e_um, u`.
- Skrypt wykresów i wskaźników (max|e|, RMS, błąd końcowy, czas) w formacie zgodnym z symulacją → `inzynierka/10_Badania/`.

---

### Etap 10. Uruchomienie na sprzęcie (kolejność, bezpiecznie)
1. Wgrać 2.3 w trybie `KOR` → przejść `xytest` i kilka `MOVE`: zachowanie jak w 2.2.
2. **Identyfikacja** w `OL`: `LOG X 1`, wolne ruchy (np. 100–400 kroków/s), szukanie prędkości z drganiami. Oszacować f_n i ζ (oscylacje w y), wpisać do `AXES` w `symulacja_regulatora.py`, sprawdzić `Kp_kr` i przeliczyć nastawy.
3. `CTRL FFP`, `GAINS X 5 0` → krótki ruch. Sprawdzić **znak**: błąd ma maleć. Przy złym znaku od razu `FOLLOW_X` (zabezpieczenie z etapu 4). Potem Kp 10 → 20, obserwacja logu (oscylacje = za duże Kp).
4. `CTRL FFPI`, Ki od 20 do 80. Postój: brak „cykania" (strefa nieczułości).
5. `LOSE` na obu osiach, pomiary porównawcze 4 trybów na tych samych ruchach (dane do rozdziału badań). Oś Y z `SORTSPEED` / `speed%` ≤ 80% (zapas dla regulatora).
6. Pełny cykl sortowania w `FFPI`.
7. Wpisać nastawy do `config.c`, `CTRL_DEFAULT_MODE = CTRL_FFPI`, tag `v2.3`.

---

## 4. Kryteria ukończenia
- [ ] Wszystkie dotychczasowe testy symulatora przechodzą, OL/KOR dają identyczne impulsy jak 2.2.
- [ ] Nowe testy: tryby, zgubione kroki, zawracanie, alarm FOLLOW, komendy, log, LOSE.
- [ ] Build CubeIDE bez ostrzeżeń (`-Wall -Wextra`), czas `motion_tick` z regulatorem < 30 µs (sprawdzić pinem GPIO + oscyloskop/analizator, albo licznikiem DWT->CYCCNT).
- [ ] Na sprzęcie: `FFPI` kończy ruch z błędem ≤ tolerancja bez korekt VERIFY, `LOSE` kompensowany w trakcie ruchu, brak drgań na postoju.
- [ ] Dokumentacja (`FIRMWARE.md`, `PROTOCOL.md` 2.3) i GUI zaktualizowane.

## 5. Ryzyka
| ryzyko | jak się zabezpieczyć |
|---|---|
| zły znak sprzężenia / odwrócony enkoder → ucieczka | `follow_err_um` + alarm w przerwaniu; HOME/CAL/TMOVE zawsze OPEN; start od małego Kp |
| rezonans ogranicza Kp bardziej niż w symulacji | identyfikacja (etap 10.2), mniejsze Kp, ewentualnie filtr I rzędu na e |
| „cykanie" na postoju | strefa nieczułości ±1 imp.; po `motion_finish` regulator nie działa |
| za krótki czas DIR → STEP przy zawracaniu | osobny `mot_setup_ticks`, test w symulatorze |
| przerwanie TIM6 za długie | float tylko co 10. tick; pomiar czasu; w razie potrzeby regulator w osobnym timerze o niższym priorytecie |
| brak zapasu prędkości (oś Y przy 100%) | v ≤ 80% w badaniach; opisać w pracy jako ograniczenie |
| bufor logu za duży | `LOG_SAMPLES` 2000 / dziel 2 ms |

## 6. Kolejność commitów
1. `encoder: aktualizacja w przerwaniu 10 kHz`
2. `motion: referencja oddzielona od DDA silnika (OPEN bez zmian)`
3. `poscontrol: regulator FF+P/FF+PI, tryby OL/KOR/FFP/FFPI`
4. `robot: koniec ruchu w CLOSED, alarm FOLLOW, VERIFY wg trybu`
5. `protocol: CTRL, GAINS (2.3)`
6. `datalog: LOG/DUMP`
7. `motion: LOSE – wstrzykiwanie zgubionych kroków`
8. `docs + testy symulatora`
9. `gui: obsługa 2.3, zapis CSV`
10. (po sprzęcie) `config: nastawy z identyfikacji, domyślnie FFPI`
