#ifndef HM_INITIAL_H
#define HM_INITIAL_H
#include "base.h"

uint64_t gp_entry_sample(void);
/* Current laboratory profile only. Neither value establishes board identity. */
static inline bool gp_entry_expected(u32 clock,u32 watchdog) {
    return (clock&63)==29 && watchdog==0x8005;
}
#endif
