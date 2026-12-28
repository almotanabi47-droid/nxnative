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
#ifdef DM_ARCEUS_V262144_INPUTS
int dm_arceus_elapsed_clock(void) { return 1; }
#endif
#ifdef NFS_BND2_CHAIN
static _Atomic int g_origin_ll;
#endif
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

#if defined(DM_CLASSIC_FRAMEGEN) && !defined(DM_ZA_RETAINED_202_INPUTS)
static void check_elapsed_pair_recovery(void) {
    // At 38 Hz, only known costs up to and including 5 ms get the
    // 30.5 ms recovery budget. The source alone exceeds the usual 26 ms.
    const double dt = 1. / 38;
    const struct { unsigned us; int quota; } cases[] = {
        {0, 1}, {1, 4}, {5000, 4}, {5001, 1},
    };
    for (unsigned i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
        classic_fg_cadence c = {.quota = 1};
        for (int frame = 1; frame <= 24; ++frame) {
            classic_fg_elapsed_pair(&c, dt, cases[i].us);
            assert(c.quota == (frame < 24 ? 1 : cases[i].quota));
        }
        // Both cadences admit frame 24. Count the next full cycle.
        int admitted = 0;
        for (int frame = 0; frame < 4; ++frame)
            admitted += classic_fg_elapsed_pair(&c, dt, cases[i].us);
        assert(admitted == cases[i].quota);
    }

    // One expensive window breaks the streak. Recovery needs two new ones.
    classic_fg_cadence c = {.quota = 1};
    for (int window = 1; window <= 4; ++window) {
        for (int frame = 0; frame < 12; ++frame)
            classic_fg_elapsed_pair(&c, dt, window == 2 ? 5001 : 5000);
        assert(c.quota == (window == 4 ? 4 : 1));
    }
}
#endif

#if defined(NFS_BND2_CHAIN) && defined(TEST_NFS_DOCKED)
enum { W = 1920, H = 1080, SW = 1920, SH = 1080 };
#else
enum { W = 1280, H = 720, SW = 1920, SH = 1080 };
#endif
static uint32_t pixels[SH][SW];
static void finish(id<MTLCommandBuffer> cb) {
    [cb commit];
    [cb waitUntilCompleted];
    assert(!cb.error && !atomic_load(&g_classic_fg_failed));
}

// A min/max network is determined by its output on binary inputs. Pack
// all 512 neighbourhoods into one dispatch and check both components.
static void check_motion_median(void) {
    enum { width = 32 * 3, height = 16 * 3 };
    float pixels[height][width][2];
    for (unsigned m = 0; m < 512; ++m) {
        for (unsigned bit = 0; bit < 9; ++bit) {
            float *v = pixels[3 * (m / 32) + bit / 3][3 * (m % 32) + bit % 3];
            v[0] = (m & (1u << bit)) ? 2.5f : -1.0f;
            v[1] = (m & (1u << bit)) ? -3.5f : 0.0f;
        }
    }
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG32Float
                                                width:width height:height mipmapped:NO];
    d.storageMode = MTLStorageModeShared;
    d.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
    id<MTLTexture> input = [g_dev newTextureWithDescriptor:d], output = [g_dev newTextureWithDescriptor:d];
    assert(input && output);
    MTLRegion region = MTLRegionMake2D(0, 0, width, height);
    [input replaceRegion:region mipmapLevel:0 withBytes:pixels bytesPerRow:sizeof pixels[0]];
    id<MTLCommandBuffer> cb = [g_q commandBuffer];
    id<MTLComputeCommandEncoder> ce = [cb computeCommandEncoder];
    oot_fgw_disp(ce, OOT_FGW_MEDIAN, input, output, nil, nil, nil, nil, -1, width, height);
    [ce endEncoding];
    [cb commit];
    [cb waitUntilCompleted];
    assert(cb.status == MTLCommandBufferStatusCompleted);
    [output getBytes:pixels bytesPerRow:sizeof pixels[0] fromRegion:region mipmapLevel:0];
    for (unsigned m = 0; m < 512; ++m) {
        int high = __builtin_popcount(m) >= 5;
        float *v = pixels[3 * (m / 32) + 1][3 * (m % 32) + 1];
        assert(v[0] == (high ? 2.5f : -1.0f) && v[1] == (high ? -3.5f : 0.0f));
    }
}

