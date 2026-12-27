#pragma once
#include <stdint.h>

typedef struct {
    uint64_t submitted, shown, real, focus_since;
    int enabled, active;
} DmFrameSnapshot;

typedef struct {
    uint64_t submitted, real, generated;
} DmFrameDelta;

// The engine and drawable counters advance independently. A generated
// picture can replace a discarded real picture even when shown == submitted.
static inline int dm_frame_delta(DmFrameSnapshot prev, DmFrameSnapshot cur,
                                 double seconds, DmFrameDelta *out) {
    if (!(seconds > 0 && seconds < 1.5) || !prev.active || !cur.active ||
        prev.focus_since != cur.focus_since || prev.enabled != cur.enabled ||
        cur.submitted < prev.submitted || cur.real < prev.real ||
        prev.shown < prev.real || cur.shown < cur.real ||
        cur.shown - cur.real < prev.shown - prev.real) return 0;
    out->submitted = cur.submitted - prev.submitted;
    out->real = cur.real - prev.real;
    out->generated = (cur.shown - cur.real) - (prev.shown - prev.real);
    return 1;
}
