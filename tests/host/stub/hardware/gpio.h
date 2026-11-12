#pragma once
#include "hardware/spi.h"
#define GPIO_FUNC_SPI 1
#define GPIO_OUT 1
#define GPIO_IN 0
void gpio_set_function(uint p, int f); void gpio_init(uint p); void gpio_put(uint p, bool v);
void gpio_set_dir(uint p, bool out); void gpio_pull_up(uint p); void gpio_pull_down(uint p); bool gpio_get(uint p);
