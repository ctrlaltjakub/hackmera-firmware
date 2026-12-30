/* Lab-only ARM EABI entry counter from gcc -pg. GCC stacked the incoming
 * link register. Return to the instruction after the profiling call with
 * that link register and the function arguments intact. No timer changes.
 * Cap even a runaway sequence of calls. A blocked loop gets no service.
 */
.syntax unified
.arm
.cpu arm7tdmi
.section .text.counter,"ax",%progbits
.global __gnu_mcount_nc
.hidden __gnu_mcount_nc
.type __gnu_mcount_nc,%function
__gnu_mcount_nc:
    stmdb sp!,{r0-r3,ip}
    ldr ip, 1f
0:  add ip,pc,ip
    ldr r0,[ip]
    cmp r0,#131072
    bhs done
    add r0,r0,#1
    str r0,[ip]
    sub r0,r0,#1
    tst r0,#3
    bne done
    mov r1,#0xd0000000
    ldr r2,[r1,#0x28]
    ldr r3,=0x8005
    cmp r2,r3
    addeq r2,r2,#0x2000
    streq r2,[r1,#0x2c]
done:
    ldmia sp!,{r0-r3,ip}
    mov ip,lr
    ldr lr,[sp],#4
    bx ip
1:  .word service_count - (0b+8)
.ltorg
.size __gnu_mcount_nc, .-__gnu_mcount_nc

#ifdef MINI_EARLY_TEST
/* Standalone resets clear BSS on every entry. The separate returning
 * experiment has a linker-provided counter in its own RAM instead. */
.global service_end
service_end:
.section .bss.service_count,"aw",%nobits
.balign 4
.global service_count
service_count:
    .space 4
#endif
