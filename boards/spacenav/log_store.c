// Circular flight-log storage on NAND - see log_store.h for the layout and
// the rules. Single-threaded: everything here runs on the core that calls
// ls_task(), except ls_session_page() / the session getters, which the USB
// drive calls from the other core while no destructive operation runs.

#include "log_store.h"
#include "crc32.h"

#include <string.h>

// ---------------------------------------------------------------- on-flash formats

// Data page header (little-endian), LS_PAGE_HDR_SIZE bytes:
//   0 magic  4 session_id  8 seq  12 len (u16)  14 flags (u16)
//  16 t0_us (u64)  24 dt_last_us (i32)  28 payload_crc  32 reserved  36 hdr_crc
#define PH_MAGIC     0
#define PH_SESSION   4
#define PH_SEQ       8
#define PH_LEN       12
#define PH_T0        16
#define PH_DT_LAST   24
#define PH_PCRC      28
#define PH_HCRC      36

// Metadata record (one page):
//   0 magic  4 version (u16)  6 session count (u16)  8 seq  12 next_session_id
//  16 bad count (u16)  18 reserved (u16)  20 reserved
//  24 sessions: LS_MAX_SESSIONS x 24 bytes
//     (id, first_block u16, flags u16, utc_start, duration_s, pages, reserved)
//  24 + 64*24 = 1560: bad blocks, LS_MAX_BAD_BLOCKS x u16
//  2044 crc32 of bytes 0..2043
#define MH_SESSIONS   24u
#define MH_ENTRY      24u
#define MH_BAD        (MH_SESSIONS + LS_MAX_SESSIONS * MH_ENTRY)
#define MH_CRC        (NAND_PAGE_SIZE - 4u)

#define OLD_FORMAT_MAGIC 0xA7A7A7A7u   // the previous firmware's metadata page

#define RING_HDR 10u   // type, len, time_us (u64)

_Static_assert(MH_BAD + LS_MAX_BAD_BLOCKS * 2u <= MH_CRC, "metadata page overflow");

static inline void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static inline void put32(uint8_t *p, uint32_t v) { put16(p, (uint16_t)v); put16(p + 2, (uint16_t)(v >> 16)); }
static inline void put64(uint8_t *p, uint64_t v) { put32(p, (uint32_t)v); put32(p + 4, (uint32_t)(v >> 32)); }
static inline uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static inline uint32_t get32(const uint8_t *p) { return (uint32_t)get16(p) | ((uint32_t)get16(p + 2) << 16); }
static inline uint64_t get64(const uint8_t *p) { return (uint64_t)get32(p) | ((uint64_t)get32(p + 4) << 32); }

// ---------------------------------------------------------------- state

enum { BS_STALE = 0, BS_READY, BS_BAD, BS_RETIRED, BS_OWNED, BS_RESERVED };
// STALE: must be erased before use (deleted data, unknown contents, or just
//        "looked erased at boot" - only blocks erased during this boot count
//        as READY). RETIRED: went bad while holding a session's data; kept
//        readable, never erased again.

static uint64_t (*now_fn)(void);
static ls_state_t state = LS_UNMOUNTED;
static ls_reason_t reason = LS_REASON_NONE;

static uint8_t blk_state[NAND_BLOCK_COUNT];
static uint8_t blk_owner[NAND_BLOCK_COUNT];   // session slot, for OWNED / RETIRED
static ls_session_t sessions[LS_MAX_SESSIONS];
static uint16_t bad_list[LS_MAX_BAD_BLOCKS];
static uint16_t bad_count;
static uint32_t ready_count;
static uint16_t alloc_cursor;                 // the ring position: last block handed to a session
static uint32_t table_gen;                    // bumps on any change the USB drive cares about

static uint32_t meta_seq, next_session_id;
static uint16_t meta_blocks[2];
static int meta_nblocks, meta_active;
static uint16_t meta_next_page;
static bool meta_dirty, in_flight;

static int cur_slot = -1;
static bool cur_started;          // first block chosen and recorded in the metadata
static bool start_meta_pending;   // the metadata write recording the start is under way
static uint32_t cur_seq;
static uint16_t wp_block = 0xFFFF;
static uint16_t wp_page;
static uint64_t session_start_us;

static uint8_t ring[LS_RING_BYTES];
static uint32_t ring_head, ring_tail;         // free-running byte counters

static uint8_t pagebuf[2][NAND_PAGE_SIZE];
static uint8_t metabuf[NAND_PAGE_SIZE];
static int fill_buf;
static uint16_t fill_len;
static uint64_t fill_t0, fill_started_us;
static int32_t fill_dt_last;
static bool pending;              // pagebuf[fill_buf ^ 1] is finished, waiting to be programmed
static bool flush_req;

