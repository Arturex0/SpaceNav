#ifndef LOG_H
#define LOG_H


#include <stdint.h>
#include <stdio.h>



#define OOB_MAGIC            0xB7B7
#define LOG_MAGIC            0xA7A7A7A7
#define LOG_MAX_SESSIONS     63
#define LOG_METADATA_CRC_LEN 2044

typedef struct __attribute__((packed)) {
    uint16_t session_id;     // 0x00: unique session number
    uint32_t start_page;     // 0x02
    uint32_t end_page;       // 0x06
    uint32_t size_bytes;     // 0x0A
    uint8_t  valid;          // 0x0E: 0xFF=unused, 0x01=active, 0x00=closed
    uint8_t  padding[17];    // 0x0F: padding for alignment/future fields
} log_session_t; // total: 32 bytes


// --- Full metadata page (2048 bytes assumed) ---
typedef struct __attribute__((packed)) {
    uint32_t magic;              // 0x00
    uint32_t version;            // 0x04
    uint32_t total_sessions;     // 0x08
    uint32_t next_free_page;     // 0x0C
    uint8_t  reserved[12];       // 0x10–0x1B
    log_session_t sessions[LOG_MAX_SESSIONS]; // starting at 0x1C
    uint32_t crc;                // 0x7FC
} log_metadata_t;

typedef struct __attribute__((packed)) {
    uint16_t magic;        // 0x00
    uint16_t session_id;   // 0x02
    uint32_t page_index;   // 0x04
    uint32_t crc32;        // 0x08
    uint16_t data_length;  // 0x0C
} log_oob_t;

typedef struct {
    uint32_t start_cluster;
    uint32_t end_cluster;
} session_range_t;


void log_init();

const log_metadata_t *log_get_metadata(void); 

const session_range_t *log_get_session_map(void);
uint32_t log_get_session_count(void);

void log_init_metadata(log_metadata_t *meta);
int log_read_metadata(log_metadata_t *meta);
int log_write_metadata(log_metadata_t *meta);


void log_start_new_session();

int log_append(const uint8_t *data, size_t len);

int log_flush();

int log_write_page(uint16_t session_id, uint32_t current_page, uint32_t current_page_index, const uint8_t *data, size_t data_len);


#endif