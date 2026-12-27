#include "../../ios/Sources/DmFrameStats.h"
#include <assert.h>
#include <stdio.h>

int main(void) {
    DmFrameSnapshot a = {100, 140, 90, 5, 1, 1}, b = {130, 170, 106, 5, 1, 1};
    DmFrameDelta d;
    assert(dm_frame_delta(a, b, 1, &d));
    assert(d.submitted == 30 && d.real == 16 && d.generated == 14);
    b.shown = 140; b.real = 90;
    assert(dm_frame_delta(a, b, 1, &d) && !d.generated && !d.real);
    b.shown = 148; b.real = 98;
    assert(dm_frame_delta(a, b, 1, &d) && d.real == 8 && !d.generated);
    assert(!dm_frame_delta(a, b, 1.5, &d));
    assert(!dm_frame_delta(a, b, 0, &d));
    b.focus_since++;
    assert(!dm_frame_delta(a, b, 1, &d));
    b.focus_since--; b.active = 0;
    assert(!dm_frame_delta(a, b, 1, &d));
    b.active = 1; b.enabled = 0;
    assert(!dm_frame_delta(a, b, 1, &d));
    b.enabled = 1; b.shown--;
    assert(!dm_frame_delta(a, b, 1, &d));
    b.shown = 149; b.submitted = 0;
    assert(!dm_frame_delta(a, b, 1, &d));
    puts("Frame generation presentation counts passed");
}
