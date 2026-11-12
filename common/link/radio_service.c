#include "radio_service.h"
#include "device_link.h"
#include "radio_frame.h"
#include "rl_msgs.h"
#include "dl_msgs.h"
#include "cdc_device.h"

#include "pico/time.h"

#include <string.h>

#define TX_QUEUE_LEN            4
// Talk-window guard (docs/protocols.md 1.10): wait this long after the
// vehicle's frame ends before transmitting. Measured on hardware: the
// flight computer's main loop can take ~20 ms to put its radio back into
// receive after a transmission; with no guard only ~1 in 3 commands was
// heard, with 10-30 ms all were. 30 ms leaves margin and stays well inside
// the vehicle's 100 ms window.
#define TALK_GUARD_DEFAULT_US   (30 * 1000)
#define TX_DEFAULT_EXPIRE_US    (10 * 1000 * 1000ULL)

// Auto-follow (docs/protocols.md 1.9). A countdown that stops short of 1
// switches anyway after 3 expected frame periods; the period is learned
// from the vehicle's own frame spacing, clamped to something sane.
#define FOLLOW_MISSED_FRAMES    3
#define FOLLOW_PERIOD_MIN_US    (1000 * 1000ULL)
#define FOLLOW_PERIOD_MAX_US    (20 * 1000 * 1000ULL)
#define FOLLOW_MIN_INTERVAL_US  (50 * 1000ULL)    // ignore EVENT copies sent back-to-back
#define SCAN_AFTER_US           (15 * 1000 * 1000ULL)
// Each profile is listened on for slightly more than the vehicle's
// default 5 s beacon interval plus one beacon's airtime.
#define SCAN_DWELL_US           (6500 * 1000ULL)

typedef struct {
    bool     used;
    uint32_t order;           // enqueue order - lower is older
    uint16_t tx_id;
    uint8_t  timing;          // DL_TX_TIMING_*
    uint8_t  vehicle_id;
    uint64_t expire_us;
    uint8_t  len;
    uint8_t  frame[RADIO_FRAME_MAX_SIZE];
} tx_item_t;

static tx_item_t tx_queue[TX_QUEUE_LEN];
static uint32_t  talk_guard_us = TALK_GUARD_DEFAULT_US;
static int       talk_item = -1;          // queue index waiting for its guard to pass
static uint64_t  talk_due_us = 0;
static uint32_t  tx_order = 0;
static uint16_t  next_tx_id = 1;

static bool     inflight = false;
static uint16_t inflight_id = 0;
static uint32_t inflight_airtime_us = 0;
static uint32_t base_tx_done = 0;
static uint32_t base_tx_timeouts = 0;

static bool     follow_enabled = true;
static uint8_t  follow_vehicle = 0;       // 0 = any
static uint64_t last_valid_rx_us = 0;
static uint64_t frame_interval_us = FOLLOW_PERIOD_MIN_US;
static bool     switch_due = false;       // countdown 1 seen, radio was busy - switch as soon as possible
static bool     switch_pending = false;   // countdown 3/2 seen - switch if the countdown-1 frame never comes
static uint8_t  switch_target = 0;
static bool     scanning = false;
static uint64_t next_scan_hop_us = 0;

static radio_state_t last_state = RADIO_STATE_FAULT;
static uint32_t last_window_timeouts = 0;

// ---------------------------------------------------------------------------
// Events

static void send_radio_event(uint8_t kind, uint8_t value, uint8_t cause) {
    dl_radio_event_evt_t e = { .kind = kind, .value = value, .cause = cause };
    uint8_t buf[DL_RADIO_EVENT_EVT_MAX_SIZE];
    int n = dl_radio_event_evt_encode(&e, buf, sizeof(buf));
    device_link_send_event(DL_MSG_RADIO_EVENT, buf, (size_t)n);
}

