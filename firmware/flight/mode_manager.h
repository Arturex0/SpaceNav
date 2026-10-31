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





void set_flight_mode(enum FlightMode mode);
void update_flight_mode();
enum FlightMode get_flight_mode();

#endif