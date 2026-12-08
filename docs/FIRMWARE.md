# Firmware XY (v2.2: sortowanie + tryb serwisowy)

Ten sam robot i ta sama konfiguracja CubeMX. Logika z jednego `main.c` została rozbita na moduły, poprawione są błędy, a protokół działa teraz w mikrometrach.
Kod jest przetestowany na symulatorze (211 testów, w tym pełne cykle sortowania i tryb serwisowy) i kompiluje się bez ostrzeżeń dla STM32F303 (arm-none-eabi-gcc, `-Wall -Wextra`). Przed pierwszą pracą na sprzęcie przejdź diagnostykę (`docs/DIAGNOSTYKA.md`).

## Struktura

```
Software/XY_AXIS/Core/Inc, Core/Src
  main.c          wygenerowany przez CubeMX; w sekcjach USER CODE tylko app_init()/app_loop()
  app.c           pętla główna: linie z UART -> parser -> robot
  robot.c         maszyna stanów: komendy, bazowanie, kalibracja, weryfikacja, alarmy, telemetria
  motion.c        generator STEP (przerwanie TIM6 10 kHz), trapez ze stałym przyspieszeniem
  encoder.c       32-bitowa pozycja z 16-bitowych timerów enkoderów
  limits.c        krańcówki i E-STOP (EXTI tylko zatrzymuje i zgłasza)
  comm.c          UART: bufor RX + składanie linii, kolejka TX + DMA
  protocol.c      parser komend
  ringbuf.c       bufor cykliczny
  io.c            czujniki sortowania z filtrem drgań (polaryzacja w config.c)
  gripper.c       chwytak na serwie modelarskim (SG90)
  recipe.c        receptura: punkt pobrania, wysokość przejazdu, magazyny, reguły; zapis we flash
  sorter.c        automatyczny cykl sortowania + komendy chwytaka i receptury
  service.c       tryb serwisowy do testów sprzętu (narzędzie GUI/xytest, docs/DIAGNOSTYKA.md)
  config.c/.h     WSZYSTKIE parametry osi: kalibracja, prędkości, soft limity, tolerancje
  board_stm32.c   jedyny plik z HAL: piny, timery, callbacki przerwań
test/             symulator + testy na PC, wirtualny robot na porcie szeregowym
GUI/              panel operatora PyQt6 i narzędzie diagnostyczne xytest (GUI/README.md)
docs/             protokół (PROTOCOL.md), diagnostyka (DIAGNOSTYKA.md), ten plik
```

Zasada: tylko `board_stm32.c` (i `main.c`) zna HAL. Reszta używa `board.h`, dlatego ten sam kod działa w symulatorze (`test/board_sim.c`).

## Jak wgrać do projektu w STM32CubeIDE

1. Otwórz projekt `Software/XY_AXIS` w STM32CubeIDE i zbuduj. Wszystkie pliki z `Core/Src` kompilują się automatycznie.
   `main.c` jest generowany przez CubeMX; w sekcjach USER CODE są tylko `app_init()` i `app_loop()`, więc ponowne generowanie niczego nie zepsuje.
2. Warto jeszcze w `.ioc` ustawić **piny STEP: GPIO output level High** (stan spoczynkowy dla TB6600 od pierwszej chwili;
   dziś `board_init()` ustawia go zaraz po starcie). USART2_RX DMA jest już w trybie Circular.
3. Pierwsze uruchomienie: narzędzie diagnostyczne `py -m xytest` (w `GUI/`, opis w `docs/DIAGNOSTYKA.md`).
   Po kolei sprawdza wejścia, kierunki osi, krańcówki, enkodery, prędkość graniczną i chwytak, i mówi, co poprawić w `config.c`.
   Dopiero potem `HOME` i praca z panelu operatora.
4. Prędkości i przyspieszenia w `config.c` są ustawione na podobnym poziomie jak dawniej. Stroić na sprzęcie.

### Czujniki i chwytak (kiedy będą)

Bez nich firmware działa normalnie: czujniki czytają się jako „brak klocka”, a `GRIP` niczego nie rusza.