typedef enum { OP_NONE, OP_DATA, OP_META, OP_ERASE } op_t;
typedef enum { ER_DATA, ER_META, ER_FORMAT } erase_why_t;
static op_t op = OP_NONE;
static erase_why_t erase_why;
static uint16_t op_block;
static uint32_t fmt_block;

static ls_stats_t stats;

static uint64_t now(void) { return now_fn ? now_fn() : 0; }

// ---------------------------------------------------------------- small helpers

static bool in_data(uint32_t b) { return b >= LS_DATA_FIRST_BLOCK && b < LS_DATA_END_BLOCK; }

static uint16_t ring_next(uint32_t b) {
    b++;
    if (b >= LS_DATA_END_BLOCK || b < LS_DATA_FIRST_BLOCK) b = LS_DATA_FIRST_BLOCK;
    return (uint16_t)b;
}

static int slot_of(uint32_t id) {
    if (id == 0) return -1;
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) if (sessions[i].id == id) return i;
    return -1;
}

static bool is_bad_listed(uint32_t b) {
    for (uint16_t i = 0; i < bad_count; i++) if (bad_list[i] == b) return true;
    return false;
}

static void add_bad(uint32_t b) {
    if (!is_bad_listed(b) && bad_count < LS_MAX_BAD_BLOCKS) bad_list[bad_count++] = (uint16_t)b;
    meta_dirty = true;
}

static void mark_bad(uint32_t b, bool holds_data) {
    if (blk_state[b] == BS_READY && ready_count) ready_count--;
    blk_state[b] = holds_data ? BS_RETIRED : BS_BAD;
    add_bad(b);
    table_gen++;
}

static bool owned_by(uint32_t b, int slot) {
    return (blk_state[b] == BS_OWNED || blk_state[b] == BS_RETIRED) && blk_owner[b] == slot;
}

static void ring_read(uint32_t at, void *dst, uint32_t n) {
    uint32_t off = at % LS_RING_BYTES, first = LS_RING_BYTES - off;
    if (first > n) first = n;
    memcpy(dst, ring + off, first);
    memcpy((uint8_t *)dst + first, ring, n - first);
}

static void ring_write(uint32_t at, const void *src, uint32_t n) {
    uint32_t off = at % LS_RING_BYTES, first = LS_RING_BYTES - off;
    if (first > n) first = n;
    memcpy(ring + off, src, first);
    memcpy(ring, (const uint8_t *)src + first, n - first);
}

static bool page_header_ok(const uint8_t *h) {
    return get32(h + PH_MAGIC) == LS_PAGE_MAGIC && get32(h + PH_HCRC) == crc32_ieee(h, PH_HCRC)
        && get16(h + PH_LEN) <= LS_PAGE_PAYLOAD;
}

// ---------------------------------------------------------------- metadata

static void build_meta(uint8_t *p) {
    memset(p, 0xFF, NAND_PAGE_SIZE);
    uint16_t count = 0;
    for (uint32_t i = 0; i < LS_MAX_SESSIONS; i++) {
        const ls_session_t *s = &sessions[i];
        if (!s->id) continue;
        uint8_t *e = p + MH_SESSIONS + count * MH_ENTRY;
        put32(e, s->id); put16(e + 4, s->first_block); put16(e + 6, s->flags);
        put32(e + 8, s->utc_start); put32(e + 12, s->duration_s); put32(e + 16, s->pages);
        count++;
    }
    put32(p + 0, LS_META_MAGIC);
    put16(p + 4, LS_FORMAT_VERSION);
    put16(p + 6, count);
    put32(p + 8, ++meta_seq);
    put32(p + 12, next_session_id);
    put16(p + 16, bad_count);
    for (uint16_t i = 0; i < bad_count; i++) put16(p + MH_BAD + 2u * i, bad_list[i]);
    put32(p + MH_CRC, crc32_ieee(p, MH_CRC));
}

static bool meta_valid(const uint8_t *p) {
    return get32(p) == LS_META_MAGIC && get16(p + 4) == LS_FORMAT_VERSION
        && get16(p + 6) <= LS_MAX_SESSIONS && get16(p + 16) <= LS_MAX_BAD_BLOCKS
        && get32(p + MH_CRC) == crc32_ieee(p, MH_CRC);
}

static void parse_meta(const uint8_t *p) {
    memset(sessions, 0, sizeof sessions);
    uint16_t count = get16(p + 6);
    for (uint16_t i = 0; i < count; i++) {
        const uint8_t *e = p + MH_SESSIONS + i * MH_ENTRY;
        ls_session_t *s = &sessions[i];
        s->id = get32(e); s->first_block = get16(e + 4); s->flags = get16(e + 6);
        s->utc_start = get32(e + 8); s->duration_s = get32(e + 12); s->pages = get32(e + 16);
    }
    meta_seq = get32(p + 8);
    next_session_id = get32(p + 12);
    bad_count = get16(p + 16);
    for (uint16_t i = 0; i < bad_count; i++) bad_list[i] = get16(p + MH_BAD + 2u * i);
}

