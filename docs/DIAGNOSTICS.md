# Testing without a power cycle per experiment

On one camera, a temporary lab session answered live test queries on the same USB-C connection as the card drive. The existing v008 system owned the drive and USB controller. A private RAM adapter registered the query handler for the duration of that connection. There was no internal firmware installation. The regular card module was restored as soon as the lab connected.

## Run locally

From the repository root with the usual test dependencies installed, run

    make CC=clang lab-arm
    python3 diagnostics/buttons.py --frames build/buttons

The first command compares the actual ARM build and the desktop build at every step. The second runs offline and writes desktop previews of selected screens. A plain purple area is the placeholder for a photo or live frame. No camera or personal media is needed.

[The switch recording](../diagnostics/observed/buttons-9109.json) contains milliseconds since the first idle sample, input banks 0 and 2, the power input and a mask of buttons down. It covers Up, Down, Play and Shutter. A separate firmware event confirmed each release. The recorded times are sampling times. They cannot establish exactly when metal contacts opened or closed. The emulator first feeds the measured values to the ARM input driver. It then uses the verified masks as inputs to the regular button scanner. A synthetic sample 24 ms after each edge models a stable contact.

Each test starts with fresh RAM. A separate synthetic clock supports short taps, holds, contact bounce, overlapping keys, inactivity, costly operations and timer wrap without waiting in real time. The ordinary camera code decides what screen or action is next. A photo, format or deletion is a request in that isolated state. The test can report a result for the exact pending action. It cannot reach a file, an update, a real button or a sensor. The emulator rejects any access to a hardware register during this sequence. Other tests exercise the real storage implementation with disposable disk images.

The recorded sequence and additional cases currently cover 544 steps and 81 explicit checks. A private integration test also passed these steps through the emulated legacy USB handler interleaved with normal disk queries. See the later physical replay below.

## What ran on hardware

One 0x9109 display / SP140A camera already running legacy Hackmera answered 1,028 consecutive requests in 3.19 seconds. The 980 calculations comprised 32 brightness blocks, 628 sound blocks and 320 candidate exposure plans. Every block matched the desktop build byte for byte. Another 48 requests sampled timing and session liveness. Median response time was 0.316 ms and the 95th percentile was 2.694 ms. During this check 160 requests overlapped ordinary card I/O on a temporary 2 MiB file. Three readbacks matched. All 78 pre-existing files matched their original checksums after cleanup and reconnection.

The observations contain no session ticket, card identifiers, images, memory contents or absolute timestamps. [Startup](../diagnostics/observed/v008-9109.json) and [USB](../diagnostics/observed/usb-9109.json) differ in power and clock configuration. The USB sample covers 401 readings over about four seconds. The system tick ran at about 100 Hz and the fine timer at about 562.6 kHz. A warm test cannot qualify cold boot, power cut recovery, contact feel, actual sensor timing, the speaker, or the standalone USB controller.

## Timing the same controls

A 16-bit counter at 562.5 kHz wraps in about 116.5 ms. The two preview runs supplied [96 paired samples](../diagnostics/observed/timing-9109.json) of that counter and the 100 Hz tick. The startup record supplies three more. `make timer-arm` checks each against the elapsed time since the first sample. The reconstructed time keeps fractional microseconds and resolves wraps during long operations. This is separate from the calendar clock.

The timer port requires a 100 Hz reference derived from the same clock, initialized hardware, and worker calls at most 240 seconds apart. A failed, inconsistent or late sample invalidates the timer until restart. A loop cannot infer time if both counters stop together, or if both clocks are aliased in exactly the same way. Callers must also bound their own waits. The USB update test now replays the original switch timings and electrical levels together, with an extra simulated key held at disconnect.

## Protocol boundary

The tools under `diagnostics/` are separate from the shipping camera code. They do not install the private, device-specific adapter. Do not send these queries to stock devices. A developer with a prepared lab session, its request file and permission on that one Linux device can run

    make CC=clang lab-client
    python3 diagnostics/record_usb.py "$DEVICE" "$REQUEST"
    python3 diagnostics/verify_usb.py "$DEVICE" "$REQUEST"
    python3 diagnostics/buttons.py --device "$DEVICE" --request "$REQUEST"

The last command requires the KEY1 capability. The original measured session predated it. The host checks the USB node and product string, uses a fixed [device control transfer](https://www.kernel.org/doc/html/latest/driver-api/usb/usb.html) and leaves the disk driver attached. Its session ticket detects stale replies and mixups. Neither the ticket nor the checksum provides authentication. Do not expose a lab session to untrusted hosts.

All queries are device reads (0xc0), index 0x484d, one 16-bit value, 60-byte reply. The header records the version, operation, value, session, sequence and actual system tick. A 32-byte payload and a four-byte checksum follow. The lifetime is 45 minutes, checked at each request.

| Operation | Purpose |
| --- | --- |
| 70–74 | Session, power, four pin banks, display configuration, timers |
| 75–77 | Calculate brightness, 16 audio samples or an exposure plan in memory |
| 78 | End test session |
| 79 | Reset isolated controls with a fixed set of synthetic starting conditions |
| 7a | Advance virtual milliseconds and sample five buttons |
| 7b | Model the result of a pending synthetic operation |
| 7c | Draw the current isolated menu into a private image buffer |
| 7d | Read one of 800 fixed segments of that synthetic screen |

## Physical replay on one camera

The owner’s v008 unit ran the same control and screen code in RAM. The first run completed 544 inputs, 81 state checks and 11 full screen comparisons in 5.01 seconds. Every one of the 140,800 RGB565 pixels matched the desktop build. The separate brightness, sound and exposure calculations again matched for all 980 cases. A second run exercised 5,827 inputs and 1,372 checks in 2.61 seconds, including 128 combinations of startup conditions, inactive buttons under 24 ms, holds, fake storage delays and overlapping button presses on both deletion and formatting prompts. The original 78 files still matched the owner's backup afterwards. These times measure a private USB test on one board.

The screen command only reads the isolated state. It renders a blank viewfinder behind the test UI. Any accepted change to test state invalidates the image immediately. Neither real photographs nor the hardware display buffer are available through this command. The returned screens describe what the test program drew in memory. They do not measure display colour or prove that a bare board starts.

`make lab-arm` repeats the detached tests without a camera. [The reset test](RESET.md) also plays back the original button levels through the ARM interrupt, display and storage paths. Its sensor image is synthetic. Those two tests cover different failure modes.


The screen and button session has no general memory access, upload, update, speaker, image capture or reset command. A new build of the test code still requires a new lab session. A separate [warm trial session](MINIMAL.md#usb-control-of-a-warm-trial-on-one-camera) ran 12 test launches from working memory over one live connection. Its RUN1 service has a distinct command validator. The phone's independent firmware protocol is described in [USB](USB.md).
