#ifndef HM_GP_TIMER_H
#define HM_GP_TIMER_H
#include "base.h"

/* One board worker owns this state. The board updates the aligned 100 Hz
 * counter from the same clock source. All elapsed times use unsigned deltas. */
typedef struct {
    const volatile u32 *hundred_hz;
    u32 coarse,ms,us;
    int skew;
    u16 last,sub_ms;
    u8 fraction;
    bool valid;
} GpTimer;

bool gp_timer_start(GpTimer *timer,const volatile u32 *hundred_hz);
bool gp_timer_sample(GpTimer *timer);
u32 gp_micros(void *timer);
u32 gp_millis(void *timer);
#endif
