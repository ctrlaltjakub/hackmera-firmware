/* Measured sequence for exclusive cold entry on the 9109 lab board.
 * No inherited stack. Only r0-r3 and flags are clobbered. */
.macro gp_initial_setup
    msr cpsr_fsxc,#0xd3
    mov r3,#0
    mov r0,#0xff000000
    str r3,[r0]
    mov r1,#0xd0000000
    add r2,r1,#0x100000
    mov r0,#1
    str r0,[r2,#0x38]
    add r2,r1,#0x300000
    mov r0,#0x200
    .irp channel,0,64,128,192
        str r0,[r2,#\channel]
    .endr
    add r2,r1,#0x500000
    str r3,[r2,#0x1fc]
    add r2,r1,#0x700000
    add r2,r2,#0x2000
    str r3,[r2,#0x3c0]
.endm
