#include "camera.h"

#include "hardware/gpio.h"

static bool initialised = false;
static bool on = false;

void camera_init(void) {
    if (initialised) return;
    initialised = true;
    gpio_init(CAMERA_PIN);
    gpio_put(CAMERA_PIN, 0);            // set the level before enabling the output: no glitch high
    gpio_set_dir(CAMERA_PIN, GPIO_OUT);
    on = false;
}

void camera_set(bool want) {
    camera_init();
    on = want;
    gpio_put(CAMERA_PIN, want ? 1 : 0);
}

bool camera_is_on(void) {
    return on;
}
