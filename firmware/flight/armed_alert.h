#ifndef ARMED_ALERT_H
#define ARMED_ALERT_H

// While the flight computer is ARMED (waiting for launch), the buzzer
// double-beeps every 2 seconds, so nobody walks up to an armed rocket
// thinking it's safe. Non-blocking: call armed_alert_tick() from the main
// loop. It stays quiet while a chime is playing.
void armed_alert_tick(void);

#endif
