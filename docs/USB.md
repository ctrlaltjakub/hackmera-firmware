# USB interoperability

The transport code is independent of the peripheral driver. No endpoint in this implementation can read internal flash, program it, reset the processor or issue arbitrary hardware commands. The card interface addresses the removable medium only. The board port supplies an authorized USB identity, power consumption and connection speed. Test identifiers belong only to the local emulator.

The [isolated minimal startup lab](MINIMAL.md#usb-restart-in-the-startup-lab) has a separate, test-only control interface for restarting its own program. The normal camera interfaces below cannot issue it.

## From the menu to the first USB reply

The [optional legacy replay](../migration/usb_start.py) runs v006, v008 and v012 from their normal entry through a simulated menu and cable insertion. It supplies the existing virtual FAT32 card, a model of three types of controller acknowledgement and interrupt 53. The programs first wait for one bit to clear at offset 0x80, then for a ready indication at offset 0. Six indirect write and read pairs use the busy indication at 0x20. A simulated bus reset also requires a second ready indication at 0x10. Withholding those replies in exploratory runs stopped progress at the corresponding waits. These offsets are relative to the modeled controller at 0xd1100000.

The controller model now retains a byte per indirect index at offset 0x24. Previously the busy flag cleared but the command's zero byte remained in the data register. The replay verifies that all six readbacks agree on both passes. The command and data registers now agree with the physical snapshots at both comparison points. Matching these final values does not validate the intermediate settings or authorize a physical initialization sequence.

A first identification request caused another USB setup sequence. The provisional reply was unusable in the model. The replay discards it and checks only the second pass. On that pass, all three reference programs produced the same 18-byte device and 32-byte configuration descriptors as [one connected SP140A in drive mode](../diagnostics/observed/usb-9109.json). The comparison excludes strings, serial numbers and card data. Neither the USB identity nor these two descriptors can choose between the three profiles.

The real connection reported 480 Mbit/s, control packets up to 64 bytes and two bulk endpoints with 512-byte packets. This is the negotiated link rate. The replay stops at the two identification replies. It does not establish a working physical connection under independent software.

### Observed USB states

A temporary card module sampled [one SP140A on two connections](../diagnostics/observed/usb-attach-9109.json) while the existing firmware controlled USB. The second connection included a single snapshot just before entering the drive service, after earlier initialization. The first twenty active samples came from ten separate requests for each group per connection. The following 24 accompanied direct reads of a 64 KiB module file, checked against the host copy. Eight registers were sampled sequentially per group. The observations cannot resolve fast transitions or establish the order of changes within a group.

| Phase | USB +0x00 | USB +0x10 | USB +0x400 | USB +0x404 |
| --- | --- | --- | --- | --- |
| Before the drive service, once | 0x48000000 | 0x08000000 | 0 | 0x70005 |
| Drive, 20 samples | 0x08000000 | 0x48000000 | 0x81e02 | 0x70085 |
| During read tests, 23 samples | 0x08000000 | 0x48000000 | 0x81e02 | 0x70085 |
| During read tests, one sample | 0x08000000 | 0x48000000 | 0x81e42 | 0x70005 |

Bit 29 had cleared in both words. Bit 30 was set on a different word in each phase. Our previous model left both bits set on both words after a bus reset. The replay now tests a possible explanation. A request clears on acknowledgement and only the most recently completed port retains the ready indication. All three original programs reach both observed pairs and still return the measured descriptors under this assumption. Other timing models may fit. The offset 0x80 status word, clocks, tuning and pending events are not reconstructed by this comparison. The system register at offset 0x64 changed from 0x15d to 0x14d later in the session, so it is unsuitable as an exact startup invariant.

The [independent test](MINIMAL.md#controller-setup-and-re-entry) refuses all four observed controller states before issuing any USB write. All belong to an existing owner, including the snapshot with no pending events.

## Default control endpoint

`port/gp/ep0.c` handles SETUP, data, and status events on a virtual Generalplus controller. This endpoint carries device identification, camera information, clock changes, software staging, bulk class control and webcam negotiation. The board worker must serialize requests and discard obsolete events when a new setup arrives. Each input packet is at most 64 bytes. The worker dispatches a host write only when its advertised payload is complete, with an absolute limit of 512 bytes. A new setup, a bus reset, malformed packet or one second without progress abandons an incomplete transfer. An address change becomes visible after the status acknowledgement.

The register model tests two setup words, little-endian data, byte masks, packet counts, status direction, timeout across timer wrap, repeated resets and unrelated interrupt masks. It assumes SETUP clears a previous control stall and drops stale endpoint state. These assumptions, the electrical interface, clock setup, IRQ dispatch, speed detection and address latching require physical qualification. Do not initialize this port alongside a running legacy controller. The live measurements in [Diagnostics](DIAGNOSTICS.md) used the legacy transport.

Run `make runtime-arm wire-arm` to exercise the handler. Both targets use the full camera event loop with disposable storage. The first stops a 512-byte block at each packet boundary and checks that no partial block reaches the receiver. The second runs a signed test package through the endpoint and stages it in simulated banks only after replaying [switch readings](../diagnostics/observed/buttons-9109.json) for Down and Shutter. A key held during disconnect cannot authorize the operation. The test validates a trial selection, reads back every byte, supplies simulated startup results and confirms the new bank. The test payload never executes. The hardware startup checks are still required.

## Connected with a card

The camera must finish local work and close all handles. The event loop hands the card exclusively to USB and keeps it there even on a logical eject. Only physical removal or a deliberate, completed device disconnect returns storage to the camera. A reset during a partially committed write leaves the volume protected. Successful writes include the card flush before the status reply. A phone or computer can still retain its own cached data.

One removable direct-access LUN uses [Bulk-Only Transport](https://www.usb.org/sites/default/files/usbmassbulk_10.pdf), 64 or 512 byte packets and a 512 byte sector. The controller schedules packets, retains unacknowledged packets, implements data toggles and applies pending stalls only after sending the queued packet. The main thread handles data processing. Do not call FatFs or poll the SD controller inside an interrupt. Command references include the [SCSI interface manual](https://www.seagate.com/content/dam/seagate/migrated-assets/staticfiles/support/docs/manual/Interface%20manuals/100293068m.pdf) and the [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification).

## Connected without a card

The [UVC 1.1](https://www.usb.org/document-library/video-class-v11-document-set) camera accepts MJPEG frames from the imaging pipeline. The high-speed profile requests 1280 × 720 at 30 frames per second. The full-speed profile requests 320 × 240 at 10 frames per second. Maximum frame lengths fit the available service intervals. The producer must pace frames, bound JPEG output and never recycle an in-flight buffer. No audio endpoint is exposed.

## Camera information

A device-to-host control request (type 0xC0, request 0x48, value 1, index 0, length 64) returns HMU1. Android checks for an exact Hackmera card descriptor and asks for USB access when necessary. It never claims the mounted storage interface. Integers are unsigned and little endian. Unused fields are zero.

| Offset | Meaning |
| --- | --- |
| 0 | Four ASCII bytes HMU1 |
| 4, 6 | 16-bit board profile and sensor reading, zero for unknown |
| 8–10 | Version, one byte each for major, minor and patch |
| 11 | Bits 0 to 6 indicate charging, external power, confirmed boot, sensor ready, webcam, logical eject and protected media |
| 12, 16, 20, 24 | 32-bit build, uptime in seconds, connection sequence and number of SD sectors |
| 28 | Battery bars 0–3, 255 for unknown |
| 29 | Clock capability, zero if unavailable, otherwise first supported year minus 1999 |
| 30–36 | 16-bit year, then month, day, hour, minute and second, all zero for an unset clock |
| 40, 44, 48 | 32-bit saved state generation, applied configuration fingerprint and current filter or simulation ID |
| 52 | 32-bit receipt of the last verified clock adjustment on this connection |
| 60 | CRC-32 of the preceding 60 bytes |

The checksum detects transmission errors. A matching record cannot authorize an installation or authenticate hardware.

## Evidence

Run `make usb usb-disk test-card test-cards`. Host tests exercise all 13 transport relationships, invalid wrappers, 256 operation codes, recovery after reset, read-only media, failure to flush, UVC negotiation and packet loss. A separate JPEG decoder checks the reassembled video frames. The ARM storage replay exercises actual command/data/status exchanges against a disposable copy-on-write image. These tests cover software. They do not measure USB throughput, validate a peripheral driver or demonstrate a running webcam on an independently booted camera.

## Setting the local clock

One explicit tap sends a control transfer of type 0x40 with request 0x54, value 1, index 0 and length 32. The HMT1 message contains the current connection sequence (4), freshly read uptime (8), old receipt (12), new nonzero request ID (16), local year through second (20–26), zero (27), and CRC-32 (28). This command cannot access storage. It is rejected during a disk transaction, after three seconds, following a different adjustment, on a new sequence or when the board has no verified writable clock. The board supplies a fresh nonzero sequence on each connection. The app always checks the new receipt and the actual time with a separate read. No request is retried automatically.

The candidate GPCV clock port models a 48-bit always-on counter with 15 fractional bits. The observed legacy v008 day reference corresponds to January 1, 2025. Other profiles must establish their own date basis before adjustments are enabled. The calendar code handles all 36,525 dates in 2000–2099. A board can set a later minimum year. The register bridge reads two consistent samples and bounds polling even on a failed oscillator. The port is tested against modeled registers. This is separate from verifying hardware. No calendar data is embedded in an installer.

Run `make clock clock-arm`. For the app-to-firmware test, point HACKMERA_CLOCK_TOOL at the absolute path of build/clock before running the Android unit tests. That harness exchanges actual USB message bytes over a local pipe and exercises missing replies and date rollover without a physical clock change.

The v008 clock read path has since been tested on one physical camera. See [measurements](RESEARCH.md). Clock adjustment remains a model test. The complete ARM test uses a virtual clock and a copy-on-write card. It boots, opens a photo, presents the USB drive, accepts and verifies one clock command, rejects a replay and detaches. Run `make runtime-arm` to prepare this test. For a live exchange with the Android unit tests, set HACKMERA_CLOCK_TOOL to an executable which runs `python3 tests/volume_arm.py --bridge` from the firmware directory using a Python installation with Unicorn. The Android test passes the --bridge argument. No camera or phone needs to be attached.
