#ifndef HM_STARTUP_H
#define HM_STARTUP_H
#include "boot.h"

/* In-RAM ABI shared by two independently linked ARM images. Entry is fixed
 * by the boot linker, never taken from an update, USB or a filesystem. */
typedef void (*Interrupt)(void);
typedef struct {
    u32 abi;
    Loader loader;
    Choice running;
    Interrupt volatile *irq;
} Handoff;
enum { BOOT_ABI=1 };
bool board_prepare(Loader *target);
void boot_main(u32 clock,u32 watchdog);
void application_main(const Handoff *start);
void interrupts_on(void);
#endif
