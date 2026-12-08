/*
 * test_main.c - testy firmware na symulatorze.
 * Uruchomienie:  make -C test        (albo: cd test && make)
 */
#include "sim.h"
#include "robot.h"
#include "motion.h"
#include "encoder.h"
#include "gripper.h"
#include "board.h"
#include "poscontrol.h"
#include "datalog.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int g_fail, g_pass;

#define CHECK(cond, ...) do {                                   \
    if (cond) { g_pass++; }                                     \
    else { g_fail++; printf("  FAIL %s:%d: ", __FILE__, __LINE__); \
           printf(__VA_ARGS__); printf("\n"); }                 \
} while (0)

/* Zwraca wskaźnik na początek linii zaczynającej się od prefix, albo NULL. */
static const char *find_line(const char *prefix)
{
    const char *out = sim_output();
    size_t n = strlen(prefix);
    if (strncmp(out, prefix, n) == 0) return out;
    const char *p = out;
    while ((p = strchr(p, '\n')) != NULL) {
        p++;
        if (strncmp(p, prefix, n) == 0) return p;
    }
    return NULL;
}

static bool wait_line(const char *prefix, uint32_t timeout_ms)
{
    for (uint32_t t = 0; t <= timeout_ms; t++) {
        if (find_line(prefix)) return true;
        sim_run_ms(1);
    }
    return false;
}

static void cmd(const char *line)
{
    char buf[160];
    snprintf(buf, sizeof buf, "%s\n", line);
    sim_send(buf);
    sim_run_ms(1);
}

static bool home_ok(void)
{
    sim_output_clear();
    cmd("#100 HOME");
    return wait_line("#100 DONE", 60000);
}

static void dump_tail(void)
{
    const char *o = sim_output();
    size_t n = strlen(o);
    printf("    --- ostatnie wyjście ---\n%s\n", n > 600 ? o + n - 600 : o);
}

/* ------------------------------------------------------------------ */

static void test_boot_and_protocol(void)
{
    printf("[protokół]\n");
    sim_reset(100000, 50000);
    sim_run_ms(2);
    CHECK(find_line("BOOT " FW_VERSION), "brak BOOT");

    cmd("#1 PING");
    CHECK(find_line("#1 OK " FW_VERSION), "PING");

    cmd("#11 INFO");
    {
        char want[96];
        const AxisConfig *cx = &g_axis_cfg[AXIS_X], *cy = &g_axis_cfg[AXIS_Y];
        snprintf(want, sizeof want, "#11 OK X %ld %ld %ld Y %ld %ld %ld",
                 (long)cx->soft_min_um, (long)cx->soft_max_um, (long)cx->cal_um,
                 (long)cy->soft_min_um, (long)cy->soft_max_um, (long)cy->cal_um);
        CHECK(find_line(want), "INFO");
    }

    cmd("#2 move 300000 100000");
    CHECK(find_line("#2 ERR NOT_HOMED"), "MOVE przed bazowaniem");

    cmd("#3 FLY");
    CHECK(find_line("#3 ERR UNKNOWN"), "nieznana komenda");

    cmd("#4 MOVE 1 2 3 4 5");
    CHECK(find_line("#4 ERR ARGS"), "za dużo argumentów");

    cmd("#5 JOG Q 100");
    CHECK(find_line("#5 ERR ARGS"), "zła oś");

    cmd("#6 MOVE 12x 100");
    CHECK(find_line("#6 ERR ARGS"), "zła liczba");

    /* dwie komendy w jednym pakiecie + komenda pocięta na kawałki */
    sim_send("#7 PING\n#8 PING\n#9 PI");
    sim_run_ms(1);
    sim_send("NG\r\n");
    sim_run_ms(1);
    CHECK(find_line("#7 OK") && find_line("#8 OK") && find_line("#9 OK"), "sklejanie/cięcie linii");

    char longline[200];
    memset(longline, 'A', sizeof longline - 2);
    longline[sizeof longline - 2] = '\n';
    longline[sizeof longline - 1] = '\0';
    sim_send(longline);
    sim_run_ms(1);
    CHECK(find_line("#0 ERR LINE_TOO_LONG"), "za długa linia");
    cmd("#10 PING");
    CHECK(find_line("#10 OK"), "po za długiej linii parser działa dalej");

    sim_run_ms(120);
    CHECK(find_line("ST IDLE 0 "), "telemetria ST");
}

static void test_homing(void)
{
    printf("[bazowanie]\n");
    sim_reset(100000, 50000);
    bool ok = home_ok();
    CHECK(ok, "HOME nie zakończony");
    if (!ok) { dump_tail(); return; }

    CHECK(robot_homed(), "flaga homed");
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        const AxisConfig *c = &g_axis_cfg[ax];
        double err = fabs(g_sim[ax].pos_um - c->soft_min_um);
        double step = g_sim[ax].um_per_step;
        CHECK(err <= 2 * step, "oś %s po bazowaniu: fizycznie %.1f um, oczekiwane %d",
              c->name, g_sim[ax].pos_um, c->soft_min_um);
        CHECK(!g_sim[ax].pulse_active, "STEP w stanie spoczynku");
        CHECK(g_sim[ax].min_pulse_gap >= 2, "odstęp impulsów %u tick", g_sim[ax].min_pulse_gap);
    }

    /* start na wciśniętej krańcówce */
    sim_reset(0, -500);
    ok = home_ok();
    CHECK(ok, "HOME ze startu na krańcówce");
    if (!ok) dump_tail();
    CHECK(fabs(g_sim[AXIS_Y].pos_um - g_axis_cfg[AXIS_Y].soft_min_um) <= 2 * g_sim[AXIS_Y].um_per_step,
          "Y po bazowaniu ze startu na krańcówce: %.1f", g_sim[AXIS_Y].pos_um);

    /* zero zawsze w tym samym miejscu niezależnie od pozycji startowej */
    double first = 0;
    for (int i = 0; i < 3; i++) {
        sim_reset(50000.0 + i * 123456.7, 20000);
        home_ok();
        if (i == 0) first = g_sim[AXIS_X].pos_um;
        CHECK(fabs(g_sim[AXIS_X].pos_um - first) <= g_sim[AXIS_X].um_per_step,
              "powtarzalność zera X: %.1f vs %.1f", g_sim[AXIS_X].pos_um, first);
    }

    /* krańcówka nigdy nie znaleziona */
    sim_reset(100000, 50000);
    g_sim[AXIS_X].min_switch_um = -1e9;
    sim_output_clear();
    cmd("#11 HOME");
    CHECK(wait_line("ALARM HOMING_FAILED_X", 60000), "brak alarmu gdy krańcówki nie ma");
    CHECK(find_line("#11 FAIL HOMING_FAILED_X"), "FAIL dla komendy HOME");
    CHECK(!robot_homed(), "homed po porażce");
}

static void test_moves(void)
{
    printf("[ruch + weryfikacja]\n");
    sim_reset(100000, 50000);
    home_ok();

    sim_output_clear();
    uint32_t t0 = sim_ticks();
    cmd("#20 MOVE 300000 150000");
    CHECK(find_line("#20 OK"), "ACK MOVE");
    bool ok = wait_line("#20 DONE", 20000);
    CHECK(ok, "MOVE nie zakończony");
    if (!ok) dump_tail();

    double secs = (sim_ticks() - t0) / (double)MOTION_TICK_HZ;
    printf("    czas ruchu 299 mm na X: %.2f s\n", secs);

    long dx = 0, dy = 0;
    const char *l = find_line("#20 DONE");
    if (l) sscanf(l, "#20 DONE %ld %ld", &dx, &dy);
    CHECK(labs(dx - 300000) <= g_axis_cfg[AXIS_X].tolerance_um, "DONE X=%ld", dx);
    CHECK(labs(dy - 150000) <= g_axis_cfg[AXIS_Y].tolerance_um, "DONE Y=%ld", dy);
    CHECK(fabs(g_sim[AXIS_X].pos_um - 300000) <= g_axis_cfg[AXIS_X].tolerance_um,
          "fizycznie X=%.1f", g_sim[AXIS_X].pos_um);
    CHECK(fabs(g_sim[AXIS_Y].pos_um - 150000) <= g_axis_cfg[AXIS_Y].tolerance_um,
          "fizycznie Y=%.1f", g_sim[AXIS_Y].pos_um);
    CHECK(!find_line("ALARM"), "nieoczekiwany alarm");

    /* poza zakresem */
    cmd("#21 MOVE 0 100000");
    CHECK(find_line("#21 ERR RANGE"), "soft limit min");
    cmd("#22 MOVE 100000 999999");
    CHECK(find_line("#22 ERR RANGE"), "soft limit max");

    /* zajęty */
    sim_output_clear();
    cmd("#23 MOVE 500000 50000");
    cmd("#24 MOVE 100000 50000");
    CHECK(find_line("#24 ERR BUSY"), "BUSY podczas ruchu");
    CHECK(wait_line("#23 DONE", 20000), "MOVE #23");

    /* wolniej = dłużej */
    sim_output_clear();
    t0 = sim_ticks();
    cmd("#25 MOVE 100000 50000 25");
    wait_line("#25 DONE", 60000);
    double slow = (sim_ticks() - t0) / (double)MOTION_TICK_HZ;
    printf("    ten sam rodzaj ruchu przy 25%%: %.2f s\n", slow);
    CHECK(slow > secs * 2, "prędkość %% nie działa");

    /* JOG */
    sim_output_clear();
    double before = g_sim[AXIS_Y].pos_um;
    cmd("#26 JOG Y -10000");
    CHECK(wait_line("#26 DONE", 5000), "JOG");
    CHECK(fabs(g_sim[AXIS_Y].pos_um - (before - 10000)) <= g_axis_cfg[AXIS_Y].tolerance_um,
          "JOG Y: %.1f", g_sim[AXIS_Y].pos_um);
    cmd("#27 JOG X -999999");
    CHECK(wait_line("#27 DONE", 30000), "JOG przycięty do soft limitu");
    CHECK(fabs(g_sim[AXIS_X].pos_um - 1000) <= g_axis_cfg[AXIS_X].tolerance_um,
          "JOG X przycięty: %.1f", g_sim[AXIS_X].pos_um);
}

