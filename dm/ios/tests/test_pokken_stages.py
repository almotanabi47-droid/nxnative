"""Exercise the non-point Metal build with synthetic, local shader sources."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from export_pokken_stages import build_nonpoint


class PokkenVariants(unittest.TestCase):
    def test_only_vertex_uses_nonpoint_and_preserves_input(self):
        compiled = []

        def compile_stage(cmd, check):
            self.assertTrue(check)
            if cmd[3] == 'metal':
                compiled.append(cmd[cmd.index('-c') + 1].read_bytes())
            else:
                self.assertEqual(cmd[3], 'metallib')
                self.assertEqual(cmd[-1].name, 'abc_b_np.metallib')

        source = b'float size [[point_size]];'
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / 'source.img'
            image.write_bytes(b'head' + source)
            index = {'abc_b.metal': (False, 4, len(source))}
            with patch.dict(sys.modules, romfs_image=SimpleNamespace(read_index=lambda _: index)), \
                 patch('export_pokken_stages.subprocess.run', side_effect=compile_stage):
                build_nonpoint(image, {'abc': 'vertex', 'def': 'pixel'}, image.parent)
                self.assertEqual(compiled, [b'float size [[user(dm_unused_point_size)]];'])
                self.assertEqual(image.read_bytes(), b'head' + source)
                for bad in (b'', b'[[point_size]]' * 2, b'float size;'):
                    index['abc_b.metal'] = (False, 0, len(bad))
                    image.write_bytes(bad)
                    with self.assertRaises(ValueError):
                        build_nonpoint(image, {'abc': 'vertex'}, image.parent)
                self.assertEqual(len(compiled), 1)

    def test_effect_matrix_shadow_only_for_full_proven_read_range(self):
        import subprocess
        root = Path(__file__).resolve().parents[2] / 'gfx/nvn/legacy'
        source = (root / 'nvn_mtl_legacy.inc').read_text()
        # Exercise the actual ordered update coverage test with the 64/256
        # binding from the battle, including partial and disjoint writes.
        checks = source[source.index('static int ubd_hits('):source.index('// GPU address of the shadow of uniform range')]
        harness = r'''
#include <assert.h>
#include "nvn_pokken_matrix.h"
static struct { uint64_t lo, hi; } g_ubd[2];
static int g_nubd = 1;
''' + checks + r'''
int main(void) {
    const char *key = "44ac88098380cf26_b";
    int proven = pokken_matrix64("1deb92fd5515", key);
    assert(proven && pokken_matrix64("3fa577586319", key));
    assert(!pokken_matrix64("unverified", key));
    assert(!pokken_matrix64("1deb92fd5515", "44ac88098380cf26_bd"));
    assert(!pokken_matrix64("1deb92fd5515", "020a1cb62bc990a4_b"));
    assert(pokken_matrix_read_size(0, 1, 256) == 256);
    assert(pokken_matrix_read_size(1, 2, 256) == 256);
    assert(pokken_matrix_read_size(1, 1, 128) == 128);
    const uint64_t lo = 0x120000000ull;
    uint64_t end = lo + pokken_matrix_read_size(proven, 1, 256);
    assert(end == lo + 64);
    g_ubd[0].lo = lo; g_ubd[0].hi = lo + 64;
    assert(ubd_hits(lo, end) && ubd_covers(lo, end));
    assert(!ubd_covers(lo, lo + 256));
    g_ubd[0].hi = lo + 32;
    assert(!ubd_covers(lo, end));
    g_nubd = 2;
    g_ubd[1].lo = lo + 33; g_ubd[1].hi = lo + 64;
    assert(!ubd_covers(lo, end));
    g_ubd[1].lo = lo + 32;
    assert(ubd_covers(lo, end));
    g_nubd = 1; g_ubd[0].lo = end; g_ubd[0].hi = lo + 256;
    assert(!ubd_hits(lo, end) && ubd_hits(lo, lo + 256));
}
'''
        with TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'matrix'
            subprocess.run(['cc', '-std=c11', '-I', root, '-x', 'c', '-', '-o', binary],
                           input=harness, text=True, check=True)
            subprocess.run([binary], check=True)
