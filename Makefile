# tinypicker build.
#
#   make host        desktop replay tools, in build/host
#   make skel        front-end size skeleton for the MSP430F2013, with its size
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
HDRS  := firmware/tp_front.h firmware/tp_arith.h

.PHONY: host skel test clean
host: $(B)/host/tp_replay_front

$(B)/tp_constants.h: $(CONSTANTS) python/src/tinypicker/export.py python/src/tinypicker/constants.py
	@mkdir -p $(B)
	$(PY) -m tinypicker.export $(CONSTANTS) -o $@

$(B)/host/tp_replay_front: host/tp_replay_front.c $(FRONT) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/host
	$(HOST_CC) $(HOST_CFLAGS) -I$(B) -Ifirmware -o $@ host/tp_replay_front.c $(FRONT)

skel: $(B)/fw/skel_front.elf
	msp430-elf-size $<
	msp430-elf-size -A $< | grep -E '^\.(text|rodata|data|bss|lower|upper)' || true

$(B)/fw/skel_front.elf: firmware/skel_front.c $(FRONT) $(HDRS) $(B)/tp_constants.h
	@mkdir -p $(B)/fw
	$(MSP_CC) $(MSP_CFLAGS) -I$(B) -Ifirmware $(MSP_LDFLAGS) -Wl,-Map=$(B)/fw/skel_front.map \
	    -o $@ firmware/skel_front.c $(FRONT)

test:
	cd python && uv run pytest -q

clean:
	rm -rf $(B)
