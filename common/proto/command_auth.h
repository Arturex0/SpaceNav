#ifndef COMMAND_AUTH_H
#define COMMAND_AUTH_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "rl_msgs.h"

// Vehicle-side uplink COMMAND verification (docs/protocols.md 1.13):
//   1. MAC      - truncated HMAC-SHA256(key, nonce_le32 | covered bytes)
//   2. retry    - seq of a recently executed command -> resend its ACK
//   3. replay   - seq not newer than the last executed one -> drop
//   4. execute  - caller runs it, then records the ACK with cmd_auth_record()
// Pure logic (no radio, no clock) so it's tested on the host.

#define CMD_AUTH_KEY_LEN     32
#define CMD_AUTH_MAC_LEN     8
#define CMD_AUTH_CACHE_SIZE  4

// "Newer" uses serial-number arithmetic over the 16-bit seq: anything up
// to half the sequence space ahead counts as newer, so wrap-around works
// and a ground station that resumes from a persisted counter is accepted.
#define CMD_AUTH_SEQ_WINDOW  32767

typedef struct {
    bool     used;
    uint16_t seq;
    uint8_t  ack_len;
    uint8_t  ack[RL_ACK_MAX_SIZE];
} cmd_auth_cache_entry_t;

typedef struct {
    uint8_t  key[CMD_AUTH_KEY_LEN];
    bool     key_set;
    uint32_t nonce;
    bool     have_last;
    uint16_t last_seq;
    cmd_auth_cache_entry_t cache[CMD_AUTH_CACHE_SIZE];
    uint8_t  cache_next;
} cmd_auth_t;

typedef enum {
    CMD_AUTH_EXECUTE,     // new, authentic - run it and cmd_auth_record() the ACK
    CMD_AUTH_RETRY,       // authentic repeat of a recent command - resend *cached_ack, don't run it
    CMD_AUTH_REPLAY,      // authentic but old - drop silently
    CMD_AUTH_BAD_MAC,     // not authentic - answer AUTH_FAILED (rate-limited), nothing else
    CMD_AUTH_NO_KEY,      // no key configured - every command is refused
} cmd_auth_verdict_t;

// `key` NULL = no key configured. `nonce` is this boot's session nonce.
void cmd_auth_init(cmd_auth_t *a, const uint8_t *key, uint32_t nonce);

// The MAC over nonce | covered. Used by the vehicle to verify and by
// tests; the ground computes the same thing in Python.
void cmd_auth_compute_mac(const uint8_t key[CMD_AUTH_KEY_LEN], uint32_t nonce,
                          const uint8_t *covered, size_t covered_len, uint8_t mac[CMD_AUTH_MAC_LEN]);

// `covered` is everything in the frame before the MAC (header, command,
// args); `mac` the 8 MAC bytes. On CMD_AUTH_RETRY, *cached_ack /
// *cached_ack_len are set to the ACK payload to resend.
cmd_auth_verdict_t cmd_auth_check(cmd_auth_t *a, uint16_t seq,
                                  const uint8_t *covered, size_t covered_len,
                                  const uint8_t mac[CMD_AUTH_MAC_LEN],
                                  const uint8_t **cached_ack, uint8_t *cached_ack_len);

// After executing a CMD_AUTH_EXECUTE command: makes `seq` the newest
// executed seq and caches its ACK payload for retries.
void cmd_auth_record(cmd_auth_t *a, uint16_t seq, const uint8_t *ack, uint8_t ack_len);

#endif
