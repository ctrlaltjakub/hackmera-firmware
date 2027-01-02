# What can be saved before the first installation?

The Android app must answer two different questions. Is this an unmodified v008 program? Does the connected camera have the measured SP140A and display 0x9109? Neither answer establishes the other.

## Checks on the owner camera

Before the first change, the [original unit](https://github.com/ctrlaltjakub/hackmera/blob/dda9743b89512838a455f008de399673fe8d2c67/evidence/device.md) exposed its card as one USB disk. With the card removed, powering on before connecting produced a webcam. The [manufacturer’s guide](https://www.kodak.retopro.co/pages/kodak-charmera-keychain-digital-camera-quick-start-guide) documents card and media access. No personal factory image was collected before that camera was modified.

The later [cable-first test](WEBCAM.md#physical-observation) began with the camera off and no card. Linux saw only a webcam during the 26-second observation. The camera already ran the experimental v008 build. Cable-first startup on an untouched physical unit remains unconfirmed.

On the same unit with an existing card loader we ran a temporary helper. The camera made two matching reads of the 2,097,152-byte internal chip. Its program area exactly matched the previously installed experimental build. The match establishes that this reads the **current** program. It cannot retrieve bytes replaced on an earlier installation. The export can include personal settings and internal photos. Keep it private.

## Reproducible checks

Set LEGACY8 to the hash-checked v008 reference described in [the Android kit notes](../hybrid/README.md). Run `make test-stock` in the firmware repository with the same dependencies as `make test-hybrid`. These checks use simulated hardware and never open a physical device.

1. [Stock startup](../migration/stock_backup.py) runs the original program from reset with a synthetic FAT32 volume containing the normal helper and requests. The guest examines the card for a firmware update. It opens no HACK.BIN, exports no receipt or backup and creates only its normal directories. It responds to standard USB descriptor requests and reports one logical unit via GET_MAX_LUN. This test covers the normal USB disk path. It does not assert that every other interface is impossible.
2. [Update order](../migration/update_evidence.py) runs v008’s updater twice with synthetic internal storage, first to apply the Android kit program and then to restore the original. The first intercepted chip operation is an erase of block zero. All 5,776 page reads in each run address pages already programmed. No backup file is written. Both runs clear the settings bank and retain the simulated media area. A post-install helper cannot make a pre-install copy. This check begins at the updater entry, with file and chip services simulated. It does not test physical reliability during a write.
3. For an existing supported Hackmera loader, compare with `make test-hybrid`. The loader starts the helper, which records an identity receipt. That is a different capability from the stock disk interface.
4. [Battery startup](../migration/battery_evidence.py) exercises the original sampler with four synthetic inputs. They all show three bars through the first 63 eligible calls. At call 64 they first separate into four levels. These are sample counts, not seconds. A full indicator at mount time cannot prove a full charge. The user must confirm a full charge before preparing a restore.

The [documented community USB bridge](https://github.com/Demon0H/charmera-more-pixel-filters/blob/7c36d2eee9e00f1f924763aabcf73e73724ac8d2/firmware/bridge/README.md) also requires a prior change. An original full image read externally before modification is useful if available. A matching program region from that image can be used after validation, but a full chip file must never be given to the card updater.

## How much does installing the loader rewrite?

The loader starts the card extension (`HACK.BIN`). Its 172 bytes fit in a single 256-byte page. **The stock v008 updater still erases 24 sectors of 64 KiB each**, beginning with sector zero. Even the normal installation, which leaves every byte of sector zero unchanged in the final image, first erases that sector.

| Compared with the v008 original | Different bytes | Sectors containing differences, by start address |
| --- | ---: | --- |
| Loader region alone | 127 | `0x20000` |
| Normal installation | 139 | `0x10000`, `0x20000` |
| Delayed startup installation | 143 | `0x00000`, `0x10000`, `0x20000` |

The normal installation also changes eight bytes of the version stamp and four bytes for the clock. Delayed startup changes four more bytes for the startup sound. The loader row measures one region within each complete image. We did not attempt a partial update.

The Android installer keeps normal timing by default. The alternative lets the extension play the original chime after it reads the card. A card without a working extension gives no startup sound in that configuration. Neither choice replaces the artwork or audio assets. An update of the card module leaves this internal choice unchanged.

The [installation test](../migration/install_cycle.py) observes the v008 play request before or after module startup. Run `make test-install-cycle` with the Android JVM fixtures to check both programs with mute selected and again without a card module. To rehearse the complete delayed-sound transfer, add `--delayed-startup` to the Android repository’s `tools/provider-cycle.py` command on a fresh disposable emulator. The guest checks the exact file and settings, including the backup used for restore verification. It cannot test the actual speaker.

To repeat the [comparison](../migration/loader_scope.py), export `LEGACY8` with the local v008 reference path. Export `LEGACY6` and `LEGACY12` to include the other two originals. Use the [hybrid build tools](../hybrid/README.md#reproduce-the-checks) from the repository root.

```sh
make hybrid-kit
python3 -B migration/loader_scope.py
```

The test checks both Android kit image fingerprints in memory. In both installations and a restore from the normal installation, the emulated updater wrote and verified all 5,776 pages of the 1,478,656-byte program. The last erase cleared the settings sector at `0x170000`. Simulated media from `0x180000` onward survived. These tests use virtual flash and file services. They cannot establish that the camera can recover from a power loss.

All three [reference files](../migration/startup.py) share the first 512 bytes. In the first 1,478,656 bytes, v006 differs from v008 in 920,126 places and v012 in 762,455. At the v008 loader location alone, the differences are 136 and 10 bytes respectively. Only the v008 updater ran. The [kit](../hybrid/kit.py) uses v008 function addresses, and its [sensor and panel check](../hybrid/firmware/board.c) runs only after the loader starts the card extension. It cannot protect the first installation. These results establish no common safe update for the three builds.

## What a restore would test

Restoring the [pinned v008 reference](https://github.com/the-dumping-grounds/charmera-firmware-v008_test/blob/57f517e959d6147ec636202bce99e03175fa8ef9/README.md) would reproduce that public build’s program and resources, including stock startup and USB behavior. It would reset settings and remove the card loader. It would not prove the original build on this unit or provide its original settings. The mirror is community-maintained. No Kodak files are shipped here.

A photograph, a marked box, an ordinary USB ID, an old report on a removable card and a verified program file cannot establish compatibility. The stock program can reach the menu with either of two simulated panel codes. The experimental Android first-install option warns owners that the hardware is still unknown. Choosing to proceed cannot bring the hardware check forward or provide a pre-install backup.

## How the phone reserves room for a diagnostic backup

On an already working Hackmera installation, Android allocates a 64-byte sensor result and, when requested, a 2 MiB backup and a 64-byte receipt. Before the camera restarts, the phone checks each file against the unique request for that attempt. The [helper](../migration/snapshot.c) reads the entire reservation again, including its length. It opens only matching files in place. Two full flash reads must agree with the saved backup before the helper can replace the temporary receipt. Never share a result file or an interrupted chip image.

This matters because the emulated v008 file service allocates new clusters in only the first of the card’s two file maps. The earlier helper left 66 differences. The [Android provider test](../migration/provider_check.py) checks that the new procedure leaves both maps and every unrelated file untouched. It allows only the intended result bytes and their directory timestamps to change. Simulating a controller that never completes read-stop can also leave the earlier receipt unallocated. This is a fault-injection test. It does not show that the physical controller has this fault.

Build `make hybrid-kit build/checks-8.module build/reserved-8.module` first. The first helper is an offline comparison with earlier behavior. Only the reserved version is in the new Android app. Run `make test-migration` to exercise damaged and partial reservations and failed reads. The complete storage rehearsal uses the Android repository’s `tools/provider-cycle.py` and a disposable emulator.

## Card records after a normal startup

Run `python3 -B migration/log_state.py` with LEGACY8 and a built hybrid kit. To compare 0.3.7-dev, append `--baseline /path/to/older/module`. The two file allocation tables (FATs) tell a reader which parts of the card hold each file. When v008 truncates an existing file, it can leave the second table stale. On a fragmented virtual card, startup and two settings changes left six differing entries on 0.3.7-dev. Version 0.3.8-dev reused the existing files and left both tables identical. The test also covers a delayed mount with the host reserving 512 bytes for `HACKLOG.TXT` and 28 bytes each for `HMST0.DAT` and `HMST1.DAT`.

The camera marks a report incomplete with a leading `!`, closes and flushes it, then reopens it and compares every byte before publishing the first letter. The simulator observed two separate sector writes. A short write after the version line left the report marked incomplete even when the previous success text survived. A failed settings save preserved the other valid generation. The [module tests](../hybrid/tests/camera.py) cover failed reads, damaged data and the full 704-byte diagnostic buffer.

A missing file still requires allocation. In the earlier simulation, creating a missing log left one different FAT entry. Replacing an oversized log or writing the exact unpadded refusal on a card with a longer report left two. The 0.3.14-dev test expects [both tables to match](STORAGE.md#hybrid-v008-allocation-table-experiment) after creating or replacing a log with a valid configuration. An invalid configuration still leaves the two differences in the refusal test. The module does not repair existing differences. These tests cannot prove write ordering inside a physical card or rule out an entire old report surviving power loss. Android still requires a new live match to the expected software, settings, hardware and startup before retiring the saved card module.

## Follow an installation through the real v008 updater

Use `make test-install-cycle` with `LEGACY8` and the private `HYBRID_TEST_OUTPUT` files from the Android tests. This uses the same [dependencies](../hybrid/README.md) as the other card tests. It needs no physical camera or USB connection. Keep those inputs outside both repositories.

[The cycle test](../migration/install_cycle.py) lets the stock program find the Android update on a synthetic FAT32 card. The normal mount task chooses the file and invokes the original updater. The model implements the card controller and the flash chip's erase, program and read commands. It checks every rewritten page against the intended image, then starts the resulting program with the installer still present. The card log and USB status must describe the same startup. Both internal and card media contain synthetic test data.

The restore test rejects a different display, a missing final sector and a changed last byte before any program erase. A valid v008 reference goes through all 24 erases, 5,776 page writes and 5,776 verification reads. The restored guest returns to the menu without repeating the update. The Android emulator can also supply the exact test files from its own system document provider.

An optional `OWNER_DIAGNOSTIC_IMAGE` input rehearses a previously measured diagnostic program. Only the exact program hash is accepted. Its first 172 loader bytes match the default image, but 25,380 other bytes differ. This is a local simulator input only. Android continues to exclude the experimental program from regular restore.

For the longer rehearsal, set both `OWNER_DIAGNOSTIC_IMAGE` and `OWNER_INSTALL_CYCLE=1` before running `make test-install-cycle`. The test reads the program prefix only. It simulates returning to v008, restarting with the restore file present and installing from a separate virtual card using Android’s verified files. A second restart must report the expected board, card settings and module version without repeating the update. Each startup begins at the program handoff with synthetic preferences and media. These results do not establish that a real diagnostic unit can be recovered or that a card with previous restore records can be reused for a first installation.

For the [single-card rehearsal](../migration/owner_same_card.py), run `python3 -B migration/owner_same_card.py` with the same private inputs and the 0.3.15-dev kit. The two trials reuse the same volume identity and post-restore card sectors. One keeps the current module, linked settings and photo records. The other archives and replaces only the verified software files. Both trials check media and unrelated files against an independent archive. The live USB report must show settings generation 2 when preserved and generation 0 when replaced.

On 30 December 2026 a supervised Fairphone 6 test returned one previously modified SP140A camera with display ID 0x9109 to Kodak v008. The private Android test build used the 0.3.13-dev kit and required two matching chip reads before restoring. Upgrade reached 100%. The owner confirmed live images in Photo and Video after restart. These observations apply to that unit. The ordinary USB drive cannot identify the running Kodak program or establish the original factory version.

On the same day the Fairphone reinstalled Hackmera 0.3.13-dev on that restored camera. The private test build required its own record of the successful restore for this card. The owner saw Upgrade reach 100% and a live Photo preview. Android verified the running version, the SP140A sensor, display ID 0x9109 and a fresh startup record before removing the installer. Existing settings loaded. An independent comparison with the backup verified every media file and found only the expected change to the startup log. This was a reinstall with an existing card. First installation on an untouched factory camera remains untested.

In the earlier 0.3.8-dev rehearsal, the restored Kodak boot rewrote a free-space hint with identical bytes. Keeping the existing log left both allocation tables identical. The older layout with no reservation left one different entry for a newly allocated log. The script checks that any differences refer only to the log clusters. A separate local replay with the owner's three saved simulations and synthetic media started directly in Photo with the expected board IDs and settings. The Android app still refuses the experimental program for ordinary restore. These are firmware and file integrity tests. They do not authorize a transfer to a physical device.

The [completion test](../migration/update_finish.py) continues in the same simulated processor after verification. Run `python3 -B migration/update_finish.py` with the cycle test inputs. On battery and with a simulated USB cable, the last progress call formatted 100%. The software kept polling the button even during a simulated two-second press. The card still had a multi-block read selected. Separate fresh starts reached the menu. The model cannot show what the physical display presented or whether an external power controller would restart the camera. There is no verified automatic restart at this point.

For a first installation through Android, the phone now allocates space for a 512-byte startup report and two 28-byte saves. It verifies the three temporary markers again after publishing the installer. A missing or changed marker prevents the app from advising a first startup. The [provider test](../migration/provider_check.py) checks the original per-installation values, the USB status and the complete padded report. It also checks the persistent card ID after the app has finished the installation. The installation test compares both complete allocation tables against the pre-start card image. These checks cover the default first boot. Capturing new media still requires space on the card.

The Android provider’s optional [card update rehearsal](../migration/provider_update.py) starts a verified 0.3.14-dev module on a synthetic card. Android backs it up and copies 0.3.15-dev. A separate boot verifies the exact staged file and existing settings. Both starts check the guest’s USB status and prohibit program erases or writes.

These tests start after the processor has copied the program into memory. They cannot establish real USB write durability, battery life, chip endurance, power-loss recovery or the success of the next physical cold start.
