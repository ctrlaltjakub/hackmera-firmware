.syntax unified
.cpu arm7tdmi
.arm
.section .entry,"ax",%progbits
.global application_entry
application_entry:
    msr cpsr_c, #0xd3
    ldr sp, =__app_top
    /* r0 holds the first-stage handoff. */
    ldr r1, =__bss_start
    ldr r2, =__bss_end
    mov r3, #0
1:  cmp r1, r2
    strlo r3, [r1], #4
    blo 1b
    bl application_main
.global stopped
stopped:
    msr cpsr_c, #0xd3
    b stopped

.global interrupts_on
interrupts_on:
    msr cpsr_c, #0x53
    bx lr
