# Protokół PC ↔ STM32, wersja 2.3

Zmiany w 2.3: regulator położenia w trakcie ruchu – komendy `CTRL`, `GAINS`, `LOG`, `DUMP`, `LOSE`,
linie `L`, alarm `FOLLOW_X`/`FOLLOW_Y`, błąd `FULL`. Bez użycia nowych komend robot zachowuje się jak w 2.2 (domyślny tryb `KOR`).

UART 115200 8N1, linie tekstowe zakończone `\n` (akceptowane też `\r\n`).
Wielkość liter w komendach dowolna. **Wszystkie pozycje w mikrometrach (µm), liczby całkowite.**
Przeliczniki kroki/impulsy zna tylko firmware (`Core/Src/config.c`).

## Komendy (PC → STM)

```
[#id] KOMENDA [argumenty]
```

`#id` to opcjonalny numer 1–65535. Wraca w każdej odpowiedzi na tę komendę, więc PC wie, co się skończyło. Bez `#id` odpowiedzi mają `#0`.

| Komenda | Argumenty | Kiedy dozwolona | Opis |
|---|---|---|---|
| `PING` | – | zawsze | Odpowiedź `#id OK XY-FW 2.3` |
| `STATUS` | – | zawsze | `#id OK`, a zaraz po nim linia `ST` |
| `INFO` | – | zawsze | `#id OK X <soft_min> <soft_max> <długość> Y ...` – wymiary przestrzeni roboczej dla GUI |
| `MOVE` | `x y [speed%]` | IDLE, po bazowaniu | Ruch absolutny. `speed%` 1–100, domyślnie 100 |
| `JOG` | `X\|Y delta [speed%]` | IDLE | Ruch względny jednej osi. Po bazowaniu przycinany do soft limitów, przed bazowaniem bez ograniczeń |
| `HOME` | – | IDLE | Bazowanie dwuetapowe obu osi, potem odjazd na `soft_min` |
| `CAL` | – | IDLE | Bazowanie, potem jazda do krańcówek MAX i pomiar (linie `CAL`) |
| `STOP` | – | zawsze | Zatrzymanie bez alarmu, przerwana komenda dostaje `FAIL STOPPED` |
| `ESTOP` | – | zawsze | Zatrzymanie + alarm `ESTOP` (wymaga `RESET`) |
| `RESET` | – | zawsze | Kasuje alarm |

Na razie wykonywana jest jedna komenda ruchowa naraz. Kolejna dostaje `ERR BUSY`, więc trzeba poczekać na `DONE`.
W trakcie sortowania `MOVE`, `JOG`, `HOME` i `CAL` dostają `ERR BUSY`. `STOP` i `ESTOP` przerywają też sortowanie.

### Chwytak i czujniki

| Komenda | Argumenty | Kiedy | Opis |
|---|---|---|---|
| `GRIP` | `OPEN` \| `CLOSE` \| `<us>` | sorter stoi | Otwórz / zamknij albo ustaw impuls serwa 500–2500 µs (strojenie) |
| `GRIPCFG` | `open_us close_us move_ms` | sorter stoi | Położenia serwa i czas na jego ruch; część receptury |
| `IO` | – | zawsze | `#id OK <obecność> <metal>` (0/1, po filtrze) |

### Receptura sortowania

Zmienia recepturę w RAM. `SAVE` zapisuje ją we flash; po starcie sterownik wczytuje ją sam (`EV RECIPE LOADED`).
Edycja jest możliwa tylko, gdy sorter stoi (inaczej `ERR BUSY`).

