/* Dedicated 100 Hz interrupt and independent fine timebase. Bring-up
 * candidate for an idle 144 MHz model, never a service on a running OS. */
#include "gp_tick.h"
#include "gp_watchdog.h"

static volatile const u32 *const pll=(volatile const u32 *)(uintptr_t)0xd000005c;
static volatile u32 *const vic=(volatile u32 *)(uintptr_t)0xd0100000;
static volatile u32 *const a=(volatile u32 *)(uintptr_t)0xc0020000;
static volatile u32 *const d=(volatile u32 *)(uintptr_t)0xc0020060;
enum { CONTROL, AUX, LOAD, RESERVED, COUNT };
enum { IRQ_HIGH=0x30/4, FAST=0x34/4, HOLD=0x38/4, IRQ_LOW=0x54/4, LINE=1<<7 };
enum { RUN=0x2061, WITH_IRQ=RUN|0x4000, PENDING=0x8000, PERIOD=144000000/256/100 };
static bool masked(void) {
    u32 status;
    __asm__ volatile ("mrs %0,cpsr" : "=r"(status));
    return (status&0xc0)==0xc0;
}
static bool base_clock(void) { return (*pll&63)==29; }

bool gp_fine_begin(bool exclusive) {
    if(!exclusive || !masked() || !base_clock() || a[CONTROL] || d[CONTROL]) return false;
#ifdef MINI_BATTERY_TEST
    /* Borrow only the fine counter. The parent holds all interrupts.
     * Leave routing and the original timer reload untouched. */
    if(vic[HOLD]!=1 || d[LOAD]) return false;
#else
    /* Own all interrupt lines. Only timer A will be routed. */
    vic[HOLD]=1;
    vic[IRQ_HIGH]=vic[IRQ_LOW]=0xffffffffu;
    vic[FAST]=15;
    if(vic[HOLD]!=1 || vic[IRQ_HIGH]!=0xffffffffu ||
       vic[IRQ_LOW]!=0xffffffffu || vic[FAST]!=15) return false;
    d[LOAD]=0;
#endif
    d[CONTROL]=RUN;
    /* The other ports require the observed stable mode after first wrap.
     * Check both progression and a real wrap, not a stale pending bit. */
    u16 first=d[COUNT],last=first;
    if(d[CONTROL]!=RUN || d[LOAD]) return false;
    /* At 144 MHz / 256, one 16-bit wrap takes 116.5 ms. Split the
     * observation into eight strictly increasing phases. A frozen timer
     * earns no further service. At most seven checkpoints precede wrap. */
    unsigned same_count=0,phase=first>>13;
    for(unsigned limit=0;limit<2000000;limit++) {
        u16 now=d[COUNT];
        if(now!=last) same_count=0;
        if(++same_count>=4096 || (u16)(now-last)>1024) return false;
        if(now<last) return d[CONTROL]==(RUN|PENDING) && last!=first;
        if((now>>13)>phase) {
            if(d[CONTROL]!=RUN || !gp_watchdog_checkpoint()) return false;
            phase=now>>13;
        }
        last=now;
    }
    return false;
}

bool gp_fine_end(void) {
    if(!masked() || !base_clock() || a[CONTROL] || d[CONTROL]!=(RUN|PENDING) ||
       d[LOAD] || vic[HOLD]!=1) return false;
#ifndef MINI_BATTERY_TEST
    if(vic[IRQ_HIGH]!=0xffffffffu || vic[IRQ_LOW]!=0xffffffffu || vic[FAST]!=15) return false;
#endif
    d[CONTROL]=PENDING;
    return !d[CONTROL];
}

void gp_tick_block(void) { vic[HOLD]=1; }

bool gp_tick_begin(void) {
    if(!masked() || !base_clock() || a[CONTROL] || d[CONTROL]!=(RUN|PENDING) ||
       vic[HOLD]!=1 || vic[IRQ_HIGH]!=0xffffffffu || vic[IRQ_LOW]!=0xffffffffu ||
       vic[FAST]!=15) return false;
    a[LOAD]=65536-PERIOD;
    a[CONTROL]=WITH_IRQ;
    if(a[LOAD]!=65536-PERIOD || a[CONTROL]!=WITH_IRQ) return false;
    vic[IRQ_HIGH]=~(u32)LINE;
    if(vic[IRQ_HIGH]!=~(u32)LINE) return false;
    vic[HOLD]=0;
    return vic[HOLD]==0;
}
bool gp_tick_accept(void) {
    if(a[CONTROL]!=(WITH_IRQ|PENDING)) return false;
    a[CONTROL]=WITH_IRQ|PENDING; /* write one to acknowledge */
    return a[CONTROL]==WITH_IRQ;
}

bool gp_tick_wait(const volatile u32 *ticks,u32 prev) {
    if(!ticks || !base_clock() || d[CONTROL]!=(RUN|PENDING)) return false;
    u16 start=d[COUNT];
    for(unsigned limit=0;limit<250000;limit++) {
        if(*ticks!=prev) return true;
        if((u16)(d[COUNT]-start)>2*PERIOD) break;
    }
    return false;
}
