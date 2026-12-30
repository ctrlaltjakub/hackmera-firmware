/* The only destination is a linker constant. The accepted test image
 * provides its own stack and must return with the caller's state intact. */
.syntax unified
.arm
.cpu arm7tdmi
.section .text.invoke,"ax",%progbits
.global invoke_candidate
.hidden invoke_candidate
.type invoke_candidate,%function
invoke_candidate:
    b candidate
.size invoke_candidate,.-invoke_candidate

/* Keep the placeholder outside the translation unit that checks it. */
.section .example,"a",%progbits
.balign 4
.global assigned_key
.hidden assigned_key
.type assigned_key,%object
assigned_key:
    .byte 255
    .space 31
.size assigned_key,.-assigned_key
