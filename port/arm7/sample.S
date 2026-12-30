/* First observation after handoff. No stack, globals, other calls or writes.
 * AAPCS little endian result in r0 (clock) and r1 (watchdog mode).
 * Fail closed on an inconsistent pair. Identical at any load address. */
.syntax unified
.cpu arm7tdmi
.arm
.section .text.gp_entry_sample,"ax",%progbits
.global gp_entry_sample
.hidden gp_entry_sample
.type gp_entry_sample,%function
gp_entry_sample:
    mov ip, #0xd0000000
    ldr r0, [ip, #0x5c]
    ldr r1, [ip, #0x28]
    ldr r2, [ip, #0x5c]
    ldr r3, [ip, #0x28]
    cmp r0, r2
    cmpeq r1, r3
    mvnne r0, #0
    mvnne r1, #0
    bx lr
.size gp_entry_sample, .-gp_entry_sample
