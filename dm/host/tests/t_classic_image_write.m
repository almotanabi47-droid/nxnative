// clang -fobjc-arc t_classic_image_write.m -framework Foundation -framework Metal
#import <Foundation/Foundation.h>
#include "../../gfx/nvn/legacy/nvn_image_write.h"
#include <assert.h>

int main(void) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        assert(device);
        MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
            width:8 height:8 mipmapped:YES];
        d.textureType = MTLTextureType2DArray;
        d.arrayLength = 3;
        d.storageMode = MTLStorageModeShared;
        d.usage = MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView;
        id<MTLTexture> ro = [device newTextureWithDescriptor:d];
        assert(ro && !classic_image_write_2d(ro));
        d.usage |= MTLTextureUsageShaderWrite;
        id<MTLTexture> a = [device newTextureWithDescriptor:d];
        MTLRegion pixel = MTLRegionMake2D(0, 0, 1, 1);
        uint32_t clear = 0;
        for (int s = 0; s < 3; ++s) for (int m = 0; m < 3; ++m)
            [a replaceRegion:pixel mipmapLevel:m slice:s withBytes:&clear bytesPerRow:4 bytesPerImage:0];
        id<MTLTexture> sampled = [a newTextureViewWithPixelFormat:d.pixelFormat
            textureType:MTLTextureType2D levels:NSMakeRange(1, 2) slices:NSMakeRange(2, 1)
            swizzle:MTLTextureSwizzleChannelsMake(MTLTextureSwizzleBlue, MTLTextureSwizzleGreen,
                                                   MTLTextureSwizzleRed, MTLTextureSwizzleAlpha)];
        assert(sampled && sampled.swizzle.red == MTLTextureSwizzleBlue);
        id<MTLTexture> write = classic_image_write_2d(sampled);
        assert(write && write.swizzle.red == MTLTextureSwizzleRed && write.mipmapLevelCount == 2);
        NSString *src = @"#include <metal_stdlib>\nusing namespace metal;\n"
            "kernel void paint(texture2d<float, access::write> dst [[texture(0)]]) {"
            " dst.write(float4(1,0,0,1),uint2(0)); }"
            "kernel void paintArray(texture2d_array<float, access::write> dst [[texture(0)]]) {"
            " dst.write(float4(1,0,0,1),uint2(0),1); }";
        id<MTLLibrary> lib = [device newLibraryWithSource:src options:nil error:NULL];
        id<MTLComputePipelineState> ps = [device newComputePipelineStateWithFunction:
            [lib newFunctionWithName:@"paint"] error:NULL];
        assert(ps);
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> cmd = [queue commandBuffer];
        id<MTLComputeCommandEncoder> enc = [cmd computeCommandEncoder];
        [enc setComputePipelineState:ps];
        [enc setTexture:write atIndex:0];
        [enc dispatchThreadgroups:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(1, 1, 1)];
        [enc endEncoding];
        [cmd commit];
        [cmd waitUntilCompleted];
        assert(cmd.status == MTLCommandBufferStatusCompleted);
        for (int s = 0; s < 3; ++s) for (int m = 0; m < 3; ++m) {
            uint32_t value = ~0u;
            [a getBytes:&value bytesPerRow:4 bytesPerImage:0 fromRegion:pixel mipmapLevel:m slice:s];
            assert(value == (s == 2 && m == 1 ? 0xff0000ffu : 0u));
        }
        puts("storage image layer and mip writes passed");
        MTLTextureDescriptor *r32 = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:
            MTLPixelFormatR32Float width:32 height:8 mipmapped:NO];
        r32.storageMode = MTLStorageModePrivate;
        r32.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
        id<MTLTexture> target = [device newTextureWithDescriptor:r32];
        MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture = target;
        pass.colorAttachments[0].loadAction = MTLLoadActionClear;
        pass.colorAttachments[0].storeAction = MTLStoreActionStore;
        pass.colorAttachments[0].clearColor = MTLClearColorMake(0.25,0,0,0);
        cmd = [queue commandBuffer];
        [[cmd renderCommandEncoderWithDescriptor:pass] endEncoding];
        enc = [cmd computeCommandEncoder];
        [enc setComputePipelineState:ps];
        [enc setTexture:target atIndex:0];
        [enc dispatchThreadgroups:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(1,1,1)];
        [enc endEncoding];
        id<MTLBuffer> result = [device newBufferWithLength:256 options:MTLResourceStorageModeShared];
        id<MTLBlitCommandEncoder> blit = [cmd blitCommandEncoder];
        [blit copyFromTexture:target sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
             sourceSize:MTLSizeMake(2,1,1) toBuffer:result destinationOffset:0
             destinationBytesPerRow:256 destinationBytesPerImage:256];
        [blit endEncoding];
        [cmd commit]; [cmd waitUntilCompleted];
        assert(cmd.status == MTLCommandBufferStatusCompleted);
        const float *values = result.contents;
        assert(values[0] == 1.f && values[1] == 0.25f);
        puts("R32F render target and compute image share storage");
        assert(!classic_writable_attachment(target));
        assert(!classic_writable_attachment(ro));
        r32.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
        r32.pixelFormat = MTLPixelFormatRG11B10Float;
        id<MTLTexture> prior = [device newTextureWithDescriptor:r32];
        assert(classic_writable_attachment(prior));
        r32.usage |= MTLTextureUsageShaderWrite;
        id<MTLTexture> upgraded = [device newTextureWithDescriptor:r32];
        assert(upgraded && !classic_writable_attachment(upgraded));
        pass.colorAttachments[0].texture = prior;
        cmd = [queue commandBuffer];
        [[cmd renderCommandEncoderWithDescriptor:pass] endEncoding];
        blit = [cmd blitCommandEncoder];
        [blit copyFromTexture:prior toTexture:upgraded];
        [blit endEncoding];
        enc = [cmd computeCommandEncoder];
        [enc setComputePipelineState:ps];
        [enc setTexture:upgraded atIndex:0];
        [enc dispatchThreadgroups:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(1,1,1)];
        [enc endEncoding];
        blit = [cmd blitCommandEncoder];
        [blit copyFromTexture:upgraded sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
             sourceSize:MTLSizeMake(2,1,1) toBuffer:result destinationOffset:0
             destinationBytesPerRow:256 destinationBytesPerImage:256];
        [blit endEncoding]; [cmd commit]; [cmd waitUntilCompleted];
        assert(cmd.status == MTLCommandBufferStatusCompleted);
        const uint32_t *packed = result.contents;
        assert(packed[0] == (15u << 6) && packed[1] == (13u << 6));
        puts("RG11B10F preserves attachment content on upgrade");
        r32.textureType = MTLTextureType2DArray;
        r32.arrayLength = 2;
        r32.pixelFormat = MTLPixelFormatRGBA32Float;
        r32.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
        prior = [device newTextureWithDescriptor:r32];
        assert(classic_writable_attachment(prior));
        r32.usage |= MTLTextureUsageShaderWrite;
        upgraded = [device newTextureWithDescriptor:r32];
        assert(upgraded && !classic_writable_attachment(upgraded));
        ps = [device newComputePipelineStateWithFunction:[lib newFunctionWithName:@"paintArray"] error:NULL];
        assert(ps);
        cmd = [queue commandBuffer];
        pass.colorAttachments[0].texture = prior;
        for (int i = 0; i < 2; i++) {
            pass.colorAttachments[0].slice = i;
            pass.colorAttachments[0].clearColor = MTLClearColorMake(0.25 * (i+1),0,0,0);
            [[cmd renderCommandEncoderWithDescriptor:pass] endEncoding];
        }
        blit = [cmd blitCommandEncoder];
        [blit copyFromTexture:prior toTexture:upgraded];
        [blit endEncoding];
        enc = [cmd computeCommandEncoder];
        [enc setComputePipelineState:ps];
        [enc setTexture:upgraded atIndex:0];
        [enc dispatchThreadgroups:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(1,1,1)];
        [enc endEncoding];
        result = [device newBufferWithLength:512 options:MTLResourceStorageModeShared];
        blit = [cmd blitCommandEncoder];
        for (int i = 0; i < 2; i++) {
            [blit copyFromTexture:upgraded sourceSlice:i sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                 sourceSize:MTLSizeMake(2,1,1) toBuffer:result destinationOffset:i*256
                 destinationBytesPerRow:256 destinationBytesPerImage:256];
        }
        [blit endEncoding]; [cmd commit]; [cmd waitUntilCompleted];
        assert(cmd.status == MTLCommandBufferStatusCompleted);
        values = result.contents;
        assert(values[0] == .25f && values[4] == .25f && values[64] == 1.f && values[68] == .5f);
        puts("RGBA32F array preserves both slices outside the compute write");
    }
}
