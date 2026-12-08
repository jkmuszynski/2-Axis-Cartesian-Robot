# Diagnostyka sprzętu

Jedno narzędzie zamiast osobnych projektów testowych (dawne `STEP_MOTOR_TEST`, `ENCODER_TEST`, `X_AXIS_*`, `Y_AXIS`).
Testy działają na **tym samym firmware** co praca robota (tryb serwisowy), więc:
- piny są z definicji te same, bo wszystko idzie przez `board_stm32.c` i `XY_AXIS.ioc`,
- nie trzeba niczego przeflashowywać między testem a pracą,
- test sprawdza dokładnie te sterowniki (kroki, enkodery, krańcówki), na których potem jeździ robot.

## Uruchomienie

```
cd GUI
py -m xytest            # pokaże listę portów
py -m xytest COM5
```

Panel operatora (`py -m xygui`) musi być wtedy zamknięty, bo port COM może mieć otwarty tylko jeden program.
Po wyjściu z narzędzia robot wymaga bazowania.

## Bez podłączonych krańcówek

Na starcie narzędzie pyta, czy krańcówki są podłączone. Jeśli wszystkie czytają się jako wciśnięte, samo to podpowiada.
Na schemacie sygnał krańcówki idzie przez 1,5 kΩ i 1 µF do masy, a rezystor podciągający jest na module krańcówki,
więc bez modułu wejście wygląda jak wciśnięta krańcówka.

Przy odpowiedzi „nie” firmware ignoruje wejścia krańcówek osi (`TLIMITS OFF`):
- ruch zatrzymuje tylko przycisk B1 (i Ctrl+C w narzędziu),
- pojedynczy ruch ma najwyżej 100 mm,
- działają testy 1 (tylko B1 i czujniki), 2, 4, 5 i 6 oraz ruch ręczny `j`; test 3 jest pomijany.

Tak sprawdzisz zasilanie i sterowniki silników, kierunki i enkodery, zanim krańcówki zostaną zamontowane.
Przed testami 4 i 5 ustaw oś mniej więcej na środku ruchem ręcznym `j` (albo ręką przy wyłączonym 24 V).

## Kolejność testów

Od najbezpieczniejszego. Każdy następny korzysta z tego, co sprawdził poprzedni.

| Nr | Test | Ruch | Co sprawdza | Typowe ustalenia |
|---|---|---|---|---|
| 1 | Wejścia | brak | Każda krańcówka i B1 po kolei: czy reaguje, czy na właściwym pinie, czy przerwanie EXTI działa, drgania styków. Opcjonalnie czujniki klocka | zamienione przewody, brak pull-up, styk NC zamiast NO, wyłączone przerwanie w NVIC |
| 2 | Ruch osi | 10 mm tam i z powrotem, wolno | Czy oś w ogóle jedzie, w którą stronę, czy płynnie. Ocenia operator | `dir_invert`, zasilanie i przewody TB6600, prąd / mikrokrok |
| 3 | Oś z krańcówkami | cała droga | Dojazd do MIN, odjazd (czy krańcówka puszcza), 3 wolne podjazdy (powtarzalność punktu zera), dojazd do MAX i pomiar drogi w krokach i impulsach | odwrotny kierunek (zadziała MAX zamiast MIN), krańcówka za blisko, nieaktualna kalibracja (gotowe wartości do `config.c`) |
| 4 | Enkoder | 3 cykle: zadana odległość wokół środka (domyślnie 70 % osi) albo od krańcówki do krańcówki | Czy enkoder liczy, w którą stronę, ile impulsów na krok (porównanie z `config.c`), czy oś wraca w to samo miejsce | `enc_invert`, brak zasilania enkodera, poślizg sprzęgła, gubienie kroków |
| 5 | Prędkość graniczna | ±30 % drogi | Coraz szybsze ruchy (0,5×–2× `max_speed`), aż enkoder pokaże zgubione kroki | bezpieczne `max_speed` (80 % granicy) |
| 6 | Chwytak | serwo | Otwórz / zamknij, strojenie położeń w µs, zapis w pamięci sterownika | włączenie timera PWM, położenia SG90/MG90S |
| 7 | Obie osie naraz | cała przestrzeń, kilka minut | Zwykła praca robota: bazowanie i wzór ruchów `MOVE` obu osi jednocześnie (przekątne, sam X, sam Y, zygzak ±5 mm) przy kilku prędkościach. Liczy korekty enkoderowe, a przed i po wzorze wolno dojeżdża do krańcówek MIN i porównuje, gdzie zadziałały | gubienie kroków tylko przy pracy dwóch silników (zasilacz 24 V), poślizg paska lub koła pasowego, którego enkoder na wałku silnika nie widzi, zakłócenia krańcówek |

