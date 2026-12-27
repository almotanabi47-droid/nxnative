// Classic reflection accepts integer aliases of float vertex inputs.
// xcrun clang -fobjc-arc -Idm/gfx/nvn dm/gfx/tests/t_classic_vin.m -framework Foundation -framework Metal -o /tmp/t_classic_vin
#import <Foundation/Foundation.h>
#include <assert.h>
#include "../nvn/legacy/nvn_refl.m.inc"

static int convert(NSArray *aliases, nvn_refl *r) {
    NSDictionary *source = @{
        @"route": @"B", @"stage": @"vs",
        @"bindings": @[@{@"kind": @"cbsize", @"arg_id": @0,
                         @"msl_name": @"vp_c25", @"msl_type": @"constant uint*"}],
        @"vertex_inputs": @[@{@"location": @6, @"msl_type": @"float4"},
                            @{@"location": @1, @"msl_type": @"uint4"}],
        @"vin": @{@"shadow": aliases}
    };
    char error[256] = {0};
    return nvn_refl_from_json(source, r, error, sizeof error);
}

int main(void) {
    @autoreleasepool {
        nvn_refl r;
        assert(!convert(@[], &r) && !r.has_vin);
        assert(r.nb == 1 && r.b[0].kind == NVN_RB_CBSIZE);
        assert(!convert(@[@{@"location": @6, @"uint": @16, @"sint": @17},
                          @{@"location": @1, @"float": @0}], &r));
        assert(r.has_vin && r.v[0].sh[NVN_CT_UINT] == 16 && r.v[0].sh[NVN_CT_INT] == 17);
        assert(r.v[1].sh[NVN_CT_FLOAT] == 0 && r.v[0].sh[NVN_CT_FLOAT] == 0xff);
        for (NSNumber *index in @[@1, @6, @31, @(-1)])
            assert(convert(@[@{@"location": @6, @"uint": index}], &r));
        assert(convert(@[@{@"location": @6, @"float": @16}], &r));
        assert(convert(@[@{@"location": @2, @"uint": @16}], &r));
        assert(convert(@[@{@"location": @6, @"uint": @16, @"sint": @16}], &r));
    }
}
