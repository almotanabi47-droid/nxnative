#pragma once

// The size of a texture's ZCull save area (SaveZCullData / RestoreZCullData). The host does no ZCull and never touches the area, but games allocate it from their own pools.
// Matches NVN's non-adaptive ZCull calculation (Switch 1 SDK 17.5.9 sdk+0x468fa0 / 0x49a010, Switch 2 SDK 21 sdk+0x5ec120) with Tegra X1 GM20B parameters
// (width_align=32, height_align=32, pixel_squares_by_aliquots=1024, region_byte_multiplier=32, region_header_size=32, subregion_header_size=192):
//   aliquots = ceil(align32(w) * align32(h) / 1024) * layers = ceil(w / 32) * ceil(h / 32) * layers
//   size     = aliquots * 32 + 224   (0 for non-depth/stencil formats; STENCIL8 requires NVN_TEXTURE_FLAGS_ZCULL_SUPPORT_STENCIL)
// Cuphead (Unity 2017.4) broke when this returned 0 (its pool allocator gave a zero-size block the offset of a live block). SULFUR (Unity, SDK 22.2.13) broke when the
// previous 8-byte/tile placeholder returned 0x4000 for 1920x1080 instead of 0xffe0: Unity sized its swapchain pool to 4 * 0x870000 + align_4k(zcull) = 0x21c4000, then
// allocated depth (+0), ZCull (+0x870000..0x874000), and three 64 KiB-aligned compressible color targets (+0x880000, +0x10f0000, third overflows -> offset -1). With 0xffe0
// Unity sizes the pool to 0x21d0000 and all three color targets fit exactly.
static inline size_t zcull_size(const nvn_texdesc *d) {
    int has_depth = d->format >= NVN_FORMAT_DEPTH16 && d->format <= NVN_FORMAT_DEPTH32F_STENCIL8;
    int has_stencil = d->format == NVN_FORMAT_STENCIL8 && (d->flags & NVN_TEXTURE_FLAGS_ZCULL_SUPPORT_STENCIL);
    if (!has_depth && !has_stencil) return 0;
    uint64_t aliquots = (((uint64_t)d->width + 31) / 32) * (((uint64_t)d->height + 31) / 32) * (d->depth ? d->depth : 1);
    return (size_t)(aliquots * 32 + 32 + 192);
}
