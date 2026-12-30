/* One lab board only. Begin at the first reset destination, with low RAM
 * already populated. No calls to the camera application, no card access.
 * The harness owns the continuation at 0xc0 and a 12-byte mailbox.
 * The continuation must replace r0-r3, set its own flags, and clear the
 * temporary area before any application code uses it. */
.syntax unified
.arm
.cpu arm7tdmi

#include "../../port/arm7/initial.inc"
.section .first,"ax",%progbits
.global first
first:
    gp_initial_setup
    /* Skip unless the power register matches both unplugged observations.
     * A short load must never transfer execution outside the low page. */
    ldr r0,[r1,#0x68]
    cmp r0,#0x21
    bne resume
    mov r0,#0x120000
    ldr r2,[r0,#-516]
    ldr r3,extent_tag
    cmp r2,r3
    beq qualify
    b resume
.global extent_tag
extent_tag:
#ifdef MINI_RESCUE_TEST
    .word 0x324d4845
#else
    .word 0x314d4845
#endif
.global collect
collect:
    mov r3,#0x1fc
    stmia r3,{r0-r2}
    b resume
    .balign 4
    .space 132-(.-first)

.section .qualify,"ax",%progbits
.global qualify
qualify:
    /* The only permitted profile, recorded on this unit before the
     * operating system's clock and peripheral changes. */
    mov r0,#0x71
    ldr r2,[r1,#0x28]
    ldr r3,=0x8005
    cmp r2,r3
    bne skip
    mov r0,#0x72
    ldr r2,[r1,#0x5c]
    ldr r3,=0x8c1d
    cmp r2,r3
    bne skip
    mov r0,#0x73
    ldr r2,[r1,#0x10]
    ldr r3,=0xffff
    cmp r2,r3
    bne skip
    #ifndef MINI_CARD_TRIAL
    /* Only while the settings journal word in the loaded copy is erased.
     * This can suppress repeat runs after normal startup saves settings.
     * The diagnostic never reads the chip directly or changes settings. */
    mov r0,#0x74
    ldr r2,=0x17f000
    ldr r2,[r2,#-512]
    cmn r2,#1
    bne skip
    #endif
    mov r0,#0x75
    ldr r2,assignment
    cmp r2,#0
    beq skip

    /* Save registers before borrowing them. No inherited stack used. */
    ldr r3,=trial
    sub r3,r3,#64
    stmia r3,{r4-r12,lr}
    ldr r2,=0xa005
    str r2,[r1,#0x2c]
    ldr r4,=trial
    ldr r5,=trial_length
    ldr r6,=2166136261
    ldr r7,=16777619
    /* A checksum on loaded bytes detects accidental damage. Signed
     * application verification is a separate step inside the trial. */
    lsr r5,r5,#3
1:  mov r8,#8
2:  ldrb r2,[r4],#1
    eor r6,r6,r2
    mul r6,r7,r6
    subs r8,r8,#1
    bne 2b
    tst r5,#255
    bne 3f
    ldr r2,[r1,#0x28]
    ldr r3,=0x8005
    cmp r2,r3
    bne invalid
    add r2,r2,#0x2000
    str r2,[r1,#0x2c]
3:  subs r5,r5,#1
    bne 1b
    ldr r2,assignment
    cmp r6,r2
    bne invalid
    bl trial
    ldr r3,=summary
    ldmia r3,{r0-r2}
    b restore
invalid:
    mov r0,#0x76
    mov r1,#0
    mov r2,#0
restore:
    ldr r3,=trial
    sub r3,r3,#64
    ldmia r3,{r4-r12,lr}
    b collect
skip:
    mov r1,#0
    mov r2,#0
    b collect
.ltorg
.global assignment
assignment:
    .word 0
