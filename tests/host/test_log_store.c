// Host tests for the flight log store (boards/spacenav/log_store.c) on a
// simulated NAND (stub/nand_sim.c, 64 blocks): formatting with factory bad
// blocks, writing and reading back sessions, power cuts (torn pages, torn
// metadata, sessions never closed), program / erase failures, the circular
// ring with recycling and kept sessions, the metadata journal switching
// blocks, no metadata writes in flight, and the RAM buffer overflowing.
// It also writes the golden log file the Python reader is tested against
// (tests/vectors/log_session.bin; UPDATE_VECTORS=1 regenerates it).
// Build and run: make -C tests/host

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "log_store.h"
#include "nand_sim.h"
#include "crc32.h"
#include "lg_msgs.h"

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

// ---------------------------------------------------------------- helpers

static void boot(void) {
    sim_power_on();
    ls_init(sim_now_us);
    ls_mount();
}

static void run(int max_iters) {
    for (int i = 0; i < max_iters && !sim_power_cut(); i++) {
        sim_advance_us(500);
        ls_task(20000);
        if (ls_idle()) break;
    }
}

static void format_chip(void) {
    CHECK(ls_format_start(), "format_start");
    for (int i = 0; i < 100000 && (ls_state() != LS_READY || !ls_idle()); i++) { sim_advance_us(100); ls_task(50000); }
    CHECK(ls_state() == LS_READY, "formatted");
}

// A record whose payload says which session and which record it is.
static void put_record(uint32_t sid, uint32_t n) {
    uint8_t p[24];
    uint8_t len = (uint8_t)(8 + n % 16);
    memcpy(p, &sid, 4);
    memcpy(p + 4, &n, 4);
    for (uint8_t i = 8; i < len; i++) p[i] = (uint8_t)(n + i);
    CHECK(ls_write_record(0x10, p, len, sim_now_us()), "record %u accepted", n);
}

static void write_records(uint32_t sid, uint32_t from, uint32_t count) {
    for (uint32_t n = from; n < from + count; n++) {
        put_record(sid, n);
        sim_advance_us(100);
        if (n % 64 == 0) ls_task(20000);
        if (sim_power_cut()) return;
    }
}

// Reads a session file the way the USB drive does, with the reader's rules:
// skip pages that aren't valid (unwritten, torn) and pages whose sequence
// number doesn't increase (a failed write that was redone in the next
// block). Checks every record: session id, numbered 0..n-1 in order.
// Returns how many records it found.
static uint32_t verify_session(const ls_session_t *s, uint32_t sid) {
    uint32_t expect = 0, pages = ls_session_file_pages(s), seq_prev = 0;
    bool first = true;
    for (uint32_t fp = 0; fp < pages; fp++) {
        uint32_t phys;
        if (!ls_session_page(s, fp, &phys)) { CHECK(0, "page %u unmapped", fp); break; }
        const uint8_t *pg = sim_page(phys);
        if (!pg) continue;
        uint32_t magic; memcpy(&magic, pg, 4);
        if (magic != LS_PAGE_MAGIC) continue;
        uint32_t hcrc; memcpy(&hcrc, pg + 36, 4);
        if (hcrc != crc32_ieee(pg, 36)) continue;   // torn page
        uint32_t psid, seq; uint16_t len; uint64_t t0; uint32_t pcrc;
        memcpy(&psid, pg + 4, 4); memcpy(&seq, pg + 8, 4); memcpy(&len, pg + 12, 2);
        memcpy(&t0, pg + 16, 8); memcpy(&pcrc, pg + 28, 4);
        CHECK(psid == sid, "page of session %u in session %u", psid, sid);
        if (pcrc != crc32_ieee(pg + LS_PAGE_HDR_SIZE, len)) continue;   // torn data
        if (!first && seq <= seq_prev) continue;                        // redone elsewhere
        first = false; seq_prev = seq;
        for (uint16_t o = 0; o < len;) {
            const uint8_t *r = pg + LS_PAGE_HDR_SIZE + o;
            uint8_t rlen = r[1];
            uint32_t rsid, n;
            memcpy(&rsid, r + 6, 4); memcpy(&n, r + 10, 4);
            CHECK(r[0] == 0x10 && rsid == sid, "record type/session");
            if (n != expect) { CHECK(0, "record %u, expected %u (session %u)", n, expect, sid); return expect; }
            CHECK(rlen == 8 + n % 16, "record length");
            expect++;
            o = (uint16_t)(o + LS_RECORD_HDR_SIZE + rlen);
        }
    }
    return expect;
}

// ---------------------------------------------------------------- tests

