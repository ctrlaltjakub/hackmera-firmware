/* Two fixed, self-contained ARM test applications. Neither takes an address.
 * Build one checks the clock. Build two also checks the watchdog. Each
 * returns its own build number on success, zero on a changed observation. */
.syntax unified
.arm
.cpu arm7tdmi
.section .text.hma,"ax",%progbits
.global hma
.hidden hma
.type hma,%function
hma:
    mov ip, #0xd0000000
    ldr r2, [ip, #0x5c]
    cmp r2, r0
    moveq r0, #1
    movne r0, #0
    bx lr
.size hma, .-hma

.section .text.hmb,"ax",%progbits
.global hmb
.hidden hmb
.type hmb,%function
hmb:
    mov ip, #0xd0000000
    ldr r2, [ip, #0x5c]
    ldr r3, [ip, #0x28]
    cmp r2, r0
    cmpeq r3, r1
    moveq r0, #2
    movne r0, #0
    bx lr
.size hmb, .-hmb
