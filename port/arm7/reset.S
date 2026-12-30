/* ARM7TDMI, ARM state. RAM and the low vector mapping must already be
 * available. None of these instructions configure SDRAM or program flash. */
.syntax unified
.cpu arm7tdmi
.arm
.section .vectors,"ax",%progbits
.global reset
reset:
    ldr pc, reset_pointer
    b exception
    b exception
    b exception
    b exception
    b exception
    b interrupt
    b exception

/* Accept either modeled handoff to address zero or directly to the
 * reset target. The remaining exception vectors branch independently. */
.global vectors_end
vectors_end:
reset_pointer:
    .word init
    .space 24
.section .entry_point,"ax",%progbits
.global init
init:
    msr cpsr_c, #0xd3
    bl gp_entry_sample
    mov r4, r0
    mov r5, r1
#ifndef MINI_BATTERY_TEST
    msr cpsr_c, #0xd2
    ldr sp, =__irq_top
    msr cpsr_c, #0xd3
#endif
    ldr sp, =__supervisor_top
    ldr r0, =__bss_start
    ldr r1, =__bss_end
    mov r2, #0
1:  cmp r0, r1
    strlo r2, [r0], #4
    blo 1b
    mov r0, r4
    mov r1, r5
    bl boot_main
.global exception
exception:
    /* All unexpected vectors, including FIQ, are stackless and inert. */
    msr cpsr_c, #0xd3
    b exception

.align 2
interrupt:
    sub lr, lr, #4
    stmdb sp!, {r0-r3,r12,lr}
    ldr r12, =irq_target
    ldr r12, [r12]
    cmp r12, #0
    beq exception
    mov lr, pc
    bx r12
    ldmia sp!, {r0-r3,r12,pc}^
