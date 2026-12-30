ENTRY(warm_request)
EXTERN(warm_open)
SECTIONS {
    . = 0;
    .image : { *(.text*) *(.rodata*) . = ALIGN(8); KEEP(*(.example)) }
    .extra : { *(.data*) *(.got*) *(.bss*) *(COMMON) }
    warm_session = 28672;
    warm_trial = warm_session + 1024;
    launch_area = warm_trial + 14592;
    ASSERT(SIZEOF(.extra) == 0, "Workspace must be private")
    ASSERT(SIZEOF(.image) <= warm_session, "Image too large")
    ASSERT(fixture + 544 == SIZEOF(.image), "Assignment must be last")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