static void choose_meta_blocks(void) {
    meta_nblocks = 0;
    for (uint32_t b = LS_META_FIRST_BLOCK; b < LS_META_FIRST_BLOCK + LS_META_AREA_BLOCKS && meta_nblocks < 2; b++) {
        if (!is_bad_listed(b)) meta_blocks[meta_nblocks++] = (uint16_t)b;
    }
}

// Pages are programmed in order, so the programmed pages of a block are a
// prefix. Returns how many (0-64), by binary search on the first word.
static int programmed_pages(uint32_t block) {
    uint8_t w[4];
    nand_read(block * NAND_PAGES_PER_BLOCK, 0, w, 4);
    if (get32(w) == 0xFFFFFFFFu) return 0;
    int lo = 0, hi = (int)NAND_PAGES_PER_BLOCK;   // lo programmed, hi not
    while (hi - lo > 1) {
        int mid = (lo + hi) / 2;
        nand_read(block * NAND_PAGES_PER_BLOCK + (uint32_t)mid, 0, w, 4);
        if (get32(w) != 0xFFFFFFFFu) lo = mid; else hi = mid;
    }
    return lo + 1;
}

// ---------------------------------------------------------------- mount

static void reset_tables(void) {
    memset(blk_state, BS_STALE, sizeof blk_state);
    memset(blk_owner, 0xFF, sizeof blk_owner);
    memset(sessions, 0, sizeof sessions);
    bad_count = 0;
    ready_count = 0;
    meta_dirty = false;
    meta_seq = 0;
    next_session_id = 1;
    alloc_cursor = (uint16_t)(LS_DATA_END_BLOCK - 1u);
    cur_slot = -1;
    cur_started = start_meta_pending = false;
    wp_block = 0xFFFF;
    ring_head = ring_tail = 0;
    fill_len = 0;
    pending = flush_req = false;
    table_gen++;
}

static void mark_reserved(void) {
    for (uint32_t b = LS_META_FIRST_BLOCK; b < LS_META_FIRST_BLOCK + LS_META_AREA_BLOCKS; b++)
        blk_state[b] = is_bad_listed(b) ? BS_BAD : BS_RESERVED;
    blk_state[LS_TEST_BLOCK] = is_bad_listed(LS_TEST_BLOCK) ? BS_BAD : BS_RESERVED;
}

// Ring order from the session's first block: its blocks, in write order.
static int last_block_of(int slot) {
    const ls_session_t *s = &sessions[slot];
    uint32_t b = in_data(s->first_block) ? s->first_block : LS_DATA_FIRST_BLOCK;
    int last = -1;
    for (uint32_t n = 0; n < LS_DATA_BLOCKS; n++, b = ring_next(b)) if (owned_by(b, slot)) last = (int)b;
    return last;
}

static void recover_session(int slot) {
    ls_session_t *s = &sessions[slot];
    uint8_t h[LS_PAGE_HDR_SIZE];
    int last = last_block_of(slot);
    if (last < 0) return;

    // The last programmed page may be torn by the power cut: its header can
    // be intact while its data isn't, so check the payload CRC too.
    int n = programmed_pages((uint32_t)last);
    int valid = -1;
    for (int p = n - 1; p >= 0 && p >= n - 4; p--) {
        uint8_t *pg = pagebuf[0];
        if (nand_read((uint32_t)last * NAND_PAGES_PER_BLOCK + (uint32_t)p, 0, pg, NAND_PAGE_SIZE) != NAND_OK) continue;
        if (!page_header_ok(pg) || get32(pg + PH_SESSION) != s->id) continue;
        if (get32(pg + PH_PCRC) != crc32_ieee(pg + LS_PAGE_HDR_SIZE, get16(pg + PH_LEN))) continue;
        memcpy(h, pg, sizeof h);
        valid = p;
        break;
    }
    s->pages = (s->blocks - 1u) * NAND_PAGES_PER_BLOCK + (uint32_t)(valid + 1);

    if (valid >= 0) {
        uint64_t t_last = get64(h + PH_T0) + (uint64_t)(int64_t)(int32_t)get32(h + PH_DT_LAST);
        if (in_data(s->first_block)) {
            nand_read((uint32_t)s->first_block * NAND_PAGES_PER_BLOCK, 0, h, sizeof h);
            if (page_header_ok(h) && get32(h + PH_SESSION) == s->id && t_last > get64(h + PH_T0)) {
                s->duration_s = (uint32_t)((t_last - get64(h + PH_T0)) / 1000000u);
            }
        }
    }
    s->flags |= LS_CLOSED | LS_RECOVERED;
    meta_dirty = true;
}

void ls_init(uint64_t (*now_us)(void)) {
    now_fn = now_us;
}