static void test_correction(void)
{
    printf("[korekta enkoderowa]\n");
    sim_reset(100000, 50000);
    home_ok();

    /* zgubione kroki na obu osiach */
    sim_output_clear();
    cmd("#30 MOVE 200000 100000");
    g_sim[AXIS_X].lose_steps = 40;
    g_sim[AXIS_Y].lose_steps = 60;
    bool ok = wait_line("#30 DONE", 20000);
    CHECK(ok, "korekta po zgubionych krokach");
    if (!ok) dump_tail();
    CHECK(fabs(g_sim[AXIS_X].pos_um - 200000) <= g_axis_cfg[AXIS_X].tolerance_um,
          "X po korekcie %.1f", g_sim[AXIS_X].pos_um);
    CHECK(fabs(g_sim[AXIS_Y].pos_um - 100000) <= g_axis_cfg[AXIS_Y].tolerance_um,
          "Y po korekcie %.1f", g_sim[AXIS_Y].pos_um);

    /* mechanika Y o 2% inna niż kalibracja (np. zużyty pasek / zły przelicznik).
     * Stary algorytm przesuwał cel o korektę i kończył się "Limit korekt". */
    sim_reset(100000, 50000);
    home_ok();
    g_sim[AXIS_Y].um_per_step *= 1.02;
    sim_output_clear();
    cmd("#31 MOVE 200000 250000");
    ok = wait_line("#31 DONE", 20000);
    CHECK(ok, "zbieżność korekty przy błędzie przełożenia");
    if (!ok) dump_tail();
    CHECK(fabs(g_sim[AXIS_Y].pos_um - 250000) <= g_axis_cfg[AXIS_Y].tolerance_um,
          "Y %.1f", g_sim[AXIS_Y].pos_um);

    /* zablokowany silnik -> alarm po 3 próbach */
    sim_reset(100000, 50000);
    home_ok();
    g_sim[AXIS_X].stalled = true;
    sim_output_clear();
    cmd("#32 MOVE 300000 3000");
    CHECK(wait_line("ALARM POSITION_X", 30000), "alarm przy zablokowanym silniku");
    CHECK(find_line("#32 FAIL POSITION_X"), "FAIL dla komendy");
    CHECK(robot_state() == ST_ALARM, "stan ALARM");

    cmd("#33 MOVE 2000 4000");
    CHECK(find_line("#33 ERR ALARM"), "ruch zablokowany w alarmie");
    g_sim[AXIS_X].stalled = false;
    cmd("#34 RESET");
    CHECK(find_line("#34 OK") && robot_state() == ST_IDLE, "RESET");
    sim_output_clear();
    cmd("#35 MOVE 300000 3000");
    CHECK(wait_line("#35 DONE", 20000), "ruch po RESET");
}

/* Sterowanie otwarte (OL/KOR) musi dawać DOKŁADNIE te same impulsy co XY-FW 2.2.
 * Wartości referencyjne zmierzone na kodzie 2.2 (commit a38a837). */
static void open_loop_run(const char *line, const char *done, uint32_t *ticks, uint64_t hash[AXIS_COUNT],
                          uint32_t gap[AXIS_COUNT])
{
    sim_output_clear();
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        g_sim[ax].pulse_hash = 0;
        g_sim[ax].min_pulse_gap = UINT32_MAX;
    }
    uint32_t t0 = sim_ticks();
    cmd(line);
    wait_line(done, 60000);
    *ticks = sim_ticks() - t0;
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        hash[ax] = g_sim[ax].pulse_hash;
        gap[ax] = g_sim[ax].min_pulse_gap;
    }
}

static void test_open_loop_unchanged(void)
{
    printf("[sterowanie otwarte = 2.2]\n");
    static const struct { const char *line, *done; } mv[3] = {
        { "#60 MOVE 300000 150000",    "#60 DONE" },
        { "#61 MOVE 100000 250000 50", "#61 DONE" },
        { "#62 JOG X -50000",          "#62 DONE" },
    };
    static const uint32_t ref_ticks[3] = { 69690, 93080, 10310 };
    static const uint64_t ref_hash[3][AXIS_COUNT] = {
        { 0x768dabc0b97a27b4ull, 0xe0e462fed5bfdfd9ull },
        { 0xa5880626febd6648ull, 0xd183eb1df10da36bull },
        { 0xc82bb8d3be67df88ull, 0x0ull },
    };
    static const uint32_t ref_gap[3][AXIS_COUNT] = { { 5, 2 }, { 10, 4 }, { 5, UINT32_MAX } };

    sim_reset(100000, 50000);
    home_ok();
    for (int i = 0; i < 3; i++) {
        uint32_t ticks, gap[AXIS_COUNT];
        uint64_t hash[AXIS_COUNT];
        open_loop_run(mv[i].line, mv[i].done, &ticks, hash, gap);
        CHECK(ticks == ref_ticks[i], "ruch %d: %u ticków zamiast %u", i, ticks, ref_ticks[i]);
        for (int ax = 0; ax < AXIS_COUNT; ax++) {
            CHECK(hash[ax] == ref_hash[i][ax], "ruch %d oś %d: inne impulsy", i, ax);
            CHECK(gap[ax] == ref_gap[i][ax], "ruch %d oś %d: min_pulse_gap %u zamiast %u", i, ax, gap[ax], ref_gap[i][ax]);
        }
    }
}

static void test_limits_and_estop(void)
{
    printf("[krańcówki i E-STOP]\n");
    sim_reset(100000, 50000);
    home_ok();

    /* krańcówka MAX bliżej niż soft limit -> alarm, oś staje natychmiast */
    g_sim[AXIS_X].max_switch_um = 400000;
    sim_output_clear();
    cmd("#40 MOVE 500000 50000");
    CHECK(wait_line("ALARM LIMIT_X_MAX", 20000), "alarm krańcówki MAX");
    CHECK(find_line("#40 FAIL LIMIT_X_MAX"), "FAIL komendy");
    sim_run_ms(10);
    double overrun = g_sim[AXIS_X].pos_um - 400000;
    CHECK(overrun >= 0 && overrun < 3 * g_sim[AXIS_X].um_per_step, "wybieg za krańcówkę %.1f um", overrun);
    CHECK(!motion_any_busy(), "osie stoją");

    cmd("#41 RESET");
    cmd("#42 JOG X 1000");
    CHECK(find_line("#42 ERR LIMIT"), "jazda w stronę wciśniętej krańcówki");
    sim_output_clear();
    cmd("#43 JOG X -5000");
    CHECK(wait_line("#43 DONE", 5000), "zjazd z krańcówki");

    /* MIN w trakcie zwykłej pracy = alarm (stary kod po cichu zerował pozycję) */
    sim_reset(100000, 50000);
    home_ok();
    g_sim[AXIS_Y].min_switch_um = 30000;   /* "przesunięta" krańcówka */
    sim_output_clear();
    cmd("#44 MOVE 100000 20000");
    CHECK(wait_line("ALARM LIMIT_Y_MIN", 20000), "MIN podczas pracy = alarm");
    CHECK(robot_homed(), "pozycja nadal znana (enkoder)");

    /* szpilka EMI: zbocze bez aktywnego wejścia jest ignorowane */
    sim_reset(100000, 50000);
    home_ok();
    sim_output_clear();
    cmd("#45 MOVE 300000 100000");
    sim_run_ms(200);
    sim_force_edge(LIM_X_MAX);
    sim_force_edge(LIM_Y_MIN);
    CHECK(wait_line("#45 DONE", 20000), "szpilka przerwała ruch");
    CHECK(!find_line("ALARM"), "szpilka wywołała alarm");

    /* E-STOP z komendy */
    sim_output_clear();
    cmd("#46 MOVE 500000 200000");
    sim_run_ms(300);
    cmd("#47 ESTOP");
    CHECK(find_line("ALARM ESTOP") && find_line("#46 FAIL ESTOP"), "ESTOP komendą");
    sim_run_ms(5);
    CHECK(!motion_any_busy(), "ESTOP zatrzymał osie");

    /* E-STOP z przycisku */
    cmd("#48 RESET");
    sim_output_clear();
    cmd("#49 MOVE 100000 100000");
    sim_run_ms(300);
    g_sim_estop_pressed = true;
    sim_run_ms(2);
    CHECK(find_line("ALARM ESTOP"), "przycisk E-STOP");
    g_sim_estop_pressed = false;

    /* STOP bez alarmu */
    cmd("#50 RESET");
    sim_output_clear();
    cmd("#51 MOVE 400000 200000");
    sim_run_ms(300);
    cmd("#52 STOP");
    CHECK(find_line("#51 FAIL STOPPED") && find_line("#52 OK"), "STOP");
    CHECK(robot_state() == ST_IDLE, "po STOP stan IDLE");
}

