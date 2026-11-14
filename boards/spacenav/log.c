// Flight log, firmware side - see log.h. Storage is in log_store.c.

#include "log.h"
#include "log_store.h"
#include "flash_driver.h"
#include "health.h"
#include "cdc_device.h"
#include "msc_device.h"

#include "pico/stdlib.h"

#include <stdio.h>
#include <string.h>

#define TASK_BUDGET_US        1500u     // per main-loop pass, waiting on the chip included
#define FORMAT_BUDGET_US      8000u     // while formatting (ground only)
#define CHECK_PERIOD_US       1000000u
#define RECLAIM_PERIOD_US     10000000u
#define RECLAIM_TARGET_BLOCKS (2u * LOG_FLIGHT_RESERVE_BLOCKS)
#define STALL_US              10000000u // records waiting but nothing written for this long
#define DROP_HOLD_US          5000000u  // the fault stays this long after the last dropped record
#define REASON_REPEAT_US      30000000u
#define FORMAT_CONFIRM_US     15000000u
#define CLOSE_TIMEOUT_US      600000u

static log_phase_t phase = LOG_PHASE_IDLE;
static log_identity_t identity;
static bool identity_set = false;
static uint64_t session_started_us = 0;
static bool time_tagged = false;

static uint64_t next_check_us = 0, next_reclaim_us = 0;
static uint32_t seen_drops = 0;
static uint64_t last_drop_us = 0;
static const char *shown_reason = NULL;
static uint64_t reason_shown_us = 0;

static uint64_t format_asked_us = 0;
static bool formatting = false, restart_after_format = false;
static int format_printed = -1;

static uint64_t now_us(void) { return time_us_64(); }

static uint32_t blocks_mb(uint32_t blocks) { return blocks * (NAND_BLOCK_BYTES / 1024u) / 1024u; }

static const char *reason_text(ls_reason_t r) {
    switch (r) {
    case LS_REASON_BLANK:      return "the chip is blank";
    case LS_REASON_OLD_FORMAT: return "it holds logs in the previous firmware's format";
    case LS_REASON_UNREADABLE: return "its contents weren't recognised";
    default:                   return "unknown";
    }
}

// ---------------------------------------------------------------- lifecycle

void log_init(void) {
    ls_init(now_us);
    uint64_t t0 = time_us_64();
    ls_mount();
    uint32_t ms = (uint32_t)((time_us_64() - t0) / 1000u);

    if (ls_state() == LS_READY) {
        cdc_printf("Log: %d sessions, %lu MB free of %lu MB, %lu bad blocks, flash at %lu kHz (mounted in %lu ms)\n",
                   ls_session_count(), (unsigned long)blocks_mb(ls_free_blocks()),
                   (unsigned long)blocks_mb(ls_good_data_blocks()), (unsigned long)ls_bad_block_count(),
                   (unsigned long)(flash_clock_hz() / 1000u), (unsigned long)ms);
    } else {
        cdc_printf("Log: NOT RECORDING - the flash isn't formatted for this firmware (%s).\n"
                   "     Copy off anything you need first, then type LOG FORMAT (erases the whole chip).\n",
                   reason_text(ls_unformatted_reason()));
        // Raised now, before the power-on report, so the "ready" chime is
        // withheld. In CONFIG mode (logging off on purpose) it clears again.
        health_report_fault(FAULT_LOG_NOT_RECORDING);
    }
}

