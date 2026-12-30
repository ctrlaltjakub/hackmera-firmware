# Minimal startup, update and report

Run `make minimal` in the firmware repository with the usual ARM compiler, Unicorn and Python cryptography dependencies. It runs locally with disposable keys, synthetic board data and no attached camera. Read `build/minimal.json` for the individual checkpoints. A run takes around a second on the development laptop.

The test uses the same reset vector and bank selector as the [camera model](RESET.md). It omits the camera interface, display, sensor and media processing. Neither test application can become a confirmed camera release. Keep all test artifacts off physical cards.

## Reading the result

| Last checkpoint | What is established |
| --- | --- |
| entry | Clock selector and watchdog mode were sampled twice. A stable, recognized pair permits the next step. |
| load | The two application copies are being checked. |
| selected | The selected copy passed identity, signature, second read and exact test body checks. A trial was marked attempted before dispatch. |
| ran | The selected ARM procedure returned. Its own result must equal the selected build number. |
| updating | The running build requested the second signed package. |
| staged | With result `ok`, the inactive copy passed readback. The build column identifies the program that requested the change. |
| skipped | The previous program could start, but the update request could not be fulfilled. |

For a successful trial, look for a later `ran` with both `build` and `returned` equal to 2. A separate case loses power just before the first instruction of build 2. The following start must choose build 1 without repeating the trial. A checksum on each 32-byte checkpoint lets the reader stop at the first incomplete record. It provides no authorization. The private key exists only in the process that makes the two test signatures.

The fast test starts with fresh RAM at either 0 or 60 and carries just the simulated bank contents into the next reset. The host can inspect progress in working memory at any instruction in this model. Real volatile memory cannot provide a crash report after loss of power.

## Independent card path

Run `make minimal-card` with dosfstools and mtools installed. Then run `python3 diagnostics/minimal/report.py build/mini-card.log` to see the last recorded step of each start. The log describes a deliberate interruption. The first start stages build 2. The second selects it and loses power before the first instruction. The third returns to build 1. `build/mini-card.json` contains the decoded history.

The [standalone card test](../diagnostics/minimal/card.c) starts a new ARM machine with uninitialized memory each time. The only test state retained between boots is the content of the virtual SD card. The same key and built-in build 1 are part of the virtual board assignment. The new signature and code arrive through a normal file on a FAT16 test volume. A test assignment can request the update only on a fresh card session with a blank log and an erased candidate area. The first log write consumes the session, even if the request remains set after a restart. Leaving the package in place cannot authorize another update.

The test runs the independent timer, SD controller, SD command driver, FatFs, signed bank selector and reporter. It assumes slot power, pin routing, working memory, card insertion and a running clock. No physical SD device, camera file or legacy driver is used. It has no internal program writer.

The card path requires an idle controller under exclusive control. On first entry it checks for an enabled controller, an active command, a pending write and unread response or data words. Each condition leaves even the interrupt settings alone. The tests replay the enable word measured on the owner's running camera and four simulated busy states on both controller channels. They also withhold all card replies. Each case leaves the card unchanged and runs only the built-in program. The timer check in the slot callback establishes timekeeping only. Card communication still has to succeed before the volume can be opened.

The 32 KiB preallocated report file binds the session to its disposable key. Sector 0 identifies the test, sectors 1–10 hold a compact copy of the proposed bank, and sectors 12–63 record a sequence of checksummed checkpoints. When staging, invalidate the old header, write and reread the content, then publish the new signed header last. Before a trial, persist its attempt marker, close the file, sync, reopen and read it back. Write and reread a separate checkpoint before entering the program. A new report never overwrites an earlier one. The reader skips torn sectors and reports the damage. A bad card, missing report space or mismatched session prevents a trial. If the previous program starts, an unfulfilled update request is still reported as skipped.

Only a complete final staging record in the same session and an untouched attempt sector allow a trial. A staging write can finish and still lose its report. After such an interruption the built-in program starts again. No byte of the candidate is erased on the card by this fallback. The disposable setup needs a new session to try another update. The two records protect against single interrupted or lost writes. They cannot detect a rollback of the entire card to an earlier state.

[Fault tests](../tests/mini_card.py) tear the entry, inactive program, header, stage report, attempt marker and final pre-dispatch record. They hold the same request active over five boots and check that build 2 runs once. They separately remove the attempt marker after a completed trial. They also reject a damaged signature and exercise full logs, wrong keys and card errors. An independent host program reads both test files after restart and checks the filesystem. An in-memory model with sector-level interruptions cannot establish a real card's internal power-loss behavior or the safety of a first installation.

## Single physical power-on

