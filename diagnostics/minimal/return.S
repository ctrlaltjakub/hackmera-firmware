/* Returning startup lab. No existing stack, scheduler, relocation table or
 * device drivers required. Caller supplies a private 60 KiB window and a
 * valid continuation in LR. Preserve interrupt masks and all saved registers.
 * The actual exception vectors are left alone. Interrupts, if enabled by a
 * test caller, remain that caller's exclusive responsibility. */
.syntax unified
.arm
.cpu arm7tdmi
.section .vectors,"ax",%progbits
.global return_vector
.hidden return_vector
return_vector:
    b return_init
#ifdef MINI_CHAIN_TEST
    /* The battery-only child can return through this fixed landing point.
     * Use our original saved frame, never a stack pointer from the card.
     * The child has released its slot and timer and restored the pins. */
.global chain_restore
chain_restore:
    adr r3,return_vector
    add sp,r3,#60416
    sub sp,sp,#40
    add r3,r3,#32768
    stmia r3,{r0-r2}
    b restore_caller
    .space 60-(.-return_vector)
#else
    .space 56
#endif
.global return_init
return_init:
    adr r3, return_vector
#ifdef MINI_PULSE
    /* Keep the last KiB clear of stack traffic, including the extent tag. */
    add r1, r3, #60416
#else
    add r1, r3, #61440
#endif
    bic r1, r1, #7
    mov r2, sp
    mov sp, r1
    stmdb sp!, {r2,r4-r11,lr}
#ifdef MINI_PULSE
#if defined(MINI_RESCUE_TEST) || defined(MINI_CARD_TRIAL)
    add r0,r3,#53248
#else
    add r0,r3,#49152
#endif
    mov r1,#0
    str r1,[r0,#-16]
#endif
#ifdef MINI_REENTER
    /* Re-enter through a clean private stack. Keep the saved caller,
     * persistent banks, guard, log and bounded service counter intact. */
    mov r4,#0
    mov r5,sp
    add r6,r3,#49152
round_start:
    mov sp,r5
    mov r1,#0
    mov r0,r6
0:  str r1,[r0],#4
    cmp r0,r5
    blo 0b
.global round_sample
round_sample:
    bl gp_entry_sample
    mov r2,r4
    bl return_boot
    cmp r0,#1
    bne round_end
    add r4,r4,#1
    cmp r4,#3
    blo round_start
    mov r0,#0
round_end:
#else
    bl gp_entry_sample
    bl return_boot
#endif
restore_caller:
    ldmia sp!, {r2,r4-r11,lr}
    mov sp, r2
    bx lr
.section .text.exercise_entry,"ax",%progbits
.global __app_start
.hidden __app_start
.type __app_start,%function
__app_start:
    ldr ip, 1f
0:
    add pc, pc, ip
1:
    .word launch_area - (0b+8)
.size __app_start, .-__app_start
