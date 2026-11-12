#include "device_link.h"
#include "cdc_device.h"
#include "health.h"
#include "version.h"
#include "rl_msgs.h"

#include "pico/stdlib.h"
#include "pico/time.h"
#include "pico/unique_id.h"
#include "pico/bootrom.h"
#include "hardware/watchdog.h"

#include <string.h>

_Static_assert(DL_MAX_ENCODED <= CDC_LINK_MAX_MESSAGE, "a device link frame must fit one CDC link message");

#define DL_MAX_HANDLERS          24
#define DL_HEARTBEAT_INTERVAL_US (1000 * 1000ULL)
#define DL_BOOTLOADER_MAGIC      0x53504E42u
// Long enough for core1 to push the ENTER_BOOTLOADER response out first.
#define DL_BOOTLOADER_DELAY_US   (100 * 1000ULL)
#define DL_REBOOT_MAGIC          0x52424F54u    // "RBOT"

typedef struct {
    uint8_t type;
    dl_request_handler_t handler;
} dl_handler_entry_t;

static dl_device_info_t info;
static dl_handler_entry_t handlers[DL_MAX_HANDLERS];
static int num_handlers = 0;
static dl_status_filler_t status_filler = NULL;
static void (*reset_stats_hook)(void) = NULL;

static dl_deframer_t deframer;
static dl_message_t rx_msg;

static uint16_t event_seq = 0;
static uint16_t events_dropped = 0;
static uint64_t next_heartbeat_us = 0;
static uint64_t bootloader_at_us = 0;   // 0 = not requested
static uint64_t reboot_at_us = 0;       // 0 = not requested
static bool (*reboot_allowed)(void) = NULL;
static void (*before_reboot)(void) = NULL;

// ---------------------------------------------------------------------------

static bool send(uint8_t type, uint8_t flags, uint16_t seq, const uint8_t *payload, size_t len) {
    static uint8_t encoded[DL_MAX_ENCODED];   // static: too big for the stack
    dl_header_t h = { .type = type, .flags = flags, .seq = seq };

    size_t n = dl_frame_encode(&h, payload, len, encoded, sizeof(encoded));
    if (n == 0) {
        return false;
    }
    return cdc_link_write(encoded, n);
}

bool device_link_respond(const dl_message_t *req, const uint8_t *payload, size_t len) {
    return send(req->hdr.type, DL_HEADER_FLAGS_RESPONSE, req->hdr.seq, payload, len);
}

bool device_link_respond_error(const dl_message_t *req, uint8_t code) {
    dl_error_payload_t e = { .code = code };
    uint8_t buf[DL_ERROR_PAYLOAD_MAX_SIZE];
    int n = dl_error_payload_encode(&e, buf, sizeof(buf));
    return send(req->hdr.type, DL_HEADER_FLAGS_RESPONSE | DL_HEADER_FLAGS_ERROR, req->hdr.seq, buf, (size_t)n);
}

bool device_link_send_event(uint8_t type, const uint8_t *payload, size_t len) {
    if (!cdc_link_connected()) {
        return false;
    }
    if (!send(type, 0, event_seq, payload, len)) {
        events_dropped++;
        return false;
    }
    event_seq++;
    return true;
}

bool device_link_host_connected(void) {
    return cdc_link_connected();
}

// ---------------------------------------------------------------------------
// Common messages

static void fill_status(dl_device_status_t *st) {
    memset(st, 0, sizeof(*st));
    st->device_time_us = time_us_64();
    st->faults = health_get_faults();
    st->usb_events_dropped = events_dropped;
    st->radio_state = DL_RADIO_STATE_NONE;
    if (status_filler) {
        status_filler(st);
    }
}

static void handle_get_info(const dl_message_t *req) {
    dl_get_info_resp_t r;
    memset(&r, 0, sizeof(r));
    r.device_type = info.device_type;
    r.fw_version = info.fw_version;
    r.link_major = DL_PROTO_MAJOR;
    r.link_minor = DL_PROTO_MINOR;
    r.radio_major = RL_PROTO_MAJOR;
    r.radio_minor = RL_PROTO_MINOR;
    pico_unique_board_id_t id;
    pico_get_unique_board_id(&id);
    _Static_assert(sizeof(id.id) == sizeof(r.unique_id), "unique id size");
    memcpy(r.unique_id, id.id, sizeof(r.unique_id));
    r.capabilities = info.capabilities;
    r.max_message = DL_MAX_MESSAGE;

    uint8_t buf[DL_GET_INFO_RESP_MAX_SIZE];
    int n = dl_get_info_resp_encode(&r, buf, sizeof(buf));
    device_link_respond(req, buf, (size_t)n);
}

static void handle_get_status(const dl_message_t *req) {
    dl_device_status_t st;
    fill_status(&st);
    uint8_t buf[DL_DEVICE_STATUS_MAX_SIZE];
    int n = dl_device_status_encode(&st, buf, sizeof(buf));
    device_link_respond(req, buf, (size_t)n);
}