static void test_calibration(void)
{
    printf("[kalibracja]\n");
    sim_reset(200000, 100000);
    sim_output_clear();
    cmd("#60 CAL");
    bool ok = wait_line("#60 DONE", 120000);
    CHECK(ok, "CAL nie zakończona");
    if (!ok) { dump_tail(); return; }

    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        const AxisConfig *c = &g_axis_cfg[ax];
        char prefix[16];
        snprintf(prefix, sizeof prefix, "CAL %s ", c->name);
        const char *l = find_line(prefix);
        CHECK(l != NULL, "brak linii %s", prefix);
        if (!l) continue;
        long steps = 0, counts = 0;
        sscanf(l + strlen(prefix), "%ld %ld", &steps, &counts);
        printf("    %s", l);
        printf("%s", strchr(l, '\n') ? "" : "\n");
        CHECK(labs(steps - c->cal_steps) <= 2, "%s kroki %ld vs %d", c->name, steps, c->cal_steps);
        /* oś staje najpóźniej 1 krok za krańcówką; na Y to ~6 impulsów */
        long tol = 2L * c->cal_counts / c->cal_steps + 1;
        CHECK(labs(counts - c->cal_counts) <= tol, "%s impulsy %ld vs %d", c->name, counts, c->cal_counts);
    }
}

static void test_profile(void)
{
    printf("[profil prędkości]\n");
    sim_reset(100000, 50000);
    home_ok();
    sim_output_clear();

    /* pomiar prędkości chwilowej X podczas długiego ruchu */
    cmd("#70 MOVE 600000 3000");
    double max_v = 0, prev = g_sim[AXIS_X].pos_um;
    for (int i = 0; i < 12000; i++) {
        sim_run_ms(1);
        double v = (g_sim[AXIS_X].pos_um - prev) * 1000.0;  /* um/s */
        prev = g_sim[AXIS_X].pos_um;
        if (v > max_v) max_v = v;
        if (find_line("#70 DONE")) break;
    }
    double expect = g_axis_cfg[AXIS_X].max_speed * g_sim[AXIS_X].um_per_step;
    printf("    maks. prędkość X: %.1f mm/s (konfiguracja: %.1f mm/s)\n", max_v / 1000, expect / 1000);
    CHECK(max_v < expect * 1.1 && max_v > expect * 0.85, "prędkość maksymalna");
    CHECK(find_line("#70 DONE"), "ruch zakończony");
}

/* ------------------------------------------------------------------ */
/* Sortowanie                                                           */
/* ------------------------------------------------------------------ */

#define SAFE_Y     20000
#define PICK_X     50000
#define PICK_Y     250000

/* Pilnuje zasady "X tylko na wysokości SAFE": gdy chwytak jest poniżej SAFE,
 * X nie może odjechać o więcej niż 1 mm od miejsca, w którym zszedł w dół. */
static double g_low_entry_x;
static bool   g_low;
static double g_worst_low_dx;

static void watch_step(void)
{
    double x = g_sim[AXIS_X].pos_um, y = g_sim[AXIS_Y].pos_um;
    bool low = y > SAFE_Y + 1000.0;
    if (low && !g_low) g_low_entry_x = x;
    if (low) {
        double dx = fabs(x - g_low_entry_x);
        if (dx > g_worst_low_dx) g_worst_low_dx = dx;
    }
    g_low = low;
}

static bool wait_watch(const char *prefix, uint32_t timeout_ms)
{
    for (uint32_t t = 0; t <= timeout_ms; t++) {
        if (find_line(prefix)) return true;
        sim_run_ms(1);
        watch_step();
    }
    return false;
}

static void setup_recipe(void)
{
    sim_output_clear();
    cmd("#200 PICK 50000 250000");
    cmd("#201 SAFE 20000");
    /* magazyn 1: 3 w rzędzie, 2 warstwy po 25 mm; magazyn 2: 2 obok siebie */
    cmd("#202 BIN 1 200000 280000 30000 25000 3 2");
    cmd("#203 BIN 2 400000 280000 -30000 25000 2 1");
    cmd("#204 RULE METAL 1");
    cmd("#205 RULE WOOD 2");
    cmd("#206 GRIPCFG 1100 1900 300");
    for (int i = 200; i <= 206; i++) {
        char want[16];
        snprintf(want, sizeof want, "#%d OK", i);
        CHECK(find_line(want), "konfiguracja %s", want);
    }
}

static bool placed_at(int idx, double x, double y, bool metal)
{
    if (idx >= g_world.placed_n) return false;
    return fabs(g_world.placed[idx].x_um - x) <= 300 && fabs(g_world.placed[idx].y_um - y) <= 100 &&
           g_world.placed[idx].metal == metal;
}

static bool place_one(bool metal, const char *expect_ev)
{
    sim_output_clear();
    sim_feed(metal);
    bool ok = wait_watch(expect_ev, 240000);
    if (!ok) { printf("    brak '%s'\n", expect_ev); dump_tail(); }
    return ok;
}

static void test_sort_commands(void)
{
    printf("[sortowanie: komendy i receptura]\n");
    sim_flash_erase();
    sim_reset(100000, 50000);
    sim_run_ms(5);
    CHECK(find_line("EV RECIPE DEFAULT"), "pusta pamięć -> receptura domyślna");

    sim_output_clear();
    cmd("#1 RECIPE");
    CHECK(find_line("#1 OK MISSING PICK"), "receptura bez punktu pobrania");
    CHECK(find_line("RCP SAFE 3000"), "domyślne SAFE = soft_min Y");

    cmd("#2 RUN");
    CHECK(find_line("#2 ERR NOT_HOMED"), "RUN przed bazowaniem");

    cmd("#3 PICK 700000 100000");
    CHECK(find_line("#3 ERR RANGE"), "PICK poza zakresem");
    cmd("#4 BIN 4 1 1 0 0 1 1");
    CHECK(find_line("#4 ERR ARGS"), "zły numer magazynu");
    cmd("#5 RULE PLASTIC 1");
    CHECK(find_line("#5 ERR ARGS"), "nieznany rodzaj klocka");
    cmd("#6 RULE 1");
    CHECK(find_line("#6 ERR ARGS"), "RULE bez rodzaju");

    /* chwytak */
    cmd("#10 GRIP OPEN");
    CHECK(find_line("#10 OK") && g_world.servo_us == GRIP_DEFAULT_OPEN_US, "GRIP OPEN (%u us)", g_world.servo_us);
    cmd("#11 GRIP 1500");
    CHECK(find_line("#11 OK") && g_world.servo_us == 1500, "GRIP <us>");
    cmd("#12 GRIP 3000");
    CHECK(find_line("#12 ERR ARGS"), "GRIP poza zakresem serwa");
    cmd("#13 GRIP FOO");
    CHECK(find_line("#13 ERR ARGS"), "GRIP nieznane słowo");
    cmd("#14 GRIPCFG 900 2100 250");
    cmd("#15 grip close");
    CHECK(find_line("#15 OK") && g_world.servo_us == 2100, "GRIPCFG zmienia pozycję zamknięcia");

    /* czujniki */
    sim_feed(true);
    sim_run_ms(60);
    sim_output_clear();
    cmd("#16 IO");
    CHECK(find_line("#16 OK 1 1"), "IO: obecny, metal");
    sim_run_ms(60);
    CHECK(find_line("ST IDLE 0 ") && strstr(sim_output(), " 03 CLOSED"), "ST zawiera czujniki i chwytak");
    g_world.on_ramp = false;
    sim_run_ms(60);

    /* zapis i odczyt z flash */
    CHECK(home_ok(), "bazowanie");
    setup_recipe();
    sim_output_clear();
    cmd("#20 RECIPE");
    CHECK(find_line("#20 OK READY"), "receptura kompletna");
    CHECK(find_line("RCP BIN 2 400000 280000 -30000 25000 2 1 1"), "zrzut magazynu");
    cmd("#21 SAVE");
    CHECK(find_line("#21 OK"), "SAVE");

    sim_reset(100000, 50000);
    sim_run_ms(5);
    CHECK(find_line("EV RECIPE LOADED"), "receptura wczytana po restarcie");
    sim_output_clear();
    cmd("#22 RECIPE");
    CHECK(find_line("#22 OK READY") && find_line("RCP GRIP 1100 1900 300"), "receptura po restarcie");

    cmd("#23 SAFE 260000");
    sim_output_clear();
    cmd("#24 RECIPE");
    CHECK(find_line("#24 OK MISSING SAFE"), "SAFE poniżej punktu pobrania");
    cmd("#25 LOAD");
    sim_output_clear();
    cmd("#26 RECIPE");
    CHECK(find_line("RCP SAFE 20000"), "LOAD przywraca zapisaną recepturę");

    /* stos wyższy niż wysokość przejazdu */
    cmd("#27 BIN 1 200000 280000 30000 25000 3 20");
    sim_output_clear();
    cmd("#28 RECIPE");
    CHECK(find_line("#28 OK MISSING BIN1"), "stos sięga ponad SAFE");
}