void ls_mount(void) {
    reset_tables();
    state = LS_UNMOUNTED;
    reason = LS_REASON_NONE;
    nand_lock();

    // 1. The newest valid metadata record in the metadata area.
    int best_block = -1, written[LS_META_AREA_BLOCKS] = { 0 };
    uint32_t best_seq = 0;
    for (uint32_t b = 0; b < LS_META_AREA_BLOCKS; b++) {
        uint32_t blk = LS_META_FIRST_BLOCK + b;
        written[b] = programmed_pages(blk);
        for (int p = written[b] - 1; p >= 0 && p >= written[b] - 4; p--) {
            if (nand_read(blk * NAND_PAGES_PER_BLOCK + (uint32_t)p, 0, pagebuf[0], NAND_PAGE_SIZE) == NAND_FAIL) continue;
            if (!meta_valid(pagebuf[0])) continue;
            if (best_block < 0 || get32(pagebuf[0] + 8) > best_seq) {
                best_seq = get32(pagebuf[0] + 8);
                best_block = (int)blk;
                memcpy(metabuf, pagebuf[0], NAND_PAGE_SIZE);
            }
            break;
        }
    }

    if (best_block < 0) {
        uint8_t w[4];
        nand_read(0, 0, w, 4);
        reason = get32(w) == OLD_FORMAT_MAGIC ? LS_REASON_OLD_FORMAT
               : (written[0] == 0 && written[1] == 0) ? LS_REASON_BLANK : LS_REASON_UNREADABLE;
        state = LS_UNFORMATTED;
        nand_unlock();
        return;
    }

    parse_meta(metabuf);
    choose_meta_blocks();
    meta_active = (meta_nblocks > 1 && meta_blocks[1] == best_block) ? 1 : 0;
    if (meta_blocks[meta_active] != best_block) { meta_blocks[meta_active] = (uint16_t)best_block; }
    meta_next_page = (uint16_t)written[best_block - (int)LS_META_FIRST_BLOCK];
    mark_reserved();
    for (uint16_t i = 0; i < bad_count; i++) if (in_data(bad_list[i])) blk_state[bad_list[i]] = BS_BAD;

    // 2. Every data block's first page says which session owns it.
    uint32_t newest_id = 0, newest_seq = 0;
    bool any = false;
    uint8_t h[LS_PAGE_HDR_SIZE];
    for (uint32_t b = LS_DATA_FIRST_BLOCK; b < LS_DATA_END_BLOCK; b++) {
        nand_status_t st = nand_read(b * NAND_PAGES_PER_BLOCK, 0, h, sizeof h);
        int slot = (st == NAND_OK && page_header_ok(h)) ? slot_of(get32(h + PH_SESSION)) : -1;
        if (blk_state[b] == BS_BAD) {
            if (slot >= 0) { blk_state[b] = BS_RETIRED; blk_owner[b] = (uint8_t)slot; sessions[slot].blocks++; }
            continue;
        }
        if (slot < 0) continue;   // stays STALE
        blk_state[b] = BS_OWNED;
        blk_owner[b] = (uint8_t)slot;
        sessions[slot].blocks++;
        uint32_t id = get32(h + PH_SESSION), seq = get32(h + PH_SEQ);
        if (!any || id > newest_id || (id == newest_id && seq >= newest_seq)) {
            newest_id = id; newest_seq = seq; alloc_cursor = (uint16_t)b; any = true;
        }
    }

    // 3. Sessions that weren't closed get their end from the scan; empty ones go.
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) {
        if (!sessions[i].id) continue;
        if (sessions[i].blocks == 0) { sessions[i].id = 0; meta_dirty = true; continue; }
        if (!(sessions[i].flags & LS_CLOSED)) recover_session(i);
        if (next_session_id <= sessions[i].id) next_session_id = sessions[i].id + 1;
    }

    state = LS_READY;
    table_gen++;
    nand_unlock();
}

ls_state_t ls_state(void) { return state; }
ls_reason_t ls_unformatted_reason(void) { return reason; }

// ---------------------------------------------------------------- page assembly

static void finish_page(void) {
    uint8_t *p = pagebuf[fill_buf];
    put32(p + PH_MAGIC, LS_PAGE_MAGIC);
    put32(p + PH_SESSION, sessions[cur_slot].id);
    put32(p + PH_SEQ, cur_seq++);
    put16(p + PH_LEN, fill_len);
    put16(p + 14, 0);
    put64(p + PH_T0, fill_t0);
    put32(p + PH_DT_LAST, (uint32_t)fill_dt_last);
    put32(p + PH_PCRC, crc32_ieee(p + LS_PAGE_HDR_SIZE, fill_len));
    put32(p + 32, 0xFFFFFFFFu);
    put32(p + PH_HCRC, crc32_ieee(p, PH_HCRC));
    memset(p + LS_PAGE_HDR_SIZE + fill_len, 0xFF, LS_PAGE_PAYLOAD - fill_len);
    pending = true;
    fill_buf ^= 1;
    fill_len = 0;
}