static void handle_ping(const dl_message_t *req) {
    dl_ping_req_t p;
    if (!dl_ping_req_decode(&p, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    dl_ping_resp_t r = { .host_time = p.host_time, .device_time_us = time_us_64() };
    uint8_t buf[DL_PING_RESP_MAX_SIZE];
    int n = dl_ping_resp_encode(&r, buf, sizeof(buf));
    device_link_respond(req, buf, (size_t)n);
}

static void handle_reset_stats(const dl_message_t *req) {
    events_dropped = 0;
    if (reset_stats_hook) {
        reset_stats_hook();
    }
    device_link_respond(req, NULL, 0);
}

static void handle_enter_bootloader(const dl_message_t *req) {
    dl_enter_bootloader_req_t b;
    if (!dl_enter_bootloader_req_decode(&b, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (b.magic != DL_BOOTLOADER_MAGIC) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    device_link_respond(req, NULL, 0);
    bootloader_at_us = time_us_64() + DL_BOOTLOADER_DELAY_US;
}

static void handle_reboot(const dl_message_t *req) {
    dl_reboot_req_t b;
    if (!dl_reboot_req_decode(&b, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (b.magic != DL_REBOOT_MAGIC) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    if (reboot_allowed != NULL && !reboot_allowed()) {
        device_link_respond_error(req, DL_ERROR_NOT_PERMITTED);
        return;
    }
    device_link_respond(req, NULL, 0);
    reboot_at_us = time_us_64() + DL_BOOTLOADER_DELAY_US;
}

void device_link_set_reboot_hooks(bool (*allowed)(void), void (*before)(void)) {
    reboot_allowed = allowed;
    before_reboot = before;
}

void device_link_reboot_now(void) {
    if (before_reboot != NULL) {
        before_reboot();
    }
    watchdog_reboot(0, 0, 0);
    while (true) {
        tight_loop_contents();
    }
}

// ---------------------------------------------------------------------------

void device_link_init(const dl_device_info_t *device_info) {
    info = *device_info;
    num_handlers = 0;
    dl_deframer_init(&deframer);
    next_heartbeat_us = time_us_64() + DL_HEARTBEAT_INTERVAL_US;

    device_link_register(DL_MSG_GET_INFO, handle_get_info);
    device_link_register(DL_MSG_GET_STATUS, handle_get_status);
    device_link_register(DL_MSG_PING, handle_ping);
    device_link_register(DL_MSG_RESET_STATS, handle_reset_stats);
    device_link_register(DL_MSG_ENTER_BOOTLOADER, handle_enter_bootloader);
    device_link_register(DL_MSG_REBOOT, handle_reboot);
}

bool device_link_register(uint8_t type, dl_request_handler_t handler) {
    if (num_handlers >= DL_MAX_HANDLERS) return false;
    for (int i = 0; i < num_handlers; i++) {
        if (handlers[i].type == type) return false;
    }
    handlers[num_handlers++] = (dl_handler_entry_t){ .type = type, .handler = handler };
    return true;
}

void device_link_set_status_filler(dl_status_filler_t filler) {
    status_filler = filler;
}

void device_link_set_reset_stats_hook(void (*hook)(void)) {
    reset_stats_hook = hook;
}

static void dispatch(const dl_message_t *msg) {
    // Responses and events only ever flow device -> host; anything else
    // with those flags set is noise.
    if (msg->hdr.flags & (DL_HEADER_FLAGS_RESPONSE | DL_HEADER_FLAGS_ERROR)) {
        return;
    }
    for (int i = 0; i < num_handlers; i++) {
        if (handlers[i].type == msg->hdr.type) {
            handlers[i].handler(msg);
            return;
        }
    }
    device_link_respond_error(msg, DL_ERROR_UNKNOWN_TYPE);
}

void device_link_task(void) {
    uint8_t buf[256];
    size_t n = cdc_link_read(buf, sizeof(buf));
    for (size_t i = 0; i < n; i++) {
        if (dl_deframer_push(&deframer, buf[i], &rx_msg)) {
            dispatch(&rx_msg);
        }
    }

    uint64_t now = time_us_64();

    if (now >= next_heartbeat_us) {
        next_heartbeat_us = now + DL_HEARTBEAT_INTERVAL_US;
        if (cdc_link_connected()) {
            dl_device_status_t st;
            fill_status(&st);
            uint8_t out[DL_DEVICE_STATUS_MAX_SIZE];
            int len = dl_device_status_encode(&st, out, sizeof(out));
            device_link_send_event(DL_MSG_HEARTBEAT, out, (size_t)len);
        }
    }

    if (bootloader_at_us != 0 && now >= bootloader_at_us) {
        reset_usb_boot(0, 0); // never returns
    }
    if (reboot_at_us != 0 && now >= reboot_at_us) {
        reboot_at_us = 0;
        if (reboot_allowed == NULL || reboot_allowed()) {   // still allowed (e.g. not armed meanwhile)
            device_link_reboot_now();
        }
    }
}
