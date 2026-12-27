# Shared iOS game library host

The library builds **one host executable** for multiple Switch games. The
graphics, input, HLE and loader code is compiled once. Each game still has its
own patched guest program, profile and shader resources; the guest program is
placed in a distinct signed Mach-O section. Selecting a card chooses its
profile and data paths before the host starts.

`dm/ios/tools/library_embed.py` takes a local JSON manifest and generates
`game_profile.h`, `game_profile_runtime.c`, `embed.S` and `link-flags.txt`:

```json
{"games":[
  {"profile":"/absolute/path/to/0100000000000000/profile",
   "patched":"/absolute/path/to/that-games/patched-output"}
]}
```

The Xcode target compiles the generated registry and assembly with
`DM_LIBRARY_HOST=1`, includes `LibraryApp/Sources/main.m`, and uses the
generated link flags. It does not stage a particular game's `romfs.img`,
`msl` or `dm` directory inside the app bundle. Per-game files are stored at
`Documents/Games/<title-id>/Resources` and writable data at
`Documents/Games/<title-id>/UserData`.

`LocalCovers/` is Git ignored; any covers extracted from the owner's games
remain on that device or in its local build. Game resources, saves and signing
material must not be committed. The separate `NXGameLibrary` target remains a
UI-only prototype and is not evidence that the shared host can run a game.

`Sources/LibraryAppearance16.h` draws the same TonTon catalogue across
devices. A roomy iPad window uses the Mac-style composition: a wide artwork
banner with launch and settings actions above the game grid. Narrow iPad
windows use the compact layout. The artwork grid scrolls vertically,
including on phones. Cover images fill their 16:9 cards without stretching. Cover
selection updates the artwork and details; Play validates
the existing game before opening it. Long-press actions and controller
navigation still use the shared library implementation. iOS 26 or later
uses UIKit glass controls; the iOS 16.1 target uses standard button
configurations with the same layout.

The desktop launcher copies its selected hero and thumbnail images to the
paired Gamebox's `Documents/LibraryArtwork/<title-id>/` as `hero.jpg` and
`thumbnail.jpg`. This directory also accepts a shared `banner.jpg` and takes
priority over signed framework banners and cartridge icons. These transfers
do not rebuild games or write to game data or saves.

The **+** button imports an existing prepared game folder into that layout,
or moves a raw NSP/XCI/NSZ/NCA into `Documents/Imports` as a pending card.
Raw packages need the usual extraction, guest patching and shader build before
they can run. Adding an unregistered guest program also requires rebuilding
and signing the host app; the file picker alone cannot add executable code to
an already signed iOS binary.

The original shared host initializes process-wide profile and graphics state
once. An independent game host can return to the shelf in the same process
only if it implements [the optional teardown contract](../Engines/NxNative/README.md#independent-engine-return-to-the-library-air-6078).

### Isolated play tests on retained classic engines

First confirm the installed framework was built with `VerificationSave.h`.
Older frameworks and other loaders may ignore the test variable and use live
saves. Capture the original save fingerprints before the test. On a supported
engine, pass `DM_TONTON_TEST_SESSION` with the exact title ID for one launch.
Remove the launch override from the per-game settings immediately afterward.
Verify the fresh boot log contains `isolated verification save for` with the
expected ID and `cloud disabled` before sending any input.

The engine clones the committed local save trees into the app temporary
directory. Cloud synchronization and startup backups stay disabled for that
session. A title mismatch or snapshot failure prevents startup. A normal
return removes the temporary copy and restores the environment. A terminated
process can leave temporary files until the OS clears them. Confirm the live
save fingerprints again after returning. This test does not exercise real
cloud downloads or uploads.

For a classic frame generation run with the FPS label visible, set
`DM_FRAMEGEN_TRACE=1` for that launch. The `[fg]` rows report submitted
game pictures and the real and generated pictures with positive Metal
presentation timestamps over each `dt` interval. Divide each count by
`dt` for rates. Intervals crossing a focus or mode change are excluded.
Compare the two presentation counts directly, since missed real frames
can hide the contribution from generated frames in the rounded overlay.
Run `make -C dm/host/tests classic-regression` on a Metal-capable Mac to
check the counters, queue pacing, save isolation and texture paths.

From the repository root on macOS, run the isolation check with
```sh
clang -fobjc-arc -Idm/host dm/host/tests/t_verification_save.m dm/host/save_sync.c \
  -framework Foundation -o /tmp/t_verification_save && /tmp/t_verification_save
```
