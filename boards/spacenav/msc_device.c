#include <stdint.h>
#include <stdbool.h>
#include "flash_driver.h"
#include "tusb.h"
#include "log.h"
#include "msc_device.h"
#include <stdint.h>
#include <stdio.h>
#include "cdc_device.h"

static volatile bool msc_enabled = false;

void msc_device_set_enabled(bool enabled) {
    msc_enabled = enabled;
}




#define DISK_BLOCK_NUM  256
#define DISK_BLOCK_SIZE 512


#define SECTOR_SIZE       512       // USB sector size
#define CLUSTER_SIZE      4         // sectors per cluster for simplicity


#define FIRST_FAT_SECTOR  1
#define FAT_SIZE          2048  // in sectors
#define ENTRIES_PER_FAT_SECTOR (SECTOR_SIZE / 4)
#define ENTRIES_PER_ROOT_DIR_SECTOR (SECTOR_SIZE / 32)

/* Exact 512-byte boot sector image with values at the same offsets as your function. */
static const uint8_t boot_sector[SECTOR_SIZE] = {
    /* Jump instruction (0x00..0x02) */
    [0x00] = 0xEB, [0x01] = 0x58, [0x02] = 0x90,

    /* OEM name "MSDOS5.0" (0x03..0x0A) */
    [0x03] = 'M', [0x04] = 'S', [0x05] = 'D', [0x06] = 'O',
    [0x07] = 'S', [0x08] = '5', [0x09] = '.', [0x0A] = '0',

    /* Bytes per sector (little-endian) at 0x0B..0x0C */
    [0x0B] = (uint8_t)(SECTOR_SIZE & 0xFF),    /* 0x00 for 512 */
    [0x0C] = (uint8_t)((SECTOR_SIZE >> 8) & 0xFF), /* 0x02 for 512 */

    /* Sectors per cluster (0x0D) */
    [0x0D] = (uint8_t)CLUSTER_SIZE, /* 4 */

    /* Reserved sectors (0x0E..0x0F) */
    [0x0E] = 0x01, [0x0F] = 0x00,

    /* Number of FATs (0x10) */
    [0x10] = 0x01,

    /* Max root dir entries (FAT32 uses 0) (0x11..0x12) */
    [0x11] = 0x00, [0x12] = 0x00,

    /* Total sectors (16-bit) (0x13..0x14) = 0 */
    [0x13] = 0x00, [0x14] = 0x00,

    /* Media descriptor (0x15) */
    [0x15] = 0xF8,

    /* FAT16 size (0x16..0x17) unused = 0 */
    [0x16] = 0x00, [0x17] = 0x00,

    /* (0x18..0x1F) keep zeros (heads/sectors/hidden etc) */

    /* Total sectors 32-bit at 0x20..0x23
       as in your comment: 1,050,373 = 0x00100705 -> little-endian bytes: 0x05,0x07,0x10,0x00 */
    [0x20] = 0x05, [0x21] = 0x07, [0x22] = 0x10, [0x23] = 0x00,

    /* FATS size 32-bit at 0x24..0x27 = 2048 sectors = 0x00000800 -> bytes 0x00,0x08,0x00,0x00 */
    [0x24] = 0x00, [0x25] = 0x08, [0x26] = 0x00, [0x27] = 0x00,

    /* (0x28..0x2B) ExtFlags/FSVer etc left 0 */

    /* Root cluster (FAT32) at 0x2C..0x2F = 2 */
    [0x2C] = 0x02, [0x2D] = 0x00, [0x2E] = 0x00, [0x2F] = 0x00,

    /* FS Info sector (0x30..0x31) (no FS info) */
    [0x30] = 0x00, [0x31] = 0x00,

    /* Backup boot sector (0x32..0x33) (no backup) */
    [0x32] = 0x00, [0x33] = 0x00,

    /* (0x34..0x3F) reserved zeros */

    /* Drive number at 0x40 */
    [0x40] = 0x80,    /* Hard disk */

    /* Reserved (0x41) left 0 */

    /* Boot signature at 0x42 */
    [0x42] = 0x29,

    /* Volume serial number at 0x43..0x46 */
    [0x43] = 0x12, [0x44] = 0x34, [0x45] = 0x56, [0x46] = 0x78,

    /* Volume label "ATRIA_SPACE" (11 bytes) at 0x47..0x51 */
    [0x47] = 'A', [0x48] = 'T', [0x49] = 'R', [0x4A] = 'I', [0x4B] = 'A',
    [0x4C] = '_', [0x4D] = 'S', [0x4E] = 'P', [0x4F] = 'A', [0x50] = 'C', [0x51] = 'E',

    /* File system type "FAT32   " (8 bytes) at 0x52..0x59 */
    [0x52] = 'F', [0x53] = 'A', [0x54] = 'T', [0x55] = '3',
    [0x56] = '2', [0x57] = ' ', [0x58] = ' ', [0x59] = ' ',

    /* All other bytes default to 0 (padding) */

    /* Boot sector signature at offsets 510..511 */
    [510] = 0x55, [511] = 0xAA
};

