ENTRY(reset)
MEMORY {
    STAGE (rwx) : ORIGIN = DEFINED(card_stage) ? 0x130000 : 0, LENGTH = 192K
}
__supervisor_top = ORIGIN(STAGE) + 0x3e000;
__irq_top = ORIGIN(STAGE) + 0x40000;
__app_start = __irq_top;
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > STAGE
    .entry_point : { KEEP(*(.entry_point)) } > STAGE
    .text : { *(.text*) } > STAGE
    .rodata : { *(.rodata*) } > STAGE
    .data : { *(.data*) . = ALIGN(4); } > STAGE
    .bss (NOLOAD) : {
        . = ALIGN(4); __bss_start = .;
        *(.bss*) *(COMMON)
        . = ALIGN(4); __bss_end = .;
    } > STAGE
    .retained (NOLOAD) : { . = ALIGN(8); *(.retained) } > STAGE
}
ASSERT(init == ORIGIN(STAGE) + 60, "Unexpected reset entry")
ASSERT(vectors_end - reset == 32, "ARM vector table size")
ASSERT(!DEFINED(card_stage) || __bss_start <= 0x130000 + 64000, "Signed stage exceeds file")
ASSERT(__bss_end <= ORIGIN(STAGE) + 0x30000, "Boot stack overlap")
