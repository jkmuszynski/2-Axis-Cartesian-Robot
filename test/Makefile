# Testy firmware na PC (gcc). Uruchom: make   (w katalogu test/)
CC      ?= gcc
CFLAGS  := -std=c11 -O1 -g -Wall -Wextra -Wno-unused-parameter -I../Software/XY_AXIS/Core/Inc -I. -fsanitize=address,undefined
FW_SRC  := ../Software/XY_AXIS/Core/Src/app.c ../Software/XY_AXIS/Core/Src/comm.c ../Software/XY_AXIS/Core/Src/config.c ../Software/XY_AXIS/Core/Src/encoder.c \
           ../Software/XY_AXIS/Core/Src/limits.c ../Software/XY_AXIS/Core/Src/motion.c ../Software/XY_AXIS/Core/Src/protocol.c \
           ../Software/XY_AXIS/Core/Src/ringbuf.c ../Software/XY_AXIS/Core/Src/robot.c \
           ../Software/XY_AXIS/Core/Src/io.c ../Software/XY_AXIS/Core/Src/gripper.c ../Software/XY_AXIS/Core/Src/recipe.c ../Software/XY_AXIS/Core/Src/sorter.c ../Software/XY_AXIS/Core/Src/service.c \
           ../Software/XY_AXIS/Core/Src/poscontrol.c ../Software/XY_AXIS/Core/Src/datalog.c
SIM_SRC := board_sim.c

all: run

fw_tests: $(FW_SRC) $(SIM_SRC) test_main.c sim.h
	$(CC) $(CFLAGS) $(FW_SRC) $(SIM_SRC) test_main.c -lm -o $@

run: fw_tests
	./fw_tests

# Wirtualny robot na pseudo-terminalu (do pracy nad GUI bez sprzętu)
xy_sim: $(FW_SRC) $(SIM_SRC) xy_sim.c sim.h
	$(CC) -std=c11 -O2 -Wall -I../Software/XY_AXIS/Core/Inc -I. $(FW_SRC) $(SIM_SRC) xy_sim.c -lm -o $@

clean:
	rm -f fw_tests xy_sim

.PHONY: all run clean
