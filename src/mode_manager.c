


void setFlightMode(enum FlightMode mode){

    switch(mode){
        case CONFIG_MODE:
            current_mode = CONFIG_MODE;
            break;
        case STANDBY_MODE:
            current_mode = STANDBY_MODE;
            break;
        case ARMED_MODE:
            current_mode = ARMED_MODE;
            break;
        case ASCENT_MODE:
            current_mode = ASCENT_MODE;
            break;
        case DESCENT_MODE:
            current_mode = DESCENT_MODE;
            break;
        case RECOVERY_MODE:
            current_mode = RECOVERY_MODE;
            break;
        default:
            current_mode = STANDBY_MODE;
            break;
    }

}


void updateFlightMode(){

}