void log_start_new_session(const log_identity_t *id) {
    if (id) { identity = *id; identity_set = true; }
    if (ls_state() != LS_READY || ls_session_open()) return;

    int recycled = ls_reclaim(RECLAIM_TARGET_BLOCKS);
    if (recycled) cdc_printf("Log: recycled %d old bench session%s to make room\n", recycled, recycled == 1 ? "" : "s");

    uint32_t sid = ls_start_session();
    if (!sid) {
        cdc_printf("Log: NOT RECORDING - no free session slot (all %u are kept flights). Delete or LOG UNKEEP some.\n",
                   (unsigned)LS_MAX_SESSIONS);
        return;
    }
    session_started_us = time_us_64();
    time_tagged = false;
    seen_drops = ls_stats()->records_dropped;

    lg_session_t s = { .session_id = sid, .flash_clock_khz = flash_clock_hz() / 1000u };
    if (identity_set) {
        s.fw_version = identity.fw_version;
        s.boot_count = identity.boot_count;
        s.vehicle_id = identity.vehicle_id;
        s.device_type = identity.device_type;
        memcpy(s.callsign, identity.callsign, sizeof s.callsign);
    }
    LOG_RECORD(SESSION, session, &s, session_started_us);
    cdc_printf("Log: session %lu started\n", (unsigned long)sid);
}

int log_flush(void) {
    if (!ls_session_open()) return -1;
    uint32_t sid = ls_current_session_id();
    bool ok = ls_close_session(CLOSE_TIMEOUT_US);
    cdc_printf("Log: session %lu closed%s\n", (unsigned long)sid, ok ? "" : " (some data may not have been written)");
    return ok ? 0 : -1;
}

void log_set_phase(log_phase_t p) {
    if (p == LOG_PHASE_ARMED && phase != LOG_PHASE_ARMED) ls_mark_flight();
    ls_set_in_flight(p == LOG_PHASE_FLIGHT);
    phase = p;
}

bool log_is_ready(void)  { return ls_state() == LS_READY; }
bool log_is_active(void) { return ls_session_open(); }

// ---------------------------------------------------------------- records

bool log_write(uint8_t type, const void *payload, size_t len, uint64_t time_us) {
    if (len > LS_MAX_RECORD) return false;
    return ls_write_record(type, payload, (uint8_t)len, time_us);
}

bool log_text(const char *line, size_t len) {
    if (!ls_session_open()) return false;
    while (len && (line[len - 1] == '\n' || line[len - 1] == '\r')) len--;
    lg_text_t t;
    if (len > sizeof t.text) len = sizeof t.text;
    t.text_len = (uint8_t)len;
    memcpy(t.text, line, len);
    uint8_t buf[LG_TEXT_MAX_SIZE];
    int n = lg_text_encode(&t, buf, sizeof buf);
    return n > 0 && log_write(LG_MSG_TEXT, buf, (size_t)n, time_us_64());
}

void log_tag_session_utc(uint32_t gps_unix_time, uint64_t gps_reading_time_us) {
    if (!ls_session_open() || time_tagged || gps_unix_time == 0) return;
    uint64_t since_start = gps_reading_time_us > session_started_us ? gps_reading_time_us - session_started_us : 0;
    ls_set_session_utc(gps_unix_time - (uint32_t)(since_start / 1000000u));
    lg_time_t r = { .unix_time = gps_unix_time };
    LOG_RECORD(TIME, time, &r, gps_reading_time_us);
    time_tagged = true;
}

// ---------------------------------------------------------------- health

