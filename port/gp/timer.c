/* Warm timer D on one 144 MHz board. A 16-bit fine counter wraps every
 * 116.508 ms. The slower counter resolves the number of wraps, even when
 * processing one frame takes longer than one fine period. */
#include "gp_timer.h"

static volatile const u32 *const timer_d=(volatile const u32 *)(uintptr_t)0xc0020060;
enum { PER_TICK=5625, LIMIT=24000, MAX_SKEW=6250 };

static bool snapshot(const GpTimer *t,u32 *coarse,u16 *fine) {
    if(timer_d[0]!=0xa061) return false;
    for(unsigned n=0;n<4;n++) {
        *coarse=*t->hundred_hz;
        *fine=timer_d[4];
        if(*coarse==*t->hundred_hz) return true;
    }
    return false;
}
bool gp_timer_start(GpTimer *t,const volatile u32 *ref) {
    if(!t) return false;
    *t=(GpTimer){.hundred_hz=ref};
    if(!ref || ((uintptr_t)ref&3u)) return false;
    t->valid=snapshot(t,&t->coarse,&t->last);
    return t->valid;
}
bool gp_timer_sample(GpTimer *t) {
    if(!t || !t->valid) return false;
    u32 coarse;
    u16 fine;
    if(!snapshot(t,&coarse,&fine)) goto error;
    u32 steps=coarse-t->coarse;
    if(steps>LIMIT) goto error;
    /* Choose the nearest plausible whole number of counter periods.
     * Keep phase error across calls, so a stopped fine timer cannot hide
     * behind a stream of short intervals. */
    u32 estimate=steps*PER_TICK;
    unsigned low=(u16)(fine-t->last);
    int residual=(int)((low-estimate+32768u)&65535u)-32768;
    int span=(int)estimate+residual;
    int skew=t->skew+residual;
    if(span<0 || skew < -MAX_SKEW || skew>MAX_SKEW) goto error;

    /* 562500 ticks per second = 16/9 microseconds per tick. The time
     * between accepted samples is bounded, so the numerator fits u32. */
    u32 numerator=(u32)span*16u+t->fraction;
    u32 elapsed=numerator/9u;
    t->fraction=numerator%9u;
    t->us+=elapsed;
    t->ms+=(t->sub_ms+elapsed)/1000u;
    t->sub_ms=(t->sub_ms+elapsed)%1000u;
    t->coarse=coarse;
    t->last=fine;
    t->skew=skew;
    return true;
error:
    t->valid=false;
    return false;
}
u32 gp_micros(void *timer) {
    GpTimer *t=timer;
    gp_timer_sample(t);
    return t?t->us:0;
}
u32 gp_millis(void *timer) {
    GpTimer *t=timer;
    gp_timer_sample(t);
    return t?t->ms:0;
}
