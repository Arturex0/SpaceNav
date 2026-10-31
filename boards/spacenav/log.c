#include "log.h"
#include "crc32.h"
#include "flash_driver.h"
#include "cdc_device.h"
#include "health.h"
#include "pico/time.h"

// Thresholds for log_update_space_faults(). FULL is a small safety margin,
// not literally zero, so arming is refused before space is *actually*
// exhausted, not right as it runs out. LOW is an early, non-blocking
// heads-up - 10% of total capacity.
#define LOG_SPACE_FULL_THRESHOLD_PAGES 64
#define LOG_SPACE_LOW_THRESHOLD_PAGES  (W25N_PAGE_COUNT / 10)


// 


// page 1 will have header info 
typedef struct {
    log_metadata_t meta;
    log_session_t *current_session;
    uint8_t page_buf[W25N_PAGE_SIZE];
    uint32_t buf_offset;     // how much of the buffer is filled
    uint32_t current_page;     // next NAND page index to write
    uint32_t current_page_index; // index within the current session
    uint64_t session_start_time_us; // time_us_64() when the current session started
    uint32_t pages_since_metadata_write; // batches metadata flash writes

} log_state_t;

static log_state_t g_log;

// True once log_init() has fully finished - see the comment on
// log_is_ready() in log.h for what this is for and why it's distinct
// from log_is_active().
static bool log_ready = false;

bool log_is_ready(void) {
    return log_ready;
}

// Metadata lives in one page, but NAND erases a whole block at a time - so
// writing metadata after every single data page erases that entire block
// once per data page, wearing it far faster than any data block (which
// absorbs a full block's worth of real data per erase it experiences).
// Batching to once every N pages divides that wear by N. A crash between
// updates leaves metadata stale relative to what's actually on NAND; that
// gap is reconciled at boot by log_recover_session() below.
#define LOG_METADATA_UPDATE_INTERVAL 16


session_range_t session_map[LOG_MAX_SESSIONS];


const log_metadata_t *log_get_metadata(void) {
    return &g_log.meta;
}


const session_range_t *log_get_session_map(void){
    return session_map;
}

uint32_t log_get_session_count(void){
    return g_log.meta.total_sessions;
}



void init_session_map(){
    uint32_t session_map_count = 0;
    for(uint32_t i = 0; i < g_log.meta.total_sessions; i++){
        log_session_t *session = &g_log.meta.sessions[i];
        if(session->valid == 0x01 || session->valid == 0x00){
            session_map[session_map_count].start_cluster = session->start_page;
            session_map[session_map_count].end_cluster   = session->end_page;
            session_map_count++;
        }
    }

}

// After a power loss, metadata may lag behind what's actually on NAND
// (see LOG_METADATA_UPDATE_INTERVAL above). If the last session was left
// open (valid == 0x01, i.e. it never went through log_flush()'s clean
// shutdown path), crawl forward from its last *recorded* page, validating
// each candidate page's own OOB header and CRC - both already written by
// log_write_page() for every page regardless of when metadata catches up -
// and extend the session to include any that check out. Only the one
// session left open needs this: every earlier session was already
// finalized by log_flush() when it closed.
static void log_recover_session(log_session_t *session) {

    cdc_printf("Recovering session %lu\n", (unsigned long)session->session_id);

    uint32_t page = session->end_page + 1;
    uint32_t recovered_end_page = session->end_page;
    uint32_t recovered_bytes = 0;
    // static: lives in .bss, not the 2KB stack - safe because this function
    // is never reentrant (runs synchronously on core0, once, at boot).
    static uint8_t buf[W25N_PAGE_OOB_SIZE];

    cdc_printf("Recovering session %lu from page %lu\n", (unsigned long)session->session_id, (unsigned long)page);

    while (true) {
        if (flash_read(page, 0, buf, sizeof(buf)) != 0) {
            break; // flash read failed (e.g. timed out) - stop scanning here
        }


        cdc_printf("Read page %lu: ", (unsigned long)page);
        print_hex_data(buf, sizeof(buf));

        

        log_oob_t oob;
        memcpy(&oob, buf + W25N_PAGE_SIZE, sizeof(oob));

        // Pages are written sequentially, one index per page, so the index
        // a genuine page of this session would carry is fully determined
        // by its address - no separate counter needs to have survived
        // the crash for this check to work.
        uint32_t expected_index = page - session->start_page;

        cdc_printf("Checking page %lu (expected index: %lu)\n", (unsigned long)page, (unsigned long)expected_index);
        cdc_printf("OOB data: magic=0x%08x, session_id=%lu, page_index=%lu, data_length=%lu\n",
            (unsigned int)oob.magic,
            (unsigned long)oob.session_id,
            (unsigned long)oob.page_index,
            (unsigned long)oob.data_length);

        if (oob.magic != OOB_MAGIC) break;

        cdc_printf("OOB magic is valid.\n");

        if (oob.session_id != session->session_id) break;

        cdc_printf("Session ID is valid.\n");

        if (oob.page_index != expected_index) break;

        cdc_printf("Page index is valid.\n");

        if (oob.data_length == 0 || oob.data_length > W25N_PAGE_SIZE) break;

        cdc_printf("Data length is valid.\n");


        uint32_t crc = crc32_slicing8(0xFFFFFFFF, buf, oob.data_length);

        cdc_printf("Calculated CRC: 0x%08x\n", (unsigned int)crc);
        cdc_printf("Expected CRC: 0x%08x\n", (unsigned int)oob.crc32);

        if (crc != oob.crc32) break; // corrupted or partially-written page - stop here

        cdc_printf("CRC is valid.\n");

        // TODO: fails the CRC veridication 

        cdc_printf("Page %lu is valid.\n", (unsigned long)page);

        recovered_end_page = page;
        recovered_bytes += oob.data_length;
        page++;
    }

    if (recovered_end_page != session->end_page) {
        cdc_printf("Recovered %lu bytes across pages %lu..%lu (metadata was stale)\n",
            (unsigned long)recovered_bytes,
            (unsigned long)(session->end_page + 1),
            (unsigned long)recovered_end_page);

        session->end_page = recovered_end_page;
        session->size_bytes += recovered_bytes;
        g_log.meta.next_free_page = recovered_end_page + 1;
    }else{
        cdc_printf("No additional data recovered.\n");
    }

    // Known-good either way now - close it out like any normally-ended
    // session, so a future boot never re-scans it.
    session->valid = 0x00;

    log_write_metadata(&g_log.meta);
}


