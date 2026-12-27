#pragma once
#include <stdint.h>

// Same dependency rules as nvn_feedback.inc, tf_order. Metal 3 closes
// the pass on a conflict so the existing alias fence covers the next draw.
typedef struct { uint64_t lo, hi; } legacy_tf_span;
typedef struct {
    legacy_tf_span r[48], w[4];
    unsigned nr, nw;
} legacy_tf_access;
typedef struct {
    legacy_tf_span r[1024], w[512];
    unsigned nr, nw;
} legacy_tf_batch;

static inline int legacy_tf_span_add(legacy_tf_span *v, unsigned *n, unsigned cap,
                                     uint64_t address, uint64_t bytes) {
    if (!address && !bytes) return 1;
    if (!address || !bytes || address > UINT64_MAX - bytes || *n >= cap) return 0;
    v[(*n)++] = (legacy_tf_span){address, address + bytes};
    return 1;
}
static inline int legacy_tf_hits(legacy_tf_span a, const legacy_tf_span *v, unsigned n) {
    for (unsigned i = 0; i < n; ++i)
        if (a.lo < v[i].hi && v[i].lo < a.hi) return 1;
    return 0;
}
static inline int legacy_tf_join(legacy_tf_batch *p, const legacy_tf_access *a) {
    if (!a->nw || a->nr > 48 || a->nw > 4 ||
        p->nr > 1024 - a->nr || p->nw > 512 - a->nw) return 0;
    for (unsigned i = 0; i < a->nr; ++i)
        if (legacy_tf_hits(a->r[i], p->w, p->nw)) return 0;
    for (unsigned i = 0; i < a->nw; ++i)
        if (legacy_tf_hits(a->w[i], p->r, p->nr) ||
            legacy_tf_hits(a->w[i], p->w, p->nw)) return 0;
    for (unsigned i = 0; i < a->nr; ++i) p->r[p->nr++] = a->r[i];
    for (unsigned i = 0; i < a->nw; ++i) p->w[p->nw++] = a->w[i];
    return 1;
}