| Komenda | Argumenty | Opis |
|---|---|---|
| `PICK` | `x y` | Punkt pobrania: pozycja chwytaka przy klocku na końcu rampy |
| `SAFE` | `y` | Wysokość przejazdu. X zmienia się tylko na tej wysokości. Musi być nad punktem pobrania i nad najwyższą warstwą magazynów |
| `BIN` | `n x y dx dy nx ny` | Magazyn n (1–3): miejsce pierwszego klocka, odstęp w rzędzie `dx` (może być ujemny), wysokość warstwy `dy` (dodatnie = kolejna warstwa wyżej), `nx` klocków w rzędzie × `ny` warstw (1–50) |
| `RULE` | `METAL\|WOOD n` | Do którego magazynu trafia dany rodzaj (0 = brak) |
| `SORTSPEED` | `pct` | Prędkość ruchów w cyklu, 1–100 % |
| `RECIPE` | – | Wypisuje linie `RCP ...`, a na końcu `#id OK READY` albo `#id OK MISSING <co>` |
| `SAVE` | – | Receptura → flash (tylko na postoju). `ERR FLASH` przy błędzie zapisu |
| `LOAD` | – | Flash → receptura. `ERR EMPTY`, gdy nic nie zapisano |

Klocek nr n (od 0) w magazynie: `kolumna = n % nx`, `warstwa = n / nx`,
`X = x + kolumna·dx`, `Y = y − warstwa·dy`.

### Tryb serwisowy (testy sprzętu)

Używa go narzędzie `GUI/xytest`. Działa na tym samym firmware co praca robota, więc piny i sterowniki są te same.

| Komenda | Argumenty | Opis |
|---|---|---|
| `SERVICE` | `ON` \| `OFF` | Wejście z IDLE albo ALARM (`ERR BUSY`, gdy robot jedzie lub sortuje). Bazowanie zostaje skasowane, po wyjściu trzeba zbazować |
| `TMOVE` | `X\|Y kroki [v]` | Ruch o podaną liczbę kroków silnika (znak = kierunek, dodatni = w stronę MAX), `v` 10–5000 kroków/s, domyślnie 300. Bez enkodera, bez soft limitów. `#id OK`, potem `#id DONE <kroki> <impulsy_enkodera> <krańcówka>` |
| `TEDGES` | `[RESET]` | `#id OK` + 5 liczników zboczy przyjętych (X_MIN X_MAX Y_MIN Y_MAX ESTOP) + 5 liczników szpilek odrzuconych przez filtr EMI |
| `TLIMITS` | `OFF` \| `ON` | Krańcówki osi niepodłączone: ich wejścia są ignorowane, pojedynczy `TMOVE` najwyżej 100 mm, B1 dalej zatrzymuje. `SERVICE OFF` przywraca `ON` |
| `TCFG` | – | `#id OK X <cal_um> <cal_steps> <cal_counts> <max_speed> <start_speed> <accel> <home_fast> <home_slow> <backoff_um> <dir_invert> <enc_invert> Y ...` (działa zawsze) |

W trybie serwisowym:
- stan w `ST` to `SERVICE`; `MOVE`, `JOG`, `HOME`, `CAL`, `RUN` dostają `ERR BUSY`; `GRIP`, `IO`, `SAVE` działają,
- każda krańcówka osi zatrzymuje ją w przerwaniu; `DONE` podaje, która (`X_MIN` … `ESTOP`, `NONE` = przejechał całość),
- ruch w stronę wciśniętej krańcówki: `ERR LIMIT`; odjazd z wciśniętej krańcówki jest skracany do `home_backoff_um`
  (przy odwróconym kierunku oś nie wjedzie głęboko w ogranicznik, bo nowego zbocza nie będzie),
- `STOP` przerywa test (`#id FAIL STOPPED`) i zostawia tryb serwisowy; przycisk B1 zatrzymuje osie bez alarmu;
  `ESTOP` z PC daje alarm i kończy tryb (`EV SERVICE OFF ALARM`).

### Regulator położenia i badania (2.3)

W trakcie ruchu `MOVE`/`JOG`/sortowania położenie może być regulowane na bieżąco:
`f = v_ref + Kp·e + Ki·∫e`, `e = r − y` (zadana − zmierzona enkoderem), co 1 ms.
Bazowanie, kalibracja i `TMOVE` zawsze jadą w układzie otwartym.

