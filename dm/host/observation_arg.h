#pragma once
#include "dm.h"

// The retained 1.1.1 image predates the current observation numbering.
// Translate only observation IDs at registration, never the callback parameter.
static inline int dm_observation_arg(int arg) {
#ifdef DM_ARCEUS_V262144_INPUTS
    int param = arg & ~255;
    switch (arg & 255) {
        case 31: return param | OBS_ARCEUS_ASPECT;
        case 32: return param | OBS_ARCEUS_HUD;
        case 35: return param | OBS_ARCEUS_TIMING;
        case 36: return param | OBS_ARCEUS_TASK_TRACE;
    }
#endif
    return arg;
}
