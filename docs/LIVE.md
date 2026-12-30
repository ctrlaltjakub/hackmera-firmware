# Live view and exposure

A settled frame means the current shutter and gain have actually reached the sensor. `runtime_raw` accepts a numbered 1280 × 720, 10-bit packed BGGR frame in Photo. It rejects duplicates and old frames, allows the counter to wrap, and never bases a new exposure request on a frame marked unsettled. The driver owns the timing and the original frame. No register is written by this module.

## Matching the photograph

The 960 × 720 central crop keeps 4:3 and leaves the side gutters on the 160 × 80 screen. White balance and the brightness curve are shared with the still developer. The live path works backwards from the LCD sample centres to select complete Bayer squares. This prevents a second rounding error from scaling through the intermediate 224 × 168 film processor. Each 2 × 2 tile contributes all four brightness samples to the final pixel.

On two private DNGs the mean absolute errors in brightness, in 8-bit levels, were 2.88 and 4.69 for quick sampling, 1.16 and 2.00 for normal and 0.84 and 1.42 for fine. Before alignment the normal path scored 3.02 and 5.35. The reference is an area average of full-resolution development, before film effects, LCD quantization and JPEG compression. These are example images, not a sensor calibration. Local comparison uses `build/meter --stdin` with a packed frame. No actual photographs are in this repository.

## Film simulations in the viewfinder

The LCD needs 106 × 80 picture pixels. For a simulation we first reduce 224 × 168 to 112 × 84 in place and apply the same film engine there. The unused RAW unpacking space preserves local colour variations lost when four neighbours share chroma. The viewfinder scales grain strength by the measured standard deviation left after averaging a 9 × 9 patch of each grain field on a uniform midtone. The still developer keeps the full recipe at capture resolution.

The reference for these tests is an area average of full 960 × 720 development quantized to the LCD format. The numbers below are mean absolute errors across red, green and blue on a 0 to 255 scale. Each cell shows the earlier preview followed by the smaller preview with colour correction at normal sampling.

| Recipe | Synthetic pattern | Local photo A | Local photo B |
|---|---:|---:|---:|
| Phone example | 6.97 → 5.43 | 3.64 → 2.43 | 4.59 → 3.33 |
| Colour with eight channel mixes | 10.32 → 8.61 | 5.02 → 3.61 | 7.23 → 5.63 |
| Grainy monochrome | 6.11 → 4.02 | 4.98 → 2.37 | 4.52 → 2.45 |

All nine cases also improved on quick and fine sampling. This is a small comparison. Local hue differences and fine detail can still diverge, especially with strong hue adjustments or very high contrast.

## Measured on one camera

A temporary extension on one v008 unit executed the new UI, metering, image development and warm screen transfer on the camera processor after normal services started. It generated a synthetic sunset in memory. All ten display buffer fingerprints, including the splash, menu, three sampling methods and a grainy monochrome setting, matched desktop and ARM emulation. The board test used an already running legacy system, not a cold boot.

| Sampling and treatment | RAW computation | LCD composition including effects | Full calculation and transfer |
|---|---:|---:|---:|
| Quick | 20.6 ms | 5.6 ms | 47.8–48.4 ms |
| Normal | 56.0–56.6 ms | 5.6 ms | 83.3–83.8 ms |
| Fine | 129.5–130.0 ms | 5.7–6.2 ms | 157.3 ms |
| Normal with original 224 × 168 grainy monochrome preview | 56.0 ms | 81.6–82.2 ms | 159.9 ms |

A second run on the same board checked the new preview. The same ten frame positions now included both monochrome and colour tests. All ten matched the host and emulator. Each treatment below was timed once.

| New preview | Composition | Full calculation and transfer |
|---|---:|---:|
| Quick, grainy monochrome | 28.1 ms | 70.3 ms |
| Normal, grainy monochrome | 28.1 ms | 106.8 ms |
| Quick, eight channel mixes | 39.4 ms | 81.7 ms |
| Normal, eight channel mixes | 39.3 ms | 117.5 ms |