A temporary diagnostic used the owner's existing v008 SD extension interface on one SP140A unit. The same [clock and watchdog sampler](../port/arm7/sample.S), [ARM test bodies](../diagnostics/minimal/checks.S), update logic and report encoder ran there. The extension used the installed system's file services for four preallocated scratch files. Its stage contained a temporary test key and two matching signatures. It could only call the two routines compiled into the diagnostic. No file on the card could supply an entry address.

The first record consumed the one-use request. The test staged build 2, wrote the bank to the card, cleared the copy in memory, read the bank back and checked it. It then exercised a trial, wrote and reread the attempt marker and ran the selector again. With no confirmation the previous build was selected. Each step returned to the calling system. This was **one physical power-on**, with no changes to internal startup code.

| Time from diagnostic entry | Last completed step |
| --- | --- |
| 0 ms | Start |
| 230 ms | Build 1 returned and the test update was staged in memory |
| 380 ms | Card round trip and build 2 returned |
| 520 ms | Attempt marker round trip and build 1 returned again |

The camera's 100 Hz tick limits precision. The interval ends before saving the last report. It excludes the startup work done by the installed system. The [sanitized record](../diagnostics/observed/minimal-9109.json) gives all 14 checkpoints. The host checked the signed code, attempt marker and results after USB reconnection, restored the original SD module and verified all 78 original file digests. The private adapter, test credentials, card identifiers and personal data are excluded.

The standalone test actually enters its verified copy at a fixed address in emulated RAM. The first physical diagnostic used fixed, built-in copies of those two short routines, after checking the data. A [replay of startup](STARTUP.md) with the owner's executable showed that the installed extension runs after timer and sensor initialization. Neither experiment demonstrates power-on from a replacement flash image, register values before the installed software starts, or USB recovery after a failed first-stage write.

## Three physical power cycles

A [second run](../diagnostics/observed/minimal-restarts-9109.json) started the same v008 unit three times with the cable disconnected. It used the existing installed loader and card services. This time the two tiny signed test bodies were loaded into a fixed area of the private helper's own working memory and run there. Each had to match one of the two expected programs byte for byte, including the zero padding. The package could specify neither a destination nor an entry address.

| Physical power-on | What ran | Test time |
| --- | --- | --- |
| 1 | Build 1 returned. A separate signed test package was checked and staged on the card. | 230 ms |
| 2 | A one-use record was written and read back. The candidate from the card passed verification and build 2 returned. Its attempt was left unconfirmed. | 140 ms |
| 3 | The attempt marker was read back. Build 1 was selected and returned. | 140 ms |

The times are separate 100 Hz tick differences from entry to the last program result on each start. They exclude the last card write and the work done before the loader ran. A host check after reconnection validated the package, five reports, attempt marker, signatures and old file contents. All 78 files matched the backup. The disposable session had no internal flash writer. The first and third starts selecting build 1 refer to the tiny test application. The installed v008 system remained the startup program throughout.

The private adapter was replayed against the owner's known executable and a disposable virtual card first. The replay checked the executed instructions at the fixed destination, rejected execution from either embedded reference routine, verified normal return and exercised an additional startup after completion. Faults included a changed candidate, stale or mismatched requests and interrupted records. No runtime patch, arbitrary command channel, physical reset instruction or flash programming operation was needed.

These results demonstrate a removable development path and actual persistence of a signed trial across power cycles on one modified camera. They leave the first instructions on a bare board, the independent SD electrical setup, permanent confirmation of production firmware and recovery without a working installed system unverified.

## Returning from the reset destination

A narrower question is whether Hackmera can take control before any camera task, run the signed update logic, and hand control back to a known program. Three offline targets separate the calling convention, the reset timer and the hardware setup. All use throwaway signing keys. None creates a firmware installation file.

| Target | What it exercises |
| --- | --- |
| `make return-arm` | [Independent stack and working area](../diagnostics/minimal/return.S) at three addresses, including an entry with no usable inherited stack. All device registers are read-only. |
| `make pulsed-arm` | The same trial with a [bounded service routine](../diagnostics/minimal/checkin.S) for the existing reset timer. This is a separate build. |
| `make first-arm` | [First instructions](../diagnostics/minimal/first.S) on a synthetic board with an explicit continuation, 12-byte result and the measured early inputs. |

A private area holds the two banks, two fixed signed example programs, copy buffers, report and stack. Build 1 runs, stages build 2 and runs it once. With no confirmation the selector falls back to build 1. This entire sequence fits in **one power-on**. It tests bank selection in RAM. The card tests above cover persistence across independent starts.

