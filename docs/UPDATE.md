# Independent update path

This is a test implementation for an already provisioned independent system. It cannot install that system on a Kodak or legacy Hackmera camera. No production trust key, qualified board, writable hardware flash port or standalone cold boot has been issued. Do not copy these test fixtures onto a camera. They are data, not updates.

## Approval and recovery

Keep the first stage, its trust key, settings, original recovery material and internal photos outside the two application banks. The proposed layout reserves two 512 KiB banks. It must be validated against each real flash geometry and the boot ROM before provisioning. Every address passed to the writer is a bank-relative offset. The Android app can only send a complete package to volatile RAM. It cannot address flash, supply a trust key, select a board, or write the boot path.

An update needs a fully charged camera, an explicitly approved user action in the app, a working confirmed version and local confirmation with the camera buttons. The menu defaults to Cancel. A USB reset, incomplete copy, disconnected card or unconfirmed prompt discards the request. The camera checks the signature and hardware after disconnect and again before committing any changes. The independent camera does not scan for update files at power-on.

Each bank has its own signed header at byte 0, staging, attempt and confirmation records on separate 256-byte pages, and program bytes at 4096. Before erasing, read each part used to choose the destination twice. If a read fails or the copies differ on either bank, cancel without changing anything. This keeps a pending release safe when a temporary read error looks like an unfinished write. Write only to the inactive bank. Read back each page and recheck the complete signed image before writing the staging record. Mark the first attempt before launching it. An interrupted or unconfirmed attempt leaves the previous confirmed bank selected on the next boot. Confirmation requires a captured frame, working display, card access, buttons, USB, clock and watchdog. Damaged records, changed board and ambiguous confirmed builds cannot authorize a replacement.

This design uses the [trial and revert principle in MCUboot](https://docs.mcuboot.com/design.html) with direct selection of two independent images. No MCUboot code is incorporated. It cannot protect the very first write to an original boot area. Returning to a previous independent version is different from restoring original factory software. No previous trial is silently selected as a substitute for a missing working bank.

## Signed package

HMX1 files contain a 256-byte header followed by exactly the declared program length. Integers are unsigned and little-endian. The [standard Ed25519 verifier](https://monocypher.org/manual/ed25519) checks the first 192 bytes using a public key provisioned separately. The SHA-512 digest binds the complete program to those signed bytes. A package cannot add an unverified profile or authorize itself.

| Bytes | Meaning |
| --- | --- |
| 0–3 | HMX1 |
| 4–7 | Profile count, 1 through 8 |
| 8–11 | Strictly increasing, nonzero build number |
| 12–15 | Program length, 4096 to 520192, multiple of 4 |
| 16–18 | Major, minor and patch version, one byte each |
| 19 | Independent application type 1 |
| 20–21 | Boot interface revision 1 |
| 22–31 | Reserved, zero |
| 32–95 | Up to eight distinct profiles, each four 16-bit integers for board, sensor, display, flash size in KiB |
| 96–127 | Reserved, zero. Unused profile entries are also zero. |
| 128–191 | Program SHA-512 |
| 192–255 | Signature of bytes 0 through 191 |

## Android transport

USB vendor control requests use value 1, index zero unless specified, and the same device as HMU1. All control packets are bounded and serialized. The device responds to these requests only on an eligible independent profile. CRC-32 catches transport mistakes. Authenticity is independently checked using the signature, including on the device before flash access.

* Read 0xC0/0x49, 64 bytes. HMA1, sequence, active build, eight-byte hardware tuple, 16-bit loader revision, state and availability bytes, total and received length, target build, CRC-32 of the first 60 bytes of the just-published HMUSB record, 16-byte request ID, received CRC-32 and CRC-32 of the preceding 60 bytes.
* Match the selected card’s latest record against the live session, including its CRC-32, applied settings, capacity and sequence before creating a backup or offering an update. This catches accidental selection of a different drive with a similar name. It cannot authenticate hardware or distinguish a byte-for-byte clone.
* Send 0x40/0x50, 40 bytes. HMUP, sequence, current build, target build, total length, random 16-byte request ID and CRC-32 of the preceding 36 bytes.
* Send 0x40/0x51 in order. The index is the zero-based fragment number. Each packet has the request ID and up to 496 program bytes including the header. Only the last packet can be short.
* Check HMA1 state 2 and compare all sizes and CRC-32. Send 0x40/0x52 with the original 40 bytes plus that CRC-32. Read back HMA1 state 3 before inviting the user to disconnect and review. A state of 3 never means installed.
* To cancel, send 0x40/0x53 with the original 40 bytes. The buffer is logically invalidated. It cannot be resumed on a different connection.

## Reproducing tests

Run `make banks banks-arm download runtime-arm` with the prerequisites in the README. A temporary Ed25519 key signs synthetic test patterns for deliberately fictitious boards. The private key is never written to disk. The desktop harness checks all test-package flash mutations with interrupted and corrupted writes, maximum length, lost first frame, wrong board and signature, power loss, USB cancellation, wrong fragment order, physical confirmation and fallback. The ARM version independently runs a signed update and confirmation. Neither harness writes to a real flash controller.
