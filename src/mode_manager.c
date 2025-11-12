#include "mode_manager.h"

enum FlightMode currentFlightMode;

void set_flight_mode(enum FlightMode mode){

    switch(mode){
        case CONFIG_MODE:
            currentFlightMode = CONFIG_MODE;
            break;
        case STANDBY_MODE:
            currentFlightMode = STANDBY_MODE;
            break;
        case ARMED_MODE:
            currentFlightMode = ARMED_MODE;
            break;
        case ASCENT_MODE:
            currentFlightMode = ASCENT_MODE;
            break;
        case DESCENT_MODE:
            currentFlightMode = DESCENT_MODE;
            break;
        case RECOVERY_MODE:
            currentFlightMode = RECOVERY_MODE;
            break;
        default:
            currentFlightMode = STANDBY_MODE;
            break;
    }

}


void update_flight_mode(){

}