/* One observed boot profile. Keep the hardware's existing time limit. */
#include "gp_watchdog.h"

bool gp_watchdog_checkpoint(void) {
    volatile const u32 *const mode=(volatile const u32 *)(uintptr_t)0xd0000028;
    volatile u32 *const service=(volatile u32 *)(uintptr_t)0xd000002c;
    if(*mode!=0x8005) return false;
    *service=0xa005;
    return true;
}
