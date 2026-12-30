# Which software starts a Charmera?

The first instructions inside the processor are still unknown. We can test the point where it hands control to software on the separate flash chip. Hackmera can use the existing processor startup mechanism if it satisfies that interface. Extracting or replacing any internal processor code is unnecessary for the tests below.

## Identifying the board

| Evidence | What it establishes | What remains uncertain |
| --- | --- | --- |
| [byJP's teardown](https://byjp.pckt.blog/disassembling-the-kodak-charmera-psk3fky), [processor close-up](https://pckt-blog-media.s3.us-east-2.amazonaws.com/images/ccb9cad4-0ddb-413d-8de1-ff6c3b80171b/IMG_1874.jpeg) and [board](https://pckt-blog-media.s3.us-east-2.amazonaws.com/images/a56172c1-ed3c-48a4-b8bd-e6699045f646/IMG_1871.jpg) | One photographed unit is marked GPCV2247F-QVM31 on the processor and DC28 5408A on the board. The camera cable reads KE28-V1. | The markings on our still-assembled unit and other editions. |
| Three reference builds and a private snapshot of a working legacy installation | Each contains 27 references to the 2247/5408 project. The references to 1235F occur in a Wi-Fi library path. The measured 144 MHz clock, peripheral layout and USB behavior agree with the 2247 family. | Firmware names alone cannot attest the physical board. |
| [Generalplus product information](https://www.generalplus.com/GPCV2247F-NQ51B-phLVZjqy6LN5006SVpnSNproduct_detail) | ARM7TDMI, 64 Mbit of DDR memory, SPI flash controller capable of direct execution, serial interfaces and debugging support. | Initial execution path, processor ROM visibility, accessible debug connections and recovery options on this product. |
| [Flash close-up](https://pckt-blog-media.s3.us-east-2.amazonaws.com/images/db54fc63-7358-4bb1-9d44-64b920e20137/IMG_1879.jpeg) and the [Puya device index](https://spiflash.readthedocs.io/en/latest/vendors/puya.html) | The photographed chip reads PY25D16HB. The index associates it with 85 20 15. The tested board repeatedly returned **85 60 15**, a [documented response for several parts](NOR.md). | The database may group variants. We have no electronic readout from the photographed unit. The exact part number on the tested unit is unknown. |
| [Front of the board](https://pckt-blog-media.s3.us-east-2.amazonaws.com/images/0ce00f9c-2959-407f-85da-dc2e2895d457/IMG_1876.jpg) | Labels include RX_A6, TX_A7 and G. | These could provide a serial diagnostic interface. The labels establish neither the electrical levels nor whether it emits startup messages. |

The marked processor and the eight-pin memory are separate components. An external memory backup may contain settings, media and the installed camera program. It cannot establish the contents of any processor-internal ROM. The product page lists direct execution from serial flash as a capability. This leaves multiple possible startup mechanisms, including a hardware loader, a small internal program or a combination. We found no published GPCV2247F interface for reading internal startup code. A diagnostic running after handoff would require a documented, still-readable mapping. No guessed processor addresses were probed on the camera.

## Other cameras and the handoff test

[VeedPack](https://github.com/FlazeIGuess/veedpack) identifies its projector camera as GPCV2247F. Its [startup description](https://github.com/FlazeIGuess/veedpack/blob/main/docs/firmware.md#start) is useful comparative evidence. Its own program runs with help from that camera's original firmware. Its flash is 8 MiB. The [offset table](https://github.com/FlazeIGuess/veedpack/blob/main/docs/firmware.md#flash-chip) it reports at 0x1e0 would be all zeros in every Charmera reference we tested. Keep device profiles separate.

A disabled diagnostic in a [GPCV1248 project](https://github.com/yilanjueding123/5838-v001/blob/8939574d27c02819c70798434c51785d1224582c/project/turnkey_gpcv1248_cvr/main.c#L95-L113) and the [corresponding 4248 project](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/project/turnkey_gpcv4248_cvr/main.c#L58-L76) compares the contents at zero with those at 0x30000200 after startup. Both use the same diagnostic so count it as a single clue. It supports the model of copying from serial flash into working memory. It provides no evidence of the exact 2247F loader length, device recovery or which instructions run before the copy. A [different Generalplus family](https://github.com/CE1CECL/linux-vtechkids/blob/826b4def7a7cb7af986e53ff23d3b6620bb74ab1/arch/arm/mach-gpl32900/gp_nand/gp_nand_hal/hal_nand_bthdr_ext.h) uses the same SPII tag with a different header layout. Matching that tag alone cannot identify a compatible image.

For each of the three known versions, the offline comparison changes two things independently. It starts at the vector at zero or the entry at 60. It copies either only the initialized program (with nonzero test data in its work area) or 0x1b0000 bytes (the value at offset 16). Model the missing tail of the short v008 update as erased. For display reply 009109 all four combinations produce identical task launches, observed peripheral writes and program plus application data through the first SD clocks. This is a useful property for designing our own entry point. It also shows why the replay alone cannot tell us which route the hardware takes. No third-party boot routine is needed to run that comparison.

## What runs after handoff

The [optional emulator check](../migration/startup.py) accepts local copies of [v006](https://github.com/the-dumping-grounds/charmera-firmware-v006), [v008](https://github.com/the-dumping-grounds/charmera-firmware-v008_test) and [v012](https://github.com/the-dumping-grounds/charmera-firmware-v012) with known hashes. Set `LEGACY8` and `LEGACY12` to the corresponding files, optionally add `LEGACY6`, then run `make test-startup`. No original firmware or camera pictures are included or downloaded.

The first 512 bytes matched across those three files and one already modified unit. The header begins with SPII and has a value of 0x30000200 at offset 4. A [related controller interface](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/common/inc/drv_l1_spifc.h) describes a serial flash mapping at 0x30000000. This fits an offset of 512, but does not establish a memory map for the 2247. Treat the adjacent 0x20000000 and 0x1b0000 fields as unconfirmed.

The experiment places the program at address zero starting from byte 512. It permits execution only on pages containing the program and initialized data. There is no processor ROM, executable peripheral region, emulated optical scene or card data. The timer advances by synthetic intervals. A hardware access outside the modeled pages stops execution.

1. The vector at zero transfers to offset 60. The program blocks interrupts, initializes its working memory and sets up stacks.
2. The four transfer channels receive 0x200 in all three observed executions. This differs from a value reported in the [earlier startup notes](https://github.com/daemond-dev/charmera-toolkit/blob/main/docs/12-NOTES-boot-and-power.md). The check observes the writes directly.
3. The program services the watchdog twice before the first main task. The [related register definitions](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/inc/drv_l1_sfr.h) and measurements on the running camera agree with the observed addresses. Timer D starts with a zero reload and timer A with 59911.
4. Execution reaches the display task and the first request for card initialization clocks. No execution from a separate processor memory was needed along this path. One private replay restricted to the executable and initialized data of the owner's installed image reached the same checkpoint.

This initial trace stops before a real card response. It cannot verify the display, sensor or update process and does not prove that the processor exposes its own earlier code. The card update path depends on working code in external memory. We have no independent proof of a recovery path if the first stage becomes unreadable.

## Which clock state is inherited?

Two words at offsets 0x38 and 0x3c in each verified header match the watchdog control address and mode measured on the running camera. The next pair matches another measured system register. This suggests that some state could come from the startup header. The emulator compares these two fixed pairs without executing or forwarding a register list. Substituting 0 or 0x8003 for the usual input of 0x8005 left the task sequence, peripheral writes and working memory unchanged through the first SD clocks in all three versions. None of those runs read or set the watchdog mode during that interval. They did service it. This narrows the possible source of the value but cannot establish what an earlier processor routine actually did.

The physical board returned 0x8f1d at 0xd000005c in three warm measurements. A [related register map](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/inc/drv_l1_sfr.h) identifies a clock control register there. In the first task all three original programs read the word, set bit 8, preserve its low six bits and read it again. The test varies only this input. Both 0x8e1d and 0x8f1d lead to the observed 0x8f1d and timer reload 59,911.

| Initial low six bits | Timer A reload chosen by each guest |
| --- | --- |
| 0 | 65,009 |
| 17 | 62,021 |
| 28 | 60,087 |
| 29 | 59,911 |

The low six bits matter before normal camera services run. Inferring 144 MHz from a running camera alone would assume it had already started correctly. The independent timer port checks the selector and timer progress. These tests do not establish how to configure a stopped oscillator.

## An early observation on physical v008 hardware

A [small observation](../diagnostics/minimal/witness.S) ran on one already modified SP140A camera. Its eleven ARM instructions have no branches or stack access. Four system reads and a RAM comparison sample go into three reserved words of working memory. A temporary card helper compares the RAM sample privately and retains only a match flag. The [recording](../diagnostics/observed/startup-9109.json) contains no program or owner data. `make witness` checks the instruction fragment in isolated memory with 108 combinations of locations, initial registers and sample data.

In this one installation a conditional copy in the initial setup always skipped its move. Its two pointers were identical. The temporary experiment used its space after interrupt, cache and transfer setup, before working memory was cleared and before the first task. The first 512 bytes, vectors, program entry, installer, hardware drivers, resources and installed card extension loader stayed unchanged. Earlier hardware setup was still present. The running camera first executed the same observation entirely in a private card module and compared the proposed 1,478,656 bytes with its installed program. Only the 44-byte observation area differed. The normal updater still rewrites the program and clears the preferences area. A power loss there can disable startup.

After the owner reported a successful update and power-on, a separate check on the camera matched all program and resource bytes to the intended input. All 78 pre-test card files were restored and checked. A subsequent experiment replaced this observation with the returning program described below. No camera-specific installer or full chip image is part of this repository.

| Measurement | Early startup | After card mount |
| --- | --- | --- |
| Clock word | 0x8c1d | 0x8f1d |
| Watchdog mode | 0x8005 | 0x8005 |
| Clock gates | 0xffff | 0xfe7f |
| Power input | 0x21 | 0x20 |

These are packed 16-bit observations. The upper half of the clock and gate registers is assumed zero. The initial gate word alone cannot establish which peripherals are live. A single word at RAM address 0x168800 matched the corresponding unique word in the image. This supports a copy beyond the program and initialized data. It does not show the exact length, exclude an alias or prove which vector ran.

**The first replay of these values stopped before the first card command.** The previous model accepted an early divider that the camera uses only later. With 0x8c1d supplied, each of the three original programs first wrote 0x8d1d, before any card command, and later 0x8f1d after card access began. The second change comes from the internal memory setup using a 36 MHz target. Both leave the low six clock bits unchanged. The independent card test now keeps the inherited divider while setting bit 8. It accepts both the observed and prior simulated profiles, checks the resulting value again and rejects unrelated dividers. Only the two endpoints have been measured on the physical board. The intermediate values and relative order come from replay.

## Running before the installed application

On one previously modified SP140A unit the first reset destination ran the [returning program](MINIMAL.md#returning-from-the-reset-destination). The original header, exception vectors, updater, existing application and resources were retained on the owner's device. The [new entry code](../diagnostics/minimal/first.S) sets up the processor and makes the eight ordered device writes observed in the startup comparison. It checks the power input and a marker at the far end of the temporary area before entering that area. The remaining checks require the observed early profile, an erased settings journal word and an intact assigned trial. Unrecognized or USB-like power readings skip the trial. A direct cable start remains untested.

The two signed programs and their selector used their own stack and RAM. Their only external writes during selection were bounded checks of the reset timer. The entry left a 12-byte result outside the temporary area, then continued to the existing memory initialization. The later camera program cleared the working area and started normally. Its temporary collector copied the result to a preallocated file and checked the installed program and resources byte for byte. It was never given the expected early result.

The [physical result](../diagnostics/observed/first-9109.json) matches the independently reconstructed 14 records for **1 → 2 → 1 at 0x8c1d**. It differs from the control run made after card setup. Only the summary survived the early run. Each number identifies a test program run during the same power-on. The owner saw a longer delay before the logo. The 135 ticks in the later receipt measure the collector's verification work, not the delay before the logo.

The subsequent ordinary power-on returned code 0x74, meaning that the settings area had been populated and the trial was skipped. The owner reported normal startup speed. This is a gate on the observed settings word, not a permanent guarantee against another run if that area is erased. The subsequent card experiment retained the entry layout and changed the trial. The two temporary card modules and installer were removed and all 78 pre-test files matched their original digests.

A replay across 32 input combinations checked the eight writes, CPU registers, mode stacks and all 8 MiB of RAM at entry to the existing application, excluding only the replaced instructions and result. An additional restore simulation that bypassed normal RAM initialization exposed a conflict between a provisional trial address and the updater's counter. The final placement leaves that workspace free. Both restore simulations then matched the entire target image. These checks do not establish recovery from an interrupted rewrite.

The second power-on also sampled the six candidate card contacts after the system had mounted the card. The route mask, outputs, directions and attributes match the model. The real SD control word was 0x02000b01. The comparison program on a virtual card used 0x02000b02. A working configuration after a mount cannot establish the initial state, all electrical connections, or timing during independent card startup.

## Physical recovery file read

On the same unit, a [separate power-on](../diagnostics/observed/recovery-read-9109.json) exercised a [read-only card path](MINIMAL.md#a-signed-recovery-test-file). The early code established a one-line session, found the file in the FAT32 root and verified the signed second test program before the installed application started. It then gave up the slot, returned to the installed system and reached the menu. The later collector obtained the predicted result and checked all 1,478,656 program and resource bytes against the intended image. The host removed the temporary installer and card helper and verified the original 78 files.

Two independent checks distinguish this run from the earlier in-memory trial. The installed image lacked the second program's signed header. Only the test file contained it. The last result word also combined a checksum of the first eight bytes with a checksum of the file including 216 unpredictable bytes. The host predicted the full result `52030e009e5b8dd33cbf9de6` before power-on. That sequence was absent from the installed image, request and later collector. This check is for attribution of the read. The separate signature check controls which program can run.

This confirms a narrow read path on this board with this card. The 400 kHz target was requested in software. No instrument measured the card clock. The early program did not write the card or the internal firmware. The installed software still handled the initial firmware rewrite and subsequent log transfer. The signed program ran in RAM. The first-stage experiment remains installed and uses the same saved-settings gate as the previous trial.

## Power after the test program returns

The [card-backed replay](../migration/virtual_card.py) runs each of v006, v008 and v012 with three different inputs. In all three, released Power on battery (0x20) leads to two writes of 0x8003 and a stationary instruction address before reaching the menu. Keeping Power held through the application's own check (0x21) or supplying external power (0x24) reaches the menu. The test only follows the software. It cannot observe the supply turning off.

The scheduler starts after early diagnostics, so time already spent holding Power during a long diagnostic does not count towards this check. A dark screen after release can occur even after successful execution. It does not explain an incomplete journal written earlier. Use the independent records to judge those steps.

## Interrupted lab replacement

`make trial-transition` checks replacing the already installed read-only lab trial with either the [returning program](MINIMAL.md#running-a-complete-test-from-the-card) or the [larger independent startup test](MINIMAL.md#from-a-signed-file-to-independent-startup) and switching back. There is no physical write operation. The [model](../tests/trial_transition.py) works with synthetic fragments in memory. It deliberately omits the header, first reset instructions, existing application, updater, user settings and photos from the mutable region.

The existing first instructions check an activation word in a separate 4 KiB unit before entering the experiment. The model invalidates that unit first and publishes the word last. Before the next step it requires two matching observations of the expected region, the correct sequence, adequate power and a ready chip. Any mismatch ends that attempt. A separate ARM test runs the actual 132-byte entry with the intact word, every single-bit change, erased and zero words, and six alternative power states.

| Direction | Earlier program reachable | Skip experiment | Replacement reachable |
| --- | ---: | ---: | ---: |
| Read-only to returning program | 4,093 | 77,996 | 1 |
| Returning program to read-only | 4,093 | 77,996 | 1 |
| Read-only to independent startup | 4,093 | 77,996 | 1 |
| Independent startup to read-only | 4,093 | 77,996 | 1 |

Each row counts every byte boundary in 10 simulated erases and 160 page writes, including the endpoints of adjacent operations. A separate 3,248 bad observations per direction stop advancement. In a private replay of the current unit, 340 partial and complete handoffs per direction matched the saved reference at application entry. The comparison covered all 8 MiB of RAM except the 12-byte result, processor registers, mode stacks and the eight initial writes.

The larger loader also passed the 680 handoffs, 32 combinations of entry and power conditions and 12 abnormal card states. For a separate, complete battery run the private simulation continued from the independent program back into the installed application. From both starting positions (0 and 60), the same memory, processor, stack and initial write comparisons matched the reference. The only excluded memory was the 12-byte result. This comparison stops at application entry. It does not show the physical camera reached the menu.

The unit size is a hypothesis with two sources of evidence. A private emulator trace observed 4 KiB and 64 KiB erase requests from different routines at 17 addresses on each of three local software revisions. The [Puya P25Q16H command table](https://www.puyasemi.com/download_path/%E6%95%B0%E6%8D%AE%E6%89%8B%E5%86%8C/Flash%20%E8%8A%AF%E7%89%87/P25Q16H_Datasheet_V2.1.pdf#page=21) lists both operations. A matching identification code alone cannot establish the exact part.

This model assumes that a command only changes its intended unit and that readback reflects durable storage. An oversized first erase is detected before any subsequent request. A later misdirected erase, unstable supply, damage to another unit, or a startup check inside the processor can invalidate these results. The counts give no probability of physical failure. They say nothing about replacing the first reset code on a factory device. The owner subsequently installed the larger loader on one unit. The [card results](MINIMAL.md#physical-card-startup) cover a limited part of that path. The earlier 0x74 settings check applied to the preceding experiment. This loader checks a one-use marker on the card on each eligible battery start.

## First card clocks

Through the first request for card clocks the three programs sampled the ordinary input banks only for the 24-bit screen reply. A separate mechanical card contact remains unverified. In each replay the card controller was configured disabled, its command cleared, then enabled before the first clock request. At selector 29 the divisor field was 179, consistent with 400 kHz. A separate sweep of selectors 0 through 42 on each program matched a calculation using whole MHz before division. This exercise compares computed register values. It cannot change or measure an oscillator.

The [timer and card clock labels on a related GPCV1248](https://github.com/yilanjueding123/5838-v001/blob/8939574d27c02819c70798434c51785d1224582c/driver_l1/common/inc/drv_l1_system.h#L7-L18) are consistent with two bits enabled in the broader 0xfe7f setup observed on the Charmera. The running board also returned 0xfe7f there. This does not isolate those gates or validate individual bit assignments on the 2247. The lab tests assume powered and routed peripherals and never apply the complete observed clock mask to the camera.

## Screen identity during startup

The three originals each issue command 04, sample 24 bits on the shared display wire and store the low 16 bits. The trace supplies three different test replies to each version. Changing 00 91 09 to 5A 91 09 leaves the same stored 9109. Changing the last byte to 07 changes the stored identity to 9107. The running camera's stored value of 9109 therefore cannot establish the first byte.

The [independent panel probe](../port/gp/panel_id.c) requires a powered display, explicit ownership of the pins in general-purpose mode and a working counter. It leaves the reset line unchanged, releases the data pin before the turnaround clock and requires three identical, complete replies. Its [wire model](../tests/virtual_panel_id.py) checks clock edges, direction changes, command bits and restoration on timeouts. The [GC9107 serial protocol](https://files.waveshare.com/wiki/0.85inch-LCD-Module/GC9107_DataSheet_V1.2.pdf#page=27) and [programmed ID description](https://files.waveshare.com/wiki/0.85inch-LCD-Module/GC9107_DataSheet_V1.2.pdf#page=65) explain why a matching ID alone cannot identify the controller.

The test profile expects 00 91 09 as an explicit **simulation assumption**. Mismatches and unstable replies stop before sensor or flash access. A real device would need a measured full reply, confirmed pin routing, panel initialization and a working first frame. The probe does not set voltages or program a display. No new read was attempted alongside the physical camera's active screen driver.

## From the display task to Photo and Video

The second part of `make test-startup` runs [six additional cases](../migration/shooting.py) with all three local inputs. The guest runs unmodified instructions from the supplied image. It starts at the reset vector, uses its scheduler, initializes the screen, times out talking to an absent card, starts camera services and scans the button contacts. The model never selects a mode by writing application state. It holds and releases Play for Photo, or Down and then Play for Video. No device file, removable storage or physical camera is involved. A disposable in-memory copy handles the guest's preference-sector writes.

| Checkpoint | v006 | v008 | v012 |
| --- | --- | --- | --- |
| Sensor address, seven bits | 0x3c | 0x3c | 0x36 |
| Transactions before the menu | 70 writes | 70 writes | 171 writes |
| Initial image dimensions | 1280 × 720 | 1280 × 720 | 1280 × 720 |
| Crop after synthetic frame completions | 960 × 720 | 960 × 720 | 960 × 720 |
| Photo output at this stage | 800 × 600 | 800 × 600 | 800 × 600 |
| Video output at this stage | 960 × 720 | 960 × 720 | 960 × 720 |

The wire monitor watches the pins for start, clock, acknowledgement, address, direction, byte count and stop. It retains no initialization tables. None of these startup sequences asked the sensor for its ID. Hackmera requires an independent positive identification before a driver can configure the sensor. The observations support a common 4:3 view from horizontal sample 160 through 1119 on both families. They do not establish the packing of the OV9732 RAW path or the dimensions of the final encoded files.

**The menu, the selected mode and a working image are three different milestones.** The experiment models timer A on interrupt 57 and the secondary timebase on 19. Without any frame interrupts the original still enters Photo or Video. Its initial 1280 × 720 size remains and the crop stays disabled. The test then changes only delivery of frame events. The image processor's interrupt 44 with end-of-frame bit 4 triggers the subsequent change in geometry. The frame events themselves carry no image. Seeing the correct dimensions alone cannot certify working optics, pixels, metering or the display.

### Screen reset and wake

A [bus monitor](../migration/display.py) follows reset, display identification and standard display commands in each of the three reference programs. It ignores vendor setup values, power and colour tables and actual image data. With either simulated screen, reset goes high, low and high before identification. Each guest selects 16-bit pixel data, exits sleep, enables the screen and addresses columns 24–103 and rows 0–159. In these tests the 9109 path also sends orientation value 0xd8 and repeats the window commands over the serial controller. The 9107 trace does not send that orientation command. This is a reason to keep the profiles separate.

A [public 80 × 160 GC9109 implementation](https://github.com/HotDisplay/luban-lite/blob/6135875f3fa7a5d66bf850e89bfde5c1cf69f526/application/baremetal/bootloader/lib/aic_spi_panel/spi_lcd_panel.c#L58) uses the same dimensions, address offsets and pixel format, with a different orientation. It leaves 120 ms after sleep exit. That implementation supports the interface choice. A reading of 9109 does not identify the glass, exact controller or acceptable analog voltages. No vendor initialization table is used in Hackmera.

The independent [display port](../port/gp/display.c) now starts from a powered, calibrated, sleeping model panel. It configures the wire format and orientation, waits for wake, transfers a complete first frame and only then enables the display. Each 120 ms interval crosses a full fine-counter wrap. Tests cover a stuck or discontinuous timer, loss of timer configuration, missing calibration, a mismatched panel, busy pins and interrupted transfers. Reset pulse generation, voltage settings, calibration, clock routing and physical timing from a cold board remain unqualified. The port deliberately does not set panel voltages.

### Following an image to the display and a shutter press to the encoder

The [preview model](../migration/preview.py) feeds a different numbered pattern into each available output of the scaler (the chip's image resize unit). The display test observes the middle row immediately before the guest requests rotation. Its 112 test pixels occupy columns 24 through 135. The original software supplies both side margins. We follow the destination of that rotation to the subsequent 25,600-byte display transfer. The runs using one frame event per five timer ticks see 21 or 22 distinct frames in order per case. This approximates the [measured event cadence on v008](CAPTURE.md) and is an assumption on the other two versions. The scaler output, rotation completion and transfer completions are simulated. No source artwork, audio or pictures are saved. The independent camera uses 106 × 80 with 27-pixel margins to stay close to the 4:3 image proportions.

In all three Photo cases the harness presses the physical shutter contact and releases it. With the second scaler's completion withheld, the camera sets up an 800 × 600 input, a 960 × 720 output and two addresses spaced 46,080 bytes apart. Once delivery resumes, the encoder receives one of those addresses, a 46,080-byte strip (32 rows in 4:2:0), 1,036,800 bytes of image data and the start command. This is the path **without a card**. The measurement agrees with Hackmera's 960 × 720 internal photos. The [measured card shot](VIDEO.md) has different geometry. This experiment stops at the encode request and does not emulate a saved JPEG.

In addition to the timers, the model uses interrupt 31 for the preview scaler, 32 for strip readiness and 56 for transfers. Status flags are simplified. They demonstrate one event sequence the original application accepts. They do not prove the actual hardware timing, frequency or buffer contents.

The guest receives idealized acknowledgements, completion flags and synthetic timing. Its sound, DMA, scaler and storage controllers are incomplete. In the original Photo trace, 14 of the 16 sampled image processor registers agree with a physical v008 preview, including the two parked output sizes. Offset 0x240 reads 0xc020 in the model and 0xc320 on the board. Offset 0x600 reads 0x110 and 0x10 respectively. A [related front-end driver](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/common/src/drv_l1_front.c) associates these areas with table validity and front-end control. The meaning and lifetime of these bits on the 2247 are still unconfirmed. Keep the stricter [receiver checks](CAPTURE.md) in place.

### Following a shutter press to a file on a card

The [card-backed test](../migration/virtual_card.py) uses a blank sparse FAT32 image with 61,071,360 sectors, then a second virtual card with DCIM, SPIDCIM, a single previous photo and matching file maps. The guest has access only to a memory-backed block interface. No personal data, hardware, existing filesystem or output image is needed. The test requires mkfs.fat and a system Python with Pillow.

For all six runs the unmodified programs set up 800 × 600 input, 1440 × 1080 output, alternating 69,120-byte strips, a total input length of 2,350,080 bytes and output capacity of 716,800 bytes. The last two values match the [physical capture](VIDEO.md). There is one important assumption. Reporting 1080 throughout setup produces only 2,332,800 input bytes in v008. Reporting 1088 extended rows during setup and 1080 after start reproduces the observed state. The earlier read has not been measured on a running camera.

The emulated encoder supplies a known striped JPEG scan after 34 strip events. The guest handles completion on interrupt 55, assembles the file, creates the directory entry, writes the sectors and resumes preview. The check reads back the two-cluster file, verifies its name and length and decodes the stripes with Pillow. The header, excluding three date fields in long headers, matches the Android app's existing photo-format hints. It is 1,424 bytes in v006 and v008 and 624 bytes in v012. This verifies those examples. It does not turn a JPEG into a reliable hardware identity.

The shutdown test holds and releases Power via the input register and follows the program until the card controller is disabled and the CPU remains at its terminal loop. Both new directories and the image were recorded in just one of the two FATs. See [conflicting file maps](STORAGE.md#conflicting-file-maps). The model cannot establish actual power removal or the origin of any particular user's card state.

## Testing the independent implementation

The [standalone rehearsal](MINIMAL.md#standalone-startup-rehearsal) begins with a simulated clock and card route setup. In the three original programs the low six group C direction bits were zero, the associated output bits were 0x3d and the attribute bits were 2 before the card clock request. The final change at 0xc0000108 set bits 21 and 22. In a separate virtual run with an answering card, C6 changed only after the initial card exchange. These observations constrain a hypothesis about the route. None proves the pin assignment electrically.

[The reset test](RESET.md) starts our own first stage from a simulated short load at vector zero and from a larger memory copy with control transferred directly to offset 60. Both paths use independent code. The emulator deliberately leaves the physical header absent. A match here concerns the handoff contract only. This experiment supplies no flashable package and leaves the physical camera unchanged.

Remaining evidence would come from a documented start sequence or passive observation of a board during startup. An independent way to restore a verified chip image would let us test actual power-up on a recoverable board. Retain the original header, installed software and per-unit data in private backups. Do not mix parts from several cameras.
