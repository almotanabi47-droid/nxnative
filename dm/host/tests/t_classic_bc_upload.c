#include "../../gfx/nvn/legacy/nvn_bc_upload.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void compare(uint32_t fmt, uint32_t w, uint32_t h) {
    uint32_t pf;
    int bpp;
    assert(nvn_bc_unpacked(fmt, &pf, &bpp));
    size_t pitch = ((w + 3) / 4) * 16 + 32;
    size_t size = pitch * ((h + 3) / 4);
    size_t stride = w * bpp + 64, bytes = stride * h + 64;
    uint8_t *src = malloc(size), *ref = malloc(bytes), *dst = malloc(bytes);
    assert(src && ref && dst);
    for (size_t i = 0; i < size; ++i) src[i] = (uint8_t)rand();
    memset(ref, 0xa5, bytes);
    memset(dst, 0xa5, bytes);
    assert(!nvn_bc_decode(fmt, src, pitch, w, h, ref, stride));
    assert(!nvn_bc_upload_decode(fmt, src, pitch, w, h, dst, stride));
    assert(!memcmp(ref, dst, bytes));
    free(src);
    free(ref);
    free(dst);
}

int main(void) {
    for (int packed = 0; packed < 2; ++packed) {
        nvn_bc_set_bc6h_rgb9e5(packed);
        for (uint32_t fmt = 0x4d; fmt <= 0x50; ++fmt) {
            compare(fmt, 7, 5);
            compare(fmt, 255, 257);
            compare(fmt, 256, 256);
            compare(fmt, 1025, 513);
            compare(fmt, 269, 277);
            compare(fmt, 4097, 17);
        }
    }
    compare(0x44, 257, 257);
    assert(nvn_bc_upload_decode(0, NULL, 0, 512, 512, NULL, 0) == -1);
    puts("BC upload matches serial output including row padding and edge blocks");
}
