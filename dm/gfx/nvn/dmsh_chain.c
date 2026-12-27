// Translation chain version of the B shader library (dm/gfx/tools/dmsh_chain.py --header):
// kept in its own translation unit so a chain bump does not invalidate nvn_mtl.m or the gfx tests that include it.
#include <TargetConditionals.h>
#if (TARGET_OS_IPHONE && !defined(DM_NVN_MODERN_RENDERER)) || defined(DM_NVN_LEGACY_RENDERER_TEST)
#include "legacy/dmsh_chain.h"
#else
#include "dmsh_chain.h"
#endif

const char *dm_sh_chain(void) { return DMSH_CHAIN; }
