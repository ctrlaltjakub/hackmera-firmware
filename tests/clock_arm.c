#include "gp_clock.h"
static u32 ticks;
static u32 now(void *ctx) { (void)ctx; return ++ticks; }
u32 exercise_arm(u32 mode) {
    GpClock hw={NULL,now,mode!=3};
    Rtc rtc=gp_clock(&hw,2025);
    Clock base,t;
    if(!rtc_read(rtc,&base)) return 1;
    if(base.year!=2026 || base.month!=2 || base.day!=17 || base.hour!=3 ||
        base.minute!=43 || base.second!=42) return 2;
    if(!rtc_update(rtc,(Clock){2028,2,29,23,59,59},&t)) return 3;
    if(t.year!=2028 || t.month!=2 || t.day!=29 || t.hour!=23 || t.minute!=59 || t.second!=59) return 4;
    return 0x484d5443;
}
