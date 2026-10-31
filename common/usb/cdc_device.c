#include "cdc_device.h"
#include "usb_command.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "pico/util/queue.h"
#include "tusb.h"

// Sized for a typical status/debug line; longer messages are truncated
// rather than rejected outright.
#define CDC_MSG_MAX_LEN 256
// 16, not 8 - config-mode debug forwarding (e.g. GNSS raw NMEA) now
// shares this queue with ordinary cdc_printf traffic, so a burst of
// several sentences landing in the same tick as a status line needs
// more headroom than plain status output alone ever did.
#define CDC_QUEUE_DEPTH 16

typedef struct {
    uint16_t len;
    char data[CDC_MSG_MAX_LEN];
} cdc_msg_t;

static queue_t cdc_tx_queue;

void cdc_io_init(void) {
    queue_init(&cdc_tx_queue, sizeof(cdc_msg_t), CDC_QUEUE_DEPTH);
}

void cdc_write_raw(const char *data, size_t len) {
    if (len > CDC_MSG_MAX_LEN) {
        len = CDC_MSG_MAX_LEN;
    }

    cdc_msg_t msg;
    msg.len = (uint16_t)len;
    memcpy(msg.data, data, len);

    queue_try_add(&cdc_tx_queue, &msg);
}

void cdc_printf(const char *fmt, ...) {
    char fmt_buf[CDC_MSG_MAX_LEN];

    va_list args;
    va_start(args, fmt);
    int len = vsnprintf(fmt_buf, sizeof(fmt_buf), fmt, args);
    va_end(args);

    if (len <= 0) return;
    if (len >= (int)sizeof(fmt_buf)) len = sizeof(fmt_buf) - 1; // vsnprintf truncated

    cdc_msg_t msg;
    int j = 0;

    for (int i = 0; i < len && j < CDC_MSG_MAX_LEN - 2; i++) {
        if (fmt_buf[i] == '\n') {
            msg.data[j++] = '\r';
            msg.data[j++] = '\n';
        } else {
            msg.data[j++] = fmt_buf[i];
        }
    }

    msg.len = (uint16_t)j;

    queue_try_add(&cdc_tx_queue, &msg);
}

void cdc_io_task(void) {
    cdc_msg_t msg;

    while (queue_try_remove(&cdc_tx_queue, &msg)) {
        if (!tud_cdc_connected()) {
            continue; // nobody listening; drop
        }

        // Only write if the whole message fits right now. A partial write
        // here would get truncated mid-message and glue onto whatever gets
        // written next, garbling the output. Dropping the odd debug line
        // is fine; this task shares core1 with tud_task(), so it must never
        // retry, loop, or block waiting for room.
        if (tud_cdc_write_available() < msg.len) {
            continue; // drop this one, whole and clean
        }

        tud_cdc_write(msg.data, msg.len);
        tud_cdc_write_flush();
    }
}

// TinyUSB calls this from within tud_task() on core1 whenever new RX
// bytes arrive. Only reconstructs the line and hands it off to
// usb_command_submit() - it must never itself run a command (e.g. a
// sensor reset, which can block for seconds) or it would stall the
// whole USB stack until that finished.
void tud_cdc_rx_cb(uint8_t itf) {
    (void) itf;

    static char line[USB_CMD_MAX_LEN];
    static uint16_t idx = 0;
    // An over-long line is dropped whole: without this, whatever came
    // after the overflow point would be assembled into a new "line" and
    // executed as if it were a command of its own.
    static bool discarding = false;

    uint8_t buf[64];
    uint32_t n = tud_cdc_read(buf, sizeof(buf));

    for (uint32_t i = 0; i < n; i++) {
        char c = (char)buf[i];

        if (c == '\n' || c == '\r') {
            if (idx > 0 && !discarding) {
                usb_command_submit(line, idx);
            }
            idx = 0;
            discarding = false;
        } else if (discarding) {
            continue;
        } else if (idx < USB_CMD_MAX_LEN - 1) {
            line[idx++] = c;
        } else {
            idx = 0;
            discarding = true;
        }
    }
}