bool tud_msc_is_writable_cb(uint8_t lun)
{

    (void) lun;
    return false;
}



uint32_t get_fat_entry(uint32_t cluster){
    if (cluster == 0) return 0x0FFFFFF8;
    if (cluster == 1) return 0xFFFFFFFF;
    if (cluster == 2) return 0x0FFFFFFF; // root dir

    const session_range_t *session_map = log_get_session_map();

    // cdc_printf("Getting FAT entry for cluster: %lu\n", (unsigned long)cluster);

    // cdc_printf("Total sessions: %lu\n", (unsigned long)log_get_session_count());

    // Binary search (or linear if few sessions)
    for (uint32_t i = 0; i < log_get_session_count(); i++) {
        const session_range_t *r = &session_map[i];


        uint32_t start_cluster = r->start_cluster - 64 + 3;
        uint32_t end_cluster   = r->end_cluster   - 64 + 3;

        // cdc_printf("Session %u: start_cluster: %lu, end_cluster: %lu\n",
        //     i,
        //     (unsigned long)start_cluster,
        //     (unsigned long)end_cluster
        // );

        // cdc_printf("Checking cluster %lu against range %lu - %lu\n",
        //     (unsigned long)cluster,
        //     (unsigned long)start_cluster,
        //     (unsigned long)end_cluster
        // );



        if (cluster < start_cluster){
            break; // no need to continue (sorted)
        }
            
        if (cluster <= end_cluster) {
            if (cluster == end_cluster){
                // cdc_printf("End of cluster chain for cluster: %lu\n", (unsigned long)cluster);
                return 0x0FFFFFFF;
            }else{
                // cdc_printf("Next cluster for cluster %lu is %lu\n", (unsigned long)cluster, (unsigned long)(cluster + 1));
                return cluster + 1;
            }
        }
    }

    return 0; // free cluster
}


void generate_fat_sector(uint32_t lba, uint32_t offset, void* buffer, uint32_t bufsize){
  
  
    // todo: return error on lba out of fat bounds
  
    // fat sector index = lba - FIRST_FAT_SECTOR
    uint32_t fat_sector_index = lba - FIRST_FAT_SECTOR;

    uint32_t sector_entry_base = fat_sector_index * ENTRIES_PER_FAT_SECTOR;

    // Offset adjustment (for partial reads)
    uint32_t entry_offset = offset / 4;  // how many entries into this sector
    uint32_t fat_entry_base = sector_entry_base + entry_offset;

    uint32_t entry_count = bufsize / 4;
    
    
    // Generate FAT entries
    uint32_t* fat_entries = (uint32_t*)buffer;

    for (uint32_t i = 0; i < bufsize / 4; i++) {
        uint32_t cluster = fat_entry_base + i;

        fat_entries[i] = get_fat_entry(cluster);

        // cdc_printf("FAT entry for cluster %lu: 0x%08lX\n",
        //     (unsigned long)cluster,
        //     (unsigned long)fat_entries[i]
        // );

        // sleep_ms(10);  // 10ms pause
    }

}



