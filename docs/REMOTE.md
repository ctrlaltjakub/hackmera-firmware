# USB remote

## Hybrid v008 card module

**0.3.15-dev is experimental.** Rotated photos were checked on the camera display. Remote rotation was tested with synthetic photos in the camera model. On 0.3.13-dev a Fairphone 6 and one previously modified camera verified the movie pause correction and a switch to file access from the main menu. On 0.3.14-dev, the first reconnection from a Gallery thumbnail also worked in one trial.

[Remote](../hybrid/firmware/bench/remote.c) requires a working v008 loader, valid Hackmera settings and the [SP140A and 0x9109 board check](../hybrid/firmware/board.c). The phone shows the camera’s 160 × 80 screen. The camera keeps control of the card. Remote cannot transfer original files or stream movie audio to the phone.

### Controls in the hybrid build

At **SELECT MODE**, hold **Up** until **REMOTE - CONNECT USB** appears. Release Up and connect the phone while the prompt is visible. It lasts about 20 seconds. Down cancels. An ordinary connection opens storage. The prompt requires 0.3.7-dev or later.

| Screen | Phone controls since 0.3.11-dev |
| --- | --- |
| Main menu | Up and Down move the cursor. Play or Shutter opens Photo, Video or Quick settings. The third item takes the Photo shortcut to settings. |
| Photo | Up and Down select a look. Shutter takes a photo. Play opens Gallery. Hold Up for Quick settings. Back returns to the menu. |
| Quick settings | Up and Down move between rows. Play changes an available setting and saves it to the card. Back returns to Photo. |
| Video | Shutter starts or stops recording. Back returns to the menu when idle. |
| Gallery | Up and Down browse when there is more than one file. Shutter starts a selected movie. Back returns to the menu, even if Gallery is empty. |
| Movie playing or paused | Shutter pauses or resumes. Back stops playback at the thumbnail. Press Back again to leave Gallery. |

**Additional shortcuts in 0.3.13-dev.** With a matching phone build and the `HKS1` marker, hold Play at **SELECT MODE** for Quick settings, or hold Play in Photo to cycle flash modes. Shutter closes Quick settings. Tap Play in idle Video to open Gallery. Without this marker, use the controls in the table on 0.3.11-dev and 0.3.12-dev.

In Quick settings, **Photo format** switches between JPG and RAW + JPG when supported. USB Shot requires a disconnected cable. The phone cannot send Power, Delete or Format. The camera’s own buttons take priority. Wait for saving to finish before sending another command.

**If USB drops during recording, check the camera screen.** Use the camera’s shutter to stop any active recording and wait for saving to finish. To access originals, stop playback, close Remote, unplug and reconnect normally. If the drive does not appear, unplug again, return to **SELECT MODE** and reconnect without holding a button. If necessary, switch the camera off and back on while unplugged before reconnecting.

Versions 0.3.4-dev through 0.3.10-dev offered phone controls for the main menu, Photo and Video only. On the third menu item, only the arrows worked. For 0.3.4-dev through 0.3.6-dev, hold Up before and during connection, then release after three seconds.

### First physical session on 0.3.4-dev

On a previously modified camera and a Fairphone 6, the phone displayed the menu, a changing live picture and recording state. A phone tap produced a 1440 × 1080 JPEG with a matching photo record. Another two taps started and stopped a 4.73-second AVI. Independent decoding checked every index entry, 95 distinct stored pictures across 142 playback frames, and the presence of a 16 kHz mono audio track. RAW was off. The recording test did not assess microphone quality or simultaneous physical input.

The phone lost the USB connection about ten minutes after attachment, after recording had stopped. Reconnecting normally restored storage access. Android confirmed the running version, settings and all earlier media against a verified backup. The cause of the disconnection remains unknown.

### Inactivity in Remote

The v008 key scanner clears a counter on a physical press. Opening Photo and returning to the menu from the phone did not clear it in 0.3.4-dev. In the simulator, the camera then requested power off even while the phone was reading the screen. Starting and stopping a recording each cleared the counter. This explains a reproducible shutdown path. Timing alone cannot establish what ended the first physical session.

In 0.3.5-dev a valid screen request resets the same counter. There is no simulated key press. Entering storage, connecting a cable without opening Remote, or merely leaving the app installed cannot keep the camera awake. The phone stops requesting frames when Remote leaves the foreground. Normal inactivity timing then resumes. The module checks the original scanner instructions and address table before installing the Remote hooks. A changed scanner leaves Remote disabled.