void log_init(){

    if (log_read_metadata(&g_log.meta) != 0) {
        cdc_printf("Metadata not found or corrupted. Creating new metadata.\n");

        // TODO: add verification for metadata overwrite by btn1 presss

        log_init_metadata(&g_log.meta);
        log_write_metadata(&g_log.meta);
    } else {      
        cdc_printf("Metadata valid. Found %u previous sections.\n", g_log.meta.total_sessions);

        if (g_log.meta.total_sessions > 0) {
            log_session_t *last = &g_log.meta.sessions[g_log.meta.total_sessions - 1];
            cdc_printf("Last session: %lu, start page: %lu, end page: %lu\n", (unsigned long)last->session_id, (unsigned long)last->start_page, (unsigned long)last->end_page);
            if (last->valid == 0x01) {

                cdc_printf("Found active session. Attempting recovery.\n");

                log_recover_session(last);
            }
        }
    }

    init_session_map();

    log_ready = true;

}


void log_init_metadata(log_metadata_t *meta) {
    memset(meta, 0xFF, sizeof(*meta));   // default erased NAND pattern
    meta->magic = LOG_MAGIC;
    meta->version = 0;
    meta->total_sessions = 0;
    meta->next_free_page = 64; 
    meta->crc = crc32_slicing8(0xFFFFFFFF, (uint8_t*)meta, LOG_METADATA_CRC_LEN);
}


int log_read_metadata(log_metadata_t *meta){

    // static: lives in .bss, not the 2KB stack - safe because this function
    // is never reentrant (runs synchronously on core0, never concurrently).
    static uint8_t buf[W25N_PAGE_SIZE];

    // TODO: handle read errors / fail 

    flash_read(0, 0, buf, sizeof(buf));
    print_hex_data(buf, 2048);

    memcpy(meta, buf, sizeof(log_metadata_t));

    // Verify magic and CRC

    // Print the magic 
    cdc_printf("Metadata Magic: 0x%08X\n", meta->magic);

    if (meta->magic != LOG_MAGIC)
        return -2; // Invalid magic number

    cdc_printf("Passed magic check\n");

    uint32_t crc = crc32_slicing8(0xFFFFFFFF, (uint8_t*)meta, LOG_METADATA_CRC_LEN);

    cdc_printf("Computed CRC: 0x%08X, Stored CRC: 0x%08X\n", crc, meta->crc);

    if (crc != meta->crc)
        return -3; // CRC mismatch

    cdc_printf("next free page: %u\n", meta->next_free_page);

    return 0; // Success

}