typedef struct {
    char     name[8];           // 0x00 - File name (padded with spaces)
    char     ext[3];            // 0x08 - File extension (padded with spaces)
    uint8_t  attr;              // 0x0B - File attributes
    uint8_t  nt_reserved;       // 0x0C - Reserved for case info
    uint8_t  creation_time_tenths; // 0x0D - Tenths of seconds at file creation
    uint16_t creation_time;     // 0x0E - Time of file creation
    uint16_t creation_date;     // 0x10 - Date of file creation
    uint16_t last_access_date;  // 0x12 - Date of last access
    uint16_t cluster_high;      // 0x14 - High word of first cluster (FAT32)
    uint16_t last_write_time;   // 0x16 - Time of last write
    uint16_t last_write_date;   // 0x18 - Date of last write
    uint16_t cluster_low;       // 0x1A - Low word of first cluster
    uint32_t file_size;         // 0x1C - File size in bytes
} __attribute__((packed)) dir_entry_t;


#define FAT_DATE_DEFAULT 0x0021 // 1980-01-01, FAT epoch - used when the session has no UTC time

// FAT timestamps have no timezone - hosts show them as-is, as local time.
// Shift the UTC session times by this many minutes so the drive shows
// local time (e.g. 60 for CET, 120 for CEST, -300 for EST).
// Can be overridden from CMake: add_compile_definitions(MSC_TZ_OFFSET_MINUTES=120)
#ifndef MSC_TZ_OFFSET_MINUTES
#define MSC_TZ_OFFSET_MINUTES -420
#endif


// Convert UTC epoch seconds to FAT date/time fields.
// FAT date: bits 15-9 year since 1980, 8-5 month, 4-0 day
// FAT time: bits 15-11 hours, 10-5 minutes, 4-0 seconds/2
static bool unix_to_fat(uint32_t unix_time, uint16_t *fat_date, uint16_t *fat_time){
    if (unix_time == LOG_UTC_UNSET) return false;

    int64_t local_time = (int64_t)unix_time + (int64_t)MSC_TZ_OFFSET_MINUTES * 60;
    if (local_time < 0) return false;

    uint32_t days = (uint32_t)(local_time / 86400);
    uint32_t secs = (uint32_t)(local_time % 86400);

    // Civil-from-days (Howard Hinnant), shifted so the era starts on 0000-03-01
    uint32_t z   = days + 719468;
    uint32_t era = z / 146097;
    uint32_t doe = z - era * 146097;
    uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    uint32_t mp  = (5 * doy + 2) / 153;
    uint32_t day   = doy - (153 * mp + 2) / 5 + 1;
    uint32_t month = mp < 10 ? mp + 3 : mp - 9;
    uint32_t year  = yoe + era * 400 + (month <= 2);

    // FAT can only represent 1980..2107
    if (year < 1980 || year > 2107) return false;

    *fat_date = (uint16_t)(((year - 1980) << 9) | (month << 5) | day);
    *fat_time = (uint16_t)(((secs / 3600) << 11) | (((secs / 60) % 60) << 5) | ((secs % 60) / 2));
    return true;
}


