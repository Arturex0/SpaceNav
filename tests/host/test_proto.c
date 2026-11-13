// Host tests for the protocol layer: generated codecs (golden vectors),
// CRC-32, SHA-256/HMAC, COBS, radio frames, device link framing, command
// authentication, plus a sanitizer-backed fuzz pass over every decoder.
// Build and run: make -C tests/host

#include "rl_msgs.h"
#include "dl_msgs.h"
#include "radio_frame.h"
#include "cobs.h"
#include "dl_framing.h"
#include "command_auth.h"
#include "sha256.h"
#include "crc32.h"
#include "wire.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int  golden_rl_run(void);
int  golden_dl_run(void);
int  golden_lg_run(void);
void golden_rl_fuzz(const uint8_t *buf, size_t len);
void golden_dl_fuzz(const uint8_t *buf, size_t len);
void golden_lg_fuzz(const uint8_t *buf, size_t len);

static int failures = 0;
#define CHECK(c) do { if (!(c)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); failures++; } } while (0)

static void from_hex(const char *hex, uint8_t *out, size_t n) {
    for (size_t i = 0; i < n; i++) {
        unsigned v;
        sscanf(hex + 2 * i, "%2x", &v);
        out[i] = (uint8_t)v;
    }
}

static bool digest_is(const uint8_t d[32], const char *hex) {
    uint8_t want[32];
    from_hex(hex, want, 32);
    return memcmp(d, want, 32) == 0;
}

