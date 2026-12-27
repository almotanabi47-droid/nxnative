"""Regression coverage for a retained 4.04b link. No game assets needed."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from build_tonton_compatible_framework import compact_redengine_image
sys.path.pop(0)


class WitcherLayoutTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.image = Path(work.name) / "guest"
        self.section = (0x4000, 0x47e8000)
        self.tables = {
            "main": "# BUILD_ID\tb151a224a429f9a73abb05c5a3de9468\n# TEXT_END\t0x1f7b070\n",
            "sdk": "# BUILD_ID\td5a1029a57d8cd4fdf4eacad87b0cfd0\n",
        }
        with self.image.open("wb") as stream:
            stream.truncate(sum(self.section))
            for site, code in (
                    (0x89e8, "8101c0d2"), (0x4dbc, "4900c0d2"), (0x4de0, "0901c0d2"),
                    (0x864d80, "fe0f1ff85bdbff97082841f921048052"), (0xf58d54, "c0035fd6")):
                stream.seek(self.section[0] + site)
                stream.write(bytes.fromhex(code))

    def word(self, site):
        with self.image.open("rb") as stream:
            stream.seek(self.section[0] + site)
            return struct.unpack("<I", stream.read(4))[0]

    def test_rebuild_preserves_compact_layout(self):
        for _ in range(2):
            compact_redengine_image(self.image, self.section, self.tables)
            for site, register, size_mib in [(0x89e8, 1, 2816), (0x4dbc, 9, 384), (0x4de0, 9, 2304)]:
                mov = self.word(site)
                self.assertEqual(mov & 0xff80001f, 0xd2800000 | register)
                self.assertEqual(((mov >> 5) & 65535) << (16 * ((mov >> 21) & 3)), size_mib << 20)
            branch = self.word(0xf58d54)
            self.assertEqual(branch >> 26, 5)
            self.assertEqual(0xf58d54 + 4 * ((branch & 0x3ffffff) - (1 << 26)), 0x864d80)

    def test_mismatches_do_not_partially_modify_layout(self):
        for tables, section in [(dict(self.tables, sdk=""), self.section), (self.tables, (0x4000, 1))]:
            with self.assertRaises(ValueError):
                compact_redengine_image(self.image, section, tables)
        for site in (0xf58d54, 0x864d80):
            with self.image.open("r+b") as stream:
                stream.seek(self.section[0] + site)
                stream.write(bytes(4))
            with self.assertRaises(ValueError):
                compact_redengine_image(self.image, self.section, self.tables)
            self.assertEqual(self.word(0x89e8), 0xd2c00181)
            self.assertEqual(self.word(0x4dbc), 0xd2c00049)