- **Czujniki:** w CubeMX dwa wolne piny 5V-tolerant jako `GPIO_Input` z etykietami `SENS_PRESENT` i `SENS_METAL`.
  `board_stm32.c` podchwyci je sam. Polaryzację i czas filtra ustawia się w `config.c` (`g_input_cfg`).
  Domyślnie są aktywne stanem niskim (wyjście NPN, pull-up).
  **Czujnik indukcyjny 10–30 V w wersji PNP podaje na wyjściu napięcie zasilania. Nie podłączać go bezpośrednio do STM32.**
  Bezpiecznie: NPN (otwarty kolektor) + pull-up do 3,3 V albo transoptor.
- **Serwo (SG90):** wolny timer z kanałem PWM, np. TIM1 CH1 na PA8 (D7): Prescaler 71 (1 MHz), Period 19999 (50 Hz).
  Potem w `board_stm32.c` odkomentuj `GRIP_TIM` i `GRIP_CHANNEL`. Serwo zasilaj osobno 5–6 V, ze wspólną masą.
  Położenia otwarty/zamknięty stroi się z GUI albo komendą `GRIP <us>`, a zapisuje przez `GRIPCFG`.
- **Flash:** receptura zajmuje ostatnią stronę (2 kB pod `0x0807F800`). Program ma ~60 kB, więc nic tam nie trafi.
  Dla porządku można w pliku `.ld` zmniejszyć `FLASH LENGTH` o 2K.

### Jak działa sortowanie

1. Bazowanie, potem ustawianie punktów w GUI (zakładka „Punkty”): ruch ręczny do klocka na rampie → „Ustaw tutaj”
   (punkt poboru), ruch do miejsca pierwszego klocka → „Ustaw tutaj” (odkładanie 1 i 2), wysokość przejazdu,
   odstępy, liczba klocków i warstw, rodzaj klocka metal/drewno → „Zapisz w robocie”.
2. Start. Sterownik sam wykonuje cykl (szczegóły w `docs/PROTOCOL.md`), a PC tylko go pokazuje.
3. X jedzie wyłącznie na wysokości przejazdu, więc chwytak nie zahacza o stosy. Pilnuje tego test.
4. Pełny magazyn: robot czeka, aż operator go opróżni i kliknie „Pusty”. Nieudany chwyt: jedna ponowna próba, potem alarm.

## Poprawione błędy

| Stary kod | Skutek | Teraz |
|---|---|---|
| `OK:` i `P:` współdzieliły `tx_buffer`; wysyłka tylko gdy UART wolny | `OK:` potrafił zniknąć, a PC nie wiedział, że ruch się skończył | Kolejka TX 1 kB + DMA; odpowiedzi nie giną, pomijana bywa tylko telemetria |
| `sprintf` + `HAL_UART_Transmit_DMA` w przerwaniu EXTI | Uszkodzone ramki przy kolizji z pętlą główną | EXTI tylko zatrzymuje oś i ustawia flagę |
| Jedna komenda w `cmd_buffer`, ReceiveToIdle traktowany jak „1 pakiet = 1 komenda” | Sklejone lub pocięte komendy ginęły | Bufor cykliczny + składanie linii do `\n` |
| Brak obsługi błędu UART | Po overrunie robot przestawał odbierać | `HAL_UART_ErrorCallback` restartuje odbiór |
| `virtual_X = current_X` (kroki := impulsy) przy E-STOP/RESET | Po resecie pozycja silnika zła o czynnik 1.34 (X) i 6 (Y) | Licznik kroków jest zawsze wyliczany z enkodera z właściwym przelicznikiem |
| Korekta przesuwała `target_X` o korektę | Każda kolejna weryfikacja porównywała z innym celem; przy stałym błędzie zawsze „Limit korekt” | Cel się nie zmienia, korekta = ponowny dojazd do tego samego celu |
| Korekta Y: `steps_to_correct_y = error_y` (impulsy jako kroki) | ~6× za duża korekta, oscylacje (stąd pewnie zakomentowana) | Korekta Y działa (z przelicznikiem) |
| Krańcówka MIN podczas zwykłej pracy po cichu zerowała pozycję i **kasowała `e_stop_flag`** | Uderzenie w MIN zmieniało układ współrzędnych i mogło zdjąć E-STOP | MIN poza bazowaniem = alarm `LIMIT_*_MIN` |
| `TIM2->CNT = 0` i `x_last_cnt` zmieniane w EXTI, czytane w pętli | Wyścig, sporadyczny skok pozycji | Enkodery obsługuje tylko pętla główna |
| Hamowanie od `steps_left <= 400`, a rampa kończyła się po ~25 krokach | Na końcu każdego ruchu ~375 kroków pełzania z prędkością startową (~1 s straty) | Hamowanie zaczyna się dokładnie tyle kroków przed celem, ile trwało rozpędzanie |
| Przelicznik w dwóch miejscach (ułamki w C, stałe w Pythonie) | Łatwo o rozjazd po kalibracji | Jedno miejsce: `config.c`; PC operuje w µm |

