// The flight log as a read-only USB drive (CONFIG mode): a FAT32 volume
// generated on the fly, one file per session. Runs on core 1 (TinyUSB).
//
// Volume layout (512-byte sectors, 4 sectors = one 2 kB cluster = one NAND
// page):
//   sector 0            boot sector
//   sectors 1-2048      the FAT (one copy), generated from the session list
//   clusters 2-3        the root directory (128 entries)
//   clusters 4...       the files, back to back in session order
//
// A session's file is its NAND blocks in order (log_store.h), whole pages
// with their headers, so its size is a multiple of 128 kB; the reader
// (spacenav log) skips the unwritten pages at the end. Files are named
// FLTnnnnn.BIN (sessions that were armed) or LOGnnnnn.BIN (bench sessions).

#include "msc_device.h"
#include "log_store.h"
#include "flash_driver.h"
#include "tusb.h"
#include "crash_report.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

static volatile bool msc_enabled = false;
static volatile bool media_changed = false;
static volatile uint32_t msc_reads = 0, msc_busy = 0, msc_failed = 0;

#define MSC_BUS_WAIT_US 50000u

void msc_device_stats(uint32_t *reads, uint32_t *busy, uint32_t *failed) {
    *reads = msc_reads; *busy = msc_busy; *failed = msc_failed;
}

void msc_device_set_enabled(bool enabled) { msc_enabled = enabled; }
void msc_device_media_changed(void)       { media_changed = true; }

#define SECTOR_SIZE        512u
#define CLUSTER_SECTORS    4u                       // 2 kB = one NAND page
#define FIRST_FAT_SECTOR   1u
#define FAT_SECTORS        2048u
#define FAT_ENTRIES        (FAT_SECTORS * (SECTOR_SIZE / 4u))   // clusters 0..262143
#define DATA_START_SECTOR  (FIRST_FAT_SECTOR + FAT_SECTORS)    // cluster 2
#define ROOT_CLUSTERS      2u
#define ROOT_ENTRIES       (ROOT_CLUSTERS * CLUSTER_SECTORS * SECTOR_SIZE / 32u)
#define FIRST_FILE_CLUSTER (2u + ROOT_CLUSTERS)
#define TOTAL_SECTORS      (DATA_START_SECTOR + (FAT_ENTRIES - 2u) * CLUSTER_SECTORS)   // 1,050,617

#define FAT_EOC  0x0FFFFFFFu

_Static_assert(FIRST_FILE_CLUSTER + LS_DATA_BLOCKS * NAND_PAGES_PER_BLOCK <= FAT_ENTRIES, "FAT too small");

static const uint8_t boot_sector[SECTOR_SIZE] = {
    [0x00] = 0xEB, [0x01] = 0x58, [0x02] = 0x90,                       // jump
    [0x03] = 'M', [0x04] = 'S', [0x05] = 'D', [0x06] = 'O', [0x07] = 'S', [0x08] = '5', [0x09] = '.', [0x0A] = '0',
    [0x0B] = (uint8_t)SECTOR_SIZE, [0x0C] = (uint8_t)(SECTOR_SIZE >> 8), // bytes per sector
    [0x0D] = CLUSTER_SECTORS,                                          // sectors per cluster
    [0x0E] = FIRST_FAT_SECTOR, [0x0F] = 0x00,                          // reserved sectors
    [0x10] = 0x01,                                                     // one FAT
    [0x15] = 0xF8,                                                     // fixed disk
    [0x20] = (uint8_t)TOTAL_SECTORS, [0x21] = (uint8_t)(TOTAL_SECTORS >> 8),
    [0x22] = (uint8_t)(TOTAL_SECTORS >> 16), [0x23] = (uint8_t)(TOTAL_SECTORS >> 24),
    [0x24] = (uint8_t)FAT_SECTORS, [0x25] = (uint8_t)(FAT_SECTORS >> 8), // sectors per FAT
    [0x2C] = 0x02,                                                     // root directory cluster
    [0x40] = 0x80, [0x42] = 0x29,                                      // drive number, signature
    [0x43] = 0x12, [0x44] = 0x34, [0x45] = 0x56, [0x46] = 0x78,        // serial
    [0x47] = 'A', [0x48] = 'T', [0x49] = 'R', [0x4A] = 'I', [0x4B] = 'A', [0x4C] = '_',
    [0x4D] = 'S', [0x4E] = 'P', [0x4F] = 'A', [0x50] = 'C', [0x51] = 'E',
    [0x52] = 'F', [0x53] = 'A', [0x54] = 'T', [0x55] = '3', [0x56] = '2', [0x57] = ' ', [0x58] = ' ', [0x59] = ' ',
    [510] = 0x55, [511] = 0xAA,
};

// ---------------------------------------------------------------- session layout

