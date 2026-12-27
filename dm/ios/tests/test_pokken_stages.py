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
