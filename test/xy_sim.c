/*
 * xy_sim.c - wirtualny robot na PC (Linux/macOS/WSL).
 *
 * Uruchamia PRAWDZIWY kod firmware z symulowaną mechaniką i wystawia go jako
 * port szeregowy (pseudo-terminal). GUI w Pythonie podłącza się do niego
 * jak do STM32 - można rozwijać GUI bez robota na biurku.
 *
 *   make xy_sim && ./xy_sim [opcje]
 *   -> "Wirtualny port: /dev/pts/5"  (ew. dowiązanie /tmp/xy_sim)
 *
 * Opcje:
 *   -s N        czas N razy szybciej (np. -s 4 przy oglądaniu sortowania)
 *   -p X Y      położenie klocka na rampie w mm (domyślnie 50 250)
 *   -f MS       co ile ms podajnik kładzie nowy klocek (0 = bez podajnika)
 *   -l ŚCIEŻKA  dowiązanie do portu (domyślnie /tmp/xy_sim)
 *   -F USTERKA  usterka do pokazania testów diagnostyki (można powtarzać):
 *                 X:dir         silnik X podłączony odwrotnie
 *                 Y:enc         enkoder Y liczy odwrotnie
 *                 X:speed=2500  X gubi kroki powyżej 2500 kroków/s
 *                 Y:ratio=0.95  mechanika Y przesuwa się o 95 % drogi z config.c
 *
 * W trakcie pracy można pisać w terminalu symulatora:
 *   p X_MIN     wciśnij / puść krańcówkę (X_MIN X_MAX Y_MIN Y_MAX ESTOP)
 *   m / w       połóż na rampie klocek metalowy / drewniany
 *   r           zdejmij klocek z rampy
 */
#define _DEFAULT_SOURCE
#define _XOPEN_SOURCE 600
#include "sim.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static int s_master = -1;

static void tx_to_pty(const uint8_t *buf, uint16_t len)
{
    ssize_t r = write(s_master, buf, len);
    (void)r;   /* brak czytelnika = dane przepadają, jak na prawdziwym UART */
}

static uint64_t now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000u + (uint64_t)ts.tv_nsec / 1000u;
}

static const char *k_lim[LIM_COUNT] = { "X_MIN", "X_MAX", "Y_MIN", "Y_MAX", "ESTOP" };

static int fault(const char *spec)
{
    if (strlen(spec) < 3 || spec[1] != ':') return -1;
    int ax = (spec[0] == 'X' || spec[0] == 'x') ? AXIS_X : (spec[0] == 'Y' || spec[0] == 'y') ? AXIS_Y : -1;
    if (ax < 0) return -1;
    const char *f = spec + 2;
    if (!strcmp(f, "dir"))                     g_sim[ax].dir_flip = true;
    else if (!strcmp(f, "enc"))                g_sim[ax].enc_flip = true;
    else if (!strncmp(f, "speed=", 6))         g_sim[ax].max_sps = (uint32_t)atol(f + 6);
    else if (!strncmp(f, "ratio=", 6))         g_sim[ax].um_per_step *= atof(f + 6);
    else return -1;
    printf("Usterka: %s\n", spec);
    return 0;
}

static void console_line(char *l)
{
    l[strcspn(l, "\r\n")] = '\0';
    if (l[0] == 'p' && l[1] == ' ') {
        for (int i = 0; i < LIM_COUNT; i++) {
            if (!strcmp(l + 2, k_lim[i])) {
                g_sim_force_limit[i] = !g_sim_force_limit[i];
                printf("%s %s\n", k_lim[i], g_sim_force_limit[i] ? "wciśnięta" : "puszczona");
                return;
            }
        }
    } else if (!strcmp(l, "m") || !strcmp(l, "w")) {
        sim_feed(l[0] == 'm');
        printf("Klocek %s na rampie\n", l[0] == 'm' ? "metalowy" : "drewniany");
        return;
    } else if (!strcmp(l, "r")) {
        g_world.on_ramp = false;
        printf("Rampa pusta\n");
        return;
    }
    if (l[0]) printf("Komendy: p X_MIN|X_MAX|Y_MIN|Y_MAX|ESTOP, m, w, r\n");
}