// Deterministic PRNG so failures reproduce.
static uint32_t rng_state = 0x12345678;
static uint32_t rng(void) {
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

// ---------------------------------------------------------------------------

static void test_crc32(void) {
    // Standard CRC-32 - must equal zlib.crc32().
    CHECK(crc32_ieee((const uint8_t *)"123456789", 9) == 0xCBF43926u);
    CHECK(crc32_ieee(NULL, 0) == 0);
    uint8_t d37[37];
    for (int i = 0; i < 37; i++) d37[i] = (uint8_t)(i * 7 + 3);
    CHECK(crc32_ieee(d37, sizeof(d37)) == 0x39a397b4u);

    // The flight log's CRC must keep its exact historical output (it's part
    // of the on-flash format). Expected values from tests/crc32_slicing.py.
    CHECK(crc32_slicing8(0xFFFFFFFF, d37, sizeof(d37)) == 0x6902a129u);
    CHECK(crc32_slicing8(0, (const uint8_t *)"123456789", 9) == 0xbb73e6f0u);
    // ...from an unaligned start too (it used to load 32-bit words directly).
    uint8_t shifted[38];
    memcpy(shifted + 1, d37, sizeof(d37));
    CHECK(crc32_slicing8(0xFFFFFFFF, shifted + 1, sizeof(d37)) == 0x6902a129u);
}

static void test_sha256_hmac(void) {
    uint8_t d[32];
    sha256_ctx_t c;

    sha256_init(&c); sha256_update(&c, (const uint8_t *)"abc", 3); sha256_final(&c, d);
    CHECK(digest_is(d, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"));

    sha256_init(&c); sha256_final(&c, d);
    CHECK(digest_is(d, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"));

    const char *two = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
    sha256_init(&c); sha256_update(&c, (const uint8_t *)two, strlen(two)); sha256_final(&c, d);
    CHECK(digest_is(d, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"));

    // 1,000,000 'a' fed in uneven chunks - exercises block boundaries.
    uint8_t chunk[997];
    memset(chunk, 'a', sizeof(chunk));
    sha256_init(&c);
    size_t left = 1000000;
    while (left) { size_t n = left < sizeof(chunk) ? left : sizeof(chunk); sha256_update(&c, chunk, n); left -= n; }
    sha256_final(&c, d);
    CHECK(digest_is(d, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"));

    // RFC 4231 test cases 1, 2 and 6.
    uint8_t k1[20]; memset(k1, 0x0b, sizeof(k1));
    hmac_sha256(k1, sizeof(k1), (const uint8_t *)"Hi There", 8, d);
    CHECK(digest_is(d, "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"));

    const char *m2 = "what do ya want for nothing?";
    hmac_sha256((const uint8_t *)"Jefe", 4, (const uint8_t *)m2, strlen(m2), d);
    CHECK(digest_is(d, "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"));

    uint8_t k6[131]; memset(k6, 0xaa, sizeof(k6));
    const char *m6 = "Test Using Larger Than Block-Size Key - Hash Key First";
    hmac_sha256(k6, sizeof(k6), (const uint8_t *)m6, strlen(m6), d);
    CHECK(digest_is(d, "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54"));

    uint8_t a[4] = {1, 2, 3, 4}, b[4] = {1, 2, 3, 5};
    CHECK(constant_time_equal(a, a, 4));
    CHECK(!constant_time_equal(a, b, 4));
}

static void check_cobs(const uint8_t *in, size_t n, const uint8_t *want, size_t want_n) {
    uint8_t enc[600], dec[600];
    size_t e = cobs_encode(in, n, enc, sizeof(enc));
    CHECK(e == want_n && memcmp(enc, want, want_n) == 0);
    for (size_t i = 0; i < e; i++) CHECK(enc[i] != 0);
    int d = cobs_decode(enc, e, dec, sizeof(dec));
    CHECK(d == (int)n && memcmp(dec, in, n) == 0);
}

static void test_cobs(void) {
    // Wikipedia's examples.
    check_cobs((const uint8_t[]){0x00}, 1, (const uint8_t[]){0x01, 0x01}, 2);
    check_cobs((const uint8_t[]){0x00, 0x00}, 2, (const uint8_t[]){0x01, 0x01, 0x01}, 3);
    check_cobs((const uint8_t[]){0x00, 0x11, 0x00}, 3, (const uint8_t[]){0x01, 0x02, 0x11, 0x01}, 4);
    check_cobs((const uint8_t[]){0x11, 0x22, 0x00, 0x33}, 4, (const uint8_t[]){0x03, 0x11, 0x22, 0x02, 0x33}, 5);
    check_cobs((const uint8_t[]){0x11, 0x22, 0x33, 0x44}, 4, (const uint8_t[]){0x05, 0x11, 0x22, 0x33, 0x44}, 5);
    check_cobs((const uint8_t[]){0x11, 0x00, 0x00, 0x00}, 4, (const uint8_t[]){0x02, 0x11, 0x01, 0x01, 0x01}, 5);
    check_cobs(NULL, 0, (const uint8_t[]){0x01}, 1);

    uint8_t in[300], want[310];
    // 254 non-zero bytes -> one full block, no trailing code byte.
    for (int i = 0; i < 254; i++) in[i] = (uint8_t)(i + 1);
    want[0] = 0xFF; memcpy(want + 1, in, 254);
    check_cobs(in, 254, want, 255);
    // 255 bytes 00..FE.
    for (int i = 0; i < 255; i++) in[i] = (uint8_t)i;
    want[0] = 0x01; want[1] = 0xFF; for (int i = 0; i < 254; i++) want[2 + i] = (uint8_t)(i + 1);
    check_cobs(in, 255, want, 256);
    // 255 non-zero bytes 01..FF -> full block then a 1-byte block.
    for (int i = 0; i < 255; i++) in[i] = (uint8_t)(i + 1);
    want[0] = 0xFF; memcpy(want + 1, in, 254); want[255] = 0x02; want[256] = 0xFF;
    check_cobs(in, 255, want, 257);

    // Random round trips, sizes 0..520, worst-case bound respected.
    for (int t = 0; t < 2000; t++) {
        size_t n = rng() % 521;
        uint8_t data[521], enc[COBS_MAX_ENCODED(521)], dec[521];
        for (size_t i = 0; i < n; i++) data[i] = (rng() % 4 == 0) ? 0 : (uint8_t)rng();
        size_t e = cobs_encode(data, n, enc, sizeof(enc));
        CHECK(e > 0 && e <= COBS_MAX_ENCODED(n));
        CHECK(cobs_decode(enc, e, dec, sizeof(dec)) == (int)n && memcmp(dec, data, n) == 0);
        // Too small an output buffer must fail cleanly, never overflow.
        if (e > 1) CHECK(cobs_encode(data, n, enc, e - 1) == 0);
    }

    // Malformed input.
    uint8_t out[16];
    CHECK(cobs_decode((const uint8_t[]){0x03, 0x11}, 2, out, sizeof(out)) == -1);       // block runs past end
    CHECK(cobs_decode((const uint8_t[]){0x03, 0x00, 0x11}, 3, out, sizeof(out)) == -1); // embedded zero
    CHECK(cobs_decode((const uint8_t[]){0x00}, 1, out, sizeof(out)) == -1);             // zero code byte
    CHECK(cobs_decode((const uint8_t[]){0x05, 1, 2, 3, 4}, 5, out, 3) == -1);           // output too small
}

static void test_radio_frame(void) {
    uint8_t frame[RADIO_FRAME_MAX_SIZE + 4];
    rl_frame_header_t h = {
        .version = RL_PROTO_MAJOR, .type = RL_MSG_EVENT, .vehicle_id = 7,
        .flags = radio_frame_flags(RADIO_FRAME_DIR_DOWN, RL_PROFILE_BEACON, 2, RL_PROFILE_FLIGHT),
        .seq = 0xBEEF, .boot = 3, .time_ms = 123456, .state = RL_FLIGHT_STATE_DESCENT,
    };
    rl_event_t ev = { .event = RL_EVENT_APOGEE, .event_count = 5, .event_time_ms = 99, .value = -1234 };
    int plen = rl_event_encode(&ev, frame + RADIO_FRAME_HEADER_SIZE, sizeof(frame) - RADIO_FRAME_OVERHEAD);
    CHECK(plen == RL_EVENT_MIN_SIZE);
    int n = radio_frame_seal(frame, sizeof(frame), &h, (size_t)plen);
    CHECK(n == RADIO_FRAME_OVERHEAD + RL_EVENT_MIN_SIZE);

    radio_frame_view_t v;
    CHECK(radio_frame_parse(frame, (size_t)n, &v) == RADIO_FRAME_OK);
    CHECK(v.hdr.seq == 0xBEEF && v.hdr.vehicle_id == 7 && v.hdr.time_ms == 123456 && v.hdr.state == RL_FLIGHT_STATE_DESCENT);
    CHECK(radio_frame_flags_dir(v.hdr.flags) == RADIO_FRAME_DIR_DOWN);
    CHECK(radio_frame_flags_profile(v.hdr.flags) == RL_PROFILE_BEACON);
    CHECK(radio_frame_flags_countdown(v.hdr.flags) == 2);
    CHECK(radio_frame_flags_target(v.hdr.flags) == RL_PROFILE_FLIGHT);
    rl_event_t back;
    CHECK(v.payload_len == RL_EVENT_MIN_SIZE && rl_event_decode(&back, v.payload, v.payload_len));
    CHECK(back.value == -1234 && back.event == RL_EVENT_APOGEE);

    // Any single flipped bit is caught (by the CRC, or by the version check).
    for (int i = 0; i < n; i++) {
        for (int bit = 0; bit < 8; bit++) {
            frame[i] ^= (uint8_t)(1u << bit);
            CHECK(radio_frame_parse(frame, (size_t)n, &v) != RADIO_FRAME_OK);
            frame[i] ^= (uint8_t)(1u << bit);
        }
    }
    CHECK(radio_frame_parse(frame, (size_t)n, &v) == RADIO_FRAME_OK);

    CHECK(radio_frame_parse(frame, RADIO_FRAME_OVERHEAD - 1, &v) == RADIO_FRAME_TOO_SHORT);
    frame[0] = RL_PROTO_MAJOR + 1;
    CHECK(radio_frame_parse(frame, (size_t)n, &v) == RADIO_FRAME_BAD_VERSION);
    frame[0] = RL_PROTO_MAJOR;

    // Size limits.
    CHECK(radio_frame_seal(frame, sizeof(frame), &h, RADIO_FRAME_MAX_PAYLOAD) == RADIO_FRAME_MAX_SIZE);
    CHECK(radio_frame_seal(frame, sizeof(frame), &h, RADIO_FRAME_MAX_PAYLOAD + 1) == -1);
    CHECK(radio_frame_seal(frame, 20, &h, 10) == -1);
}

static void test_dl_framing(void) {
    static dl_deframer_t d;
    static dl_message_t msg;
    static uint8_t stream[4 * DL_MAX_ENCODED];
    dl_deframer_init(&d);

    dl_header_t h = { .type = DL_MSG_PING, .flags = DL_HEADER_FLAGS_RESPONSE, .seq = 0x1234 };
    dl_ping_resp_t pr = { .host_time = 0x0102030405060708ULL, .device_time_us = 42 };
    uint8_t payload[DL_PING_RESP_MAX_SIZE];
    int plen = dl_ping_resp_encode(&pr, payload, sizeof(payload));
    CHECK(plen == DL_PING_RESP_MIN_SIZE);

    // Garbage, a flush delimiter, the frame split byte by byte, then a second frame.
    size_t o = 0;
    stream[o++] = 0x55; stream[o++] = 0x66; stream[o++] = 0x00;   // garbage frame -> rejected
    stream[o++] = 0x00;                                            // empty -> ignored
    size_t n1 = dl_frame_encode(&h, payload, (size_t)plen, stream + o, sizeof(stream) - o);
    CHECK(n1 > 0 && stream[o + n1 - 1] == 0x00);
    o += n1;
    h.seq = 0x1235;
    size_t n2 = dl_frame_encode(&h, NULL, 0, stream + o, sizeof(stream) - o);
    CHECK(n2 > 0);
    o += n2;

    int got = 0;
    for (size_t i = 0; i < o; i++) {
        if (dl_deframer_push(&d, stream[i], &msg)) {
            got++;
            if (got == 1) {
                dl_ping_resp_t back;
                CHECK(msg.hdr.seq == 0x1234 && msg.hdr.type == DL_MSG_PING && msg.hdr.flags == DL_HEADER_FLAGS_RESPONSE);
                CHECK(dl_ping_resp_decode(&back, msg.payload, msg.payload_len));
                CHECK(back.host_time == 0x0102030405060708ULL && back.device_time_us == 42);
            } else {
                CHECK(msg.hdr.seq == 0x1235 && msg.payload_len == 0);
            }
        }
    }
    CHECK(got == 2);
    CHECK(d.frames_ok == 2 && d.frames_bad_cobs + d.frames_too_short + d.frames_bad_crc == 1);

    // Corrupted payload byte -> CRC failure, stream recovers.
    h.seq = 1;
    size_t n = dl_frame_encode(&h, payload, (size_t)plen, stream, sizeof(stream));
    stream[3] ^= 0x01;
    if (stream[3] == 0) stream[3] = 0x80;
    uint32_t bad_before = d.frames_bad_crc + d.frames_bad_cobs;
    for (size_t i = 0; i < n; i++) CHECK(!dl_deframer_push(&d, stream[i], &msg));
    CHECK(d.frames_bad_crc + d.frames_bad_cobs == bad_before + 1);

    // Oversized frame -> dropped at its delimiter, then the next frame decodes.
    for (size_t i = 0; i < DL_MAX_ENCODED + 10; i++) CHECK(!dl_deframer_push(&d, 0x42, &msg));
    CHECK(!dl_deframer_push(&d, 0x00, &msg));
    CHECK(d.frames_too_long == 1);
    n = dl_frame_encode(&h, payload, (size_t)plen, stream, sizeof(stream));
    bool ok = false;
    for (size_t i = 0; i < n; i++) ok |= dl_deframer_push(&d, stream[i], &msg);
    CHECK(ok && msg.hdr.seq == 1);

    // Largest payload round-trips; one byte more is refused.
    static uint8_t big[DL_MAX_PAYLOAD + 1];
    for (size_t i = 0; i < sizeof(big); i++) big[i] = (uint8_t)i;
    n = dl_frame_encode(&h, big, DL_MAX_PAYLOAD, stream, sizeof(stream));
    CHECK(n > 0 && n <= DL_MAX_ENCODED);
    ok = false;
    for (size_t i = 0; i < n; i++) ok |= dl_deframer_push(&d, stream[i], &msg);
    CHECK(ok && msg.payload_len == DL_MAX_PAYLOAD && memcmp(msg.payload, big, DL_MAX_PAYLOAD) == 0);
    CHECK(dl_frame_encode(&h, big, DL_MAX_PAYLOAD + 1, stream, sizeof(stream)) == 0);
}

static void test_command_auth(void) {
    uint8_t key[32];
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)i;
    uint8_t covered[18];
    for (int i = 0; i < 18; i++) covered[i] = (uint8_t)i;

    // Cross-language vector - ground/tests/test_auth.py checks the same value.
    uint8_t mac[8], want[8];
    cmd_auth_compute_mac(key, 0x12345678, covered, sizeof(covered), mac);
    from_hex("39b5cea4bef29f72", want, 8);
    CHECK(memcmp(mac, want, 8) == 0);

    cmd_auth_t a;
    const uint8_t *cached = NULL;
    uint8_t cached_len = 0;

    cmd_auth_init(&a, NULL, 0x12345678);
    CHECK(cmd_auth_check(&a, 1, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_NO_KEY);

    cmd_auth_init(&a, key, 0x12345678);
    uint8_t bad[8]; memcpy(bad, mac, 8); bad[7] ^= 1;
    CHECK(cmd_auth_check(&a, 1, covered, sizeof(covered), bad, &cached, &cached_len) == CMD_AUTH_BAD_MAC);

    // Different nonce (a new boot) -> the same frame no longer authenticates.
    cmd_auth_t other;
    cmd_auth_init(&other, key, 0x12345679);
    CHECK(cmd_auth_check(&other, 1, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_BAD_MAC);

    // First command of a session: any seq is accepted. The MAC here is only
    // over `covered`, so the seq argument varies independently in this test.
    CHECK(cmd_auth_check(&a, 100, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
    const uint8_t ack100[] = {0xAA, 0x01};
    cmd_auth_record(&a, 100, ack100, sizeof(ack100));

    CHECK(cmd_auth_check(&a, 100, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_RETRY);
    CHECK(cached_len == 2 && memcmp(cached, ack100, 2) == 0);
    CHECK(cmd_auth_check(&a, 99, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_REPLAY);
    CHECK(cmd_auth_check(&a, 101, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
    CHECK(cmd_auth_check(&a, (uint16_t)(100 + 32767), covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
    CHECK(cmd_auth_check(&a, (uint16_t)(100 + 32768), covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_REPLAY);

    // Cache holds the last 4: once 101..104 have run, 100 is evicted - a
    // late copy of it is now just an old seq, dropped as a replay.
    for (uint16_t s = 101; s <= 104; s++) {
        CHECK(cmd_auth_check(&a, s, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
        cmd_auth_record(&a, s, ack100, 1);
    }
    CHECK(cmd_auth_check(&a, 100, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_REPLAY);
    CHECK(cmd_auth_check(&a, 101, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_RETRY);
    CHECK(cmd_auth_check(&a, 104, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_RETRY);

    // Wrap-around: 65534 -> 65535 -> 0 -> 1 are all newer in turn.
    cmd_auth_t w;
    cmd_auth_init(&w, key, 0x12345678);
    const uint16_t seqs[] = {65534, 65535, 0, 1};
    for (int i = 0; i < 4; i++) {
        CHECK(cmd_auth_check(&w, seqs[i], covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
        cmd_auth_record(&w, seqs[i], ack100, 1);
    }
    CHECK(cmd_auth_check(&w, 2, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_EXECUTE);
    // 65533 was never run and is behind 1 -> replay, not a retry.
    CHECK(cmd_auth_check(&w, 65533, covered, sizeof(covered), mac, &cached, &cached_len) == CMD_AUTH_REPLAY);
}

static void test_fuzz(void) {
    static uint8_t buf[600];
    static dl_deframer_t d;
    static dl_message_t msg;
    dl_deframer_init(&d);

    for (int t = 0; t < 200000; t++) {
        size_t len = rng() % sizeof(buf);
        for (size_t i = 0; i < len; i++) buf[i] = (uint8_t)rng();
        golden_rl_fuzz(buf, len);
        golden_dl_fuzz(buf, len);
        golden_lg_fuzz(buf, len);

        radio_frame_view_t v;
        if (radio_frame_parse(buf, len, &v) == RADIO_FRAME_OK) {
            CHECK(v.payload_len + RADIO_FRAME_OVERHEAD == len);
        }

        uint8_t out[600];
        (void)cobs_decode(buf, len, out, rng() % sizeof(out));

        for (size_t i = 0; i < len; i++) {
            (void)dl_deframer_push(&d, (rng() % 64 == 0) ? 0 : buf[i], &msg);
        }
    }
}

int main(void) {
    failures += golden_rl_run();
    failures += golden_dl_run();
    failures += golden_lg_run();
    test_crc32();
    test_sha256_hmac();
    test_cobs();
    test_radio_frame();
    test_dl_framing();
    test_command_auth();
    test_fuzz();

    printf(failures ? "test_proto: %d FAILED\n" : "test_proto: all passed\n", failures);
    return failures ? 1 : 0;
}
