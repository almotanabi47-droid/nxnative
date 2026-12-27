"""Exercise both retained device-version selectors without loading a game."""
from pathlib import Path
import subprocess
import tempfile
import unittest

DM = Path(__file__).resolve().parents[2]
STUBS = """
#include <assert.h>
#define LOG(...) ((void)0)
static int sdk = 4, ounce, major, minor;
#define DM_GAME_NVN_API_MAJOR major
#define DM_GAME_NVN_API_MINOR minor
static int dm_sdk_major(void) { return sdk; }
static int dm_sdk_ounce(void) { return ounce; }
static int dm_sdk_nvn2_item(unsigned item, int *out) { *out = 39; return 1; }
static int g_devinfo[] = {55, 15}, g_devinfo2[] = {231, 30};
"""
CHECK = """
static void expect(int x, int y) {
    int api[2] = {-1, -1};
    nvn_api(api);
    assert(api[0] == x && api[1] == y);
}
int main(void) {
    expect(53, 313); // Pokken DX, SDK 4, runtime profile 0.0
    major = -1; expect(53, 313);
    major = 0; sdk = 11; expect(55, 15);
    ounce = 1; expect(231, 39);
    major = 53; minor = 312; expect(53, 312);
}
"""


class RetainedNVN(unittest.TestCase):
    def test_zcull_storage(self):
        gfx = DM / 'gfx/nvn'
        source = r"""
#include <assert.h>
#include "nvn.h"
#include "nvn_tex.h"
#include "nvn_zcull.h"
int main(void) {
    nvn_texdesc d = { .width = 1920, .height = 1080, .format = NVN_FORMAT_DEPTH32F };
    assert(zcull_size(&d) == 0xffe0);
    d.width = d.height = 64;
    assert(zcull_size(&d) == 352);
    d.depth = 3;
    assert(zcull_size(&d) == 608);
    d.format = NVN_FORMAT_STENCIL8;
    assert(zcull_size(&d) == 0);
    d.flags = NVN_TEXTURE_FLAGS_ZCULL_SUPPORT_STENCIL;
    assert(zcull_size(&d) == 608);
    d.format = NVN_FORMAT_RGBA8;
    assert(zcull_size(&d) == 0);
}
"""
        for backend in ('legacy', 'oot16'):
            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as tmp:
                binary = Path(tmp) / 'zcull'
                subprocess.run(['clang', '-std=c11', '-I', gfx / backend, '-I', gfx / 'include',
                                '-I', gfx, '-x', 'c', '-', '-o', binary],
                               text=True, input=source, check=True)
                subprocess.run([binary], check=True)

    def test_api_selection(self):
        macro = next(line for line in (DM / 'host/dm.h').read_text().splitlines()
                     if line.startswith('#define DM_SDK_OLD('))
        for path in ('legacy/hle_nvn.c.inc', 'oot16/hle_nvn.c'):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                source = (DM / 'gfx/nvn' / path).read_text()
                start = source.index('static void nvn_api(int api[2]) {')
                end = source.index('\n}', start) + 2
                binary = Path(tmp) / 'select_api'
                subprocess.run(['cc', '-std=c11', '-x', 'c', '-', '-o', binary],
                               input=macro + STUBS + source[start:end] + CHECK, text=True, check=True)
                subprocess.run([binary], check=True)

    def test_x1_device_properties(self):
        for path in ('hle_nvn.c', 'legacy/hle_nvn.c.inc', 'oot16/hle_nvn.c'):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                source = (DM / 'gfx/nvn' / path).read_text()
                start = source.index('static const int g_devinfo[]')
                table = source[start:source.index('};', start) + 2]
                check = """
                int main(void) {
                    assert(sizeof g_devinfo / sizeof *g_devinfo == 0x69);
                    assert(g_devinfo[0x5f] == 32);
                    assert(g_devinfo[0x60] == 65535 && g_devinfo[0x61] == 1);
                    assert(g_devinfo[0x62] == 32 && g_devinfo[0x67] == 256);
                    assert(g_devinfo[0x68] == 16383);
                }
                """
                binary = Path(tmp) / 'device_info'
                subprocess.run(['cc', '-std=c11', '-x', 'c', '-', '-o', binary],
                               input='#include <assert.h>\n' + table + check, text=True, check=True)
                subprocess.run([binary], check=True)