typedef struct {
    const ls_session_t *s;
    uint32_t first_cluster;
    uint32_t clusters;
} file_t;

static file_t files[LS_MAX_SESSIONS];
static int file_count = 0;
static uint32_t layout_gen = 0xFFFFFFFFu;

// Files in session order, clusters back to back. Rebuilt when the log changes.
static void refresh_layout(void) {
    uint32_t gen = ls_generation();
    if (gen == layout_gen) return;
    uint32_t next = FIRST_FILE_CLUSTER;
    int n = 0;
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) {
        const ls_session_t *s = ls_session_by_index(i);
        if (!s) break;
        files[n].s = s;
        files[n].first_cluster = next;
        files[n].clusters = ls_session_file_pages(s);
        next += files[n].clusters;
        n++;
    }
    file_count = n;
    layout_gen = gen;
}

static const file_t *file_of_cluster(uint32_t cluster) {
    for (int i = 0; i < file_count; i++) {
        const file_t *f = &files[i];
        if (cluster >= f->first_cluster && cluster < f->first_cluster + f->clusters) return f;
    }
    return NULL;
}

static uint32_t fat_entry(uint32_t cluster) {
    if (cluster == 0) return 0x0FFFFFF8u;
    if (cluster == 1) return 0x0FFFFFFFu;
    if (cluster < FIRST_FILE_CLUSTER) return cluster + 1 < FIRST_FILE_CLUSTER ? cluster + 1 : FAT_EOC;   // root dir chain
    const file_t *f = file_of_cluster(cluster);
    if (!f) return 0;   // free
    return cluster + 1 < f->first_cluster + f->clusters ? cluster + 1 : FAT_EOC;
}

// ---------------------------------------------------------------- directory

typedef struct {
    char     name[8];
    char     ext[3];
    uint8_t  attr;
    uint8_t  nt_reserved;
    uint8_t  creation_time_tenths;
    uint16_t creation_time;
    uint16_t creation_date;
    uint16_t last_access_date;
    uint16_t cluster_high;
    uint16_t last_write_time;
    uint16_t last_write_date;
    uint16_t cluster_low;
    uint32_t file_size;
} __attribute__((packed)) dir_entry_t;

#define FAT_DATE_DEFAULT 0x0021   // 1980-01-01, when the session has no UTC time

// File times are shown in local time. Arizona (UTC-7, no DST) by default;
// override with -DMSC_TZ_OFFSET_MINUTES=...
#ifndef MSC_TZ_OFFSET_MINUTES
#define MSC_TZ_OFFSET_MINUTES -420
#endif

static bool unix_to_fat(uint32_t unix_time, uint16_t *fat_date, uint16_t *fat_time) {
    if (unix_time == 0xFFFFFFFFu) return false;
    int64_t local_time = (int64_t)unix_time + (int64_t)MSC_TZ_OFFSET_MINUTES * 60;
    if (local_time < 0) return false;
    uint32_t days = (uint32_t)(local_time / 86400), secs = (uint32_t)(local_time % 86400);
    uint32_t z = days + 719468, era = z / 146097, doe = z - era * 146097;
    uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100), mp = (5 * doy + 2) / 153;
    uint32_t day = doy - (153 * mp + 2) / 5 + 1, month = mp < 10 ? mp + 3 : mp - 9;
    uint32_t year = yoe + era * 400 + (month <= 2);
    if (year < 1980 || year > 2107) return false;
    *fat_date = (uint16_t)(((year - 1980) << 9) | (month << 5) | day);
    *fat_time = (uint16_t)(((secs / 3600) << 11) | (((secs / 60) % 60) << 5) | ((secs % 60) / 2));
    return true;
}

static dir_entry_t dir_entry(uint32_t index) {
    dir_entry_t e;
    memset(&e, 0, sizeof e);
    if (index == 0) {
        memcpy(e.name, "ATRIA_SPACE", 11);
        e.attr = 0x08;   // volume label
        return e;
    }
    if (index - 1 >= (uint32_t)file_count) return e;   // unused
    const file_t *f = &files[index - 1];
    const ls_session_t *s = f->s;

    char name[9];
    snprintf(name, sizeof name, "%s%05lu", (s->flags & LS_FLIGHT) ? "FLT" : "LOG", (unsigned long)(s->id % 100000u));
    memset(e.name, ' ', 8);
    memcpy(e.name, name, 8);
    memcpy(e.ext, "BIN", 3);

    uint16_t date = FAT_DATE_DEFAULT, time = 0;
    bool has_time = unix_to_fat(s->utc_start, &date, &time);
    uint16_t wdate = date, wtime = time;
    if (has_time && s->duration_s != 0xFFFFFFFFu) unix_to_fat(s->utc_start + s->duration_s, &wdate, &wtime);

    e.attr = 0x21;   // archive, read-only
    e.creation_time_tenths = has_time ? (uint8_t)((s->utc_start % 2) * 100) : 0;
    e.creation_time = time;
    e.creation_date = date;
    e.last_access_date = wdate;
    e.last_write_time = wtime;
    e.last_write_date = wdate;
    e.cluster_low = (uint16_t)(f->first_cluster & 0xFFFF);
    e.cluster_high = (uint16_t)(f->first_cluster >> 16);
    e.file_size = f->clusters * NAND_PAGE_SIZE;
    return e;
}

