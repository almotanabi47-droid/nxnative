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
