ENTRY(application_entry)
MEMORY {
    APP (rwx) : ORIGIN = 0x40000, LENGTH = 0x4c0000
}
__app_top = 0x800000;
SECTIONS {
    .entry : { KEEP(*(.entry)) } > APP
    .text : { *(.text*) } > APP
    .rodata : { *(.rodata*) } > APP
    .data : { *(.data*) . = ALIGN(4); __image_end = .; } > APP
    .bss (NOLOAD) : {
        . = ALIGN(4); __bss_start = .;
        *(.bss*) *(COMMON)
        . = ALIGN(4); __bss_end = .;
    } > APP
}
ASSERT(application_entry == 0x40000, "Application entry moved")
ASSERT(__image_end - application_entry <= 0x7f000, "Application exceeds one bank")
ASSERT(__bss_end <= 0x500000, "Reserved frame and stack space overlap")
