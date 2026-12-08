/*
 * app.h - punkt wejścia aplikacji. main.c (CubeMX) woła tylko te dwie funkcje.
 */
#ifndef APP_H
#define APP_H

void app_init(void);   /* po MX_*_Init() */
void app_loop(void);   /* w while(1) */

#endif