int main(int argc, char **argv)
{
    const char *link_path = "/tmp/xy_sim";
    double speed = 1.0, pick_x_mm = 50.0, pick_y_mm = 250.0;
    long feed_ms = 2000;
    const char *faults[8];
    int nfaults = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-s") && i + 1 < argc)      speed = atof(argv[++i]);
        else if (!strcmp(argv[i], "-f") && i + 1 < argc) feed_ms = atol(argv[++i]);
        else if (!strcmp(argv[i], "-l") && i + 1 < argc) link_path = argv[++i];
        else if (!strcmp(argv[i], "-F") && i + 1 < argc && nfaults < 8) faults[nfaults++] = argv[++i];
        else if (!strcmp(argv[i], "-p") && i + 2 < argc) {
            pick_x_mm = atof(argv[++i]);
            pick_y_mm = atof(argv[++i]);
        } else {
            fprintf(stderr, "użycie: %s [-s N] [-p X_mm Y_mm] [-f ms] [-l ścieżka] [-F usterka]\n", argv[0]);
            return 2;
        }
    }
    if (speed < 0.1) speed = 0.1;

    s_master = posix_openpt(O_RDWR | O_NOCTTY);
    if (s_master < 0 || grantpt(s_master) || unlockpt(s_master)) {
        perror("pty");
        return 1;
    }
    const char *slave = ptsname(s_master);

    /* tryb surowy po stronie slave, żeby terminal nie przerabiał \n */
    int sfd = open(slave, O_RDWR | O_NOCTTY);
    if (sfd >= 0) {
        struct termios t;
        tcgetattr(sfd, &t);
        cfmakeraw(&t);
        tcsetattr(sfd, TCSANOW, &t);
    }
    fcntl(s_master, F_SETFL, fcntl(s_master, F_GETFL) | O_NONBLOCK);

    unlink(link_path);
    if (symlink(slave, link_path) == 0) {
        printf("Wirtualny port: %s  (dowiązanie: %s)\n", slave, link_path);
    } else {
        printf("Wirtualny port: %s\n", slave);
    }
    printf("Robot startuje w X=120 mm, Y=80 mm. Ctrl+C kończy.\n");
    printf("Rampa: klocek leży w X=%.1f mm, Y=%.1f mm - tam naucz punkt pobrania.\n", pick_x_mm, pick_y_mm);
    if (feed_ms > 0) printf("Podajnik: nowy klocek (metal/drewno losowo) %ld ms po zabraniu poprzedniego.\n", feed_ms);
    if (speed != 1.0) printf("Czas: x%.1f\n", speed);
    fflush(stdout);

    sim_set_tx_hook(tx_to_pty);
    sim_reset(120000, 80000);
    g_world.pick_x_um = pick_x_mm * 1000.0;
    g_world.pick_y_um = pick_y_mm * 1000.0;
    g_world.auto_feed = feed_ms > 0;
    g_world.feed_delay_ms = (uint32_t)(feed_ms > 0 ? feed_ms : 0);
    g_world.feed_seq = (uint32_t)now_us();
    for (int i = 0; i < nfaults; i++) {
        if (fault(faults[i])) { fprintf(stderr, "Nieznana usterka: %s\n", faults[i]); return 2; }
    }
    fcntl(0, F_SETFL, fcntl(0, F_GETFL) | O_NONBLOCK);
    char con[64];
    size_t con_len = 0;

    /* czas rzeczywisty: dogrywamy tyle ticków, ile minęło */
    uint64_t t_start = now_us();
    uint64_t ticks_done = 0;
    for (;;) {
        char buf[256];
        ssize_t n = read(s_master, buf, sizeof buf - 1);
        if (n > 0) {
            buf[n] = '\0';
            sim_send(buf);
        } else if (n < 0 && errno != EAGAIN && errno != EIO) {
            perror("read");
        }

        char ch;
        while (read(0, &ch, 1) == 1) {
            if (ch == '\n' || con_len == sizeof con - 1) {
                con[con_len] = '\0';
                console_line(con);
                fflush(stdout);
                con_len = 0;
            } else {
                con[con_len++] = ch;
            }
        }

        uint64_t due = (uint64_t)((double)(now_us() - t_start) * speed * MOTION_TICK_HZ / 1e6);
        if (due > ticks_done) {
            uint64_t k = due - ticks_done;
            uint64_t cap = (uint64_t)(2000 * speed);
            if (k > cap) k = cap;       /* nie nadrabiaj w nieskończoność po uśpieniu */
            sim_run_ticks((uint32_t)k);
            ticks_done += k;
            if (due - ticks_done > 20000) ticks_done = due;
        }
        usleep(1000);
    }
}
