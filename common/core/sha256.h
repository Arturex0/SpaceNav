#ifndef SHA256_H
#define SHA256_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

// SHA-256 (FIPS 180-4) and HMAC-SHA256 (RFC 2104) - used to authenticate
// uplink commands. Self-contained so the exact same code runs on the
// RP2040 and in the host tests (checked against the FIPS / RFC 4231
// vectors there).

#define SHA256_DIGEST_LEN 32
#define SHA256_BLOCK_LEN  64

typedef struct {
    uint32_t state[8];
    uint64_t total_len;
    uint8_t  block[SHA256_BLOCK_LEN];
    size_t   block_len;
} sha256_ctx_t;

void sha256_init(sha256_ctx_t *ctx);
void sha256_update(sha256_ctx_t *ctx, const uint8_t *data, size_t len);
void sha256_final(sha256_ctx_t *ctx, uint8_t out[SHA256_DIGEST_LEN]);

typedef struct {
    sha256_ctx_t inner;
    uint8_t      outer_key[SHA256_BLOCK_LEN];
} hmac_sha256_ctx_t;

// Incremental HMAC, so a MAC over several pieces (e.g. nonce + frame)
// doesn't need them copied into one buffer first.
void hmac_sha256_init(hmac_sha256_ctx_t *ctx, const uint8_t *key, size_t key_len);
void hmac_sha256_update(hmac_sha256_ctx_t *ctx, const uint8_t *data, size_t len);
void hmac_sha256_final(hmac_sha256_ctx_t *ctx, uint8_t out[SHA256_DIGEST_LEN]);

void hmac_sha256(const uint8_t *key, size_t key_len, const uint8_t *data, size_t len,
                 uint8_t out[SHA256_DIGEST_LEN]);

// Comparison whose duration doesn't depend on where the inputs differ.
bool constant_time_equal(const uint8_t *a, const uint8_t *b, size_t len);

#endif