int log_write_metadata(log_metadata_t *meta) {

    meta->version++;

    uint32_t crc = crc32_slicing8(0xFFFFFFFF, (uint8_t*)meta, LOG_METADATA_CRC_LEN);

    meta->crc = crc;

    // static: lives in .bss, not the 2KB stack - safe because this function
    // is never reentrant (runs synchronously on core0, never concurrently).
    static uint8_t buf[W25N_PAGE_SIZE];
    memset(buf, 0xFF, sizeof(buf));
    memcpy(buf, meta, sizeof(*meta));

    // erase metadata block (if necessary)
    flash_erase(0);

    // write page 0
    return flash_write(0, 0, buf, sizeof(buf));
}



void log_start_new_session(){
    
    // Create a new log session entry in the metadata
    if (g_log.meta.total_sessions < LOG_MAX_SESSIONS) {
        log_session_t *new_session = &g_log.meta.sessions[g_log.meta.total_sessions];
        new_session->session_id = g_log.meta.total_sessions;
        new_session->start_page = g_log.meta.next_free_page;
        new_session->end_page = g_log.meta.next_free_page; // Will be updated as data is logged
        new_session->size_bytes = 0;
        new_session->valid = 0x01; // Mark as active
        new_session->utc_start = LOG_UTC_UNSET;
        new_session->duration_s = LOG_DURATION_UNSET;

        g_log.meta.total_sessions++;

        // update metadata next free page
        g_log.meta.next_free_page += 1;

        // Set this as the active session
        g_log.current_session = new_session;

        g_log.buf_offset = 0;
        g_log.current_page = new_session->start_page;
        g_log.current_page_index = 0;
        g_log.session_start_time_us = time_us_64();
        g_log.pages_since_metadata_write = 0;


        log_write_metadata(&g_log.meta);
    } else {
        printf("Maximum number of log sessions reached!\n");
    }
}


bool log_is_active(void) {
    return g_log.current_session != NULL;
}


// init  

// read header from fs, if doesnt exist make one
// check for data beyond last saved point 
// update the header
// create new header entry for new section 


// read metadata from page 0 and valudate it


// Stamp how long the current session has been running. Called right before
// every metadata write during a session, so an unclean shutdown still leaves
// a duration that is at most one LOG_METADATA_UPDATE_INTERVAL behind.
static void log_update_session_duration(void) {
    if (g_log.current_session == NULL) return;
    uint64_t elapsed_us = time_us_64() - g_log.session_start_time_us;
    g_log.current_session->duration_s = (uint32_t)(elapsed_us / 1000000ULL);
}


int log_append(const uint8_t *data, size_t len){

    if (g_log.current_session == NULL) {
        return -1; // no active session - nothing to log yet
    }

    // cdc_printf("Appending %zu bytes to log\n", len);


    // Store data in RAM buffer until a full page is ready. 

    size_t remaining = len;

    while (remaining > 0) {
        size_t space = W25N_PAGE_SIZE - g_log.buf_offset;
        size_t chunk = remaining < space ? remaining : space;

        memcpy(&g_log.page_buf[g_log.buf_offset], data, chunk);
        g_log.buf_offset += chunk;
        data += chunk;
        remaining -= chunk;

        // if buffer full → flush to NAND
        if (g_log.buf_offset == W25N_PAGE_SIZE){

            cdc_printf("Flushing full page %lu to NAND\n", (unsigned long)g_log.current_page);

            if(log_write_page(g_log.current_session->session_id, g_log.current_page, g_log.current_page_index, g_log.page_buf, W25N_PAGE_SIZE) != 0){
                printf("ERROR: failed to write log page %lu\n",
                       (unsigned long)g_log.current_page);
                return -1;
            }      

            // update session info
            g_log.current_session->end_page = g_log.current_page;
            g_log.current_session->size_bytes += W25N_PAGE_SIZE;

            // update metadata next free page
            g_log.meta.next_free_page = g_log.current_page + 1;

            // reset buffer
            g_log.buf_offset = 0;
            g_log.current_page++;
            g_log.current_page_index++;

            // Batch metadata writes rather than persisting after every
            // page - see LOG_METADATA_UPDATE_INTERVAL. A crash before the
            // next scheduled write is reconciled at boot, not lost.
            g_log.pages_since_metadata_write++;
            if (g_log.pages_since_metadata_write >= LOG_METADATA_UPDATE_INTERVAL) {
                log_update_session_duration();
                log_write_metadata(&g_log.meta);
                g_log.pages_since_metadata_write = 0;
            }
        }

    }
    // failure options - latest page corrupted, lastest page not writed, so data incomplete

    return 0; // success

}



