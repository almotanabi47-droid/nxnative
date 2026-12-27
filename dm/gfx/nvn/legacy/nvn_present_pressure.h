#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint64_t last;
    unsigned streak;
    bool limit;
} classic_present_pressure;

// Only the presented callback updates this state. Ignore late callbacks
// from older tickets and isolated misses during loading or focus changes.
static inline bool classic_note_present(classic_present_pressure *p, uint64_t ticket,
                                        bool displayed, double age) {
    if (ticket <= p->last) return p->limit;
    if (ticket != p->last + 1) p->streak = 0;
    p->last = ticket;
    bool change = p->limit ? (displayed && age >= 0 && age < 0.090)
                           : (!displayed && age >= 0.180);
    if (!change) p->streak = 0;
    else if (++p->streak >= (p->limit ? 8u : 3u)) {
        p->limit = !p->limit;
        p->streak = 0;
    }
    return p->limit;
}

// Wait only for work already queued at acquire. Never follow a moving
// enqueue counter or shorten the caller's original fence.
static inline uint64_t classic_acquire_target(uint64_t requested, uint64_t queued, bool limit) {
    return limit && requested && requested < queued ? queued : requested;
}