// Moves records from the RAM buffer into the page being filled; finishes it
// when the next record doesn't fit, when it's old, or on a flush.
static void assemble(void) {
    if (cur_slot < 0) return;
    for (;;) {
        uint32_t head = __atomic_load_n(&ring_head, __ATOMIC_ACQUIRE);
        bool must_finish = false;
        if (ring_tail != head) {
            uint8_t rh[RING_HDR];
            ring_read(ring_tail, rh, RING_HDR);
            uint8_t len = rh[1];
            uint64_t t = get64(rh + 2);
            int64_t dt = fill_len ? (int64_t)(t - fill_t0) : 0;
            bool fits = fill_len + LS_RECORD_HDR_SIZE + len <= LS_PAGE_PAYLOAD
                     && dt > INT32_MIN / 2 && dt < INT32_MAX / 2;
            if (fits) {
                if (fill_len == 0) { fill_t0 = t; fill_started_us = now(); fill_dt_last = 0; dt = 0; }
                uint8_t *dst = pagebuf[fill_buf] + LS_PAGE_HDR_SIZE + fill_len;
                dst[0] = rh[0];
                dst[1] = len;
                put32(dst + 2, (uint32_t)(int32_t)dt);
                ring_read(ring_tail + RING_HDR, dst + LS_RECORD_HDR_SIZE, len);
                fill_len = (uint16_t)(fill_len + LS_RECORD_HDR_SIZE + len);
                if ((int32_t)dt > fill_dt_last) fill_dt_last = (int32_t)dt;
                __atomic_store_n(&ring_tail, ring_tail + RING_HDR + len, __ATOMIC_RELEASE);
                continue;
            }
            must_finish = true;   // full
        }
        if (fill_len && (flush_req || now() - fill_started_us >= LS_PAGE_MAX_AGE_US)) must_finish = true;
        if (!must_finish || fill_len == 0 || pending) return;
        finish_page();
    }
}

bool ls_write_record(uint8_t type, const void *payload, uint8_t len, uint64_t time_us) {
    if (cur_slot < 0) return false;
    uint32_t tail = __atomic_load_n(&ring_tail, __ATOMIC_ACQUIRE);
    uint32_t used = ring_head - tail, need = RING_HDR + len;
    if (LS_RING_BYTES - used < need) {
        stats.records_dropped++;
        return false;
    }
    uint8_t rh[RING_HDR];
    rh[0] = type;
    rh[1] = len;
    put64(rh + 2, time_us);
    ring_write(ring_head, rh, RING_HDR);
    ring_write(ring_head + RING_HDR, payload, len);
    __atomic_store_n(&ring_head, ring_head + need, __ATOMIC_RELEASE);
    stats.records++;
    stats.last_record_us = now();
    if (used + need > stats.ring_high_water) stats.ring_high_water = used + need;
    return true;
}

// ---------------------------------------------------------------- flash operations

static bool start_program(uint32_t page, const uint8_t *buf, op_t kind) {
    if (!nand_try_lock()) return false;
    if (nand_program_start(page, buf) != NAND_OK) {
        nand_unlock();
        return false;
    }
    op = kind;
    op_block = (uint16_t)(page / NAND_PAGES_PER_BLOCK);
    return true;
}

static bool start_erase(uint32_t block, erase_why_t why) {
    if (!nand_try_lock()) return false;
    if (nand_erase_start(block) != NAND_OK) {
        nand_unlock();
        return false;
    }
    op = OP_ERASE;
    erase_why = why;
    op_block = (uint16_t)block;
    return true;
}

static void complete_op(nand_status_t st) {
    bool ok = (st == NAND_OK);
    switch (op) {
    case OP_DATA:
        if (ok) {
            pending = false;
            wp_page++;
            stats.pages_written++;
            stats.last_page_us = now();
            sessions[cur_slot].pages++;
        } else {
            // Retire the block (its earlier pages stay readable) and write the
            // same page again at the start of the next one.
            stats.program_failures++;
            mark_bad(op_block, true);
            wp_page = NAND_PAGES_PER_BLOCK;
        }
        break;
    case OP_META:
        if (ok) {
            meta_next_page++;
            stats.meta_writes++;
            if (start_meta_pending) { start_meta_pending = false; cur_started = true; }
        } else {
            meta_dirty = true;
            meta_next_page = NAND_PAGES_PER_BLOCK;   // move to the other block
        }
        break;
    case OP_ERASE:
        if (erase_why == ER_META) {
            if (ok) { meta_active ^= 1; meta_next_page = 0; }
            else { stats.erase_failures++; }
        } else if (ok) {
            if (in_data(op_block)) { blk_state[op_block] = BS_READY; ready_count++; }
            else blk_state[op_block] = BS_RESERVED;
        } else {
            stats.erase_failures++;
            mark_bad(op_block, false);
        }
        if (erase_why == ER_FORMAT) fmt_block++;
        break;
    case OP_NONE:
        break;
    }
    op = OP_NONE;
    nand_unlock();
}

