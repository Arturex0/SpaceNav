#ifndef MODE_MANAGER_H
#define MODE_MANAGER_H

// Function definitions

// Enum for flight states
enum FlightMode {
    CONFIG_MODE,
    STANDBY_MODE,
    ARMED_MODE,
    ASCENT_MODE,
    DESCENT_MODE,
    RECOVERY_MODE
};


enum FlightMode currentFlightMode = STANDBY_MODE;


void setFlightMode(enum FlightMode mode);
void updateFlightMode();

#endif