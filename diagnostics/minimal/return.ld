ENTRY(return_vector)
SECTIONS {
    . = DEFINED(rescue) ? 0x111000 : 0;
    .image : {
        KEEP(*(.vectors)) *(.text*) *(.rodata*)
        . = ALIGN(8);
        KEEP(*(.example))
    }
    .extra : { *(.data*) *(.got*) *(.bss*) *(COMMON) }
    code_room = DEFINED(rescue) ? 32768 : (DEFINED(pulsed) ? 28672 : 24576);
    card_memory = return_vector + code_room;
    service_count = return_vector + (DEFINED(rescue) ? 53248 : 49152) - 16;
    launch_area = card_memory + 14592;
    candidate = 0x130000;
    package_start = candidate - 256;
    ASSERT(SIZEOF(.extra) == 0, "Non-relocatable startup state")
    ASSERT(return_init - return_vector == 60, "Alternate entry moved")
    ASSERT(SIZEOF(.image) <= code_room, "Startup test exceeds code budget")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