static int find_ahead(uint8_t want) {
    uint32_t b = alloc_cursor;
    for (uint32_t n = 0; n < LS_DATA_BLOCKS; n++) {
        b = ring_next(b);
        if (blk_state[b] == want) return (int)b;
    }
    return -1;
}

// Hands the next erased block to the open session. -1 if none is ready yet.
static int take_block(void) {
    int b = find_ahead(BS_READY);
    if (b < 0) return -1;
    blk_state[b] = BS_OWNED;
    blk_owner[b] = (uint8_t)cur_slot;
    ready_count--;
    sessions[cur_slot].blocks++;
    alloc_cursor = (uint16_t)b;
    wp_block = (uint16_t)b;
    wp_page = 0;
    table_gen++;
    return b;
}

static bool erase_next_stale(void) {
    int b = find_ahead(BS_STALE);
    return b >= 0 && start_erase((uint32_t)b, ER_DATA);
}

static bool start_meta(void) {
    if (meta_nblocks == 0) return false;
    if (meta_next_page >= NAND_PAGES_PER_BLOCK) {
        if (meta_nblocks < 2) return false;
        return start_erase(meta_blocks[meta_active ^ 1], ER_META);
    }
    if (!nand_try_lock()) return false;
    nand_unlock();
    build_meta(metabuf);
    meta_dirty = false;
    if (!start_program(meta_blocks[meta_active] * NAND_PAGES_PER_BLOCK + meta_next_page, metabuf, OP_META)) {
        meta_dirty = true;
        return false;
    }
    return true;
}

static bool format_step(void) {
    while (fmt_block < NAND_BLOCK_COUNT) {
        uint32_t b = fmt_block;
        if (!nand_try_lock()) return false;
        uint8_t mark[2] = { 0, 0 };
        nand_status_t st = nand_read(b * NAND_PAGES_PER_BLOCK, NAND_SPARE_MARK_COL, mark, 2);
        nand_unlock();
        // FFh: good. B7h B7h: the previous firmware wrote its page header here.
        bool good = st != NAND_FAIL && ((mark[0] == 0xFF && mark[1] == 0xFF) || (mark[0] == 0xB7 && mark[1] == 0xB7));
        if (good) return start_erase(b, ER_FORMAT);
        blk_state[b] = BS_BAD;
        add_bad(b);
        fmt_block++;
    }
    // Done: fresh metadata in the first good metadata block.
    choose_meta_blocks();
    meta_active = 0;
    meta_next_page = 0;
    mark_reserved();
    alloc_cursor = (uint16_t)(LS_DATA_END_BLOCK - 1u);
    state = LS_READY;
    meta_dirty = true;
    table_gen++;
    return true;   // the metadata write comes next
}

static bool start_next_op(void) {
    if (state == LS_FORMATTING) return format_step();
    if (state != LS_READY) return false;

    // The open session's first block, recorded in the metadata first.
    if (cur_slot >= 0 && !cur_started) {
        if (!start_meta_pending) {
            if (take_block() < 0) return erase_next_stale();
            sessions[cur_slot].first_block = wp_block;
            start_meta_pending = true;
            meta_dirty = true;
        }
        return meta_dirty ? start_meta() : false;
    }

    // A finished data page.
    if (pending && cur_slot >= 0) {
        if (wp_block == 0xFFFF || wp_page >= NAND_PAGES_PER_BLOCK) {
            if (take_block() < 0) return erase_next_stale();
        }
        return start_program(wp_block * NAND_PAGES_PER_BLOCK + wp_page, pagebuf[fill_buf ^ 1], OP_DATA);
    }

    if (meta_dirty && !in_flight) return start_meta();

    // Keep a few erased blocks ready ahead of the writer.
    if (cur_slot >= 0 && ready_count < LS_PREERASE_BLOCKS) return erase_next_stale();
    return false;
}

bool ls_wait_op(uint32_t timeout_us) {
    uint64_t deadline = now() + timeout_us;
    while (op != OP_NONE) {
        nand_status_t st = nand_poll();
        if (st != NAND_BUSY) { complete_op(st); break; }
        if (now() > deadline) return false;
    }
    return true;
}

void ls_task(uint32_t budget_us) {
    if (state == LS_UNMOUNTED || state == LS_UNFORMATTED) return;
    uint64_t start = now();
    for (;;) {
        if (op != OP_NONE) {
            nand_status_t st = nand_poll();
            if (st == NAND_BUSY) {
                if (now() - start >= budget_us) return;
                continue;
            }
            complete_op(st);
        }
        if (state == LS_READY) assemble();
        if (!start_next_op()) return;
        if (now() - start >= budget_us) return;
    }
}