int main(void) {
#if defined(DM_CLASSIC_FRAMEGEN) && !defined(DM_ZA_RETAINED_202_INPUTS)
    check_elapsed_pair_recovery();
#endif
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
        assert(oot_fgw_init());
        check_motion_median();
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
        classic_fg_cadence elapsed = {0};
        assert(classic_fg_elapsed_pair(&elapsed, 0, 0)); // first snapshot has no predecessor
        for (int i = 0; i < 120; ++i)
            assert(classic_fg_elapsed_pair(&elapsed, 1./46, 6500));
        for (int i = 0; i < 24; ++i)
            classic_fg_elapsed_pair(&elapsed, .032, 11000);
        assert(elapsed.quota == 1);
        for (int i = 0; i < 36; ++i)
            classic_fg_elapsed_pair(&elapsed, .022, 8000);
        assert(elapsed.quota == 1);
        for (int i = 0; i < 36; ++i)
            classic_fg_elapsed_pair(&elapsed, .020, 6500);
        assert(elapsed.quota == 4);
        assert(classic_fg_elapsed_pair(&elapsed, .15, 10000));
        // Hot 1080p village route. Recover from a burst, then sustain
        // pairs even if adding the midpoints takes the source to 34 Hz.
        for (int i = 0; i < 24; ++i)
            classic_fg_elapsed_pair(&elapsed, .034, 3714);
        assert(elapsed.quota == 1);
        for (int i = 0; i < 23; ++i)
            classic_fg_elapsed_pair(&elapsed, 1./38, 3714);
        assert(elapsed.quota == 1);
        classic_fg_elapsed_pair(&elapsed, 1./38, 3714);
        assert(elapsed.quota == 4);
        for (int i = 0; i < 96; ++i)
            assert(classic_fg_elapsed_pair(&elapsed, 1./34, 3714));
        for (int i = 0; i < 24; ++i)
            classic_fg_elapsed_pair(&elapsed, 1./34, 7000);
        assert(elapsed.quota == 1);
        assert(classic_fg_elapsed_pair(&elapsed, .15, 10000));
        assert(!elapsed.count && !elapsed.phase);
        for (int i = 0; i < 108; ++i) classic_fg_admit(&c, period, period);
        assert(c.quota == 4);
        int limited = 0;
        for (int i = 0; i < 120; ++i)
            limited += classic_fg_admit_limit(&c, period, period, 2);
        assert(limited == 60 && c.quota == 2);
        for (int i = 0; i < 108; ++i) classic_fg_admit(&c, period, period);
        assert(c.quota == 4);
#endif
#ifdef NFS_BND2_CHAIN
        MTLTextureDescriptor *present = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:W height:H mipmapped:NO];
        present.usage = MTLTextureUsageShaderWrite | MTLTextureUsageRenderTarget;
        id<MTLTexture> target = [g_dev newTextureWithDescriptor:present];
        assert(nfs_direct_output(target, MTLPixelFormatRGBA8Unorm, W, H));
        assert(!nfs_direct_output(nil, MTLPixelFormatRGBA8Unorm, W, H));
        assert(!nfs_direct_output(target, MTLPixelFormatRGBA8Unorm_sRGB, W, H));
        assert(!nfs_direct_output(target, MTLPixelFormatRGBA8Unorm, W-1, H));
        atomic_store(&g_origin_ll, 1);
        assert(!nfs_direct_output(target, MTLPixelFormatRGBA8Unorm, W, H));
        atomic_store(&g_origin_ll, 0);
        present.usage = MTLTextureUsageRenderTarget;
        assert(!nfs_direct_output([g_dev newTextureWithDescriptor:present], MTLPixelFormatRGBA8Unorm, W, H));
        nfs_fg_load load = {0};
        // Real 1080p road and night timings. Isolated spikes and incomplete
        // GPU timestamps must not change the generation cadence.
        for (int i = 0; i < 300; ++i) {
            nfs_note_load(&load, i % 12 ? 9.5 : 20.1, period);
            assert(!load.limited && !load.pressure);
        }
        for (int i = 0; i < 12; ++i) nfs_note_load(&load, 15.6, period);
        assert(load.limited && load.pressure);
        for (int i = 0; i < 300; ++i) nfs_note_load(&load, -1, period);
        assert(load.pressure);
        for (int i = 0; i < 59; ++i) nfs_note_load(&load, 12.4, period);
        assert(load.pressure);
        nfs_note_load(&load, 12.4, period);
        assert(!load.pressure && load.limited);
        for (int i = 0; i < 300; ++i) nfs_note_load(&load, 12.4, period);
        assert(load.limited && !load.count && !load.recovery);
        for (int i = 0; i < 179; ++i) nfs_note_load(&load, 9.5, period);
        assert(load.limited);
        nfs_note_load(&load, 9.5, period);
        assert(!load.limited && !load.pressure);
        c = (classic_fg_cadence){.quota = 1, .phase = 3, .count = 11, .elapsed = .20};
        nfs_midpoint_limit(&c, 2, 2);
        assert(c.count == 11 && c.quota == 1);
        nfs_midpoint_limit(&c, 2, 4);
        assert(c.count == 0 && c.phase == 0 && c.elapsed == 0);
        for (int i = 0; i < 60; ++i) assert(classic_fg_admit(&c, period, period));
#endif
#if defined(NFS_BND2_CHAIN) || defined(DM_ARCEUS_V262144_INPUTS)
        // Both 60 Hz titles use the compact grid even on the first frame.
        for (int budgeted = 2; budgeted < modes; ++budgeted) {
#else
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
#endif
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
#if defined(NFS_BND2_CHAIN) || defined(DM_ARCEUS_V262144_INPUTS)
            assert(g_oot_fgw_msel.width == W/(budgeted == 2 ? 8 : budgeted ? 4 : 2));
#else
            assert(g_oot_fgw_msel.width == W/(budgeted ? 4 : 2));
#endif
            oot_fg_slot *slot = &g_oot_fg_ring[g_oot_fg_seq % OOT_FG_RING];
            assert(slot->w == W && slot->h == H);
#if defined(NFS_BND2_CHAIN) || defined(DM_ARCEUS_V262144_INPUTS)
            assert(!classic_committed_snapshot(g_oot_fg_seq));
            assert(classic_committed_snapshot(g_oot_fg_seq - 1) == slot->tex);
            slot->seq = 0;
            assert(!classic_committed_snapshot(g_oot_fg_seq - 1));
            slot->seq = g_oot_fg_seq;
#endif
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
