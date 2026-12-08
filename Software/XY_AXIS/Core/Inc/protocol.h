/*
 * protocol.h - parser linii tekstowych od PC.
 *
 * Format:  [#id] KOMENDA [arg ...]
 *   #id    - opcjonalny numer (1..65535), wraca w odpowiedziach, 0 = brak
 *   wielkość liter dowolna, separatory: spacje
 *
 * Szczegóły i odpowiedzi: docs/PROTOCOL.md
 */
#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>
#include "config.h"

typedef enum {
    CMD_NONE = 0,
    CMD_PING,
    CMD_STATUS,
    CMD_INFO,       /* parametry osi: soft limity, długość */
    CMD_MOVE,       /* MOVE x_um y_um [speed%]          */
    CMD_JOG,        /* JOG X|Y delta_um [speed%]        */
    CMD_HOME,
    CMD_CAL,
    CMD_STOP,
    CMD_ESTOP,
    CMD_RESET,
    /* chwytak i czujniki */
    CMD_GRIP,       /* GRIP OPEN|CLOSE|<us>             */
    CMD_GRIPCFG,    /* GRIPCFG open_us close_us move_ms */
    CMD_IO,         /* stan czujników                   */
    /* receptura sortowania */
    CMD_PICK,       /* PICK x_um y_um                   */
    CMD_SAFE,       /* SAFE y_um                        */
    CMD_BIN,        /* BIN n x y dx dy nx ny            */
    CMD_RULE,       /* RULE METAL|WOOD n                */
    CMD_SORTSPEED,  /* SORTSPEED pct                    */
    CMD_RECIPE,     /* wypisz recepturę                 */
    CMD_SAVE,       /* receptura -> flash               */
    CMD_LOAD,       /* flash -> receptura               */
    CMD_FILL,       /* FILL n count: zapełnienie magazynu */
    CMD_RUN,        /* start sortowania                 */
    CMD_PAUSE,      /* zatrzymaj po bieżącym cyklu      */
    /* tryb serwisowy (testy sprzętu) */
    CMD_SERVICE,    /* SERVICE ON|OFF                   */
    CMD_TMOVE,      /* TMOVE X|Y steps [speed]          */
    CMD_TEDGES,     /* TEDGES [RESET]                   */
    CMD_TCFG,       /* parametry osi dla narzędzia testowego */
    CMD_TLIMITS,    /* TLIMITS ON|OFF: krańcówki osi niepodłączone */
    /* regulator położenia (2.3) */
    CMD_CTRL,       /* CTRL [OL|KOR|FFP|FFPI]           */
    CMD_GAINS,      /* GAINS [X|Y kp ki [fb_limit]]     */
    CMD_LOG,        /* LOG X|Y dziel_ms / LOG OFF       */
    CMD_DUMP,       /* zrzut zarejestrowanego przebiegu */
    CMD_LOSE,       /* LOSE X|Y kroki po_ms             */
    CMD_UNKNOWN,
    CMD_BAD_ARGS
} CmdType;

#define CMD_MAX_ARGS 8
#define CMD_WORD_LEN 16

typedef struct {
    CmdType  type;
    uint16_t id;
    AxisId   axis;               /* dla JOG */
    char     word[CMD_WORD_LEN]; /* argument słowny (GRIP OPEN, RULE METAL), "" = brak */
    uint8_t  argc;
    int32_t  arg[CMD_MAX_ARGS];
} Command;

void        protocol_parse(const char *line, Command *cmd);
const char *protocol_cmd_name(CmdType t);

#endif