// ---------------------------------------------------------------- sessions

uint32_t ls_start_session(void) {
    if (state != LS_READY || cur_slot >= 0) return 0;
    int slot = -1;
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) if (!sessions[i].id) { slot = i; break; }
    if (slot < 0) return 0;

    ls_session_t *s = &sessions[slot];
    memset(s, 0, sizeof *s);
    s->id = next_session_id++;
    s->first_block = 0xFFFF;
    s->utc_start = 0xFFFFFFFFu;
    s->duration_s = 0xFFFFFFFFu;
    cur_slot = slot;
    cur_started = start_meta_pending = false;
    cur_seq = 0;
    wp_block = 0xFFFF;
    ring_head = ring_tail = 0;
    fill_len = 0;
    pending = flush_req = false;
    session_start_us = now();
    table_gen++;
    return s->id;
}

bool ls_session_open(void) { return cur_slot >= 0; }
uint32_t ls_current_session_id(void) { return cur_slot >= 0 ? sessions[cur_slot].id : 0; }

bool ls_idle(void) {
    return ring_head == ring_tail && fill_len == 0 && !pending && op == OP_NONE
        && (!meta_dirty || in_flight) && (cur_slot < 0 || cur_started);
}

bool ls_close_session(uint32_t timeout_us) {
    if (cur_slot < 0) return true;
    uint64_t deadline = now() + timeout_us;
    flush_req = true;
    while (!(ring_head == ring_tail && fill_len == 0 && !pending && cur_started) && now() < deadline) ls_task(2000);
    bool all_written = ring_head == ring_tail && fill_len == 0 && !pending;

    ls_session_t *s = &sessions[cur_slot];
    s->flags |= LS_CLOSED;
    s->duration_s = (uint32_t)((now() - session_start_us) / 1000000u);
    meta_dirty = true;
    bool was_in_flight = in_flight;
    in_flight = false;
    while ((meta_dirty || op != OP_NONE) && now() < deadline) ls_task(2000);
    in_flight = was_in_flight;
    bool saved = !meta_dirty;
    if (s->blocks == 0) { s->id = 0; }   // nothing was ever written
    cur_slot = -1;
    flush_req = false;
    table_gen++;
    return all_written && saved;
}

void ls_mark_flight(void) {
    if (cur_slot < 0) return;
    sessions[cur_slot].flags |= LS_FLIGHT | LS_KEPT;
    meta_dirty = true;
    table_gen++;
}

void ls_set_in_flight(bool f) { in_flight = f; }

void ls_set_session_utc(uint32_t utc_start) {
    if (cur_slot < 0 || sessions[cur_slot].utc_start != 0xFFFFFFFFu) return;
    sessions[cur_slot].utc_start = utc_start;
    meta_dirty = true;
    table_gen++;
}

// ---------------------------------------------------------------- management

int ls_session_count(void) {
    int n = 0;
    for (uint32_t i = 0; i < LS_MAX_SESSIONS; i++) n += sessions[i].id != 0;
    return n;
}

const ls_session_t *ls_session_by_index(int index) {
    // The index-th smallest id: n is at most 64, so a selection pass is fine.
    uint32_t prev = 0;
    for (int k = 0; k <= index; k++) {
        uint32_t best = 0;
        for (uint32_t i = 0; i < LS_MAX_SESSIONS; i++) {
            uint32_t id = sessions[i].id;
            if (id > prev && (best == 0 || id < best)) best = id;
        }
        if (best == 0) return NULL;
        prev = best;
    }
    return ls_session_by_id(prev);
}

const ls_session_t *ls_session_by_id(uint32_t id) {
    int slot = slot_of(id);
    return slot >= 0 ? &sessions[slot] : NULL;
}

static bool may_manage(void) {
    return state == LS_READY && !in_flight;
}

static void delete_slot(int slot) {
    for (uint32_t b = LS_DATA_FIRST_BLOCK; b < LS_DATA_END_BLOCK; b++) {
        if (blk_owner[b] != slot) continue;
        if (blk_state[b] == BS_OWNED) blk_state[b] = BS_STALE;
        else if (blk_state[b] == BS_RETIRED) blk_state[b] = BS_BAD;
        blk_owner[b] = 0xFF;
    }
    memset(&sessions[slot], 0, sizeof sessions[slot]);
    meta_dirty = true;
    table_gen++;
}

bool ls_delete(uint32_t id) {
    int slot = slot_of(id);
    if (!may_manage() || slot < 0 || slot == cur_slot) return false;
    delete_slot(slot);
    return true;
}

