#pragma once
// Use the retained texture layout even in standalone macOS tests.
#include "nvn_tex.h"
#define NVN_CPU_DECODE_HAS_LAYOUT 1
#include "../nvn_cpu_decode_cache.h"
#undef NVN_CPU_DECODE_HAS_LAYOUT