dir_entry_t get_dir_entry(uint32_t entry_idx){

    dir_entry_t entry;
    memset(&entry, 0, sizeof(entry)); // <-- ALWAYS zero first

    // Volume label entry
    if(entry_idx == 0){
        memset(&entry, 0, sizeof(dir_entry_t));
        memcpy(entry.name, "ATRIA_SPACE", 11);
        entry.attr = 0x08; // Volume label attribute
        return entry;
    }

    


    // Generate entry base on metadata sessions
    const log_metadata_t *meta = log_get_metadata();
    uint32_t session_idx = entry_idx - 1;

    if (session_idx >= meta->total_sessions)
        return entry; // empty (unused entry)

    const log_session_t *session = &meta->sessions[session_idx];



    char file_name[9]; // 8 chars for name + null terminator
    snprintf(file_name, sizeof(file_name), "LOG%05u", session->session_id);


    // Copy name (8 chars, space padded)
    memset(entry.name, ' ', 8);
    strncpy(entry.name, file_name, 8);


    memcpy(entry.ext, "TXT", 3);

    // Created = session start, modified = start + duration (end of flight).
    // Both need the session's UTC start (set once GPS has a fix); sessions
    // without one fall back to the FAT epoch, and sessions without a
    // duration show the start time as modified too.
    uint16_t create_date = FAT_DATE_DEFAULT;
    uint16_t create_time = 0x0000;
    bool has_time = unix_to_fat(session->utc_start, &create_date, &create_time);

    uint16_t write_date = create_date;
    uint16_t write_time = create_time;
    if (has_time && session->duration_s != LOG_DURATION_UNSET) {
        unix_to_fat(session->utc_start + session->duration_s, &write_date, &write_time);
    }

    entry.attr = 0x20; // Archive attribute
    entry.nt_reserved = 0;
    entry.creation_time_tenths = has_time ? (uint8_t)((session->utc_start % 2) * 100) : 0; // odd second, FAT time only has 2s resolution
    entry.creation_time = create_time;
    entry.creation_date = create_date;
    entry.last_access_date = write_date;
    entry.last_write_time = write_time;
    entry.last_write_date = write_date;


    // -------------------------------
    // Cluster info
    // Assuming: 1 page = 1 cluster
    // -------------------------------
    uint32_t start_cluster = session->start_page - 64 + 3; // adjust for header
    // uint32_t start_cluster = session->start_page;
    entry.cluster_low = (uint16_t)(start_cluster & 0xFFFF);
    entry.cluster_high = (uint16_t)(start_cluster >> 16);


    entry.file_size = session->size_bytes;

    return entry;

}


void generate_root_directory_sector(uint32_t lba, uint32_t offset, void* buffer, uint32_t bufsize){
    // For simplicity, return empty root directory (all 0)
    // memset(buffer, 0, bufsize);

    uint32_t root_sector_index = lba - (FIRST_FAT_SECTOR + FAT_SIZE);

    uint32_t entry_offset = offset / 32; // each dir entry is 32 bytes

    uint32_t sector_base = root_sector_index * ENTRIES_PER_ROOT_DIR_SECTOR;

    uint32_t dir_entry_base = sector_base + entry_offset;

    dir_entry_t* dir_entries = (dir_entry_t*)buffer;

    for(uint32_t i = 0; i < bufsize / 32; i++){
        uint32_t entry_idx = dir_entry_base + i;

        dir_entries[i] = get_dir_entry(entry_idx);

    }
}



bool tud_msc_test_unit_ready_cb(uint8_t lun){
    // Only report ready once the log subsystem has actually finished
    // loading (flash_is_initialized() alone just means the flash chip
    // responded, not that g_log reflects real data yet) AND the firmware
    // has enabled the drive - i.e. nothing is actively mutating the log
    // (on the flight computer: Config Mode only). Anything still writing
    // new sessions/pages would otherwise race unsynchronized against the
    // host reading this drive. A host that sees "not ready" retries
    // rather than caching an empty directory listing, which is what was
    // happening before this check.

    return flash_is_initialized() && log_is_ready() && msc_enabled;

}



