/* stb_image decoding demo — per-function work profiling with rucks */
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WIDTH  1024
#define HEIGHT 1024
#define CHANNELS 3

int main(void) {
    /* Generate a synthetic image: gradient with noise */
    int size = WIDTH * HEIGHT * CHANNELS;
    unsigned char *pixels = malloc(size);
    unsigned int seed = 42;
    for (int y = 0; y < HEIGHT; y++) {
        for (int x = 0; x < WIDTH; x++) {
            int idx = (y * WIDTH + x) * CHANNELS;
            seed = seed * 1103515245 + 12345;
            unsigned char noise = (seed >> 16) & 0x3F;
            pixels[idx + 0] = (unsigned char)(x * 255 / WIDTH) + noise;
            pixels[idx + 1] = (unsigned char)(y * 255 / HEIGHT) + noise;
            pixels[idx + 2] = (unsigned char)(128) + noise;
        }
    }

    /* Encode to PNG in memory */
    int png_len;
    unsigned char *png_data = stbi_write_png_to_mem(
        pixels, WIDTH * CHANNELS, WIDTH, HEIGHT, CHANNELS, &png_len);
    if (!png_data) {
        fprintf(stderr, "PNG encode failed\n");
        return 1;
    }
    fprintf(stderr, "encoded: %dx%d PNG, %d bytes\n", WIDTH, HEIGHT, png_len);

    /* Decode from memory */
    int w, h, c;
    unsigned char *decoded = stbi_load_from_memory(
        png_data, png_len, &w, &h, &c, CHANNELS);
    if (!decoded) {
        fprintf(stderr, "decode failed: %s\n", stbi_failure_reason());
        return 1;
    }
    fprintf(stderr, "decoded: %dx%d, %d channels\n", w, h, c);

    /* Verify dimensions */
    if (w != WIDTH || h != HEIGHT) {
        fprintf(stderr, "dimension mismatch!\n");
        return 1;
    }
    fprintf(stderr, "round-trip: OK\n\n");

    /* Report */
    fprintf(stderr, "=== global counters ===\n");
    rucks_report();
    fprintf(stderr, "\n=== per-function loop work ===\n");
    rucks_pf_report();

    stbi_image_free(decoded);
    STBI_FREE(png_data);
    free(pixels);
    return 0;
}
