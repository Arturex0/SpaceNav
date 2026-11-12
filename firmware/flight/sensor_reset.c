#include "sensor_reset.h"
#include "mode_manager.h"
#include "cdc_device.h"
#include "log.h"
#include "gnss.h"
#include "radio.h"
#include "baro.h"
#include "spacenav_board.h"
#include "pico/stdlib.h"
#include "pico/time.h"
#include <string.h>
#include <stdio.h>

// IMU_RST_PIN is not defined yet (pending the actual GPIO number) - its
// table entry is added the same way as the other two once that's known.
// Until then RESET_SENSOR_IMU simply isn't in RESET_TARGETS, so
// find_target() reports it as not-yet-wired rather than guessing a pin.

// NO_RESET_PIN: the part has no reset line, so its reinit does a
// software reset itself (the MS5611's RESET command).
#define NO_RESET_PIN 0xFFFFFFFFu

typedef struct {
    reset_sensor_t id;
    const char *name;
    uint pin;
    void (*reinit)(void);
} reset_target_t;

static void reinit_gnss(void)  { setup_gnss(); }
// radio_reinit() runs its own reset pulse as part of bring-up and reports
// to health itself - the pulse below just comes first, harmlessly.
static void reinit_radio(void) { radio_reinit(); }
static void reinit_baro(void)  { baro_reinit(); }

static const reset_target_t RESET_TARGETS[] = {
    { RESET_SENSOR_GNSS,  "GNSS",  GNSS_RST_PIN,           reinit_gnss },
    { RESET_SENSOR_RADIO, "RADIO", SPACENAV_RADIO_PIN_RST, reinit_radio },
    { RESET_SENSOR_BARO,  "BARO",  NO_RESET_PIN,           reinit_baro },
    // { RESET_SENSOR_IMU, "IMU", IMU_RST_PIN, reinit_imu },
};
#define NUM_RESET_TARGETS ((int)(sizeof(RESET_TARGETS) / sizeof(RESET_TARGETS[0])))

static const reset_target_t *find_target(reset_sensor_t sensor) {
    for (int i = 0; i < NUM_RESET_TARGETS; i++) {
        if (RESET_TARGETS[i].id == sensor) {
            return &RESET_TARGETS[i];
        }
    }
    return NULL;
}

// Active-low pulse - 10ms low is comfortably longer than any of these parts'
// minimum reset pulse width, and 10ms settle gives the chip's own boot
// sequence time to finish before reinit starts talking to it again.
static void pulse_reset_pin(uint pin) {
    gpio_init(pin);
    gpio_set_dir(pin, GPIO_OUT);
    gpio_put(pin, 0);
    sleep_ms(10);
    gpio_put(pin, 1);
    sleep_ms(10);
}

static void log_reset_event(const char *name) {
    if (!log_is_active()) return;

    char line[48];
    int len = snprintf(line, sizeof(line), "RESET,%llu,%s\n",
        (unsigned long long)time_us_64(), name);
    if (len > 0) {
        log_append((const uint8_t *)line, (size_t)len);
    }
}

bool sensor_reset_trigger(reset_sensor_t sensor) {
    enum FlightMode mode = get_flight_mode();
    if (mode != CONFIG_MODE && mode != STANDBY_MODE) {
        cdc_printf("Reset refused - not permitted in current flight mode\n");
        return false;
    }

    const reset_target_t *target = find_target(sensor);
    if (!target) {
        cdc_printf("Reset refused - sensor not wired to a reset pin yet\n");
        return false;
    }

    cdc_printf("Resetting %s...\n", target->name);
    if (target->pin != NO_RESET_PIN) {
        pulse_reset_pin(target->pin);
    }
    target->reinit();
    cdc_printf("%s reset complete\n", target->name);
    log_reset_event(target->name);

    return true;
}

bool sensor_reset_from_name(const char *name, reset_sensor_t *out) {
    for (int i = 0; i < NUM_RESET_TARGETS; i++) {
        if (strcmp(RESET_TARGETS[i].name, name) == 0) {
            *out = RESET_TARGETS[i].id;
            return true;
        }
    }
    return false;
}