static void test_unformatted(void) {
    sim_reset();
    boot();
    CHECK(ls_state() == LS_UNFORMATTED && ls_unformatted_reason() == LS_REASON_BLANK, "blank chip");
    CHECK(ls_start_session() == 0, "no session on an unformatted chip");

    sim_reset();
    uint8_t old[2048];
    memset(old, 0xA7, sizeof old);
    sim_write_raw(0, old, sizeof old);
    boot();
    CHECK(ls_unformatted_reason() == LS_REASON_OLD_FORMAT, "old firmware's layout recognised");
}

static void test_format_and_bad_blocks(void) {
    sim_reset();
    sim_set_spare(1, 0x00, 0xFF);    // factory bad, in the metadata area
    sim_set_spare(10, 0x00, 0x00);   // factory bad, data
    sim_set_spare(11, 0xB7, 0xB7);   // the old firmware's page header: good
    boot();
    format_chip();
    CHECK(ls_bad_block_count() == 2, "two factory bad blocks, got %u", ls_bad_block_count());
    CHECK(ls_good_data_blocks() == LS_DATA_BLOCKS - 1, "data blocks %u", ls_good_data_blocks());
    CHECK(ls_free_blocks() == LS_DATA_BLOCKS - 1, "all free");

    boot();
    CHECK(ls_state() == LS_READY && ls_bad_block_count() == 2 && ls_session_count() == 0, "remount after format");
}

static void test_session_roundtrip(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    CHECK(sid == 1, "first session id %u", sid);
    write_records(sid, 0, 20000);
    CHECK(ls_close_session(1000000000u), "close");
    const ls_session_t *s = ls_session_by_id(sid);
    CHECK(s && (s->flags & LS_CLOSED) && s->blocks >= 4, "closed, %u blocks", s ? s->blocks : 0);
    CHECK(verify_session(s, sid) == 20000, "all records back before reboot");

    boot();
    s = ls_session_by_id(sid);
    CHECK(s && s->pages > 0 && !(s->flags & LS_RECOVERED), "after reboot");
    CHECK(verify_session(s, sid) == 20000, "all records back after reboot");
    CHECK(ls_start_session() == sid + 1, "ids keep increasing");
}

static void test_power_cut_unclosed(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t before = ls_stats()->pages_written;
    uint32_t sid = ls_start_session();
    write_records(sid, 0, 9000);
    run(10000);                                      // everything finished reaches the flash
    uint32_t written = ls_stats()->pages_written - before;
    boot();                                          // battery pulled, no close
    const ls_session_t *s = ls_session_by_id(sid);
    CHECK(s && (s->flags & LS_RECOVERED) && (s->flags & LS_CLOSED), "recovered");
    CHECK(s && s->pages == written, "recovered pages %u, written %u", s ? s->pages : 0, written);
    uint32_t got = verify_session(s, sid);
    CHECK(got > 8500 && got <= 9000, "records after the cut: %u", got);
}

static void test_torn_page(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    sim_cut_after(40);                               // somewhere in the middle of the data
    write_records(sid, 0, 30000);
    run(10000);
    CHECK(sim_power_cut(), "the cut happened");
    boot();
    const ls_session_t *s = ls_session_by_id(sid);
    CHECK(s && (s->flags & LS_RECOVERED), "recovered after a torn write");
    uint32_t got = verify_session(s, sid);
    CHECK(got > 500, "records before the torn page: %u", got);

    // The next session starts cleanly in a fresh block.
    uint32_t sid2 = ls_start_session();
    write_records(sid2, 0, 3000);
    CHECK(ls_close_session(1000000000u), "close 2");
    CHECK(verify_session(ls_session_by_id(sid2), sid2) == 3000, "session after the cut");
}

static void test_torn_metadata(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    write_records(sid, 0, 2000);
    CHECK(ls_close_session(1000000000u), "close");
    // Keep the session, but cut power while that metadata record is written.
    sim_cut_after(0);
    ls_keep(sid, true);
    run(1000);
    CHECK(sim_power_cut(), "cut during the metadata write");
    boot();
    const ls_session_t *s = ls_session_by_id(sid);
    CHECK(s && !(s->flags & LS_KEPT), "the previous metadata record is used");
    CHECK(verify_session(s, sid) == 2000, "data intact");
}

static void test_program_and_erase_failures(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    // Fail a program in the middle of the session's second block and the
    // erase of a block it will need later.
    sim_fail_program((LS_DATA_FIRST_BLOCK + 1) * NAND_PAGES_PER_BLOCK + 20);
    sim_fail_erase(LS_DATA_FIRST_BLOCK + 8);
    write_records(sid, 0, 40000);
    CHECK(ls_close_session(1000000000u), "close");
    CHECK(ls_stats()->program_failures == 1, "one program failure");
    CHECK(ls_bad_block_count() >= 1, "retired block listed");
    const ls_session_t *s = ls_session_by_id(sid);
    CHECK(verify_session(s, sid) == 40000, "nothing lost to the failures");
    boot();
    s = ls_session_by_id(sid);
    CHECK(verify_session(s, sid) == 40000, "nothing lost after reboot");
}

