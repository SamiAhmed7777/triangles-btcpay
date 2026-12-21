/* Isolated-chain fixture helper. Link only the pinned classic hash9_crypto
 * library. No networking, wallet, RPC, or production mining integration. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sph_blake.h"
#include "sph_bmw.h"
#include "sph_groestl.h"
#include "sph_skein.h"
#include "sph_jh.h"
#include "sph_keccak.h"
#include "sph_luffa.h"
#include "sph_cubehash.h"
#include "sph_shavite.h"
#include "sph_simd.h"
#include "sph_echo.h"
#include "sph_hamsi.h"
#include "sph_fugue.h"

static int unhex(const char *str, uint8_t *dst, size_t len) {
    if (strlen(str) != 2 * len) return 0;
    for (size_t i = 0; i < len; ++i) {
        unsigned v = 0;
        for (size_t j = 0; j < 2; ++j) {
            char x = str[i * 2 + j];
            unsigned n;
            if (x >= '0' && x <= '9') n = (unsigned)(x - '0');
            else if (x >= 'a' && x <= 'f') n = (unsigned)(x - 'a' + 10);
            else return 0;
            v = v * 16 + n;
        }
        dst[i] = (uint8_t)v;
    }
    return 1;
}

static void hash9(const uint8_t header[80], uint8_t result[32]) {
    uint8_t h[13][64];
    #define ROUND(alg, i, data, n) do { \
        sph_##alg##512_context c; sph_##alg##512_init(&c); \
        sph_##alg##512(&c, data, n); sph_##alg##512_close(&c, h[i]); \
    } while (0)
    ROUND(blake, 0, header, 80);
    ROUND(bmw, 1, h[0], 64);
    ROUND(groestl, 2, h[1], 64);
    ROUND(skein, 3, h[2], 64);
    ROUND(jh, 4, h[3], 64);
    ROUND(keccak, 5, h[4], 64);
    ROUND(luffa, 6, h[5], 64);
    ROUND(cubehash, 7, h[6], 64);
    ROUND(shavite, 8, h[7], 64);
    ROUND(simd, 9, h[8], 64);
    ROUND(echo, 10, h[9], 64);
    ROUND(hamsi, 11, h[10], 64);
    ROUND(fugue, 12, h[11], 64);
    #undef ROUND
    memcpy(result, h[12], 32);
}

static void display_hash(const uint8_t hash[32], char text[65]) {
    for (size_t i = 0; i < 32; ++i)
        (void)snprintf(text + 2 * i, 3, "%02x", hash[31 - i]);
}

static int meets_fixture_limit(const uint8_t h[32]) {
    /* Compact 0x2000ffff, exact little-endian target. */
    static const uint8_t target[32] = {[29] = 0xff, [30] = 0xff};
    for (int i = 31; i >= 0; --i) {
        if (h[i] < target[i]) return 1;
        if (h[i] > target[i]) return 0;
    }
    return 1;
}

int main(int argc, char **argv) {
    uint8_t header[80], result[32];
    char text[65];
    if (argc != 3 || !unhex(argv[2], header, sizeof(header))) return 2;
    if (strcmp(argv[1], "hash") == 0) {
        hash9(header, result); display_hash(result, text);
        puts(text); return 0;
    }
    if (strcmp(argv[1], "fixture-nonce") != 0 ||
        memcmp(header + 72, "\xff\xff\x00\x20", 4) != 0) return 2;
    /* Bound fixture work and accept only genesis-era proof limit. */
    for (uint32_t n = 0; n < 65536; ++n) {
        header[76] = (uint8_t)n; header[77] = (uint8_t)(n >> 8);
        header[78] = (uint8_t)(n >> 16); header[79] = (uint8_t)(n >> 24);
        hash9(header, result);
        if (meets_fixture_limit(result)) {
            display_hash(result, text);
            printf("%u %s\n", (unsigned)n, text);
            return 0;
        }
    }
    return 1;
}
