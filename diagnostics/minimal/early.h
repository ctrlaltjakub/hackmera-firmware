#ifndef HM_TEST_EARLY_H
#define HM_TEST_EARLY_H
#include "base.h"
enum { MODEL_CLOCK_BIT=0x100 };
static inline u32 early_running_clock(u32 inherited) {
#ifdef MINI_BATTERY_TEST
    return inherited;
#else
    return inherited|MODEL_CLOCK_BIT;
#endif
}
bool early_model(u32 clock,u32 mode);
#endif