void tud_msc_inquiry_cb(uint8_t lun, uint8_t vendor_id[8], uint8_t product_id[16], uint8_t product_rev[4]){
    (void) lun;
    const char vid[] = "AtriaSpc";
    const char pid[] = "RP2040 Disk";
    const char rev[] = "1.0";
    memcpy(vendor_id, vid, 8);
    memcpy(product_id, pid, 12);
    memcpy(product_rev, rev, 3);
}


void tud_msc_capacity_cb(uint8_t lun, uint32_t* block_count, uint16_t* block_size)
{
    (void) lun;
    *block_count = W25N_SECTOR_COUNT - (64 * (W25N_PAGE_SIZE / W25N_SECTOR_SIZE));   // Total sectors minus header
    *block_size  = W25N_SECTOR_SIZE;  // 512
}


// - READ_CAPACITY10, READ_FORMAT_CAPACITY, INQUIRY, MODE_SENSE6, REQUEST_SENSE
// - READ10 and WRITE10 has their own callbacks
int32_t tud_msc_scsi_cb (uint8_t lun, uint8_t const scsi_cmd[16], void* buffer, uint16_t bufsize){
  // read10 & write10 has their own callback and MUST not be handled here
 
  void const* response = NULL;
  int32_t resplen = 0;
 
  // most scsi handled is input
  bool in_xfer = true;
 
  switch (scsi_cmd[0])
  {


    default:
      // Set Sense = Invalid Command Operation
      tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x20, 0x00);
 
      // negative means error -> tinyusb could stall and/or response with failed status
      resplen = -1;
    break;
  }
 
  // return resplen must not larger than bufsize
  if ( resplen > bufsize ) resplen = bufsize;
 
  if ( response && (resplen > 0) )
  {
    if(in_xfer)
    {
      memcpy(buffer, response, (size_t) resplen);
    }else
    {
      // SCSI output
    }
  }
 
  return resplen;
}




int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset, uint8_t* buffer, uint32_t bufsize)
{
    (void) lun;
    (void) lba;
    (void) offset;
    (void) buffer;

    // Reject writes
    return bufsize; // Indicate error to the host



    
}
// static void build_boot_sector(){

//     // Pad with zeros
//     memset(boot_sector, 0, sizeof(boot_sector));

//     // Jump instruction
//     boot_sector[0x00] = 0xEB; 
//     boot_sector[0x01] = 0x58;
//     boot_sector[0x02] = 0x90;

//     // OEM Name
//     memcpy(&boot_sector[0x03], "MSDOS5.0", 8);

//     // Bytes per sector
//     boot_sector[0x0B] = SECTOR_SIZE & 0xFF;
//     boot_sector[0x0C] = SECTOR_SIZE >> 8;

//     // Sectors per cluster
//     boot_sector[0x0D] = CLUSTER_SIZE;

//     // Reserved sectors
//     boot_sector[0x0E] = 0x01; // 1 sectors
//     boot_sector[0x0F] = 0x00;

//     // Number of FATs
//     boot_sector[0x10] = 0x01; // 1 FAT for simplicity

//     // Max root dir entries (FAT32)
//     boot_sector[0x11] = 0x00;
//     boot_sector[0x12] = 0x00;

//     // Total sectors (16-bit)
//     boot_sector[0x13] = 0x00;
//     boot_sector[0x14] = 0x00;

//     // Media descriptor
//     boot_sector[0x15] = 0xF8; // Fixed disk

    // // Fat size 16-bit (unused)

    // boot_sector[0x16] = 0x00;
    // boot_sector[0x17] = 0x00;

    // // Total sectors 32-bit

    // // number of pages = 262144
    // // number of data pages = 262080 (after subtracting 64 for header)
    // // nummber of data sectors = 262080 * 4 = 1,048,320
    // // fat sectors = 2048
    // // root dir sectors = 4 
    // // boot sector = 1
    // // total sectors = 1,048,320 + 2048 + 4 + 1 = 1,050,373

    // boot_sector[0x20] = 0x05;
    // boot_sector[0x21] = 0x07;
    // boot_sector[0x22] = 0x10;
    // boot_sector[0x23] = 0x00;