On the same camera the Fairphone verified a 0.3.4-dev to 0.3.5-dev card copy. All 69 backup entries matched the previous backup. In Remote the user pressed the camera’s Down button once. Both screens selected Video. The USB session lasted over 13 minutes and a phone tap returned the selection to Photo. The app also rejected a tap during menu animation. A single longer session does not determine why the previous one ended or guarantee future uptime.

On the first attempt to switch back to storage, the phone reported cable power but no USB device and the camera screen was black. Power brought back the menu immediately without the boot logo. Reconnecting from the visible menu restored storage. The phone verified 0.3.5-dev with the saved settings and completed cleanup. The failed attachment has no confirmed cause.

A separate replay reproduced a missed reconnect with a 0.51-second interruption of cable power. The camera observed 13 of the required 18 consecutive unplugged samples before power returned. Remote had ended, but the disk service never saw a new attachment. The screen slept after about 155 simulated seconds without polling. A longer unplug and a brief Power press restored the menu and then storage. The actual cable timing was not measured. An automatic retry in a separate experiment interrupted video recording. The 0.3.5-dev module kept the original cable handling.

### Menu selection

The v008 menu changes the size of its selected icon even when no one presses a button. In its small phase, three different menu selections can show identical pixels. From 0.3.6-dev the camera includes the selection with the captured screen. Android can keep a tap through the animation and still reject one if a physical button changed the selection. Older modules retain the original pixel check.

The Fairphone verified a 0.3.5-dev to 0.3.6-dev card update and confirmed the new version and settings at startup. The next backup still had 69 entries. Only the module and startup record changed. On two attempts to hold Up and connect from the menu, the camera opened storage. The first log included **Remote available**. The emulator accepted the same two-second pre-hold and three-second post-hold, including on the lab program and with delayed card mounting.

On 0.3.7-dev the owner saw **REMOTE - CONNECT USB** before connecting. The Fairphone detected Remote without a drive. Down selected Video, Up returned to Photo and Play opened the expected mode in both cases. The phone sent these taps while the selected icon was changing size. No new capture was requested during this test.

After closing Remote, unplugging for ten seconds and reconnecting from the menu, the phone supplied power but did not detect a USB device. The menu stayed on screen. A full power cycle while unplugged followed by a normal connection restored storage. The phone confirmed 0.3.7-dev with the saved settings and read 39 JPEGs, two RAW files and two videos. The physical cause of the missed connection is unknown.

The next Fairphone trial with 0.3.7-dev showed the connection indicator and **Open remote** button. On the first attempt to return to storage, the phone saw power but no USB device for 188 seconds. The owner saw the menu or live picture. Unplugging and connecting again restored storage without a camera restart. These observations distinguish a missing USB device from a missing Android folder permission. They do not establish which part of the connection failed.

