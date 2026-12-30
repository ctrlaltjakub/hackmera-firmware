# Hardware evidence and open questions

This repository is for an independently implemented camera runtime. All UI graphics, text glyphs, controls and sound effects here are new. The processor specification, user-visible behaviour, file formats and register interfaces are interoperability information. No manufacturer program, resources, boot header, update, SDK or sensor initialization table is copied into these sources. The only imported camera processing code is the separately licensed 0BSD Hackmera imaging library.

Read the [board identification and startup investigation](STARTUP.md) for photographs, measurements and an optional offline trace of three versions.

## Observations

- [Generalplus GPCV2247F](https://www.generalplus.com/GPCV2247F-NQ51B-phLVZjqy6LN5006SVpnSNproduct_detail) lists an ARM7TDMI, 8 MiB of DDR memory, image scaling, hardware JPEG, sensor interfaces, SD and USB controllers. Product features do not specify board pin assignments or register programming.
- [Camera controls](https://petapixel.com/assets/uploads/manuals/kodak/kodak-charmera-manual.pdf) and the [Hackmera reference](https://github.com/ctrlaltjakub/hackmera) describe modes, the two internal photos, date ordering, gallery controls, film simulations, paired RAW files and settings. The screen is 160 by 80 pixels. Simply 9 by [Obsidiportal](https://lospec.com/palette-list/simply-9) is quantized to RGB565.
- A connected legacy unit with the card exposes USB mass storage 1b3f:8301. The card contains media and configuration. It does not expose a file for the internal SPI flash chip. A boot without a card can provide a webcam. Neither observation establishes sensor identity. The same USB ID occurs on other products.
- The [toolkit report](https://github.com/daemond-dev/charmera-toolkit/blob/main/docs/13-PHASE1-REPORT.md) and [sensor work](https://github.com/daemond-dev/charmera-toolkit/blob/main/docs/14-OV9732-REPAIR-SCOPE.md) give leads for power, reset, capture and sensor buses. Treat comments as hypotheses until observed. SP140A family and OV9732 have different control protocols. An acknowledged address or a read that echoes an address does not establish a chip identity.
- [An identification counterexample](https://github.com/daemond-dev/charmera-toolkit/issues/8) and a reported loss of capture after a web installation make JPEG-only or USB-only authorization unsafe. Old software may boot, play media and still be driving the wrong sensor. Three legacy installations on one hardware family do not validate this new runtime.

## Recovery before deployment

Preserve the exact per-unit image with two matching independent reads by a qualified hardware operator where available. A public dump cannot establish what ran before any modification. A new firmware reading flash after overwriting it is too late. The ordinary USB storage interface has no documented way to read a complete chip. No attempt is made to bypass access controls. A board programmer and a verified recovery path are needed for experimental cold boot work until an alternative has been demonstrated. A two-megabyte chip dump must never be treated as an SD updater payload.

Require explicit agreement, an exact tested device profile and confirmed post-boot operation. Unknown profiles, invalid reads, ambiguous responses, missing recovery, active writes and an untested boot path are stop conditions. Never distribute an experimental memory image as a camera update.

## Provenance

Observe lawful operation and implement the required interfaces independently. Keep only facts needed to interoperate. Relevant references include [UrhG §§ 69d–69e](https://www.gesetze-im-internet.de/urhg/), [EU Software Directive, articles 5 and 6](https://eur-lex.europa.eu/legal-content/EN/ALL/?uri=celex%3A32009L0024) and [SAS Institute v WPL](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=celex%3A62010CJ0406). These have conditions and do not give blanket permission to redistribute someone else’s work. Verify redistribution rights separately before providing any factory recovery material.

## Backup experiment on a running legacy camera

One owner-authorized v008 camera already running the legacy Hackmera SD loader produced a verified 2,097,152-byte snapshot. A temporary card utility used the installed flash **read** function. It wrote one pass to the card and compared the entire result with a second chip read, then wrote a receipt bound to a random request. The host reread the card, verified the receipt and stored a separate SHA-256 digest privately. The expected legacy loader was present. Every one of the 78 original card files compared equal after cleanup.

The first run produced no file. Instrumentation on the second run showed two independent reasons. The menu’s card byte stayed at 255 while both the mount task and the volume reported drive 2. Open mode 0x202 failed for the new file and 0x602 succeeded. The utility checks the two mount indicators and checks for existing destination files before using the latter mode. The simulator now reproduces the stale menu byte. The successful diagnostic and the later production candidate are distinct builds.

A snapshot may contain private pictures and preferences. Never submit one to an issue tracker. A saved copy from an already modified camera contains that modification. It cannot certify which software was there before the first installation. It also cannot be copied to the SD card as an update. This test does not demonstrate extraction on an original, unmodified camera. The two migration tools rely on an existing legacy installation and are never linked into the independent camera system.

## Passive board check

A second temporary module executed the independent splash renderer and all five new sound generators on the real processor. In-memory pixel and audio fingerprints matched desktop results. No sound was played and no image was sent to the LCD. The module also observed the card controller and current clock without taking over peripherals. See [storage evidence](STORAGE.md). Cleanup verified the entire original card against the pre-test backup. This is a test of computation on the physical processor. Display, speaker and independent cold startup remain separate checks.

## Identifying the sensor

The [SP140A register description in OpenIPC](https://github.com/OpenIPC/openingenic/blob/d65a4a84ee862ec9a9fe66efeb2e8339fe836f30/kernel/sensors/t21/sp140a/sp140a.c) and the [OV9732 reference](https://github.com/EliasKotlyar/Xiaomi-Dafang-Software/blob/master/drivers/sensors/ov9732/ov9732.c) document identity registers. We use only interface facts. The driver requires three consistent pairs, reading the middle pair in reverse order. Cold detection changes no register banks and declines a device when the second address also responds. A running legacy sensor can be on a different bank. A separate bench build for a known working unit allows temporary page selection and verifies restoration. Production cold detection does not use this option. Identifying a sensor is insufficient to identify an entire board.

One working legacy v008 installation was tested using the running-camera bench module. The sensor replied at 7-bit address 0x3C. It started on page 1. The test read 0x140A on page 0 three times and verified page 1 again on return. The captured ID is consistent with the SP140A family. The temporary card files were removed after host verification. This demonstrates the ID and the existing file services on this one unit. It does not validate the OV9732 port or booting an unmodified camera with the independent firmware.

## Clock and display on one v008 unit

A temporary card diagnostic used the independent GP clock reader in read-only mode while the running system held its clock lock. The 48-bit external counter returned 62,774,799, 62,774,800 and 62,774,801 seconds after discarding its 15 fractional bits. The observed 2025-01-01 epoch decoded these to 2026-12-28 at 13:26:39 through 13:26:41. A separate read of the running system’s calendar agreed within one second in all three trials. The test did not adjust time. It verified the original card contents after removal of the helper.

The same unit’s stored display ID was 0x9109 on all three observations. The v008 display path distinguishes 0x9107 from another path, as does the [related v006 research](https://github.com/SODA1127/charmera-st7735-lcd-patch/blob/main/docs/ANALYSIS.md). This value alone cannot identify a controller. The last identity byte can be programmed on related panels. See the [GC9106 data sheet](https://www.phoenixdisplay.com/wp-content/uploads/2019/07/GC9106_DS_V1.0_20170308.pdf#page=116) and [GC9107 data sheet](https://files.waveshare.com/wiki/0.85inch-LCD-Module/GC9107_DataSheet_V1.2.pdf).

The measured v008 interface uses GPIO 19 for display reset, 20 for command/data, 58 for chip select and 59/60 for clock and data. Its other display path uses an 80 by 160 address window starting at column 24. The running UI supplies 160 by 80 pixels for rotation and conversion into high-byte-first RGB565. A warm display test cannot establish safe power-up settings for a different panel.

## Warm display transfer

On the same v008 unit, the first numbered pixel in display order was 160, followed by 320 and 480. The last was 12,641. All 12,800 matched a counterclockwise turn. The test used the running camera’s rotator on a generated coordinate grid as a reference. A temporary helper then rendered our own logo in RAM and transferred it through the independent polling driver to the powered display. The screen buffer fingerprint matched the host renderer, all 25,611 command and data bytes completed, the card returned to its prior state and all 78 files matched. Transfer completion by itself cannot tell whether the viewer saw the frame before another task redrew the screen.

The tested controller at 0xC0090000 reported 0x8001 in its control register, 0x8200 in transmit status, an empty receive queue and 0x103 at offset 0x14. These observations refer to one already configured panel. The program does not apply arbitrary voltages, gamma tables or resets. The driver requires exclusive ownership. A future board profile would need to verify all pin functions and power sequencing separately.

`make display-arm` runs the driver against a model of GPIO and SPI, checks four layout hypotheses with every numbered pixel and verifies that a lost response releases chip select. No device is needed.

## Inputs and sensor control

The candidate GPIO wiring uses active-low 2 (Play), 3 (Down), 4 (Up), and 39 (Shutter). Power and the DC supply signal are bits 0 and 2 at 0xD0000068. The legacy input routine and measured idle levels agree. The four menu and shutter inputs were subsequently confirmed in Photo, as recorded below. Power remains a separate input. The firmware ignores overlapping confirmation inputs, including a held key on USB removal. The shutter must be pressed separately to approve an update.

The battery converter candidate at 0xC00D0000 uses channel 1, high twelve bits of its 16-bit result and status bit 15. Check bit 15 in the ARM encoding, since the instruction uses a rotated immediate. The legacy level boundaries are 2190, 2420 and 2600 counts. These are counts, not a voltage or state-of-charge percentage. The early startup sample had the converter disabled. The new polling driver requires exclusive ownership and a configured channel. Before programming flash it will also need measured power margins. Do not treat three displayed bars as a guarantee.

A temporary utility on one v008 unit used an already running sensor, its installed page selection service and our own GPIO transaction code on pins 17 and 18. The port read the current page, then the ID three times with alternating order. All three returned 0x140A and the service confirmed page 1 again. The LCD write returned successfully with the new 66 by 28 pixel logo. One black screen was reported after a press. The saved observation had DC asserted and stopped before the key test, so it cannot establish what occurred during an unplugged startup. All 78 starting files on the card matched after cleanup. Keep this interactive experiment out of release builds.

In a two-device test, a peripheral acknowledged its address but refused the register number. The old model classified it as absent and accepted the other sensor. A lost first reply could also cause misidentification. The independent port now distinguishes an address refusal from a failure after acknowledgement. Cold identification requires three clean refusals on the unused address across the probe, including a final check after reading both candidates. A single partial response, timing fault or address that reappears blocks selection. These are emulated fault cases. They provide no diagnosis of any particular damaged camera.

Read [OmniVision's SCCB description](https://file.hstatic.net/1000180878/file/omnivision_technologies_seril_camera_control_bus_sccb__specification.pdf#page=10) for two-wire phases. This implementation deliberately requires acknowledgement in addition to three stable IDs. A device without a reliable acknowledgement remains unrecognized. The delay uses a conservative upper bound for the short timer rate. Measure the actual timing at both ends of a transfer before using it for sensor configuration.

Run `make inputs-arm sensor-arm`. The models check all 64 button and DC states, ADC faults, stale samples, 8-bit and 16-bit subaddresses, incorrect wiring, stuck lines, missing replies, multiple sensors and page restoration. The tests exercise GPIO transitions and complete ARM calls without importing a sensor setup table.

## Button checks and startup timing on one v008 unit

The owner saw the independent Hackmera splash and the four control tiles on the real screen. A diagnostic that waited for input **inside the card mount operation** went dark after one press. Its sole receipt showed external power and no keys. The utility ran again at USB startup, so the receipt cannot describe the battery session. A second, battery-only test read the enabled safety timer (0x8005 at 0xD0000028) in four samples. It deliberately returned before any prompt. The earlier blackout is consistent with the safety timer expiring. No reset cause was captured and the exact expiry is unknown. Timing constants from a different Generalplus part are not evidence of this one's timeout.

In the v008 startup flow, the mount notification comes after the card extension returns. Normal periodic service starts after that notification and the startup sound. An extension waiting for keys while holding up the notification creates a circular dependency. Yielding the processor does not start a service that is still waiting for mount completion. The safety timer was never disabled, changed or refreshed by a diagnostic.

We repeated the check in Photo, allowing normal startup to complete. Our GPIO reader and the four legacy button-release events agreed, in order, even after the earlier cutoff. The following measurements are test vectors in `tests/inputs_arm.py`.

| Input | GPIO group 0 | GPIO group 2 | Measured switch | Time from startup |
|---|---|---|---|---|
| Idle | 0x1C | 0xFF | None | 1.68 s |
| Up | 0x0C | 0xFF | 4 low | 5.43 s |
| Down | 0x14 | 0xFF | 3 low | 6.94 s |
| Play | 0x18 | 0xFF | 2 low | 8.44 s |
| Shutter | 0x1C | 0x7F | 39 low | 9.49 s |

The power input was 0x20 on battery and 0x24 on USB. The scanner count changed from 0 to 5. The ADC control changed from 0 to 0x8400 with channel 1 enabled. Legacy samples were around 43,300 before scaling and battery status was 3. This does not qualify battery readings under other charge levels. The first regular Photo frame reported 0x258320 in the two image size registers and 0xF8500000 for all three parked addresses. No image was recorded. The card matched all 78 backed-up files after each test.

### Implications for the Android check

The original one-start backup completed on the owner's card. Its design nevertheless held up startup throughout both passes. The revised combined utility keeps only the short sensor observation and request in the mount operation. It uses the legacy pre-menu notification once, restores the normal route in RAM immediately, then rechecks the card and the exact request. It requires the five-button scanner, the expected startup state and battery operation. The original host receives its menu notification even on errors. No sensor result, chip image or receipt is created during the mount operation. The two standalone programs are development fixtures only.

`make test-migration` rejects early file creation, simulates a slow card with 20.48 seconds of aggregate block latency and checks cable insertion, card removal, sensor-only operation, changed requests, missing services, interrupted copies, second-pass mismatch, and restoration of the normal menu path. The test models scheduling boundaries. It does not model real SD stalls or measure a watchdog expiry.

One physical v008 run of the revised combined utility returned three SP140A readings and two matching flash reads. All 2,097,152 bytes also matched the earlier backup. The Android storage logic used a local desktop drive adapter for this run and restored the exact prior 78-file inventory. Only this one card and this one installed profile were tested.

## Live USB observations

The [test protocol and button recordings](DIAGNOSTICS.md) separate what ran on a physical camera from the replayed tests. The snapshot sequence covers early mount, pre-menu, running menu and a later USB connection. The menu power registers at offsets 8 and 12 reported 0x119 and 0x2900 on battery, then 0x19 and 0x2000 over USB. Clock and power setup must be validated individually in both modes. Raw pin recordings confirm all four releases. The software scanner can now exercise those switches without further operator input.

## Matching a check to a live USB connection

The v008 check module can offer a temporary product name, Hackmera ID, on an existing legacy installation. The Android request contains 36 random bytes. The device saves the 64-byte check in a dedicated memory slot outside the snapshot buffers and on the card. Only the exact USB input request for that record is answered. It cannot provide photos, arbitrary memory, clock changes, restart or installation. Standard storage remains handled by the existing software. The reply stops being available on a new startup without the helper.

One physical trial returned to the menu but produced neither a file nor a new product name. The program and request matched the input byte for byte after reconnect. The cause was not established. A second trial used a diagnostic build which also saved timing records to a preallocated file and omitted the optional backup. The checks reached the menu at tick 133 and registered the service at tick 141. The sensor returned 0x140A three times, restoring page 1. Three samples of the display reply cached during startup were all 0x9109. The host received six USB responses, identical to the card report. The Android decoder running on the laptop matched the request and both reports. All 78 files matched after cleanup and the unmounted card passed its filesystem check. This is one modified camera. The uninstrumented Android helper, a physical phone connection and the original software still require independent verification.

Run `make test-migration` to exercise the virtual USB endpoint, including ordinary disk requests and unavailable services. Run `make test-hybrid` with mtools and dosfstools installed for a second check from reset to the original menu through the original virtual card driver. The latter uses a locally supplied v008 reference with the Hackmera loader added in memory and an emulated sensor.