static void check_health(uint64_t now) {
    const char *why = NULL;
    const ls_stats_t *st = ls_stats();

    if (st->records_dropped != seen_drops) { seen_drops = st->records_dropped; last_drop_us = now; }

    if (phase != LOG_PHASE_IDLE) {
        if (ls_state() == LS_UNFORMATTED)      why = "the flash isn't formatted for this firmware: type LOG FORMAT";
        else if (ls_state() == LS_FORMATTING)  why = "the flash is being formatted";
        else if (ls_state() != LS_READY)       why = "the log couldn't be read";
        else if (!ls_session_open())           why = "no session is open (no free session slot? see LOG LIST)";
        else if (last_drop_us && now - last_drop_us < DROP_HOLD_US)
                                               why = "records are being dropped: the flash can't keep up, or it's full";
        else {
            uint64_t last = st->last_page_us > session_started_us ? st->last_page_us : session_started_us;
            if (!ls_idle() && now - last > STALL_US) why = "nothing has reached the flash for 10 s";
        }
    }

    if (why) health_report_fault(FAULT_LOG_NOT_RECORDING);
    else health_clear_fault(FAULT_LOG_NOT_RECORDING);

    if (why && (why != shown_reason || now - reason_shown_us >= REASON_REPEAT_US)) {
        cdc_printf("Log: NOT RECORDING - %s\n", why);
        reason_shown_us = now;
    }
    if (!why && shown_reason) cdc_printf("Log: recording again\n");
    shown_reason = why;

    if (ls_state() == LS_READY) {
        bool ground = phase == LOG_PHASE_IDLE || phase == LOG_PHASE_GROUND;
        uint32_t avail = ls_free_blocks() + (ground ? ls_reclaimable_blocks() : 0);
        if (avail < LOG_FLIGHT_RESERVE_BLOCKS) health_report_fault(FAULT_LOG_SPACE_FULL);
        else health_clear_fault(FAULT_LOG_SPACE_FULL);
        if (avail < 2u * LOG_FLIGHT_RESERVE_BLOCKS) health_report_fault(FAULT_LOG_SPACE_LOW);
        else health_clear_fault(FAULT_LOG_SPACE_LOW);
    } else {
        health_clear_fault(FAULT_LOG_SPACE_FULL);
        health_clear_fault(FAULT_LOG_SPACE_LOW);
    }
}

void log_task(void) {
    ls_task(formatting ? FORMAT_BUDGET_US : TASK_BUDGET_US);
    uint64_t now = time_us_64();

    if (formatting) {
        int p = ls_format_progress();
        if (p >= 0 && p / 10 != format_printed) {
            format_printed = p / 10;
            cdc_printf("Log: formatting... %d%%\n", p);
        }
        if (ls_state() == LS_READY && ls_idle()) {
            formatting = false;
            cdc_printf("Log: format done - %lu MB, %lu bad blocks\n",
                       (unsigned long)blocks_mb(ls_good_data_blocks()), (unsigned long)ls_bad_block_count());
            msc_device_media_changed();
            if (restart_after_format && phase == LOG_PHASE_GROUND) log_start_new_session(NULL);
            restart_after_format = false;
        }
    }

    if (now >= next_check_us) {
        next_check_us = now + CHECK_PERIOD_US;
        check_health(now);
    }
    if (phase == LOG_PHASE_GROUND && !formatting && now >= next_reclaim_us) {
        next_reclaim_us = now + RECLAIM_PERIOD_US;
        int n = ls_reclaim(RECLAIM_TARGET_BLOCKS);
        if (n) cdc_printf("Log: recycled %d old bench session%s\n", n, n == 1 ? "" : "s");
    }
}

uint8_t log_free_pct(void) {
    if (ls_state() != LS_READY) return 255;
    uint32_t good = ls_good_data_blocks();
    if (!good) return 0;
    bool ground = phase == LOG_PHASE_IDLE || phase == LOG_PHASE_GROUND;
    uint32_t avail = ls_free_blocks() + (ground ? ls_reclaimable_blocks() : 0);
    return (uint8_t)((uint64_t)avail * 100u / good);
}

// ---------------------------------------------------------------- console

static void format_utc(uint32_t t, char *out, size_t cap) {
    if (t == 0xFFFFFFFFu || t == 0) { snprintf(out, cap, "-"); return; }
    uint32_t days = t / 86400u, secs = t % 86400u;
    // Civil date from days since 1970 (Howard Hinnant's algorithm).
    uint32_t z = days + 719468u, era = z / 146097u, doe = z - era * 146097u;
    uint32_t yoe = (doe - doe / 1460u + doe / 36524u - doe / 146096u) / 365u;
    uint32_t doy = doe - (365u * yoe + yoe / 4u - yoe / 100u), mp = (5u * doy + 2u) / 153u;
    uint32_t d = doy - (153u * mp + 2u) / 5u + 1u, m = mp < 10u ? mp + 3u : mp - 9u;
    uint32_t y = yoe + era * 400u + (m <= 2u);
    snprintf(out, cap, "%04lu-%02lu-%02lu %02lu:%02lu", (unsigned long)y, (unsigned long)m, (unsigned long)d,
             (unsigned long)(secs / 3600u), (unsigned long)(secs / 60u % 60u));
}