| Komenda | Argumenty | Kiedy dozwolona | Opis |
|---|---|---|---|
| `CTRL` | – | zawsze | `#id OK <tryb> <korekty_X> <korekty_Y>` – tryb i liczba korekt VERIFY w ostatnim ruchu |
| `CTRL` | `OL\|KOR\|FFP\|FFPI` | robot stoi, sorter nie pracuje | Zmiana trybu, `#id OK <tryb>` |
| `GAINS` | – | zawsze | `#id OK X <kp> <ki> <fb_limit> Y <kp> <ki> <fb_limit>` |
| `GAINS` | `X\|Y kp ki [fb_limit]` | robot stoi | Nastawy w RAM: kp 0–500 [1/s], ki 0–20000 [1/s²], fb_limit 0–5000 [kroki/s] |
| `LOG` | `X\|Y dziel_ms` | brak zapisu i zrzutu w toku | Uzbraja zapis **następnego** ruchu `MOVE`/`JOG`/sortera tej osi, próbka co `dziel_ms` (1–1000) ms, maks. 3000 próbek. Działa w każdym trybie |
| `LOG` | `OFF` | zawsze | Rozbraja / przerywa zapis |
| `DUMP` | – | gdy nic się nie zapisuje | Wysyła linie `L`, na końcu `#id OK DUMP <n> <dziel_ms> <oś> <tryb>` |
| `LOSE` | `X\|Y kroki po_ms` | robot stoi | Przy następnym ruchu `MOVE`/`JOG`/sortera osi, `po_ms` ms od startu, `kroki` (1–20000) impulsów nie zostanie wysłanych. Dla enkodera i regulatora to zgubione kroki, sprzęt nic nie ryzykuje. Maks. 4 zdarzenia na oś (`ERR FULL`); niewykorzystane przepadają z końcem ruchu albo przy alarmie |

| Tryb | W trakcie ruchu | Po ruchu (VERIFY) |
|---|---|---|
| `OL` | sterowanie otwarte | tylko pomiar, bez korekt (`DONE` z pozycją z enkodera, nawet poza tolerancją) |
| `KOR` | sterowanie otwarte | korekty jak w 2.2 – **domyślny po starcie** |
| `FFP` | v_ref + Kp·e | korekty jako zabezpieczenie |
| `FFPI` | v_ref + Kp·e + Ki·∫e | korekty jako zabezpieczenie |

Tryb i nastawy są w RAM – po restarcie wracają wartości z `config.c`.
W `FFP`/`FFPI` ruch kończy się, gdy po końcu profilu błąd jest w strefie nieczułości (±1 impuls) przez 50 ms,
najpóźniej 500 ms po końcu profilu; potem zwykły VERIFY.

Linia `L` (zrzut):

```
L <t_ms> <r_um> <y_um> <u_kroki_s> <flagi>
L 0 1000 1001 0 0
L 1 1000 1001 0 0
...
#7 OK DUMP 1752 1 X FFPI
```

`r` – pozycja zadana (profil), `y` – z enkodera, `u` – korekta regulatora (0 w OL/KOR),
`flagi`: bit 0 – profil skończony, bit 1 – korekta w nasyceniu, bit 2 – w tej próbce wstrzyknięto `LOSE`.
Linie `L` są wysyłane tylko, gdy jest miejsce w kolejce nadawczej, więc nie blokują telemetrii i nic nie ginie.

### Praca automatyczna

| Komenda | Argumenty | Opis |
|---|---|---|
| `RUN` | – | Start sortowania. Wymaga bazowania i kompletnej receptury (`ERR RECIPE <co>`) |
| `PAUSE` | – | Zatrzymanie po bieżącym cyklu: klocek w chwytaku zostanie odłożony |
| `FILL` | `n count` | Ustawia zapełnienie magazynu n (`FILL 2 0` = opróżniono). Działa także w trakcie pracy |

