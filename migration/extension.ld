ENTRY(snapshot_entry)
SECTIONS {
  . = 0;
  .image : { KEEP(*(.entry)) *(.text*) *(.rodata*) . = ALIGN(4); }
  .extra : { *(.data*) *(.got*) *(.bss*) *(COMMON) }
  ASSERT(SIZEOF(.extra) == 0, "SD helper must be stateless and position independent")
  ASSERT(SIZEOF(.image) <= 16384, "SD helper exceeds the data buffer boundary")
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
