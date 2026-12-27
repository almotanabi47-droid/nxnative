#pragma once
#import <Metal/Metal.h>

// Only regular, private, single-sampled colour attachments can move to
// shader-writable storage. In particular, do not detach a buffer view.
static inline bool classic_writable_attachment(id<MTLTexture> base) {
    if (!base || base.parentTexture || base.buffer || base.storageMode != MTLStorageModePrivate ||
        (base.textureType != MTLTextureType2D && base.textureType != MTLTextureType2DArray) ||
        base.sampleCount != 1 ||
        !(base.usage & MTLTextureUsageRenderTarget) || (base.usage & MTLTextureUsageShaderWrite)) return false;
    switch (base.pixelFormat) {
    case MTLPixelFormatR8Unorm: case MTLPixelFormatRG8Unorm: case MTLPixelFormatRGBA8Unorm:
    case MTLPixelFormatR16Float: case MTLPixelFormatRG16Float: case MTLPixelFormatRGBA16Float:
    case MTLPixelFormatR32Float: case MTLPixelFormatRG32Float: case MTLPixelFormatRGBA32Float:
    case MTLPixelFormatR32Uint: case MTLPixelFormatR32Sint: case MTLPixelFormatRG11B10Float:
        return true;
    default: return false;
    }
}

// Like img_fit_for in the modern backend, build storage views from the
// allocation, not the channel-swizzled view used for sampling. Keep the
// registered mip range and layer. Never grant write access to read-only data.
static id<MTLTexture> classic_image_write_2d(id<MTLTexture> t) {
    id<MTLTexture> base = t;
    NSUInteger level = 0, slice = 0;
    while (base.parentTexture) {
        level += base.parentRelativeLevel;
        slice += base.parentRelativeSlice;
        base = base.parentTexture;
    }
    if (!(base.usage & MTLTextureUsageShaderWrite)) return nil;
    id<MTLTexture> view = [base newTextureViewWithPixelFormat:t.pixelFormat
        textureType:MTLTextureType2D levels:NSMakeRange(level, t.mipmapLevelCount)
        slices:NSMakeRange(slice, 1)];
    return (view.usage & MTLTextureUsageShaderWrite) ? view : nil;
}