Cykl: czekaj na klocek (obecność stabilna 300 ms) → rozpoznaj (czujnik metalu) → jeśli magazyn pełny, czekaj na `FILL`
→ nad pobranie na wysokości SAFE → w dół → zamknij chwytak → w górę → klocek musi zniknąć z rampy
(inaczej jedna ponowna próba, potem alarm `GRIP_FAILED`) → nad miejsce w magazynie → w dół → otwórz → w górę → od nowa.
Liczniki zapełnienia są w RAM; po restarcie sterownika trzeba je odtworzyć komendą `FILL`.

## Odpowiedzi (STM → PC)

| Linia | Znaczenie |
|---|---|
| `#id OK [info]` | Komenda przyjęta |
| `#id ERR <kod>` | Komenda odrzucona, nic się nie ruszyło |
| `#id DONE <x> <y>` | Ruch, bazowanie lub kalibracja zakończone i zweryfikowane enkoderem; podana pozycja końcowa |
| `#id FAIL <kod>` | Komenda przerwana w trakcie (alarm, STOP) |
| `ALARM <kod>` | Alarm (asynchronicznie) – robot stoi, ruch wymaga `RESET` |
| `CAL <oś> <kroki> <impulsy> <um_wg_kroków> <um_wg_enkodera>` | Wynik pomiaru drogi MIN→MAX |
| `BOOT XY-FW 2.3` | Start sterownika |
| `L <t_ms> <r_um> <y_um> <u> <flagi>` | Próbka przebiegu (odpowiedź na `DUMP`, poniżej) |
| `ST ...` | Telemetria co 50 ms (poniżej) |
| `SO ...` | Stan sortowania co 200 ms i przy każdej zmianie (poniżej) |
| `RCP ...` | Linie receptury (odpowiedź na `RECIPE`) |
| `EV <zdarzenie> ...` | Zdarzenia sortowania (poniżej) |

### Telemetria

```
ST <stan> <homed> <x_um> <y_um> <enc_x> <enc_y> <krańcówki_hex> <alarm> <czujniki_hex> <chwytak>
ST IDLE 1 120500 45003 3012 7802 00 NONE 01 OPEN
```

- `stan`: `IDLE`, `MOVING`, `VERIFY`, `HOMING`, `CALIBRATING`, `ALARM`, `SERVICE`
- `homed`: `1` po udanym bazowaniu
- `x_um`, `y_um`: pozycja z enkoderów
- `enc_x`, `enc_y`: surowe impulsy enkoderów
- `krańcówki_hex`: bity 0 X_MIN, 1 X_MAX, 2 Y_MIN, 3 Y_MAX, 4 przycisk E-STOP
- `alarm`: `NONE` albo kod
- `czujniki_hex`: bit 0 obecność klocka, bit 1 metal (po filtrze drgań)
- `chwytak`: `OFF` (po starcie), `OPEN`, `CLOSED`, `MANUAL` (po `GRIP <us>`)

### Sortowanie

```
SO <faza> <pauza> <ostatni_klocek> <zapełnienie_M1> <M2> <M3> <odłożone_razem>
SO WAIT 0 METAL 4 2 0 6
```

Fazy: `OFF`, `START` (dojazd nad rampę), `WAIT`, `FULL`, `TO_PICK`, `GRIP`, `LIFT`, `CHECK`, `RETRY`, `TO_PLACE`, `RELEASE`, `RETRACT`.
`pauza` = 1 po `PAUSE`, dopóki cykl się nie skończy.

| Zdarzenie | Znaczenie |
|---|---|
| `EV RECIPE LOADED\|DEFAULT` | Po starcie: receptura z flash albo domyślna |
| `EV STARTED` | Sortowanie ruszyło |
| `EV PART METAL\|WOOD` | Rozpoznano klocek na rampie |
| `EV PLACED <n> <zapełnienie> <rodzaj>` | Klocek odłożony do magazynu n |
| `EV BIN_FULL <n>` | Magazyn n pełny, klocek czeka na rampie |
| `EV GRIP_RETRY <k>` | Po podniesieniu klocek nadal na rampie, ponowna próba |
| `EV GRIP_FAILED` | Druga próba też nieudana (zaraz po tym `ALARM GRIP_FAILED`) |
| `EV PART_LOST` | Klocek zniknął z rampy, zanim robot go chwycił |
| `EV MOVE_ERR <kod>` | Sorter nie mógł zlecić ruchu (zaraz po tym `ALARM SORT_MOVE`) |
| `EV STOPPED PAUSED\|STOP\|ESTOP\|ALARM\|<alarm>` | Sortowanie zatrzymane |
Telemetria jest „stratna”: przy pełnej kolejce nadawczej linia `ST` jest pomijana. Odpowiedzi `OK`, `ERR`, `DONE`, `FAIL`, `ALARM` i `CAL` nigdy nie są pomijane.

