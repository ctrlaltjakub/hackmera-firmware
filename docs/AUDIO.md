# Microphone and speaker

The [GPCV2247F](https://www.generalplus.com/GPCV2247F-p1ZKL2-phLV7vWhLN5006SVpnSNproduct_detail) has a 16-bit microphone converter and a mono 16-bit speaker converter. One original recording from a legacy camera identifies its sound as 16,000 Hz, mono, signed 16-bit little-endian PCM. This is the sample format used by the independent camera system.

## Interface evidence

The DMA engine moves audio between memory and a peripheral while the processor can service the screen or the card. The channel layout matches a [related peripheral map](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/inc/drv_l1_sfr.h). Its converter addresses differ from those in the v008 interfaces. The following observations came from running local legacy audio operations against an offline model with 144 MHz selected. These are candidate settings, subject to physical qualification.

| Interface | Microphone | Speaker |
| --- | --- | --- |
| Peripheral | 0xc0200014 | 0xc00e0004 |
| Count for 512 samples | 256 words | 512 halfwords |
| Channel zero selector with extension bit set | 15 | 10 |
| Control request | 0x698d | 0x554d |
| Timing | divider field 0x48c | timer E, reload 0xf736, control 0x2060 |

## Measured rate

At 144 MHz the modeled playback division gives 36 MHz / 2250 = 16,000 Hz. The microphone uses a different clock. One owner's running v008 camera automatically recorded a short video using the original recording service. A temporary microSD diagnostic counted buffer handoffs without accessing sound samples. The saved AVI described 238 video frames and 112,000 microphone samples at nominally 16,000 Hz. The [seven timestamps](../diagnostics/observed/audio-9109.json) contain only relative times and configuration observations. The video stayed private.

Between the first and last handoff, the camera delivered 96,000 samples in 3,383,984 fine timer ticks. At 562,500 ticks/s that is 6.015972 seconds. The long intervals agree with the 144 MHz / 64 / 141 clock, approximately 15,957.45 Hz. Interpreting the samples directly at 16,000 Hz would shorten a minute of audio by about 160 ms relative to this camera's timer. This is a relative measurement on one board. It does not establish absolute oscillator accuracy or explain missing sound before the first or after the last complete legacy block.

Select `PCM_GP_144_DIV141` only for this qualified clock ratio. The [streaming converter](../runtime/microphone.c) produces 376 samples per 375 inputs, maintaining phase and history across blocks. A [windowed sinc filter](https://www.dsprelated.com/freebooks/pasp/Windowed_Sinc_Interpolation.html) uses 24 input samples and a mirrored integer coefficient table. The first and last samples extend the boundaries. The recorder drains the final 12 samples of lookahead before closing the file. Inputs already at 16,000 Hz use the unchanged path. Existing movies are never rewritten.

## Reservation and scheduling

The [port](../port/gp/audio.c) assumes exclusive control of DMA channel zero, a previously initialized audio circuit, a stable clock, an approved sample layout and a preconfigured interrupt route. It never powers an amplifier or adjusts microphone gain. The board masks the interrupt before setup and teardown. Each direction has exclusive use of a shared reservation from 0x580000 through 0x5821ff, separate from the two internal photo slots and the RAW window.

Two queued blocks of 512 samples keep the peripheral running. Six more blocks accommodate short media stalls. Each block has two independent 32-byte guards. The interrupt acknowledges completion and submits a prepared address. Only the foreground moves samples between the ring and the file or sound generator. The worker must check the service deadline on an independent clock even if no interrupt arrives. On a lost transfer it must finalize the movie as interrupted and quarantine the buffers. The driver never passes a partial or damaged block to the application. Loss of exclusive ownership prevents a reset of another device's channel.

Run `make microphone audio-arm video-arm`. The tests cover amplitude, packet splits, the seven observed times, both directions in four cache modes, delayed processing and a recording reopened in the gallery. The camera CPU model converts 96,000 inputs to 96,256 samples, an interval within 50 microseconds of the six measured gaps combined. The test data is a deterministic numeric pattern. The test clip uses low-amplitude test data. The independent transfers, interrupt timing, memory coherency, playback clock, sample order and analogue circuits have yet to be verified on a real Charmera.