static void send_tx_result(uint16_t tx_id, uint8_t result, uint32_t airtime_calc_us, uint32_t measured_us) {
    dl_tx_result_evt_t r = {
        .tx_id = tx_id, .result = result,
        .airtime_calc_us = airtime_calc_us, .airtime_measured_us = measured_us,
        .tx_end_us = time_us_64(),
    };
    uint8_t buf[DL_TX_RESULT_EVT_MAX_SIZE];
    int n = dl_tx_result_evt_encode(&r, buf, sizeof(buf));
    device_link_send_event(DL_MSG_TX_RESULT, buf, (size_t)n);
}

static bool switch_profile(uint8_t target, uint8_t cause) {
    if (target >= RADIO_PROFILE_COUNT) return false;
    if ((uint8_t)radio_get_profile() == target) return true;
    if (!radio_set_profile((radio_profile_t)target)) return false;
    send_radio_event(DL_RADIO_EVENT_KIND_PROFILE_CHANGED, target, cause);
    return true;
}

// ---------------------------------------------------------------------------
// Transmit queue

static tx_item_t *oldest(uint8_t timing, int vehicle_id) {
    tx_item_t *best = NULL;
    for (int i = 0; i < TX_QUEUE_LEN; i++) {
        tx_item_t *it = &tx_queue[i];
        if (!it->used || it->timing != timing) continue;
        if (vehicle_id >= 0 && it->vehicle_id != (uint8_t)vehicle_id) continue;
        if (!best || it->order < best->order) best = it;
    }
    return best;
}

static bool start_tx(tx_item_t *it) {
    if (!radio_send(it->frame, it->len)) {
        return false;
    }
    const radio_stats_t *s = radio_get_stats();
    inflight = true;
    inflight_id = it->tx_id;
    inflight_airtime_us = s->last_tx_airtime_us;
    base_tx_done = s->tx_done;
    base_tx_timeouts = s->tx_timeouts;
    it->used = false;
    return true;
}

static void service_inflight(void) {
    if (!inflight || radio_get_state() == RADIO_STATE_TX) return;

    const radio_stats_t *s = radio_get_stats();
    uint8_t result;
    uint32_t measured = 0;
    if (s->tx_done != base_tx_done) {
        result = DL_TX_RESULT_SENT;
        measured = s->last_tx_measured_us;
    } else if (s->tx_timeouts != base_tx_timeouts) {
        result = DL_TX_RESULT_TX_TIMEOUT;
    } else {
        result = DL_TX_RESULT_RADIO_FAULT;
    }
    inflight = false;
    send_tx_result(inflight_id, result, inflight_airtime_us, measured);
}

static void expire_items(uint64_t now) {
    for (int i = 0; i < TX_QUEUE_LEN; i++) {
        tx_item_t *it = &tx_queue[i];
        if (it->used && now >= it->expire_us) {
            it->used = false;
            send_tx_result(it->tx_id, DL_TX_RESULT_EXPIRED, 0, 0);
        }
    }
}

// ---------------------------------------------------------------------------
// Receive path

