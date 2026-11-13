#include "mode_manager.h"
#include "debug_mode.h"
#include "msc_device.h"
#include "telemetry.h"
#include "pad_reference.h"
#include "log.h"

enum FlightMode currentFlightMode = STANDBY_MODE;

void set_flight_mode(enum FlightMode mode){

    enum FlightMode previous = currentFlightMode;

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

    // Debug/config-mode features (e.g. GNSS raw forwarding) only ever
    // run while actually in CONFIG_MODE - leaving them live into any
    // other mode would mean a flight silently carrying debug USB traffic.
    if (currentFlightMode == CONFIG_MODE) {
        debug_mode_enable_config_defaults();
    } else {
        debug_mode_disable_all();
    }

    // Altitudes are relative to the pad: its reference (pressure + averaged
    // GPS height) follows the weather while on the ground and is frozen from
    // arming until the vehicle is back in STANDBY - the same pad all flight.
    pad_reference_hold(currentFlightMode != CONFIG_MODE && currentFlightMode != STANDBY_MODE);

    // The flight log is only exposed as a USB drive in CONFIG_MODE - the
    // one mode where nothing is writing to it.
    msc_device_set_enabled(currentFlightMode == CONFIG_MODE);

    // What the log expects: nothing in CONFIG, a session from STANDBY on;
    // arming makes it a kept flight; no metadata writes in the air.
    switch (currentFlightMode) {
        case CONFIG_MODE:   log_set_phase(LOG_PHASE_IDLE);   break;
        case ARMED_MODE:    log_set_phase(LOG_PHASE_ARMED);  break;
        case ASCENT_MODE:
        case DESCENT_MODE:  log_set_phase(LOG_PHASE_FLIGHT); break;
        case RECOVERY_MODE: log_set_phase(LOG_PHASE_LANDED); break;
        default:            log_set_phase(LOG_PHASE_GROUND); break;
    }

    if (currentFlightMode != previous) {
        telemetry_on_mode_change(previous, currentFlightMode);
    }

}


void update_flight_mode(){

}

enum FlightMode get_flight_mode(){
    return currentFlightMode;
}