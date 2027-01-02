# Hackmera for the existing camera interface

This branch builds two additions to a privately held v008 program. The original software supplies startup, menus, media drivers, the clock and sounds. A small loader starts the camera extension from the card. The extension adds the earlier Hackmera features and checks both the sensor and display on each load. A missing or unreadable module leaves the camera with its built-in application.

**Experimental. Do not copy build outputs to a camera.** No installer has been qualified for public use. The original updater can permanently disable the camera. A restore still depends on a working boot path. The module cannot protect an original camera before it first runs.

## 0.3.15-dev (experimental source preview)

The camera and Remote can show JPEGs with the rotation chosen in the Android app. The card module rotates the decoded preview once, before the filename and buttons appear. The JPEG, RAW and capture record stay unchanged. A missing, damaged or stale hint falls back to the original view. The camera reads a rotated JPEG a second time to check its contents. This can add a delay when browsing. The [pixel tests](tests/playback.py) and [simulated Gallery](../migration/remote_gallery_rotation.py) use synthetic pictures. On one SP140A camera with display 0x9109 the owner saw the 90° turn in Playback after a verified update from 0.3.14-dev. Physical Remote and browsing speed remain unmeasured for this version.

### Rotation file

For `DCIM/PICT0123.JPG` the optional file is `HMETA/PICT0123.ROT`. It must be exactly 52 bytes. Integer fields are unsigned 32-bit little-endian. Both FNV-1a checks use a starting value of 2166136261 and multiplier 16777619.

| Offset | Value |
|---|---|
| 0 | Four ASCII bytes `HRT1` |
| 4 | FNV-1a over bytes 8 through 51 |
| 8 | Original JPEG length in bytes, from 1 to 16 MiB |
| 12 | FNV-1a over the entire JPEG |
| 16 | Clockwise quarter turns from 0 to 3 |
| 20 | The 32 bytes of the JPEG SHA-256 digest for Android |

The camera verifies both FNV-1a values and the length. If the hint is absent or malformed there is no second JPEG read. A hint never authorizes a file change or deletion. A JPEG number can be reused, so Android must check the full digest against the current JPEG before applying an edit.

### Remote and card support

Opening Remote after the camera display sleeps now requests the same wake action as connecting the cable. The scanner can then offer **Switch to files** without a physical button press. This [wake check](../migration/remote_wake.py) passed in the simulator. After about three minutes at the menu, the Fairphone opened Remote and switched to storage without pressing a camera button or unplugging.

