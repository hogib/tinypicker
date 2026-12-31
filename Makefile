# tinypicker build.
#
#   make host        desktop replay tools, in build/host
#   make skel        size skeletons for the MSP430F2013 (front end; front end
#                    and decision), with their sizes
#   make test        Python tests (they build the host tools they need)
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
               -ffunction-sections -fdata-sections -fstack-usage
MSP_LDFLAGS := -Wl,--gc-sections -Wl,--no-warn-rwx-segments

FRONT := firmware/tp_front.c
CORE  := firmware/tp_front.c firmware/tp_decide.c
HDRS  := firmware/tp_front.h firmware/tp_decide.h firmware/tp_arith.h firmware/tp_check.h

.PHONY: host skel test clean
host: $(B)/host/tp_replay_front $(B)/host/tp_replay

$(B)/tp_constants.h: $(CONSTANTS) python/src/tinypicker/export.py python/src/tinypicker/constants.py
	@mkdir -p $(B)
	$(PY) -m tinypicker.export $(CONSTANTS) -o $@

$(B)/host/tp_replay_front: host/tp_replay_front.c $(FRONT) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) $(HOST_CFLAGS) -I$(B) -Ifirmware -o $@ host/tp_replay_front.c $(FRONT)

$(B)/host/tp_replay: host/tp_replay.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) $(HOST_CFLAGS) -I$(B) -Ifirmware -o $@ host/tp_replay.c $(CORE)

skel: $(B)/fw/skel_front.elf $(B)/fw/skel_picker.elf
	msp430-elf-size $^

$(B)/fw/skel_picker.elf: firmware/skel_picker.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS) -Wl,-Map=$(B)/fw/skel_picker.map \
	    -o $@ firmware/skel_picker.c $(CORE)

# Test builds (docs/04, levels 2 and 3). test_gen.elf has the chip's memory
# map. test_gen_sim.elf is the same code with the stack placed at 0x0400, in
# memory only the simulator has, so that the arithmetic can be checked apart
# from the question of whether the stack fits in 128 bytes of RAM.
$(B)/fw/test_gen.elf: firmware/test_gen.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS) -Wl,-Map=$(B)/fw/test_gen.map \
	    -o $@ firmware/test_gen.c $(CORE)

$(B)/fw/test_gen_sim.elf: firmware/test_gen.c $(CORE) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS) -Wl,--defsym=__stack=0x0400 \
	    -o $@ firmware/test_gen.c $(CORE)

$(B)/fw/skel_front.elf: firmware/skel_front.c $(FRONT) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS) -Wl,-Map=$(B)/fw/skel_front.map \
	    -o $@ firmware/skel_front.c $(FRONT)

test:
	cd python && uv run pytest -q

clean:
	rm -rf $(B)
