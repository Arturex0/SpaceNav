#include "command_auth.h"
#include "sha256.h"
#include "wire.h"

#include <string.h>

void cmd_auth_init(cmd_auth_t *a, const uint8_t *key, uint32_t nonce) {
    memset(a, 0, sizeof(*a));
    if (key) {
        memcpy(a->key, key, CMD_AUTH_KEY_LEN);
        a->key_set = true;
    }
    a->nonce = nonce;
}

void cmd_auth_compute_mac(const uint8_t key[CMD_AUTH_KEY_LEN], uint32_t nonce,
                          const uint8_t *covered, size_t covered_len, uint8_t mac[CMD_AUTH_MAC_LEN]) {
    uint8_t nonce_le[4];
    wire_put_u32(nonce_le, nonce);

    hmac_sha256_ctx_t ctx;
    hmac_sha256_init(&ctx, key, CMD_AUTH_KEY_LEN);
    hmac_sha256_update(&ctx, nonce_le, sizeof(nonce_le));
    hmac_sha256_update(&ctx, covered, covered_len);

    uint8_t full[SHA256_DIGEST_LEN];
    hmac_sha256_final(&ctx, full);
    memcpy(mac, full, CMD_AUTH_MAC_LEN);
}

cmd_auth_verdict_t cmd_auth_check(cmd_auth_t *a, uint16_t seq,
                                  const uint8_t *covered, size_t covered_len,
                                  const uint8_t mac[CMD_AUTH_MAC_LEN],
                                  const uint8_t **cached_ack, uint8_t *cached_ack_len) {
    if (!a->key_set) {
        return CMD_AUTH_NO_KEY;
    }

    uint8_t expected[CMD_AUTH_MAC_LEN];
    cmd_auth_compute_mac(a->key, a->nonce, covered, covered_len, expected);
    if (!constant_time_equal(expected, mac, CMD_AUTH_MAC_LEN)) {
        return CMD_AUTH_BAD_MAC;
    }

    for (int i = 0; i < CMD_AUTH_CACHE_SIZE; i++) {
        if (a->cache[i].used && a->cache[i].seq == seq) {
            *cached_ack = a->cache[i].ack;
            *cached_ack_len = a->cache[i].ack_len;
            return CMD_AUTH_RETRY;
        }
    }

    if (a->have_last) {
        uint16_t ahead = (uint16_t)(seq - a->last_seq);
        if (ahead == 0 || ahead > CMD_AUTH_SEQ_WINDOW) {
            return CMD_AUTH_REPLAY;
        }
    }

    return CMD_AUTH_EXECUTE;
}

void cmd_auth_record(cmd_auth_t *a, uint16_t seq, const uint8_t *ack, uint8_t ack_len) {
    if (ack_len > RL_ACK_MAX_SIZE) {
        ack_len = RL_ACK_MAX_SIZE;
    }

    a->have_last = true;
    a->last_seq = seq;

    cmd_auth_cache_entry_t *e = &a->cache[a->cache_next];
    e->used = true;
    e->seq = seq;
    e->ack_len = ack_len;
    memcpy(e->ack, ack, ack_len);
    a->cache_next = (uint8_t)((a->cache_next + 1) % CMD_AUTH_CACHE_SIZE);
}