The [Remote controls](../docs/REMOTE.md#controls-in-the-hybrid-build) now include Quick settings and Gallery. In Photo, hold Up for settings or tap Play to browse photos and videos on the camera. In Gallery, use Shutter to play, pause or resume a video. Back stops playback. A second Back returns to the main menu. The Fairphone tests covered [Quick settings and browsing](../docs/REMOTE.md#quick-settings-and-gallery-on-the-fairphone) on earlier builds. On 0.3.13-dev the Fairphone showed **Paused** at two seconds and could resume and stop playback. [Switch to files](../docs/REMOTE.md#switch-to-files) reached the drive from the main menu without unplugging. The first [cable reconnection from Gallery](../docs/REMOTE.md#returning-to-storage-from-gallery) also worked on 0.3.14-dev in one physical trial.

On supported FAT32 cards, the original v008 software sometimes updates the first file allocation table and leaves the second unchanged. The module [checks and mirrors new changes](../docs/STORAGE.md#hybrid-v008-allocation-table-experiment) when v008 writes them to the card. If verification fails, the module suspends mirroring until restart. Normal camera writes continue. Existing differences remain unrepaired and power loss can still leave the tables inconsistent.

The card module records [USB timing](../docs/REMOTE.md#measuring-a-missed-connection) in RAM for the debug app. It keeps the original timeout and allows [one retry](../docs/REMOTE.md) after a specific missed connection. It also [reuses reserved card space](../docs/ORIGINAL.md#card-records-after-a-normal-startup) for the startup log and settings. The camera marks each new report incomplete, flushes it, then reads it back before publishing the first letter. A live USB match is still required before Android discards the previous module.

### Verify the three Android package assets

Run from the root of a fresh source checkout. The verified build used x86-64 Linux, Python 3.15.3, GNU Make 4.4.1, `arm-none-eabi-gcc` 12.2.1 20221205 (`15:12.2.rel1-1`), GNU Binutils 2.40 (`2.40-2+18+b1`) and GNU Coreutils 9.11. Put the `arm-none-eabi-*` tools on `PATH`. No third-party Python packages, camera or manufacturer image are needed.

```sh
python3 -B hybrid/kit.py &&
make PYTHON=python3 build/reserved-8.module &&
sha256sum --check <<'SHA256'
e7fc1eaa9dd1c6a9b44d4f17b9a89545b2fb381715ffc3f9ceb53e733d411810  build/hybrid/loader.arm
afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633  build/hybrid/v008.arm
6c15453d236d3377be17d19d1461593a5b6dd78c600706d17a95fc4e99990d98  build/reserved-8.module
SHA256
```

All three files must report `OK`. The loader is 172 bytes. The card module and the helper for hardware checks and backup are each 65,536 bytes. Package only those three outputs. The historical `firmware/releases.json` lists earlier builds.

## Reproduce the checks

To include the 0.3.3-dev comparison build, run `make hybrid-kit`. The current loader, extension and symbol map appear in `build/hybrid/`. The `legacy-033` subdirectory holds a separate test module and map. The build reads no manufacturer image or personal files.

For emulation, install Unicorn for Python, mtools and dosfstools. Provide a `python3` on `PATH` that can import Pillow in isolated mode. Set `LEGACY8` to a private, unmodified v008 program file and run `make test-hybrid`. The test checks the program fingerprint before using it. It emulates the ARM loader, card module and selected native functions with simulated sensor replies and storage. The playback test exercises the deletion hint and Play gesture, verified JPEG and DNG pairs, missing or invalid records, and preservation of unrelated media. The optional `HYBRID_TEST_OUTPUT` directory accepts the private output of the Android interoperability tests. No camera or network access is required.

- The original 0.2.7-dev source came from the [Hackmera web project](https://github.com/ctrlaltjakub/hackmera/tree/dda9743b89512838a455f008de399673fe8d2c67/firmware). A build before the changes matched its published module byte for byte.
- The fixtures are synthetic HMF1 and HMF2 settings exported by that project’s test generator. They contain four film simulations and drawn icons. They exercise native filters, boot options, audio and RAW settings.
- The loader stays identical to the existing v008 loader. A separate linker section for each unused variable keeps the obsolete HACK.INI buffer out of the 64 KiB allocation.
- The board check uses the running v008 sensor interface, reads three ID pairs including one in reverse order and verifies the previous page after restoring it. It checks the display reply cached during startup on both sides of this operation. It stops before enabling features or requesting a restore if the hardware differs or the reading fails.

Keep the [Hackmera baseline licence](BASELINE-LICENSE) and [upstream notices](firmware/NOTICE) with these components. New work uses the [repository licence](../LICENSE.md). No camera program, graphics, sounds, media or chip backup are included.

## Stock behavior

See [the stock backup experiments](../docs/ORIGINAL.md) before considering any first installation or return to v008. The 0.3.2-dev USB status response uses 255 for unavailable battery bars while the first average is pending or the stored and displayed levels disagree. This reading is sampled at connection time.

## Device results

On one previously modified SP140A camera reporting display 0x9109, the 0.3.1-dev card extension produced a JPEG with the selected date and clock. The camera clock itself was still at its initial date. In disk mode the phone parser running on a Linux host matched four successive live USB readings to the card, with increasing uptime. This did not test a physical Android USB connection. Startup still chose the menu on this device when the card finished mounting after the mode switch.

The Android card-only updater later used five live status responses on the same connection. It backed up the card, copied 0.3.2-dev and kept the old extension until the next successful startup. The owner observed the live Photo preview directly after the logo. The new startup record contained the unchanged settings fingerprint, all three film simulations and the date-plus-time preference. Only the extension and boot log differed from the previous 82 files after cleanup.

Using the Android clock logic on a Linux host, the camera accepted one proposal and one confirmation. It acknowledged the hardware clock readback. The reported local time was within one second at the first check and matched at the follow-up about 50 seconds later. Status extrapolates the time from the initial hardware sample and elapsed ticks. This check by itself does not establish retention across a power cycle.

The 0.3.3-dev card module replaces the connection-time battery snapshot with a live estimate. The camera’s on-screen value can freeze during charging. Its averaging routine can even advance on an old conversion. The module reads the same battery channel without controlling the converter. It requires four changing, valid readings within two seconds. A missing, stalled or invalid measurement gives 255 (unavailable). A falling signal caps the average. Bars use the camera’s thresholds and do not establish charge percentage or readiness to update.

Run `migration/battery_live.py` with `LEGACY8` set and the current kit built. Optionally set `HACKMERA_MODULE_032` to a verified 0.3.2-dev module, `HACKMERA_MODULE_034` to 0.3.4-dev, `HACKMERA_MODULE_035` to 0.3.5-dev, `HACKMERA_MODULE_036` to 0.3.6-dev, `HACKMERA_MODULE_037` to 0.3.7-dev, `HACKMERA_MODULE_038` to 0.3.8-dev, `HACKMERA_MODULE_039` to 0.3.9-dev, `HACKMERA_MODULE_0310` to 0.3.10-dev, `HACKMERA_MODULE_0311` to 0.3.11-dev, `HACKMERA_MODULE_0312` to 0.3.12-dev, `HACKMERA_MODULE_0313` to 0.3.13-dev and `HACKMERA_PREVIOUS_MODULE` to 0.3.14-dev. The test also checks the 0.3.3-dev build. The test drives simulated conversion interrupts in USB disk mode and reads the real firmware’s status messages. A physical charging curve remains unverified.

The 0.3.4-dev module adds [experimental USB remote control](../docs/REMOTE.md). One Fairphone 6 performed a card-only update from 0.3.3-dev, displayed the live preview, took a photo, recorded a short video and verified the files after reconnecting normally. This test used an already modified camera. First installation through Android still needs a physical test.

The 0.3.5-dev module counts valid requests from the foreground Remote screen as activity. Its timer guard leaves USB remote control disabled when the original key scanner differs. The change is confined to the card extension.

At SELECT MODE on 0.3.7-dev or later, hold **Up** until **REMOTE - CONNECT USB** appears. Release the button, then connect to the phone while the prompt is visible. The invitation expires after about 20 seconds. Press **Down** to cancel. Nothing is written to the card for this request. For 0.3.4 through 0.3.6 hold Up before and during connection, then release after three seconds.

The 0.3.6-dev card extension adds the menu selection to USB Remote. The icon can pulse without canceling a pending press. See the [packet description](../docs/REMOTE.md#restricted-controls) and [menu tests](../docs/REMOTE.md#menu-selection).

The USB status request is a 64-byte vendor read with request 0x4b, value 1 and index 0x484d. The running extension advertises “Hackmera Link” only when the expected USB service is available. The response includes the running version, hardware IDs, a startup correlation value, settings fingerprint, clock at connection, elapsed ticks, battery bars and photo stamp mode. Clock progress on the phone is estimated from ticks. The check associates a drive with a running camera for display. It cannot authorize an internal firmware change. For a card-only update Android also requires the precise supported module, repeated live checks, explicit consent and a verified backup.
