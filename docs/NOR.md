# Reading serial flash

On this board the internal software and the two internal photos live on a serial memory chip. Backing up the microSD card cannot reconstruct it. The Android migration helper has already read one installed image twice using a legacy system's page service. This subsystem is a separate, standalone controller driver written for the independent system. It never uses the legacy service.

## Boundaries

The reader requires exclusive access and code executing from RAM. It has three commands, read status (05), read identification (9F), and read data (03). It does not erase, program, enable writes, change protection or reset the chip. It rejects a chip that reports programming in progress or writes enabled, checks identification three times, and requires the 85 60 15 identification observed on one camera. The [Puya P25Q16H data sheet](https://www.puyasemi.com/download_path/%E6%95%B0%E6%8D%AE%E6%89%8B%E5%86%8C/Flash%20%E8%8A%AF%E7%89%87/P25Q16H_Datasheet_V2.1.pdf#page=49) lists this response. Its [read command](https://www.puyasemi.com/download_path/%E6%95%B0%E6%8D%AE%E6%89%8B%E5%86%8C/Flash%20%E8%8A%AF%E7%89%87/P25Q16H_Datasheet_V2.1.pdf#page=31) takes a three-byte address. [Multiple part numbers](https://spiflash.readthedocs.io/en/latest/vendors/puya.html) can share the same response. Identification alone never authorizes a firmware installation.

A [photographed board](STARTUP.md) carries a part associated with 85 20 15 in the third-party database. That identification is covered by the unsupported-chip test. An identical capacity does not qualify its controller behavior.

The 0xc0010000 interface comes from observing reads in a local v008 image. Each request transmits zero data bytes, drains a word at a time and has a finite poll budget. An incomplete read invalidates the session and clears the requested destination. A read from an inactive session or an invalid range fails before touching memory. The reader does not configure pin multiplexing or clocks, arbitrate access with another task, or reestablish execution from flash.

## Timing observations

An early experiment on one running v008 camera got zero on the first ID query and the previous identification on the subsequent status query. The [recording](../diagnostics/observed/v008-9109.json) also shows unsettled controller state (0x0100). Repeating with four different instruction schedules gave twelve consistent IDs and twelve zero status replies. All three sampled 256-byte pages in each pass matched the previous verified backup. Reading three pages including the checks took 186 to 663 timer ticks. No bytes from those pages are included in this repository.

The driver requires the measured running timer (control 0xa061), waits eight ticks after issuing a command and another three after requesting a single status or identification word. It checks for a finished, empty transfer at the end. The faster page loop avoids the additional per-word delay. Polling has a finite bound even if the timer stops. These are conservative choices based on the successful runs. The exact timing threshold is unknown. The final combined driver still needs hardware confirmation. The simulated peripheral reproduces the observed stale replies with a synthetic timing threshold and separately tests rollover and a stalled clock.

## Proposed independent layout

| Half-open byte range | Role |
|---|---|
| 000000–040000 | Startup and recovery code |
| 040000–0c0000 | First signed application bank |
| 0c0000–140000 | Second signed application bank |
| 140000–180000 | Reserved |
| 180000–1c0000 | First internal photo |
| 1c0000–200000 | Second internal photo |

These are proposed addresses for an independent image. The legacy layout differs. Do not copy this layout over installed software. Neither the boot verifier nor the photo library receives the other region's address range or any write functions from this adapter. An untried image cannot start through a read-only adapter, since the loader must first be able to record the attempt durably.

## Reproducible tests

Run `make nor-arm`. The ARM reader talks to a model which enforces the control registers, address range, read length and exact set of allowed instructions. Tests cover no ownership, absent and unstable parts, incompatible density, stuck status, busy and write-enabled parts, an interrupted second page, unaligned ranges, overflows and end-of-chip reads. A second set runs signed application selection, verified loading, fallback after damage, and retrieval of both internal photos through the register interface. All test data are synthetic.
