// Offscreen regression for the two classic Metal presenters. Build once with
// DM_ZA_RETAINED_202_INPUTS and once with DM_CLASSIC_FRAMEGEN. Link host_msl.m
// with the matching generated host_msl_gen.h and Metal, QuartzCore, Foundation.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
#include <stdatomic.h>
#include <assert.h>
#include <pthread.h>
#include "host_msl.h"

#define MLOG(...) fprintf(stderr, __VA_ARGS__), fputc('\n', stderr)
#define classic_track_command(b) (b)
#define classic_track_drawable(b) (b)
static id<MTLDevice> g_dev;
static id<MTLCommandQueue> g_q;
static dispatch_group_t group;
static uint64_t now_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static id<MTLTexture> present_raw_src(id<MTLTexture> src) { return src; }
static int present_encode_m4(id<MTLCommandBuffer> cb, id<MTLTexture> src, id<MTLTexture> dst, const int *crop, int slot) {
    abort();  // The test layer intentionally supplies no drawable.
}
static int classic_compile_async(dispatch_queue_t q, dispatch_block_t work) {
    dispatch_group_async(group, q, work);
    return 1;
}
static int timing, maximum = 60;
static int focus = 1;
static uint64_t since;
int dm_focus_now(void) { return focus; }
uint64_t dm_focus_in_since(void) { return since; }
int front_screen_max_fps(void) { return maximum; }
int dm_za_framegen_ready(void) { return 1; }
int dm_za_framegen_timing(int on) { timing = on; return 1; }
@interface NoDrawable : NSObject
@end
@implementation NoDrawable
- (id<CAMetalDrawable>)nextDrawable { return nil; }
@end
static double test_time;
static double fg_time(void) { return test_time ? test_time : CACurrentMediaTime(); }
#define CACurrentMediaTime fg_time
#include "oot16/nvn_fg_legacy.inc"
#undef CACurrentMediaTime

enum { W = 1280, H = 720, SW = 1920, SH = 1080 };
static uint32_t pixels[SH][SW];
static void finish(id<MTLCommandBuffer> cb) {
    [cb commit];
    [cb waitUntilCompleted];
    assert(!cb.error && !atomic_load(&g_classic_fg_failed));
}