// ---------------------------------------------------------------- TinyUSB callbacks

bool tud_msc_is_writable_cb(uint8_t lun) {
    (void)lun;
    return false;
}

bool tud_msc_test_unit_ready_cb(uint8_t lun) {
    if (media_changed) {
        media_changed = false;
        tud_msc_set_sense(lun, SCSI_SENSE_UNIT_ATTENTION, 0x28, 0x00);   // medium may have changed
        return false;
    }
    bool ready = msc_enabled && flash_is_initialized() && ls_state() == LS_READY;
    if (!ready) tud_msc_set_sense(lun, SCSI_SENSE_NOT_READY, 0x3A, 0x00);   // medium not present
    return ready;
}

void tud_msc_inquiry_cb(uint8_t lun, uint8_t vendor_id[8], uint8_t product_id[16], uint8_t product_rev[4]) {
    (void)lun;
    memcpy(vendor_id, "AtriaSpc", 8);
    memcpy(product_id, "RP2040 Disk     ", 16);
    memcpy(product_rev, "2.0 ", 4);
}

void tud_msc_capacity_cb(uint8_t lun, uint32_t *block_count, uint16_t *block_size) {
    (void)lun;
    *block_count = TOTAL_SECTORS;
    *block_size = SECTOR_SIZE;
}

int32_t tud_msc_scsi_cb(uint8_t lun, uint8_t const scsi_cmd[16], void *buffer, uint16_t bufsize) {
    (void)scsi_cmd; (void)buffer; (void)bufsize;
    tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x20, 0x00);
    return -1;
}

int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset, uint8_t *buffer, uint32_t bufsize) {
    (void)lun; (void)lba; (void)offset; (void)buffer;
    return (int32_t)bufsize;   // read-only drive: writes are ignored
}

int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset, void *buffer, uint32_t bufsize) {
    crash_core1_stage = CRASH_STAGE_MSC_READ;
    uint8_t *out = (uint8_t *)buffer;
    refresh_layout();

    if (lba == 0) {
        memcpy(out, boot_sector + offset, bufsize);
    } else if (lba < DATA_START_SECTOR) {
        uint32_t first = (lba - FIRST_FAT_SECTOR) * (SECTOR_SIZE / 4u) + offset / 4u;
        for (uint32_t i = 0; i < bufsize / 4u; i++) {
            uint32_t v = fat_entry(first + i);
            memcpy(out + 4u * i, &v, 4);
        }
    } else {
        uint32_t rel = lba - DATA_START_SECTOR;
        uint32_t cluster = 2u + rel / CLUSTER_SECTORS;
        uint32_t in_cluster = (rel % CLUSTER_SECTORS) * SECTOR_SIZE + offset;
        if (cluster < FIRST_FILE_CLUSTER) {
            uint32_t first = ((cluster - 2u) * CLUSTER_SECTORS * SECTOR_SIZE + in_cluster) / 32u;
            for (uint32_t i = 0; i < bufsize / 32u; i++) {
                dir_entry_t e = dir_entry(first + i);
                memcpy(out + 32u * i, &e, 32);
            }
        } else {
            const file_t *f = file_of_cluster(cluster);
            uint32_t phys;
            if (f && ls_session_page(f->s, cluster - f->first_cluster, &phys)) {
                // Never wait on the other core for long: USB must keep
                // answering. If the flash stays busy, report "not ready,
                // try again" and the computer retries the read.
                crash_core1_stage = CRASH_STAGE_MSC_LOCK;
                if (!nand_lock_timeout_us(MSC_BUS_WAIT_US)) {
                    msc_busy++;
                    tud_msc_set_sense(lun, SCSI_SENSE_NOT_READY, 0x04, 0x01);   // becoming ready
                    return -1;
                }
                crash_core1_stage = CRASH_STAGE_MSC_FLASH;
                nand_status_t st = nand_read(phys, (uint16_t)in_cluster, out, (uint16_t)bufsize);
                nand_unlock();
                if (st == NAND_FAIL) {
                    msc_failed++;
                    tud_msc_set_sense(lun, SCSI_SENSE_NOT_READY, 0x04, 0x01);
                    return -1;
                }
                msc_reads++;
            } else {
                memset(out, 0xFF, bufsize);
            }
        }
    }
    return (int32_t)bufsize;
}
