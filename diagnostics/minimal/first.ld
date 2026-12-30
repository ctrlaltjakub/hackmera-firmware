ENTRY(first)
SECTIONS {
    .first 0x3c : { KEEP(*(.first)) }
    resume = 0xc0;
    .qualify 0x10fc00 : { KEEP(*(.qualify)) }
    trial = 0x111000;
    ASSERT(trial >= 0x111000 && trial + 60416 <= 0x11fdfc, "Update workspace or tag overlap")
    room = DEFINED(rescue) ? 32768 : 28672;
    summary = trial + room + (DEFINED(card_trial) ? 0 : 18688 + 448);
    ASSERT(SIZEOF(.first) == 132 && first + SIZEOF(.first) == resume, "Unexpected reset footprint")
    ASSERT(qualify + SIZEOF(.qualify) <= trial - 64, "Saved registers overlap code")
    ASSERT(trial_length > 0 && trial_length <= room && (trial_length & 7) == 0, "Invalid trial size")
    ASSERT(assignment + 4 == qualify + SIZEOF(.qualify), "Unexpected assignment placement")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