## Nowe rzeczy

- **Bazowanie dwuetapowe**: szybki dojazd, odjazd o 3 mm, wolny dojazd (zero), odjazd na `soft_min` (1 mm), żeby krańcówka nie została wciśnięta. Powtarzalność zera w symulacji: ±1 krok niezależnie od pozycji startowej.
- **Soft limity** po bazowaniu (`MOVE` poza zakresem → `ERR RANGE`, `JOG` jest przycinany).
- **Blokada ruchu w stronę wciśniętej krańcówki** (`ERR LIMIT`), zjazd z niej działa.
- **Filtr szpilek EMI**: zbocze EXTI bez aktywnego stanu wejścia jest ignorowane.
- **`JOG`** (ruch względny) jako podstawa pod uczenie punktów.
- **Sortowanie** (v2.1): receptura we flash, paletyzacja w rzędach i warstwach, sprawdzanie chwytu czujnikiem obecności,
  pauza po cyklu, obsługa pełnego magazynu.
- **Prędkość w %** dla `MOVE` i `JOG`.
- **Numerowane komendy** i jasny cykl życia `OK` → `DONE`/`FAIL`.
- Przycisk B1 = E-STOP (wcześniej działał jak krańcówka X_MAX).

## Testy i wirtualny robot (Linux / macOS / WSL)

```
cd test
make            # 211 testów: protokół, bazowanie, korekty, krańcówki, E-STOP, kalibracja, profil, sortowanie, serwis
make xy_sim     # wirtualny robot
./xy_sim        # -> port /tmp/xy_sim; panel z pc/ pokazuje go na liście portów
./xy_sim -s 6 -f 300   # czas x6, podajnik kładzie losowy klocek 0,3 s po zabraniu poprzedniego
```

Symulator uruchamia ten sam kod co STM32. Model mechaniki pozwala zgubić kroki, zablokować silnik, przesunąć krańcówkę albo rozkalibrować przełożenie, więc można sprawdzać zachowanie bez ryzyka dla sprzętu.
W wirtualnym robocie klocek leży na rampie w X=50 mm, Y=250 mm (`-p X Y` zmienia to miejsce). Chwytak łapie go, tylko jeśli stoi najdalej 1,5 mm od niego.

Czas cyklu w symulacji, przy obecnych prędkościach z `config.c`, wynosi ok. 20–25 s na klocek. Najwięcej zajmuje jazda w pionie (Y ~69 mm/s).
Na sprzęcie czas skróci się, gdy wysokość przejazdu będzie możliwie nisko, tuż nad stosami, i gdy prędkości zostaną podniesione.

## Rzeczy do sprawdzenia na sprzęcie

- Kierunki: jeśli oś jedzie odwrotnie albo enkoder liczy wstecz, ustaw `dir_invert` / `enc_invert` w `config.c`, bez przepinania kabli.
- Czy krańcówki i B1 są aktywne stanem niskim (tak zakłada stary kod: przerwanie na zboczu opadającym).
- Wartości `CAL` po `CAL` porównaj z `config.c`.
