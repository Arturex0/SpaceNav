// Host test for the flight log's USB drive (boards/spacenav/msc_device.c):
// the generated FAT32 volume read the way a computer reads it - boot sector,
// FAT, root directory, then every file by following its cluster chain - on
// top of the real log store and a simulated NAND (64 blocks), with sessions
// that wrap around the ring. Each file must come back byte for byte equal
// to the session's pages.
// Build and run: make -C tests/host

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "log_store.h"
#include "msc_device.h"
#include "nand_sim.h"
#include "tusb.h"

bool tud_msc_test_unit_ready_cb(uint8_t lun);
void tud_msc_capacity_cb(uint8_t lun, uint32_t *block_count, uint16_t *block_size);
int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset, void *buffer, uint32_t bufsize);

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

bool flash_is_initialized(void) { return true; }
volatile uint32_t crash_core1_beat, crash_core1_stage;   // crash_report.c isn't linked here
static uint8_t last_sense;
bool tud_msc_set_sense(uint8_t lun, uint8_t key, uint8_t asc, uint8_t ascq) { (void)lun; (void)asc; (void)ascq; last_sense = key; return true; }

static void sector(uint32_t lba, uint8_t *out) {
    CHECK(tud_msc_read10_cb(0, lba, 0, out, 512) == 512, "read10 %u", lba);
}

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t rd32(const uint8_t *p) { return rd16(p) | (uint32_t)rd16(p + 2) << 16; }

static void make_sessions(void) {
    sim_reset();
    ls_init(sim_now_us);
    ls_mount();
    CHECK(ls_format_start(), "format");
    for (int i = 0; i < 200000 && (ls_state() != LS_READY || !ls_idle()); i++) { sim_advance_us(100); ls_task(50000); }
    uint8_t p[40];
    for (int s = 0; s < 14; s++) {
        ls_reclaim(10);
        uint32_t sid = ls_start_session();
        if (s == 2) ls_mark_flight();
        for (uint32_t n = 0; n < 18000; n++) {
            memset(p, (int)n, sizeof p);
            memcpy(p, &sid, 4);
            memcpy(p + 4, &n, 4);
            ls_write_record(0x10, p, sizeof p, sim_now_us());
            sim_advance_us(50);
            if (n % 64 == 0) ls_task(20000);
        }
        CHECK(ls_close_session(1000000000u), "close %d", s);
    }
}

int main(void) {
    make_sessions();
    uint8_t buf[512];

    CHECK(!tud_msc_test_unit_ready_cb(0), "not ready while disabled");
    msc_device_set_enabled(true);
    CHECK(tud_msc_test_unit_ready_cb(0), "ready");
    msc_device_media_changed();
    CHECK(!tud_msc_test_unit_ready_cb(0) && last_sense == SCSI_SENSE_UNIT_ATTENTION, "media change reported once");
    CHECK(tud_msc_test_unit_ready_cb(0), "ready again");

    // Boot sector -> geometry, like a FAT32 driver.
    sector(0, buf);
    uint32_t spc = buf[0x0D], reserved = rd16(buf + 0x0E), nfats = buf[0x10];
    uint32_t total = rd32(buf + 0x20), fat_size = rd32(buf + 0x24), root = rd32(buf + 0x2C);
    uint32_t blocks; uint16_t bsz;
    tud_msc_capacity_cb(0, &blocks, &bsz);
    CHECK(buf[510] == 0x55 && buf[511] == 0xAA && bsz == 512 && blocks == total, "boot sector / capacity");
    uint32_t data_start = reserved + nfats * fat_size;
    uint32_t clusters = (total - data_start) / spc;
    CHECK(clusters >= 65525, "FAT32 needs >= 65525 clusters, has %u", clusters);

    // Whole FAT into memory, as an OS does.
    uint32_t *fat = malloc(fat_size * 512);
    for (uint32_t s = 0; s < fat_size; s++) sector(reserved + s, (uint8_t *)fat + s * 512);

    // Root directory: follow its chain.
    int files = 0, flights = 0;
    for (uint32_t c = root, hops = 0; c >= 2 && c < 0x0FFFFFF8u && hops < 16; c = fat[c] & 0x0FFFFFFFu, hops++) {
        for (uint32_t s = 0; s < spc; s++) {
            uint8_t dir[512];
            sector(data_start + (c - 2) * spc + s, dir);
            for (int e = 0; e < 16; e++) {
                const uint8_t *d = dir + 32 * e;
                if (d[0] == 0 || (d[11] & 0x08)) continue;   // empty / volume label
                char name[13];
                memcpy(name, d, 8); name[8] = '.'; memcpy(name + 9, d + 8, 3); name[12] = 0;
                uint32_t first = (uint32_t)rd16(d + 0x14) << 16 | rd16(d + 0x1A);
                uint32_t size = rd32(d + 0x1C);
                unsigned long id = strtoul(name + 3, NULL, 10);
                const ls_session_t *ses = ls_session_by_id((uint32_t)id);
                CHECK(ses != NULL, "%s is a session", name);
                if (!ses) continue;
                CHECK(size == ls_session_file_pages(ses) * NAND_PAGE_SIZE, "%s size", name);
                flights += memcmp(name, "FLT", 3) == 0;

                // Read the file through the FAT chain and compare with the pages.
                uint32_t c2 = first, page = 0, read = 0;
                while (read < size) {
                    CHECK(c2 >= 2 && c2 < clusters + 2, "%s chain broken at page %u", name, page);
                    if (c2 < 2 || c2 >= clusters + 2) break;
                    uint32_t phys;
                    CHECK(ls_session_page(ses, page, &phys), "%s page %u mapped", name, page);
                    const uint8_t *want = sim_page(phys);
                    for (uint32_t s = 0; s < spc; s++) {
                        sector(data_start + (c2 - 2) * spc + s, buf);
                        uint8_t ff[512];
                        memset(ff, 0xFF, sizeof ff);
                        const uint8_t *w = want ? want + s * 512 : ff;
                        if (memcmp(buf, w, 512) != 0) { CHECK(0, "%s page %u sector %u differs", name, page, s); read = size; break; }
                    }
                    read += spc * 512;
                    page++;
                    uint32_t next = fat[c2] & 0x0FFFFFFFu;
                    if (read >= size) CHECK(next >= 0x0FFFFFF8u, "%s chain ends at its size", name);
                    c2 = next;
                }
                files++;
            }
        }
    }
    CHECK(files == ls_session_count() && files > 3, "every session is a file (%d of %d)", files, ls_session_count());
    CHECK(flights == 1, "one flight file");
    free(fat);

    if (failures) { printf("test_msc: %d FAILED\n", failures); return 1; }
    printf("test_msc: all passed (%d files)\n", files);
    return 0;
}