static void test_sort_cycle(void)
{
    printf("[sortowanie: cykl]\n");
    sim_flash_erase();
    sim_reset(300000, 100000);
    CHECK(home_ok(), "bazowanie");
    setup_recipe();

    g_low = false;
    g_worst_low_dx = 0;
    sim_output_clear();
    cmd("#30 RUN");
    CHECK(find_line("#30 OK"), "RUN");
    CHECK(wait_watch("SO WAIT", 120000), "dojazd do pozycji oczekiwania");
    CHECK(fabs(g_sim[AXIS_X].pos_um - PICK_X) < 300 && fabs(g_sim[AXIS_Y].pos_um - SAFE_Y) < 100,
          "czeka nad pobraniem na SAFE (%.0f, %.0f)", g_sim[AXIS_X].pos_um, g_sim[AXIS_Y].pos_um);
    CHECK(g_world.servo_us == 1100, "chwytak otwarty przed pracą");

    sim_output_clear();
    cmd("#31 MOVE 100000 100000");
    CHECK(find_line("#31 ERR BUSY"), "MOVE w trakcie sortowania");
    cmd("#32 PICK 60000 250000");
    CHECK(find_line("#32 ERR BUSY"), "edycja receptury w trakcie sortowania");
    cmd("#33 RUN");
    CHECK(find_line("#33 ERR BUSY"), "drugi RUN");

    /* metal -> magazyn 1, kolejno sloty w rzędzie, potem druga warstwa */
    CHECK(place_one(true, "EV PLACED 1 1 METAL"), "metal 1");
    CHECK(find_line("EV PART METAL"), "zdarzenie rozpoznania");
    CHECK(placed_at(0, 200000, 280000, true), "metal 1 w slocie (200, 280)");
    CHECK(place_one(false, "EV PLACED 2 1 WOOD"), "drewno 1");
    CHECK(placed_at(1, 400000, 280000, false), "drewno 1 w slocie (400, 280)");
    CHECK(place_one(true, "EV PLACED 1 2 METAL"), "metal 2");
    CHECK(place_one(true, "EV PLACED 1 3 METAL"), "metal 3");
    CHECK(place_one(true, "EV PLACED 1 4 METAL"), "metal 4 (druga warstwa)");
    CHECK(placed_at(2, 230000, 280000, true) && placed_at(3, 260000, 280000, true), "rząd w X co 30 mm");
    CHECK(placed_at(4, 200000, 255000, true), "druga warstwa 25 mm wyżej (%.0f, %.0f)",
          g_world.placed[4].x_um, g_world.placed[4].y_um);
    CHECK(place_one(false, "EV PLACED 2 2 WOOD"), "drewno 2");
    CHECK(placed_at(5, 370000, 280000, false), "ujemne dx: drugi klocek na lewo");
    CHECK(g_worst_low_dx < 1000, "X porusza się tylko na wysokości SAFE (najgorzej %.0f um nisko)",
          g_worst_low_dx);

    /* magazyn 2 pełny (2 sloty) */
    sim_output_clear();
    sim_feed(false);
    CHECK(wait_watch("EV BIN_FULL 2", 40000), "pełny magazyn zgłoszony");
    sim_run_ms(500);
    CHECK(g_world.on_ramp && g_world.placed_n == 6, "przy pełnym magazynie klocek zostaje na rampie");
    CHECK(strstr(sim_output(), "SO FULL"), "stan FULL");
    cmd("#34 FILL 2 0");
    sim_output_clear();
    CHECK(wait_watch("EV PLACED 2 1 WOOD", 240000), "po opróżnieniu sortuje dalej");
    CHECK(placed_at(6, 400000, 280000, false), "znów pierwszy slot");

    /* nieudany chwyt: jedna próba ponowna, potem alarm */
    g_world.grip_fail_count = 1;
    CHECK(place_one(true, "EV PLACED 1 5 METAL"), "chwyt udany za drugim razem");
    CHECK(find_line("EV GRIP_RETRY 1"), "zgłoszona ponowna próba");

    g_world.grip_fail_count = 2;
    sim_output_clear();
    sim_feed(true);
    CHECK(wait_watch("ALARM GRIP_FAILED", 240000), "alarm po dwóch nieudanych chwytach");
    CHECK(find_line("EV STOPPED GRIP_FAILED"), "sorter zatrzymany");
    CHECK(robot_state() == ST_ALARM && !motion_any_busy(), "robot w alarmie, osie stoją");
    g_world.grip_fail_count = 0;
    g_world.on_ramp = false;
    sim_output_clear();
    cmd("#35 RESET");
    cmd("#36 RUN");
    CHECK(find_line("#36 OK"), "RUN po skasowaniu alarmu");
    CHECK(wait_watch("SO WAIT", 120000), "wraca nad pobranie");

    /* klocek zabrany ręcznie, zanim robot dojechał */
    sim_output_clear();
    sim_feed(true);
    CHECK(wait_watch("SO TO_PICK", 20000), "rusza po klocek");
    sim_run_ms(300);
    g_world.on_ramp = false;
    CHECK(wait_watch("EV PART_LOST", 120000), "zgubiony klocek wykryty");
    CHECK(wait_watch("SO WAIT", 120000), "wraca do czekania");

    /* PAUSE w trakcie cyklu: klocek zostaje odłożony, potem stop */
    sim_output_clear();
    sim_feed(true);
    CHECK(wait_watch("SO TO_PICK", 20000), "rusza po klocek");
    cmd("#37 PAUSE");
    CHECK(wait_watch("EV STOPPED PAUSED", 240000), "pauza po cyklu");
    CHECK(find_line("EV PLACED 1 6 METAL"), "klocek w trakcie pauzy dokończony");
    CHECK(!g_world.in_gripper, "chwytak pusty po pauzie");
    sim_feed(false);
    sim_run_ms(2000);
    CHECK(g_world.on_ramp, "po pauzie nowy klocek nie jest brany");

    /* STOP w trakcie przenoszenia: klocek zostaje w chwytaku, nie spada */
    sim_output_clear();
    cmd("#38 RUN");
    CHECK(wait_watch("SO TO_PLACE", 240000), "przenosi klocek");
    sim_run_ms(200);
    cmd("#39 STOP");
    CHECK(find_line("EV STOPPED STOP"), "STOP zatrzymuje sortowanie");
    sim_run_ms(50);
    CHECK(robot_state() == ST_IDLE && !motion_any_busy(), "robot stoi");
    CHECK(g_world.in_gripper && gripper_state() == GRIP_CLOSED, "klocek nadal w chwytaku");
    cmd("#40 MOVE 300000 20000");
    CHECK(wait_line("#40 DONE", 30000), "po STOP ruchy ręczne znowu działają");

    /* E-STOP przyciskiem w trakcie cyklu */
    cmd("#41 GRIP OPEN");
    cmd("#43 FILL 1 0");
    sim_run_ms(500);
    sim_output_clear();
    cmd("#42 RUN");
    sim_feed(true);
    bool lifting = wait_watch("SO LIFT", 240000);
    CHECK(lifting, "podnosi klocek");
    if (!lifting) dump_tail();
    g_sim_estop_pressed = true;
    sim_run_ms(5);
    g_sim_estop_pressed = false;
    sim_run_ms(20);
    CHECK(find_line("EV STOPPED ALARM") && robot_state() == ST_ALARM, "E-STOP zatrzymuje sortowanie");
}

