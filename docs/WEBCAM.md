# Can webcam mode identify a Charmera before installation?

The standard webcam information tested here cannot distinguish the two sensor drivers or the two panel IDs. It also cannot distinguish an original installation from the owner's experimental installation. Keep hardware status unverified on this evidence alone.

## Physical observation

The owner camera has an SP140A and panel ID 0x9109, previously checked while running a helper from its card. The internal software for this test was an experimental v008 derivative. We did not restore or reflash it. With the camera off, the owner removed the microSD, powered on, waited for the menu, then connected USB-C.

The 18-byte device and 225-byte configuration responses matched the [pre-modification record](https://github.com/ctrlaltjakub/hackmera/blob/dda9743b89512838a455f008de399673fe8d2c67/evidence/device.md#webcam-check). The camera reported 1b3f:2002, GENERAL - UVC, revision 1.00 and no USB serial. The only image control Linux listed was brightness, with a current value and default of 16, minimum 1, maximum 255 and step 1. No controls were changed.

In a separate cable-first run, the owner left the card out, switched the camera off and connected it to the same USB port. After 20 seconds the owner saw the webcam icon. During the 26 seconds after attachment, Linux saw only `1b3f:2002` with revision `0100` on port `7-1`. No separate service device appeared during that interval. This observation applies to the modified lab camera. We discarded an earlier attempt with the wrong starting conditions.

We sampled two runs of 96 frames on this specific webcam. No images or video were retained. In each run the 1280 × 720 MJPEG stream delivered 19.99 frames/s against a nominal 30. Each run had one flag from the driver indicating a buffer error. In the second run it was the metadata buffer for sequence 1. Every image in both runs had a recognizable compression header and end-of-image marker. This check parsed headers and markers only. Frame rate is an observation of one unit under one set of conditions.

- The second Linux node used [UVCH](https://docs.kernel.org/userspace-api/media/v4l/metafmt-uvc.html). All returned packet headers were 12 bytes and accounted for by standard flags and timing fields. Linux may omit packet headers or limit their size. This does not characterize everything on the physical bus.
- The second sample's 96 compression headers had a single SHA-256 digest. The JPEG comment identified GPEncoder. With only the height, width and colour sampling adjusted for the webcam format, a reference header table from **each** stock build matched all 624 bytes. No positive part identifier was found. Bytes following the end-of-image marker varied. The second sample's lengths were consistent with rounding the total size up to 32 bytes. That is not a hardware identifier.

## Offline comparison

Use local original reference files matching the fingerprints in [startup.py](../migration/startup.py). Set LEGACY6, LEGACY8 and LEGACY12 to the three paths and run the following command from the firmware directory in the project's Unicorn environment.

```sh
python3 -B migration/stock_webcam.py
```

[The test](../migration/stock_webcam.py) runs each original without a card for both panel replies and both connection orders. In six runs USB power appears after the menu. In six more it is present from the assumed processor handoff, when the simulator starts running the original program. **The model starts after the physical power-on sequence.** It cannot establish whether a cable alone will power up an untouched camera and bring it to that point.

The host model reads the advertised device information and brightness control, plus the standard video Probe and Commit replies before selecting a stream. The experiment sends no control changes and accesses no real devices.

| Simulated stock build | Observed sensor setup | LCD windows with cable after menu | LCD windows with cable at handoff |
| --- | --- | --- | --- |
| v006 | 70 writes to 0x3c | 0 / 7 | 0 / 2 |
| v008 | 70 writes to 0x3c | 0 / 7 | 0 / 2 |
| v012 | 171 writes to 0x36 | 0 / 7 | 0 / 2 |

Each pair counts LCD window command sequences for **0x9107 / 0x9109** through the end of the run. Zero means this particular serial command path was unused. The simulated sensor accepts the expected initialization writes. It does not model optical differences. The different writes and panel commands confirm that distinct code paths ran.

All 560 descriptor bytes and 11 control responses, including an unsupported default Probe request, were identical in all 12 runs. Of those results, 243 descriptor bytes and the five brightness values were compared with measurements on the physical camera. The other responses were compared across the simulations only. The test does not simulate actual webcam video encoding or the entire USB host negotiation.

## Interpretation

These measurements rule out the observed webcam name, standard USB descriptors, advertised controls and compression header as unique hardware checks for the tested builds. No standard firmware backup or hardware-ID interface was advertised. A second known camera with a different sensor would help test whether frame timing or optical characteristics are useful clues. Such clues alone would still leave the display ID unresolved. The results do not rule out a manufacturer-supported diagnostic procedure.

References include the [USB Video Class specification set](https://www.usb.org/document-library/video-class-v15-document-set), [Linux control enumeration](https://docs.kernel.org/userspace-api/media/v4l/vidioc-queryctrl.html) and the [manufacturer's guide](https://www.kodak.retopro.co/pages/kodak-charmera-keychain-digital-camera-quick-start-guide). The camera reports UVC 1.00. The linked USB-IF set is a later reference.
