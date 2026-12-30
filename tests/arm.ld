ENTRY(exercise_arm)
MEMORY { RAM (rwx) : ORIGIN = 0x10000, LENGTH = 0x7f0000 }
SECTIONS {
  .text : { *(.text*) } > RAM
  .rodata : { *(.rodata*) } > RAM
  .data : { *(.data*) } > RAM
  .bss (NOLOAD) : { *(.bss*) *(COMMON) } > RAM
}
