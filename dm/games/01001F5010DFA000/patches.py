# Pokémon Legends: Arceus (01001F5010DFA000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py; MATCH_CUTS as described there
# ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py

# Fix for the missing null check after weak_ptr::lock in the game's own code (the note's "Crash in the capture demo", GitHub issue #712). main+0x16e33ec reads a weak reference at
# this+0x88 to the 0x500-byte field scene object (main+0x16d08c0), locks it (main+0x16e9e98), and dereferences [result + 0x118] without checking for null. The only caller chain is
# field_setup state 0x1b (after state 0x18 fills +0x88) -> ItemChangeView -> capture_task (main+0x1ccf1a4) -> main+0x19d2368 -> main+0x16e33ec, so +0x88 is never unset when reached.
# During scene exit, FieldTeardown (main+0x18756e4) checks task_mgr unlocked in state 1 before stopping [owner+0xb8], then destroys the scene object in state 2 (main+0x18759f4) without
# re-draining task_mgr while capture_task on JobThread2 still holds a lock on owner. Locking +0x88 then returns null, causing a data abort at main+0x16e34fc. The cuts return the empty
# result ({0, 0} through x20) on both null paths before taking any reference; all 12 direct reads of the result ([ball+0x810]) null-check it and the ball belongs to the dying scene.
#   main+0x16e33ec, 2672 bytes, in 1.1.1. The room is two of the function's five identical blocks (mov w23, wzr; b main+0x16e3a14) at main+0x16e3da4, whose two branches move to the
#   block at main+0x16e3d88. Taking the function's abort stub instead, as the issue's first form did, moves its callers to a stub in the next function, which a function match cannot hold.
capture = 'capture demo: the empty result when the weak reference at +0x88 is unset or dead'
MATCH_CUTS = {'main': [
    {'name': capture, 'size': 2672, 'fingerprints': ['123f93c4fa74d68f6100dab6ec8310a5047b2b3535b72361b6e658e3e48d792e'],
     'cuts': [
         # stur xzr, [x29, #-0x60]  →  b the empty result
         (48, 'bf031af8', '64020014', capture + ': no reference at +0x88 (as 1.1.1 main+0x16e341c)'),
         # b main+0x16e3420  →  b the null check
         (1084, 'fefeff17', '5f010014', capture + ': after the lock (as 1.1.1 main+0x16e3828)'),
         # b.ne to the freed blocks  →  b.ne to the identical block at main+0x16e3d88
         (1480, '811f0054', 'a11e0054', capture + ': frees a duplicate block (as 1.1.1 main+0x16e39b4)'),
         (1552, '811d0054', '611c0054', capture + ': frees a duplicate block (as 1.1.1 main+0x16e39fc)'),
         # the null check: ldur x8, [x29, #-0x60]; cbnz x8, main+0x16e3420. The empty result: stp xzr, xzr, [x20]; b the epilogue at main+0x16e3cd0
         (2488, 'f7031f2a1bffff17f7031f2a19ffff17', 'a8035af8c8b3ffb59f7e00a9c8ffff17', capture + ': the null check and the empty result (as 1.1.1 main+0x16e3da4)'),
     ]},
]}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md): what, its binding now, the loosest it could have (goal),
# purpose, why; blocked or kept: why the gap stays open (cannot close yet, or left open on purpose); checked: what was checked on game files (else a judgement)
BINDING = [
    {'what': 'capture demo: the empty result when the weak reference at +0x88 is unset or dead', 'now': 'game', 'goal': 'game', 'purpose': 'runtime',
     'why': "the game's own FieldTeardown destroys the field scene object without re-draining task_mgr after stopping [owner+0xb8], and main+0x16e33ec dereferences weak_ptr::lock without a null check; no host service is on the path, so no host or engine rule can hold it. Whether another Game Freak game shares the function is unchecked",
     'checked': "function-matched on both 1.1.1 and 1.0.0: exactly one match (5 cuts) on each, a 1.1.1 boot to the field setup, and the patched function run on 1.1.1's own bytes in a small interpreter for both null paths. Issue #712's reporters ran the earlier cuts for about 7 hours with no crash (one skip hit right before a new scene loaded)"},
]

# Fresh rewrites use dm.h IDs. Only retained legacy images need the compatibility translation.
# Camera, HUD and variable frame-time consumers verified against Arceus 1.1.1.
# Geometry reference: Fl4sh9174/Switch-Emulator-Ultrawide-FPS-Mods.
display_obs = [
    (0x1261ba0, 2083, "b9024008", "Device camera aspect in w8 after the original MOV/MOVK pair"),
    (0x191ddd8, 2083, "b9024288", "Device camera aspect in w8 after the original MOV/MOVK pair"),
    (0x19336c4, 2083, "b902329f", "Device camera aspect in w8 after the original MOV/MOVK pair"),
    (0x275065c, 2083, "b9024008", "Device camera aspect in w8 after the original MOV/MOVK pair"),
    (0x124ee04, 2339, "b9002109", "Device camera aspect in w9 after the original MOV/MOVK pair"),
    (0x194a664, 2339, "d29999aa", "Device camera aspect in w9 after the original MOV/MOVK pair"),
    (0x124eac4, 2595, "b902410a", "Preserve device aspect when a camera descriptor supplies the original 16:9 in w10"),
    (0x2abe894, 36, "2d408500", "Device HUD rectangle through saved x8; original LDP pairs read four floats"),
    (0x2a7e734, 39, "b9419022", "Publish real elapsed frame nanoseconds before the rendering frame"),
    (0x29faf98, 295, "1e270101", "Animation time step through w8 before the original FMOV s1,w8"),
    (0x2af25fc, 295, "1e270100", "Animation time step through w8 before the original FMOV s0,w8"),
    (0x2aa2790, 551, "b940ee6a", "Select interval one through saved w1 before the NVN setter"),
]
OBS = {"aee8f150dda1b5a838806e1a5ea6827a": display_obs}

CAPABILITIES = {"aee8f150dda1b5a838806e1a5ea6827a": ("ARCEUS_TIMING",)}
