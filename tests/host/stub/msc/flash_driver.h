// Host stand-in for boards/spacenav/flash_driver.h (the NAND is nand_sim.c).
#pragma once
#include <stdbool.h>
#include "log_nand.h"
bool flash_is_initialized(void);
