#include "gp_clock.h"

/* Candidate 32,768 Hz counter interface. Always use two consistent samples.
 * No interrupt configuration, oscillator setup or power controls here. */
static volatile u32 *const bridge=(volatile u32 *)(uintptr_t)0xc0050000u;
enum { INDEX=1,INPUT,TRIGGER,STATUS,OUTPUT };
static bool wait_for(GpClock *p,u32 start) {
    for(unsigned i=0;i<100000u;i++) {
        if(bridge[STATUS]&1) return true;
        if((i&31)==31 && p->micros(p->user)-start>=2500) return false;
    }
    return false;
}
static bool load(GpClock *p,u8 reg,u8 *value) {
    u32 now=p->micros(p->user);
    bridge[INDEX]=reg;
    bridge[TRIGGER]=2;
    if(!wait_for(p,now)) return false;
    *value=bridge[OUTPUT];
    return true;
}
static bool ready(GpClock *p) {
    u32 start=p->micros(p->user);
    for(unsigned i=0;i<1000u;i++) {
        u8 flags;
        if(!load(p,0,&flags)) return false;
        if(!(flags&16)) return true;
        if(p->micros(p->user)-start>=3000) break;
    }
    return false;
}
static bool sample(void *ctx,u32 *seconds) {
    GpClock *p=ctx;
    if(!p || !p->micros || !ready(p)) return false;
    u32 prior=0;
    for(int pass=0;pass<4;pass++) {
        u8 raw[6];
        for(unsigned j=0;j<6;j++) if(!load(p,0x30+j,raw+j)) return false;
        if(raw[5]&128) return false;
        u32 value=((u32)read32(raw+2)<<1)|(raw[1]>>7);
        if(pass && value==prior) { *seconds=value;return true; }
        prior=value;
    }
    return false;
}
static bool adjust(void *ctx,u32 seconds) {
    GpClock *p=ctx;
    u32 previous;
    if(!p || !p->permit_adjustment || !sample(p,&previous)) return false;
    if(previous==seconds) return true;
    u8 raw[6]={0,(u8)(seconds<<7)};
    store32(raw+2,seconds>>1);
    for(unsigned j=0;j<6;j++) {
        u32 now=p->micros(p->user);
        bridge[INDEX]=0x10+j;
        bridge[INPUT]=raw[j];
        bridge[TRIGGER]=1;
        if(!wait_for(p,now) || !ready(p)) return false;
    }
    return true;
}
Rtc gp_clock(GpClock *port,unsigned first_year) {
    return (Rtc){port,sample,port && port->permit_adjustment?adjust:NULL,first_year};
}
