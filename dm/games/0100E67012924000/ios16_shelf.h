#pragma once

// 4.04b uses x29 as a general-purpose register in these callers of the
// SDK condition wait. At the call site the SDK frame is based on x29;
// its CFA is the caller's SP. The following offsets are the caller's
// saved x29/x30 pair relative to that SP, checked against .eh_frame.
// This only locates a frame. The regular walker still checks every LR
// and must reach the original thread entry marker with a null parent.
static uintptr_t witcher_wait_record(uintptr_t fp, uintptr_t top, uintptr_t sdk_pc,
                                     uintptr_t main_pc, int worker) {
    const module_t *sdk = module_of((const void *)sdk_pc);
    const module_t *main = module_of((const void *)main_pc);
    if (!sdk || !main || strcmp(sdk->build_id, "d5a1029a57d8cd4fdf4eacad87b0cfd0") ||
        strcmp(main->build_id, "b151a224a429f9a73abb05c5a3de9468")) return 0;
    uintptr_t wait = sdk_pc - (uintptr_t)sdk->base, caller = main_pc - (uintptr_t)main->base;
    if (wait >= sdk->text_end || caller >= main->text_end || (fp & 15) || fp > top) return 0;
    unsigned delta;
    if (worker && wait == 0x1244a4 && caller == 0x14f8c) delta = 0x20 + 0x80;
    else if (worker && wait == 0x128518 && caller == 0x26dec) delta = 0x30;
    else if (worker && wait == 0x128518 && caller == 0x81ee98) delta = 0x30 + 0x440;
    else if (!worker && wait == 0x128518 && (caller == 0x496064 || caller == 0x495e00))
        delta = 0x30 + 0xb460;
    else return 0;
    return top - fp >= delta + 16 ? fp + delta : 0;
}
