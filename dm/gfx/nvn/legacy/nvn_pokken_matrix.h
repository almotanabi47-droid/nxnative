#pragma once
#include <string.h>
#include <stdint.h>

// cb_extent.py proves the complete vertex cbuf 1 read set lies in
// [0,64) for these effect.drp programs on both signed chains. The
// reflection's "fixed" field alone does not rule out indexed reads.
// Require the exact program variant and chain; new translations opt out.
static inline int pokken_matrix64(const char *chain, const char *key) {
    if (!chain || !key || (strcmp(chain, "1deb92fd5515") && strcmp(chain, "3fa577586319"))) return 0;
    static const char keys[][19] = {
        "0eac9f87c11508d8_b",
        "23c0d632c57be22a_b",
        "2bfd0457b9cd8d28_b",
        "44ac88098380cf26_b",
        "44c500f25079e1b1_b",
        "51673268b88b7d8b_b",
        "51cca335d16bb1a8_b",
        "653714ee1f5a0d96_b",
        "6db7db37d2206369_b",
        "9a5be6ca41a4a18f_b",
        "cbff10a569dbffe0_b",
        "d08ed0bdb9064797_b",
        "d0ee7741ccf10818_b",
        "e666ec189441c4cd_b",
    };
    for (unsigned i = 0; i < sizeof keys / sizeof keys[0]; ++i)
        if (!strcmp(keys[i], key)) return 1;
    return 0;
}

static inline uint64_t pokken_matrix_read_size(int proven, unsigned slot, uint64_t bound) {
    return proven && slot == 1 && bound == 256 ? 64 : bound;
}