int main(void) {
    @autoreleasepool {
        group = dispatch_group_create();
        g_dev = MTLCreateSystemDefaultDevice();
        if (!g_dev) return 77;
        g_q = [g_dev newCommandQueue];
        CAMetalLayer *layer = (id)[NoDrawable new];
        MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                    width:SW height:SH mipmapped:NO];
        d.storageMode = MTLStorageModeShared;
        id<MTLTexture> src = [g_dev newTextureWithDescriptor:d];
        id<MTLBuffer> out = [g_dev newBufferWithLength:W*H*4 options:MTLResourceStorageModeShared];
        int crop[4] = {0, 0, W, H};
        double half = 0;
        mtl_set_framegen(1);
        oot_fg_present_halfway(layer, src, crop, 1./60, &half);
        assert(!timing && !g_oot_fg_seq);
        assert(dispatch_group_wait(group, dispatch_time(DISPATCH_TIME_NOW, 5*NSEC_PER_SEC)) == 0);
        oot_fg_present_halfway(layer, src, crop, 1./60, &half);
        assert(mtl_get_framegen() && !g_oot_fg_seq);
#ifdef DM_ZA_RETAINED_202_INPUTS
        assert(timing);
        const double period = 1./30;
#else
        assert(!timing);
        maximum = 120;
        const double period = 1./60;
#endif
        // One moving square and one stationary HUD element. Check six
        // midpoints so all three history slots are reused at least once.
        int modes = 2;
#ifndef DM_ZA_RETAINED_202_INPUTS
        modes = 3;
        classic_fg_cadence c = {0};
        assert(classic_fg_admit(&c, 0, period));
        for (int i = 0; i < 24; ++i) classic_fg_admit(&c, .021, period);
        assert(c.quota == 1);
        int emitted = 0;
        for (int i = 0; i < 12; ++i) emitted += classic_fg_admit(&c, .021, period);
        assert(emitted == 3);
        for (int i = 0; i < 108; ++i) classic_fg_admit(&c, period, period);
        assert(c.quota == 4);
#endif
        for (int budgeted = 0; budgeted < modes; ++budgeted) {
          if (budgeted == 2) {
            // Start a fresh offscreen sequence before the no-drawable watchdog expires.
            atomic_store(&g_oot_fg_reset_req, 1);
            for (int i = 0; i < 8; ++i) oot_fg_gpu_note(.008, W, H, 1./60, 1);
            assert(atomic_load(&g_oot_fg_budgeted) == 2);
          } else if (budgeted) {
            for (int i = 0; i < 8; ++i) oot_fg_gpu_note(i ? 0.004 : 0.050, W, H, period, 0);
            assert(!atomic_load(&g_oot_fg_budgeted));
#ifdef DM_ZA_RETAINED_202_INPUTS
            for (int i = 0; i < 8; ++i) oot_fg_gpu_note(0.050, W, H, period, 0);
#else
            // Cold village vs. hot village at 30 Hz. A few spikes alone
            // must not trigger a permanent switch to the cheaper pick pass.
            for (int i = 0; i < 8; ++i) oot_fg_gpu_note(i < 5 ? .0138 : .006, W, H, 1./30, 0);
            assert(!atomic_load(&g_oot_fg_budgeted));
            for (int i = 0; i < 8; ++i) oot_fg_gpu_note(i < 6 ? .0138 : .006, W, H, 1./30, 0);
#endif
            assert(atomic_load(&g_oot_fg_budgeted));
          }
          uint64_t start_seq = g_oot_fg_seq;
          for (int i = 0; i < 12; i++) @autoreleasepool {
            int x0 = 200 + i*16;
            for (int y = 288; y < 352; y++) for (int x = 0; x < W; x++)
                pixels[y][x] = ((x >= x0 && x < x0+64) || (x >= 920 && x < 984)) ? 0xffffffff : 0xff000000;
            if (i >= 7) {
                // Pan by eight pixels per frame. Periodic detail reveals
                // aliasing that a single high-contrast rectangle misses.
                for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
                    int u = x + 8*i;
                    int value = ((u/16+y/16)%2)*117 + (u*3+y*5)%121;
                    if (y < 40 && x >= 20 && x < 380) value = x%7 == 0 ? 240 : 25;
                    pixels[y][x] = 0xff000000 | (value*0x010101);
                }
            }
            [src replaceRegion:MTLRegionMake2D(0, 0, SW, SH) mipmapLevel:0 withBytes:pixels bytesPerRow:SW*4];
            if (i) g_oot_fg_last_ts = CACurrentMediaTime() - period;
            oot_fg_present_halfway(layer, src, crop, period, &half);
            assert(g_oot_fg_seq == start_seq + i+1);
            assert(g_oot_fgw_lw[0] == W/(budgeted == 2 ? 8 : 4));
#ifndef DM_ZA_RETAINED_202_INPUTS
            assert(!classic_direct_midpoint(0) && !classic_direct_midpoint(2));
            assert(classic_direct_midpoint(3) == (budgeted == 2));
#endif
            assert(g_oot_fgw_msel.width == W/(budgeted ? 4 : 2));
            oot_fg_slot *slot = &g_oot_fg_ring[g_oot_fg_seq % OOT_FG_RING];
            assert(slot->w == W && slot->h == H);
            id<MTLCommandBuffer> cb = [g_q commandBuffer];
            if (!i) { finish(cb); continue; }
            id<MTLBlitCommandEncoder> enc = [cb blitCommandEncoder];
            [enc copyFromTexture:slot->gen sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                      sourceSize:MTLSizeMake(W,H,1) toBuffer:out destinationOffset:0
                      destinationBytesPerRow:W*4 destinationBytesPerImage:W*H*4];
            [enc endEncoding];
            finish(cb);
            uint32_t *px = out.contents;
            if (i >= 7) {
                if (i < 9) continue; // replace the previous scene's history
                double error = 0;
                for (int y = 50; y < H-12; ++y) for (int x = 12; x < W-12; ++x)
                    error += fabs((double)(px[y*W+x]&255) - (pixels[y][x-4]&255));
                assert(error / ((H-62)*(W-24)) < 2.0);
                for (int y = 0; y < 38; ++y) for (int x = 23; x < 377; ++x)
                    assert((px[y*W+x]&255) == (pixels[y][x]&255));
                continue;
            }
            double sum[2] = {0}, weight[2] = {0};
            for (int y = 292; y < 348; y++) for (int x = 0; x < W; x++) {
                int k = x >= 600;
                double v = px[y*W+x] & 255;
                weight[k] += v;
                sum[k] += v*x;
            }
            assert(weight[0] && weight[1]);
            assert(fabs(sum[0]/weight[0] - x0 - 23.5) < 2.0);
            assert(fabs(sum[1]/weight[1] - 951.5) < 0.5);
          }
        }
        mtl_set_framegen(0);
        oot_fg_present_halfway(layer, src, crop, period, &half);
        assert(!timing && !mtl_get_framegen());
