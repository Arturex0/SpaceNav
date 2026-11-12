"""Writes a realistic synthetic session recording (the same JSONL format
`spacenav monitor --log` and the app produce): standby, arming, a ~1 km
flight with a drifting GPS track, landing, recovery beacons and a summary.

    python3 tests/sample_recording.py OUT.jsonl
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from spacenav_ground import rawlog                                    # noqa: E402
from spacenav_ground.proto import device_link_msgs as dl             # noqa: E402
from spacenav_ground.proto import radio_msgs as rl                   # noqa: E402

from fakes import downlink                                            # noqa: E402

LAT0, LON0, ALT0 = 35.3466, -117.8089, 620.0      # a desert launch site
S = rl.FlightState


def write(path: str) -> int:
    Path(path).unlink(missing_ok=True)     # RawLogWriter appends - start a fresh file
    log = rawlog.RawLogWriter(path)
    t0 = 1_760_000_000.0
    seq = 0
    n = 0
    events = 0

    def rx(t, msg, state, profile=0, rssi=-60, snr_q4=32):
        nonlocal seq, n
        seq += 1
        flags = (profile & 3) << 1
        frame = downlink(1, msg, seq=seq, boot=4, state=state, flags=flags)
        log.write_event(dl.MSG_RX_FRAME, dl.RxFrameEvt(
            rx_time_us=int((t - t0) * 1e6), profile=profile, rssi_dbm=rssi, snr_q4=snr_q4,
            freq_error_hz=4300, status=dl.RxStatus.LORA_CRC_OK | dl.RxStatus.FRAME_OK, frame=frame), t)
        n += 1

    def event(t, kind, state, value=0, profile=0):
        nonlocal events
        events += 1
        for k in range(3):
            rx(t + 0.12 * k, rl.EventMsg(event=kind, event_count=events, event_time_ms=int((t - t0) * 1000),
                                         value=value), state, profile)

    def pos(alt_m, drift, sag_mv=0):
        # A 2S pack slowly draining, sagging under load at ignition.
        return dict(lat=int((LAT0 + drift * 0.002) * 1e7), lon=int((LON0 + drift * 0.003) * 1e7),
                    gps_alt=int((ALT0 + alt_m) * 100), battery_mv=int(8150 - 1.2 * n - sag_mv))

    def status(t, state):
        rx(t, rl.StatusMsg(faults=0, gps_fix_sats=(2 << 5) | 11, baro_alt=0, temperature=31, log_free_pct=93,
                           sys_flags=rl.SysFlags.LOGGING | rl.SysFlags.ARM_READY | rl.SysFlags.GPS_TIME_VALID,
                           session_nonce=0x1234ABCD, unix_time_at_boot=int(t0) - 600, uplink_rssi=-58,
                           uplink_snr_q4=30, **pos(0, 0)), state)

    t = t0
    rx(t, rl.IdMsg(callsign="KN6XYZ", fw_version=0x0002, board=1, protocol_minor=0, unix_time_at_boot=int(t0) - 600),
       S.STANDBY)
    for i in range(20):
        status(t + i, S.STANDBY)
    t += 20
    event(t, rl.Event.ARMED, S.ARMED)
    for i in range(20):
        status(t + 0.5 * i + 0.4, S.ARMED)
    t += 10
    event(t, rl.Event.LAUNCH, S.ASCENT)
    apogee_t = 14.0
    for i in range(int(80 * 4)):
        dt = i / 4
        if dt <= apogee_t:                       # smooth climb to a 1000 m apogee
            alt = 1000 * (1 - ((apogee_t - dt) / apogee_t) ** 2)
            vz = 2000 * (apogee_t - dt) / apogee_t ** 2
            acc = 9.2 if dt < 2.5 else -1.0
        else:                                     # under parachute
            alt = max(0.0, 1000 - 18 * (dt - apogee_t))
            acc, vz = 0.0, -18.0
        state = S.ASCENT if dt < apogee_t else S.DESCENT
        if abs(dt - apogee_t) < 0.01:
            event(t + dt, rl.Event.APOGEE, S.DESCENT, value=100000)
        drift = dt / 40
        rx(t + dt, rl.FlightMsg(baro_alt=int(alt * 100), vel_z=int(vz * 10), accel_axial=int(acc * 100),
                                gps_fix_sats=(2 << 5) | 9, gps_age=20,
                                events=rl.EventBits.LAUNCH | (rl.EventBits.APOGEE if dt >= apogee_t else 0),
                                **pos(alt, drift, 450 if dt < 2.5 else 0)), state,
           rssi=int(-60 - 25 * math.sin(min(dt, 30) / 30 * math.pi)), snr_q4=int(32 - 20 * math.sin(min(dt, 30) / 30 * math.pi)))
        if alt == 0.0 and dt > apogee_t:
            break
    t += dt + 0.3
    event(t, rl.Event.LANDED, S.RECOVERY)
    for i in range(10):
        rx(t + 1 + i, rl.FlightMsg(baro_alt=0, vel_z=0, accel_axial=100, gps_fix_sats=(2 << 5) | 8, gps_age=10,
                                   events=rl.EventBits.LAUNCH | rl.EventBits.APOGEE | rl.EventBits.LANDED,
                                   **pos(0, 1.0)), S.RECOVERY, rssi=-95, snr_q4=-8)
    t += 12
    for i in range(12):
        tt = t + 5 * i
        if i % 6 == 5:
            rx(tt, rl.SummaryMsg(apogee=100000, max_vel_z=2700, max_accel=920, t_apogee=140, t_landing=700,
                                 events=rl.EventBits.LAUNCH | rl.EventBits.APOGEE | rl.EventBits.LANDED),
               S.RECOVERY, profile=1, rssi=-110, snr_q4=-20)
        else:
            rx(tt, rl.BeaconMsg(gps_fix_sats=(2 << 5) | 8, time_since_landing=12 + 5 * i, **pos(0, 1.0)),
               S.RECOVERY, profile=1, rssi=-108, snr_q4=-16)
    log.close()
    return n


if __name__ == "__main__":
    print(f"wrote {write(sys.argv[1])} frames to {sys.argv[1]}")