static void format_duration(uint32_t s, char *out, size_t cap) {
    if (s == 0xFFFFFFFFu) snprintf(out, cap, "-");
    else if (s >= 3600u) snprintf(out, cap, "%luh%02lum", (unsigned long)(s / 3600u), (unsigned long)(s / 60u % 60u));
    else snprintf(out, cap, "%lum%02lus", (unsigned long)(s / 60u), (unsigned long)(s % 60u));
}

void log_print_status(void) {
    const ls_stats_t *st = ls_stats();
    switch (ls_state()) {
    case LS_READY:       cdc_printf("Log: ready\n"); break;
    case LS_FORMATTING:  cdc_printf("Log: formatting (%d%%)\n", ls_format_progress()); break;
    case LS_UNFORMATTED: cdc_printf("Log: not formatted for this firmware (%s) - LOG FORMAT\n", reason_text(ls_unformatted_reason())); break;
    default:             cdc_printf("Log: not mounted\n"); break;
    }
    if (ls_session_open()) {
        const ls_session_t *s = ls_session_by_id(ls_current_session_id());
        cdc_printf("  recording session %lu: %lu kB in %lu pages%s\n", (unsigned long)s->id,
                   (unsigned long)(s->pages * 2u), (unsigned long)s->pages, (s->flags & LS_FLIGHT) ? ", flight (kept)" : "");
    } else {
        cdc_printf("  not recording\n");
    }
    if (ls_state() == LS_READY) {
        cdc_printf("  %d sessions; %lu MB free, %lu MB more in recyclable bench sessions, %lu MB total; %lu bad blocks\n",
                   ls_session_count(), (unsigned long)blocks_mb(ls_free_blocks()),
                   (unsigned long)blocks_mb(ls_reclaimable_blocks()), (unsigned long)blocks_mb(ls_good_data_blocks()),
                   (unsigned long)ls_bad_block_count());
        cdc_printf("  a flight needs %lu MB free (arming is refused below that)\n",
                   (unsigned long)blocks_mb(LOG_FLIGHT_RESERVE_BLOCKS));
    }
    cdc_printf("  this boot: %lu records (%lu dropped), %lu pages written, %lu program / %lu erase failures, "
               "%lu metadata writes, buffer peak %lu of %lu bytes\n",
               (unsigned long)st->records, (unsigned long)st->records_dropped, (unsigned long)st->pages_written,
               (unsigned long)st->program_failures, (unsigned long)st->erase_failures, (unsigned long)st->meta_writes,
               (unsigned long)st->ring_high_water, (unsigned long)LS_RING_BYTES);
    uint32_t reads, busy, failed;
    msc_device_stats(&reads, &busy, &failed);
    cdc_printf("  flash SPI clock %lu kHz, %lu DMA timeouts; USB drive: %lu sector reads, %lu retried (flash busy), %lu failed\n",
               (unsigned long)(flash_clock_hz() / 1000u), (unsigned long)flash_dma_timeouts(),
               (unsigned long)reads, (unsigned long)busy, (unsigned long)failed);
}

void log_print_list(void) {
    if (ls_state() != LS_READY) { log_print_status(); return; }
    int n = ls_session_count();
    if (n == 0) { cdc_printf("No sessions\n"); return; }
    cdc_printf("   Id  Kind     Size      Length   Started (UTC)     Notes\n");
    for (int i = 0; i < n; i++) {
        const ls_session_t *s = ls_session_by_index(i);
        if (!s) break;
        char start[24], len[16];
        format_utc(s->utc_start, start, sizeof start);
        format_duration(s->duration_s, len, sizeof len);
        uint32_t kb = s->pages * 2u;
        cdc_printf("%5lu  %-7s %6lu %s  %7s  %-16s  %s%s%s\n", (unsigned long)s->id,
                   (s->flags & LS_FLIGHT) ? "flight" : "bench",
                   (unsigned long)(kb >= 10240u ? kb / 1024u : kb), kb >= 10240u ? "MB" : "kB",
                   len, start,
                   (s->flags & LS_KEPT) ? "kept " : "",
                   (s->id == ls_current_session_id()) ? "recording " : "",
                   (s->flags & LS_RECOVERED) ? "recovered" : "");
    }
    cdc_printf("Bench sessions are recycled automatically when space runs low; kept ones never are.\n");
}

