#include "cdc_device.h"
#include "usb_command.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "pico/util/queue.h"
#include "tusb.h"

// Two CDC interfaces (docs/protocols.md 2.1):
//   CDC_ITF_CONSOLE (0) - text: cdc_printf output and typed commands.
//   CDC_ITF_LINK    (1) - binary device link, raw bytes both ways.
// Every tud_cdc_* call happens on core1; core0 only touches the queues.

// Sized for a typical status/debug line; longer messages are truncated
// rather than rejected outright.
#define CDC_MSG_MAX_LEN 256
// 16, not 8 - config-mode debug forwarding (e.g. GNSS raw NMEA) now
// shares this queue with ordinary cdc_printf traffic, so a burst of
// several sentences landing in the same tick as a status line needs
// more headroom than plain status output alone ever did.
#define CDC_QUEUE_DEPTH 16

#define CDC_LINK_TX_DEPTH 8
#define CDC_LINK_RX_CHUNK 64
#define CDC_LINK_RX_DEPTH 16

typedef struct {
    uint16_t len;
    char data[CDC_MSG_MAX_LEN];
} cdc_msg_t;

typedef struct {
    uint16_t len;
    uint8_t data[CDC_LINK_MAX_MESSAGE];
} cdc_link_msg_t;

typedef struct {
    uint8_t len;
    uint8_t data[CDC_LINK_RX_CHUNK];
} cdc_link_chunk_t;

static queue_t cdc_tx_queue;
static queue_t link_tx_queue;
static queue_t link_rx_queue;

static volatile bool link_connected = false;
static volatile uint32_t link_rx_dropped = 0;

void cdc_io_init(void) {
    queue_init(&cdc_tx_queue, sizeof(cdc_msg_t), CDC_QUEUE_DEPTH);
    queue_init(&link_tx_queue, sizeof(cdc_link_msg_t), CDC_LINK_TX_DEPTH);
    queue_init(&link_rx_queue, sizeof(cdc_link_chunk_t), CDC_LINK_RX_DEPTH);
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

bool cdc_link_write(const uint8_t *data, size_t len) {
    if (len == 0 || len > CDC_LINK_MAX_MESSAGE || !link_connected) {
        return false;
    }

    // Static: ~520 B is too much for core0's stack. Only core0 calls this.
    static cdc_link_msg_t msg;
    msg.len = (uint16_t)len;
    memcpy(msg.data, data, len);
    return queue_try_add(&link_tx_queue, &msg);
}

size_t cdc_link_read(uint8_t *buf, size_t cap) {
    size_t total = 0;
    cdc_link_chunk_t chunk;

    // Only take whole chunks that fit, so nothing is ever split or lost here.
    while (cap - total >= CDC_LINK_RX_CHUNK && queue_try_remove(&link_rx_queue, &chunk)) {
        memcpy(buf + total, chunk.data, chunk.len);
        total += chunk.len;
    }
    return total;
}

bool cdc_link_connected(void) {
    return link_connected;
}

uint32_t cdc_link_rx_dropped(void) {
    return link_rx_dropped;
}

static void console_tx(void) {
    cdc_msg_t msg;

    while (queue_try_remove(&cdc_tx_queue, &msg)) {
        if (!tud_cdc_n_connected(CDC_ITF_CONSOLE)) {
            continue; // nobody listening; drop
        }

        // Only write if the whole message fits right now. A partial write
        // here would get truncated mid-message and glue onto whatever gets
        // written next, garbling the output. Dropping the odd debug line
        // is fine; this task shares core1 with tud_task(), so it must never
        // retry, loop, or block waiting for room.
        if (tud_cdc_n_write_available(CDC_ITF_CONSOLE) < msg.len) {
            continue; // drop this one, whole and clean
        }

        tud_cdc_n_write(CDC_ITF_CONSOLE, msg.data, msg.len);
        tud_cdc_n_write_flush(CDC_ITF_CONSOLE);
    }
}

// The link is a byte stream with its own framing, so - unlike the console
// - a message may go out in pieces across several calls: whatever fits now
// is written, the rest next time. Messages are never dropped half-sent
// while the host is connected.
static void link_tx(void) {
    static cdc_link_msg_t current;
    static uint16_t offset = 0;
    static bool active = false;

    if (!link_connected) {
        // Nobody listening: discard what's queued, including a message cut
        // off by the disconnect. The host resynchronises on the next 0x00.
        active = false;
        while (queue_try_remove(&link_tx_queue, &current)) {}
        return;
    }

    bool wrote = false;
    while (true) {
        if (!active) {
            if (!queue_try_remove(&link_tx_queue, &current)) break;
            offset = 0;
            active = true;
        }

        uint32_t room = tud_cdc_n_write_available(CDC_ITF_LINK);
        if (room == 0) break;

        uint32_t n = current.len - offset;
        if (n > room) n = room;
        n = tud_cdc_n_write(CDC_ITF_LINK, current.data + offset, n);
        if (n == 0) break;

        wrote = true;
        offset = (uint16_t)(offset + n);
        if (offset >= current.len) {
            active = false;
        }
    }

    if (wrote) {
        tud_cdc_n_write_flush(CDC_ITF_LINK);
    }
}

void cdc_io_task(void) {
    link_connected = tud_cdc_n_connected(CDC_ITF_LINK);
    console_tx();
    link_tx();
}

// Console line assembly. TinyUSB calls tud_cdc_rx_cb from within
// tud_task() on core1 whenever new RX bytes arrive. Only reconstructs the
// line and hands it off to usb_command_submit() - it must never itself
// run a command (e.g. a sensor reset, which can block for seconds) or it
// would stall the whole USB stack until that finished.
static void console_rx(void) {
    static char line[USB_CMD_MAX_LEN];
    static uint16_t idx = 0;
    // An over-long line is dropped whole: without this, whatever came
    // after the overflow point would be assembled into a new "line" and
    // executed as if it were a command of its own.
    static bool discarding = false;

    uint8_t buf[64];
    uint32_t n = tud_cdc_n_read(CDC_ITF_CONSOLE, buf, sizeof(buf));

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

// Link bytes go to core0 untouched, in chunks; device_link.c reassembles
// frames there. If core0 falls behind, chunks are dropped and counted -
// the framing CRC rejects whatever frame that cut into.
static void link_rx(void) {
    cdc_link_chunk_t chunk;
    while (tud_cdc_n_available(CDC_ITF_LINK)) {
        chunk.len = (uint8_t)tud_cdc_n_read(CDC_ITF_LINK, chunk.data, sizeof(chunk.data));
        if (chunk.len == 0) break;
        if (!queue_try_add(&link_rx_queue, &chunk)) {
            link_rx_dropped++;
        }
    }
}

void tud_cdc_rx_cb(uint8_t itf) {
    if (itf == CDC_ITF_CONSOLE) {
        console_rx();
    } else if (itf == CDC_ITF_LINK) {
        link_rx();
    }
}
