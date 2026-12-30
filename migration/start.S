/* Entry convention of the legacy Hackmera SD extension. This utility is
 * intentionally separate from the independent camera system. */
.syntax unified
.arm
.section .entry,"ax"
.global snapshot_entry
snapshot_entry:
    b inspect
    .word 0
    .word 0
inspect:
    push {r4-r8,lr}
    mov r4,r0
    ldr r1,[r4,#4]
    ldr r2,[r4,#8]
    cmp r1,#64
    blo leave
    cmp r1,#16384
    bhi leave
    mov r3,#0
    str r3,[r4,#8]
    ldr r5,=2166136261
    ldr r6,=16777619
    mov r7,r4
1:
    ldrb r8,[r7],#1
    eor r5,r5,r8
    mul r0,r5,r6
    mov r5,r0
    subs r1,r1,#1
    bne 1b
    cmp r5,r2
    bne leave
    add r0,r4,#16384
    bl snapshot
leave:
    mov r0,#0
    pop {r4-r8,pc}
.ltorg
