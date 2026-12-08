#include "protocol.h"

#include <ctype.h>
#include <stdbool.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    const char *name;
    CmdType     type;
    uint8_t     min_args;
    uint8_t     max_args;
    uint8_t     has_axis;     /* pierwszy argument to nazwa osi */
    uint8_t     word;         /* pierwszy argument słowny: 0 brak, WORD_OPT, WORD_REQ */
} CmdSpec;

#define WORD_OPT 1   /* słowo albo liczba (GRIP OPEN / GRIP 1500) */
#define WORD_REQ 2

static const CmdSpec k_cmds[] = {
    { "PING",   CMD_PING,   0, 0, 0, 0 },
    { "STATUS", CMD_STATUS, 0, 0, 0, 0 },
    { "INFO",   CMD_INFO,   0, 0, 0, 0 },
    { "MOVE",   CMD_MOVE,   AXIS_COUNT, AXIS_COUNT + 1, 0, 0 },
    { "JOG",    CMD_JOG,    1, 2, 1, 0 },
    { "HOME",   CMD_HOME,   0, 0, 0, 0 },
    { "CAL",    CMD_CAL,    0, 0, 0, 0 },
    { "STOP",   CMD_STOP,   0, 0, 0, 0 },
    { "ESTOP",  CMD_ESTOP,  0, 0, 0, 0 },
    { "RESET",  CMD_RESET,  0, 0, 0, 0 },
    { "GRIP",      CMD_GRIP,      0, 1, 0, WORD_OPT },
    { "GRIPCFG",   CMD_GRIPCFG,   3, 3, 0, 0 },
    { "IO",        CMD_IO,        0, 0, 0, 0 },
    { "PICK",      CMD_PICK,      2, 2, 0, 0 },
    { "SAFE",      CMD_SAFE,      1, 1, 0, 0 },
    { "BIN",       CMD_BIN,       7, 7, 0, 0 },
    { "RULE",      CMD_RULE,      1, 1, 0, WORD_REQ },
    { "SORTSPEED", CMD_SORTSPEED, 1, 1, 0, 0 },
    { "RECIPE",    CMD_RECIPE,    0, 0, 0, 0 },
    { "SAVE",      CMD_SAVE,      0, 0, 0, 0 },
    { "LOAD",      CMD_LOAD,      0, 0, 0, 0 },
    { "FILL",      CMD_FILL,      2, 2, 0, 0 },
    { "RUN",       CMD_RUN,       0, 0, 0, 0 },
    { "PAUSE",     CMD_PAUSE,     0, 0, 0, 0 },
    { "SERVICE",   CMD_SERVICE,   0, 0, 0, WORD_REQ },
    { "TMOVE",     CMD_TMOVE,     1, 2, 1, 0 },
    { "TEDGES",    CMD_TEDGES,    0, 0, 0, WORD_OPT },
    { "TCFG",      CMD_TCFG,      0, 0, 0, 0 },
    { "TLIMITS",   CMD_TLIMITS,   0, 0, 0, WORD_REQ },
    { "CTRL",      CMD_CTRL,      0, 0, 0, WORD_OPT },
    { "GAINS",     CMD_GAINS,     0, 3, 0, WORD_OPT },   /* słowo = nazwa osi */
    { "LOG",       CMD_LOG,       0, 1, 0, WORD_REQ },   /* słowo = oś albo OFF */
    { "DUMP",      CMD_DUMP,      0, 0, 0, 0 },
    { "LOSE",      CMD_LOSE,      2, 2, 1, 0 },
};

#define TOKENS_MAX 12
#define TOKEN_LEN  CMD_WORD_LEN

static int tokenize(const char *line, char tok[TOKENS_MAX][TOKEN_LEN])
{
    int n = 0;
    const char *p = line;
    while (*p) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        if (n >= TOKENS_MAX) return -1;
        int len = 0;
        while (*p && *p != ' ' && *p != '\t') {
            if (len >= TOKEN_LEN - 1) return -1;
            tok[n][len++] = (char)toupper((unsigned char)*p);
            p++;
        }
        tok[n][len] = '\0';
        n++;
    }
    return n;
}

static int parse_i32(const char *s, int32_t *out)
{
    char *end;
    errno = 0;
    long v = strtol(s, &end, 10);
    if (end == s || *end != '\0' || errno == ERANGE) return 0;
    if (v > INT32_MAX || v < INT32_MIN) return 0;
    *out = (int32_t)v;
    return 1;
}

static int parse_axis(const char *s, AxisId *out)
{
    if (s[1] != '\0') return 0;
    for (int i = 0; i < AXIS_COUNT; i++) {
        if (s[0] == g_axis_cfg[i].name[0]) { *out = (AxisId)i; return 1; }
    }
    return 0;
}

void protocol_parse(const char *line, Command *cmd)
{
    memset(cmd, 0, sizeof *cmd);

    char tok[TOKENS_MAX][TOKEN_LEN];
    int n = tokenize(line, tok);
    if (n < 0) { cmd->type = CMD_BAD_ARGS; return; }
    if (n == 0) { cmd->type = CMD_NONE; return; }

    int i = 0;
    if (tok[0][0] == '#') {
        int32_t id;
        if (!parse_i32(&tok[0][1], &id) || id < 0 || id > 65535) {
            cmd->type = CMD_BAD_ARGS;
            return;
        }
        cmd->id = (uint16_t)id;
        i = 1;
        if (n == 1) { cmd->type = CMD_UNKNOWN; return; }
    }

    const CmdSpec *spec = NULL;
    for (unsigned k = 0; k < sizeof k_cmds / sizeof k_cmds[0]; k++) {
        if (strcmp(tok[i], k_cmds[k].name) == 0) { spec = &k_cmds[k]; break; }
    }
    if (!spec) { cmd->type = CMD_UNKNOWN; return; }
    i++;

    if (spec->has_axis) {
        if (i >= n || !parse_axis(tok[i], &cmd->axis)) { cmd->type = CMD_BAD_ARGS; return; }
        i++;
    }

    if (spec->word) {
        int32_t dummy;
        bool numeric = (i < n) && parse_i32(tok[i], &dummy);
        if (i < n && !numeric) {
            strcpy(cmd->word, tok[i]);
            i++;
        } else if (spec->word == WORD_REQ) {
            cmd->type = CMD_BAD_ARGS;
            return;
        }
    }

    int argc = n - i;
    if (argc < spec->min_args || argc > spec->max_args || argc > CMD_MAX_ARGS) {
        cmd->type = CMD_BAD_ARGS;
        return;
    }
    for (int a = 0; a < argc; a++) {
        if (!parse_i32(tok[i + a], &cmd->arg[a])) { cmd->type = CMD_BAD_ARGS; return; }
    }
    cmd->argc = (uint8_t)argc;
    cmd->type = spec->type;
}

const char *protocol_cmd_name(CmdType t)
{
    for (unsigned k = 0; k < sizeof k_cmds / sizeof k_cmds[0]; k++) {
        if (k_cmds[k].type == t) return k_cmds[k].name;
    }
    return "?";
}
