/* miniz compression demo — per-function work profiling with rucks */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "miniz.h"

#define DATA_SIZE (1 << 20)  /* 1 MB */

int main(void) {
    /* Generate text-like data — moderately compressible */
    unsigned char *original = malloc(DATA_SIZE);
    const char *words[] = {
        "the ", "quick ", "brown ", "fox ", "jumps ", "over ",
        "lazy ", "dog ", "and ", "then ", "runs ", "back ",
        "to ", "start ", "again ", "while ", "counting ",
    };
    int nwords = sizeof(words) / sizeof(words[0]);
    int pos = 0;
    unsigned int seed = 42;
    while (pos < DATA_SIZE) {
        seed = seed * 1103515245 + 12345;
        const char *w = words[(seed >> 16) % nwords];
        int len = strlen(w);
        if (pos + len > DATA_SIZE) len = DATA_SIZE - pos;
        memcpy(original + pos, w, len);
        pos += len;
    }

    /* Compress */
    mz_ulong comp_len = compressBound(DATA_SIZE);
    unsigned char *compressed = malloc(comp_len);

    int rc = compress(compressed, &comp_len, original, DATA_SIZE);
    if (rc != MZ_OK) {
        fprintf(stderr, "compress failed: %d\n", rc);
        return 1;
    }

    /* Decompress */
    mz_ulong decomp_len = DATA_SIZE;
    unsigned char *decompressed = malloc(decomp_len);

    rc = uncompress(decompressed, &decomp_len, compressed, comp_len);
    if (rc != MZ_OK) {
        fprintf(stderr, "uncompress failed: %d\n", rc);
        return 1;
    }

    /* Verify */
    if (memcmp(original, decompressed, DATA_SIZE) != 0) {
        fprintf(stderr, "data mismatch!\n");
        return 1;
    }

    /* Summary */
    fprintf(stderr, "original:   %d bytes\n", DATA_SIZE);
    fprintf(stderr, "compressed: %lu bytes (%.1f%%)\n",
            (unsigned long)comp_len, 100.0 * comp_len / DATA_SIZE);
    fprintf(stderr, "round-trip: OK\n\n");

    /* Report work counters */
    fprintf(stderr, "=== global counters ===\n");
    rucks_report();
    fprintf(stderr, "\n=== per-function loop work ===\n");
    rucks_pf_report();

    free(original);
    free(compressed);
    free(decompressed);
    return 0;
}