The totals include about 2.3 ms for metering, 2.9 ms to draw the UI and 16.4–17.0 ms for the screen transfer. Measurement used timer D and a 100 Hz clock to resolve wraps. The test excluded sensor transfer, storage and other live work. Two passes do not establish sustainable live frame rates. No release hardware profile is authorized by these results.

## Exposure

Metering uses 2,700 pairs of green sites in the crop and extra weight in the middle half of each axis. Highlight counts include the entire crop. Clipping can bias the target down by up to four levels. A small fixed light source previously forced the shortest exposure even with a dark foreground. The mixed-light test includes a permanently white band taking up to 176 of 720 lines and verifies the dim subject remains visible. The algorithm adjusts by no more than one stop per settled frame even after rounding the shutter and gain to whole register steps, avoids reacting within a band around the target, and favours integration time before amplifying noise. With qualified timing it can align longer exposures to the lighting cycle at 50 or 60 Hz. Automatic flash requires three sustained readings and separate on and off thresholds. The synthetic timing fixtures are not a claim about a real sensor's line period.

The candidate SP140A plan uses page 1, line count, gain in sixteenths and an apply operation. The candidate OV9732 plan assumes the high exposure bits are already clear and the sensor is set for manual control. It expresses line time in sixteenths of a line. Sources for the register meanings include the [OpenIPC SP140A interface](https://github.com/OpenIPC/openingenic/blob/d65a4a84ee862ec9a9fe66efeb2e8339fe836f30/kernel/sensors/t23/sp140a/sp140a.c), [Kendryte OV9732 interface](https://github.com/kendryte/k230_sdk/blob/8854ba6e41c13c442430a55b2eead453ec63afdf/src/big/mpp/kernel/sensor/src/ov9732_drv.c) and [Charmera Toolkit measurements](https://github.com/daemond-dev/charmera-toolkit/blob/main/docs/15-OV9732-AE-WB-FLASH-PORT.md). These are different boards. Do not copy their startup tables or assume their clocks match. Physical exposure writes remain unqualified.

Run `make meter meter-arm runtime-arm` to test the algorithms, compiled ARM instruction counts, and complete camera integration with virtual hardware.

## Driving a streaming sensor

The [exposure controller](../port/gp/exposure.c) takes the three matching ID readings and the absence result from cold detection. The board must already own an initialized, settled stream. It must supply a qualified line period, frame length, gain and shutter limits, control delay, maximum age of a metered image and a way to reserve a complete write window at a frame boundary. Count every sensor frame, including frames skipped by the display. The counter of successfully copied RAW buffers alone is insufficient.

The driver takes two matching snapshots on entry. The SP140A path requires the sensor to be on page one with separate frame length control. It never switches pages. The OV9732 path requires the selected manual mode, zero unused high bits and whole lines of exposure. Both check frame length, current shutter and gain against the selected profile before accepting a new sample and again before a change. The two-wire driver has no general-purpose write command.

Only one change per measured frame is eligible, with a maximum factor of two in either direction. A missed window before the first byte leaves the previous exposure usable. Losing the window after a write, an unacknowledged byte or an unexpected value stops the controller. An incomplete change may already affect the sensor. Discard frames and reinitialize the stream before trusting them again. Successful writes alone do not certify a frame. Wait for the configured sensor delay and matching readback, then meter again.

Run `make exposure-arm`. The ARM test drives simulated pins for both devices and checks each address and byte against an independent model. It feeds back synthetic 10-bit frames under five lighting conditions, including a scene that stays dark even at maximum gain. It exercises counter rollover, late requests, changed modes, lost ownership, all four possible interrupted writes, and a sensor acknowledging a write it ignored. These timings are test inputs. Neither the port nor the initial mode assumptions are qualified for physical exposure writes. The virtual reset demo still uses fixed exposure.
