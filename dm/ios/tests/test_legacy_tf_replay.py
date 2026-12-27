"""Exercise the actual replay boundary predicate without a Metal device."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


LEGACY = Path(__file__).resolve().parents[2] / "gfx/nvn/legacy"


class TransformFeedbackReplay(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
    def test_pokken_skinning_capture_layout(self):
        replay = (LEGACY / "nvn_mtl_legacy.inc").read_text()
        start = replay.index("enum { TF_SLOT = 8, TF_CAPTURE_SLOT")
        end = replay.index("static __unsafe_unretained id<MTLRenderPipelineState> tf_pso", start)
        init = replay.index("const legacy_tf_capture capture =")
        source = r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define BOOL int
#define YES 1
#define TARGET_OS_TV 0
static uint64_t DM_GAME_PROGRAM_ID;
""" + replay[start:end] + r"""
int main(void) {
    DM_GAME_PROGRAM_ID = 0x0100B3F000BE2000ull;
    assert(tf_uses_capture_reflection());
    assert(TF_CAPTURE_SLOT == 14 && TF_SLOT == 8);
    assert(offsetof(legacy_tf_capture, args) == 16);
    assert(offsetof(legacy_tf_capture, base_instance) == 48);
    // First fighter mesh writes 798 vertices, each four float4s.
    struct draw { int first, count; } mesh = {23, 798}, *dw = &mesh;
""" + replay[init:replay.index(";", init)+1] + r"""
    assert(capture.args[0] == 798 && capture.count == 798);
    assert(capture.base_instance == 0 && capture.offset[0] == 0);
    assert((dw->first + 797 - capture.first) * 64 + 64 == 51072);
    DM_GAME_PROGRAM_ID = 0x01008F6008C5E000ull;
    assert(tf_uses_capture_reflection());
    DM_GAME_PROGRAM_ID = 0;
    assert(!tf_uses_capture_reflection());
}
"""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "check"
            subprocess.run(["cc", "-std=c11", "-x", "c", "-", "-o", exe],
                           input=source, text=True, check=True)
            subprocess.run([exe], check=True)

    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
    def test_nested_mesh_lists(self):
        obj = (LEGACY / "nvn_obj.h").read_text()
        replay = (LEGACY / "nvn_mtl_legacy.inc").read_text()
        enum = obj.index("enum {", obj.index("} op_hdr;"))
        pred = replay.index("static int legacy_tf_state_op(")
        source = ("#include <assert.h>\nstatic int g_ret_n;\n"
                  + obj[enum:obj.index("};", enum)+2] + "\n"
                  + replay[pred:replay.index("\n}", pred)+2] + r"""
int main(void) {
    // Frame 600 in Jubilife. Each mesh is in a separate called list.
    unsigned list[] = { OP_BIND_UBO_SMALL, OP_BIND_VATTR, OP_BIND_VSTREAM,
        OP_BIND_VBUF1, OP_BIND_PROGRAM, OP_TF_BIND, OP_TF_BIND, OP_TF_BIND,
        OP_RAST_DISCARD, OP_TF_STATE, OP_DRAW, OP_RAST_DISCARD, OP_END };
    for (int i = 0; i < 83; ++i) {
        if (i == 41) assert(legacy_tf_state_op(OP_JUMP));
        assert(legacy_tf_state_op(OP_CALL));
        ++g_ret_n;
        for (unsigned j = 0; j < sizeof list / sizeof *list; ++j)
            assert(legacy_tf_state_op(list[j]));
        --g_ret_n;
    }
    assert(!legacy_tf_state_op(OP_END));
    for (g_ret_n = 0; g_ret_n <= 2; ++g_ret_n) {
        unsigned stop[] = { OP_BARRIER, OP_UPDATE_UB, OP_FENCE_SYNC,
            OP_COPY_B2B, OP_DISPATCH, OP_DRAW_IDX, OP_SET_RT, OP_COUNT_ };
        for (unsigned j = 0; j < sizeof stop / sizeof *stop; ++j)
            assert(!legacy_tf_state_op(stop[j]));
    }
}
""")
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "check"
            subprocess.run(["cc", "-std=c11", "-x", "c", "-", "-o", exe],
                           input=source, text=True, check=True)
            subprocess.run([exe], check=True)
