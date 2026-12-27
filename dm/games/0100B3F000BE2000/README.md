# Pokkén Tournament DX (`0100B3F000BE2000`)

The Switch update `v458752` displays version 1.3.3. The [profile](game.tsv) loads `main`, `subsdk0` (GLSLC), `subsdk1` (NintendoSDK_movie), and `sdk`. The game uses Bandai Namco's engine, Nintendo SDK 4.4.1 and NVN 53.313.

## What it needs

- The game requests a 3.14 GiB heap, which fits in the profile's 3.25 GiB heap region. Its NPDM declares no system resource for virtual address memory. The rewriter applies the existing SDK 4 VammManager rules. The game module needs no cuts.
- The game sets NVN depth to near zero. The profile uses the same convention for pipeline prebuilds. It keeps the game's own present interval.
- The two supplied Battle Pack licenses were recognized and mounted by the existing add-on handling.

## Found on this game

- [GLSLC outputs in Bandai Namco DRP archives](../../../docs/reference/shaders.md#glslc-outputs-in-bandai-namco-drp-archives) (resolved). The shaders in `NX/shader/effect.drp`, `NX/shader/shader.drp` and `NX/font/font.drp` restore the opening movie and the startup dialog text. All 201 shader stages built for the Mac.
- [An unbound uniform slot reads the zero bank](../../../docs/reference/rendering.md#an-unbound-uniform-slot-reads-the-zero-bank) (open). The host reports slot 8 unbound for several opening and title shaders and supplies its zero bank. The Switch-side binding values and any visual effect remain unverified.

## Mac testing

The development build ran on an Apple M6 Mac mini with macOS 27.2.1 and Xcode 27.2 (27B52), using a 1280×720 window, the Metal HUD and a 60 Hz display. The opening movie averaged **59.7 FPS** over 13.4 seconds, the title averaged **59.7 FPS** over 7.6 seconds and the 3D partner selection averaged **59.7 FPS** over 12.6 seconds. Measurements use on-screen display intervals.

The run covered trainer dialogue, the name-entry applet, avatar registration, 3D partner selection and arrival at the Ferrum Region map with audio enabled. Combat, the base version and the iOS runtime remain unverified. Final Mac and iOS packages were skipped.

## Running on the Mac

Pass the game's NSP folder to [`scripts/build_ipa_from_nsp.py`](../../../scripts/build_ipa_from_nsp.py) with `--platform mac`. Add `DM_METAL_HUD=1` to its launch command to show the Metal HUD. The title screen prompts for **L + R**.

## TonTon iPad compatibility

- [Legacy depth prediction](../../../docs/reference/rendering.md#legacy-depth-prediction-and-secondary-blend-sources): fragment `6d348d1e77602543_b` reports the same invalid-depth error for both depth-less and Depth16 descriptors. The shared precompile guard is GPU-regression tested.
- The A10X log also records unbound vertex constant bank 1 and an address fault. The unified zero uniform bank prevents the unbound read from sharing the writable storage sink; installation alone does not prove the game is fixed.
- [Missing captured stages](../../../docs/reference/shaders.md#captured-nvn-stages-missing-from-the-offline-map): M2 captures `7f80dae1c4528abc`, `c0eb687c3323a8ea`, `2e5f3ae7af089b5c`, and `264c9a364b6ad468` have verified control/code identities. Only the first shares an exact code area with existing static programs; no alias to a similar shader is used. All 158 stages in the augmented external profile translate successfully. Rebuild and device installation are tracked separately from gameplay, which the user tests.

The minimum-16.1 legacy host `20261029.2` was installed on both iPads with code/version readback. The augmented-resource `20261029.3` update is installed on both devices. The user still reports black on M2; the new log no longer reports those four missing stages but still reports unbound constants. Resource completion alone did not fix the picture.

### Compact binding replay repair (2026-10-29)

[Compact buffer bindings](../../../docs/reference/rendering.md#compact-buffer-bindings-lost-by-legacy-replay)
were silently discarded by this game's frozen legacy host. The production
recorder/replay regression passes 252 checks; the old host fails all 112 compact
binding checks. Minimum-16.1 build `20261029.5` includes the shared host repair
without changing the frozen shader chain. Packaging and device installation are
in progress; this does not establish a corrected picture or gameplay.

Device confirmation: both iPads have `20261029.5` installed with code/version
and saved-state readback. The user confirmed that M2's picture is restored after
relaunch and Start. This confirms the compact binding repair for that scene;
full gameplay, A10X rendering and performance remain unverified. The next M2 log
still exposes additional runtime stages, so coverage is not complete. Five
additional exact captures were saved and validated outside the repository. The
expanded matching 163-stage macOS/iOS set compiles successfully; a later host
rebuild and package must carry it. The installed `.5` still contains 158 stages,
and the user's current game was not interrupted.

### Classic Metal encoder ordering (2026-11-21)

An A10X iPad running Gamebox 60.120 aborted at `enc_r_begin` after 9,000
frames. Metal reported an encoder already active on the command buffer.
The classic renderer could open a blit after the initial pass boundary while
preparing textures. Render encoder creation now ends that outstanding blit
through the existing fence path. The Metal validation regression copies a
pixel to the attachment then verifies a load/store pass preserves it. The
classic suite passed 299 checks on macOS and the renderer compiled for iOS
16.1. Packaging for the deployed shader chain and the A10X scene retest are
still open.

On the A10X iPad running iPadOS 17.7.11 and Gamebox 60.172, the
training arena loaded and attack input registered damage. The arena
and health bars drew at 43–48 fps. Both fighters were invisible, so
the arena does not yet pass gameplay validation.

### Retained M2 fighter rendering (2026-12-26)

The retained 1.3.3 build uses 166 stages from a3a5cfdab59c. With this
specific baseline, set `pokken_nx` in the local signing configuration to
the extracted NX directory. The staging step runs
`dm/ios/tools/export_pokken_stages.py` once. Subsequent builds reuse the
signed set. The 35 additional DRP stages have their own reflection,
integer outputs and non-point vertex libraries. Keep the original stage
map and point entries intact.

Completing the map and resolving triangle PSO errors alone left both
fighters invisible. In frame 4500 of free training, 16 transform-feedback
draws prepared the fighter geometry. The legacy shaders 79966d1954052bc6
and 7576af11f62b1b1b test the vertex index against `dm_tf.args.x` at
vertex buffer 14. Always reflect the feedback pipeline for this title.
Bind the 64-byte capture block only when the actual shader declares it.
The byte counter recorded at draw submission cannot prove GPU writes.

On an M2 iPad with iPadOS 16.1, 60.619 restored both fighters in Gengar
and Pikachu free training and in two rounds of Lucario CPU battle,
including phase shifts and the result screen. Frame generation was
tested both on and off. Under heat, the CPU battle with interpolation
had a median of 51 game FPS and 102.5 displayed FPS. The following round
without interpolation had a median of 60 game FPS. The rounds differ in
action and duration. Returning to the library from the gear menu still
failed at the result screen. A10X has not been retested with this fix.

### M2 follow-up, 60.622

With runtime profiles, an unset device API reads as 0.0. Let the retained
renderer select 53.313 for SDK 4 in that case. Treating zero as an override
caused a guest break before graphics initialization.

The failed shelf return in the previous test involved timed DM_KEYS input.
A finite replay can now retire after all its input threads have finished
and been joined. On iPadOS 16.1 the gear menu returned from the result
screen, the game reopened to the map and the gear returned again within
the same app process. Both runs used isolated saves with cloud sync off.

At thermal state 2, two Lucario CPU matches at Ferrum Stadium with MetalFX
and interpolation enabled yielded 189 samples over four windows, including
round transitions. Median game/display FPS was 60/120. In the rematch,
94 of 102 samples were at least 59 game FPS and the low was 55. The first
match dipped to 51 during effects. Real GPU work reached 18.7 ms even with
no new pipelines. These are live matches with different actions, not a
deterministic benchmark or a guarantee of 120 displayed frames per second.
Under sustained load the renderer spends less on motion search, scales
midpoints directly, and admits fewer midpoints until game cadence recovers.
Real frames keep the selected spatial scaler. A startup diagnostic about
an unbound stage 1 cb8 remains, also seen in 60.619.
