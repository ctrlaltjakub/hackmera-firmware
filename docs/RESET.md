# Reset and button replay

Run `make machine-arm` to build two ARM7TDMI programs and run them together. The [handoff model](../tests/virtual_handoff.py) starts in ARM supervisor mode with interrupts masked. Registers and unused RAM contain nonzero patterns. One case places only the first stage in RAM and begins at address zero. Another loads a larger region and begins at address 60. In both cases the independent program performs its own verified application load. Incidental copies of program bytes in RAM have no authority.

The model provides working RAM, clocks, a powered and calibrated sleeping screen with its serial interface configured, a running sensor control bus and an artificial board identity. It assumes a low vector mapping. See the [startup investigation](STARTUP.md) for what we know about the steps before that handoff. These files are **emulator programs only**. Never put either on a camera card.

The stage built on disk has an intentionally blank 44-byte test record. At test time the runner inserts a synthetic board tuple and a one-time public key into an in-memory copy of that stage. The first stage rejects an absent assignment, a wrong expected panel, a zero key or an erased key before servicing the watchdog. The application consumes the checked handoff, including the verified sensor, panel and flash capacity. Neither stage has a special memory-mapped test device supplying these values. Losing the assignment is a stop condition. This is still a lab-only program with no real boot header or hardware qualification.

## Sequence

1. [The vector table](../port/arm7/reset.S) masks interrupts and calls a [stackless routine](../port/arm7/sample.S) to read the clock and watchdog twice. No register is written on either peripheral. Inconsistent or unsupported values stop the test before the first watchdog service. The same routine runs in the [minimal startup test](MINIMAL.md). The reset code sets private stacks for interrupts and supervisor mode and initializes the first stage. Unexpected exceptions stop execution without touching storage.
2. The simulated board reads and checks three complete panel replies, reads a sensor identity over the two-wire pins and opens the read-only serial flash controller. The special identity and one-time public key are synthetic test inputs. No physical board is approved by this build.
3. [The first stage](../boot/enter.c) checks the marked banks, verifies the signed application, then checks the copy loaded into RAM. It transfers control only to the fixed, aligned entry point. The test generates its key in memory and signs the actual compiled code. No release key or redistributable firmware image is created.
4. The [application entry](../port/arm7/start.S) initializes its own stack and static storage before entering the camera runtime. [The timer port](../port/gp/tick.c) starts the fine counter in the first stage, then the 100 Hz interrupt in the application. The emulator derives the interrupt period from the programmed divider and reload. Each interrupt uses the ARM vector at 0x18. The harness checks the return address, status word, registers, stack and tick acknowledgement on every return.
5. The four recorded switch levels are replayed at their measured times. The arrows move the selection to Settings and back to Photo. Play opens Photo. The program uses the [sensor receiver](CAPTURE.md) to acquire a preview. The shutter requests a separate transfer through the same registers and creates exactly one JPEG from that synthetic packed 1280 × 720 frame. Another Play press opens the saved picture. The screen, live preview, development, JPEG encoder, two-slot storage, playback decoder and UI all run in the ARM image.
6. Pillow decodes the saved JPEG independently and checks scene orientation, channel changes and centre-crop consistency with both displayed images. `build/reset.png` contains the splash, two menu states, viewfinder, playback and an independent decode. `build/reset.jpg` is the synthetic internal-slot photograph.

A later exposure deliberately misses part of the transfer. The program discards the frame, quarantines its memory and returns to the menu. Play can still open and close the gallery. The previous picture must be byte-for-byte unchanged.

Additional runs reject wrong sensor, screen or flash identities, a damaged signature, an altered program, a mismatch between verification and loading, and a torn confirmation record. A previously attempted but unconfirmed bank must yield to the known good one. If the selected copy changes during loading, the first stage clears the destination in RAM and checks the other bank. It makes one more attempt only with a confirmed, compatible build. The tests corrupt the second read with and without a working alternative, then check every byte of the restored image or cleared memory. This test never marks a new physical bank healthy.

## Watchdog

The [safety timer service](../port/gp/watchdog.c) recognizes only the mode observed on one board. The modeled first stage services it after board checks and after each 32 KiB of successful read progress. The application services it during startup, then after ten or more new ticks and a completed pass through the main loop. Interrupts and wait loops cannot keep it alive alone. A disabled or changed mode stops this model. The driver never enables, disables or reconfigures the timer. The actual timeout, longest processing delay and physical reset behavior still need measurement.

## Timebase

The clock selector on the observed unit was 29. At 144 MHz the divide-by-256 setting advances a counter at 562,500 ticks/s. A separate local trace of the timer port during startup, initialization for 100 Hz, and a single interrupt showed the following bus behaviour.

- Timer D uses a zero reload and starts with 0x2061. After the first wrap, the value measured on the camera is 0xa061. The first stage waits for a consistent wrap before probing the sensor or reading flash.
- Timer A reloads at 59,911, counting 5,625 steps before wrapping. Bit 7 in the upper interrupt mask routes this source when clear. The handler writes a one to the pending bit and checks that it cleared. Fast interrupts remain masked.
- The system only enables this source after preparing the interrupt stack, target and vector. A stopped timebase, unexpected source, failed acknowledgement or missing interrupt ends the run without another media operation. The tests inject each of these faults. A physically stuck CPU would also require an independent watchdog.

The [shutter observation](../diagnostics/observed/shutter-9109.json) on one running v008 unit confirmed both controls, reloads and the enabled timer interrupt during Photo. Samples contain the coarse tick, fine counter and upper interrupt mask, in that order. The first, second and final samples are from preview, shutter request and return to idle. The third is from the start of compression. The test checks the fine counter across wraps against each coarse interval. All differences were smaller than one 10 ms tick. Initialization, interrupt routing and failure handling have only been exercised on simulated peripherals. Power-on clock selection, peripheral gates and reset states still need verification.

## Address ranges in this model

| RAM range, end excluded | Use |
| --- | --- |
| 0–0x30000 | Low vectors, first-stage code and state |
| 0x30000–0x3e000 | Early supervisor stack |
| 0x3e000–0x40000 | Interrupt stack |
| 0x40000–0x500000 | Verified code, runtime state and scratch space |
| 0x500000–0x580000 | Two simulated photo slots |
| 0x580000–0x582200 | Reserved for the [audio port](AUDIO.md) in the separate video test |
| 0x5f0000–0x72c600 | [Sensor receiver](CAPTURE.md) and its two 64 KiB guards |
| 0x7e0000–0x800000 | Application stack reservation |

The simulated photo slots persist in model memory, independent of the read-only program flash. The timer interrupt source and frame delivery are virtual. Test time does not measure real-time performance. The sensor, display and USB controller still need independent power-on initialization. The first stage needs a verified entry path, timing measurements, independent recovery and hardware-specific qualification before a physical trial.

The exception model follows the [Arm ARM7TDMI technical reference manual, section 2.8](https://resenv.media.mit.edu/classarchive/MAS961/plug/ARM7TDMI_technical_reference.pdf#page=65). See also [the private USB lab](DIAGNOSTICS.md), [warm board evidence](RESEARCH.md) and [bank validation](UPDATE.md).
