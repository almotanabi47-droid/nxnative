#include "../../gfx/nvn/legacy/nvn_present_pressure.h"
#include <assert.h>
#include <stdio.h>

int main(void) {
    classic_present_pressure p = {0};
    for (int i = 1; i <= 40; ++i) assert(!classic_note_present(&p, i, false, .015));
    assert(!classic_note_present(&p, 41, false, .20));
    assert(!classic_note_present(&p, 42, false, .20));
    assert(!classic_note_present(&p, 44, false, .20));
    assert(!classic_note_present(&p, 43, false, .20));
    assert(!classic_note_present(&p, 45, false, .20));
    assert(classic_note_present(&p, 46, false, .20));
    assert(classic_acquire_target(0, 8, true) == 0);
    assert(classic_acquire_target(10, 8, true) == 10);
    assert(classic_acquire_target(6, 8, p.limit) == 8);
    for (int i = 47; i <= 60; ++i) assert(classic_note_present(&p, i, true, .15));
    for (int i = 61; i <= 67; ++i) assert(classic_note_present(&p, i, true, .04));
    assert(classic_note_present(&p, 68, false, .19));
    for (int i = 69; i <= 75; ++i) assert(classic_note_present(&p, i, true, .04));
    assert(!classic_note_present(&p, 76, true, .04));
    assert(classic_acquire_target(6, 8, p.limit) == 6);
    puts("LINK late-present pacing tests passed");
}
