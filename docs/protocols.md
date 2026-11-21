# SpaceNav protocols - proposal (v1)

Status: **v1 implemented** in firmware and ground software, tested on the host (C simulator + Python fakes) and on hardware (flight computer + modem bench tests, see [bench-test.md](bench-test.md)). The exact wire layouts live in `schema/*.toml`; where this document and the schema disagree, the schema wins. Implementation notes are in section 3.

This covers the two protocols the ground system is built on:

1. **Radio link protocol** - over LoRa, between the vehicle (flight computer) and every receiver (ground station modem, handheld).
2. **Device link protocol** - over USB, between an RP2040 device (modem, handheld, later the tracker) and a host (the Pi station daemon or the desktop app).

Device link 1.1 added the antenna tracker's messages (`TRACKER_*`, message ids 0x30-0x3A, event 0xA0), described in [tracker.md](tracker.md#the-protocol-messages).

The Pi ↔ laptop protocol (the ground station service's WebSocket API) is a third protocol, described in [ground-station-service.md](ground-station-service.md#the-protocol). Unlike first planned, it carries the device link events **raw** (received radio frames as received, in the recording format) rather than decoded. Every client decodes them with the same code it uses for a USB modem or a recording, so all clients agree, and a newer app can decode an older station's data.

```
 Flight computer ──radio link protocol──► Modem / Handheld ──device link protocol──► Pi daemon / Desktop app
   (encodes)            (LoRa)              (forwards raw,          (USB)              (decodes, logs, UI)
                                             schedules uplink)
```

---

## 0. Rules shared by both protocols

- **One source of truth.** Every message is defined once in `schema/` (TOML - read by Python's standard library, so the generator needs no extra packages). A generator emits the C encode/decode functions for the firmware and the Python dataclasses for the ground software. Hand-written code never packs or unpacks fields.
- **Byte layout.** Little-endian, no padding, no alignment assumptions. Generated code serialises field by field; it never `memcpy`s a struct, so the result doesn't depend on any compiler's layout.
- **Numbers are scaled integers with stated units** (e.g. latitude in 1e-7°, altitude in cm), never floats on the wire. Each field has a defined "unknown" value (listed per field) instead of a separate valid flag where possible.
- **Enums have explicit wire values.** For example, flight states get fixed numbers in the schema. Nothing relies on the order of a C `enum` - `enum FlightMode` in `mode_manager.h` is currently implicit and must be mapped explicitly.
- **Integrity end to end.** Every frame ends in a standard CRC-32 (IEEE 802.3): `crc32_ieee()` in `common/core/crc32.c`, equal to Python's `zlib.crc32`. (Not `crc32_slicing8()` - that one is the flight log's own CRC and isn't standard for inputs of 8 bytes or more; see `crc32.h`.)
- **Versioning.**
  - Each protocol has a **major** version, carried in every frame (radio) or in the handshake (USB). A receiver drops anything with a major version it doesn't know and counts it.
  - Within one major version, changes are additive only: new message types, and new fields **appended to the end** of an existing payload.
  - A receiver therefore accepts a payload *longer* than it expects and ignores the extra tail.
  - Each appended field is marked with the minor version that added it (`since = 2` in the schema). A payload from an older sender that stops exactly before such a group still decodes, with those fields at their "unknown" value, so new ground software reads old vehicles and old recordings. A payload that stops anywhere else (inside a field, or short of the original layout) is rejected.
  - Anything else - reordering, resizing, removing or re-scaling a field - is a major version bump.
- **Unknown message types** are counted and skipped, never treated as errors that break the link.

---

## 1. Radio link protocol

### 1.1 Layers

| Layer | What |
|---|---|
| LoRa PHY | Profiles from `radio.c`: **FLIGHT** SF9 / 250 kHz / CR 4/5 and **BEACON** SF11 / 125 kHz / CR 4/5, both 434.000 MHz, sync word 0x12, 8-symbol preamble, explicit header, LoRa payload CRC-16 on |
| Frame | 12-byte header + payload + 4-byte CRC-32, max 255 bytes (so payload ≤ 239) |
| Message | Typed payloads defined in the schema (1.5) |

### 1.2 Frame layout

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 1 | `version` | Protocol major version. `1` for this proposal. |
| 1 | 1 | `type` | Message type (1.5) |
| 2 | 1 | `vehicle_id` | Which vehicle this frame is from (downlink) or addressed to (uplink). Configurable per flight computer; `0` reserved/invalid. No broadcast address - every command is addressed to one vehicle. |
| 3 | 1 | `flags` | See 1.3 |
| 4 | 2 | `seq` | Sender's frame counter, incremented on **every transmitted frame** of that direction, wrapping at 65536 |
| 6 | 1 | `boot` | Sender's boot counter (persisted in flash, wraps at 256). A change means the sender rebooted - sequence restarts are then expected, not loss. |
| 7 | 4 | `time_ms` | Sender's milliseconds since boot when the frame was built (wraps after ~49 days) |
| 11 | 1 | `state` | Downlink: the vehicle's flight state (1.4). Uplink: `0`. |
| 12 | N | payload | Type-specific, N = 0..239 |
| 12+N | 4 | `crc32` | Over bytes 0 .. 11+N |

16 bytes of overhead per frame.

### 1.3 `flags` byte

| Bits | Field | Meaning |
|---|---|---|
| 0 | `dir` | 0 = downlink (vehicle → ground), 1 = uplink (ground → vehicle) |
| 1-2 | `profile` | The profile this frame was sent on: 0 = FLIGHT, 1 = BEACON, 2-3 reserved |
| 3-4 | `switch_countdown` | 0 = no switch pending. 3/2/1 = the vehicle will switch profile after this many more frames (see 1.9) |
| 5-6 | `switch_target` | Profile being switched to (only meaningful when `switch_countdown` ≠ 0) |
| 7 | reserved | Send 0, ignore on receive |

### 1.4 Flight state values (`state`)

| Value | State |
|---|---|
| 0 | CONFIG |
| 1 | STANDBY |
| 2 | ARMED |
| 3 | ASCENT |
| 4 | DESCENT |
| 5 | RECOVERY |
| 255 | unknown |

### 1.5 Message types

Airtimes are exact, from the datasheet formula, for the payload sizes below.

| Type | Name | Dir | Payload | Frame | Airtime FLIGHT | Airtime BEACON | Sent when |
|---|---|---|---|---|---|---|---|
| 0x01 | STATUS | down | 41 B | 57 B | 175 ms | 1397 ms | STANDBY / ARMED / CONFIG |
| 0x02 | FLIGHT | down | 36 B | 52 B | 164 ms | 1315 ms | ASCENT / DESCENT, and the first minute of RECOVERY |
| 0x03 | BEACON | down | 19 B | 35 B | 123 ms | 987 ms | RECOVERY |
| 0x04 | SUMMARY | down | 14 B | 30 B | 113 ms | 905 ms | RECOVERY, every 6th beacon |
| 0x05 | EVENT | down | 10 B | 26 B | 103 ms | 823 ms | On every discrete event, 3 copies |
| 0x06 | ACK | down | 5-13 B | 21-29 B | 93-113 ms | 741-905 ms | Answer to every authenticated COMMAND |
| 0x07 | ID | down | 18 B | 34 B | 123 ms | 987 ms | Boot, every 5 min, on request |
| 0x40 | COMMAND | up | 10 + args B | 26-30 B (typ.) | 103-113 ms | 823-905 ms | Ground → vehicle, only inside talk windows (1.10) |
| 0x41 | GROUND_ID | up | 10 B | 26 B | 103 ms | 823 ms | Ground station callsign, every 10 min while it is transmitting |
| 0x7F | TEST | either | 4 B + padding | ≥ 20 B | ≥ 93 ms | ≥ 741 ms | Range / packet-loss testing only (replaces today's `SNTEST` beacon) |

Type ranges: `0x01-0x3F` downlink, `0x40-0x7E` uplink, `0x7F` test, `0x80-0xFF` reserved.

### 1.6 Payloads

Common encodings:

| Name | Type | Unit | Unknown value |
|---|---|---|---|
| `lat`, `lon` | i32 | 1e-7 degree | `INT32_MIN` |
| `gps_alt` | i32 | cm above MSL | `INT32_MIN` |
| `baro_alt` | i32 | cm above the pad (the reference follows the pad on the ground and is frozen from ARMED; it is `pad_pressure` in STATUS) | `INT32_MIN` |
| `gps_fix_sats` | u8 | bits 7-5: fix type (0 none, 1 2D, 2 3D, 3 DGPS), bits 4-0: satellites (0-31) | `0` |
| `battery_mv` | u16 | mV | `0` |
| `faults` | u32 / u16 | health.c fault bitmask (u16 = its low 16 bits): 0x01 IMU, 0x02 GPS, 0x04 flash not responding, 0x08 flash ID mismatch, 0x10 log space low, 0x20 log space full, 0x40 radio, 0x80 barometer, 0x100 log not recording | - |

**STATUS (0x01)** - 49 bytes (41 from a 1.1 sender). On the ground, before flight.

| Field | Type | Notes |
|---|---|---|
| `battery_mv` | u16 | |
| `faults` | u32 | Full fault mask |
| `lat`, `lon` | i32, i32 | |
| `gps_alt` | i32 | |
| `gps_fix_sats` | u8 | |
| `baro_alt` | i32 | |
| `temperature` | i8 | °C, board temperature; `INT8_MIN` unknown |
| `log_free_pct` | u8 | 0-100; 255 unknown |
| `sys_flags` | u8 | bit0 logging active, bit1 arm-ready (no critical fault), bit2 camera on, bit3 GPS time valid, bits 4-7 reserved |
| `session_nonce` | u32 | Random per boot - used by command authentication (1.13) |
| `unix_time_at_boot` | u32 | UTC seconds corresponding to `time_ms = 0`, from GPS; 0 until known (1.15) |
| `uplink_rssi` | i16 | dBm of the last uplink frame received; `INT16_MIN` none yet |
| `uplink_snr_q4` | i8 | 0.25 dB |
| `radio_tx_failures` | u16 | `radio.c` TX timeouts since boot |
| `radio_rx_crc_errors` | u16 | Uplink frames that failed the CRC |
| `pad_pressure` | u32 | Since 1.2. Pa: the barometer reference that `baro_alt` is measured from; 0 unknown |
| `pad_gps_alt` | i32 | Since 1.2. cm above sea level: the pad's GPS altitude, averaged over ~30 fixes; `INT32_MIN` until 5 fixes |

Both pad fields follow the pad slowly while on the ground (CONFIG / STANDBY) and are frozen from ARMED until the vehicle is back in STANDBY. With them, a receiver can show both sensors in both frames: GPS above the pad is `gps_alt - pad_gps_alt`, and barometric altitude above sea level is `pad_gps_alt + baro_alt`. The vehicle sends each sensor in the frame it measures well (GPS: sea level; barometer: pad). The barometer's own sea-level estimate, from the standard atmosphere, is off by the weather (about 8 m per hPa), so it isn't sent.

**FLIGHT (0x02)** - 36 bytes. In flight, sent as fast as the schedule allows.

| Field | Type | Notes |
|---|---|---|
| `baro_alt` | i32 | |
| `vel_z` | i16 | dm/s, vertical (baro/IMU fused), ±3276 m/s; `INT16_MIN` unknown |
| `accel_axial` | i16 | 0.01 g along the airframe axis, ±327 g |
| `lat`, `lon` | i32, i32 | Latest GPS fix |
| `gps_alt` | i32 | |
| `gps_fix_sats` | u8 | |
| `gps_age` | u8 | Age of that fix in 10 ms steps, 255 = 2.55 s or older |
| `quat_w/x/y/z` | 4 × i16 | Attitude quaternion, 1/16384 per LSB (the BNO055's native scale); all zero = unknown |
| `events` | u16 | **Sticky** event bits (1.12): bit0 launch, 1 burnout, 2 apogee, 3 drogue, 4 main, 5 landed, rest reserved |
| `faults` | u16 | Low 16 bits of the fault mask |
| `battery_mv` | u16 | |

**BEACON (0x03)** - 19 bytes. After landing, built for range rather than detail.

| Field | Type | Notes |
|---|---|---|
| `lat`, `lon` | i32, i32 | Averaged landed position once the vehicle has been still for a while |
| `gps_alt` | i32 | |
| `gps_fix_sats` | u8 | |
| `battery_mv` | u16 | |
| `time_since_landing` | u16 | Seconds, saturating |
| `faults` | u16 | |

**SUMMARY (0x04)** - 14 bytes. The flight's key numbers, sent in recovery so they survive even if every in-flight packet was lost.

| Field | Type | Notes |
|---|---|---|
| `apogee` | i32 | cm above the pad |
| `max_vel_z` | i16 | dm/s |
| `max_accel` | i16 | 0.01 g |
| `t_apogee` | u16 | 0.1 s after launch |
| `t_landing` | u16 | 0.1 s after launch |
| `events` | u16 | Final sticky event bits |

**EVENT (0x05)** - 10 bytes. Exact timing of a discrete event.

| Field | Type | Notes |
|---|---|---|
| `event` | u8 | 1 boot, 2 armed, 3 disarmed, 4 launch, 5 burnout, 6 apogee, 7 drogue, 8 main, 9 landed, 10 fault set, 11 fault cleared, 12 profile switch, 13 state change |
| `event_count` | u8 | Increments per distinct event since boot - the receiver's de-duplication key across the 3 copies |
| `event_time_ms` | u32 | When it happened, on the vehicle's `time_ms` clock (not when the frame was sent) |
| `value` | i32 | Event-specific: altitude in cm for apogee, the fault bit for fault set/cleared, the new state or profile, otherwise 0 |

**ACK (0x06)** - 5 + N bytes. Answer to a command.

| Field | Type | Notes |
|---|---|---|
| `ack_seq` | u16 | The `seq` of the COMMAND frame being answered |
| `command` | u8 | Echo of the command id |
| `result` | u8 | 0 OK, 1 PENDING_CONFIRM, 2 REFUSED_STATE, 3 BAD_ARGS, 4 AUTH_FAILED, 5 BUSY, 6 UNKNOWN_COMMAND, 7 FAILED |
| `data` | blob: u8 length + 0-8 B | Command-specific result (e.g. the arm confirmation token) |

**ID (0x07)** - 18 bytes. Station identification and version.

| Field | Type | Notes |
|---|---|---|
| `callsign` | 10 × char | ASCII, NUL-padded |
| `fw_version` | u16 | major << 8 \| minor |
| `board` | u8 | 1 flight, 2 handheld |
| `protocol_minor` | u8 | Minor version of this protocol the sender implements |
| `unix_time_at_boot` | u32 | Same as in STATUS |

**COMMAND (0x40)** - 2 + args + 8 bytes. Ground → vehicle.

| Field | Type | Notes |
|---|---|---|
| `command` | u8 | Command id (1.11) |
| `args` | blob: u8 length + 0-16 B | Command-specific, fixed length per command |
| `mac` | 8 B | Truncated HMAC-SHA256 (1.13). Must be the last field: the vehicle rejects a COMMAND with any bytes after it, since they wouldn't be authenticated. |

**GROUND_ID (0x41)** - `callsign` (10 × char). The ground station's own callsign.

**TEST (0x7F)** - `test_seq` (u32) followed by any amount of padding up to the maximum frame size. Exists so link tests use the real frame format and real loss accounting.

### 1.7 Receiver validation (in order)

1. The LoRa CRC passed and the LoRa header says a CRC was present (`radio.c` already enforces both).
2. Length ≥ 16.
3. `version` is known.
4. CRC-32 matches.
5. `dir` is the direction this receiver expects (ground: downlink only; vehicle: uplink only).
6. `vehicle_id` matches (ground: the vehicle being tracked, or any while searching; vehicle: its own id).
7. `type` is known, and the payload is at least that type's size (longer is allowed - see section 0).
8. Uplink only: the COMMAND passes the checks in 1.13, in the order given there.

A frame that fails a step is counted under that step's counter and never acted on. Plausibility checks (impossible jumps in position or altitude) happen later in the ground software, and **flag** data rather than drop it.

### 1.8 Transmit schedule (vehicle)

| State | Profile | Downlink | Receiver |
|---|---|---|---|
| CONFIG | FLIGHT | STATUS every 5 s (or off - configurable) | Listening between transmissions |
| STANDBY | FLIGHT | STATUS 1 Hz | Listening between transmissions |
| ARMED | FLIGHT | STATUS 2 Hz | Listening between transmissions |
| ASCENT | FLIGHT | FLIGHT 4 Hz (≈66% of airtime) + EVENT copies | **Off** |
| DESCENT | FLIGHT | FLIGHT 2-4 Hz + EVENT copies | **Off** |
| RECOVERY, first 60 s | FLIGHT | FLIGHT 1 Hz, then the profile-switch announcement | Off |
| RECOVERY | BEACON | BEACON every 5 s (configurable; slowing down on low battery is planned, not implemented), every 6th one is a SUMMARY | 1 s window after each beacon |
| any | - | ID at boot, then every 5 min | - |

- An EVENT goes out ahead of the next scheduled frame, then twice more interleaved with the following frames. The scheduler never delays a FLIGHT frame by more than one EVENT.
- Rates are configuration, not protocol - the receiver measures loss from `seq`, so it never needs to know the configured rate.

### 1.9 Profile switching

The vehicle announces every switch in-band, so a single ground modem can follow it without missing data:

1. The vehicle decides to switch (landing + 60 s, or a ground SET_RADIO command).
2. It sends its next three frames on the **current** profile with `switch_target` = new profile and `switch_countdown` = 3, 2, 1.
3. Right after the frame with countdown 1, it reconfigures. Every later frame is on the new profile.
4. **Ground (the modem itself, 2.7):** on a valid frame with countdown 1, switch immediately. If countdown 3 or 2 was seen and then nothing arrives for 3 expected frame periods, switch anyway (the countdown-1 frame was lost).
5. **Fallback scan:** if no valid frame arrives for 15 s (configurable), the modem alternates between profiles - each listen lasting slightly more than one BEACON period - until it hears the vehicle again.

**Ground-commanded change (SET_RADIO):**
- After the switch, the vehicle expects a valid authenticated uplink (a PING) within 10 s on the new profile.
- If none arrives, it reverts to the previous profile, announcing it the same way.

### 1.10 When the ground may transmit (talk windows)

The vehicle always talks first. The ground only transmits right after hearing the vehicle, so the two can never collide:

- **STANDBY / ARMED / CONFIG:**
  - The vehicle listens continuously between its own transmissions.
  - The ground may start a COMMAND up to 100 ms after the end of a valid downlink frame. It waits a **guard of 30 ms** first (the modem's `LINK GUARD`, measured on hardware): the flight computer's main loop can take ~20 ms to put the radio back into receive, and a command sent immediately was heard only ~1 time in 3.
  - After each of its own frames the vehicle stays quiet for the 100 ms window plus the airtime of a preamble and header (the longest a command can be on air before the receiver flags it).
  - The vehicle defers its next scheduled transmission while a reception is in progress (the ValidHeader IRQ flag is set without RxDone yet), by at most one maximum-length frame.
- **ASCENT / DESCENT:** the vehicle's receiver is off. The ground never transmits.
- **RECOVERY:**
  - After each beacon, the vehicle opens a 1 s single-RX window (`radio_open_rx_window`).
  - The ground must start its COMMAND within that window. A command only needs its *preamble* to start inside the window - the reception then completes even past it.
  - On BEACON the 8-symbol preamble alone lasts ~200 ms, so a vehicle that opens its window a few ms after the ground starts transmitting still catches the preamble.
- **Ground side:** the modem enforces this timing, not the host (2.7). The host just queues the command for "the next talk window".

### 1.11 Commands

| Id | Command | Args | Allowed in | Result data |
|---|---|---|---|---|
| 0x01 | PING | - | STANDBY, ARMED, CONFIG, RECOVERY | - |
| 0x02 | REQUEST_STATUS | - | STANDBY, ARMED, CONFIG | - (a STATUS follows immediately) |
| 0x03 | REQUEST_ID | - | any state with a receiver on | - (an ID follows) |
| 0x10 | ARM_REQUEST | - | STANDBY | `token` u32, result PENDING_CONFIRM |
| 0x11 | ARM_CONFIRM | `token` u32 | STANDBY, with a request < 10 s old | OK → state ARMED |
| 0x12 | DISARM | - | ARMED | OK → state STANDBY |
| 0x20 | SET_RADIO | `profile` u8, `tx_power_dbm` i8 | STANDBY, RECOVERY | OK, then the switch per 1.9 |
| 0x21 | SET_BEACON_INTERVAL | `seconds` u16 | RECOVERY | - |
| 0x22 | LOCATE_BUZZER | `on` u8 | STANDBY, RECOVERY | - |
| 0x23 | CAMERA | `on` u8 | STANDBY, ARMED, RECOVERY | - |
| 0x30 | RESET_SENSOR | `sensor` u8 (0 GNSS, 1 IMU, 2 RADIO, 3 BARO) | STANDBY | - |
| 0x31 | GET_CONFIG | `key` u16 | STANDBY | `value` (≤ 8 B) |
| 0x32 | SET_CONFIG | `key` u16, `value` (≤ 8 B) | STANDBY | - (staged in RAM) |
| 0x33 | SAVE_CONFIG | - | STANDBY | - (written to flash) |
| 0x34 | REBOOT | - | STANDBY | - (restarts 2.5 s after the ACK; the log is flushed first; cancelled if no longer in STANDBY by then) |

- The allowed-state check lives in **one** table on the flight computer, shared with the USB console commands - the vehicle is always the final authority, whatever the ground believes the state is.
- Arming requires no critical fault (`health_has_critical_fault()`), checked again at ARM_CONFIRM.
- The arm `token` is random per request, so an ARM_CONFIRM from a previous attempt can never arm the vehicle.

### 1.12 Reliability

- **Downlink is one-way during flight - nothing is acknowledged.** Losses are covered by:
  - **sticky event bits** in every FLIGHT frame (one lost frame never hides an event)
  - **3 EVENT copies** with exact timestamps, de-duplicated by `event_count`
  - the **SUMMARY** in recovery
- **Commands are acknowledged:**
  - The ground retries a COMMAND (same `seq`, same MAC) in up to 3 consecutive talk windows until the ACK arrives.
  - The vehicle remembers the last 4 `(seq → ACK)` pairs. A repeated `seq` gets the **stored** ACK resent without executing the command again, so a lost ACK can never cause a command to run twice.
- **The ground counts, per link:**
  - frames lost (`seq` gaps)
  - frames corrupted (each validation step)
  - duplicates
  - reboots (`boot` changes)

### 1.13 Command authentication

- **The key.** Each vehicle and ground station share a 32-byte key. On the vehicle it lives in the flash config, set over USB; on the Pi, in the station config.
- **The MAC.** `mac = first 8 bytes of HMAC-SHA256(key, session_nonce ‖ header ‖ command ‖ args)` - everything in the frame before the MAC itself. `session_nonce` is the vehicle's current random-per-boot nonce from STATUS.
- **The vehicle checks a COMMAND in this order:**
  1. **MAC.** Wrong → AUTH_FAILED (rate-limited to one per second), nothing else happens.
  2. **Retry?** The `seq` matches one of the last 4 executed commands → resend that command's stored ACK, don't execute again. This is what makes the ground's retries (1.12) safe.
  3. **Replay?** The `seq` isn't newer than the last executed uplink `seq` this session → drop silently. "Newer" is serial-number arithmetic: 1 to 32767 ahead, mod 2¹⁶. The ground persists its counter, so a restarted ground station is still ahead.
  4. **Execute**, record `seq → ACK` in the cache, send the ACK.
- **Replay protection, in effect:**
  - A frame captured in an earlier session fails step 1, because the nonce changed.
  - One captured in this session is either a retry of a recent command (step 2: answered, never re-executed) or is dropped at step 3.
- **Amateur rules.** Authentication doesn't hide the content - every field stays readable on air - which is generally considered acceptable under amateur rules, unlike encryption.

### 1.14 Station identification

- **Vehicle:** sends an ID frame (with callsign) at boot and at least every 5 minutes, and stops only when its transmitter is off.
- **Ground station:** sends GROUND_ID at least every 10 minutes while it is transmitting commands, and after its last command.

### 1.15 Loss measurement and time

- **Loss.** Expected frames = `seq` delta, handling the wrap at 65536. Lost frames = expected − received. Reset the statistics when `boot` changes.
- **Live loss during a gap.** The ground also estimates loss *during* a gap from the time elapsed and the current schedule, since sequence gaps only show up when the next frame finally arrives.
- **Time.** Every frame carries `time_ms` (vehicle boot clock). STATUS and ID carry `unix_time_at_boot`, so the ground converts any vehicle timestamp to UTC as `unix_time_at_boot + time_ms / 1000`. The ground also records its own GPS-disciplined receive time for every frame.

---

## 2. Device link protocol (USB)

Used by the modem, the handheld (same protocol when plugged into a host), and later the tracker Pico (same framing and common messages, its own message range).

### 2.1 Transport

Each device exposes **two USB CDC interfaces**:

| Interface | Purpose |
|---|---|
| CDC 0 - console | Today's text console: `cdc_printf` output and typed commands (`RADIO STATUS`, ...). For people. |
| CDC 1 - link | This binary protocol. For software. |

Separating them means debug text can never corrupt the binary stream, and a human can watch the console while the daemon owns the link. On Linux they appear as `/dev/serial/by-id/...-if00` and `...-if02`, with the board's unique serial in the name.

### 2.2 Framing

- Each message is `COBS(header ‖ payload ‖ crc32)` followed by a `0x00` delimiter. COBS guarantees the encoded bytes never contain `0x00`, so the delimiter always marks a frame boundary.
- The CRC-32 is the same variant as the radio protocol, over header and payload.
- Max **decoded** message size 512 bytes. A receiver discards anything longer, anything that fails COBS decoding, and anything with a bad CRC, then resynchronises at the next `0x00`. Each case is counted.
- **The host sends `0x00` first when it opens the port**, which flushes any half-received frame on the device side.

### 2.3 Message header

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 1 | `type` | Message type (2.4) |
| 1 | 1 | `flags` | bit0 RESPONSE, bit1 ERROR, rest reserved |
| 2 | 2 | `seq` | Request: host's request id. Response: the same id echoed. Event: the device's own event counter (gaps = events dropped over USB). |

- Every request gets exactly one response, with the same `type` and the RESPONSE flag set, or RESPONSE|ERROR with a 1-byte error code payload.
- Events are unsolicited and never answered.

**Error codes:** 1 UNKNOWN_TYPE, 2 BAD_LENGTH, 3 BAD_PARAM, 4 BUSY, 5 NOT_PERMITTED, 6 RADIO_FAULT, 7 INTERNAL.

### 2.4 Message type ranges

| Range | Use |
|---|---|
| 0x01-0x0F | Common requests (every device) |
| 0x10-0x2F | Radio requests |
| 0x30-0x4F | Tracker requests (reserved) |
| 0x50-0x6F | Board-specific requests, e.g. handheld GNSS (reserved) |
| 0x80-0x8F | Common events |
| 0x90-0xAF | Radio events |
| 0xB0-0xCF | Tracker events (reserved) |

### 2.5 Common messages

| Type | Name | Request payload | Response / event payload |
|---|---|---|---|
| 0x01 | GET_INFO | - | `device_type` u8 (1 modem, 2 handheld, 3 flight, 4 tracker), `fw_version` u16, `link_proto` major u8 + minor u8, `radio_proto` major u8 + minor u8, `unique_id` 8 B, `capabilities` u32 (bit0 radio, bit1 msc, bit2 gnss, bit3 tracker, bit4 baro, ...), `max_message` u16 |
| 0x02 | GET_STATUS | - | `uptime_us` u64, `faults` u32, plus the radio block below when the device has a radio |
| 0x03 | PING | `host_time` u64 (opaque to the device) | `host_time` echoed, `device_time_us` u64 (device clock when the request was handled) |
| 0x04 | RESET_STATS | - | - |
| 0x05 | ENTER_BOOTLOADER | `magic` u32 = 0x5350_4E42 | - (sent, then the device reboots into BOOTSEL for a `picotool` firmware update, so the Pi can update a modem in the field) |
| 0x06 | REBOOT | `magic` u32 = 0x5242_4F54 ("RBOT") | - (sent, then the device restarts normally). The flight computer answers NOT_PERMITTED unless it's in STANDBY. (Device link 1.2) |
| 0x80 | HEARTBEAT | - | Every 1 s: `device_time_us` u64, `faults` u32, `usb_events_dropped` u16, plus the radio block |

**Radio block** (in GET_STATUS and HEARTBEAT):
- `state` u8 (`radio_state_t`, fixed wire values)
- `profile` u8, `tx_power_dbm` i8, `rest_mode` u8, `auto_follow` u8
- counters u32 each: `tx_started`, `tx_done`, `tx_timeouts`, `rx_packets`, `rx_crc_errors`, `rx_no_crc`, `rx_dropped`, `recoveries`

The heartbeat also lets the host detect a hung or unplugged device within a few seconds.

### 2.6 Radio messages

| Type | Name | Request payload | Response |
|---|---|---|---|
| 0x10 | SET_PROFILE | `profile` u8 | - |
| 0x11 | SET_TX_POWER | `dbm` i8 (2-20) | - |
| 0x12 | SET_REST_MODE | `mode` u8 (0 standby, 1 listen, 2 sleep) | - |
| 0x13 | SET_AUTO_FOLLOW | `enabled` u8, `vehicle_id` u8 (0 = follow any) | - |
| 0x20 | TRANSMIT | `timing` u8 (0 NOW, 1 NEXT_TALK_WINDOW), `vehicle_id` u8 (window to wait for), `expire_ms` u16 (give up if not sent by then; 0 = 10 s default), `frame` (1-255 B, a complete radio frame) | `tx_id` u16 (queued) - or BUSY when the queue (4 deep) is full |
| 0x21 | CANCEL_TX | `tx_id` u16 | - (NOT_PERMITTED if already on air) |
| 0x22 | OPEN_RX_WINDOW | `ms` u16 | `effective_ms` u16 |
| 0x23 | SET_RX_FORWARD_BAD | `enabled` u8 | - (diagnostics: also forward frames that failed the LoRa CRC, flagged) |

| Type | Event | Payload |
|---|---|---|
| 0x90 | RX_FRAME | `rx_time_us` u64 (device clock at RxDone), `profile` u8, `rssi_dbm` i16, `snr_q4` i8, `freq_error_hz` i32, `status` u8 (bit0 LoRa CRC ok, bit1 radio-frame CRC-32 ok, bit2 forwarded-bad), `len` u8, `frame` (len B, exactly as received) |
| 0x91 | TX_RESULT | `tx_id` u16, `result` u8 (0 SENT, 1 TX_TIMEOUT, 2 EXPIRED, 3 CANCELLED, 4 RADIO_FAULT), `airtime_calc_us` u32, `airtime_measured_us` u32, `tx_end_us` u64 |
| 0x92 | RADIO_EVENT | `kind` u8 (1 profile changed, 2 fault, 3 recovered, 4 RX window closed empty, 5 scan started, 6 scan found vehicle), `value` u8 (new profile, etc.), `cause` u8 (0 host, 1 auto-follow countdown, 2 auto-follow timeout, 3 scan) |

### 2.7 Device behaviour

- **The device forwards; it doesn't interpret.** RX_FRAME carries the raw radio frame plus signal metadata. Decoding, de-duplication and logging are the host's job.
  - The one exception: the modem parses the 12-byte radio header and checks the CRC-32. It needs to recognise "a valid downlink frame from vehicle X just ended" for talk windows and profile following. The same generated C code as on the vehicle does this.
- **Default rest mode is LISTEN** (as today).
- **Talk windows (NEXT_TALK_WINDOW):**
  - The modem holds the frame until the next valid downlink frame from `vehicle_id` ends, then transmits it after the talk-window guard (30 ms by default) - well inside the vehicle's window (1.10).
  - If the frame's state says ASCENT or DESCENT, the modem keeps waiting rather than transmit into a closed receiver.
  - It gives up at `expire_ms` and reports EXPIRED.
- **Auto-follow (default on):**
  - The modem follows the profile-switch countdown and runs the fallback scan from 1.9 itself, reporting every change as a RADIO_EVENT.
  - This lives on the device, not the host, because it's timing-critical and must work identically with the handheld and a bare modem.
  - A host SET_PROFILE turns auto-follow off until SET_AUTO_FOLLOW turns it back on.
- **No silent drops.** If the host stops reading, the device's USB buffer fills. Events that can't be queued are dropped and counted (`usb_events_dropped`), and the gap shows in the event `seq`.
- **Permissions.** Transmit requests are refused (NOT_PERMITTED) on boards whose firmware disallows them. The handheld allows them; the flight computer, if it ever exposes this link, would not.

### 2.8 Time synchronisation

- Device timestamps (`rx_time_us`, `tx_end_us`) use the device's monotonic µs clock.
- The host maps them to its own clock with PING: send `host_time`, receive `device_time_us`, and use the sample with the smallest round-trip time from a burst of ~10 as the offset.
- Repeat every 10 s to track crystal drift.
- On the Pi, the host clock is GPS-disciplined, so every RX_FRAME ends up with an accurate UTC receive time.

### 2.9 Handshake and versioning

1. The host opens the link port, sends `0x00`, then GET_INFO.
2. It refuses to proceed on an unknown `link_proto` major version, and warns on a `radio_proto` major mismatch with the schema it was generated from.
3. Then GET_STATUS, PING (time sync), and the configuration it wants (rest mode, profile, auto-follow).
4. Panels and features in the app follow `capabilities`, which is the same mechanism the station daemon uses to advertise its extra controls.

---

## 3. How it gets implemented

### 3.1 Schema and generator

- `schema/radio.toml` and `schema/device_link.toml`: every enum (with wire values), every message (type code, direction, fields with type/unit/scale/unknown value, allowed states for commands).
- `tools/protogen/` (Python): generates
  - **C** - `common/proto/radio_proto.{h,c}` and `device_link_proto.{h,c}`: plain structs in natural units plus `encode_*` / `decode_*` functions. These write and read fields one at a time, check lengths, and apply the forward-compatibility rule.
  - **Python** - `ground/spacenav_ground/proto/`: dataclasses with the same `encode` / `decode`.
  - **Golden vectors** - `tests/vectors/*.json` and `tests/host/generated/golden_*.c`, computed by the generator independently of both codecs.
- Generated files are **committed**, so firmware builds don't need Python. CI regenerates them and fails if the output differs from what's committed.

### 3.2 Firmware

- `common/proto/`:
  - `radio_frame.{h,c}` - header pack/parse, CRC-32 seal/check, the validation pipeline (1.7), sequence and boot counters
  - `cobs.{h,c}`
  - `device_link.{h,c}` - framing over CDC 1, request dispatch table, event queue
- `common/usb/`:
  - a second CDC interface (descriptors, `tusb_config.h`, `cdc_device.c` takes an interface index)
  - console stays on CDC 0
- **Flight computer:**
  - `telemetry.c` - the 1.8 schedule driven by flight state, EVENT copies, profile-switch countdown
  - `uplink.c` - COMMAND validation, MAC and replay checks, the ACK cache, the shared allowed-state table, two-step arming
  - HMAC-SHA256 from a small vetted implementation (mbedtls ships with the pico-sdk)
  - config storage for vehicle id, callsign, key and boot counter
- **Modem:** the radio messages (2.6), the transmit queue with talk-window scheduling, auto-follow + scan, heartbeat. `radio_test.c` stays on the console for bench work.
- **Handheld:** the same device link as the modem, plus later board-specific messages.

### 3.3 Ground (Python)

- `spacenav_ground/links/serial_device.py`:
  - COBS framing and CRC
  - request/response over asyncio (one future per `seq`), with timeouts
  - an event stream
  - automatic reconnect
  - time sync
- `spacenav_ground/core/`:
  - radio frame validation (same pipeline as 1.7), decoding
  - per-link statistics (loss, corruption, link margin from SNR)
  - the command tracker: queued → sent → acknowledged / failed, with retries
  - raw log writer (every RX_FRAME and TX_RESULT exactly as received, plus metadata) and replay

### 3.4 Testing

- **Golden vectors.** The generator emits example messages with known field values. C (host-compiled) and Python must both encode them to identical bytes, and decode the bytes back to identical values.
- **Fuzzing.** Every decoder is run on random and truncated input under AddressSanitizer on the host: it may reject, but must never crash or read out of bounds.
- **COBS and CRC** round-trip tests, including frames at the size limits.
- **Simulator tests.** The existing host simulator tests extend to cover the telemetry schedule, the profile-switch countdown, the talk-window timing and auto-follow, against a simulated chip.
- **Hardware-in-the-loop.** Flight board ↔ modem ↔ laptop script on the bench, with attenuators, before any of it reaches the app.

### 3.5 Order of work

1. Schema + generator + golden vectors (no firmware changes yet).
2. `radio_frame` + TEST and STATUS on the flight computer; a laptop script decodes them through today's console-printing modem.
3. Device link: second CDC, COBS framing, common messages, RX_FRAME/TX_RESULT; the Python serial link and raw logger.
4. The full downlink set and the schedule by flight state; EVENT and SUMMARY; profile switching + modem auto-follow.
5. Uplink: COMMAND, ACK, authentication, talk windows, two-step arming.

---

## 4. Open decisions

| Decision | Proposed default |
|---|---|
| Callsign | Needed before anything transmits outside the bench |
| Vehicle id assignment | Set once over USB, stored in flash; ground config lists known vehicles |
| How the authentication key is provisioned | Generated by a ground tool, written to the vehicle over USB console, stored in the Pi's station config |
| FLIGHT rate in ascent | 4 Hz (≈66% airtime). 3 Hz leaves more margin for EVENT copies. |
| Quaternion in FLIGHT | Included (needed for the 3D attitude view); costs 8 B ≈ 15 ms per frame |
| Position history in FLIGHT (previous fixes as offsets) | Left out of v1; can be appended in v1.x if in-flight loss turns out high |
| Talk window after STANDBY/ARMED downlink | 100 ms |
| Recovery RX window and beacon interval | 1 s window, 5 s interval |
| What CONFIG mode transmits | STATUS every 5 s, configurable to off |

---

## 5. Implementation notes (v1)

Where things live:

| Piece | Files |
|---|---|
| Schemas + generator | `schema/*.toml`, `tools/protogen/protogen.py` (`--check` for CI) |
| Generated codecs | `common/proto/generated/`, `ground/spacenav_ground/proto/` |
| Radio frames, COBS, device link framing, command auth | `common/proto/` - mirrored in `ground/spacenav_ground/{radio_frame,cobs,device_link,auth}.py` |
| SHA-256 / HMAC | `common/core/sha256.c` |
| Second USB CDC (console + link) | `common/usb/` |
| Device link core (all firmwares) | `common/link/device_link.c` |
| Radio service (modem, handheld) | `common/link/radio_service.c` |
| Flight downlink / uplink / config | `firmware/flight/telemetry.c`, `uplink.c`, `fc_config.c` |
| Ground station core, raw log, CLI | `ground/spacenav_ground/core.py`, `rawlog.py`, `cli.py` |
| Tests | `make -C tests/host`, `PYTHONPATH=ground:ground/tests python3 -m unittest discover -s ground/tests` |

Behaviour decided while implementing:

- **Config changes need a reboot.** SET_CONFIG and the console `CONFIG` commands edit a staged copy. SAVE_CONFIG / `CONFIG SAVE` writes it to the RP2040's own flash (last 4 KB sector), and the firmware runs on it after the next boot - so a new vehicle id or key can't cut off the session that set it. The boot counter is written every boot.
- **No key, no commands.** Until `CONFIG KEY <64 hex>` is saved, every radio command is answered AUTH_FAILED. `spacenav keygen FILE` makes a key and prints the console line.
- **Battery** is measured through the divider on GPIO 28 (`boards/spacenav/battery.c`), filtered over ~40 ms, and sent as `0` (unknown) below 1 V, i.e. no battery connected. The beacon doesn't slow down on low battery yet.
- **Fields with no data source yet** send their "unknown" value: vertical speed (waits for the navigation filter), attitude quaternion (the BNO055 deliberately runs in raw AMG mode - its built-in fusion wasn't designed for rocket flight - so attitude waits for an onboard filter, e.g. a Kalman filter). The axial acceleration assumes the IMU's z axis is along the airframe. SUMMARY's peak acceleration and `apogee` (the highest `baro_alt` since arming) are sampled at 10 Hz - a placeholder until flight logic tracks them at the sensor rate.
- **Launch / apogee / landing detection doesn't exist yet.** Flight states change only by command (ARM / DISARM) or the bench-only console `MODE` command, which bypasses every check. The schedule, events, profile switch and recovery beacon all follow whatever the state is.
- **CAMERA** drives GPIO9 on the flight computer: high = on, low = off. The pin is driven low first thing at power-up, so the camera is off after every reset. STATUS reports it in `sys_flags` bit 2 (`CAMERA_ON`).
- **`TELEM OFF`** on the flight console stops all transmission - for bench work without an antenna.
- **Leaving recovery** switches the radio back to FLIGHT as soon as the radio is free - it's usually asleep or in an RX window at the moment the mode changes - and nothing is transmitted on the old profile in between.
- **Ground retries** follow the vehicle's measured frame spacing (about 1.5 × spacing + 0.8 s per attempt, 1.5-15 s), up to 4 attempts.
- **TEST frames** replace the old ASCII `SNTEST` beacon (`RADIO BEACON <ms> [frame bytes]`). `RADIO TX <text>` still sends raw bytes, for interop checks against other LoRa implementations.