The first four result bytes hold a tag, the number of successful launches, record count and final status. The next four hold FNV-1a of the consecutive 32-byte records. The last four cover the preceding eight bytes. The two sampled clock values give distinguishable results.

| Sampled clock | Successful result in memory order |
| --- | --- |
| 0x8c1d, early | `48030e009e5b8dd3f9342036` |
| 0x8f1d, after card setup | `48030e006e2edfeccd7bc8bf` |

These fingerprints check consistency. They provide no authentication, crash recovery or proof of timing. The test applications still need valid signatures and exact matching contents. A later collector must copy the result before power is lost.

The timer service checks the measured mode. A stalled loop with no function calls gets no service. The ARM entry counter also limits work that keeps calling functions to 131,072 entries. The standalone tests check for a change in mode and exhaustion of that budget. Counts between services in an emulator cannot establish elapsed time on the camera. The uninstrumented trial took 47 ticks on the already running camera, approximately 470 ms at its 100 Hz tick rate. This measurement excludes startup.

## A signed recovery test file

`make rescue-arm` runs the [read-only startup experiment](../diagnostics/minimal/rescue.c) in an isolated ARM model. It has no internal programming interface. Only the card can supply the second test signature. A second program must match the fixed 32-byte test body and pass normal update verification before it can run. Both trial banks are temporary.

The [fixture](../tests/rescue_arm.py) creates a 512-byte file with a signed test header, the one allowed program, a marker, a random challenge and a consistency check. The challenge affects the returned summary. The model changes the card alone and requires two different predicted results from an identical startup image. The random bytes identify the read and confer no authority to execute code.

The reader uses one data line at a nominal 400 kHz. During recovery discovery it checks the first partition and a FAT32 volume with 512-byte sectors and 64 sectors per cluster. It only accepts a complete root directory in the first root cluster and a single exact short-name entry. It reads one data sector and follows no file chain. These limits apply to this experiment alone. They leave the general card driver and normal storage formats unchanged.

The read-only build rejects transmit commands and omits the write callback. Individual commands and the entire session have separate bounds. The diagnostic uses a dedicated polling timer and checks for an occupied controller before taking ownership. The returned status distinguishes a skipped trial, an unreadable card, a rejected signature and a successful trial. A later collector is still needed to preserve that result across power loss. A real operating system repair would additionally require a trusted full recovery package, a safe way to apply it and a boot path that survives interruptions.