static void test_sort_autofeed(void)
{
    printf("[sortowanie: 20 klocków z podajnika]\n");
    sim_flash_erase();
    sim_reset(300000, 100000);
    CHECK(home_ok(), "bazowanie");
    setup_recipe();
    cmd("#50 BIN 1 200000 280000 30000 25000 5 4");
    cmd("#51 BIN 2 400000 280000 30000 25000 5 4");
    g_world.auto_feed = true;
    g_world.feed_delay_ms = 500;
    g_low = false;
    g_worst_low_dx = 0;
    sim_output_clear();
    cmd("#52 RUN");
    uint32_t t0 = sim_ticks();
    for (int i = 0; i < 3600000 && g_world.placed_n < 20; i++) { sim_run_ms(1); watch_step(); }
    double sec = (sim_ticks() - t0) / (double)MOTION_TICK_HZ;
    CHECK(g_world.placed_n >= 20, "odłożono %d klocków", g_world.placed_n);

    int metal_ok = 0, wood_ok = 0, wrong = 0;
    for (int i = 0; i < g_world.placed_n; i++) {
        bool in_bin1 = g_world.placed[i].x_um < 330000;
        if (g_world.placed[i].metal && in_bin1) metal_ok++;
        else if (!g_world.placed[i].metal && !in_bin1) wood_ok++;
        else wrong++;
    }
    CHECK(wrong == 0, "każdy klocek w swoim magazynie (metal %d, drewno %d, źle %d)", metal_ok, wood_ok, wrong);
    CHECK(g_worst_low_dx < 1000, "X tylko na SAFE (%.0f um)", g_worst_low_dx);
    CHECK(robot_state() != ST_ALARM, "bez alarmów");
    printf("    20 klocków w %.0f s (%.1f s/klocek, w tym %.1f s czekania na podajnik)\n",
           sec, sec / 20, g_world.feed_delay_ms / 1000.0);
    g_world.auto_feed = false;
}
/* ------------------------------------------------------------------ */
/* Tryb serwisowy                                                       */
/* ------------------------------------------------------------------ */

/* Wartości z linii "#id DONE <kroki> <impulsy> <krańcówka>" */
static bool parse_done(int id, long *steps, long *enc, char *lim)
{
    char pre[24];
    snprintf(pre, sizeof pre, "#%d DONE ", id);
    const char *l = find_line(pre);
    if (!l) return false;
    return sscanf(l + strlen(pre), "%ld %ld %15s", steps, enc, lim) == 3;
}

static void test_service(void)
{
    printf("[tryb serwisowy]\n");
    sim_reset(300000, 150000);
    CHECK(home_ok(), "bazowanie");

    sim_output_clear();
    cmd("#1 TMOVE X 100");
    CHECK(find_line("#1 ERR NOT_SERVICE"), "TMOVE poza serwisem");
    cmd("#2 SERVICE ON");
    CHECK(find_line("#2 OK") && find_line("EV SERVICE ON"), "wejście do serwisu");
    sim_run_ms(60);
    CHECK(robot_state() == ST_SERVICE && !robot_homed(), "stan SERVICE, bazowanie skasowane");
    CHECK(strstr(sim_output(), "ST SERVICE 0 "), "telemetria pokazuje SERVICE");

    cmd("#3 MOVE 100000 100000");
    CHECK(find_line("#3 ERR BUSY"), "zwykły MOVE w serwisie zablokowany");
    cmd("#4 HOME");
    CHECK(find_line("#4 ERR BUSY"), "HOME w serwisie zablokowany");
    cmd("#5 RUN");
    CHECK(find_line("#5 ERR BUSY"), "sortowanie w serwisie zablokowane");

    cmd("#6 TCFG");
    {
        char want[64];
        const AxisConfig *cx = &g_axis_cfg[AXIS_X];
        snprintf(want, sizeof want, "#6 OK X %ld %ld %ld %lu", (long)cx->cal_um, (long)cx->cal_steps,
                 (long)cx->cal_counts, (unsigned long)cx->max_speed);
        CHECK(find_line(want), "TCFG zwraca parametry osi");
    }

    /* ruch bez sprzężenia: kroki i impulsy */
    double x0 = g_sim[AXIS_X].pos_um;
    sim_output_clear();
    cmd("#10 TMOVE X 1000 800");
    CHECK(find_line("#10 OK"), "TMOVE przyjęty");
    CHECK(wait_line("#10 DONE", 10000), "TMOVE zakończony");
    long st = 0, en = 0; char lim[16] = "";
    CHECK(parse_done(10, &st, &en, lim) && st == 1000 && strcmp(lim, "NONE") == 0, "1000 kroków, bez krańcówki");
    long exp_en = 1000L * g_axis_cfg[AXIS_X].cal_counts / g_axis_cfg[AXIS_X].cal_steps;
    CHECK(labs(en - exp_en) <= 2, "impulsy enkodera X: %ld (oczekiwane ~%ld)", en, exp_en);
    CHECK(fabs(g_sim[AXIS_X].pos_um - x0 - 1000 * g_sim[AXIS_X].um_per_step) < 1.0, "oś przejechała 1000 kroków");

    sim_output_clear();
    cmd("#11 TMOVE Y 300 600");
    long exp_y = 300L * g_axis_cfg[AXIS_Y].cal_counts / g_axis_cfg[AXIS_Y].cal_steps;
    CHECK(wait_line("#11 DONE", 10000) && parse_done(11, &st, &en, lim) && st == 300 && labs(en - exp_y) <= 6,
          "Y: %ld kroków, %ld impulsów (oczekiwane ~%ld)", st, en, exp_y);

    /* dojazd do krańcówki: zatrzymanie w przerwaniu i nazwa krańcówki */
    sim_output_clear();
    cmd("#12 TMOVE X -30000 1500");
    CHECK(wait_line("#12 DONE", 30000) && parse_done(12, &st, &en, lim), "jazda do X_MIN");
    CHECK(strcmp(lim, "X_MIN") == 0 && st > -30000, "zatrzymanie na X_MIN po %ld krokach (%s)", st, lim);
    CHECK(g_sim[AXIS_X].pos_um <= 0 && g_sim[AXIS_X].pos_um > -200, "oś stoi tuż za punktem zadziałania");

    sim_output_clear();
    cmd("#13 TMOVE X -100");
    CHECK(find_line("#13 ERR LIMIT"), "ruch w stronę wciśniętej krańcówki odrzucony");

    /* odjazd z krańcówki jest ograniczony do home_backoff (3 mm = 101 kroków) */
    sim_output_clear();
    cmd("#14 TMOVE X 5000");
    long exp_back = ((long long)g_axis_cfg[AXIS_X].home_backoff_um * g_axis_cfg[AXIS_X].cal_steps
                     + g_axis_cfg[AXIS_X].cal_um / 2) / g_axis_cfg[AXIS_X].cal_um;
    CHECK(wait_line("#14 DONE", 10000) && parse_done(14, &st, &en, lim) && st == exp_back,
          "odjazd z wciśniętej krańcówki skrócony do %ld kroków (oczekiwane %ld)", st, exp_back);
    CHECK(!board_limit_active(LIM_X_MIN), "krańcówka puściła");

    /* zły kierunek: krańcówka MAX przy jeździe "w stronę MIN" - test widzi, która zadziałała */
    g_sim[AXIS_X].pos_um = 640000;
    sim_run_ms(5);
    sim_output_clear();
    cmd("#15 TMOVE X 2000 1000");
    CHECK(wait_line("#15 DONE", 10000) && parse_done(15, &st, &en, lim) && strcmp(lim, "X_MAX") == 0,
          "zatrzymanie na X_MAX (%s)", lim);

    /* STOP przerywa test */
    g_sim[AXIS_X].pos_um = 300000;
    sim_run_ms(5);
    sim_output_clear();
    cmd("#16 TMOVE X 5000 500");
    sim_run_ms(300);
    cmd("#17 STOP");
    CHECK(wait_line("#16 FAIL STOPPED", 1000), "STOP przerywa TMOVE");
    sim_run_ms(20);
    CHECK(robot_state() == ST_SERVICE && !motion_any_busy(), "po STOP nadal w serwisie, oś stoi");

    /* szpilki EMI i zbocza krańcówek */
    sim_output_clear();
    cmd("#18 TEDGES RESET");
    sim_force_edge(LIM_Y_MAX);            /* szpilka: wejście nieaktywne */
    sim_force_edge(LIM_Y_MAX);
    g_sim_estop_pressed = true;           /* B1 naciśnięty (symulator sam zgłasza zbocze EXTI) */
    sim_run_ms(5);
    g_sim_estop_pressed = false;
    cmd("#19 TEDGES");
    CHECK(find_line("#19 OK 0 0 0 0 1 0 0 0 2 0"), "TEDGES: 1 zbocze B1, 2 szpilki Y_MAX");
    CHECK(robot_state() == ST_SERVICE, "B1 w serwisie zatrzymuje, ale nie wyrzuca z trybu");

    /* B1 w trakcie testu */
    sim_output_clear();
    cmd("#20 TMOVE Y 2000 500");
    sim_run_ms(200);
    g_sim_estop_pressed = true;
    sim_run_ms(5);
    g_sim_estop_pressed = false;
    CHECK(wait_line("#20 DONE", 1000) && parse_done(20, &st, &en, lim) && strcmp(lim, "ESTOP") == 0 && st < 2000,
          "B1 zatrzymuje test (%s po %ld krokach)", lim, st);

    /* chwytak i zapis receptury działają w serwisie */
    cmd("#21 GRIP 1500");
    CHECK(find_line("#21 OK") && g_world.servo_us == 1500, "GRIP w serwisie");
    cmd("#22 SAVE");
    CHECK(find_line("#22 OK"), "SAVE w serwisie (osie stoją)");

    /* wyjście */
    sim_output_clear();
    cmd("#23 SERVICE OFF");
    CHECK(find_line("#23 OK") && robot_state() == ST_IDLE && !robot_homed(), "wyjście: IDLE, wymaga bazowania");
    cmd("#24 MOVE 100000 100000");
    CHECK(find_line("#24 ERR NOT_HOMED"), "po serwisie MOVE wymaga bazowania");
    CHECK(home_ok(), "bazowanie po serwisie");

    /* ESTOP z PC wyrzuca z serwisu i przerywa test */
    sim_output_clear();
    cmd("#30 SERVICE ON");
    cmd("#31 TMOVE X 3000 500");
    sim_run_ms(100);
    cmd("#32 ESTOP");
    sim_run_ms(5);
    CHECK(find_line("#31 FAIL ALARM") && find_line("EV SERVICE OFF ALARM") && robot_state() == ST_ALARM,
          "ESTOP: alarm, koniec serwisu");

    /* krańcówki niepodłączone: na schemacie wejście bez modułu wisi na 1 uF do masy = "wciśnięta" */
    cmd("#40 RESET");
    sim_output_clear();
    for (int i = 0; i < 4; i++) g_sim_force_limit[i] = true;
    sim_run_ms(5);
    cmd("#41 SERVICE ON");
    cmd("#42 TMOVE X 300");
    CHECK(find_line("#42 ERR LIMIT"), "bez krańcówek zwykły TMOVE odrzucony (wejścia czytają się jako wciśnięte)");
    cmd("#43 TLIMITS OFF");
    CHECK(find_line("#43 OK"), "TLIMITS OFF");
    g_sim[AXIS_X].pos_um = 300000;
    sim_run_ms(5);
    sim_output_clear();
    cmd("#44 TMOVE X 300 500");
    CHECK(wait_line("#44 DONE", 5000) && parse_done(44, &st, &en, lim) && st == 300 && strcmp(lim, "NONE") == 0,
          "bez krańcówek oś jedzie (%ld kroków, %s)", st, lim);
    sim_output_clear();
    cmd("#45 TMOVE X 20000 2000");
    long exp_cap = (100000LL * g_axis_cfg[AXIS_X].cal_steps + g_axis_cfg[AXIS_X].cal_um / 2) / g_axis_cfg[AXIS_X].cal_um;
    CHECK(wait_line("#45 DONE", 10000) && parse_done(45, &st, &en, lim) && st == exp_cap,
          "bez krańcówek ruch skrócony do 100 mm (%ld kroków, oczekiwane %ld)", st, exp_cap);
    sim_output_clear();
    cmd("#46 TMOVE Y 2000 500");
    sim_run_ms(200);
    g_sim_estop_pressed = true;
    sim_run_ms(5);
    g_sim_estop_pressed = false;
    CHECK(wait_line("#46 DONE", 1000) && parse_done(46, &st, &en, lim) && strcmp(lim, "ESTOP") == 0,
          "bez krańcówek B1 nadal zatrzymuje (%s)", lim);
    cmd("#47 SERVICE OFF");
    cmd("#48 SERVICE ON");
    sim_output_clear();
    cmd("#49 TMOVE X 300");
    CHECK(find_line("#49 ERR LIMIT"), "ponowne wejście w serwis: krańcówki znowu aktywne");
    cmd("#50 SERVICE OFF");
    for (int i = 0; i < 4; i++) g_sim_force_limit[i] = false;
    cmd("#51 RESET");

    /* wejście do serwisu z alarmu (diagnostyka alarmu) */
    sim_output_clear();
    cmd("#33 SERVICE ON");
    CHECK(find_line("#33 OK") && robot_state() == ST_SERVICE, "serwis z alarmu");
    cmd("#34 SERVICE OFF");
}

