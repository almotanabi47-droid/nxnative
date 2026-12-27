#pragma once
#include "../../tex/nvn_bcdec.h"
#include <dispatch/dispatch.h>

#ifdef __OBJC__
#import <Metal/Metal.h>
#include <string.h>

// A single compatibility build may run on older iPads and newer phones.
// Use the live device's capabilities, regardless of the deployment target.
static inline int nvn_needs_bc_fallback(id<MTLDevice> device, const char *force) {
    if (force && *force && strcmp(force, "0")) return 1;
    if (@available(macOS 11.0, iOS 16.4, tvOS 16.4, *))
        return ![device supportsBCTextureCompression];
    return 1;
}
#endif

// The compressed source has already been linearized, and both buffers
// remain owned by the encoder until the synchronous apply returns.
static inline int nvn_bc_upload_decode(uint32_t fmt, const uint8_t *src, size_t pitch,
                                       uint32_t w, uint32_t h, uint8_t *dst, size_t stride) {
    if (fmt < 0x4d || fmt > 0x50 || h < 16 || (uint64_t)w * h < 65536)
        return nvn_bc_decode(fmt, src, pitch, w, h, dst, stride);

    // Only split large BC7/BC6H images. Align cuts to block boundaries so
    // exactly one worker handles the last partial row and its edge pixels.
    const size_t rows = ((size_t)h + 3) / 4;
    int errors[4];
    int *result = errors;
    dispatch_apply(4, DISPATCH_APPLY_AUTO, ^(size_t i) {
        size_t first = rows * i / 4;
        size_t end = i == 3 ? h : (rows * (i + 1) / 4) * 4;
        result[i] = nvn_bc_decode(fmt, src + first * pitch, pitch, w,
                                  (uint32_t)(end - first * 4),
                                  dst + first * 4 * stride, stride);
    });
    return errors[0] | errors[1] | errors[2] | errors[3];
}
