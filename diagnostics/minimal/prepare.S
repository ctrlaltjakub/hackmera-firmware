/* For the standalone model, after exclusive ownership checks. */
.syntax unified
.arm
.cpu arm7tdmi
#include "../../port/arm7/initial.inc"
.section .text.prepare_cold,"ax",%progbits
.global prepare_cold
.hidden prepare_cold
.type prepare_cold,%function
prepare_cold:
    gp_initial_setup
    bx lr
.size prepare_cold,.-prepare_cold
