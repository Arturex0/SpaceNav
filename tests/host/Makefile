# Host-side tests for code shared with the firmware. Built with the
# system compiler under AddressSanitizer + UndefinedBehaviorSanitizer.
#
#   make -C tests/host          build and run everything
#   make -C tests/host clean

ROOT     := ../..
CC       ?= cc
CFLAGS   := -std=c11 -Wall -Wextra -Werror -g -O1 -fno-omit-frame-pointer \
            -fsanitize=address,undefined -fno-sanitize-recover=all
INCLUDES := -I$(ROOT)/common/core -I$(ROOT)/common/proto -I$(ROOT)/common/proto/generated
BUILD    := build

PROTO_SRCS := test_proto.c \
              generated/golden_rl.c generated/golden_dl.c generated/golden_lg.c \
              $(ROOT)/common/proto/generated/rl_msgs.c $(ROOT)/common/proto/generated/dl_msgs.c \
              $(ROOT)/common/proto/generated/lg_msgs.c \
              $(ROOT)/common/proto/radio_frame.c $(ROOT)/common/proto/cobs.c \
              $(ROOT)/common/proto/dl_framing.c $(ROOT)/common/proto/command_auth.c \
              $(ROOT)/common/core/sha256.c $(ROOT)/common/core/crc32.c

# test_radio compiles radio.c / sx127x.c against a simulated SX1276 (stub/).
RADIO_SRCS := test_radio.c
RADIO_INCLUDES := -Istub -I$(ROOT)/common/core -I$(ROOT)/common/usb -I$(ROOT)/common/radio

# test_baro compiles the MS5611 driver against a simulated chip (stub/).
BARO_SRCS := test_baro.c

# test_log_store runs the flight log store against a simulated 64-block NAND.
LOG_SRCS := test_log_store.c stub/nand_sim.c $(ROOT)/boards/spacenav/log_store.c \
            $(ROOT)/common/core/crc32.c $(ROOT)/common/proto/generated/lg_msgs.c
LOG_INCLUDES := -DNAND_BLOCK_COUNT=64u -Istub -I$(ROOT)/boards/spacenav -I$(ROOT)/common/core -I$(ROOT)/common/proto -I$(ROOT)/common/proto/generated

# test_msc reads the log's USB drive like a computer, on the same simulated NAND.
MSC_SRCS := test_msc.c stub/nand_sim.c $(ROOT)/boards/spacenav/log_store.c $(ROOT)/boards/spacenav/msc_device.c \
            $(ROOT)/common/core/crc32.c
MSC_INCLUDES := -DNAND_BLOCK_COUNT=64u -Istub/msc -Istub -I$(ROOT)/boards/spacenav -I$(ROOT)/common/core

# test_motion simulates the tracker's step planner.
MOTION_SRCS := test_motion.c $(ROOT)/firmware/tracker/motion_plan.c

.PHONY: all run clean
all: run

$(BUILD)/test_proto: $(PROTO_SRCS) $(wildcard $(ROOT)/common/proto/*.h $(ROOT)/common/proto/generated/*.h $(ROOT)/common/core/*.h)
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(PROTO_SRCS)

$(BUILD)/test_radio: $(RADIO_SRCS) $(wildcard stub/*/*.h stub/*.h) $(ROOT)/common/radio/radio.c $(ROOT)/common/radio/sx127x.c
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -Wno-unused-function -Wno-unused-parameter $(RADIO_INCLUDES) -o $@ $(RADIO_SRCS)

$(BUILD)/test_baro: $(BARO_SRCS) $(wildcard stub/*/*.h) $(ROOT)/boards/spacenav/ms5611.c $(ROOT)/boards/spacenav/ms5611.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -Istub -I$(ROOT)/boards/spacenav -o $@ $(BARO_SRCS)

$(BUILD)/test_log_store: $(LOG_SRCS) stub/nand_sim.h $(ROOT)/boards/spacenav/log_store.h $(ROOT)/boards/spacenav/log_nand.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(LOG_INCLUDES) -o $@ $(LOG_SRCS)

$(BUILD)/test_msc: $(MSC_SRCS) stub/msc/tusb.h stub/msc/flash_driver.h $(ROOT)/boards/spacenav/log_store.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(MSC_INCLUDES) -o $@ $(MSC_SRCS)

$(BUILD)/test_motion: $(MOTION_SRCS) $(ROOT)/firmware/tracker/motion_plan.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -I$(ROOT)/firmware/tracker -o $@ $(MOTION_SRCS) -lm

run: $(BUILD)/test_proto $(BUILD)/test_radio $(BUILD)/test_baro $(BUILD)/test_log_store $(BUILD)/test_msc $(BUILD)/test_motion
	./$(BUILD)/test_proto
	./$(BUILD)/test_radio
	./$(BUILD)/test_baro
	./$(BUILD)/test_log_store
	./$(BUILD)/test_msc
	./$(BUILD)/test_motion

clean:
	rm -rf $(BUILD)
