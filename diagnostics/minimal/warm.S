/* ARM-only cooperative lab worker. Do not mix with the watchdog hook.
 * The caller enters with r0 equal to warm_session. A paused worker saves
 * only pointers inside its own image. It never keeps the USB caller's
 * stack live after returning. No privileged instructions or I/O. */
.syntax unified
.arm
.cpu arm7tdmi
.section .text.swap,"ax",%progbits
.global warm_step
.hidden warm_step
.type warm_step,%function
warm_step:
    push {r4-r11,ip,lr}
    str sp,[r0]
    ldr r1,[r0,#4]
    cmp r1,#0
    bne again
    add sp,r0,#36864
    bic sp,sp,#7
    mov r4,r0
    bl warm_launch
    mov r0,#0
    str r0,[r4,#4]
    ldr sp,[r4]
    pop {r4-r11,ip,pc}
again:
    mov sp,r1
    b resumed
.size warm_step,.-warm_step

/* GCC already saved LR before the profiling call. Preserve both that
 * original link and the address after the call, including across yields. */
.global __gnu_mcount_nc
.hidden __gnu_mcount_nc
.type __gnu_mcount_nc,%function
__gnu_mcount_nc:
    push {r0-r11,ip,lr}
    ldr r1,1f
0:  add r1,pc,r1
    ldr r2,[r1,#8]
    subs r2,r2,#1
    str r2,[r1,#8]
    bne resumed
    str sp,[r1,#4]
    ldr sp,[r1]
    pop {r4-r11,ip,pc}
resumed:
    pop {r0-r11,ip,lr}
    mov ip,lr
    pop {lr}
    bx ip
1:  .word warm_session - (0b+8)
.size __gnu_mcount_nc,.-__gnu_mcount_nc
.global __app_start
.hidden __app_start
.type __app_start,%function
__app_start:
    ldr ip,1f
0:  add pc,pc,ip
1:  .word launch_area - (0b+8)
.size __app_start,.-__app_start
.section .example,"a",%progbits
.global fixture
.hidden fixture
.align 2
fixture:
    .space 544