void radio_service_on_packet(const radio_packet_t *pkt) {
    radio_frame_view_t v;
    bool frame_ok = pkt->crc_ok && radio_frame_parse(pkt->data, pkt->len, &v) == RADIO_FRAME_OK;

    if (device_link_host_connected()) {
        // Static: the event holds a full 255-byte frame.
        static dl_rx_frame_evt_t e;
        e.rx_time_us = pkt->rx_time_us;
        e.profile = pkt->profile;
        e.rssi_dbm = pkt->rssi_dbm;
        e.snr_q4 = pkt->snr_q4;
        e.freq_error_hz = pkt->freq_error_hz;
        e.status = (uint8_t)((pkt->crc_ok ? DL_RX_STATUS_LORA_CRC_OK : DL_RX_STATUS_FORWARDED_BAD) |
                             (frame_ok ? DL_RX_STATUS_FRAME_OK : 0));
        e.frame_len = pkt->len;
        memcpy(e.frame, pkt->data, pkt->len);

        static uint8_t buf[DL_RX_FRAME_EVT_MAX_SIZE];
        int n = dl_rx_frame_evt_encode(&e, buf, sizeof(buf));
        if (n > 0) {
            device_link_send_event(DL_MSG_RX_FRAME, buf, (size_t)n);
        }
    }

    // Everything below acts on the vehicle's downlink only.
    if (!frame_ok || radio_frame_flags_dir(v.hdr.flags) != RADIO_FRAME_DIR_DOWN) return;

    uint8_t countdown = radio_frame_flags_countdown(v.hdr.flags);
    bool tracked = (follow_vehicle == 0 || v.hdr.vehicle_id == follow_vehicle);

    // Talk window (1.10): the vehicle just finished talking and is now
    // listening - unless it's in flight (receiver off) or about to switch
    // profile (it wouldn't hear us on this one).
    bool receiver_on = v.hdr.state != RL_FLIGHT_STATE_ASCENT && v.hdr.state != RL_FLIGHT_STATE_DESCENT;
    if (receiver_on && countdown == 0 && !inflight && talk_item < 0) {
        tx_item_t *it = oldest(DL_TX_TIMING_NEXT_TALK_WINDOW, v.hdr.vehicle_id);
        if (it) {
            if (talk_guard_us == 0) {
                start_tx(it);
            } else {
                talk_item = (int)(it - tx_queue);
                talk_due_us = pkt->rx_time_us + talk_guard_us;
            }
        }
    }

    if (!tracked) return;

    if (last_valid_rx_us != 0 && pkt->rx_time_us > last_valid_rx_us) {
        uint64_t interval = pkt->rx_time_us - last_valid_rx_us;
        if (interval >= FOLLOW_MIN_INTERVAL_US) {
            frame_interval_us = interval;
        }
    }
    last_valid_rx_us = pkt->rx_time_us;

    if (scanning) {
        scanning = false;
        send_radio_event(DL_RADIO_EVENT_KIND_SCAN_FOUND, (uint8_t)radio_get_profile(), DL_RADIO_EVENT_CAUSE_SCAN);
    }

    if (!follow_enabled) return;

    switch_target = radio_frame_flags_target(v.hdr.flags);
    if (countdown == 1) {
        // The vehicle switches right after this frame.
        switch_pending = false;
        switch_due = !switch_profile(switch_target, DL_RADIO_EVENT_CAUSE_AUTO_FOLLOW_COUNTDOWN);
    } else if (countdown >= 2) {
        switch_pending = true;
        switch_due = false;
    } else {
        switch_pending = false;
        switch_due = false;
    }
}

// ---------------------------------------------------------------------------
// Request handlers

static void respond_ok(const dl_message_t *req) {
    device_link_respond(req, NULL, 0);
}

