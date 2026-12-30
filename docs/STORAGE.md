# microSD compatibility

The [manufacturer's guide](https://www.kodak.retopro.co/pages/kodak-charmera-keychain-digital-camera-quick-start-guide) gives a recording range of **1 GB to 128 GB**. This is the compatibility target. Physical qualification of the independent firmware is pending. A legacy module on a 32 GB FAT32 card is separate evidence.

| Card family | Capacity in target | New format on explicit request |
| --- | --- | --- |
| Standard capacity (SDSC) | 1–2 GB | FAT16 |
| High capacity (SDHC) | 4–32 GB | FAT32 |
| Extended capacity (SDXC) | 64–128 GB | exFAT |

New formats follow the [SD Association capacity classes](https://www.sdcard.org/developers/sd-standard-overview/capacity-sd-sdhc-sdxc-sduc/) with 512-byte logical sectors and an MBR partition. On an existing card the firmware reads the actual filesystem independently of card size. A 128 GB card already using FAT32 can keep it. Mounting, inserting the card and connecting USB never invoke formatting. Formatting erases data and requires explicit confirmation.

## Native bus

The protocol in `storage/sd.c` uses the [SD Association simplified physical specification](https://www.sdcard.org/downloads/pls/). It covers standard and high capacity addressing, limited 3.3 V operation, one or four data lines, slow starts, clock selection and write protection. Transactions currently use single-block commands. Failed writes are never automatically repeated.

The experimental polling port uses the SDC register banks at 0xC0250000 and 0xC0260000. These addresses, block length, divisor, status, FIFO and command fields were identified from interface observations for v008. The [GP15B interface definitions](https://github.com/ablueway/fullmac/blob/4cfda527d31e9ea87e37db4984f878f6e224d48b/os/MicroC/GP15B_Platform_release_sdio_spi/driver_l1/sdc/inc/drv_l1_sdc.h) for a related chip corroborate the field meanings. The older base addresses differ. The physical clock source, response alignment, FIFO timing, sustained throughput, board pin selection and card-detect wiring need testing. Neither controller should ever be initialized while another system has the card mounted.

The sector reader waits for both data end and an empty controller buffer. In a virtual v008 card test, withholding the latter prevented an original DMA read from completing normally. In Hackmera’s polling driver a simulated late error previously slipped through when the next command cleared the status register. The ARM test now checks a delayed empty flag, a data error signaled together with that flag and a permanently stuck flag. The last two must fail before another read. Actual timing on the polling interface still needs hardware confirmation.

Run `make sd slot-arm` to test the protocol with a virtual card and the ARM port against a register model. This verifies consistency with the documented protocol and the model. The real controller can behave differently.

## One real card

The owner’s 32 GB FAT32 card was observed with the legacy system still managing the slot. A temporary module read only the active configuration and cached card properties. Host USB capacity and the new native decoder both reported **61,071,360 sectors**, or **31,268,536,320 bytes**. The first controller was active. Its control register was 0x02000B01, consistent with a 512-byte block size, four data lines, direct memory access enabled and divider 1. The source clock was 144 MHz. This does not measure throughput. A [later physical startup trial](STARTUP.md#physical-recovery-file-read) read a signed file on this card independently at the lowest requested rate, with polling and one data line. The [subsequent battery trial](MINIMAL.md#physical-card-startup) used independent polling and the four-line setup for three complete mounts and verified writes in one preallocated file. Formatting and other capacities remain untested on physical media.

## Conflicting file maps

One 32 GB card in a legacy camera had two otherwise readable FAT32 tables which disagreed on 588 cluster entries. The primary table accounted for every file and matched the independent backups. Following the secondary table in a read-only check left 26 incomplete chains. This observation does not establish when the copies diverged. The test did not repair the card.

A [separate simulation](STARTUP.md#following-a-shutter-press-to-a-file-on-a-card) replicated a cause of this kind of disagreement. On a freshly formatted volume, all three reference versions wrote four allocations to the primary table only. On a second volume that started with matching tables and an existing picture, the two allocations belonging to a new picture were also written to the primary table only. The guest reached its shutdown loop with the secondary unchanged in all six runs. These are modeled observations. The tests use two-cluster files, one volume layout and idealized transfer completions. A card already containing photographs can therefore need attention even after normal use.

Hackmera checks mirrored FAT16 and FAT32 maps while counting free clusters. It compares only entries that describe storage, tolerating reserved high bits, equivalent end markers and irrelevant padding. If the maps disagree, the card stays read-only for the camera and for USB. Files reachable from the first map can be backed up. A warning appears after the logo. The camera never tries to combine maps, copy one over the other or format such a card. Use a separate verified backup before attempting any repairs.

A [FAT32 volume can specify a single active map](https://www.scs.stanford.edu/~zyedidia/docs/_other/fat.pdf#page=11). In this case only the selected table is counted and updated. Invalid indices fail before writes. An unclean shutdown indication is retained. A [hardware error recorded in the table](https://www.scs.stanford.edu/~zyedidia/docs/_other/fat.pdf#page=19) also protects the volume. This check is not a full filesystem checker. Matching maps may both contain bad links. Mount time on physical cards still needs measurement.

## Sharing the card

Only the camera or the USB host can own the volume at one time. Closing and flushing files precedes handover. On return the camera reads a fresh directory, capacity and free-space count. A stale handle cannot be reused. Interrupted host writes inhibit further local writes in that session. There is no automatic repair or formatting after a mount error.

Follow [Microsoft's exFAT specification](https://learn.microsoft.com/en-us/windows/win32/fileio/exfat-specification) sections 3.4 and 8.1. Check the main boot checksum, physical bounds and allocation before writing. Set VolumeDirty before local writes. Clear it after a successful filesystem sync only when this session set it. Preserve an existing warning. A card reporting media failure remains read-only. Back up files first if a phone asks to format a card. Some Android devices and storage providers cannot open all cards that a computer or the camera can use.

The firmware scans conventional PICTnnnn.JPG and MOVInnnn.AVI names case-insensitively. Long names, alternate extensions and unrelated files stay out of the media deletion list. The four-digit number range is a separate catalogue limit of 10,000 shared numbers. Individual clips stop below 2 GiB for compatibility with the camera playback format.

## Reproduce

Run `make storage test-card test-cards` on Linux. Use a host Clang with ASan and UBSan, ARM GCC with binutils, Python with Unicorn, Pillow, exfatprogs 1.4.5, dosfstools, util-linux, mtools and FFmpeg. Set `PYTHON` to the interpreter with Unicorn. The tests use sparse regular files inside `build/`, never a connected device. The host filesystem must support sparse files, SEEK_DATA and SEEK_HOLE.

* The storage tests interrupt writes, remove a card, reject out-of-range sectors, test read-only operation and check a damaged boot checksum.
* The 19 disk images cover 1, 2, 4, 8, 16, 32, 64 and 128 GB, exact binary boundaries, FAT16, FAT32, exFAT and layouts with no partition table, MBR, a hybrid boot sector and GPT. Tests save stills, RAW pairs, audio/video containers, settings and recovery records, reconnect and check independent desktop filesystems.
* Selected images are mounted again using the ARM build with a simulated block device. Only memory copies of sectors are modified during this pass.
* Physical qualification must include standard and high capacity addressing, removal during recording, throughput, timing, power loss and a real Android host. Disk images alone cannot test the card slot, controller, voltage or wiring.

## Settings and USB confirmation

A camera running the independent system reads legacy HACKMERA.DAT when no native slots exist. Migrating saves the current settings and simulation artwork separately without modifying that original. The first handoff seeds HMSET0.CFG. Subsequent phone changes alternate between HMSET0.CFG and HMSET1.CFG using the low bit of the 8-bit revision. Only adjacent valid revisions are accepted together. The check covers all content after the header. Each slot contains an ordinary HMF1 or HMF2 record, with a neutral hardware hint and support for the clock and startup sound options. The camera falls back to the remaining valid revision after a truncated or damaged copy. Both forms of the on-camera saved state are supported.

HMUSB0.ID and HMUSB1.ID carry the most recent USB handoff information in [HMU1 format](USB.md). They identify the configuration last applied by the camera. A physical disconnect closes host access before settings are reloaded. Keep the two records distinct from live information. They remain on the card after it is moved.

For an end-to-end settings test run `make share`, then run NativeSettingsTest in the Android project with HACKMERA_TEST_FIRMWARE set to this build folder and HACKMERA_TEST_RESULT set to a disposable CFG file outside either repository. Finally run `make test-phone` with that result path. The ARM image checks the Android output, including simulation order and pixel icon fidelity.

## Hybrid v008 allocation table experiment

On 30 December 2026 a restored v008 camera saved one 132,060-byte JPEG
after a phone had returned a JPEG, RAW and video to its 32 GB card.
The five clusters allocated to the new JPEG were the only differences
between the two maps. Both copies agreed on every returned file. The
owner reported a playback error before taking the new photo. The movie
played on retry. The later allocation difference cannot explain that
earlier error.

The simulator replayed the saved volume layout through the original
program. It selected the new photo, the preceding photo and the returned
movie, then drove the decoder and returned to the thumbnail. Playback
requested reads of up to 153 sectors, beyond the old test limit of 128.
The model now allows up to 256 sectors on multiblock reads. This change
affects the simulator alone.

Run `make test-hybrid-mirror` with `LEGACY8` set to the local v008 reference.
The 0.3.14-dev card module keeps the mirror introduced in 0.3.10-dev.
The comparison build, `build/hybrid/single-map.lab`, retains the original table
writes. Use that comparison file in the simulator only. The internal loader
and earlier fixtures are unchanged.

In a modeled 32 GB FAT32 session, the single-map comparison build had three
differing allocation entries after opening Remote and 66 after one RAW + JPEG
capture. The original v008 code records the volume's table count at 0xe8760.
With the byte at 0x1a7bf0 clear it reduces the count to one at 0xe87b0.
The loop at 0xe91d0 then skips the second copy. Turning on this global flag
would affect other drives and could overwrite evidence of previous damage.

A write accepted by the v008 filesystem can still be buffered. The routine
at 0xe040c clears the dirty flag before the call at 0xe0454, then ignores
its result. In an earlier model that copied sectors at the filesystem level,
three simulated primary failures left three new entries in the second table
only. That approach was abandoned.

The current experiment waits for an actual 64-sector cache flush. It checks
the board, recovery path, configuration, cached function bytes, SD slot,
mounted volume and geometry before attempting any additional writes. Five
calls in RAM cover ordinary flushes and eviction. Only drive C on a dual,
mirrored FAT32 volume is eligible. Only the intersection with the
primary FAT is passed to the native write on a validated cache page.
Other layouts keep v008's normal behavior.

The [physical measurement](../diagnostics/observed/card-startup-9109.json)
recorded 14,906 sectors in two maps. The [observed layout
fixture](../tests/bundle_volume.py) starts its partition at 8,192 and
reserves another 1,478 sectors before the two 7,453-sector tables. The
first 64-sector cache page for FAT1 starts at 9,664. Only its final 58
sectors belong to FAT1. The last starts at 17,088. Only its first 35
sectors belong to FAT1. The other 29 can contain an old copy of the
beginning of FAT2. Even a failed mirror must not re-submit that old
prefix. Bounds clipping still works if memory allocation fails or a cache
entry is being retired. The measured-layout model moves an existing log to the final
legal cluster and exercises the guest’s own truncation. An assertion
checks that the conflicting cached prefix was really present.

For an eligible page the module saves its old bytes, lets v008 write the
primary page, and looks for changed sectors. For each changed sector it
checks that the new primary reads back and the old secondary still agrees
with the saved primary. It then writes the verified 512 bytes to the
secondary and reads them back. A rejected operation, an old conflict, a
missed page or an uncertain result suspends all further mirror writes until
restart. Normal v008 operations continue. No attempt is made to repair old
differences or to retry a failed mirror. A failed operation can therefore
still leave an inconsistent volume. The independent firmware's read-only
safeguards do not apply to the hybrid. Readback buffers start with the
inverse of every expected word to detect incomplete comparisons. For a
page read the module puts a marker in the final byte. If the driver leaves
that marker in place the module suspends mirroring, including the unusual
case of a valid page that ends with the same byte.

The [handover test](../migration/usb_ownership.py) models a host file
committed after USB storage takes over. A brief interruption leaves storage
active. A longer interruption reaches shutdown without any more local
writes. A fresh boot reads the new allocation and takes a photo using the
same FAT sector. The test verifies both files and both maps. It models the
completed host write in memory and does not emulate USB bulk traffic.
During host ownership the trial also refuses an unexpected local cache
flush on a recognized FAT page. The two sides must never write the same
volume concurrently. An unannounced change to the card outside that
protocol can still invalidate a cached page.

### Checking the result from a phone

In this experiment only, an active Hackmera Link storage connection accepts
a read-only control request with type `0xc0`, request `0x4b`, value 3, index
`0x484d`, length 64. Values 1 and 2 still return HLK1 and HPR2. The reply
contains 16 little-endian 32-bit words. Its values cover this boot. The
request itself performs no media or internal chip access.

| Word | Meaning |
| --- | --- |
| 0 | HFM1 signature |
| 1–2 | Boot token and release matching HLK1 words 4 and 2 |
| 3 | State, 0 unavailable, 1 active, 2 in progress, 3 suspended |
| 4–5 | Cache page flushes observed and completed |
| 6–7 | Changed sectors observed and verified, including repeat edits |
| 8 | Skipped pages |
| 9 | Read failures |
| 10–11 | Primary write failures and readback mismatches |
| 12 | Old sectors disagree |
| 13–14 | Secondary write failures and readback mismatches |
| 15 | Same checksum as HLK1 over bytes 0–59 |

Check the signature, checksum and both matching HLK1 fields. For positive
evidence require state 1, equal page counts, equal nonzero sector counts
and zeroes in words 8 through 14. These counters only describe observed
edits before disk handover. Zero edits are inconclusive. The counters cannot
prove that every old entry agrees, detect later host writes or guarantee
that a card keeps its contents after power loss. A full comparison requires
exclusive access to both tables.

### Earlier physical check

After a 0.3.10-dev trial on one modified camera, a read-only comparison
found both complete file allocation tables identical. The file system
checker also reported an unclean shutdown flag and a difference in that
byte between the boot sector and its backup. The check made no repairs.
Matching tables alone cannot establish that every file is intact.

After a [RAW + JPEG capture](REMOTE.md#quick-settings-and-gallery-on-the-fairphone)
on 0.3.11-dev, the Fairphone read the camera’s counters for that startup.
All six changed sectors passed verification with no errors. These counters
cover only the changes the camera observed. The complete tables were not
compared in this check.

### Coverage

The 0.3.14-dev simulator compares both complete tables before host repair and runs
`fsck.fat -n` on clean test images. It checks original v008 startup, refusal
without a valid configuration, single-exposure RAW + JPEG, paired deletion,
an indexed movie, video deletion and reattachment while saving. It verifies
that failed reads, failed writes, writes falsely reporting success, disabled
mirroring and existing conflicts do not cause repeated or blind writes.
An unsupported panel leaves the native calls unchanged. The module reuses
memory across sequential image-processing stages. A pixel comparison covers
both image sizes against the regular ARM build.

The lab reserves 33,824 extra heap bytes for aligned comparisons. Real
memory pressure, timing, power loss, partial transfers, long recordings,
wear, card changes and the full range of FAT layouts need testing. Run
independent backups and a read-only comparison of both complete tables
before considering any separate hardware trial.