The [physical result on one unit](STARTUP.md#physical-recovery-file-read) matches the response predicted for the private card file. The emulator tests additionally cover a stalled timer, an unusually slow read, an occupied slot, damaged or oversized data, a bad signature and failure to receive a card reply.

## Running a complete test from the card

`make bundle-arm` runs the [card program loader](../diagnostics/minimal/bundle.c) in an ARM model. The first 132 bytes match the power-on experiment. The new code after that point can change the test program by replacing a single file in a simulated camera. It needs no menu, display, camera application, filesystem service or later report collector. It has no internal programming interface. **Only the smaller read-only experiment above has run on the camera.**

The runner generates two different signed programs with one disposable test key. The first uses the original returning experiment. The second clears its private stack and reconstructs the selection state before each launch. The two RAM banks, previous checkpoints, guard bytes and bounded safety timer counter survive. Both exercises expect build 1, trial 2 and automatic return to 1. This is a program restart in RAM. It does not reset the processor or cycle power.

The unassigned binary refuses to start the card. The assigned model accepts the measured early clock, watchdog and power inputs and one synthetic hardware profile. The profile uses a fixed 28 KiB program area and a fixed destination in RAM. The file cannot select a destination. The program itself runs with full processor privileges, so only reviewed test programs may be signed. No signing key is saved.

### Three visits to the card

The [reader](../diagnostics/minimal/rescue.c) requires the observed 32 GB test layout and a preallocated 32 KiB file in the root. The root and file must each fit in one cluster. Both allocation tables must show clean status and matching ends for those two chains. These checks do not detect every possible alias elsewhere on the card. A complete offline filesystem check is still necessary before a physical trial.

1. Read the header, two unused report sectors and program. Release the card and verify the full signed program before reserving a launch.
2. Check the same card identity, volume, file location, header and markers. Replace sector 62 with a claim, wait for the card, and read it back. Release the card and verify the program in RAM again. Only now can the candidate run. A claim alone cannot tell whether its first instruction executed.
3. On a valid return, check the claim and unused final sector again. Save the 14 records to sector 63 and verify the result. A subsequent boot skips the used file. A torn claim or missing result never authorizes a retry. The mechanism assumes that a synced, reread sector survives loss of power. It cannot catch a card reverting to an older copy of both sectors.

For saved test artifacts, run `python3 diagnostics/minimal/bundle_report.py ORIGINAL RESULT`. Keep the original on the trusted host. The [reader](../diagnostics/minimal/bundle_report.py) verifies its signature and compares the returned program, claim, result and all 14 expected records. Exit code 0 means the records match, 1 means no confirmed return, and 2 means invalid input. A complete report is evidence for this lab experiment. The camera has no private key to authenticate the report.

The [formatted-volume check](../tests/bundle_volume.py) tests both programs on a sparse 61,063,168-sector FAT32 partition with the observed layout. Only two sectors of the test file may change. The host independently reads the result and an unrelated file, runs a filesystem check and starts a fresh CPU with the used file. Additional [failure cases](../tests/bundle_arm.py) stop the CPU immediately before entry and during each of the three launches. Changed media, unassigned keys, bad signatures, delayed writes, late data errors, stalled storage and 4,080 report mutations are covered.

For this SDHC test, a simulated 240 ms programming interval exposed an early release of the slot under the old 26 ms command budget. The new variant reserves 360 ms for a write and allows 150 ms for a read, within a 2.2 second budget per visit. The [SD Association physical specification, section 4.6.2.2](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver6.00.pdf#page=96) allows 250 ms of busy time for an SDHC write. These are polling budgets. They cannot establish actual watchdog timing or electrical behavior. A permanently busy controller still ends the attempt without another write.

## From a signed file to independent startup

Run `make card-startup` and inspect the results with `python3 diagnostics/minimal/report.py build/battery.log` and `python3 diagnostics/minimal/report.py build/chain.log`. These [two ARM tests](../tests/chain.py) begin at the same 132-byte reset destination as the read-only camera experiment. They use a different second step. The simulated files use disposable keys. They cannot run on the camera. There is no physical installer or internal memory writer in this test.

The [fixture](../tests/chain_volume.py) creates a disposable 32 GB card model. One 64 KiB file contains a signed startup program. Its two 32 KiB clusters are deliberately placed far apart. A second file contains the signed test update and a third is a preallocated journal. The startup program and test update have separate, temporary verification keys. Keys, link identities and the request to run the test are absent from the executables on disk.

1. With the cable absent, the loader checks the early board state, both allocation tables, card identity, volume and the two cluster addresses. It reads the 64,000-byte signed body into a fixed region in upper memory and verifies it.
2. On the next card visit it checks the file and card identity again. Only sector 126 of the test file may be written. The loader marks it used, waits for completion and checks the result. A missing file, a changed card, a torn marker or an already claimed file skips the trial. A claim proves that the launch was reserved. It cannot prove execution.
3. With the card released, the loader verifies the copy in memory a second time and enters it at 0x130000. The original low instructions stay in place. The independent program establishes its own stacks, clears its temporary state, mounts the same card and executes the signed trial. Software restarts branch back to 0x130000. No program address comes from a field in a card file.
4. The journal must describe six checkpoints on the first start and four on each later start. The test checks the three returned builds, validates the filesystem with host tools, compares the update and an unrelated file byte for byte and repeats power-on with the used file. The loader skips it without another card write.

A first measurement found 26 writes to the directory and three to the free-space summary during one run. FatFs updated file times on each write and synchronized the summary even though the file size never changed. The new [journal path](../diagnostics/minimal/card.c) resolves each position through a read, grants a single write to that exact data sector, synchronizes it and reads it back through the file. The loader checks the one-cluster journal on both visits and passes its location, card ID and volume serial to the next stage. Each restart checks those values. An absent, duplicate, short, moved or overlapping journal prevents the claim. A changed serial or damaged handoff prevents journal and USB activity. The complete model run now issues one claim plus 26 journal writes with no filesystem metadata writes. The camera application can still change its own files after control returns.

The larger file takes 69 more single-sector reads. With the file in the final root sector, the modeled read took 2.24 seconds and exceeded the original 2.2 second budget. Only the initial fetch now gets 3.2 seconds. The claim still has 2.2 seconds. Doubling the modeled time per poll stops the fetch before the first write. This is a timing regression test, not a physical speed measurement.

A private test also reconstructed both allocation tables from a repaired card and repopulated it with the original 78 files. It regenerated directory entries and used a placeholder for one directory. All file digests matched before and after the battery run. Both tables matched their original bytes after removal of the test files. A separate local run used a read-only copy of all allocated clusters, the actual directories and both maps. The same content, table and filesystem checks passed before and after the battery test. No files or maps from the owner’s card are part of the repository.

A final private rehearsal shared the same local card copy across the installed application’s handoff, the independent battery run, later receipt collection and cleanup. The guest checked the expected input, offered the transfer once, returned to the installed application after the three launches and collected the expected summary without another offer. The model supplied the intended program between power cycles. The actual updater ran separately on simulated chip contents, including a return to the original build. The shared-card test cannot reproduce a power failure in that updater.

### Checking the complete result

Run `python3 diagnostics/minimal/chain_report.py build/battery.ref build/battery.log` or use the matching `chain.ref` and `chain.log` for USB. Keep the 69-byte reference from the host with the right test. It records the mode, public key and digest of the original signed update. The checker verifies the signature, exact update, attempt markers, all 14 consecutive report sectors and empty space. A changed card report cannot prove which device produced it. A complete journal alone cannot prove a return to the parent.

The ordinary report reader remains useful for finding the last readable checkpoint. The final snapshot of each run repeats earlier records, so just three sectors can reconstruct all three runs. Only the strict checker requires every sector to survive.

The [interruption test](../tests/chain_cuts.py) uses the 27 sector writes captured during each ARM run. It considers 513 byte boundaries per write, including both endpoints. Identical journal states have the same verdict. Only the complete journal is accepted across all 13,851 positions per mode. It boots again for each distinct outcome of the claim and halfway through and after each of the 26 journal writes. If the claim still has its exact initial bytes, the original code has not entered the test program and remains eligible. All other claim states skip the launch. This assumes each earlier write survived and the current write preserved a prefix. A card that loses earlier sectors or changes neighboring sectors falls outside the test.

### Timing the card checks

Run `make measured-startup`, then `python3 diagnostics/minimal/measured.py build/measured.ref build/measured.log`. This separate battery target adds 28 bytes at offset 480 of each checkpoint. It saves the power input on entry and at the checkpoint, a successful read count, and three samples of the local timer. The samples mark the start and end of mounting the card and the time just before saving the checkpoint. They restart at each entry. Counts exclude the loader and the direct volume identity check. The stage issues no extra writes.

The clock is sampled while polling. A gap over one counter wrap (about 116.5 ms at the modeled rate) can undercount elapsed time. The reported intervals exclude the loader and the initial timer test. Simulated microseconds depend on the register model. They cannot predict physical timings. The [decoder](../diagnostics/minimal/measured.py) checks each complete sector, its expected records and the consistency of the timing fields before reconstructing the ordinary journal for signature and content verification. A valid partial trace is diagnostic evidence only. It never passes the complete check.

### Battery-only run

The [battery stage](../diagnostics/minimal/battery.c) contains no USB driver. The test leaves the USB controller unmapped. The stage uses the inherited 0x8c1d clock throughout. The original power-on gate requires 0x21. Later the camera has reported 0x20 on battery. Replaying this change used to stop before the first launch. The child now admits both unplugged readings, checks for USB power while using the card and refuses other values. It requires the expected application result, exact journal position, closed storage and a stopped timer before either restart. The first restart tries build 2. The second returns to build 1 because the trial was never confirmed. These are restarts of the signed program in RAM. The internal camera software is unchanged.

After a clean third start the stage restores the slot configuration and pin settings. The parent takes back its own saved stack and returns a 12-byte summary to the original continuation. Its first word identifies the completed sequence, the second is the next journal sector and the third covers the final four records. The test checks the full journal independently. A separate refusal path allows a cleanly mounted volume with conflicting maps or a dirty flag to return a failure (0x14d), attempt number and reason. This requires an unused journal on that start, no pending writes, successful unmount, a released card and a stopped timer. Other failures stop the program. Recovery then depends on a new power-on, a durable claim and working startup hardware.

### Physical card startup

One SP140A / 9109 camera started a separately signed battery test with its private loader. The existing updater, application and USB disk service are still installed. The independent program ran before the application. This experiment wrote only inside two preallocated test files. It could not install a new program in internal flash.

* On the first attempt the loader's claim survived, but the journal stayed empty. A later receipt checked all 1,478,656 installed program and resource bytes. The two FAT32 allocation tables disagreed about cluster 825, formerly occupied by the card module’s log. Injecting that single difference into the corrected card model reproduced the claim without any checkpoints. This supports a cause for the initial refusal. The card did not record the failing instruction. The revised refusal path above is tested with this mismatch and a failed timer release.
* With matching maps and the old log writer parked, the next run left the exact signed update, attempt marker and first **10 of 14** expected checkpoints. The first six cover build 1 and staging. The next four show a software restart into build 2 and its return. The four expected fallback sectors were empty. The screen stayed dark on battery and the menu appeared briefly when USB power returned. These results establish independent card writes and a RAM restart on this unit. They do not prove a successful fallback, handback or independent USB start.

* A new [timed run](../diagnostics/observed/card-startup-9109.json) completed all 14 checkpoints, including software restarts into build 2 and fallback build 1, on that camera. The complete journal checker verified the signed test update and both markers. The key input was high at entry and low by the first checkpoint. Two complete allocation maps of 7,453 sectors each took about 23.8 seconds per start, 71.4 seconds total. The [ready-word path](../port/gp/slot.c) avoids creating a timer deadline when data is already available. It still checks for errors on the very same status read. The simulated first revision required 265 time samples for two immediately available sectors. This one requires nine. There is no captured time for the preceding physical run, so the exact reason it ended after ten records remains unconfirmed.
* The menu appeared only after plugging in USB. The original software [checks Power late](STARTUP.md#power-after-the-test-program-returns). The final checkpoint precedes the final unmount and handback, so the journal alone cannot prove those steps or identify the source of the dark screen.

After each run the host recovered the pre-test files and checked their contents. The corrected, unmounted card passed a filesystem check.

### USB run

The USB variant starts with the same battery indication. It waits up to ten modeled seconds for a cable after saving the first report and closing the card. Only the simulated board has the required test identity and controller settings. The client requests two restarts. The three reports over USB must agree with the 14 card records. The Android debug client exercises the same path through local process pipes. Missing USB power and a stalled clock both leave the first report intact without writing a USB register. This variant does not return to a menu.

These tests do not establish physical fast card transfers, retention after power loss, USB electrical operation or the ability to restart the processor from a cable. The loader deliberately accepts one card layout. A complete filesystem check is still required to exclude unrelated files sharing its space. The broader storage tests are separate.

## USB control of a warm trial on one camera

A temporary card module ran the signed test in private working memory while the existing v008 software owned the USB drive. Each start created a fresh worker stack and selection state. Only the two test banks persisted between starts within a group of three. A USB request selected the next cycle, small follow-up requests advanced it and the host read back every checkpoint. No transfer supplied code or an address. This path cannot reset the board, test power loss, replace a live program or update internal memory.

One SP140A camera [returned 1 → 2 → 1 four times](../diagnostics/observed/usb-trial-9109.json) during a single connection. The first three launches took 602, 355 and 354 ms including host polling. All four sets of raw reports agreed byte for byte. The host checked the trial flag, return value, warm clock and watchdog in all 56 records. The elapsed times are from the host, separate from the 100 Hz device counter.

* Runs 4–6 paused partway through while the host closed and reopened its USB handle. The first poll of run 5 also exposed a host bug. The button tester restricted request 0x72 to four input banks. The separate RUN1 client now checks a cycle number in the range 0–11. The original button limit is unchanged.
* Runs 7–9 coincided with direct reads of the restored 64 KiB card module. Each read matched the backup. The drive reported no additional writes during this group.
* The host discarded a start reply on run 10, the last progress reply on run 11 and a report reply on run 12. It reopened the handle and queried the same cycle. All three completed exactly once. The cable and camera power remained connected.
* The host closed the temporary service, verified every one of the 78 original files and unmounted the camera. The filesystem passed its check. The temporary service expires and does not reload at the next power-on.

Run `make warm-arm` to exercise the [cooperative worker](../diagnostics/minimal/warm.c) with no legacy system or device attached. Only the worker subroutines use the [bounded suspension point](../diagnostics/minimal/warm.S). The host can discard its stack between steps. Its stack and the worker stack are separate. A 48-entry budget bounds the number of instrumented calls between replies. It is not a time bound for a single call. The replay compares each group with the recorded checksums. The private adapter used the same worker protocol. The replay adds checks for a damaged saved stack and repeated start numbers.

The [Linux reader](../diagnostics/minimal/warm.py) requires a temporary RUN1 session already active, its private setup file, an exact USB device path and a one-based cycle number. Rereading a completed cycle never starts the next cycle. An old cycle cannot supersede a newer one. Session numbers prevent mix-ups on a trusted cable. They do not authenticate the host. The private device adapter and setup file are excluded.

After the [USB state measurements](USB.md#observed-usb-states) a separate temporary session ran the same three builds again. The 14 records matched the first sequence byte for byte. The temporary service was closed, all 78 card files matched the backup and the unmounted card passed a filesystem check. The total is now 15 warm launches and 70 records across the two trial sessions. All used the working camera USB stack.

## USB restart in the startup lab

`make minimal-usb` runs the [control-only test](../tests/mini_usb.py) on one ARM CPU with a single persistent USB controller, card and working memory. It supplies test-only USB IDs, a random session ID and a disposable ticket in simulated RAM. There is no identity in the image on disk. A desktop [reader](../diagnostics/minimal/control.py) requests two restarts. The Android development client can drive the same guest over the optional `--android` test pipes. The host checks both the new boot count and the actual program result. Receiving an acknowledgement alone cannot show that the restart succeeded.

The [USB variant](../diagnostics/minimal/restart.c) accepts commands only after the startup work ends. The card must be closed, synchronized, checked ready and the owned controller disabled. No USB disk is exposed. With an idle link the test program returns its checkpoint history. The only other test operation requests one restart for this exact session, boot and next log sector. It cannot supply an address, code or a new program. A new setup, bus reset, timeout or lost cable cancels a pending restart. The ARM program checks the acknowledgement, releases its own polling timer and branches to the vector at zero. The startup code resets its stacks and clears temporary memory. The session, USB address and configuration remain valid across this software restart. Card initialization and selection of the next program must run again.

Each session allows up to six deliberate restarts. The command window is 30 seconds of modeled time per boot. An absent, busy or unverified card, inadequate log space, failed startup or stalled timer cannot authorize another start. The simulation includes one seven-start run, all 40 incomplete restart payload lengths, old tickets, changed power state, late acknowledgement, interrupted storage and timer shutdown failures. The separate warm trial can restart only its test application.

The Android development client can ask for its next report while the camera is still loading a program. The old controller check treated that request as a second owner and stopped after the trial. The [overlap test](../tests/virtual_attach.py) delivers a request during program execution. On re-entry to an owned link the USB worker waits for the card to close, then answers only a report request that was already waiting. An early restart with a valid ticket and an early configuration change are refused. A simultaneous bus reset wins. Pending data completions and unrelated work still prevent resuming the controller. First attachment still requires an idle controller.

The signed-card Android test now acknowledges each restart while the new program is running. It receives the next read from the Kotlin client at this point, queues the actual request in the virtual controller and checks the reply after storage closes. This controls the order of events. It does not measure phone timeouts or establish which events physical hardware retains.

A timing test holds the connection idle for 29.95 seconds and delivers the final acknowledgement at about 30.02 seconds. This used to start the next build because the program checked time only before polling the controller. It now rechecks at the point of restart. During a valid wait the program services the watchdog after completed foreground polls at intervals of at least 100 ms. Time spent waiting never extends the original deadline. A stalled clock or a failed card cannot keep the session alive.

The test assumes a powered USB peripheral already in device mode, correct clocks and working address latching. It models register events and the software restart itself. It cannot prove cold power-on, computer enumeration, watchdog timing, electrical disconnection or a restart on a physical camera. The real-camera experiments above did not use this command. No reset operation was added to the disk, remote or webcam profiles.

### Lab wire format

All integers are little endian. Vendor requests use value 1 and index 0x484d. The product string is `Hackmera startup lab` and there is one vendor-specific interface with no additional endpoints. The session file supplied by the test fixture contains HML1, two 16-bit USB IDs, eight random session bytes, sixteen random ticket bytes and a 32-bit fingerprint. Keep it private. The ticket is a local mix-up guard on a trusted test cable. It provides no protection from an observer on that cable. Never use the fixture to authorize installation or recovery.

| Transfer | Data |
| --- | --- |
| Read 0xc0/0x6a, request 256 bytes | HMS1, session ID, 32-bit restart count and next log sector, one byte each for record count, result, restart availability and zero, then 32-byte records and a fingerprint |
| Write 0x40/0x6b, exactly 40 bytes | HMRB, session ID, matching restart count and sector, ticket and fingerprint |
| Read again after restart | Same session, restart count incremented by one and the returned build from the new log. The host must never repeat an unconfirmed write automatically. |

Each fingerprint uses the existing 32-bit checkpoint calculation over all preceding bytes. The two reports, the session file and commands are entirely synthetic in the automated tests.

## Standalone startup rehearsal

Run `make standalone` and then `python3 diagnostics/minimal/report.py build/standalone.log`. This builds the independent ARM program and starts it at the assumed processor handoff. No Kodak files, legacy services, physical USB devices or host block devices participate. The executable on disk has no board assignment, update request, working trust key or USB identity. Treat it as a laboratory build only. A copy on a camera card cannot install or run it.

The [power-on model](../tests/standalone.py) starts with dirty working memory, an existing oscillator selection, a powered card and the timer and card clock gates closed. At zero the ARM vector leads to offset 60, sets up stacks, samples the inherited clock and watchdog and clears working storage. The test assignment allows the [early board setup](../diagnostics/minimal/early.c) to run. The program opens the controller, mounts the card, compares the two allocation tables and reads the test package. The model enforces ordering and checks that unrelated bits retain their input values.

| Start | Entry | Expected result |
| --- | --- | --- |
| 1 | ARM vector, idle timer and slot | Build 1 runs and stages the signed test package. |
| 2 | USB request, software branch to vector | Build 2 runs once. No confirmation is issued. |
| 3 | USB request, software branch to vector | The prior attempt prevents another trial. Build 1 runs. |
| 4 | New CPU, new RAM, larger initial copy, direct entry at 60 | Only the card persists. Build 1 runs again. |

The saved log contains the first three starts on one connection. The test checks the fourth separately against a host readback. The USB control-only profile is isolated from normal camera use. No computer, phone or firmware update can force a restart on a stock camera using this test protocol.

### Controller setup and re-entry

A second fixture in `make standalone` starts with a powered, idle USB controller before identification. It supplies test-only values in RAM. The [setup code](../diagnostics/minimal/attach.c) checks for another owner, bounds the wait for each operation and reads back six dummy settings. A host reset must arrive before the first setup request. A later software restart must find a previously established link with valid port states and no unhandled events. The program leaves the controller setup alone on these restarts. A new USB bus reset repeats only the endpoint setup.

[The tests](../tests/virtual_attach.py) cover transient and sustained ready indications, a failed readback, controller timeouts, an early packet, lost power, an absent card, a lost port during re-entry and [real observations with the drive active](USB.md#observed-usb-states). The Android test that drives the standalone model now exercises this path. The earlier, already connected fixture remains in the suite.

Neither the synthetic setup nor its dummy profile may be run against real USB hardware. The test assumes working power, pin routing, clocks, address latching and an isolated controller. It does not derive electrical settings from the samples.

### What the model checks

- The virtual card has 61,071,360 sectors, a partition starting at 8,192 and 32 KiB clusters. Its formatted FAT32 volume and test data are synthetic. A sparse temporary file contains the volume. The host checks both test files with mtools and the volume with `fsck.fat -n`. The guest may change only the preallocated test area, its directory entry and the free-space hint.
- The initial full-size scan went 14,964 sector reads between watchdog services. The minimal driver now checks in after each 64 completed reads, with additional checkpoints at successful commits. Stalling after 63 or 71 reads cannot earn credit for the incomplete operation. These are counts of completed operations. They do not measure a hardware timeout.
- The entry record preserves the inherited selector value. The running self-test checks the value expected after setup. Reverting the clock before the first instruction of the test application causes a self-test failure in RAM and stops further card commands.
- A clock mismatch, enabled cache, occupied transfer channel, missing modeled power, conflicting contact, partial route, failed clock readback or busy card controller stops this model before any card command.

### Linking the reset sequence to the larger model

The independent model now shares the [eight hardware writes](../port/arm7/initial.inc) with the returning program. `make standalone` compares the linked instructions byte for byte and tests a separate path from early card setup through two USB restarts. On the observed 0x8c1d profile it requires idle channels before issuing reset. It assumes reset requests clear by themselves and rejects both stuck requests and an occupied channel. The model skips this sequence on USB re-entry. No SD or USB controller was driven by the physical RAM trial.

At the modeled rate a 16-bit timer wrap takes 116.5 ms. The timer check now splits that interval into eight phases, allowing one service per completed phase before wrap. Freezing before the first or just after the third prevents any more services. The same bounded entry counter used on the returning test covers the signature library in the standalone model. The card driver and USB loop do not inherit that counter.

### Assumptions that still require evidence

The [startup traces](STARTUP.md) show that the original software configures six adjacent contacts before the card starts. The candidate model associates those contacts and two route bits with the card. The clock labels come from a related controller. The model can check the consequences of those hypotheses, but it cannot validate its own wiring. An [early physical observation](STARTUP.md#an-early-observation-on-physical-v008-hardware) constrained the clock, watchdog mode, gate word, power input and initial copy on one unit. It exposed a clock mismatch in the earlier model. The replay now includes a direct boot and the two software restarts with that early clock and gate state. A subsequent observation matched the six masked contact settings and route bits after card mount. Physical routing, power rails, clock mapping, initial cache and transfer state, watchdog timeout, USB electrical startup and the exact processor handoff remain unverified.

An original or modified camera with a working card loader can exercise the two signed test programs, as described above. Replacing the very first startup code has a different failure mode. If it never reaches the card reader or USB code, neither service can receive a repair command. A verified private chip image preserves the data. A separately proven way to put it back on the board is still needed for a recoverable first power-on experiment.
