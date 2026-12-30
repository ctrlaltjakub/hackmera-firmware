# Hackmera firmware

Hackmera extends the original camera software with a [hybrid card module](hybrid/README.md) written in C for ARM7TDMI. The companion [Hackmera app](https://github.com/ctrlaltjakub/hackmera-android) manages pictures, film simulations, settings, backups and supported USB operations.

**Development hardware only. No camera model is cleared for installation.** A wrong sensor driver can leave the menus working while Photo and Video fail. An interrupted write can prevent startup. The programs in `build/` are host tests, emulation images and disposable data. Keep them off a real card. The project does not ship a manufacturer firmware image or a factory restore package.

## Hybrid firmware

The sole target is the SP140A sensor with display ID 0x9109. Build the loader and module with `make hybrid-kit`. These contain only the extensions. Run `make test-hybrid` with a local v008 reference in `LEGACY8` to test the original menu, controls, film simulations, paired capture, startup sound options, card handling and restore checks in an emulator. The Android project has an independent byte-for-byte comparison against the earlier web installer.

[USB remote control](docs/REMOTE.md) is experimental. One previously modified camera and a Fairphone 6 produced a verified photo and a short video under phone control on 0.3.4-dev. On 0.3.11-dev the phone changed settings and imported a RAW + JPEG pair. On 0.3.12-dev it browsed files with gaps in their numbering. On 0.3.13-dev it paused, resumed and stopped the same movie, then switched to storage from the menu without unplugging. On 0.3.14-dev the first cable reconnection from the movie thumbnail also opened storage. More devices and repeated trials are needed. See [the controls and connection steps](docs/REMOTE.md#controls-in-the-hybrid-build).

Since 0.3.10-dev, the card module [mirrors changes to the file allocation table](docs/STORAGE.md#hybrid-v008-allocation-table-experiment) on supported FAT32 cards. It cannot repair existing differences or guarantee that both copies survive a power loss. Run `make test-hybrid-mirror` with `LEGACY8` set to exercise the simulated card tests.

## Earlier independent firmware research

The following experiments cover standalone startup, a replacement interface and drivers. They remain available for research. The hybrid build keeps the original startup artwork, navigation and sounds. Results below only apply to the programs named.

Run `make card-startup` to [load a signed startup program from a virtual card](docs/MINIMAL.md#from-a-signed-file-to-independent-startup). One test runs on battery and returns to the startup code. A second simulates plugging in USB and requesting two restarts. Both check that build 1 ran, build 2 ran once, and build 1 returned. The [physical battery test](docs/MINIMAL.md#physical-card-startup) now has all 14 checkpoints on one camera. Independent USB startup remains a model.

Run `make standalone` for the [independent startup rehearsal](docs/MINIMAL.md#standalone-startup-rehearsal). It exercises a signed trial, software restarts over virtual USB, report readback and fallback on a full-size simulated card. The faster `make minimal`, `make minimal-card` and `make minimal-usb` targets isolate each part. On one SP140A unit, our [reset entry and signed trial](docs/STARTUP.md#running-before-the-installed-application) ran at power-on and returned to the installed system. Run `make first-arm` to reproduce the early result in isolation. A [second physical trial](docs/STARTUP.md#physical-recovery-file-read) found and verified a signed recovery test file on microSD before the installed application started. Firmware repair and USB recovery remain unverified.

Run `make trial-transition` for the [screenless card experiment](docs/MINIMAL.md#running-a-complete-test-from-the-card). It also checks [interrupted replacement on the existing lab layout](docs/STARTUP.md#interrupted-lab-replacement). These tests run entirely on the computer. They do not build a camera installer.

| Area | Implemented | Physical evidence |
| --- | --- | --- |
| Controls and screen | Home, capture, video, gallery, settings, icons, original pixel lettering, startup and five original sounds | Four controls, the logo, warm display transfer and microphone timing on one legacy camera. Independent audio transfer and cold initialization remain open |
| Capture | Single-exposure RAW + JPEG, twelve built-in looks and up to sixteen film simulations, optional date and time, EXIF, DNG and AVI | [Synthetic preview timings and film comparisons](docs/LIVE.md) with one physical camera and two local RAW examples. Sensor startup, real frame delivery and exposure control still require board testing |
| Storage | FAT16, FAT32 and exFAT, shot pairing, recovery after interrupted writes, two internal slots | Read a signed test file, staged an update and wrote checkpoints on one 32 GB FAT32 card at power-on. Formatting and other card types still use simulated devices |
| Connectivity | [USB remote](docs/REMOTE.md), disk, webcam, live status, clock sync, settings receipts and signed update protocol | The real clock was read. Real USB storage with a phone used the legacy firmware. [Fifteen signed test launches](docs/MINIMAL.md#usb-control-of-a-warm-trial-on-one-camera) used the existing USB drive connection. Independent USB startup needs validation |
| Recovery | Inactive application bank, trial boot, explicit confirmation, fallback | A signed SD trial ran across three starts under the existing loader. A separate RAM trial ran before the installed application on one power-on. Independent flash writing and recovery still require qualification |

Read [board identification and startup](docs/STARTUP.md), [hardware evidence](docs/RESEARCH.md), [the RAW receiver](docs/CAPTURE.md), [photo and video encoding](docs/VIDEO.md), [microphone and speaker](docs/AUDIO.md), [the reset-to-playback test](docs/RESET.md), [live USB tests and button replay](docs/DIAGNOSTICS.md), [card compatibility](docs/STORAGE.md), [internal flash reads](docs/NOR.md), [USB](docs/USB.md) and [safe updates](docs/UPDATE.md) before interpreting test results. A successful lab program started by an existing system cannot establish that the camera can start by itself.

## Run locally

Use a Linux checkout on a filesystem that supports sparse files. Tests create regular files under `build/`. Large card tests rely on sparse allocation for volumes up to 128 GiB. Never point them at a device or a mounted card.

Install Make, Clang with the AddressSanitizer and UndefinedBehaviorSanitizer runtimes, the GNU Arm Embedded toolchain (`arm-none-eabi-`), Python 3, FFmpeg, mtools, dosfstools, exfatprogs and util-linux with sfdisk. Use a Python environment with Pillow, Unicorn and cryptography installed. Activate it before running Make so that `python3` and `PYTHON` use the same environment.

    make CC=clang screens
    make CC=clang test
    make CC=clang test-arm
    make CC=clang test-cards

The first target writes screen previews as PPM images. The next two run native checks and execute ARM instructions with simulated peripherals. The last tests card formats and partition layouts. The output of `make download` is a local USB test. It does not retrieve any files from a server.

Optional cross-project tests use the Android build's returned settings file in `HACKMERA_TEST_RESULT` for `make test-phone`. The legacy migration tests use private, lawfully obtained matching software in `LEGACY8` and `LEGACY12` for `make test-migration`. With the same variables, `make test-startup` replays reset, button scanning, Photo and Video geometry and saving a test photograph to a virtual FAT32 card. It needs mkfs.fat and Pillow for system Python 3. Add `LEGACY6` to include a third version. These inputs are never part of a standalone build or public release.

## Code map

- `hybrid/` contains the current card module, loader and compatibility tests.
- `src/` contains the user interface, application state, original effects and host-independent imaging.
- `runtime/` processes buttons, incoming frames, storage events and audio through a board interface.
- `storage/` and `playback/` handle card data, internal storage and decoding.
- `usb/` contains the device protocols. `boot/` implements signed package checks and bank selection.
- `port/arm7/` holds the reset vectors, interrupt entry, startup code and linker layouts used in the two-stage emulator.
- `port/gp/` contains individually tested hardware interfaces. Each has explicit prerequisites.
- `migration/` holds separate interoperability diagnostics for specific existing Hackmera loaders. The independent system never calls these services.
- `tests/` uses generated inputs, emulation and readback through independent decoders. No personal photographs are required.

## Credits and terms

New code uses [PolyForm Noncommercial 1.0.0](LICENSE.md). The [existing web firmware](hybrid/BASELINE-LICENSE) and [upstream MIT and 0BSD contributions](hybrid/firmware/NOTICE) retain their original terms. The [Hackmera imaging library](src/imaging/LICENSE) retains its 0BSD licence. See [FatFs](vendor/fatfs/README.md), [TJpgDec](vendor/tjpgd/README.md) and [Monocypher](vendor/monocypher/README.md) for third-party terms and provenance. The palette is [Simply 9 by Obsidiportal](https://lospec.com/palette-list/simply-9).

Independent project. No affiliation with Kodak, RETO or Generalplus.
