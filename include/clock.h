#ifndef HM_CLOCK_H
#define HM_CLOCK_H
#include "settings.h"

typedef struct {
    void *user;
    bool (*sample)(void *,u32 *seconds);
    bool (*adjust)(void *,u32 seconds);
    u16 first_year;
} Rtc;
bool calendar_encode(Clock time,unsigned first_year,u32 *seconds);
bool calendar_decode(u32 seconds,unsigned first_year,Clock *time);
bool rtc_read(Rtc port,Clock *time);
bool rtc_update(Rtc port,Clock desired,Clock *actual);
#endif
