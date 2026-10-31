#include "usb_command.h"

#include "pico/util/queue.h"
#include <string.h>

#define USB_CMD_QUEUE_DEPTH 4

typedef struct {
    uint16_t len;
    char data[USB_CMD_MAX_LEN];
} usb_cmd_msg_t;

static queue_t usb_cmd_queue;

void usb_command_init(void) {
    queue_init(&usb_cmd_queue, sizeof(usb_cmd_msg_t), USB_CMD_QUEUE_DEPTH);
}

void usb_command_submit(const char *line, uint16_t len) {
    if (len > USB_CMD_MAX_LEN - 1) {
        len = USB_CMD_MAX_LEN - 1;
    }

    usb_cmd_msg_t msg;
    msg.len = len;
    memcpy(msg.data, line, len);
    msg.data[len] = 0;

    // Non-blocking, drop if full - same overflow policy as cdc_tx_queue.
    // A dropped command just means the operator types it again; nothing
    // here is a fire-and-forget telemetry stream that can't be repeated.
    queue_try_add(&usb_cmd_queue, &msg);
}

const char *usb_command_match(const char *line, const char *keyword) {
    while (*line == ' ') line++;

    size_t n = strlen(keyword);
    if (strncmp(line, keyword, n) != 0) {
        return NULL;
    }
    if (line[n] != '\0' && line[n] != ' ') {
        return NULL; // keyword is only a prefix of a longer word
    }
    return line + n;
}

void usb_command_task(void) {
    usb_cmd_msg_t msg;
    while (queue_try_remove(&usb_cmd_queue, &msg)) {
        usb_command_handle_line(msg.data);
    }
}
