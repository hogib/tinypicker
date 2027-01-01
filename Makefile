# tinypicker build.
#
#   make host        desktop replay tools, in build/host
#   make check       the budget gate: builds the measurement skeleton for the
#                    MSP430F2013, runs it in the simulator and fails when code,
#                    static RAM, stack or cycles exceed their limits
#   make test        Python tests (they build what they need)
#   make clean
#
# CONSTANTS=path/to/constants.json selects the constants; the defaults of the
# Python package (placeholders) are used otherwise. B selects the build folder.

B         ?= build
CONSTANTS ?=
PY        := uv run --project python python

HOST_CC     ?= cc
HOST_CFLAGS := -std=c11 -O2 -g -Wall -Wextra -Werror -Wconversion -Wsign-conversion \
               -fsanitize=undefined -fno-sanitize-recover=undefined
MSP_CC      := msp430-elf-gcc
MSP_CFLAGS  := -mmcu=msp430f2013 -std=c11 -Os -Wall -Wextra -Werror \
               -ffunction-sections -fdata-sections
# The images use firmware/tp_start.c in place of the compiler's start-up files.
MSP_LDFLAGS := -nostartfiles -Wl,--gc-sections -Wl,--no-warn-rwx-segments
# Places the stack in memory only the simulator has, so its depth can be read.
SIM_STACK   := -Wl,--defsym=__stack=0x0400

# Limits for the processing code alone (front end and decision, with the
# skeleton's loop). Reasons: docs/03-firmware.md, "Memory budget".
MAX_CODE   := 1400
MAX_STATIC := 60
MAX_STACK  := 42
MAX_CYCLES := 5000

FRONT := firmware/tp_front.c
CORE  := firmware/tp_front.c firmware/tp_decide.c
START := firmware/tp_start.c
HDRS  := firmware/tp_front.h firmware/tp_decide.h firmware/tp_arith.h firmware/tp_check.h

MSP_BUILD = $(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS)

.PHONY: host check test clean
host: $(B)/host/tp_replay_front $(B)/host/tp_replay $(B)/host/tp_triggers

$(B)/tp_constants.h: $(CONSTANTS) python/src/tinypicker/export.py python/src/tinypicker/constants.py
	@mkdir -p $(B)
	$(PY) -m tinypicker.export $(CONSTANTS) -o $@

$(B)/host/tp_replay_front: host/tp_replay_front.c $(FRONT) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) $(HOST_CFLAGS) -I$(B) -Ifirmware -o $@ host/tp_replay_front.c $(FRONT)

$(B)/host/tp_replay: host/tp_replay.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) $(HOST_CFLAGS) -I$(B) -Ifirmware -o $@ host/tp_replay.c $(CORE)

# Built for speed, without the sanitizer: it runs over the whole store. Its
# arithmetic is the code that tp_replay checks against the reference. The
# threshold is a variable here, set from the command line.
$(B)/host/tp_triggers: host/tp_triggers.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) -std=c11 -O2 -Wall -Wextra -Werror -Wconversion -Wsign-conversion -DTP_T_ON_VALUE=tp_t_on -I$(B) -Ifirmware -o $@ host/tp_triggers.c $(CORE)

# Measurement skeleton (not the product firmware), linked for the simulator.
$(B)/fw/skel_picker_sim.elf: firmware/skel_picker.c $(CORE) $(START) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_BUILD) $(SIM_STACK) -Wl,-Map=$(B)/fw/skel_picker_sim.map -o $@ firmware/skel_picker.c $(CORE) $(START)

check: $(B)/fw/skel_picker_sim.elf
	$(PY) -m tinypicker.budget $< --done skel_done --samples 4096 \
	    --max-code $(MAX_CODE) --max-static $(MAX_STATIC) --max-stack $(MAX_STACK) --max-cycles $(MAX_CYCLES)

# Test builds (docs/04, levels 2 and 3). test_gen.elf has the chip's memory
# map. test_gen_sim.elf is the same code linked for the simulator, so that the
# arithmetic can be checked apart from whether the stack fits in 128 bytes.
$(B)/fw/test_gen.elf: firmware/test_gen.c $(CORE) $(START) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_BUILD) -Wl,-Map=$(B)/fw/test_gen.map -o $@ firmware/test_gen.c $(CORE) $(START)

$(B)/fw/test_gen_sim.elf: firmware/test_gen.c $(CORE) $(START) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_BUILD) $(SIM_STACK) -o $@ firmware/test_gen.c $(CORE) $(START)

test:
	cd python && uv run pytest -q

clean:
	rm -rf $(B)
