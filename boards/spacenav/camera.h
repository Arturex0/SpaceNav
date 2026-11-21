#ifndef CAMERA_H
#define CAMERA_H

#include <stdbool.h>

// Camera control: one output pin, high = camera on, low = off.
// Off at power-up; switched by the CAMERA radio command (uplink.c) or the
// CAMERA console command, and reported in STATUS (sys_flags CAMERA_ON).

#define CAMERA_PIN 9

// Drives the pin low (camera off). Safe to call more than once: only the
// first call touches the pin, so a later call can't switch a running
// camera off. Call it as early as possible after power-up.
void camera_init(void);

void camera_set(bool on);
bool camera_is_on(void);

#endif
