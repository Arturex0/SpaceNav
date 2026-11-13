#ifndef LOG_STORE_H
#define LOG_STORE_H

// The flight log's storage on the NAND flash: a circular log of sessions.
// Plain C on top of log_nand.h (no Pico SDK), so tests/host can run it on a
// simulated chip. log.c is the firmware glue around it.
//
// Layout (blocks of 64 pages x 2 kB):
//   0-3      metadata area: two good blocks used alternately as a journal
//   4-4094   data blocks, used as a ring
//   4095     reserved for the bus test (LOG BUSTEST)
//
// Data pages: a 40-byte header (session id, page sequence number, base
// time, CRCs) and up to 2008 bytes of records. Records never span pages, so
// a damaged page loses only itself. Readers skip pages that aren't valid and
// pages whose sequence number doesn't increase: a page whose write failed is
// written again, with the same number, at the start of the next block. Pages of a block are written in order;
// a session's blocks follow each other in ring order from its first block,
// skipping blocks that belong to kept sessions and bad blocks.
//
// Metadata: one 2 kB record (the session table and the bad-block list) is
// appended to the active metadata block whenever it changes on the ground;
// the newest valid record wins at boot. When the block is full the other one
// is erased and used, so a valid record always exists, even after a power
// cut in the middle of a write. Nothing is written to the metadata while in
// flight: data pages carry their own headers, so after a power cut the boot
// scan finds where every session ended (one header read per block, plus a
// binary search in a session's last block).
//
// Space: blocks of deleted sessions are erased shortly before the writer
// needs them, a few blocks ahead. On the ground the log recycles the oldest
// sessions that aren't kept (bench sessions) when space or table slots run
// low. Sessions that were armed are kept until you delete or un-keep them.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "log_nand.h"

#define LS_PAGE_HDR_SIZE      40u
#define LS_PAGE_PAYLOAD       (NAND_PAGE_SIZE - LS_PAGE_HDR_SIZE)   // 2008
#define LS_RECORD_HDR_SIZE    6u      // type u8, length u8, dt_us u32
#define LS_MAX_RECORD         255u    // payload bytes

#define LS_META_FIRST_BLOCK   0u
#define LS_META_AREA_BLOCKS   4u
#define LS_TEST_BLOCK         (NAND_BLOCK_COUNT - 1u)
#define LS_DATA_FIRST_BLOCK   LS_META_AREA_BLOCKS
#define LS_DATA_END_BLOCK     LS_TEST_BLOCK          // exclusive
#define LS_DATA_BLOCKS        (LS_DATA_END_BLOCK - LS_DATA_FIRST_BLOCK)

#define LS_MAX_SESSIONS       64u
#define LS_MAX_BAD_BLOCKS     240u
#define LS_RING_BYTES         (32u * 1024u)
#define LS_PREERASE_BLOCKS    4u      // erased blocks kept ready ahead of the writer
#define LS_PAGE_MAX_AGE_US    (5u * 1000u * 1000u)   // a partly filled page is written after this

#define LS_PAGE_MAGIC         0x314C4E53u   // "SNL1"
#define LS_META_MAGIC         0x4D4C4E53u   // "SNLM"
#define LS_FORMAT_VERSION     1u

// Session flags.
#define LS_FLIGHT     0x0001u   // was armed during this session
#define LS_KEPT       0x0002u   // never recycled automatically
#define LS_CLOSED     0x0004u   // closed cleanly, or recovered at boot
#define LS_RECOVERED  0x0008u   // wasn't closed (power cut); its end was found by the scan

typedef enum {
    LS_UNMOUNTED = 0,
    LS_UNFORMATTED,   // no metadata of this format: see ls_unformatted_reason()
    LS_READY,
    LS_FORMATTING,
} ls_state_t;

typedef enum {
    LS_REASON_NONE = 0,
    LS_REASON_BLANK,        // erased chip
    LS_REASON_OLD_FORMAT,   // the previous firmware's log layout
    LS_REASON_UNREADABLE,   // something else, or the metadata is damaged
} ls_reason_t;