## Kody błędów

| `ERR` | Powód |
|---|---|
| `UNKNOWN` | Nieznana komenda |
| `ARGS` | Zła liczba lub format argumentów |
| `BUSY` | Trwa inna komenda ruchowa |
| `ALARM` | Robot w alarmie, najpierw `RESET` |
| `NOT_HOMED` | `MOVE` przed bazowaniem |
| `RANGE` | Cel poza soft limitami |
| `LIMIT` | Ruch w stronę wciśniętej krańcówki |
| `LINE_TOO_LONG` | Linia dłuższa niż 95 znaków (`#0`) |
| `RECIPE <co>` | `RUN` z niekompletną recepturą: `PICK`, `SAFE`, `SPEED`, `RULE_METAL`, `RULE_WOOD`, `BIN1`… |
| `FLASH` / `EMPTY` | Błąd zapisu receptury / brak zapisanej receptury |
| `NOT_SERVICE` | `TMOVE` poza trybem serwisowym |
| `FULL` | `LOSE`: już 4 zaplanowane zdarzenia na tej osi |

| `ALARM` / `FAIL` | Powód |
|---|---|
| `ESTOP` | Komenda `ESTOP` albo przycisk B1 |
| `LIMIT_X_MIN` … `LIMIT_Y_MAX` | Nieoczekiwane najechanie krańcówki |
| `POSITION_X` / `POSITION_Y` | Enkoder nie potwierdził pozycji po `max_corrections` korektach |
| `FOLLOW_X` / `FOLLOW_Y` | (2.3, tryby `FFP`/`FFPI`) błąd nadążania większy niż `follow_err_um` (X 5 mm, Y 2 mm): zły enkoder lub odwrócony kierunek, zablokowana oś, za duże wzmocnienie. Oś staje od razu w przerwaniu |
| `HOMING_FAILED_X` / `_Y` | Krańcówka MIN nie znaleziona na drodze `home_search_um` |
| `SWITCH_STUCK_X` / `_Y` | Krańcówka MIN nie puściła po odjeździe |
| `CAL_FAILED_X` / `_Y` | Krańcówka MAX nie znaleziona |
| `STOPPED` | (tylko `FAIL`) przerwane komendą `STOP` |
| `GRIP_FAILED` | Chwytak dwa razy nie zabrał klocka z rampy |
| `SORT_MOVE` | Sortowanie nie mogło wykonać ruchu |

## Przykład

```
→ #1 PING
← #1 OK XY-FW 2.2
→ #2 HOME
← #2 OK
← ST HOMING 0 ...
← #2 DONE 1040 1004
→ #3 MOVE 200500 150000
← #3 OK
← #3 DONE 200492 149993
→ #4 JOG Y -10000 30
← #4 OK
← #4 DONE 200492 139998
```

### Sortowanie

```
→ #10 PICK 50000 250000
→ #11 SAFE 150000
→ #12 BIN 1 200000 280000 30000 25000 3 2
→ #13 BIN 2 450000 280000 -30000 25000 3 1
→ #14 RULE METAL 1
→ #15 RULE WOOD 2
→ #16 SAVE
→ #17 RUN
← #17 OK
← EV STARTED
← EV PART METAL
← EV PLACED 1 1 METAL
← EV PART WOOD
← EV PLACED 2 1 WOOD
→ #18 PAUSE
← EV STOPPED PAUSED
```
