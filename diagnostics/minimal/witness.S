/* Early startup observation for one reset profile. Run without a stack.
 * The containing test must reserve 12 data bytes at entry + 360 and
 * guarantee that these registers and the RAM footprint are accessible.
 * No indirect branch, external write or instruction supplied by media.
 * Clock and gate fields assume the observed 16-bit register widths.
 * Compare the last word privately to the expected loading footprint.
 * Never include content from that address in telemetry.
 */
.syntax unified
.cpu arm7tdmi
.arm
.section .text.witness,"ax",%progbits
.global witness
.hidden witness
.type witness,%function
witness:
    mov r0, #0xd0000000
    ldr r1, [r0, #0x5c]
    ldr r2, [r0, #0x28]
    orr r1, r1, r2, lsl #16
    ldr r2, [r0, #0x10]
    ldr r3, [r0, #0x68]
    orr r2, r2, r3, lsl #16
    mov r0, #0x168000
    ldr r3, [r0, #0x800]
    add r0, pc, #316
    stmia r0, {r1-r3}
.size witness, .-witness
.if (. - witness) != 44
.error "Unexpected probe size"
.endif