Testy 2–5 pyta o oś (X, Y albo obie). „k” to jazda ciągła do MAX albo MIN, aż ją zatrzymasz Enterem
(sprawdzenie kierunku bez enkodera), „m” to pomiar drogi (przejazd o zadane mm,
porównanie kroków, enkodera i linijki, z gotowymi wartościami do `config.c`), „j” to ruch ręczny o podaną liczbę mm, „a” robi wszystko po kolei,
„r” zapisuje raport do pliku tekstowego.
Test 7 nie pyta o oś: obie jadą naraz, a na koniec robot jest zbazowany.
„d” mierzy długość osi: 3 razy w obie strony między krańcówkami, z wolnym podjazdem do każdego końca, a wynik w mm liczy z zliczeń enkodera i mechaniki (`MECH_MM_PER_REV` w `tests.py`: X 96 mm/obr. = koło GT2 48 zębów, Y 14 mm/obr. = śruba T8x14), po czym podaje gotowe `.cal_um`, `.cal_steps`, `.cal_counts` do `config.c`. „e” przelicza zliczenia enkodera na milimetry z danych katalogowych (600 imp./obr. × 4 = 2400 zliczeń na obrót silnika) i mechaniki (mm na obrót: koło GT2 = 2 mm × liczba zębów, śruba = skok wielokrotny), niezależnie od kalibracji w `config.c`. Działa na liczbach wpisanych ręcznie i na żywo z telemetrii, a po podaniu wyniku z miary podpowiada `.cal_um`.

## Wyniki

- **OK** – zgodne z konfiguracją.
- **UWAGA** – działa, ale warto poprawić (np. drgania styków, kalibracja różni się o kilka %).
- **BŁĄD** – robot nie będzie działał poprawnie. Pod komunikatem jest podpowiedź: który pin, który parametr w `config.c` i na jaką wartość.

Przykład z wirtualnego robota z odwróconym enkoderem Y:

```
== 3. Oś Y z krańcówkami (zadziałanie, powtarzalność, długość drogi)  [BŁĄD]
  [OK] Krańcówka Y_MIN zatrzymała oś
  [OK] Powtarzalność punktu zadziałania Y_MIN (3 podjazdy): 0.000 mm
  [OK] Krańcówka Y_MAX zatrzymała oś
  [OK] Droga w krokach zgodna z kalibracją (+0.01 %)
  [BŁĄD] Enkoder osi Y liczy w przeciwną stronę niż silnik (-50614 impulsów przy +8453 krokach)
          → W Core/Src/config.c dla osi Y ustaw .enc_invert = 1 (bez przepinania kabli).
```

## Bezpieczeństwo w trybie serwisowym

Osie ruszają się bez bazowania i bez programowych granic, dlatego:
- każda krańcówka zatrzymuje swoją oś od razu (w przerwaniu), a przycisk B1 obie osie,
- ruch w stronę wciśniętej krańcówki jest odrzucany,
- zjazd z wciśniętej krańcówki jest skracany do 3 mm (`home_backoff_um`). Gdyby kierunek był odwrotny, oś nie wjedzie głęboko w ogranicznik,
- Ctrl+C w narzędziu wysyła STOP.

Mimo to przy pierwszych testach trzymaj rękę przy wyłączniku zasilania 24 V.

## Pinout (z `Software/XY_AXIS/XY_AXIS.ioc`)

| Sygnał | Pin | Uwagi |
|---|---|---|
| X STEP / DIR | PB3 (D3) / PB5 (D4) | open-drain do TB6600 |
| Y STEP / DIR | PB4 (D5) / PB6 (D10) | open-drain do TB6600 |
| Enkoder X | PA0 / PA1 (A0 / A1) | TIM2, tryb enkodera |
| Enkoder Y | PA6 / PA4 (D12 / A2) | TIM3, tryb enkodera |
| X_MIN / X_MAX | PC12 / PC10 | EXTI, zbocze opadające |
| Y_MIN / Y_MAX | PC9 / PC11 | EXTI, zbocze opadające |
| E-STOP | PC13 | niebieski przycisk B1 |
| UART | PA2 / PA3 | USART2 przez ST-Link, 115200 |
| LED | PA5 | LD2 |

## Ćwiczenie na wirtualnym robocie

Symulator potrafi udawać usterki, więc można zobaczyć, jak testy je wykrywają (Linux / WSL):

```
cd test && make xy_sim
./xy_sim -s 8 -f 0 -F X:dir -F Y:enc -F X:speed=1800 -F Y:ratio=0.95
python3 -m xytest /tmp/xy_sim         # w katalogu GUI
```

| Usterka | Znaczenie | Który test ją wykryje |
|---|---|---|
| `X:dir` | silnik X podłączony odwrotnie | 2 (operator), 3 (zadziała MAX zamiast MIN) |
| `Y:enc` | enkoder Y liczy odwrotnie | 3, 4 |
| `X:speed=1800` | X gubi kroki powyżej 1800 kroków/s | 5 |
| `Y:ratio=0.95` | mechanika Y inna niż kalibracja | 3, 4 |

W terminalu symulatora `p X_MIN` wciska / puszcza krańcówkę (do testu 1), a `m` / `w` / `r` kładzie klocek metalowy / drewniany / czyści rampę.