int log_flush(){

    if (g_log.current_session == NULL) {
        return -1; // no active session - nothing to flush
    }

    cdc_printf("Flushing log buffer to NAND\n");

    // Assumes end of logging session
    
    // flush any remaining data in buffer to NAND 

    if (g_log.buf_offset > 0){

        // Pad unused bytes with 0xFF
        memset(&g_log.page_buf[g_log.buf_offset], 0xFF, W25N_PAGE_SIZE - g_log.buf_offset);

        if(log_write_page(g_log.current_session->session_id, g_log.current_page, g_log.current_page_index, g_log.page_buf, g_log.buf_offset) != 0){
            cdc_printf("ERROR: failed to write log page %lu\n",
                   (unsigned long)g_log.current_page);
            return -1;
        }      

        // update session info
        g_log.current_session->end_page = g_log.current_page;
        g_log.current_session->size_bytes += g_log.buf_offset;

        // update metadata next free page
        g_log.meta.next_free_page = g_log.current_page + 1;

        // reset buffer
        g_log.buf_offset = 0;
        g_log.current_page++;
        g_log.current_page_index = 0;
    }

    // Close the session even when the buffer was empty (stop right after a
    // full page) - otherwise it stays marked active and goes through
    // recovery on the next boot.
    g_log.current_session->valid = 0x00; // mark session as closed
    log_update_session_duration();

    // Clean shutdown - always persist immediately, regardless of the
    // batching counter, so a deliberate stop never needs recovery.
    log_write_metadata(&g_log.meta);
    g_log.pages_since_metadata_write = 0;

    return 0; // success
}


void log_tag_session_utc(uint32_t gps_unix_time, uint64_t gps_reading_time_us) {

    if (g_log.current_session == NULL) return;
    if (g_log.current_session->utc_start != LOG_UTC_UNSET) return; // already tagged
    if (gps_unix_time == LOG_UTC_UNSET) return;

    // Back-calculate what UTC time it was when this session actually
    // started, rather than tagging it with whenever this particular fix
    // arrived - GPS usually doesn't have a lock yet at the moment logging
    // begins, so "now" and "session start" are not the same instant.
    uint64_t elapsed_us = gps_reading_time_us - g_log.session_start_time_us;
    uint32_t elapsed_s = (uint32_t)(elapsed_us / 1000000ULL);

    g_log.current_session->utc_start = gps_unix_time - elapsed_s;

    log_update_session_duration();
    log_write_metadata(&g_log.meta);
}


int log_write_page(uint16_t session_id, uint32_t current_page, uint32_t current_page_index, const uint8_t *data, size_t data_len) {

    // Crete the OOB and stick to the back of page data. 

    if(data_len > W25N_PAGE_SIZE){
        printf("ERROR: data_len exceeds page size\n");
        return -1;
    }

    log_oob_t oob;

    oob.magic       = OOB_MAGIC;
    oob.session_id  = session_id;
    oob.page_index  = current_page_index;
    oob.crc32       = crc32_slicing8(0xFFFFFFFF, data, data_len);
    oob.data_length = (uint16_t)data_len;

    // static: lives in .bss, not the 2KB stack - safe because this function
    // is never reentrant (runs synchronously on core0, never concurrently).
    // This one matters most: it runs on every single page flush during
    // normal active logging, not just at boot.
    static uint8_t buffer[W25N_PAGE_OOB_SIZE];

    memset(buffer, 0xFF, sizeof(buffer)); // Fill with erased pattern

    memcpy(buffer, data, data_len); // Copy main data
    memcpy(buffer + W25N_PAGE_SIZE, &oob, sizeof(oob)); //Copy OOB data


    // hex print the buffer and the calculated CRC:

    // cdc_printf("Writing buffer for page %lu: ", (unsigned long)current_page);
    // print_hex_data(buffer, sizeof(buffer));

    // cdc_printf("CRC: 0x%08X\n\n\n", oob.crc32);

    if(flash_write(current_page, 0, buffer, sizeof(buffer)) != 0){
        printf("ERROR: failed to write NAND page %lu\n",
               (unsigned long)current_page);
        return -1;
    }

    return 0;
}





void log_update_space_faults(void) {
    const log_metadata_t *meta = log_get_metadata();
    uint32_t free_pages = W25N_PAGE_COUNT - meta->next_free_page;

    if (free_pages < LOG_SPACE_FULL_THRESHOLD_PAGES) {
        health_report_fault(FAULT_LOG_SPACE_FULL);
    } else {
        health_clear_fault(FAULT_LOG_SPACE_FULL);
    }

    if (free_pages < LOG_SPACE_LOW_THRESHOLD_PAGES) {
        health_report_fault(FAULT_LOG_SPACE_LOW);
    } else {
        health_clear_fault(FAULT_LOG_SPACE_LOW);
    }
}