void log_cmd_delete(uint32_t id) {
    if (id == ls_current_session_id()) { cdc_printf("Session %lu is being recorded - it can't be deleted now\n", (unsigned long)id); return; }
    if (!ls_session_by_id(id)) { cdc_printf("No session %lu (see LOG LIST)\n", (unsigned long)id); return; }
    if (ls_delete(id)) { cdc_printf("Deleted session %lu\n", (unsigned long)id); msc_device_media_changed(); }
    else cdc_printf("Can't delete now\n");
}

void log_cmd_delete_unkept(void) {
    int n = ls_delete_unkept();
    cdc_printf("Deleted %d session%s that weren't kept\n", n, n == 1 ? "" : "s");
    if (n) msc_device_media_changed();
}

void log_cmd_keep(uint32_t id, bool keep) {
    if (ls_keep(id, keep)) cdc_printf("Session %lu is %s\n", (unsigned long)id, keep ? "kept" : "no longer kept (it can be recycled)");
    else cdc_printf("No session %lu (see LOG LIST), or not now\n", (unsigned long)id);
}

void log_cmd_format(bool confirm) {
    uint64_t now = time_us_64();
    if (!confirm) {
        format_asked_us = now;
        cdc_printf("LOG FORMAT erases the WHOLE flash: every session (%d), kept flights included. It can't be undone.\n"
                   "Type LOG FORMAT CONFIRM within 15 s to go ahead.\n",
                   ls_state() == LS_READY ? ls_session_count() : 0);
        return;
    }
    if (!format_asked_us || now - format_asked_us > FORMAT_CONFIRM_US) {
        cdc_printf("Type LOG FORMAT first, then LOG FORMAT CONFIRM within 15 s\n");
        return;
    }
    format_asked_us = 0;
    restart_after_format = ls_session_open();
    if (ls_session_open()) ls_close_session(CLOSE_TIMEOUT_US);
    if (!ls_format_start()) { cdc_printf("Can't format now\n"); return; }
    formatting = true;
    format_printed = -1;
    msc_device_media_changed();
    cdc_printf("Log: formatting the flash (about 10-40 s)...\n");
}

void log_cmd_bustest(void) {
    uint8_t w[4] = { 0xFF, 0xFF, 0xFF, 0xFF };
    if (ls_state() != LS_READY) {
        // Unformatted: make sure the test block holds nothing first.
        nand_read(LS_TEST_BLOCK * NAND_PAGES_PER_BLOCK, 0, w, 4);
        if (w[0] != 0xFF || w[1] != 0xFF || w[2] != 0xFF || w[3] != 0xFF) {
            cdc_printf("Bus test: block %lu holds data and the flash isn't formatted - LOG FORMAT first\n",
                       (unsigned long)LS_TEST_BLOCK);
            return;
        }
    }
    ls_wait_op(100000u);
    flash_bus_test_t r = flash_bus_test(LS_TEST_BLOCK, NAND_PAGES_PER_BLOCK);
    cdc_printf("Bus test at %lu kHz on block %lu: %s, %lu bad bytes of %lu; write %lu kB/s, read %lu kB/s\n",
               (unsigned long)(flash_clock_hz() / 1000u), (unsigned long)LS_TEST_BLOCK,
               r.ok ? "PASS" : "FAIL", (unsigned long)r.bad_bytes,
               (unsigned long)(NAND_PAGES_PER_BLOCK * NAND_PAGE_SIZE),
               (unsigned long)r.write_kbps, (unsigned long)r.read_kbps);
}
