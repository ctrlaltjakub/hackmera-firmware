#ifndef HM_GP_CLOCK_H
#define HM_GP_CLOCK_H
#include "clock.h"

/* A board enables this port only after confirming the epoch and oscillator.
 * Access requires exclusive control of the always-on clock interface. */
typedef struct {
    void *user;
    u32 (*micros)(void *);
    bool permit_adjustment;
} GpClock;
Rtc gp_clock(GpClock *port,unsigned first_year);
#endif