typedef struct {
    uint32_t id;            // unique, increasing; 0 = empty slot
    uint16_t first_block;   // 0xFFFF until the first block is chosen
    uint16_t flags;
    uint32_t utc_start;     // UTC seconds at the session's start, 0xFFFFFFFF unknown
    uint32_t duration_s;    // 0xFFFFFFFF unknown
    uint32_t blocks;        // blocks holding its data
    uint32_t pages;         // pages written (exact for this boot's session and recovered ones)
} ls_session_t;

typedef struct {
    uint32_t records;            // accepted into the RAM buffer
    uint32_t records_dropped;    // RAM buffer full
    uint32_t pages_written;
    uint32_t program_failures;
    uint32_t erase_failures;
    uint32_t meta_writes;
    uint32_t ring_high_water;    // bytes
    uint64_t last_page_us;       // when a data page last finished programming
    uint64_t last_record_us;
} ls_stats_t;

// Called once with a microsecond clock, before ls_mount().
void ls_init(uint64_t (*now_us)(void));

// Reads the metadata, scans every data block's first page and recovers
// sessions that weren't closed. Blocking: about 0.3-0.5 s on the board.
void ls_mount(void);
ls_state_t ls_state(void);
ls_reason_t ls_unformatted_reason(void);

// Background work: assembles pages from the RAM buffer, programs them,
// erases blocks ahead, writes metadata, runs a format. Spends at most
// about `budget_us` (waiting on the chip included).
void ls_task(uint32_t budget_us);

// --- the session being written

// Starts a new session (READY only). Its first block is chosen and the
// session is recorded in the metadata before any of its data is written;
// records are buffered in RAM meanwhile. Returns the session id, or 0.
uint32_t ls_start_session(void);
bool     ls_session_open(void);
uint32_t ls_current_session_id(void);
// Queues a record with its timestamp. False if the RAM buffer is full (the
// record is dropped and counted) or no session is open.
bool ls_write_record(uint8_t type, const void *payload, uint8_t len, uint64_t time_us);
// Writes everything buffered, closes the session and saves the metadata.
// Blocking, up to `timeout_us`. Returns true if it all reached the flash.
bool ls_close_session(uint32_t timeout_us);

// Armed: the session becomes a flight (and kept). Saved immediately.
void ls_mark_flight(void);
// In the air (ascent, descent): no metadata writes, only data. When this
// goes false again anything pending is saved.
void ls_set_in_flight(bool in_flight);
void ls_set_session_utc(uint32_t utc_start);

// --- management (refused while in flight, or for the open session)

int  ls_session_count(void);
// Sessions sorted by id, oldest first. NULL past the end.
const ls_session_t *ls_session_by_index(int index);
const ls_session_t *ls_session_by_id(uint32_t id);
bool ls_delete(uint32_t id);
int  ls_delete_unkept(void);          // returns how many were deleted
bool ls_keep(uint32_t id, bool keep);
// Deletes the oldest unkept, closed sessions until at least `want_free`
// blocks are free and a session slot is spare. Returns sessions deleted.
int  ls_reclaim(uint32_t want_free);

// Erases every good block (factory bad blocks are left alone and listed),
// then writes fresh metadata. Runs inside ls_task(); ~10-40 s.
bool ls_format_start(void);
int  ls_format_progress(void);        // 0-100, or -1 when not formatting

// --- space and health

uint32_t ls_free_blocks(void);        // erased, or ready to erase
uint32_t ls_good_data_blocks(void);
uint32_t ls_bad_block_count(void);
uint32_t ls_reclaimable_blocks(void); // in unkept, closed sessions
bool     ls_idle(void);               // nothing buffered or in progress
// Finishes the flash operation in progress (if any) without starting
// another, so the bus can be borrowed (bus test). False on timeout.
bool     ls_wait_op(uint32_t timeout_us);
const ls_stats_t *ls_stats(void);

// --- reading (the USB drive)

// Changes whenever sessions are added, deleted or grow by a block.
uint32_t ls_generation(void);

// A session's file is its blocks in order, whole pages, headers included.
uint32_t ls_session_file_pages(const ls_session_t *s);
// Physical page of the session file's `file_page`-th page; false past the end.
bool ls_session_page(const ls_session_t *s, uint32_t file_page, uint32_t *phys_page);

#endif
