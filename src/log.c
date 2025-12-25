#include "log.h"
#include "crc32.h"
#include "flash_driver.h"
#include "main.h"


// 


// page 1 will have header info 
typedef struct {
    log_metadata_t meta;
    log_session_t *current_session;
    uint8_t page_buf[W25N_PAGE_SIZE];
    uint32_t buf_offset;     // how much of the buffer is filled
    uint32_t current_page;     // next NAND page index to write
    uint32_t current_page_index; // index within the current session

} log_state_t;

static log_state_t g_log;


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

void log_init(){

    if (log_read_metadata(&g_log.meta) != 0) {
        cdc_printf("Metadata not found or corrupted. Creating new metadata.\n");

        // TODO: add verification for metadata overwrite by btn1 presss

        log_init_metadata(&g_log.meta);
        log_write_metadata(&g_log.meta);
    } else {
        cdc_printf("Metadata valid. Found %u previous sections.\n", g_log.meta.total_sessions);

        // TODO: Verify and recover incomplete sessions
    }

    init_session_map();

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

    uint8_t buf[W25N_PAGE_SIZE];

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

    uint8_t buf[W25N_PAGE_SIZE];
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

        g_log.meta.total_sessions++;

        // Set this as the active session
        g_log.current_session = new_session;

        g_log.buf_offset = 0;
        g_log.current_page = new_session->start_page;
        g_log.current_page_index = 0;


        log_write_metadata(&g_log.meta);
    } else {
        printf("Maximum number of log sessions reached!\n");
    }
}


// init  

// read header from fs, if doesnt exist make one
// check for data beyond last saved point 
// update the header
// create new header entry for new section 


// read metadata from page 0 and valudate it


int log_append(const uint8_t *data, size_t len){

    cdc_printf("Appending %zu bytes to log\n", len);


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

            // update metadata on NAND
            log_write_metadata(&g_log.meta);
        }

    }
    // failure options - latest page corrupted, lastest page not writed, so data incomplete 

    return 0; // success

}



int log_flush(){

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
        g_log.current_session->valid = 0x00; // mark session as closed

        // update metadata next free page
        g_log.meta.next_free_page = g_log.current_page + 1;

        // reset buffer
        g_log.buf_offset = 0;
        g_log.current_page++;
        g_log.current_page_index = 0;

        // update metadata on NAND
        log_write_metadata(&g_log.meta);
    }

    return 0; // success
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



    uint8_t buffer[W25N_PAGE_OOB_SIZE];

    memset(buffer, 0xFF, sizeof(buffer)); // Fill with erased pattern

    memcpy(buffer, data, data_len); // Copy main data
    memcpy(buffer + W25N_PAGE_SIZE, &oob, sizeof(oob)); //Copy OOB data

    if(flash_write(current_page, 0, buffer, sizeof(buffer)) != 0){
        printf("ERROR: failed to write NAND page %lu\n",
               (unsigned long)current_page);
        return -1;
    }

}