/* ------------------------------------------------------------------ */
/* Regulator położenia                                                  */
/* ------------------------------------------------------------------ */

static const CtrlMode k_modes[4] = { CTRL_OL, CTRL_KOR, CTRL_FFP, CTRL_FFPI };

static bool done_in_tol(int id, double x, double y)
{
    char want[32];
    snprintf(want, sizeof want, "#%d DONE", id);
    long dx = 0, dy = 0;
    const char *l = find_line(want);
    if (!l) return false;
    snprintf(want, sizeof want, "#%d DONE %%ld %%ld", id);
    sscanf(l, want, &dx, &dy);
    return labs(dx - (long)x) <= g_axis_cfg[AXIS_X].tolerance_um &&
           labs(dy - (long)y) <= g_axis_cfg[AXIS_Y].tolerance_um &&
           fabs(g_sim[AXIS_X].pos_um - x) <= g_axis_cfg[AXIS_X].tolerance_um &&
           fabs(g_sim[AXIS_Y].pos_um - y) <= g_axis_cfg[AXIS_Y].tolerance_um;
}

/* Czas ruchu MOVE 300000 150000 w danym trybie, bez zakłóceń [tick] */
static uint32_t ctrl_move_ticks(CtrlMode m, int id)
{
    char line[48], done[16];
    sim_reset(100000, 50000);
    poscontrol_set_mode(m);
    home_ok();
    sim_output_clear();
    snprintf(line, sizeof line, "#%d MOVE 300000 150000", id);
    snprintf(done, sizeof done, "#%d DONE", id);
    uint32_t t0 = sim_ticks();
    cmd(line);
    bool ok = wait_line(done, 30000);
    uint32_t t = sim_ticks() - t0;
    CHECK(ok, "%s: MOVE nie zakończony", poscontrol_mode_name(m));
    if (!ok) { dump_tail(); return t; }
    CHECK(done_in_tol(id, 300000, 150000), "%s: pozycja poza tolerancją (X %.1f, Y %.1f)",
          poscontrol_mode_name(m), g_sim[AXIS_X].pos_um, g_sim[AXIS_Y].pos_um);
    CHECK(!find_line("ALARM"), "%s: nieoczekiwany alarm", poscontrol_mode_name(m));
    for (int ax = 0; ax < AXIS_COUNT; ax++) {
        CHECK(g_sim[ax].min_pulse_gap >= 2, "%s: min_pulse_gap %u", poscontrol_mode_name(m),
              g_sim[ax].min_pulse_gap);
    }
    return t;
}

