// clang -fobjc-arc -O2 t_classic_tf.m -framework Foundation -framework Metal
// Optional stdin fixture: vertex count and offsets for three output streams.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include "../../gfx/nvn/legacy/nvn_tf_batch.h"
#include <assert.h>

typedef struct { uint32_t n, dst[3]; } Mesh;
static Mesh mesh[128];
static void hazards(void) {
    legacy_tf_batch p = {0};
    legacy_tf_access a = {0};
    assert(!legacy_tf_span_add(a.r, &a.nr, 48, UINT64_MAX-1, 4));
    assert(!legacy_tf_span_add(a.r, &a.nr, 48, 20, 0));
    assert(legacy_tf_span_add(a.r, &a.nr, 48, 128, 64));
    assert(legacy_tf_span_add(a.w, &a.nw, 4, 512, 64));
    assert(legacy_tf_join(&p, &a));
    assert(!legacy_tf_join(&p, &a)); // WAW
    a.w[0] = (legacy_tf_span){191, 201};
    assert(!legacy_tf_join(&p, &a)); // WAR
    a.w[0] = (legacy_tf_span){576, 640};
    a.r[0] = (legacy_tf_span){575, 576};
    assert(!legacy_tf_join(&p, &a)); // RAW
    assert(p.nr == 1 && p.nw == 1);
    a.r[0] = (legacy_tf_span){128, 192};
    assert(legacy_tf_join(&p, &a)); // same input, adjacent outputs
    p.nr = 1024;
    assert(!legacy_tf_join(&p, &a));
    p.nr = 0; p.nw = 512;
    assert(!legacy_tf_join(&p, &a));
}
int main(int argc, char **argv) {
    hazards();
    unsigned n = 0, count = 0;
    size_t size = 0;
    if (argc == 2) {
        FILE *f = fopen(argv[1], "r"); assert(f);
        while (n < 128 && fscanf(f, "%u%u%u%u", &mesh[n].n, &mesh[n].dst[0],
                                 &mesh[n].dst[1], &mesh[n].dst[2]) == 4) ++n;
        assert(n && feof(f)); fclose(f);
    } else {
        for (; n < 83; ++n) mesh[n] = (Mesh){64+n, {4096*n, 4096*n+2048, 4096*n+3072}};
    }
    legacy_tf_batch plan = {0};
    for (unsigned i = 0; i < n; ++i) {
        legacy_tf_access a = {0};
        assert(mesh[i].n > 0 && mesh[i].n < 65536);
        count += mesh[i].n;
        for (unsigned j = 0; j < 3; ++j) {
            size_t bytes = mesh[i].n * (j == 0 ? 12 : 4);
            assert(mesh[i].dst[j] % 4 == 0);
            size = MAX(size, mesh[i].dst[j] + bytes);
            assert(legacy_tf_span_add(a.w, &a.nw, 4, 4096ull + mesh[i].dst[j], bytes));
        }
        assert(legacy_tf_join(&plan, &a));
    }
    assert(size <= 64*1024*1024);
    @autoreleasepool {
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        if (!dev) return 77;
        id<MTLCommandQueue> queue = [dev newCommandQueue];
        NSString *src = @"#include <metal_stdlib>\nusing namespace metal;\n"
            "vertex void capture(uint i [[vertex_id]], constant uint& s [[buffer(14)]],"
            " device packed_uint3* a [[buffer(8)]], device uint* b [[buffer(9)]],"
            " device uint* c [[buffer(10)]]) {a[i]=packed_uint3(i,s,i+s); b[i]=i^s; c[i]=i*s;}";
        NSError *error = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:src options:nil error:&error];
        if (!lib) { NSLog(@"%@",error); return 1; }
        MTLRenderPipelineDescriptor *pd = [MTLRenderPipelineDescriptor new];
        pd.vertexFunction = [lib newFunctionWithName:@"capture"];
        pd.rasterizationEnabled = NO;
        pd.inputPrimitiveTopology = MTLPrimitiveTopologyClassPoint;
        id<MTLRenderPipelineState> ps = [dev newRenderPipelineStateWithDescriptor:pd error:&error];
        if (!ps) { NSLog(@"%@",error); return 1; }
        MTLRenderPassDescriptor *rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.renderTargetWidth = rp.renderTargetHeight = rp.defaultRasterSampleCount = 1;
        id<MTLBuffer> out[2];
        for (int batched = 0; batched < 2; ++batched) {
            out[batched] = [dev newBufferWithLength:size options:MTLResourceStorageModeShared];
            memset(out[batched].contents, 0xa5, size);
            id<MTLCommandBuffer> cb = [queue commandBuffer];
            id<MTLRenderCommandEncoder> e = nil;
            for (unsigned i = 0; i < n; ++i) {
                if (!e) e = [cb renderCommandEncoderWithDescriptor:rp];
                assert(e);
                [e setRenderPipelineState:ps];
                [e setVertexBytes:&i length:4 atIndex:14];
                for (unsigned j = 0; j < 3; ++j) {
                    if (batched && i) [e setVertexBufferOffset:mesh[i].dst[j] atIndex:8+j];
                    else [e setVertexBuffer:out[batched] offset:mesh[i].dst[j] atIndex:8+j];
                }
                [e drawPrimitives:MTLPrimitiveTypePoint vertexStart:0 vertexCount:mesh[i].n];
                if (!batched || i+1 == n) { [e endEncoding]; e = nil; }
            }
            [cb commit]; [cb waitUntilCompleted];
            assert(cb.status == MTLCommandBufferStatusCompleted);
        }
        assert(!memcmp(out[0].contents, out[1].contents, size));
        for (unsigned s = 0; s < n; ++s) {
            uint32_t *a = (uint32_t *)out[1].contents + mesh[s].dst[0]/4;
            uint32_t *b = (uint32_t *)out[1].contents + mesh[s].dst[1]/4;
            uint32_t *c = (uint32_t *)out[1].contents + mesh[s].dst[2]/4;
            for (unsigned i = 0; i < mesh[s].n; ++i)
                assert(a[3*i] == i && a[3*i+1] == s && a[3*i+2] == i+s && b[i] == (i^s) && c[i] == i*s);
        }
        printf("%u meshes, %u vertices, %zu bytes match\n", n, count, size);
    }
    return 0;
}