int ls_delete_unkept(void) {
    if (!may_manage()) return 0;
    int n = 0;
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) {
        if (sessions[i].id && i != cur_slot && !(sessions[i].flags & LS_KEPT)) { delete_slot(i); n++; }
    }
    return n;
}

bool ls_keep(uint32_t id, bool keep) {
    int slot = slot_of(id);
    if (!may_manage() || slot < 0) return false;
    if (keep) sessions[slot].flags |= LS_KEPT; else sessions[slot].flags &= (uint16_t)~LS_KEPT;
    meta_dirty = true;
    table_gen++;
    return true;
}

int ls_reclaim(uint32_t want_free) {
    if (!may_manage()) return 0;
    int deleted = 0;
    for (;;) {
        bool slot_spare = ls_session_count() < (int)LS_MAX_SESSIONS - 1;
        if (ls_free_blocks() >= want_free && slot_spare) break;
        int oldest = -1;
        for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) {
            const ls_session_t *s = &sessions[i];
            if (!s->id || i == cur_slot || (s->flags & LS_KEPT) || !(s->flags & LS_CLOSED)) continue;
            if (oldest < 0 || s->id < sessions[oldest].id) oldest = i;
        }
        if (oldest < 0) break;
        delete_slot(oldest);
        deleted++;
    }
    return deleted;
}

bool ls_format_start(void) {
    if (in_flight || cur_slot >= 0 || state == LS_FORMATTING || state == LS_UNMOUNTED || op != OP_NONE) return false;
    // Keep counting session ids and metadata records upwards across formats,
    // so a new session never reuses an old file name.
    uint32_t keep_next = next_session_id, keep_seq = meta_seq;
    reset_tables();
    next_session_id = keep_next ? keep_next : 1;
    meta_seq = keep_seq;
    fmt_block = 0;
    state = LS_FORMATTING;
    reason = LS_REASON_NONE;
    return true;
}

int ls_format_progress(void) {
    return state == LS_FORMATTING ? (int)(fmt_block * 100u / NAND_BLOCK_COUNT) : -1;
}

// ---------------------------------------------------------------- space

uint32_t ls_free_blocks(void) {
    uint32_t n = 0;
    for (uint32_t b = LS_DATA_FIRST_BLOCK; b < LS_DATA_END_BLOCK; b++)
        n += blk_state[b] == BS_STALE || blk_state[b] == BS_READY;
    return n;
}

uint32_t ls_good_data_blocks(void) {
    uint32_t n = 0;
    for (uint32_t b = LS_DATA_FIRST_BLOCK; b < LS_DATA_END_BLOCK; b++)
        n += blk_state[b] != BS_BAD && blk_state[b] != BS_RETIRED;
    return n;
}

uint32_t ls_bad_block_count(void) { return bad_count; }

uint32_t ls_reclaimable_blocks(void) {
    uint32_t n = 0;
    for (int i = 0; i < (int)LS_MAX_SESSIONS; i++) {
        const ls_session_t *s = &sessions[i];
        if (s->id && i != cur_slot && !(s->flags & LS_KEPT) && (s->flags & LS_CLOSED)) n += s->blocks;
    }
    return n;
}

const ls_stats_t *ls_stats(void) { return &stats; }

// ---------------------------------------------------------------- reading

uint32_t ls_generation(void) { return table_gen; }

uint32_t ls_session_file_pages(const ls_session_t *s) {
    return s ? s->blocks * NAND_PAGES_PER_BLOCK : 0;
}

bool ls_session_page(const ls_session_t *s, uint32_t file_page, uint32_t *phys_page) {
    // Remembers where the last lookup ended: reads come in file order.
    static uint32_t c_gen = 0, c_id = 0, c_k = 0;
    static uint16_t c_block = 0;

    if (!s || !s->id || !in_data(s->first_block)) return false;
    int slot = (int)(s - sessions);
    if (slot < 0 || slot >= (int)LS_MAX_SESSIONS) return false;
    uint32_t k = file_page / NAND_PAGES_PER_BLOCK;
    if (k >= s->blocks) return false;

    uint32_t b, seen;
    if (c_gen == table_gen && c_id == s->id && c_k <= k) { b = c_block; seen = c_k; }
    else {
        b = s->first_block;
        seen = 0;
        while (!owned_by(b, slot)) { b = ring_next(b); if (++seen > LS_DATA_BLOCKS) return false; }
        seen = 0;
    }
    for (uint32_t steps = 0; seen < k; steps++) {
        if (steps > LS_DATA_BLOCKS) return false;
        b = ring_next(b);
        if (owned_by(b, slot)) seen++;
    }
    c_gen = table_gen; c_id = s->id; c_k = k; c_block = (uint16_t)b;
    *phys_page = b * NAND_PAGES_PER_BLOCK + file_page % NAND_PAGES_PER_BLOCK;
    return true;
}
