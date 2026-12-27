"""Only use a recorded M2 seed with its matching retained shader resources."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
import tonton_compatible_install as installer


class SeedTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / 'pso_manifest.tsv'
        self.table = self.folder / 'shader_map.tsv'
        self.table.write_bytes(b'test table')

    def profile(self, title):
        version, chain, inputs, modules, _ = installer.M2_PREWARM[title]
        manifest = dict(title_id=title, package_version=version, min_os='16.1', chain=chain,
                        modules=modules, framework=f'DmGame{title}.framework')
        return manifest, [f'game\t{title}', f'inputs\t{inputs}']

    def test_nfs_seed_requires_complete_extension(self):
        msl = self.folder / 'msl'
        msl.mkdir()
        with patch.object(installer, 'verify_nfs_base', return_value=self.folder), \
                patch.object(installer, 'seed_classic_profile') as seed:
            self.assertEqual(installer.stage_nfs(None, '', {}, None, None), [])
            for name in ('bnd2.json', 'bnd2.img'):
                p = msl / name
                p.touch()
                with self.assertRaisesRegex(ValueError, 'stage mismatch'):
                    installer.stage_nfs(None, '', {}, None, None)
                p.unlink()
            seed.assert_not_called()

    def test_captured_keys(self):
        for title, size in [('01001F5010DFA000', 318), ('01008F6008C5E000', 438), ('0100E67012924000', 374)]:
            manifest, stamp = self.profile(title)
            self.assertFalse(installer.seed_m2_profile(self.folder, manifest, stamp))
            with patch.object(installer, 'sha', return_value=installer.M2_PREWARM[title][-1]):
                self.assertTrue(installer.seed_m2_profile(self.folder, manifest, stamp))
            header, *rows = self.path.read_text().splitlines()
            self.assertEqual(header, '# TonTon M2 16.1 classic ' + title.lower())
            self.assertEqual(len(rows), size)
            self.assertEqual(len(set(rows)), size)
            for row in rows:
                self.assertRegex(row, r'^R\t[0-9a-f]{896}$')
                key = bytes.fromhex(row[2:])
                self.assertFalse(any(key[50:104] + key[432:440]))
            self.path.unlink()

    def test_preserve_existing_seeds_and_reject_mismatched_revisions(self):
        manifest, stamp = self.profile('01008F6008C5E000')
        with patch.object(installer, 'sha', return_value=installer.M2_PREWARM[manifest['title_id']][-1]):
            for field in manifest:
                self.assertFalse(installer.seed_m2_profile(self.folder, dict(manifest, **{field: None}), stamp))
            self.assertFalse(installer.seed_m2_profile(self.folder, manifest, stamp[:1]))
            self.path.write_bytes(b'# Custom profile')
            self.assertFalse(installer.seed_m2_profile(self.folder, manifest, stamp))
            self.assertEqual(self.path.read_bytes(), b'# Custom profile')
            self.path.unlink()
            self.path.symlink_to(self.table)
            self.assertFalse(installer.seed_m2_profile(self.folder, manifest, stamp))
            self.path.unlink()
            self.path.with_suffix('.tsv.gz').touch()
            self.assertFalse(installer.seed_m2_profile(self.folder, manifest, stamp))

    def test_pokken_signed_seed(self):
        # No new path in a baseline missing the original manifest.
        seed = installer.seed_pokken_profile
        self.assertFalse(seed(self.folder))
        self.path.write_bytes(b'# independent profile')
        self.assertFalse(seed(self.folder))
        self.assertEqual(self.path.read_bytes(), b'# independent profile')
        self.path.write_bytes(b'placeholder')
        with patch.object(installer, 'EMPTY_PROFILE', installer.sha(self.path)):
            compressed = self.path.with_suffix('.tsv.gz')
            compressed.touch()
            self.assertFalse(seed(self.folder))
            compressed.unlink()
            self.assertTrue(seed(self.folder))
            self.assertFalse(seed(self.folder))
        header, *rows = self.path.read_text().splitlines()
        self.assertEqual(header, '# TonTon M2 16.1 classic 0100b3f000be2000')
        self.assertEqual(len(rows), 199)
        self.assertEqual(len(set(rows)), len(rows))
        for row in rows:
            self.assertRegex(row, r'^R\t[0-9a-f]{896}$')
            state = bytes.fromhex(row[2:])
            self.assertFalse(any(state[50:104] + state[432:440]))

    def test_nfs_retained_103(self):
        from types import SimpleNamespace
        title = '010029B0118E8000'
        manifest = dict(title_id=title, package_version='v196608', min_os='16.1',
                        framework=f'DmGame{title}.framework', chain='b-a3a5cfdab59c',
                        modules=['main', 'subsdk1', 'sdk'])
        for field in manifest:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'Unexpected Hot Pursuit'):
                installer.verify_nfs_base(None, '', {**manifest, field: None}, self.folder)
        with self.assertRaisesRegex(ValueError, 'base map mismatch'):
            installer.verify_nfs_base(SimpleNamespace(read=lambda _: b'wrong'), '', manifest, self.folder)
        self.path.write_bytes(b'placeholder')
        with patch.object(installer, 'EMPTY_PROFILE', installer.sha(self.path)):
            self.assertTrue(installer.seed_classic_profile(self.folder, title))
            self.assertFalse(installer.seed_classic_profile(self.folder, title))
        expected = self.path.read_bytes()
        self.path.write_bytes(b'custom')
        self.assertFalse(installer.seed_classic_profile(self.folder, title))
        self.assertEqual(self.path.read_bytes(), b'custom')
        with patch.object(installer, 'NFS_SEED_632', installer.sha(self.path)):
            self.assertFalse(installer.seed_pokken_profile(self.folder))
            self.assertTrue(installer.seed_classic_profile(self.folder, title))
        self.assertEqual(self.path.read_bytes(), expected)
        header, *rows = self.path.read_text().splitlines()
        self.assertEqual(header, '# TonTon M2 16.1 classic ' + title.lower())
        self.assertEqual(len(rows), len(set(rows)))
        keys = {row.split('\t')[1] for row in rows if row.startswith('S\t')}
        self.assertEqual(len(keys), 855)
        self.assertEqual(len(rows) - len(keys), 1017)
        for row in rows:
            if row.startswith('S\t'):
                self.assertRegex(row, r'^S\t[0-9a-f]{16}_b\t[01]$')
                continue
            self.assertRegex(row, r'^R\t[0-9a-f]{896}$')
            state = bytes.fromhex(row[2:])
            self.assertFalse(any(state[50:104] + state[432:440]))
            self.assertIn(state[:18].decode(), keys)
            if state[24]:
                self.assertIn(state[24:42].decode(), keys)