static void test_ring_recycling(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t kept = 0, sids[40];
    int n = 0;
    // ~6 blocks per session on a 59-block ring: it wraps several times.
    for (int round = 0; round < 30; round++) {
        ls_reclaim(14);
        uint32_t sid = ls_start_session();
        CHECK(sid != 0, "session %d started", round);
        if (round == 3) { ls_mark_flight(); kept = sid; }
        write_records(sid, 0, 25000);
        CHECK(ls_close_session(1000000000u), "close %d", round);
        sids[n++] = sid;
    }
    const ls_session_t *k = ls_session_by_id(kept);
    CHECK(k && (k->flags & LS_KEPT), "the kept flight survived the recycling");
    CHECK(k && verify_session(k, kept) == 25000, "kept flight intact");
    const ls_session_t *last = ls_session_by_id(sids[n - 1]);
    CHECK(last && verify_session(last, sids[n - 1]) == 25000, "latest session intact");
    CHECK(ls_session_by_id(sids[0]) == NULL, "oldest bench session recycled");

    boot();
    for (int i = 0; i < ls_session_count(); i++) {
        const ls_session_t *s = ls_session_by_index(i);
        CHECK(verify_session(s, s->id) == 25000, "session %u after reboot", s->id);
    }
}

static void test_meta_journal_and_flight(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    write_records(sid, 0, 500);
    CHECK(ls_close_session(1000000000u), "close");
    // More than a block's worth of metadata records: the journal switches.
    for (int i = 0; i < 150; i++) { ls_keep(sid, i % 2 == 0); run(100); }
    boot();
    CHECK(ls_session_by_id(sid) && (ls_session_by_id(sid)->flags & LS_KEPT) == 0, "last keep state after %d switches", 150 / 64);

    // In flight: data only.
    uint32_t sid2 = ls_start_session();
    run(100);
    ls_mark_flight();
    run(100);
    uint32_t meta_before = ls_stats()->meta_writes;
    ls_set_in_flight(true);
    ls_set_session_utc(1794540000u);
    write_records(sid2, 0, 8000);
    run(10000);
    CHECK(ls_stats()->meta_writes == meta_before, "no metadata writes in flight");
    CHECK(!ls_delete(sid), "no deleting in flight");
    ls_set_in_flight(false);
    run(100);
    CHECK(ls_stats()->meta_writes > meta_before, "saved after landing");
    boot();
    const ls_session_t *s = ls_session_by_id(sid2);
    CHECK(s && (s->flags & LS_FLIGHT) && (s->flags & LS_KEPT) && s->utc_start == 1794540000u, "flight session flags and date");
}

static void test_ring_overflow_and_management(void) {
    sim_reset();
    boot();
    format_chip();
    CHECK(ls_start_session() != 0, "session");
    uint8_t p[200] = { 0 };
    int accepted = 0;
    for (int i = 0; i < 400; i++) accepted += ls_write_record(0x03, p, 200, sim_now_us());
    CHECK(accepted < 400 && ls_stats()->records_dropped == (uint32_t)(400 - accepted), "RAM buffer full: dropped %u", ls_stats()->records_dropped);
    CHECK(ls_close_session(1000000000u), "close");

    // Slots: 64 sessions max; reclaim frees bench ones, kept ones stay.
    for (int i = 0; i < 70; i++) {
        ls_reclaim(4);
        uint32_t s = ls_start_session();
        if (i < 2) ls_mark_flight();
        write_records(s, 0, 50);
        ls_close_session(1000000000u);
    }
    CHECK(ls_session_count() <= (int)LS_MAX_SESSIONS - 1, "slots stay available: %d", ls_session_count());
    int kept = 0;
    for (int i = 0; i < ls_session_count(); i++) kept += (ls_session_by_index(i)->flags & LS_KEPT) != 0;
    CHECK(kept == 2, "kept flights stay: %d", kept);
    int deleted = ls_delete_unkept();
    CHECK(ls_session_count() == 2 && deleted > 0, "LOG DELETE BENCH leaves the flights");
    uint32_t first = ls_session_by_index(0)->id;
    CHECK(ls_keep(first, false) && ls_delete(first) && ls_session_count() == 1, "unkeep + delete");
    run(100);   // the firmware's log_task saves it within a pass
    boot();
    CHECK(ls_session_count() == 1, "after reboot");
}