static void test_ctrl_modes(void)
{
    printf("[regulator: tryby]\n");
    for (int i = 0; i < 4; i++) {
        uint32_t t = ctrl_move_ticks(k_modes[i], 300 + i);
        printf("    %-4s: %.2f s, korekty X %u Y %u\n", poscontrol_mode_name(k_modes[i]),
               t / (double)MOTION_TICK_HZ, robot_last_corrections(AXIS_X), robot_last_corrections(AXIS_Y));
        if (k_modes[i] == CTRL_FFP || k_modes[i] == CTRL_FFPI) {
            CHECK(robot_last_corrections(AXIS_X) == 0 && robot_last_corrections(AXIS_Y) == 0,
                  "%s: korekty VERIFY przy ruchu bez zakłóceń", poscontrol_mode_name(k_modes[i]));
        }
    }
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static void test_ctrl_homing_open(void)
{
    printf("[regulator: bazowanie zawsze w OPEN]\n");
    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    CHECK(home_ok(), "HOME w FFPI");
    sim_output_clear();
    cmd("#310 CAL");
    CHECK(wait_line("#310 DONE", 90000), "CAL w FFPI");

    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    g_sim[AXIS_X].enc_flip = true;          /* zły enkoder nie przeszkadza w bazowaniu */
    CHECK(home_ok(), "HOME w FFPI z odwróconym enkoderem X");
    CHECK(!find_line("ALARM"), "alarm przy bazowaniu");
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static void test_ctrl_lost_steps(void)
{
    printf("[regulator: zgubione kroki w trakcie ruchu]\n");
    uint32_t t_kor = ctrl_move_ticks(CTRL_KOR, 320);

    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    home_ok();
    sim_output_clear();
    uint32_t t0 = sim_ticks();
    cmd("#321 MOVE 300000 150000");
    sim_run_ms(300);
    g_sim[AXIS_X].lose_steps = 32;
    g_sim[AXIS_Y].lose_steps = 64;
    bool ok = wait_line("#321 DONE", 30000);
    uint32_t t = sim_ticks() - t0;
    CHECK(ok, "FFPI: MOVE ze zgubionymi krokami");
    if (!ok) dump_tail();
    CHECK(done_in_tol(321, 300000, 150000), "FFPI: pozycja (X %.1f, Y %.1f)",
          g_sim[AXIS_X].pos_um, g_sim[AXIS_Y].pos_um);
    CHECK(robot_last_corrections(AXIS_X) == 0 && robot_last_corrections(AXIS_Y) == 0,
          "FFPI: korekty VERIFY X %u Y %u", robot_last_corrections(AXIS_X), robot_last_corrections(AXIS_Y));
    printf("    KOR bez zakłóceń %.2f s, FFPI ze stratą %.2f s\n",
           t_kor / (double)MOTION_TICK_HZ, t / (double)MOTION_TICK_HZ);
    CHECK(t <= t_kor + 300u * (MOTION_TICK_HZ / 1000u), "FFPI za wolno");
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static void test_ctrl_follow_alarm(void)
{
    printf("[regulator: alarm błędu nadążania]\n");
    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    g_sim[AXIS_X].enc_flip = true;
    home_ok();
    double x0 = g_sim[AXIS_X].pos_um;
    sim_output_clear();
    cmd("#330 MOVE 300000 3000");
    CHECK(wait_line("ALARM FOLLOW_X", 10000), "brak ALARM FOLLOW_X przy odwróconym enkoderze");
    CHECK(find_line("#330 FAIL FOLLOW_X"), "brak FAIL FOLLOW_X");
    sim_run_ms(50);
    double travel = fabs(g_sim[AXIS_X].pos_um - x0);
    printf("    przejazd do zatrzymania: %.2f mm\n", travel / 1000);
    CHECK(travel <= g_axis_cfg[AXIS_X].follow_err_um + 2000, "oś uciekła o %.0f um", travel);
    CHECK(robot_state() == ST_ALARM, "stan ALARM");

    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    home_ok();
    g_sim[AXIS_X].stalled = true;
    sim_output_clear();
    cmd("#331 MOVE 300000 3000");
    CHECK(wait_line("ALARM FOLLOW_X", 10000), "zablokowana oś: brak ALARM FOLLOW_X");
    CHECK(!find_line("ALARM POSITION_X"), "zablokowana oś: korekty zamiast FOLLOW");

    /* KOR: ten sam zablokowany silnik kończy się jak w 2.2 (POSITION po korektach) */
    poscontrol_set_mode(CTRL_KOR);
    cmd("#332 RESET");
    sim_output_clear();
    cmd("#333 MOVE 300000 3000");
    CHECK(wait_line("ALARM POSITION_X", 30000), "KOR: ALARM POSITION_X");
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static void test_ctrl_reversal(void)
{
    printf("[regulator: zawracanie]\n");
    sim_reset(100000, 50000);
    poscontrol_set_mode(CTRL_FFPI);
    home_ok();

    /* duża strata pod koniec ruchu */
    sim_output_clear();
    cmd("#340 JOG Y 100000");
    while (g_sim[AXIS_Y].pos_um < 90000 && sim_ticks() < 2000000000u) sim_run_ms(1);
    g_sim[AXIS_Y].lose_steps = 300;
    CHECK(wait_line("#340 DONE", 20000), "Y: strata 300 kroków pod koniec ruchu");
    CHECK(fabs(g_sim[AXIS_Y].pos_um - 103000) <= g_axis_cfg[AXIS_Y].tolerance_um, "Y %.1f", g_sim[AXIS_Y].pos_um);
    CHECK(robot_last_corrections(AXIS_Y) == 0, "Y: korekty VERIFY %u", robot_last_corrections(AXIS_Y));

    /* oś popchnięta do przodu na hamowaniu - regulator musi zawrócić */
    g_sim[AXIS_Y].min_dir_to_step = UINT32_MAX;
    g_sim[AXIS_Y].min_pulse_gap = UINT32_MAX;
    uint32_t dirs0 = g_sim[AXIS_Y].dir_changes;
    sim_output_clear();
    cmd("#341 JOG Y 50000");
    while (g_sim[AXIS_Y].pos_um < 150000 && sim_ticks() < 2000000000u) sim_run_ms(1);
    g_sim[AXIS_Y].pos_um += 1500;
    bool ok = wait_line("#341 DONE", 20000);
    CHECK(ok, "Y: ruch po popchnięciu");
    if (!ok) dump_tail();
    CHECK(fabs(g_sim[AXIS_Y].pos_um - 153000) <= g_axis_cfg[AXIS_Y].tolerance_um, "Y %.1f", g_sim[AXIS_Y].pos_um);
    CHECK(g_sim[AXIS_Y].dir_changes - dirs0 >= 2, "brak zawracania (%u zmian DIR)", g_sim[AXIS_Y].dir_changes - dirs0);
    printf("    zmiany DIR: %u, min DIR->STEP %u tick, min odstęp impulsów %u tick\n",
           g_sim[AXIS_Y].dir_changes - dirs0, g_sim[AXIS_Y].min_dir_to_step, g_sim[AXIS_Y].min_pulse_gap);
    CHECK(g_sim[AXIS_Y].min_dir_to_step >= 2, "DIR -> STEP %u tick", g_sim[AXIS_Y].min_dir_to_step);
    CHECK(g_sim[AXIS_Y].min_pulse_gap >= 2, "min_pulse_gap %u", g_sim[AXIS_Y].min_pulse_gap);
    CHECK(!find_line("ALARM"), "nieoczekiwany alarm");
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static void test_ctrl_commands(void)
{
    printf("[regulator: komendy CTRL, GAINS]\n");
    sim_reset(100000, 50000);
    sim_run_ms(2);
    cmd("#400 CTRL");
    CHECK(find_line("#400 OK KOR 0 0"), "CTRL: domyślnie KOR");
    cmd("#401 CTRL ffpi");
    CHECK(find_line("#401 OK FFPI") && poscontrol_mode() == CTRL_FFPI, "CTRL FFPI");
    cmd("#402 CTRL PID");
    CHECK(find_line("#402 ERR ARGS"), "CTRL zły tryb");
    cmd("#403 CTRL 3");
    CHECK(find_line("#403 ERR ARGS"), "CTRL liczba");
    cmd("#404 CTRL");
    CHECK(find_line("#404 OK FFPI 0 0"), "CTRL odczyt");

    cmd("#410 GAINS");
    CHECK(find_line("#410 OK X 20 80 1500 Y 20 80 1500"), "GAINS odczyt domyślnych");
    cmd("#411 GAINS X 10 40");
    cmd("#412 GAINS Y 30 100 2000");
    CHECK(find_line("#411 OK") && find_line("#412 OK"), "GAINS zapis");
    cmd("#413 GAINS");
    CHECK(find_line("#413 OK X 10 40 1500 Y 30 100 2000"), "GAINS odczyt po zapisie");
    cmd("#414 GAINS X 501 0");
    CHECK(find_line("#414 ERR ARGS"), "GAINS kp poza zakresem");
    cmd("#415 GAINS Y 10 20001");
    CHECK(find_line("#415 ERR ARGS"), "GAINS ki poza zakresem");
    cmd("#416 GAINS X 10 10 5001");
    CHECK(find_line("#416 ERR ARGS"), "GAINS fb poza zakresem");
    cmd("#417 GAINS Z 1 1");
    CHECK(find_line("#417 ERR ARGS"), "GAINS zła oś");
    cmd("#418 GAINS X 1");
    CHECK(find_line("#418 ERR ARGS"), "GAINS za mało argumentów");
    cmd("#419 GAINS X -1 0");
    CHECK(find_line("#419 ERR ARGS"), "GAINS ujemne");

    /* w trakcie ruchu */
    home_ok();
    sim_output_clear();
    cmd("#420 MOVE 300000 100000");
    cmd("#421 CTRL OL");
    cmd("#422 GAINS X 5 5");
    cmd("#423 CTRL");
    cmd("#424 GAINS");
    CHECK(find_line("#421 ERR BUSY") && find_line("#422 ERR BUSY"), "BUSY w trakcie ruchu");
    CHECK(find_line("#423 OK FFPI") && find_line("#424 OK X 10"), "odczyt w trakcie ruchu");
    CHECK(wait_line("#420 DONE", 30000), "ruch z GAINS z RAM");

    /* w trakcie sortowania */
    setup_recipe();
    sim_output_clear();
    cmd("#430 RUN");
    cmd("#431 CTRL KOR");
    CHECK(find_line("#431 ERR BUSY"), "BUSY w trakcie sortowania");
    cmd("#432 STOP");

    /* po restarcie domyślne */
    sim_reset(100000, 50000);
    sim_run_ms(2);
    cmd("#440 GAINS");
    CHECK(find_line("#440 OK X 20 80 1500 Y 20 80 1500") && poscontrol_mode() == CTRL_DEFAULT_MODE,
          "restart przywraca domyślne");
}

/* Linie L z wyjścia: zwraca liczbę, wypełnia ostatnie wartości i sprawdza monotoniczność r */
typedef struct { int n; long t_last, r_last, y_last; bool r_mono; unsigned flags_or; long max_abs_u; } LogStat;

static LogStat log_stat(void)
{
    LogStat st = { 0, 0, 0, 0, true, 0, 0 };
    long r_prev = -2147483647L;
    const char *p = sim_output();
    while (p && *p) {
        if (p[0] == 'L' && p[1] == ' ') {
            long t, r, y, u; unsigned f;
            if (sscanf(p, "L %ld %ld %ld %ld %u", &t, &r, &y, &u, &f) == 5) {
                if (r < r_prev) st.r_mono = false;
                r_prev = r;
                st.n++; st.t_last = t; st.r_last = r; st.y_last = y; st.flags_or |= f;
                if (labs(u) > st.max_abs_u) st.max_abs_u = labs(u);
            }
        }
        p = strchr(p, '\n');
        if (p) p++;
    }
    return st;
}

static void test_datalog(void)
{
    printf("[rejestracja przebiegów LOG/DUMP]\n");
    sim_reset(100000, 50000);
    home_ok();
    sim_output_clear();
    cmd("#500 LOG X 1");
    CHECK(find_line("#500 OK"), "LOG X 1");
    cmd("#501 LOG Q 1");
    cmd("#502 LOG X 0");
    cmd("#503 LOG X");
    CHECK(find_line("#501 ERR ARGS") && find_line("#502 ERR ARGS") && find_line("#503 ERR ARGS"), "LOG złe argumenty");

    cmd("#504 MOVE 100000 3000");
    uint32_t busy_ms = 0;
    for (int t = 0; t < 10000 && !find_line("#504 DONE"); t++) {
        if (motion_busy(AXIS_X)) busy_ms++;
        if (t == 50) cmd("#505 DUMP");
        sim_run_ms(1);
    }
    CHECK(find_line("#505 ERR BUSY"), "DUMP w trakcie zapisu");
    sim_output_clear();
    cmd("#506 DUMP");
    CHECK(wait_line("#506 OK DUMP", 20000), "DUMP zakończony");
    LogStat st = log_stat();
    char want[48];
    snprintf(want, sizeof want, "#506 OK DUMP %d 1 X KOR", st.n);
    CHECK(find_line(want), "nagłówek DUMP (%d linii)", st.n);
    printf("    %d próbek, ruch X %u ms\n", st.n, busy_ms);
    CHECK(abs(st.n - (int)busy_ms) <= 5, "liczba próbek %d, czas ruchu %u ms", st.n, busy_ms);
    CHECK(st.r_mono, "r niemonotoniczne");
    CHECK(labs(st.r_last - 100000) <= g_sim[AXIS_X].um_per_step, "ostatnie r = %ld", st.r_last);
    CHECK(labs(st.y_last - 100000) <= g_axis_cfg[AXIS_X].tolerance_um, "ostatnie y = %ld", st.y_last);
    CHECK(st.flags_or & LOGF_REF_DONE, "brak flagi końca referencji");

    /* drugi DUMP tego samego zapisu działa; bez LOG następny ruch nie nadpisuje */
    sim_output_clear();
    cmd("#507 MOVE 50000 3000");
    wait_line("#507 DONE", 20000);
    cmd("#508 DUMP");
    CHECK(wait_line("#508 OK DUMP", 20000) && log_stat().n == st.n, "zapis tylko jednego ruchu");

    /* FFPI, dzielnik 2, Y */
    poscontrol_set_mode(CTRL_FFPI);
    sim_output_clear();
    cmd("#510 LOG Y 2");
    cmd("#511 LOSE Y 64 200");
    cmd("#512 MOVE 50000 40000");
    wait_line("#512 DONE", 20000);
    cmd("#513 DUMP");
    CHECK(wait_line("#513 OK DUMP", 20000), "DUMP Y");
    st = log_stat();
    CHECK(strstr(find_line("#513 OK DUMP"), " 2 Y FFPI") != NULL, "nagłówek DUMP Y FFPI");
    CHECK(st.t_last == (st.n - 1) * 2, "czas co 2 ms (t_last %ld, n %d)", st.t_last, st.n);
    CHECK(st.flags_or & LOGF_LOSS, "brak flagi LOSE w logu");
    CHECK(st.max_abs_u > 0, "brak korekty u w logu FFPI");
    CHECK(labs(st.r_last - 40000) <= g_sim[AXIS_Y].um_per_step, "ostatnie r Y = %ld", st.r_last);

    cmd("#514 LOG X 1");
    cmd("#515 LOG OFF");
    sim_output_clear();
    cmd("#516 MOVE 60000 40000");
    wait_line("#516 DONE", 20000);
    cmd("#517 DUMP");
    CHECK(wait_line("#517 OK DUMP", 20000), "DUMP po LOG OFF");
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
}

static long lose_move(CtrlMode m, int id, uint8_t *corr_x)
{
    char line[48], done[24];
    sim_reset(100000, 50000);
    poscontrol_set_mode(m);
    home_ok();
    sim_output_clear();
    snprintf(line, sizeof line, "#%d LOSE X 32 300", id);
    cmd(line);
    snprintf(line, sizeof line, "#%d MOVE 300000 3000", id + 1);
    snprintf(done, sizeof done, "#%d DONE", id + 1);
    cmd(line);
    bool ok = wait_line(done, 30000);
    CHECK(ok, "%s: MOVE z LOSE", poscontrol_mode_name(m));
    if (!ok) dump_tail();
    *corr_x = robot_last_corrections(AXIS_X);
    CHECK(g_sim[AXIS_X].pulses > 0 && motion_loss_pending(AXIS_X) == 0, "%s: LOSE nie wykonany",
          poscontrol_mode_name(m));
    poscontrol_set_mode(CTRL_DEFAULT_MODE);
    return lround(g_sim[AXIS_X].pos_um) - 300000;
}

static void test_lose_cmd(void)
{
    printf("[wstrzykiwanie strat LOSE]\n");
    sim_reset(100000, 50000);
    sim_run_ms(2);
    cmd("#520 LOSE X 0 100");
    cmd("#521 LOSE X 32 -1");
    cmd("#522 LOSE Q 32 100");
    CHECK(find_line("#520 ERR ARGS") && find_line("#521 ERR ARGS") && find_line("#522 ERR ARGS"), "LOSE złe argumenty");
    for (int i = 0; i < 4; i++) cmd("#523 LOSE Y 10 100");
    cmd("#524 LOSE Y 10 100");
    CHECK(find_line("#524 ERR FULL"), "LOSE: maks. 4 zdarzenia");
    home_ok();
    sim_output_clear();
    cmd("#525 MOVE 300000 100000");
    cmd("#526 LOSE X 32 100");
    CHECK(find_line("#526 ERR BUSY"), "LOSE w trakcie ruchu");
    wait_line("#525 DONE", 30000);

    double step = g_sim[AXIS_X].um_per_step;
    uint8_t c;
    long e_ol = lose_move(CTRL_OL, 530, &c);
    printf("    OL:   błąd końcowy %ld um (32 kroki = %.0f um)\n", e_ol, 32 * step);
    CHECK(fabs(-e_ol - 32 * step) <= 2 * step + 45, "OL: błąd %ld um zamiast ok. -%.0f", e_ol, 32 * step);
    CHECK(c == 0, "OL: korekty");
    long e_kor = lose_move(CTRL_KOR, 540, &c);
    CHECK(labs(e_kor) <= g_axis_cfg[AXIS_X].tolerance_um && c >= 1, "KOR: błąd %ld, korekty %u", e_kor, c);
    long e_pi = lose_move(CTRL_FFPI, 550, &c);
    printf("    KOR:  błąd %ld um, FFPI: błąd %ld um, korekty FFPI %u\n", e_kor, e_pi, c);
    CHECK(labs(e_pi) <= g_axis_cfg[AXIS_X].tolerance_um && c == 0, "FFPI: błąd %ld, korekty %u", e_pi, c);
}

int main(void)
{
    test_boot_and_protocol();
    test_homing();
    test_moves();
    test_correction();
    test_open_loop_unchanged();
    test_limits_and_estop();
    test_calibration();
    test_profile();
    test_sort_commands();
    test_sort_cycle();
    test_sort_autofeed();
    test_service();
    test_ctrl_modes();
    test_ctrl_homing_open();
    test_ctrl_lost_steps();
    test_ctrl_follow_alarm();
    test_ctrl_reversal();
    test_ctrl_commands();
    test_datalog();
    test_lose_cmd();

    printf("\n%d OK, %d FAIL\n", g_pass, g_fail);
    return g_fail ? 1 : 0;
}
