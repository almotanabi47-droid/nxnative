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
