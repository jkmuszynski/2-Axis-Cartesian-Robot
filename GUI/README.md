# Panel operatora robota XY (PyQt6)

![Okno aplikacji](../docs/img/gui.png)

![Zakładka Punkty](../docs/img/gui_punkty.png)

## Uruchomienie

Windows: kliknij dwa razy `uruchom.bat` (przy pierwszym uruchomieniu sam doinstaluje biblioteki).

Ręcznie, w katalogu `GUI`:

```
py -m pip install -r requirements.txt
py -m xygui
```

## Jak pracować (aplikacja podpowiada kolejny krok na pasku u góry)

1. **Połącz.** Wybierz port płytki Nucleo (ST-Link wybiera się sam) i kliknij „Połącz”.
2. **Bazuj osie.** Robot dojeżdża do krańcówek i ustala zero. Potrzebne po każdym włączeniu.
3. **Ustaw punkty** (zakładka „Punkty”). Dojedź chwytakiem ruchem ręcznym na miejsce i kliknij „Ustaw tutaj”:
   - **Punkt poboru** – chwytak przy klocku na końcu rampy.
   - **Odkładanie 1 i 2** – miejsce pierwszego klocka. Do tego: który rodzaj klocka tu trafia,
     ile klocków w rzędzie i co ile mm (odstęp ujemny = kolejne w lewo), ile warstw i jaka wysokość warstwy.
     Rysunek od razu pokazuje wszystkie pola, więc błąd widać przed jazdą.
   - **Wysokość przejazdu** – na niej robot przenosi klocek w bok. Musi być nad rampą i nad najwyższą warstwą.
   - „Zapisz w robocie” zapisuje punkty w pamięci sterownika (zostają po wyłączeniu zasilania).
     „Jedź” przy punkcie dojeżdża do niego bezpieczną drogą: w górę, bokiem, w dół.
4. **Start** (zakładka „Praca automatyczna”). „Pauza po cyklu” zatrzymuje robota po odłożeniu klocka.
   Gdy miejsce odkładania się zapełni, robot czeka: zabierz klocki i kliknij „Opróżniono”.

Prawa kolumna działa zawsze, gdy robot stoi: pozycja, **ruch ręczny** (strzałki, krok, prędkość),
**jedź do pozycji**, **chwytak** (otwórz / zamknij). Na rysunku prawy przycisk myszy daje „Jedź tutaj”,
a po kliknięciu rysunku robotem ruszają też strzałki na klawiaturze.

Zakładka „Ustawienia”: prędkość sortowania i strojenie serwa chwytaka. Zakładka „Dziennik”: wysłane
i odebrane komendy, można też wpisać komendę ręcznie (lista w `docs/PROTOCOL.md`).

## Bezpieczeństwo

| Co | Jak |
|---|---|
| Stop | przycisk albo **Esc** – zatrzymuje ruch i sortowanie |
| Zatrzymanie awaryjne | przycisk albo **F12** – zatrzymuje i blokuje do „Kasuj alarm” |
| Brak danych z robota przez 0,5 s | wszystko oprócz Stop jest blokowane |
| Ruch do pozycji, „Ustaw tutaj” | dopiero po bazowaniu |
| Ruch ręczny, punkty, chwytak | zablokowane w trakcie sortowania |

Firmware i tak sprawdza wszystko sam (zakres, krańcówki, stan). Aplikacja tylko nie pozwala wysłać
rzeczy oczywiście bez sensu.

## Co jest w którym pliku

| Plik | Zawartość |
|---|---|
| `xygui/robot.py` | Połączenie: port, protokół, dane (`Status`, `Recipe`), sygnały Qt. Jedyne miejsce, które zna format linii |
| `xygui/main_window.py` | Okno główne: składa panele i pilnuje, co wolno kliknąć |
| `xygui/twin.py` | Rysunek przestrzeni roboczej (cyfrowy bliźniak) |
| `xygui/manual_panel.py` | Pozycja, ruch ręczny, jazda do pozycji, chwytak |
| `xygui/points_panel.py` | Zakładka „Punkty” |
| `xygui/work_panel.py` | Zakładka „Praca automatyczna” |
| `xygui/settings_panel.py` | Zakładka „Ustawienia” |
| `xygui/log_panel.py` | Zakładka „Dziennik” |
| `xygui/messages.py` | Kody błędów i alarmów jako zdania dla operatora |
| `xygui/theme.py`, `xygui/widgets.py` | Kolory i wygląd, drobne funkcje do budowania okna |
| `tests/test_gui.py` | Test całej aplikacji na wirtualnym robocie |
| `xytest/` | Osobne narzędzie do diagnostyki sprzętu (`py -m xytest`, opis w `docs/DIAGNOSTYKA.md`) |

Nowy rodzaj klocka (np. kolor z czujnika TCS34725) po dodaniu do firmware dopisuje się w trzech miejscach:
`PART_TYPES` w `robot.py`, `PARTS` w `messages.py` i `PART_COLORS` w `theme.py`.

## Praca bez robota (symulator)

Symulator uruchamia prawdziwy firmware z udawaną mechaniką. Wymaga Linuksa albo WSL:

```
cd test && make xy_sim && ./xy_sim -s 6 -f 300      # czas x6, podajnik kładzie klocek co 0,3 s
cd GUI && python3 -m xygui                           # port /tmp/xy_sim pojawi się na liście
python3 tests/test_gui.py                            # automatyczny test całego GUI (sam startuje symulator)
```

## Badania regulatora położenia (XY-FW 2.3)

Skrypt bez okna, w katalogu `GUI` (robot zbazowany albo `--home`):

```
py -m tools.badania COM5 --axis X --start 100000 --target 250000 --lose 32 --lose-ms 300 --out dane
py -m tools.badania COM5 --axis Y --start 20000 --target 60000 --speed 80 --lose 64 --out dane
py -m tools.wskazniki dane\2026-12-08_1502_X_*.csv --png dane\X_lose.png --title "X, LOSE 32"
```

Dla każdego trybu (`OL`, `KOR`, `FFP`, `FFPI`) wykonuje ten sam ruch z tym samym zakłóceniem (`LOSE`),
zapisuje przebieg (`LOG` + `DUMP`) do CSV `RRRR-MM-DD_HHMM_<oś>_<tryb>.csv` (t_ms, r_um, y_um, e_um, u, flagi)
i tabelę wskaźników `..._wyniki.md`.
Bufor logu w sterowniku mieści 3000 próbek: przy próbce co 1 ms ruch do 3 s (X 150 mm ≈ 2,6 s, Y 40 mm przy 80% ≈ 2,4 s),
dłuższe ruchy z `--div 2`. Na koniec przywraca tryb `KOR`. Wymaga matplotlib tylko do wykresów.

