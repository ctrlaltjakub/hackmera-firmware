# Receiving a RAW frame

This is a candidate driver for an already streaming, exclusively owned image processor on one SP140A profile. It does not initialize the image sensor or its clocks. It must not be used from a running legacy application. No physical camera has run these register writes. The only board wired to this code is the emulator.

## Evidence

- On the owner's v008 unit, earlier capture work established 1,600 bytes per row for 1,280 samples, ten bits per sample, 720 visible rows. Its warm registers showed a parked 800 × 600 output and a separate, inactive RAW destination. The sensor identity was read directly. See [measurements](RESEARCH.md).
- To characterize the port, the local simulator traced just the hardware writes surrounding an existing 10-bit request, two frame completions and the subsequent idle event. The geometry was 800 16-bit words by 728 rows. The event dispatcher used bit 4 to advance the request. The source switched to RAW on the first boundary, then withdrew the destination on the second. The remaining transformations in the legacy colour path are unnecessary for the independent RAW developer.
- The [Generalplus product description](https://www.generalplus.com/GPCV2247F-NQ51B-phLVZjqy6LN5006SVpnSNproduct_detail) establishes the processor family. A [related register map](https://github.com/yilanjueding123/7801/blob/64b05b48d96ff76f0566c98da1bcf2aee4b54e7f/driver_l1/common/inc/drv_l1_cdsp.h) provides independent names for the same event bits and register offsets. That header targets a related chip. Neither reference proves operation on this board.
- Separate emulation of cache transactions on a fixed aligned buffer showed a byte count and two address-tagged range commands, plus a drain operation in buffered modes. The model checks both before and after the device owns the memory.

## A preview measured on a running camera

A temporary card diagnostic recorded [three status samples](../diagnostics/observed/preview-9109.json) on the same legacy v008 camera. Each sample contains the coarse time, a free-running 16-bit counter and a count advanced by the guest's end-of-frame handler. The eleven image processor fields and the interrupt mask were stable. The event count increased from 19 to 55 over approximately 1.804 s, or about 20 events per second. These are sensor-side events. They do not measure display throughput, video frame rate or independent driver speed. The earlier initialization samples did not arrive. The installed software stayed in place, and the original 78 card files matched after cleanup.

These samples confirm horizontal start 160, crop width 960, height 720, both preview sizes 800 × 600, and event mask 0x9c. The earlier synthetic mask of 0x3f did not match the board. The previous ARM receiver also accepted a disabled crop when both output dimensions were correct. The receiver now checks the measured crop before touching image memory and again at frame boundaries. Tests reject a disabled, shifted or resized window, a change during capture and both mismatched startup values described in [the reference replay](STARTUP.md). The measured state applies to one operating mode on one unit.

## Boundaries

The model reserves 0x5f0000 through 0x72c5ff for receiving a frame. The first 64 KiB and last 64 KiB are guards. Data starts at 0x600000. The eight extra rows stay private. Neither the host nor the caller specifies transfer geometry, address or cache range. The destination is never a pointer into a file buffer or the executing application.

Before a transfer the driver checks ownership, sensor, expected idle profile, parked outputs, cache mode and frame interrupts. The model annotates memory with an address-dependent pattern. After reception it checks the guards and rejects any untouched aligned group of 16 bytes in the visible frame. It also checks for late changes across two separated reads. This is diagnostic evidence, not proof of hardware quiescence. It cannot catch every possible partial write. Each frame wait is bounded by both time and a poll count. An unsuccessful acquisition quarantines the window for the rest of the session. A complete image is published only on success.

Run `make capture-arm machine-arm`. The first test compares every visible byte against a deterministic independent source for two frames in four cache modes. It checks 27 fault cases, including wrong ownership, occupied destinations, overflow, interrupted writes, stale cache state, a stalled clock, wrong geometry, bounds errors and a late mutation. The [startup test](RESET.md) then uses this same receiver for the first preview and shutter. The 100 Hz replay is a functional test. Delivery times, real bus arbitration and cache timings remain unmeasured.

This deliberately slow path provides a reference for acquisition. A production live path still needs timing measurements, power management, verified sensor setup and a safe handover between the sensor, display and USB services.