static void handle_set_profile(const dl_message_t *req) {
    dl_set_profile_req_t r;
    if (!dl_set_profile_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (r.profile >= RADIO_PROFILE_COUNT) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    // The host has taken over profile selection.
    follow_enabled = false;
    switch_pending = false;
    switch_due = false;
    scanning = false;
    if (!switch_profile(r.profile, DL_RADIO_EVENT_CAUSE_HOST)) {
        device_link_respond_error(req, radio_get_state() == RADIO_STATE_FAULT ? DL_ERROR_RADIO_FAULT : DL_ERROR_BUSY);
        return;
    }
    respond_ok(req);
}

static void handle_set_tx_power(const dl_message_t *req) {
    dl_set_tx_power_req_t r;
    if (!dl_set_tx_power_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (r.dbm < 2 || r.dbm > 20) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    if (!radio_set_tx_power(r.dbm)) {
        device_link_respond_error(req, radio_get_state() == RADIO_STATE_FAULT ? DL_ERROR_RADIO_FAULT : DL_ERROR_BUSY);
        return;
    }
    respond_ok(req);
}

static void handle_set_rest_mode(const dl_message_t *req) {
    dl_set_rest_mode_req_t r;
    if (!dl_set_rest_mode_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    radio_rest_t rest;
    switch (r.mode) {
        case DL_REST_MODE_STANDBY: rest = RADIO_REST_STANDBY; break;
        case DL_REST_MODE_LISTEN:  rest = RADIO_REST_LISTEN;  break;
        case DL_REST_MODE_SLEEP:   rest = RADIO_REST_SLEEP;   break;
        default:
            device_link_respond_error(req, DL_ERROR_BAD_PARAM);
            return;
    }
    radio_set_rest_mode(rest);
    respond_ok(req);
}

static void handle_set_auto_follow(const dl_message_t *req) {
    dl_set_auto_follow_req_t r;
    if (!dl_set_auto_follow_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    follow_enabled = r.enabled != 0;
    follow_vehicle = r.vehicle_id;
    switch_pending = false;
    switch_due = false;
    scanning = false;
    last_valid_rx_us = time_us_64(); // fresh start - don't begin scanning right away
    respond_ok(req);
}

static void handle_transmit(const dl_message_t *req) {
    // Static: the request carries a full 255-byte frame.
    static dl_transmit_req_t r;
    if (!dl_transmit_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (r.frame_len == 0 ||
        (r.timing != DL_TX_TIMING_NOW && r.timing != DL_TX_TIMING_NEXT_TALK_WINDOW)) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }

    tx_item_t *slot = NULL;
    for (int i = 0; i < TX_QUEUE_LEN; i++) {
        if (!tx_queue[i].used) { slot = &tx_queue[i]; break; }
    }
    if (!slot) {
        device_link_respond_error(req, DL_ERROR_BUSY);
        return;
    }

    uint64_t expire = r.expire_ms ? (uint64_t)r.expire_ms * 1000 : TX_DEFAULT_EXPIRE_US;
    slot->used = true;
    slot->order = tx_order++;
    slot->tx_id = next_tx_id++;
    if (next_tx_id == 0) next_tx_id = 1;
    slot->timing = r.timing;
    slot->vehicle_id = r.vehicle_id;
    slot->expire_us = time_us_64() + expire;
    slot->len = r.frame_len;
    memcpy(slot->frame, r.frame, r.frame_len);

    dl_transmit_resp_t resp = { .tx_id = slot->tx_id };
    uint8_t buf[DL_TRANSMIT_RESP_MAX_SIZE];
    int n = dl_transmit_resp_encode(&resp, buf, sizeof(buf));
    device_link_respond(req, buf, (size_t)n);
}

static void handle_cancel_tx(const dl_message_t *req) {
    dl_cancel_tx_req_t r;
    if (!dl_cancel_tx_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (inflight && inflight_id == r.tx_id) {
        device_link_respond_error(req, DL_ERROR_NOT_PERMITTED); // already on air
        return;
    }
    for (int i = 0; i < TX_QUEUE_LEN; i++) {
        if (tx_queue[i].used && tx_queue[i].tx_id == r.tx_id) {
            tx_queue[i].used = false;
            respond_ok(req);
            send_tx_result(r.tx_id, DL_TX_RESULT_CANCELLED, 0, 0);
            return;
        }
    }
    device_link_respond_error(req, DL_ERROR_BAD_PARAM);
}

static void handle_open_rx_window(const dl_message_t *req) {
    dl_open_rx_window_req_t r;
    if (!dl_open_rx_window_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    uint32_t effective = radio_open_rx_window(r.ms);
    if (effective == 0) {
        device_link_respond_error(req, radio_get_state() == RADIO_STATE_FAULT ? DL_ERROR_RADIO_FAULT : DL_ERROR_BUSY);
        return;
    }
    dl_open_rx_window_resp_t resp = { .effective_ms = (uint16_t)(effective > 0xFFFF ? 0xFFFF : effective) };
    uint8_t buf[DL_OPEN_RX_WINDOW_RESP_MAX_SIZE];
    int n = dl_open_rx_window_resp_encode(&resp, buf, sizeof(buf));
    device_link_respond(req, buf, (size_t)n);
}

static void handle_set_rx_forward_bad(const dl_message_t *req) {
    dl_set_rx_forward_bad_req_t r;
    if (!dl_set_rx_forward_bad_req_decode(&r, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    radio_set_forward_bad(r.enabled != 0);
    respond_ok(req);
}

// ---------------------------------------------------------------------------
// Status

static uint8_t wire_radio_state(radio_state_t s) {
    switch (s) {
        case RADIO_STATE_FAULT:      return DL_RADIO_STATE_FAULT;
        case RADIO_STATE_RECOVERING: return DL_RADIO_STATE_RECOVERING;
        case RADIO_STATE_IDLE:       return DL_RADIO_STATE_IDLE;
        case RADIO_STATE_SLEEP:      return DL_RADIO_STATE_SLEEP;
        case RADIO_STATE_LISTEN:     return DL_RADIO_STATE_LISTEN;
        case RADIO_STATE_TX:         return DL_RADIO_STATE_TX;
        case RADIO_STATE_RX_WINDOW:  return DL_RADIO_STATE_RX_WINDOW;
    }
    return DL_RADIO_STATE_NONE;
}

static uint8_t wire_rest_mode(radio_rest_t r) {
    switch (r) {
        case RADIO_REST_STANDBY: return DL_REST_MODE_STANDBY;
        case RADIO_REST_LISTEN:  return DL_REST_MODE_LISTEN;
        case RADIO_REST_SLEEP:   return DL_REST_MODE_SLEEP;
    }
    return DL_REST_MODE_STANDBY;
}

static void fill_status(dl_device_status_t *st) {
    const radio_stats_t *s = radio_get_stats();
    st->radio_state   = wire_radio_state(radio_get_state());
    st->profile       = (uint8_t)radio_get_profile();
    st->tx_power_dbm  = radio_get_tx_power();
    st->rest_mode     = wire_rest_mode(radio_get_rest_mode());
    st->auto_follow   = follow_enabled ? 1 : 0;
    st->tx_started    = s->tx_started;
    st->tx_done       = s->tx_done;
    st->tx_timeouts   = s->tx_timeouts;
    st->rx_packets    = s->rx_packets;
    st->rx_crc_errors = s->rx_crc_errors;
    st->rx_no_crc     = s->rx_no_crc;
    st->rx_dropped    = s->rx_dropped;
    st->recoveries    = s->recoveries_started;
}

static void reset_stats(void) {
    radio_reset_stats();
    last_window_timeouts = 0;
    // A transmission in flight compares against counters that just reset.
    base_tx_done = 0;
    base_tx_timeouts = 0;
}

// ---------------------------------------------------------------------------

void radio_service_set_talk_guard_us(uint32_t us) {
    talk_guard_us = us;
}

uint32_t radio_service_talk_guard_us(void) {
    return talk_guard_us;
}

void radio_service_print_status(void) {
    int queued = 0;
    for (int i = 0; i < TX_QUEUE_LEN; i++) queued += tx_queue[i].used;
    cdc_printf("Link: talk guard %lu us, auto-follow %s (vehicle %u), %s, %d queued, %s\n",
        (unsigned long)talk_guard_us, follow_enabled ? "on" : "off", (unsigned)follow_vehicle,
        scanning ? "SCANNING" : "not scanning", queued, inflight ? "transmitting" : "idle");
}

void radio_service_init(void) {
    memset(tx_queue, 0, sizeof(tx_queue));
    last_valid_rx_us = time_us_64();
    last_state = radio_get_state();
    last_window_timeouts = radio_get_stats()->rx_window_timeouts;

    device_link_register(DL_MSG_SET_PROFILE, handle_set_profile);
    device_link_register(DL_MSG_SET_TX_POWER, handle_set_tx_power);
    device_link_register(DL_MSG_SET_REST_MODE, handle_set_rest_mode);
    device_link_register(DL_MSG_SET_AUTO_FOLLOW, handle_set_auto_follow);
    device_link_register(DL_MSG_TRANSMIT, handle_transmit);
    device_link_register(DL_MSG_CANCEL_TX, handle_cancel_tx);
    device_link_register(DL_MSG_OPEN_RX_WINDOW, handle_open_rx_window);
    device_link_register(DL_MSG_SET_RX_FORWARD_BAD, handle_set_rx_forward_bad);
    device_link_set_status_filler(fill_status);
    device_link_set_reset_stats_hook(reset_stats);
}

void radio_service_task(void) {
    uint64_t now = time_us_64();

    service_inflight();

    if (talk_item >= 0 && now >= talk_due_us) {
        tx_item_t *it = &tx_queue[talk_item];
        if (!it->used) {
            talk_item = -1;                 // expired or cancelled meanwhile
        } else if (!inflight && radio_is_ready()) {
            talk_item = -1;
            start_tx(it);
        }
    }

    expire_items(now);

    if (!inflight && radio_is_ready()) {
        tx_item_t *it = oldest(DL_TX_TIMING_NOW, -1);
        if (it) {
            start_tx(it);
        }
    }

    // Radio health events.
    radio_state_t st = radio_get_state();
    if (st != last_state) {
        if (st == RADIO_STATE_FAULT) {
            send_radio_event(DL_RADIO_EVENT_KIND_FAULT, 0, DL_RADIO_EVENT_CAUSE_INTERNAL);
        } else if ((last_state == RADIO_STATE_FAULT || last_state == RADIO_STATE_RECOVERING) && radio_is_ready()) {
            send_radio_event(DL_RADIO_EVENT_KIND_RECOVERED, 0, DL_RADIO_EVENT_CAUSE_INTERNAL);
        }
        last_state = st;
    }
    uint32_t wt = radio_get_stats()->rx_window_timeouts;
    if (wt != last_window_timeouts) {
        last_window_timeouts = wt;
        send_radio_event(DL_RADIO_EVENT_KIND_RX_WINDOW_EMPTY, 0, DL_RADIO_EVENT_CAUSE_INTERNAL);
    }

    if (!follow_enabled || inflight || !radio_is_ready()) return;

    uint64_t quiet = now - last_valid_rx_us;

    if (switch_due) {
        if (switch_profile(switch_target, DL_RADIO_EVENT_CAUSE_AUTO_FOLLOW_COUNTDOWN)) {
            switch_due = false;
        }
    } else if (switch_pending) {
        // The countdown started but its last frame never arrived.
        uint64_t period = frame_interval_us;
        if (period < FOLLOW_PERIOD_MIN_US) period = FOLLOW_PERIOD_MIN_US;
        if (period > FOLLOW_PERIOD_MAX_US) period = FOLLOW_PERIOD_MAX_US;
        if (quiet >= FOLLOW_MISSED_FRAMES * period &&
            switch_profile(switch_target, DL_RADIO_EVENT_CAUSE_AUTO_FOLLOW_TIMEOUT)) {
            switch_pending = false;
        }
    }

    if (quiet >= SCAN_AFTER_US) {
        if (!scanning) {
            scanning = true;
            switch_pending = false;
            switch_due = false;
            next_scan_hop_us = now;
            send_radio_event(DL_RADIO_EVENT_KIND_SCAN_STARTED, (uint8_t)radio_get_profile(), DL_RADIO_EVENT_CAUSE_SCAN);
        }
        if (now >= next_scan_hop_us) {
            uint8_t other = radio_get_profile() == RADIO_PROFILE_FLIGHT ? RADIO_PROFILE_BEACON : RADIO_PROFILE_FLIGHT;
            if (switch_profile(other, DL_RADIO_EVENT_CAUSE_SCAN)) {
                next_scan_hop_us = now + SCAN_DWELL_US;
            }
        }
    }
}