// ---------------------------------------------------------------- golden file

static void put(uint8_t type, const uint8_t *buf, int n, uint64_t t) {
    CHECK(n > 0 && ls_write_record(type, buf, (uint8_t)n, t), "golden record %u", type);
}

static void test_golden_file(void) {
    sim_reset();
    boot();
    format_chip();
    uint32_t sid = ls_start_session();
    uint8_t b[256];
    uint64_t t = 5000000;
    lg_session_t se = { .session_id = sid, .fw_version = 0x0004, .boot_count = 42, .vehicle_id = 1,
                        .device_type = 1, .flash_clock_khz = 31250 };
    memcpy(se.callsign, "N0CALL", 6);
    put(LG_MSG_SESSION, b, lg_session_encode(&se, b, sizeof b), t);
    lg_time_t ti = { .unix_time = 1794543858u };
    put(LG_MSG_TIME, b, lg_time_encode(&ti, b, sizeof b), t + 1000);
    for (int i = 0; i < 300; i++) {
        uint64_t ts = t + 2000 + (uint64_t)i * 2040;
        lg_imu_t im = { .accel_x = (int16_t)(40 + i), .accel_y = -7, .accel_z = -1003, .mag_x = 300, .mag_y = -16,
                        .mag_z = 900, .gyro_x = 9, .gyro_y = -9, .gyro_z = (int16_t)i, .temperature = 35, .calib = 0x3F };
        put(LG_MSG_IMU, b, lg_imu_encode(&im, b, sizeof b), ts);
        if (i % 10 == 0) {
            lg_baro_t ba = { .pressure = 84126 + i, .temperature = 3610, .altitude = -11 + i };
            put(LG_MSG_BARO, b, lg_baro_encode(&ba, b, sizeof b), ts + 500);
        }
        if (i % 25 == 0) {
            lg_battery_t bt = { .voltage = 7412 };
            put(LG_MSG_BATTERY, b, lg_battery_encode(&bt, b, sizeof b), ts + 700);
        }
        if (i % 100 == 0) {
            lg_gps_t g = { .lat = 123456789, .lon = -456789012, .alt = 158070, .unix_time = 1794543858u + (uint32_t)i / 100, .fix = 1, .sats = 9 };
            put(LG_MSG_GPS, b, lg_gps_encode(&g, b, sizeof b), ts + 900);
        }
    }
    const char *line = "FAULT,5612345,128,1";
    lg_text_t tx = { .text_len = (uint8_t)strlen(line) };
    memcpy(tx.text, line, strlen(line));
    put(LG_MSG_TEXT, b, lg_text_encode(&tx, b, sizeof b), t + 700000);
    lg_pad_t pd = { .pressure = 84125, .gps_alt = INT32_MIN };
    put(LG_MSG_PAD, b, lg_pad_encode(&pd, b, sizeof b), t + 800000);
    CHECK(ls_close_session(1000000000u), "golden close");

    const ls_session_t *s = ls_session_by_id(sid);
    uint32_t pages = s->pages;
    size_t size = (size_t)pages * NAND_PAGE_SIZE;
    uint8_t *file = malloc(size);
    for (uint32_t fp = 0; fp < pages; fp++) {
        uint32_t phys;
        CHECK(ls_session_page(s, fp, &phys), "golden map");
        memcpy(file + (size_t)fp * NAND_PAGE_SIZE, sim_page(phys), NAND_PAGE_SIZE);
    }
    const char *path = "../vectors/log_session.bin";
    if (getenv("UPDATE_VECTORS")) {
        FILE *f = fopen(path, "wb");
        CHECK(f && fwrite(file, 1, size, f) == size, "write %s", path);
        if (f) fclose(f);
        printf("test_log_store: wrote %s (%u pages)\n", path, pages);
    } else {
        FILE *f = fopen(path, "rb");
        uint8_t *want = malloc(size + 1);
        size_t got = f ? fread(want, 1, size + 1, f) : 0;
        if (f) fclose(f);
        CHECK(got == size && memcmp(want, file, size) == 0,
              "%s differs from what the firmware writes now (UPDATE_VECTORS=1 make -C tests/host to regenerate)", path);
        free(want);
    }
    free(file);
}

int main(void) {
    test_unformatted();
    test_format_and_bad_blocks();
    test_session_roundtrip();
    test_power_cut_unclosed();
    test_torn_page();
    test_torn_metadata();
    test_program_and_erase_failures();
    test_ring_recycling();
    test_meta_journal_and_flight();
    test_ring_overflow_and_management();
    test_golden_file();
    if (failures) {
        printf("test_log_store: %d FAILED\n", failures);
        return 1;
    }
    printf("test_log_store: all passed\n");
    return 0;
}