//     // Fats size 32-bit
//     // TODO: implement calculation for FAT size 

//     // FAT table will be 2,048 sectors

//     boot_sector[0x24] = 0x00;
//     boot_sector[0x25] = 0x08;
//     boot_sector[0x26] = 0x00;
//     boot_sector[0x27] = 0x00;

//     // Root cluster (FAT32)
//     boot_sector[0x2C] = 0x02;
//     boot_sector[0x2D] = 0x00;
//     boot_sector[0x2E] = 0x00;
//     boot_sector[0x2F] = 0x00;

//     // FS Info sector (FAT32-read only) (no FS info)

//     boot_sector[0x30] = 0x00;
//     boot_sector[0x31] = 0x00;
    

//     // Backup boot sector (FAT32-read only) (no backup)

//     boot_sector[0x32] = 0x00;   
//     boot_sector[0x33] = 0x00;

//     // Drive number
//     boot_sector[0x40] = 0x80; // Hard disk

//     // Boot signature
//     boot_sector[0x42] = 0x29;

//     // Volume serial number
//     boot_sector[0x43] = 0x12;
//     boot_sector[0x44] = 0x34;
//     boot_sector[0x45] = 0x56;
//     boot_sector[0x46] = 0x78;

//     // Volume label
//     memcpy(&boot_sector[0x47], "ATRIA_SPACE", 11);

//     // File system type
//     memcpy(&boot_sector[0x52], "FAT32   ", 8);

//     // Boot sector signature
//     boot_sector[510] = 0x55;
//     boot_sector[511] = 0xAA;

// }



// int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset, uint8_t* buffer, uint32_t bufsize){
//   (void) lun;
//   memcpy(msc_disk[lba] + offset, buffer, bufsize);
//   return bufsize;
// }


int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset, void* buffer, uint32_t bufsize){

    // FAKE the FAT32


    (void) lun;
    if (lba == 0) {
        // Boot sector
        memcpy(buffer, boot_sector + offset, bufsize);
    } else if (lba >= FIRST_FAT_SECTOR && lba < FIRST_FAT_SECTOR + FAT_SIZE) {

        // FAT table
        generate_fat_sector(lba, offset, buffer, bufsize);

    }else if(lba >= FIRST_FAT_SECTOR + FAT_SIZE && lba < FIRST_FAT_SECTOR + FAT_SIZE + 4){

        // Root directory sector (4 sectors)
        generate_root_directory_sector(lba, offset, buffer, bufsize);

    }else{

        uint32_t sector_index = lba - (FIRST_FAT_SECTOR + FAT_SIZE + 4);

        // translate sector index to page address
        uint32_t page_address = (sector_index / CLUSTER_SIZE) + 64; // +64 for header pages

        // caculate offset within page
        uint32_t page_offset = (sector_index % CLUSTER_SIZE) * SECTOR_SIZE;

        // calculate final read offset
        uint32_t read_offset = page_offset + offset;


        // cdc_printf("lba:%lu offset: %lu, page_offset: %lu, sector_index: %lu, page_address: %lu, read_offset: %lu\n",
        //     (unsigned long)lba,
        //     (unsigned long)offset,
        //     (unsigned long)page_offset,
        //     (unsigned long)sector_index,
        //     (unsigned long)page_address,
        //     (unsigned long)read_offset
        // );

        flash_read(page_address, read_offset, buffer, bufsize);

    }

  
  return bufsize;
}




// lba 1 - FAT table
// fat table:
// 0x00 - reserver 
// 0x01 - reserver 
// 0x02 - root (EOF)
// 0x03 - data (corespnds to page 64)
// 128 entries total. 



// lba 2 (fat)

// starts with 128th cluster (page 126)

// ASSIMING WE Have a table that shows when each session ends and starts, and the clusters either link to the next one or eof




