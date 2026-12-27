// clang -fobjc-arc t_classic_photo.m ../../gfx/tex/nvn_bcdec.c -framework Foundation -framework Metal
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include "../../gfx/tex/nvn_bcdec.h"
#include "../../gfx/tex/rgba_to_bc_msl.h"

int main(void) {
    @autoreleasepool {
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        NSError *error = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:@(nvn_rgba_to_bc_msl) options:nil error:&error];
        if (!lib) { NSLog(@"%@",error); return 1; }
        id<MTLComputePipelineState> ps = [dev newComputePipelineStateWithFunction:
            [lib newFunctionWithName:@"pack_bc"] error:&error];
        if (!ps) { NSLog(@"%@",error); return 1; }
        id<MTLCommandQueue> queue = [dev newCommandQueue];
        MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:
            MTLPixelFormatRGBA8Unorm width:41 height:11 mipmapped:NO];
        desc.storageMode = MTLStorageModeShared;
        id<MTLTexture> src = [dev newTextureWithDescriptor:desc];
        id<MTLBuffer> dst = [dev newBufferWithLength:1024 options:MTLResourceStorageModeShared];
        enum { W=37, H=7, PITCH=192, OFFSET=16 };
        uint8_t pixels[H][W][4], decoded[H][W][4];
        for (unsigned fmt=0x41; fmt<=0x4d; ++fmt) {
            if (fmt>0x44 && fmt!=0x4d) continue;
            for (unsigned y=0;y<H;y++) for (unsigned x=0;x<W;x++) {
                uint8_t *p = pixels[y][x];
                p[0] = x<4 ? 255 : (x&3)*85;
                p[1] = x<4 ? 0 : 255-p[0];
                p[2] = 0;
                p[3] = fmt==0x42 && x<4 && y==0 ? 0 : 255;
                if (x>=4 && (fmt==0x43 || fmt==0x44)) p[3] = y*40;
            }
            [src replaceRegion:MTLRegionMake2D(4,4,W,H) mipmapLevel:0 withBytes:pixels bytesPerRow:4*W];
            memset(dst.contents,0x5a,dst.length);
            id<MTLCommandBuffer> cb = [queue commandBuffer];
            id<MTLComputeCommandEncoder> ce = [cb computeCommandEncoder];
            [ce setComputePipelineState:ps];
            [ce setTexture:src atIndex:0];
            [ce setBuffer:dst offset:256 atIndex:0];
            uint32_t params[] = {OFFSET,PITCH,4,4,W,H,fmt};
            [ce setBytes:params length:sizeof(params) atIndex:1];
            [ce dispatchThreadgroups:MTLSizeMake(2,1,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
            [ce endEncoding];
            [cb commit]; [cb waitUntilCompleted];
            assert(cb.status==MTLCommandBufferStatusCompleted);
            uint8_t *data = dst.contents;
            unsigned bytes = ((W+3)/4)*(fmt<=0x42 ? 8 : 16);
            for (int i=0;i<1024;i++) {
                int rel = i-256-OFFSET;
                if (rel<0 || rel>=2*PITCH || rel%PITCH>=bytes) assert(data[i]==0x5a);
            }
            assert(!nvn_bc_decode(fmt,data+256+OFFSET,PITCH,W,H,&decoded[0][0][0],4*W));
            for (int y=0;y<H;y++) for (int x=0;x<W;x++) for (int k=0;k<4;k++) {
                if (!pixels[y][x][3] && k<3) continue;
                assert(abs(decoded[y][x][k]-pixels[y][x][k]) <= 10);
            }
            printf("format %#x OK\n",fmt);
        }
    }
    return 0;
}