#if defined(DM_CLASSIC_FRAMEGEN) && !defined(DM_ZA_RETAINED_202_INPUTS)
        assert(!classic_uncapped_period(0.250, 120));
        assert(!classic_uncapped_period(1./90, 120));
        assert(!classic_uncapped_period(1./60, 60));
        assert(classic_uncapped_period(1./60, 120) == 1./60);
        assert(classic_uncapped_period(1./30, 60) == 1./30);
        mtl_set_framegen(1);
        test_time = 10;
        for (int j = 0; j < 35; j++) {
            test_time += 0.250;
            oot_fg_present_halfway(layer, src, crop, 0, &half);
        }
        assert(mtl_get_framegen());
        uint64_t before = g_oot_fg_seq;
        test_time += 0.035;
        oot_fg_present_halfway(layer, src, crop, 0, &half);
        test_time = 0;
        finish([g_q commandBuffer]);
        assert(g_oot_fg_seq == before + 1);
        mtl_set_framegen(0);
        oot_fg_present_halfway(layer, src, crop, 0, &half);
#endif
        maximum = 60;
        mtl_set_framegen(1);
        for (int j = 0; j < 30; j++) oot_fg_present_halfway(layer, src, crop, 1./60, &half);
        assert(!timing && !mtl_get_framegen());
        mtl_set_framegen(1);
        // Loading pauses and app suspension produce gaps outside the valid
        // interpolation window. No midpoint was attempted on these frames.
        for (int j = 0; j < 35; j++) @autoreleasepool {
            uint64_t submitted = g_oot_fg_seq;
            g_oot_fg_last_ts = CACurrentMediaTime() - 0.250;
            oot_fg_present_halfway(layer, src, crop, 1./30, &half);
            if (j) assert(submitted == g_oot_fg_seq);
            finish([g_q commandBuffer]);
            assert(mtl_get_framegen());
        }
        // iPadOS resumes the queue in the inactive state. No drawable
        // attempts should consume the watchdog or the first active frame.
        focus = 2;
        uint64_t suspended = g_oot_fg_seq;
        for (int j = 0; j < 40; j++)
            assert(!oot_fg_present_halfway(layer, src, crop, 1./30, &half));
        assert(suspended == g_oot_fg_seq && mtl_get_framegen());
        focus = 1;
        ++since;
        // Once the input is continuous again the NoDrawable layer must
        // still trip the actual delivery watchdog.
        for (int j = 0; j < 32; j++) @autoreleasepool {
            g_oot_fg_last_ts = CACurrentMediaTime() - 1./30;
            oot_fg_present_halfway(layer, src, crop, 1./30, &half);
            id<MTLCommandBuffer> cb = [g_q commandBuffer];
            [cb commit];
            [cb waitUntilCompleted];
        }
        assert(!timing && !mtl_get_framegen() && !atomic_load(&g_classic_fg_failed));
        assert(!atomic_load(&g_classic_fg_request));
        mtl_set_framegen(1);
        oot_fg_present_halfway(layer, src, crop, 1./30, &half);
        finish([g_q commandBuffer]);
        assert(mtl_get_framegen());
        mtl_set_framegen(0);
        oot_fg_present_halfway(layer, src, crop, 1./30, &half);
        oot_fg_release();
    }
    return 0;
}
