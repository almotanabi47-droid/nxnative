// clang -fobjc-arc -DDM_NVN_LEGACY_RENDERER_TEST t_classic_border.m \
//   ../../gfx/nvn/nvn_refl.m -framework Foundation -framework Metal
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include "../../gfx/nvn/legacy/nvn_refl.h"
#include <assert.h>

static void check(NSString *shape, int expected) {
    NSDictionary *binding = @{@"kind": @"tex", @"reg": @3, @"msl_name": @"tex_w",
                              @"msl_type": shape, @"arg_id": @5, @"border_mask": @YES};
    NSDictionary *json = @{@"route": @"B", @"bindings": @[binding]};
    nvn_refl rf;
    char message[512] = {0};
    int status = nvn_refl_from_json(json, &rf, message, sizeof message);
    if (expected < 0) {
        assert(status != 0 && strstr(message, "Invalid border mask texture"));
    } else {
        assert(status == 0 && rf.nb == 1);
        assert(rf.b[0].border_mask && rf.b[0].dtt == expected);
        assert(rf.b[0].reg == 3 && rf.b[0].aid == 5);
        free(rf.c1);
    }
}

int main(void) {
    @autoreleasepool {
        check(@"texture2d<float>", MTLTextureType2D);
        check(@"texture2d_array<float>", MTLTextureType2DArray);
        check(@"texturecube<float>", MTLTextureTypeCube);
        check(@"texturecube_array<float>", -1);
        check(@"texture3d<float>", -1);
        check(@"texture2d<uint>", -1);
    }
}