The 0.3.8-dev card module added a temporary count of connection attempts, power drops and USB resets. The debug app reads it once on a compatible storage connection. The release app never asks for it. The data lasts only until the camera loses power. For recovery, follow the [connection steps above](#controls-in-the-hybrid-build).

On the Fairphone 6, the first reconnection about five seconds after unplugging supplied power. The camera recorded one reset in the first tick of its normal probe, then no USB setup request before the probe ended after 107 ticks. Android saw no device. A second plug succeeded after 25 ticks with two resets. This establishes where the connection stopped. It does not establish a minimum unplug time or explain why the host did not complete setup.

Starting with 0.3.9-dev, the module allows one additional native probe in that specific case after Remote. It waits 25 ticks, checks for stable power, an idle menu, no input changes and no pending command, then tries once. A successful setup, a second reset, button activity or a power drop prevents the retry. The [replay](../migration/remote_recovery.py) covers a ready host, a silent host, lost power, a button press, multiple resets and a normal startup without Remote. It checks for unexpected card writes.

On the first 0.3.9-dev hardware test the Fairphone opened Photo, selected another simulation, returned to the original and went back to the menu. The cable was out for 3.7 seconds. The first plug succeeded. Android detected storage after 1.48 seconds and mounted the volume after 3.04 seconds. The debug measurement showed two resets, 26 ticks in the native probe and no missed probes. This connection succeeded on the first attempt and did not exercise the retry.

### Quick settings and Gallery on the Fairphone

The Fairphone verified the running version and settings after each card update from 0.3.10-dev to 0.3.11-dev and then 0.3.12-dev.

On 0.3.11-dev, gestures sent to the Fairphone app through Android’s debugging tool (ADB) opened Quick settings from the third menu icon and by holding Up in Photo. The app enabled RAW + JPG, took a photo with a film simulation and restored JPG. Storage opened on the first connection from the menu. The phone imported both the JPEG and DNG. The [allocation table check](STORAGE.md#hybrid-v008-allocation-table-experiment) reported six changed sectors, all six verified, with no errors.

On the same build, Gallery displayed `MOVI0047.avi` with all remote controls disabled. The module rejected 47 because it expected a position from 0 to 46 in a list of 47 files. The value comes from the filename. On 0.3.12-dev the phone could browse from `PICT0048` to `MOVI0047` even with gaps in the numbering.

Shutter paused the six-second movie at two seconds, but the phone still showed **Playing**. Pressing Shutter on the camera resumed playback and the movie finished normally. The [pause replay](../migration/remote_gallery_pause.py) showed that v008 can draw the pause icon before it updates the playback state and never draw another frame. In 0.3.13-dev a fresh request can report Paused for that same movie without a redraw. In the simulator a phone tap could resume playback and a later tap could stop it. A press on the camera still invalidated an earlier phone tap.

On 0.3.13-dev the phone showed **Paused** at two seconds on the same six-second movie. Shutter resumed playback. A slower Back press stopped at the thumbnail, then another Back returned to the menu. Holding Play on the menu opened Quick settings, Shutter returned to Photo and tapping Play from idle Video opened Gallery.

### Switch to files

With the camera at **SELECT MODE**, tap **Switch to files** and leave USB connected. The camera must be awake and idle. Closing Remote with × simply closes the controls. It sends no request to switch modes.

On 0.3.13-dev the Android app checks for a current `HMF1` offer, refreshes the same menu selection and sends a single 24-byte request. It uses USB type 0x40, request 0x58, value 1 and index 0. The payload contains the ASCII tag, session, frame, next command number, zero key and hold bytes, menu mode 2 and a CRC-32 of the first 20 bytes. A button packet cannot request the switch. Delivery ends polling even if Android loses the reply. The app waits for a new drive before leaving Remote. Camera still checks the connection and volume separately.

The module keeps the USB task separate from the key queue. It allows the control transfer to finish, releases Remote, waits for a gap and checks again for physical input, power loss, camera activity and a changed menu. Only then can it start one normal Kodak storage probe. No automatic retries. If the drive stays hidden, unplug and connect once from the menu. A successful USB reply alone does not establish that the phone can read the card.

The [switch test](../migration/remote_files.py) covers normal setup, unconfiguring after the request, invalid commands, a press before or after release, power loss, a silent host and busy capture. The simulator checks camera decisions and disk descriptors. On the Fairphone 6 the storage attachment arrived 1.127 seconds after the Remote interface disappeared. Live data was ready 313 ms later. The camera reported zero power drops, zero failed probes and one reset. The app opened the drive, verified the running version and settings, then backed up 83 files. One successful transition cannot establish a failure rate.

If the camera display went dark before you opened Remote, the phone may still show an active menu without **Switch to files**. At SELECT MODE, tap Up once on the physical camera to wake the display. On this test the button appeared immediately. A replay with a 175-second delay before polling reproduced the hidden button, the effect of a phone tap on the menu while the display stayed asleep and the physical wake.

On 0.3.14-dev, the next scanner pass after a valid display request can wake a sleeping screen. The camera reuses the native USB cable wake action. It checks for USB power on that scan, no physical input and a request within the last 150 ticks. The [display test](../migration/remote_wake.py) waits for the real v008 timer, rejects a malformed request and verifies a single wake without moving the cursor or writing to the card. Run with and without `--resume` to test returning to the app and opening it for the first time. Historical `--baseline` comparisons change the expected results. They require a separately retained older candidate and its matching symbol map. A normal run of `make test-hybrid-remote` uses the current build. After about 175 seconds at SELECT MODE, the Fairphone opened Remote and offered **Switch to files** without any camera key press. The phone reached storage without a cable change. The state of the physical LCD during that wait was not independently observed.

### Returning to storage from Gallery

On 0.3.10-dev, the Fairphone missed a storage connection after Remote while the camera was in Gallery. The camera recorded one early USB reset and no setup request from the phone. The existing retry applied only to the main menu. This measurement leaves the cause of the missing request open.

Since 0.3.11-dev the camera can also try once more from an empty Gallery or a stationary photo or movie thumbnail. It skips this retry while loading, playing, paused or saving. The first attempt must have seen exactly one reset in the first five camera ticks and no setup for at least 100 ticks. After another 25 ticks (about a quarter of a second), power and selection must still be stable with no button activity or pending command.

The [Gallery replay](../migration/remote_gallery_recovery.py) tested an empty Gallery and a movie thumbnail. It also checks that a late reset, a second reset, a button press or a brief power drop prevents the retry. When the simulated phone responded on the second attempt, storage opened. When it stayed silent, the camera stayed in Gallery without a third attempt. Neither case wrote to the card. This does not establish a reliable unplug interval on real hardware.

On 0.3.12-dev the Fairphone did not see storage after a 5.2-second unplug and reconnection from the movie thumbnail. Both USB attempts, including the retry, ended without a setup request. The second lasted 102 ticks and saw one reset at tick 1. Unplugging, tapping Power once to return to **SELECT MODE** and reconnecting restored storage without restarting the camera.

The 0.3.13-dev experiment calls the original v008 USB controller routine at `0x8a170` on leaving Remote and after a missed storage probe following Remote. The [controller replay](../migration/remote_gallery_disconnect.py) checks that the controller’s disconnect bit stays set throughout the 25-tick gap before a retry. The hypothesis is that the phone needs to see a distinct new connection. The simulation cannot establish what the phone sees on the cable or whether this resolves the physical failure.

On 0.3.14-dev the Fairphone opened Quick settings, returned to Photo and browsed to the same movie. After playback ended on its thumbnail, the operator closed Remote, unplugged and reconnected directly from Gallery. The phone measured 6.877 seconds between losing Remote and detecting the storage interface. The camera recorded one power drop, one reset at tick 13 and a successful first probe spanning 26 ticks with zero misses. The drive mounted and was writable. This confirms a successful first attempt on the new build. It does not establish a minimum unplug time, demonstrate recovery after a missed attempt or rule out intermittent failures.

### Measuring a missed connection

Use `make test-hybrid-remote` with the local v008 reference. The [timing test](../migration/remote_timing.py) compares independent instruction observations with the 0.3.15-dev reply after normal startup, a silent host, resets without a request and two misses including short power drops. It verifies the original live reply and checks that recording the attempt wrote neither card nor internal chip. These are model results.

On an already working Hackmera Link connection, a read-only control request with type 0xc0, request 0x4b, value 2, index 0x484d and length 64 returns the following 16 little-endian 32-bit words. Only the extension implements it. Value 1 still returns the normal HLK1 report.

| Word | Meaning |
| --- | --- |
| 0–1 | HPR2 signature and number of probes that ended without a setup request |
| 2–7 | Most recent missed probe, or zeroes |
| 8–13 | Current probe |
| 14–15 | Original result and checksum over bytes 0–59 |

Each six-word record holds power arrival, probe start, probe end, reset count, latest reset time and cumulative power drops. Times are camera ticks, with wrap at 32 bits. Power arrival can be zero if the level went low again. A bus reset alone does not mean a host finished connecting. No media or device identifiers are included.

### Why there is no remote restart command

In the original 0.3.8-dev [restart test](../migration/remote_restart.py), the simulator compared a local Power hold and the equivalent internal event. Both stopped at the same shutdown loop with interrupts masked. Neither initiated a new USB session. Two separate experiments model hypothetical continuations. A full reload with cable power offered a disk. Jumping straight to the old start address left seven previous call replacements pointing at resident memory, including one whose destination had already changed. We cannot treat shutdown as a reboot or rely on a software jump to refresh the program. The earlier independent startup lab’s command does not apply to this module.

The [host timing check](../migration/remote_probe.py) accepts the pinned modules from 0.3.7-dev through 0.3.15-dev. Run `python3 -B migration/remote_probe.py build/hybrid/v008.arm` with the environment below. After a ten-second simulated unplug, an on-time USB device descriptor request opened storage. Silence, two bus resets without a request, or brief power drops let Kodak’s 101 waits expire. The menu continued drawing for ten more seconds with no second attempt. An unplug followed by a timely request restored storage in all three cases. The timeout also occurred in a control run that never entered Remote. None of the five runs wrote to the card. These tests inject USB events and cannot identify which events a physical phone delivered.

On 0.3.6-dev a five-tick interruption in the Up contact at the first power sample sent a simulated camera to storage even with Up held for the rest of the connection. The real button signal was not recorded. On 0.3.7-dev an explicit long press requests one Remote session. The original controller still waits for stable power. A connection that begins before the deadline can finish after it. Tests check the visible banner, the clean mirrored image, physical cancellation, late attachment, brief cable interruptions and a subsequent ordinary disk connection. The simulated host never mounted the card.

### Reproduce the inactivity test

Build the candidate as described below, then run `python3 -B migration/remote_idle.py`. For the optional comparison, pass the path to a separately retained 0.3.4-dev module as the sole argument. The script accepts only the pinned builds from 0.3.4-dev through 0.3.15-dev listed in its source. It polls for status, reads a complete frame approximately every two modeled seconds, and visits Photo and Video without capturing media.

In the original comparison, 0.3.4-dev issued its shutdown request after 54,012 ticks and 263 snapshots. The version with the inactivity fix stayed in Remote through 62,000 ticks and 303 snapshots. It resumed counting inactivity when polling stopped. Malformed requests and reading another page of the last snapshot did not reset the timer. The physical Power input still shut down the simulated camera while the phone was polling. The number of snapshots reflects the test cadence and does not measure phone frame rate.

### Test profiles

- `--bench-remote` builds `remote.lab` with a synthetic USB identity for the emulator.
- `--trial-remote` builds a separate `remote-trial.lab` and `remote-trial.map`. On each requested remote connection the trial validates all 18 bytes of the running v008 disk device descriptor at `0xffd14`. It keeps the camera’s vendor and product IDs `1b3f:8301` and revision `0100`. It clears the serial number index because the original refers to the product string. A changed descriptor prevents that connection from starting.
- `--candidate-remote` builds a separate `remote-candidate.lab` for tests. The program and symbol map must match the development module byte for byte. The normal hardware and recovery checks run before any allocation or changes for the remote. An allocation failure leaves the remote unavailable. Only a successful setup logs **Remote available**.
- The trial and candidate use the strings **Hackmera** and **Hackmera Remote**. Its single interface has class `ff`, subclass `48` and protocol `01` in hexadecimal. Only the default control endpoint is available. The ID alone cannot distinguish this from a disk or establish which sensor and display are present.

### Reproduce the v008 tests

Use a clean checkout of this repository, Python 3 with Unicorn, the GNU ARM bare-metal toolchain, `mkfs.fat`, `mcopy` and a `python3` on PATH that can import Pillow in isolated mode. Set `LEGACY8` to a private, unmodified v008 reference as described in the [hybrid build notes](../hybrid/README.md#reproduce-the-checks). The emulator checks its fingerprint before use. No USB device, user card or network connection is required.

Run `make test-hybrid-remote` from the repository root with `LEGACY8` exported. This builds all three profiles and compares `remote-candidate.lab` with `build/hybrid/v008.arm` byte for byte. The [test target](../Makefile) includes the Gallery and Quick settings cases below. For an individual check after building, run `python3 -B migration/remote_gallery_movie.py` for playback or `python3 -B migration/remote_gallery_recovery.py --video --case silent` for two unanswered connection attempts.

The Android integration tests use the candidate. They run screen and gesture exchanges through an isolated test pipe. There is no physical USB timing measurement.

### Results and limits

- [Navigation](../migration/remote_navigation.py) covers the third menu icon and holding Up in Photo to enter Quick settings, all 11 rows, the RAW toggle and a simulated camera button press between screen capture and delivery of a phone tap. [Reconnecting during a settings save](../migration/remote_settings_replug.py) left the new setting readable on the next simulated startup. The write finished before disk access began.
- [Gallery browsing](../migration/remote_gallery_controls.py) moved in both directions across three synthetic JPEGs, wrapped at either end and rejected a tap after the camera button changed the selection. [A movie test](../migration/remote_gallery_movie.py) exercised play, pause, resume, stop and return to the menu. Neither test wrote to the card while browsing. The movie test models screen updates and controls. It cannot verify decoded picture or sound quality.
- The [shortcut test](../migration/remote_shortcuts.py) compares the four shortcuts with simulated camera presses. It checks that changing flash saves once and that a delayed Shutter cannot take a photo after Quick settings closes.
- The [numbering test](../migration/remote_gallery_sparse.py) checks a movie numbered 0047 as the only file and on a mixed card with gaps. The [pause test](../migration/remote_gallery_pause.py) covers a pause without another screen update. Its `--physical` option simulates pressing the camera’s shutter.
- An [ignored button](../migration/remote_gallery_noop.py) may leave a static preview unchanged. A new screen request can restore controls after the input settles, even without a redraw. An earlier phone command remains stale. With only one file, the arrows stay disabled.
- Since 0.3.11-dev the [module](../hybrid/firmware/mods/main.c) skips five automatic delete calls in the original preview error paths and requests Back. The [short read test](../migration/remote_gallery_error.py) checks for file closure, a return to the menu, no card writes and a successful new photo with the earlier files intact. Deliberate deletion still requires the camera.
- The [memory test](../migration/remote_memory.py) checks the space reserved for three 25,616-byte screen buffers and a 1,024-byte checksum table. It also checks that the frame being read stays intact while the display changes. The module reserves 2,880 bytes for applying film looks next to the 8,864-byte settings block at startup. The simulator cannot measure memory pressure during sustained recording on a camera.

The recording model now completes each requested frame once. An earlier model could deliver an extra frame while a card write was still reading the previous one. It damaged the last JPEG in a simulated movie. The test now compares every stored JPEG byte for byte with the supplied scan, including the last frame, after stopping from the phone, from the camera and by disconnecting. This tests the simulator and the camera code running inside it.

- [USB simulation](../migration/remote_usb.py) passed standard setup requests, controller-completed configuration, reset and reconfiguration. A changed serial index in the simulated descriptor blocked the trial before USB startup. Neither the disk bulk handler nor webcam service started during remote use. Ordinary and competing-button attachments still produced the original two-endpoint disk interface.
- Connection and screen transfer issued no SD write commands or changed sectors. The entire simulated internal chip matched an unplugged idle run, including two ordinary preference pages. The trial rejected disk and clock requests. A virtual host cannot establish how the physical controller applies the USB address, how an operating system handles a reused ID, or what frame rate a real cable can sustain.
- The native cursor stayed on the chosen item, including Video. Later Up and Down presses worked. Malformed commands, duplicate gestures, expiry, reset, competing physical input and cable loss were exercised. The simulated sensor and encoder produced one decodable 1440 × 1080 JPEG. During a photo save, the camera temporarily enters a storage state that previously interrupted screen reads. The test now polls during that interval, verifies a complete frame and checks that all controls are disabled.
- [RAW capture tests](../migration/remote_raw.py) model two image processor readbacks and supply a single packed 10-bit sensor frame per shutter press. They check all 921,600 saved DNG samples, the matching photo record, the 960 × 720 frame entering the JPEG scaler and the return to live preview. Screen requests continue while the controls are locked. The two brightness patterns must change the developed source. The encoder still receives a synthetic scan, so this cannot verify real image quality or timing.
- [Recording tests](../migration/remote_video.py) supply two synthetic JPEG scans and numbered blocks of 16 kHz audio. The guest builds the headers, writes and closes the movie and its index. The test follows the primary card allocation table, checks every index entry, independently decodes the different pictures and checks the order of the audio. Remote stop, physical shutter stop and physical stop after unplugging each produced a readable movie. The simulation cannot establish timing, microphone operation or recording performance on a real device.
- An optional [private program replay](../migration/remote_owner.py) uses the known diagnostic program prefix and synthetic user data. With OWNER_DIAGNOSTIC_IMAGE pointing to the private reference, run `python3 -B migration/remote_owner.py --candidate-remote`. Regular disk connections, late card detection, remote entry and the return to disk were exercised. This models the short RAM handoff after early startup. It does not execute the early diagnostic or confirm a physical boot.
- [Reconnecting during capture](../migration/remote_busy_replug.py) showed that a short loss of USB power can end the remote session while a movie continues recording. If that happens, use the physical shutter to stop the recording. Wait for saving to finish before unplugging fully and reconnecting. In the model, longer disconnections led to closed files before the disk service started. Earlier builds left stale entries in the second file allocation table. With [mirroring](STORAGE.md#hybrid-v008-allocation-table-experiment), the changed sectors agreed in these simulated cases. A power loss can still leave differences.
- [Reconnect tests](../migration/remote_replug.py) preserved the captured JPEG after unplugging during and after capture. Reconnecting changed no card sector. The stock preference writer used two or four pages in total, depending on timing. The tests inspect disk descriptors without mounting the volume and do not establish that the camera’s two file allocation tables agree.

### Restricted controls

The hybrid module uses the [version 1 transfers](#version-1) below. Each 64-byte `HMR1` status describes one frozen frame. Its checksum includes the following fields. Multi-byte values start with the least significant byte.

| Bytes | Meaning in 0.3.13-dev |
| --- | --- |
| 35 | Bit 7 marks restricted controls. Bits 1 to 5 enable Shutter, Up, Down, Play and Back respectively. Bits 0 and 6 must be clear. A locked screen reports `0x80`. |
| 36–39 | In Menu, `0x31534d00` plus the cursor value 1, 2 or 3 for Photo, Video or Quick settings. This field first appeared in 0.3.6-dev. Zero outside Menu. |
| 40–43 | `HNV1` (`0x31564e48`) identifies the expanded controls from 0.3.11-dev. Older modules leave these bytes zero. |
| 44–47 | Gallery selection and playback state, or zero when unavailable or outside Gallery. |
| 48–51 | Optional `HKS1` (`0x31534b48`) shortcut marker. Zero without shortcuts. |
| 52 | Additional taps, using the key bits from byte 35. |
| 53 | Additional holds, using the same key bits. |
| 54–55 | Reserved, all zero. |
| 56–59 | `HMF1` (`0x31464d48`) offers a switch to file access on the idle main menu for this frame only. Otherwise zero. |

Use the mode in byte 22 and the lock in byte 23 together with byte 35. This table includes the restricted bit. A screen can allow fewer taps. In Gallery, `n` is the four-digit filename number (0–9999). For example, `MOVI0047.avi` has number 47 even if it is the only file. Since 0.3.12-dev the module checks that both file counts agree and uses the count for the arrows. The count does not limit `n`.

| Mode | Screen | Selection at bytes 44–47 | Controls at byte 35 |
| --- | --- | --- | --- |
| 2 | Menu | 0 | `0x9e` |
| 3 | Photo | 0 | `0xbe` |
| 4, 5 | Video idle, recording | 0 | `0xa2` idle, `0x82` recording |
| 11 | Quick settings | 0 | `0xbc` editable, `0xac` unavailable row |
| 6 | Empty Gallery | `0x00040000` | `0xa0` |
| 6 | Photo in Gallery | `0x00010000` + `n` | `0xa0` alone, `0xac` with more files |
| 6 | Movie thumbnail | `0x00030000` + `n` | `0xa2` alone, `0xae` with more files |
| 6 | Playing | `0x04030000` + `n` | `0xa2` |
| 6 | Paused | `0x0c030000` + `n` | `0xa2` |

The phone must treat an invalid combination as view-only. If `HNV1` or `HKS1` disappears after it has appeared, the phone disables controls. The menu cursor and Gallery selection can describe an earlier screen while input is locked. The phone checks the file and playback state across changing movie frames. Static previews and settings also require matching screen pixels.

With `HNV1` alone, the only hold is Up in Photo. Bytes 48–59 stay zero. The `HKS1` extension requires `HNV1` and leaves byte 35 unchanged. Byte 52 may add Play (`0x10`) in idle Video with byte 35 equal to `0xa2`, or Shutter (`0x02`) in Quick settings. Byte 53 may add Play (`0x10`) in Menu or Photo. Both masks are zero while locked, during recording, during Video transitions and in Gallery. Android recognizes these holds at 700 ms. Never infer shortcuts from a version number alone.

Each `HMK1` request offers one gesture for the current snapshot. Power is never sent. Each new snapshot replaces the previous one. The camera rechecks the mode, selection, physical buttons and age before delivering a gesture. A pending gesture expires after 1.5 seconds. A USB reset cancels the session. Never repeat a gesture when its reply is lost.

## Independent controller

The following design and earlier lab observations concern the separate controller built by `make remote-arm`. The physical v008 results above apply only to the hybrid module.

Open the main menu, hold Up by itself, connect USB-C, then release Up. A compatible build shows **USB REMOTE**. A regular connection still provides file transfer. The controller must allocate a separate authorized product identity for this mode, supply the session seed and have exclusive use of the USB controller. The emulator uses synthetic identities. No retail firmware is assumed to implement this protocol.

### Staying in Photo or Video

The camera owns the card the whole time. There is no storage interface, clock adjustment, software transfer, arbitrary file or register access in this configuration. The one vendor interface has class 255, subclass 72, protocol 1 and zero additional endpoints. The default control endpoint carries a snapshot of the same RGB565 pixels sent to the LCD. The phone never acquires the sensor. Live images stay local. The owner can close the app or unplug without taking the camera out of the current mode.

All operations are serialized with the camera loop. Acquire the screen only after drawing finishes. A board that handles USB in an interrupt must defer this work to the owner of the screen and input state. Do not mix independent writes to that memory. The extra complete snapshot costs 25,600 bytes. That lets the camera keep redrawing during transfer without tearing.

### Version 1

All integers are little endian and CRC-32 is the standard ZIP variant. The checksum detects damaged transfers. It has no role in authentication. A new USB connection requires a fresh session.

| Direction | Request | Value | Index | Size | Meaning |
| --- | --- | --- | --- | --- | --- |
| 0xc0 | 0x55 | 1 | 0 | 64 | Latch a complete screen, return status |
| 0xc0 | 0x56 | Frame number, low 16 bits | 0 to 49 | 512 | Read a page of that frozen screen |
| 0x40 | 0x57 | 1 | 0 | 24 | Offer one tap or hold |

HMR1 status includes session (4), frame number (8), full pixel CRC (12), version 1 (16), width 160 (18), height 80 (20), mode (22), input lock (23), camera milliseconds (24), last gesture (28), result (32), battery bars or 255 (33), card and sensor flags (34), reserved space, and the CRC over the first 60 bytes (60). Consecutive identical pixel checksums allow reuse of the previous image. Every changed image is validated before display. Frame IDs skip zero.

HMK1 carries session (4), frame number (8), command number (12), key (16), hold flag (17), expected mode (18), reserved zero (19) and CRC of the preceding 20 bytes (20). The keys are Power, Shutter, Up, Down and Play, numbered 0 to 4. Use the last command plus one and skip zero. A successful transfer only queues the gesture. Read status for the result. A new snapshot supersedes the last one. Acceptance consumes the frame. Never retry a gesture when the response is lost.

Results are idle (0), pending (1), dispatched (2), camera busy or physical input took priority (3), expired or changed (4) and reserved for the camera (5). Dispatched means the normal button handler ran. The next screen shows whether a photo, recording or other operation succeeded. A gesture never leaves a virtual button held. Commands expire after 1,500 ms. A bus reset cancels any queued gesture. Physical input, including a press during the previous screen transfer, wins. Final confirmation of delete and format requires the camera itself.

### Validation

Run `make remote-arm`. This uses a simulated USB controller, clock, camera input, synthetic sunset, and an isolated copy-on-write card. It checks every screen page against LCD memory while physical input changes the actual screen. It also checks stale and malformed gestures, duplicate suppression, simultaneous physical and phone input, capture, video, local confirmation, bus reset, cable loss and return to normal control. The Android tests use the same controller with `tests/volume_arm.py --remote-bridge`.

The Android link test uses the same ARM controller with an isolated sensor bank and the simulated JPEG unit. The transfer simulates the camera CPU, photo processing, peripheral interaction and file creation. The desktop encoder stands in for physical JPEG silicon. The emulator's wall clock is not a measure of shutter lag.

On one v008 unit, an Android emulator sent 15 gestures through a private local adapter. The camera ran the isolated button handler and LCD renderer in RAM. The laptop translated the lab transport, modelled media completion and compared all 204,800 pixels across 16 returned screens against the desktop version. This measured the real USB link and camera CPU. This particular setup has no live sensor or card writes. The independent physical controller, sustained live view and simultaneous recording still need hardware verification.
