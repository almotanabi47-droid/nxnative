#pragma once
// A rendered photo has no source BC blocks to recover. Encode the current
// RGBA8 texels on the submission queue, before the guest reads the buffer.
// One thread per block. Only the linear unsigned formats are supported.
#define NVN_BC_SOURCE(...) #__VA_ARGS__
static const char nvn_rgba_to_bc_msl[] =
"#include <metal_stdlib>\nusing namespace metal;\n"
NVN_BC_SOURCE(
struct BCPack { uint offset, pitch, x, y, width, height, format; };
static void emit_bits(thread uint *out, uint at, uint n, uint value) {
    uint i = at >> 5, shift = at & 31;
    value &= (1u << n) - 1;
    out[i] |= value << shift;
    if (shift + n > 32) out[i+1] |= value >> (32-shift);
}
static uint rgb565(float3 v) {
    uint3 c = uint3(round(v * float3(31,63,31)));
    return (c.x << 11) | (c.y << 5) | c.z;
}
static float3 from565(uint c) {
    return float3(c >> 11, (c >> 5) & 63, c & 31) / float3(31,63,31);
}
kernel void pack_bc(texture2d<float,access::read> src [[texture(0)]],
                    device uchar *dst [[buffer(0)]], constant BCPack &p [[buffer(1)]],
                    uint2 pos [[thread_position_in_grid]]) {
    uint2 origin = pos * 4u, extent(p.width,p.height);
    if (any(origin >= extent)) return;
    float4 v[16], lo(1), hi(0);
    bool bc7 = p.format == 0x4du, bc1 = p.format <= 0x42u;
    for (uint i=0; i<16; ++i) {
        uint2 xy = min(origin + uint2(i&3,i>>2), extent - 1u);
        v[i] = src.read(uint2(p.x,p.y) + xy);
        lo = min(lo,v[i]); hi = max(hi,v[i]);
    }
    // Select actual endpoint colours along the component of largest range.
    float4 span = hi-lo;
    uint axis = span.x > span.y ? 0 : 1;
    if (span.z > span[axis]) axis=2;
    if (bc7 && span.w > span[axis]) axis=3;
    float4 a=v[0], b=v[0];
    for (uint i=1; i<16; ++i) {
        if (v[i][axis] < a[axis]) a=v[i];
        if (v[i][axis] > b[axis]) b=v[i];
    }
    uint out[4]={0,0,0,0};
    if (bc7) {
        // Mode 6: one subset, RGBA endpoints with one shared low bit per
        // endpoint. The anchor texel stores only three bits of its index.
        if (dot(v[0]-a,v[0]-a) > dot(v[0]-b,v[0]-b)) { float4 t=a; a=b; b=t; }
        uint4 u=uint4(round(a*255)), w=uint4(round(b*255));
        out[0]=64u;
        for (uint c=0;c<4;c++) {
            emit_bits(out,7+14*c,7,u[c]>>1);
            emit_bits(out,14+14*c,7,w[c]>>1);
        }
        emit_bits(out,63,1,u.w); emit_bits(out,64,1,w.w);
        float4 delta=b-a;
        float inv=15.0f/max(1e-8f,dot(delta,delta));
        for (uint i=0;i<16;i++) {
            uint k=uint(round(clamp(dot(v[i]-a,delta)*inv,0.0f,i ? 15.0f : 7.0f)));
            emit_bits(out,i ? 64+4*i : 65,i ? 4 : 3,k);
        }
    } else {
        bool punch = p.format==0x42u && lo.w<0.5f;
        uint low=min(rgb565(a.rgb),rgb565(b.rgb)), high=max(rgb565(a.rgb),rgb565(b.rgb));
        uint c0=punch ? low : high, c1=punch ? high : low;
        uint base=bc1 ? 0 : 2;
        out[base]=c0 | (c1<<16);
        float3 x=from565(c0), y=from565(c1);
        float3 pal[4]={x,y,punch ? (x+y)*0.5f : (2*x+y)/3,(x+2*y)/3};
        uint alpha0=uint(round(hi.w*255)), alpha1=uint(round(lo.w*255));
        if (p.format==0x44u) out[0]=alpha0 | (alpha1<<8);
        for (uint i=0;i<16;i++) {
            float best=4; uint idx=0;
            for (uint j=0;j<(punch ? 3u : 4u);j++) {
                float3 diff=pal[j]-v[i].rgb;
                float dist=dot(diff,diff);
                if (dist<best) { best=dist; idx=j; }
            }
            if (punch && v[i].w<0.5f) idx=3;
            out[base+1] |= idx << (2*i);
            if (p.format==0x43u) emit_bits(out,4*i,4,uint(round(v[i].w*15)));
            if (p.format==0x44u) {
                uint k=uint(round(7.0f*clamp((hi.w-v[i].w)/max(1e-8f,hi.w-lo.w),0.0f,1.0f)));
                emit_bits(out,16+3*i,3,k==0 ? 0 : (k==7 ? 1 : k+1));
            }
        }
    }
    uint bytes=bc1 ? 8u : 16u;
    uint off=p.offset+pos.y*p.pitch+pos.x*bytes;
    for (uint j=0; j<bytes; j++) dst[off+j]=uchar(out[j/4]>>(8*(j&3)));
}
);
#undef NVN_BC_SOURCE
